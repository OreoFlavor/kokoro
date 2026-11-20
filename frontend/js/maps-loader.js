// Google 지도 스크립트 로더 + 마커 · 경로 그리기 도구 (화면설계서 10-3 · 6-6 · 10-4, UI-01 · UI-03 공용)
// - 키는 저장소 · HTML 에 두지 않고 GET /api/config 로 받습니다(NF3001). 받은 키는 페이지 메모리에만 둡니다.
// - Google 의 동적 라이브러리 로더(bootstrap loader)로 불러오고 importLibrary 로 maps · marker · geometry 를 씁니다.
// - 서버 값(이름 등)은 DOM 의 textContent · setAttribute 로만 넣습니다(innerHTML 사용 안 함).

const MapKit = (() => {
  let loading = null;
  let authFailed = false;
  const authListeners = [];

  // 키가 틀리거나 리퍼러가 막히면 Google 이 이 전역 함수를 부릅니다
  window.gm_authFailure = () => {
    authFailed = true;
    authListeners.forEach((fn) => { try { fn(); } catch (e) { /* 무시 */ } });
  };

  // Google 공식 bootstrap loader 를 읽기 쉽게 풀어 쓴 것 (v=quarterly 고정)
  function installBootstrap(params) {
    const g = (window.google = window.google || {});
    const d = (g.maps = g.maps || {});
    if (d.importLibrary) return;
    const libs = new Set();
    let promise = null;
    const load = () => promise || (promise = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      const q = new URLSearchParams();
      q.set('libraries', [...libs].join(','));
      Object.keys(params).forEach((k) => q.set(k.replace(/[A-Z]/g, (t) => '_' + t.toLowerCase()), params[k]));
      q.set('callback', 'google.maps.__ib__');
      s.src = 'https://maps.googleapis.com/maps/api/js?' + q.toString();
      s.async = true;
      d.__ib__ = resolve;
      s.onerror = () => { promise = null; reject(new Error('load')); };
      document.head.append(s);
    }));
    d.importLibrary = (name, ...rest) => { libs.add(name); return load().then(() => d.importLibrary(name, ...rest)); };
  }

  // 결과: { kind: 'ready', libs } 또는 throw { kind: 'no_key' | 'error' }
  function load() {
    if (loading) return loading;
    loading = (async () => {
      const cfg = await Api.config();
      if (!cfg.ok) throw { kind: 'error' };
      const key = cfg.data && cfg.data.maps_browser_key;
      if (!key) throw { kind: 'no_key' };
      try {
        installBootstrap({ key, v: 'quarterly', language: 'ko', region: 'JP' });
        const [maps, marker, geometry] = await Promise.all([
          google.maps.importLibrary('maps'), google.maps.importLibrary('marker'), google.maps.importLibrary('geometry'),
        ]);
        return { maps, marker, geometry };
      } catch (e) {
        throw { kind: 'error' };
      }
    })();
    loading.catch(() => { /* 실패는 부른 쪽이 처리 */ });
    return loading;
  }

  function onAuthFailure(fn) {
    authListeners.push(fn);
    if (authFailed) fn();
  }

  const MAP_ID = 'DEMO_MAP_ID';   // AdvancedMarkerElement 용 (16절 결정 6: 시연은 DEMO_MAP_ID)

  function createMap(el, center, zoom) {
    return new google.maps.Map(el, {
      center, zoom, mapId: MAP_ID,
      disableDefaultUI: true, zoomControl: true, clickableIcons: false, gestureHandling: 'greedy',
    });
  }

  // ── 마커 모양 (프로토타입과 같은 크기 · 색) ─────────────────────────
  const SVG_NS = 'http://www.w3.org/2000/svg';
  function svgEl(tag, attrs) {
    const e = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs).forEach((k) => e.setAttribute(k, attrs[k]));
    return e;
  }

  // 순번 마커: 기준색, 선택만 강조색 · 흰 숫자 · 흰 외곽선
  function numberPin(seq) {
    const el = document.createElement('div');
    el.className = 'mk-pin';
    const svg = svgEl('svg', { width: 44, height: 52, viewBox: '0 0 44 52', 'aria-hidden': 'true' });
    const path = svgEl('path', { d: 'M22 50C22 50 4 31 4 20A18 18 0 0 1 40 20C40 31 22 50 22 50Z', fill: '#FFB6B6', stroke: '#FFFFFF', 'stroke-width': 3 });
    svg.appendChild(path);
    const num = document.createElement('span');
    num.textContent = String(seq);
    el.append(svg, num);
    return { el, setSelected(on) { path.setAttribute('fill', on ? '#EE6983' : '#FFB6B6'); } };
  }

  // 출발 · 복귀 깃발 (지름 38px 흰 원, 남색 테두리 3px, 아래 꼬리표)
  function flagPin(label) {
    const el = document.createElement('div');
    el.className = 'mk-flag';
    const c = document.createElement('div');
    c.className = 'mk-flag-circle';
    const svg = svgEl('svg', { width: 16, height: 16, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 2.2,
      'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' });
    svg.append(svgEl('path', { d: 'M6.5 21V4' }), svgEl('path', { d: 'M6.5 4h11l-2 4 2 4h-11' }));
    c.appendChild(svg);
    const t = document.createElement('span');
    t.className = 'mk-flag-label';
    t.textContent = label;
    el.append(c, t);
    return { el, setSelected(on) { el.classList.toggle('on', !!on); } };
  }

  function centerDot() {
    const el = document.createElement('div');
    el.className = 'mk-dot';
    return el;
  }

  function gpsDot() {
    const el = document.createElement('div');
    el.className = 'mk-gps';
    const ring = document.createElement('div'); ring.className = 'ring';
    const core = document.createElement('div'); core.className = 'core';
    const tag = document.createElement('div'); tag.className = 'tag'; tag.textContent = '현재 위치';
    el.append(ring, core, tag);
    return el;
  }

  function marker(map, position, content, title, onClick) {
    const m = new google.maps.marker.AdvancedMarkerElement({ map, position, content, title: title || '', gmpClickable: !!onClick });
    if (onClick) m.addEventListener('gmp-click', onClick);
    return m;
  }

  // 정보 창 내용: [작은 글자] / 굵은 제목 / 시각 / (링크)
  function infoContent({ sub, title, time, link }) {
    const box = document.createElement('div');
    box.className = 'iw';
    if (sub) { const d = document.createElement('div'); d.className = 'iw-sub'; d.textContent = sub; box.appendChild(d); }
    const t = document.createElement('div'); t.className = 'iw-title'; t.textContent = title; box.appendChild(t);
    if (time) { const d = document.createElement('div'); d.className = 'iw-time'; d.textContent = time; box.appendChild(d); }
    const href = link && Fmt.safeUrl(link);
    if (href) {
      const a = document.createElement('a');
      a.href = href; a.target = '_blank'; a.rel = 'noopener'; a.textContent = 'HotPepper에서 보기 ↗';
      a.style.fontSize = '13px';
      box.appendChild(a);
    }
    return box;
  }

  // 정보 창 열기: Google 정보 창은 위쪽에 닫기(×) 버튼만 있는 머리 줄을 따로 두어 빈 여백이 생깁니다.
  // [작은 글자 · 제목]을 그 머리 줄(headerContent)에 넣고 본문에는 시각 · 링크만 둡니다 (여백 없이 × 와 같은 줄)
  function openInfo(info, map, anchor, { sub, title, time, link }) {
    const head = document.createElement('div');
    head.className = 'iw iw-head';
    if (sub) { const d = document.createElement('div'); d.className = 'iw-sub'; d.textContent = sub; head.appendChild(d); }
    const t = document.createElement('div'); t.className = 'iw-title'; t.textContent = title; head.appendChild(t);
    const body = infoContent({ time, link, title: '' });
    body.querySelector('.iw-title').remove();
    info.setOptions({ headerContent: head, content: body });
    info.open({ map, anchor });
  }

  // ── 도보 경로 (6-6 · 10-4 ②-b · ②-c) ───────────────────────────────
  // nodes = [{ key, lat, lng }] 지나는 순서대로 (출발 key 0, 장소 key = 순번, 복귀 key = 장소 수 + 1). 좌표 있는 지점만.
  // 경로를 지점 사이 구간으로 나눠 그립니다:
  //  · 진행 방향 화살표 — 선 위 흰 화살표로 어느 쪽으로 걷는지 (왕복으로 포개진 길에서도 방향이 보이게)
  //  · 구간 강조 — highlight(keys) 로 그 지점에 도착하는 구간만 진하게, 나머지는 옅게 (순서 구분)
  // 인코딩 폴리라인이 있으면 핑크 실선(#E35D77, 평소 · 강조 10px), 없으면 지점끼리 회색 점선 직선
  // 화살표: 외곽선 없는 정삼각형. 꼭짓점 (0,-1) 이 진행 방향, 밑변 y=0.5, 무게중심이 (0,0)이라 선 가운데에 놓입니다.
  // 크기 1(scale)일 때 폭 √3 ≈ 1.73px · 높이 1.5px. 실선 위 화살표는 폭을 선 굵기의 60%로 맞춰 선 외곽에 닿지 않게 합니다.
  const TRIANGLE = 'M 0,-1 L 0.866,0.5 L -0.866,0.5 Z';
  const ROUTE = {
    solid: '#E35D77', dashed: '#6B7280', dim: 0.28,
    weight: 10, onWeight: 10,         // 기준 확대 수준에서 평소 경로선 · 강조한 구간 모두 10px (강조는 나머지 구간을 옅게 해서 구분)
    // 선 굵기를 화면 픽셀이 아니라 지도 축척에 맞춥니다: 확대 수준이 1 오를 때마다(지도가 2배 커질 때마다) 굵기도 2배.
    // 기준 확대 수준 = 경로를 처음 화면에 맞춘(fitBounds) 뒤의 확대 수준 — 처음 보이는 화면에서 10px.
    // 너무 멀리 · 가까이 보면 안 보이거나 지도를 덮지 않도록 MIN_PX ~ MAX_PX 사이로만 둡니다(벗어나면 그 끝에서 고정)
    MIN_PX: 1.5, MAX_PX: 48,
    px(base, k) { return Math.min(this.MAX_PX, Math.max(this.MIN_PX, base * k)); },
    arrow(color, scale) {
      return { path: TRIANGLE, scale, fillColor: color, fillOpacity: 1, strokeWeight: 0, strokeOpacity: 0 };
    },
    // 선 굵기(px) → 삼각형 폭이 굵기의 60%가 되는 scale
    fit(weight) { return (weight * 0.6) / 1.732; },
  };

  // 디코딩한 경로에서 각 중간 지점에 가장 가까운 점을 순서대로 찾아 자를 위치를 정합니다.
  // 앞 지점보다 뒤에서만 찾고, 뒤에 남은 지점 수만큼은 남겨 둡니다 (왕복 경로에서 순서가 뒤집히지 않게)
  function cutIndexes(path, nodes) {
    const sph = google.maps.geometry.spherical;
    const cuts = [0];
    let from = 0;
    for (let i = 1; i < nodes.length - 1; i++) {
      const target = new google.maps.LatLng(nodes[i].lat, nodes[i].lng);
      const last = path.length - 1 - (nodes.length - 1 - i);
      let best = from, bestD = Infinity;
      for (let k = from; k <= last; k++) {
        const d = sph.computeDistanceBetween(path[k], target);
        if (d < bestD) { bestD = d; best = k; }
      }
      cuts.push(best);
      from = best;
    }
    cuts.push(path.length - 1);
    return cuts;
  }

  function drawRoute(map, encoded, nodes) {
    const segs = [];   // { from, to, line, solid }
    let solid = false;
    if (encoded && nodes.length >= 2) {
      try {
        const path = google.maps.geometry.encoding.decodePath(encoded);
        if (path.length >= 2) {
          const cuts = cutIndexes(path, nodes);
          for (let i = 0; i < nodes.length - 1; i++) {
            const part = path.slice(cuts[i], Math.max(cuts[i + 1], cuts[i] + 1) + 1);
            if (part.length < 2) continue;
            segs.push({ from: nodes[i].key, to: nodes[i + 1].key, line: new google.maps.Polyline({ map, path: part, clickable: false }) });
          }
          solid = true;
        }
      } catch (e) { segs.length = 0; /* 아래 점선으로 */ }
    }
    if (!solid) {
      for (let i = 0; i < nodes.length - 1; i++) {
        const part = [nodes[i], nodes[i + 1]].map((p) => ({ lat: p.lat, lng: p.lng }));
        segs.push({ from: nodes[i].key, to: nodes[i + 1].key, line: new google.maps.Polyline({ map, path: part, clickable: false }) });
      }
    }

    // 강조 상태 · 지금 확대 수준에 맞춰 선 모양을 바꿉니다
    function style(seg, mode) {         // mode: 'normal' | 'on' | 'dim'
      const color = solid ? ROUTE.solid : ROUTE.dashed;
      const op = mode === 'dim' ? ROUTE.dim : 1;
      const z = mode === 'on' ? 20 : mode === 'dim' ? 1 : 10;
      const zoom = map.getZoom();
      const k = Number.isFinite(zoom) && Number.isFinite(refZoom) ? Math.pow(2, zoom - refZoom) : 1;   // 기준 대비 지도 배율
      if (solid) {
        const weight = ROUTE.px(mode === 'on' ? ROUTE.onWeight : ROUTE.weight, k);
        const gap = Math.max(40, Math.round(80 * weight / ROUTE.weight));   // 화살표 간격도 선 굵기에 맞춰
        seg.line.setOptions({
          strokeColor: color, strokeOpacity: op, strokeWeight: weight, zIndex: z,
          icons: mode === 'dim' ? [] : [{ icon: ROUTE.arrow('#FFFFFF', ROUTE.fit(weight)), offset: `${Math.round(gap * 0.35)}px`, repeat: `${gap}px` }],
        });
      } else {
        const dash = Math.min(3, Math.max(0.5, k));   // 점선도 지도 배율을 따르되 0.5 ~ 3배 안에서
        seg.line.setOptions({
          strokeOpacity: 0, zIndex: z,
          icons: [
            { icon: { path: 'M 0,-1 0,1', strokeOpacity: op, strokeColor: color, strokeWeight: (mode === 'on' ? 3.5 : 2.5) * dash, scale: 3 * dash },
              offset: '0', repeat: `${Math.round(14 * dash)}px` },
            // 점선은 감쌀 선이 없으므로 회색 삼각형을 조금 크게 (기준 폭 약 5 · 6px)
            ...(mode === 'dim' ? [] : [{ icon: ROUTE.arrow(color, (mode === 'on' ? 3.5 : 2.9) * dash), offset: '50%' }]),
          ],
        });
      }
    }
    // 고른 지점에 **도착하는 구간만** 강조합니다 (①을 고르면 출발→① 구간).
    // 도착 구간이 없는 출발 지점은 출발 구간을, 좌표가 없어 구간이 없는 지점은 강조 없이 평소 모양으로 둡니다
    let onSegs = [];
    function apply() { segs.forEach((s) => style(s, !onSegs.length ? 'normal' : onSegs.includes(s) ? 'on' : 'dim')); }
    function highlight(keys) {
      const set = new Set((keys || []).filter((k) => k != null));
      onSegs = segs.filter((s) => set.has(s.to));
      if (!onSegs.length) onSegs = segs.filter((s) => set.has(s.from));
      apply();
    }
    // 기준 확대 수준: 부른 쪽이 경로를 화면에 맞춘(fitBounds) 뒤 지도가 처음 멈췄을 때의 확대 수준
    let refZoom = map.getZoom();
    let zoomListener = null, removed = false;
    google.maps.event.addListenerOnce(map, 'idle', () => {
      if (removed) return;   // 그 사이 새 코스로 바뀌어 지운 경로면 무시
      refZoom = map.getZoom();
      apply();
      // 그다음부터 확대 · 축소할 때마다 굵기를 다시 맞춥니다 (지도와 같은 비율 유지)
      zoomListener = map.addListener('zoom_changed', apply);
    });
    highlight(null);
    return {
      overlays: segs.map((s) => s.line), solid, highlight,
      remove() { removed = true; if (zoomListener) zoomListener.remove(); segs.forEach((s) => s.line.setMap(null)); },
    };
  }

  const hasCoord = (p) => !!p && p.lat != null && p.lng != null;
  const sameSpot = (a, b) => hasCoord(a) && hasCoord(b) && Math.abs(a.lat - b.lat) < 1e-5 && Math.abs(a.lng - b.lng) < 1e-5;

  return { load, onAuthFailure, createMap, numberPin, flagPin, centerDot, gpsDot, marker, infoContent, openInfo, drawRoute, hasCoord, sameSpot };
})();
