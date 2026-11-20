// 지역 12곳의 중심 좌표 (화면설계서 6-2 · 16절 결정 5)
// 서버 지역 표 backend/app/tools/common.py 의 AREAS 와 같은 값입니다. 한쪽을 고치면 다른 쪽도 함께 고칩니다.
const CITIES = [
  { city: '오사카', areas: [
    { name: '난바', lat: 34.6659, lng: 135.5013 },
    { name: '우메다', lat: 34.7025, lng: 135.4959 },
    { name: '신사이바시', lat: 34.6750, lng: 135.5010 },
  ] },
  { city: '교토', areas: [
    { name: '교토역', lat: 34.9858, lng: 135.7588 },
    { name: '기온', lat: 35.0037, lng: 135.7750 },
  ] },
  { city: '도쿄', areas: [
    { name: '신주쿠', lat: 35.6896, lng: 139.7006 },
    { name: '시부야', lat: 35.6580, lng: 139.7016 },
    { name: '긴자', lat: 35.6717, lng: 139.7650 },
    { name: '아사쿠사', lat: 35.7118, lng: 139.7966 },
  ] },
  { city: '후쿠오카', areas: [
    { name: '하카타', lat: 33.5902, lng: 130.4207 },
    { name: '텐진', lat: 33.5911, lng: 130.3989 },
  ] },
  { city: '삿포로', areas: [
    { name: '삿포로역', lat: 43.0687, lng: 141.3508 },
  ] },
];

const JAPAN_VIEW = { lat: 36.5, lng: 137.5, zoom: 5 };   // 위치가 없을 때 일본 전체

function findArea(city, area) {
  const c = CITIES.find((x) => x.city === city);
  return c ? c.areas.find((a) => a.name === area) || null : null;
}

// 두 좌표 사이 거리(m) — 하버사인
function distanceM(a, b) {
  const R = 6371000, rad = (d) => d * Math.PI / 180;
  const dLat = rad(b.lat - a.lat), dLng = rad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

// 현재 위치가 속한 도시 · 지역 (6-2 기본값): 가장 가까운 지역 중심이 3km 안이면 지역까지, 멀면 도시만.
// 일본 밖 등 어느 도시와도 50km 넘게 떨어지면 비웁니다.
function nearestArea(lat, lng) {
  let best = null;
  CITIES.forEach((c) => c.areas.forEach((a) => {
    const d = distanceM({ lat, lng }, a);
    if (!best || d < best.d) best = { city: c.city, area: a.name, d };
  }));
  if (!best || best.d > 50000) return { city: '', area: '' };
  return best.d <= 3000 ? { city: best.city, area: best.area } : { city: best.city, area: '' };
}

// 문장에서 직접 말한 지역 (6-2): 지역 12곳 중 문장에 나온 이름을 돌려줍니다. 없으면 null.
// "난바역으로 돌아와야 해"처럼 지역 이름 바로 뒤에 '역'이 붙은 것은 복귀 지점(역)이라 지역을 말한 것으로 보지 않습니다.
// 이름 자체가 '역'으로 끝나는 지역(교토역 · 삿포로역)은 그대로 지역으로 봅니다.
function mentionedArea(text) {
  const s = String(text || '');
  for (const c of CITIES) {
    for (const a of c.areas) {
      let i = s.indexOf(a.name);
      while (i >= 0) {
        if (a.name.endsWith('역') || s[i + a.name.length] !== '역') return a.name;
        i = s.indexOf(a.name, i + 1);
      }
    }
  }
  return null;
}

// 일본 대략 범위 (지도에서 선택 · 일본 밖 판정용). 서버도 일본 밖 좌표는 무시합니다(ignore_location)
function inJapan(lat, lng) {
  return lat >= 20 && lat <= 46 && lng >= 122 && lng <= 154;
}
