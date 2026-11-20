// UI-01 메인 지도 (화면설계서 6-6) — 위치 표시 · 지도에서 선택 · 코스 마커 · 실제 도보 경로
// 지도 객체 · 마커는 Vue 반응형 데이터에 넣지 않고 이 모듈 안의 일반 변수로 둡니다(1-3절).

const MainMap = (() => {
  // create(el, { onSelect(seq), onDrag(dragging) }) → 지도 하나를 만들고 조작 함수를 돌려줍니다.
  // 실패하면 { kind: 'no_key' | 'error' } 를 던집니다.
  async function create(el, handlers = {}) {
    await MapKit.load();
    const map = MapKit.createMap(el, { lat: JAPAN_VIEW.lat, lng: JAPAN_VIEW.lng }, JAPAN_VIEW.zoom);
    const info = new google.maps.InfoWindow();
    // 정보 창을 닫으면 구간 강조도 풀어 전체 경로를 평소 모양으로
    info.addListener('closeclick', () => { if (course.route) course.route.highlight(null); });
    let locMarker = null, circle = null;
    let course = { markers: [], pins: new Map(), flags: [], overlays: [], stops: [] };
    let current = null;   // { lat, lng } 고른 위치

    map.addListener('dragstart', () => handlers.onDrag && handlers.onDrag(true));
    map.addListener('dragend', () => handlers.onDrag && handlers.onDrag(false));

    function clearLocation() {
      if (locMarker) { locMarker.map = null; locMarker = null; }
      if (circle) { circle.setMap(null); circle = null; }
    }

    // loc = { mode: 'gps' | 'area' | 'map' | 'none', lat, lng }
    // 현재 위치는 파란 점, 지역 · 지도에서 선택은 강조색 중심 점, 반경 1km 원은 지도에서 선택일 때만 (실선)
    function setLocation(loc, { pan = true } = {}) {
      clearLocation();
      if (!loc || loc.mode === 'none' || loc.lat == null) { current = null; return; }
      current = { lat: loc.lat, lng: loc.lng };
      const content = loc.mode === 'gps' ? MapKit.gpsDot() : MapKit.centerDot();
      locMarker = MapKit.marker(map, current, content, loc.mode === 'gps' ? '현재 위치' : '검색 중심');
      locMarker.zIndex = 1;
      if (loc.mode === 'map') {
        circle = new google.maps.Circle({
          map, center: current, radius: 1000, editable: false, clickable: false,
          strokeColor: '#EE6983', strokeOpacity: 0.55, strokeWeight: 2, fillColor: '#FFB6B6', fillOpacity: 0.08,
        });
      }
      if (pan) panTo(current, 15);
    }

    function panTo(p, zoom) {
      if (!p) return;
      map.panTo(p);
      if (zoom && map.getZoom() < zoom) map.setZoom(zoom);
    }

    function center() {
      const c = map.getCenter();
      return { lat: c.lat(), lng: c.lng() };
    }

    function clearCourse() {
      course.markers.forEach((m) => { m.map = null; });
      if (course.route) course.route.remove();   // 선 · 확대 수준 연동(zoom_changed)까지 함께 정리
      else course.overlays.forEach((o) => o.setMap(null));
      info.close();
      course = { markers: [], pins: new Map(), flags: [], overlays: [], stops: [] };
    }

    // course = ChatOut.course. 순번 마커 · 출발 · 복귀 깃발 · 경로(path 가 null 이면 회색 점선)
    function setCourse(c) {
      clearCourse();
      if (!c) return;
      course.stops = c.stops || [];
      const o = c.origin_point, e = c.end_point;
      const retKey = course.stops.length + 1;
      const same = MapKit.sameSpot(o, e);
      const ends = [];
      if (MapKit.hasCoord(o)) ends.push({ p: o, keys: same ? [0, retKey] : [0], label: same ? `출발 · 복귀 · ${e.name || ''}`.replace(/ · $/, '') : '출발' });
      if (MapKit.hasCoord(e) && !same) ends.push({ p: e, keys: [retKey], label: e.name ? `복귀 · ${e.name}` : '복귀' });
      ends.forEach(({ p, keys, label }) => {
        const f = MapKit.flagPin(label);
        const m = MapKit.marker(map, { lat: p.lat, lng: p.lng }, f.el, label, () => {
          course.pins.forEach((v) => v.pin.setSelected(false));
          if (course.route) course.route.highlight(keys);
          openInfo(m, { title: p.name || label, sub: label.split(' · ')[0] });
        });
        course.markers.push(m);
        course.flags.push(f);
      });
      course.stops.forEach((s, i) => {
        if (!MapKit.hasCoord(s)) return;
        const seq = i + 1;
        const pin = MapKit.numberPin(seq);
        const m = MapKit.marker(map, { lat: s.lat, lng: s.lng }, pin.el, `${seq}번 ${s.name || '이름 확인 불가'}`, () => handlers.onSelect && handlers.onSelect(seq));
        m.zIndex = 10 + seq;
        course.markers.push(m);
        course.pins.set(seq, { pin, marker: m, stop: s });
      });
      // 지나는 순서대로: 출발(0) → 장소(순번) → 복귀(장소 수 + 1). 좌표 없는 지점은 건너뜀 (서버 경로와 같은 규칙)
      const nodes = [{ key: 0, p: o }, ...course.stops.map((s, i) => ({ key: i + 1, p: s })), { key: retKey, p: e }]
        .filter((n) => MapKit.hasCoord(n.p)).map((n) => ({ key: n.key, lat: n.p.lat, lng: n.p.lng }));
      course.route = MapKit.drawRoute(map, c.path, nodes);
      course.overlays = course.route.overlays;
      fitAll();
    }

    function openInfo(anchor, content) {
      MapKit.openInfo(info, map, anchor, content);
    }

    // 장소 강조 (타임라인과 연동): 선택만 강조색, 정보 창은 하나만
    function select(seq, { pan = true } = {}) {
      course.pins.forEach((v, k) => v.pin.setSelected(k === seq));
      if (course.route) course.route.highlight([seq]);   // 이 장소에 도착하는 도보 구간만 진하게
      const hit = course.pins.get(seq);
      if (!hit) { info.close(); return; }
      openInfo(hit.marker, { sub: `${seq}번째 장소`, title: hit.stop.name || '이름 확인 불가', time: `${hit.stop.arrive}–${hit.stop.depart}` });
      if (pan) map.panTo({ lat: hit.stop.lat, lng: hit.stop.lng });
    }

    // 범위 맞추기 (6-6): 코스가 있으면 코스(출발 · 복귀 깃발 · 순번 마커)만 들어오게 맞춥니다.
    // 고른 위치(드롭다운 지역 · 지도에서 선택 · 현재 위치)는 점으로 그대로 두되 범위 계산에서는 뺍니다 —
    // 문장에서 다른 지역을 말해 코스가 멀리 나오면(예: 기온을 골라 두고 "오사카 난바 근처…") 지도가 두 곳을 다 담느라 너무 멀어지므로.
    // 코스가 없을 때만 고른 위치를 기준으로 합니다
    function fitAll() {
      const b = new google.maps.LatLngBounds();
      let n = 0;
      course.markers.forEach((m) => { if (m.position) { b.extend(m.position); n++; } });
      if (!n && current) { b.extend(current); n++; }
      if (n >= 2) map.fitBounds(b, 64);
      else if (n === 1) { map.setCenter(b.getCenter()); map.setZoom(15); }
    }

    return { map, setLocation, setCourse, clearCourse, select, center, panTo, fitAll };
  }

  return { create };
})();
