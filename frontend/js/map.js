// UI-03 계획 경로 지도 앱 (화면설계서 10절) — GET /api/plans/{id}/route 하나로 그립니다
// 지도 객체 · 마커는 반응형 데이터에 넣지 않고 일반 변수로 둡니다(1-3절). 지도는 화면을 열 때 1번만 만듭니다.
const { createApp, ref, computed, nextTick, onMounted } = Vue;

const app = createApp({
  setup() {
    const planId = Number(new URLSearchParams(location.search).get('id')) || null;
    const route = ref(null);
    const state = ref('loading');        // loading · ready · notfound · error
    const errorText = ref('');
    const mapState = ref('loading');     // loading · ready · no_key · error (10-6)
    const sel = ref(null);
    const mapEl = ref(null);
    let map = null, info = null, routeLines = null, sameEnds = false;
    const pins = new Map();               // seq → { pin|flag, marker, title, sub, link }

    const retSeq = computed(() => (route.value ? route.value.points.length + 1 : 0));
    const firstSeq = computed(() => (route.value && route.value.points[0] ? route.value.points[0].seq : retSeq.value));
    const legMap = computed(() => {
      const m = {};
      (route.value ? route.value.legs : []).forEach((l) => { m[`${l.from_seq}-${l.to_seq}`] = l; });
      return m;
    });
    function legBetween(a, b) { return Fmt.leg(legMap.value[`${a}-${b}`]); }
    function legAfter(i) {
      const pts = route.value.points;
      if (i < pts.length - 1) return legBetween(pts[i].seq, pts[i + 1].seq);
      return route.value.return_point ? legBetween(pts[i].seq, retSeq.value) : '';
    }
    const totalText = computed(() => {
      const legs = route.value ? route.value.legs : [];
      if (!legs.length) return '확인 불가';
      const min = legs.reduce((s, l) => s + (l.duration_min || 0), 0);
      const m = legs.reduce((s, l) => s + (l.distance_m || 0), 0);
      return `${min}분 · ${Fmt.distance(m)}`;
    });
    const totalNote = computed(() => {
      const r = route.value;
      if (!r || !r.legs.length) return '';
      return r.legs.some((l) => l.from_seq === 0 || l.to_seq === retSeq.value) ? '(출발 · 복귀 구간 포함)' : '';
    });
    const rateNote = computed(() => {
      const r = route.value;
      if (!r || !r.jpy_rate) return '';
      return r.points.some((p) => p.source === 'hotpepper' && Fmt.krw(p.budget_name, r.jpy_rate)) ? Fmt.rateNote(r.jpy_rate) : '';
    });
    // ⑥ 문구는 서버 warnings 를 그대로 씁니다 (원문 숨김, NF3002)
    const banners = computed(() => {
      const out = route.value ? route.value.warnings.slice() : [];
      if (mapState.value === 'no_key') out.push('지도 키 설정이 필요합니다. .env의 GOOGLE_MAPS_BROWSER_KEY를 확인해 주세요.');
      else if (mapState.value === 'error') out.push('지도를 불러오지 못했습니다. 장소 목록은 그대로 볼 수 있어요.');
      return out;
    });

    async function load() {
      if (!planId) { state.value = 'notfound'; return; }
      state.value = 'loading';
      const r = await Api.getRoute(planId);
      if (!r.ok) {
        if (r.error.kind === 'not_found') state.value = 'notfound';
        else { state.value = 'error'; errorText.value = r.error.message; }
        mapState.value = 'idle';
        return;
      }
      route.value = r.data;
      document.title = `${r.data.plan.title} — 계획 경로 지도`;
      state.value = 'ready';
      await nextTick();
      drawMap();
    }

    async function drawMap() {
      MapKit.onAuthFailure(() => { mapState.value = 'error'; });
      try {
        await MapKit.load();
      } catch (e) {
        mapState.value = e && e.kind === 'no_key' ? 'no_key' : 'error';
        return;
      }
      const r = route.value;
      map = MapKit.createMap(mapEl.value, { lat: JAPAN_VIEW_CENTER.lat, lng: JAPAN_VIEW_CENTER.lng }, 5);
      info = new google.maps.InfoWindow();
      const bounds = new google.maps.LatLngBounds();
      let n = 0;
      const add = (seq, p, el, title, content) => {
        const m = MapKit.marker(map, { lat: p.lat, lng: p.lng }, el.el, title, () => pick(seq, true));
        pins.set(seq, { obj: el, marker: m, content });
        bounds.extend({ lat: p.lat, lng: p.lng });
        n++;
        return m;
      };
      // 출발 · 복귀 깃발 (같은 곳이면 하나만)
      const o = r.origin, e = r.return_point;
      const same = MapKit.sameSpot(o, e);
      if (MapKit.hasCoord(o)) {
        add(0, o, MapKit.flagPin(same ? '출발 · 복귀' : '출발'), `출발 ${o.name || ''}`,
          { title: o.name || '출발 지점', time: same ? `출발 ${r.plan.start_time} · 복귀 ${r.plan.end_time}까지` : `출발 ${r.plan.start_time}` });
        if (same) pins.set(retSeq.value, pins.get(0));
      }
      if (MapKit.hasCoord(e) && !same) {
        add(retSeq.value, e, MapKit.flagPin(e.name ? `복귀 · ${e.name}` : '복귀'), `복귀 ${e.name || ''}`,
          { title: e.name || '복귀 지점', time: `복귀 ${r.plan.end_time}까지` });
      }
      r.points.forEach((p) => {
        if (!MapKit.hasCoord(p)) return;
        const m = add(p.seq, p, MapKit.numberPin(p.seq), `${p.seq}번 ${p.name || '이름 확인 불가'}`,
          { title: `${p.seq}. ${p.name || '이름 확인 불가'}`, time: `${p.arrive}–${p.depart}`, link: p.source === 'hotpepper' ? p.url : null });
        m.zIndex = 10 + p.seq;
      });
      // 경로: path 가 있으면 핑크 실선, 없으면 좌표 있는 지점끼리 회색 점선 (②-b · ②-c)
      // 구간으로 나눠 진행 방향 화살표를 얹고, 고른 지점의 앞뒤 구간을 강조할 수 있게 합니다
      const nodes = [{ key: 0, p: o }, ...r.points.map((p) => ({ key: p.seq, p })), { key: retSeq.value, p: e }]
        .filter((x) => MapKit.hasCoord(x.p)).map((x) => ({ key: x.key, lat: x.p.lat, lng: x.p.lng }));
      routeLines = MapKit.drawRoute(map, r.path, nodes);
      sameEnds = same;
      info.addListener('closeclick', () => routeLines && routeLines.highlight(null));
      if (n >= 2) map.fitBounds(bounds, 64);
      else if (n === 1) { map.setCenter(bounds.getCenter()); map.setZoom(15); }
      if (mapState.value !== 'error') mapState.value = 'ready';
    }

    // 목록 · 마커 연동: 선택만 강조색, 정보 창은 하나만 (②-a · ③ · ④)
    function pick(seq, fromMap = false) {
      sel.value = seq;
      const hit = pins.get(seq);
      pins.forEach((v) => v.obj.setSelected(!!hit && v.obj === hit.obj));   // 출발 · 복귀가 같은 깃발이어도 맞게
      // 이 지점에 도착하는 도보 구간만 진하게 (출발 지점은 도착 구간이 없어 첫 구간, 출발 · 복귀가 같은 깃발이면 복귀 구간)
      if (routeLines) routeLines.highlight(sameEnds && (seq === 0 || seq === retSeq.value) ? [0, retSeq.value] : [seq]);
      if (map && hit) {
        MapKit.openInfo(info, map, hit.marker, hit.content);
        if (!fromMap) map.panTo(hit.marker.position);
      } else if (info) info.close();
      if (fromMap) {
        nextTick(() => {
          const row = document.querySelector(`.route-list [data-seq="${seq}"]`);
          if (row) row.scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
        });
      }
    }

    onMounted(load);

    return {
      planId, route, state, errorText, mapState, sel, mapEl, retSeq, firstSeq,
      legBetween, legAfter, totalText, totalNote, rateNote, banners, load, pick,
      hasCoord: MapKit.hasCoord, safeUrl: Fmt.safeUrl,
      kind: (k) => KIND_NAMES[k] || { text: k, cls: 'b-act' },
    };
  },
});

const JAPAN_VIEW_CENTER = { lat: 36.5, lng: 137.5 };
registerCommon(app).mount('#app');
