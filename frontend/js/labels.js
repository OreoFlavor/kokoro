// 화면 이름표 (화면설계서 1-3 · 6-4 · 7-2 · 7-3 · 16절 결정 11)
// 빌드 없는 Vue CDN 구성이라 일반 <script src="js/labels.js"> 로 불러 전역 이름으로 씁니다.

// ── HotPepper 장르 한국어 이름표 (결정 11 · 16-1절 작업 B) ──────────────────────
// 출처: HotPepper グルメサーチ 장르 마스터 API (http://webservice.recruit.co.jp/hotpepper/genre/v1/)
//       2026-11-20 조회, api_version 1.30, 17개. 한국어 이름은 우리가 직접 붙인 것입니다(자동 번역 · LLM 사용 안 함).
// 쓰는 법: 원문 genre(이름)는 바꾸지 않고, 그 옆에 한국어를 "보충 표시"로 덧붙입니다 → "라멘 (ラーメン)".
//   원문은 lang="ja" 요소에 글자 그대로 둡니다(4-2-1). 이 표에 없는 코드(새 장르 등)는 원문만 보여 줍니다.
//   근거: 리크루트 WEB서비스 이용약관 「権利関係の帰属」 — 원문을 편집 · 가공하지 않고 별도 콘텐츠를 덧붙이는 방식.
// 장르가 바뀌면 장르 마스터 API를 다시 조회해 이 표와 README의 조회일을 함께 고칩니다.
const GENRE_KO = Object.freeze({
  G001: "이자카야",            // 居酒屋
  G002: "다이닝 바 · 바르",     // ダイニングバー・バル
  G003: "창작 요리",            // 創作料理
  G004: "일식",                 // 和食
  G005: "양식",                 // 洋食
  G006: "이탈리안 · 프렌치",    // イタリアン・フレンチ
  G007: "중식",                 // 中華
  G008: "야키니쿠 · 호르몬",    // 焼肉・ホルモン
  G017: "한식",                 // 韓国料理
  G009: "아시아 · 에스닉 요리", // アジア・エスニック料理
  G010: "세계 요리",            // 各国料理
  G011: "노래방 · 파티",        // カラオケ・パーティ
  G012: "바 · 칵테일",          // バー・カクテル
  G013: "라멘",                 // ラーメン
  G016: "오코노미야키 · 몬자",  // お好み焼き・もんじゃ
  G014: "카페 · 디저트",        // カフェ・スイーツ
  G015: "기타 음식",            // その他グルメ
});

// 장르 코드 → 한국어 이름. 표에 없거나 코드가 없으면 null (화면은 원문만 보여 줌)
function genreKo(code) {
  return (code && Object.prototype.hasOwnProperty.call(GENRE_KO, code)) ? GENRE_KO[code] : null;
}

// 장르 표시 조각: { ko, ja } — 템플릿에서 ja 는 lang="ja" 요소에 넣습니다.
//   예) genreParts("G013", "ラーメン") → { ko: "라멘", ja: "ラーメン" } → 라멘 (<span lang="ja">ラーメン</span>)
//       genreParts("G999", "新ジャンル") → { ko: null, ja: "新ジャンル" } → <span lang="ja">新ジャンル</span>
//       genreParts("G013", null) → { ko: null, ja: null } (원문이 없으면 한국어도 붙이지 않음 — 덧붙일 대상이 없음)
function genreParts(code, name) {
  if (!name) return { ko: null, ja: null };
  return { ko: genreKo(code), ja: name };
}

// ── Tool 화면 이름 (6-4) ──────────────────────────────────────────────
const TOOL_NAMES = Object.freeze({
  search_spots: '장소 후보 검색',
  get_spot_detail: '영업시간 확인',
  get_walking_times: '도보 시간 계산',
  search_restaurants: '주변 식당 검색',
  get_weather: '날씨 확인',
  get_jpy_rate: '환율 확인',
});

// ── 실패 코드 문구 (6-4, Tool 정의서 1-2) ─────────────────────────────
const ERROR_TEXT = Object.freeze({
  INVALID_KEY: 'API 키 설정이 필요합니다',
  RATE_LIMIT: '호출 한도에 닿았습니다',
  NO_DATA: '조회 결과가 없습니다',
  NOT_FOUND: '대상을 찾지 못했습니다',
  UPSTREAM_ERROR: '외부 서비스가 응답하지 않습니다',
  BAD_ARGUMENT: '요청 값이 올바르지 않습니다',
});

// ── 실행 단계 · 판단 · 재계획 전략 이름 (7-2 · 7-3) ────────────────────
const STEP_NAMES = Object.freeze({
  analyze: '요청 분석', plan: '작업 계획', execute: 'Tool 실행', judge: '제약 판단', respond: '응답 작성',
});

const DECISION_NAMES = Object.freeze({
  intent: '의도 분류', clarify: '되묻기', ignore_location: '일본 밖 위치 무시', drop_ungrounded: '근거 없는 조건 제거',
  follow_up: '이전 조건 이어받기', exclude_previous: '이전 추천 제외', extend_stay: '체류 연장', kinds_mode: '장소 종류 해석',
  intent_override: '의도 보정', fixed_answer: '고정 안내로 응답', answer_fallback: '응답 LLM 실패 → 판단 결과로 응답',
  answer_guard: '답변 시각 검증',
});

const STRATEGY_NAMES = Object.freeze({
  indoor: '실내로 다시 검색', replace: '후보 교체', reduce: '곳 수 줄이기', radius: '반경 넓히기',
});

// ── 답변 상태 배지 (5-4 · 7-1) — 색 + 기호 + 글자 ──────────────────────
const STATUS_BADGE = Object.freeze({
  ok: { text: '✓ ok', cls: 'b-ok' },
  clarify: { text: '? clarify', cls: 'b-unknown' },
  infeasible: { text: '✕ infeasible', cls: 'b-warn' },
  rate_limited: { text: '⏳ rate_limited', cls: 'b-warn' },
  setup_required: { text: '⚙ setup_required', cls: 'b-no' },
  error: { text: '! error', cls: 'b-no' },
});

// 답변 문구가 비었을 때 상태별 기본 문구 (5-2 ④-1)
const STATUS_DEFAULT_ANSWER = Object.freeze({
  ok: '답변을 받았습니다.',
  clarify: '위치나 돌아갈 시각을 조금 더 알려 주세요.',
  infeasible: '조건에 맞는 코스를 찾지 못했습니다. 조건을 바꿔 다시 요청해 주세요.',
  rate_limited: '호출 한도에 닿았습니다. 잠시 뒤 다시 시도해 주세요.',
  setup_required: '설정 확인이 필요합니다.',
  error: '요청을 처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요.',
});

// 계획 장소 종류 (9-2 ⑤)
const KIND_NAMES = Object.freeze({
  spot: { text: '관광', cls: 'b-spot' },
  restaurant: { text: '식사', cls: 'b-meal' },
  activity: { text: '놀거리', cls: 'b-act' },
});
