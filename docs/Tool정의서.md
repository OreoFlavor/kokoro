# Tool 정의서 (초안) — 어쩌다 마주친 일본

> 제출 산출물 **3) Tool 정의서**입니다(요구사항정의서 6장). `backend/app/tools/`에 구현된 내용을 기준으로 씁니다.
> 산출물 항목: ① Tool별 이름 · 설명 · 입력 파라미터 · 출력 구조 ② 실패 케이스와 처리 방식 ③ 등록 및 확장 방법
> 2026-11-19: 1일차 `tools.py`를 모듈로 나누고, 좌표 입력 · 실제 조회 기준 · 예산 구간 · 응답 캐시 · 가짜 응답 모드를 반영했습니다(1일차의 🔧 변경 예정 모두 반영).
> 2026-11-20: 화면 디자인 검토에서 정한 백엔드 추가 사항을 **"추가 예정"**으로 표시했습니다(2-4 `genre_code`, 2-6 화면 원화 표시, 3-1 `get_shop_names` 필드 · `get_walking_route` 메인 지도용). 작업 목록은 화면 설계서 16-1절. 3-1 `get_shop_names` 필드(작업 C), 2-6 화면 원화 표시(작업 A), 2-4 `genre_code`(작업 B), 3-1 `get_walking_route` 메인 지도용(작업 D)은 **구현됨**(2026-11-20). 이 줄의 "추가 예정" 항목은 모두 구현됐습니다.

| Tool | 파일 | 요구사항 |
|---|---|---|
| `search_spots` | `places.py` | F3002 후보 조회 |
| `get_spot_detail` | `places.py` | F3003 상세정보 조회 |
| `search_restaurants` | `hotpepper.py` | F3004 보조 정보 검색 |
| `get_walking_times` · `get_weather` · `get_jpy_rate` | `routes.py` · `weather.py` · `exchange.py` | F3008 판단용 보조 Tool |
| 공통 | `base.py`(ok · fail · Tool · 캐시), `common.py`(지역 · 좌표 · 날짜), `registry.py`(등록 · catalog), `fake.py`(가짜 응답 모드) | F3001 |

---

## 1. 공통 규약

### 1-1. 응답 형식
```json
// 성공
{"ok": true, "data": { ... 판단에 쓸 값만 ... }}
// 실패
{"ok": false, "error": {"code": "NO_DATA", "message": "사람이 읽을 사유"}}
```
- 모든 Tool은 **예외를 밖으로 던지지 않습니다.** `Tool.run()`이 `TypeError`는 `BAD_ARGUMENT`로, 그 밖의 예외는 `UPSTREAM_ERROR`로 바꿉니다.
- 응답 원본을 통째로 넘기지 않고 **판단에 쓸 값만** 뽑습니다.
- 비어 있는 값은 `""`나 `0`으로 채우지 않고 `None`으로 둡니다.
- 오류 메시지에 **API 키나 키가 든 URL을 넣지 않습니다**(NF3002).

### 1-2. 실패 코드
| 코드 | 뜻 | 대표 원인 | Agent 처리 |
|---|---|---|---|
| `BAD_ARGUMENT` | 입력이 규격과 다름 | 빈 값, 날짜 형식 오류, 지원하지 않는 지역, 반경 범위 밖 | 재계획하지 않음. 실행 흐름 버그로 기록 |
| `INVALID_KEY` | 키 없음 · 틀림 · 권한 없음 | `.env` 누락, Google API 미사용 설정 · IP 제한, 활성화 전 키 | 재계획하지 않고 **설정 안내** |
| `NOT_FOUND` | 찾는 대상이 없음 | 없는 place_id | 그 후보만 제외하고 진행 |
| `NO_DATA` | 조회는 됐지만 결과가 비었음 | 반경 안 결과 없음, 예보 범위 밖 | **재계획 대상**: 검색어 · 반경 변경 |
| `RATE_LIMIT` | 호출 한도 초과 | Google 하루 상한, OpenWeather 분당 한도 | 재계획하지 않고 안내 |
| `UPSTREAM_ERROR` | 외부 API 무응답 · 서버 오류 | 시간 초과, 5xx | 그 Tool만 실패로 기록하고 나머지로 진행 |

### 1-3. 구분
- **외부 API 툴:** 아래 6개 모두 (필수 구현 대상)
- **로컬 서버 API 툴:** 필수 범위에는 없음. 심화에서 RAG 검색(F3022), 일정 조회 · 등록(F3023)을 추가할 수 있음

### 1-4. 지원 지역 표 (`AREAS`)
모델이 좌표를 지어내지 못하게 지역 이름 → 좌표를 고정 표로 둡니다. 표에 없는 이름은 `BAD_ARGUMENT`입니다.
난바, 우메다, 신사이바시, 교토역, 기온, 신주쿠, 시부야, 긴자, 아사쿠사, 하카타, 텐진, 삿포로역

**좌표 입력:** `search_spots` · `get_weather`는 `area` 대신 `lat` · `lng`(브라우저 현재 위치)를, `get_walking_times`는 `origin` · `return_point`에 `{lat, lng}`를 받습니다. 좌표는 사용자 기기가 주는 값만 넘기며 모델이 지어내지 않습니다(스키마 설명에 명시). 둘 중 하나만 있거나 범위 밖이면 `BAD_ARGUMENT`.

**실제 조회 기준 (F3002):** `search_spots` · `get_weather`는 실제로 조회한 중심 좌표와 기준을 `searched`로 돌려줍니다. 지역 이름으로 요청했으면 `by: "area"`이고 `basis_note`에 "미리 정한 중심 좌표로 조회했다"는 사실을 적습니다. 재계획에서 반경을 넓힌 경우는 `searched.radius_km`와 사용자 조건을 비교해 Agent가 답변에서 밝힙니다.

---

## 2. Tool 명세

### 2-1. `search_spots` — 후보 조회 (F3002)
| 항목 | 내용 |
|---|---|
| 외부 API | Google Places API (New) Text Search · **Enterprise 등급**(월 1,000회 무료) — 평점 · 리뷰 수(`rating`, `userRatingCount`)를 받기 때문 (11-19 변경, 이전 Pro). 영업시간 필드는 넣지 않음 |
| 언제 쓰는가 | 사용자가 한 지역(또는 현재 위치)에서 일정을 원하고 **갈 곳을 정하지 않았을 때**. 복귀 지점(예: "난바역")의 place_id를 얻을 때도 씀. 비 예보가 있으면 `indoor_only=true` |
| 입력 | `area` (지역 표의 이름) **또는** `lat` · `lng` (현재 위치, 좌표가 우선), `query` (기본 "관광 명소"), `radius_km` (0.3~2.0, 기본 1.0), `indoor_only` (기본 false), `exclude_food` (기본 true — 복귀 지점을 찾을 때만 false) |
| 출력 | `area`, `query`, `searched`: `lat`, `lng`, `radius_km`, `by`("area" · "coords") / `basis_note` / `food_skipped`(식당 · 장보기 가게라 뺀 수) / `spots[]`: `place_id`, `name`(한국어), `lat`, `lng`, `types`, `indoor`, `address`, `rating`, `reviews` |
| 실패 | area · 좌표 모두 없음 · 지원 안 하는 지역 · 좌표 반쪽 · 반경 범위 밖 → `BAD_ARGUMENT` / 결과 없음 → `NO_DATA` |
| 다음 Tool로 | `place_id` → `get_spot_detail`, `get_walking_times` / `lat`, `lng` → `search_restaurants` |
| 비고 | `indoor`는 유형(museum, art_gallery, aquarium, shopping_mall, market, **cafe · restaurant 등 음식점** 등)으로 판정 (11-19: 카페가 실외로 판정돼 비 오면 빠지던 문제 수정). "관광 명소"는 24시간 공원이 많아 **종류별 검색어** 권장. **식당 · 장보기 가게는 후보에서 뺌**(`*_restaurant`, `food`, `cafe`, `supermarket`, `grocery_store` 등이 있고 `tourist_attraction` · `museum` 같은 관광 유형이 없으면). 2026-11-19 신주쿠 '시장' 검색에 한국 식당 · 슈퍼가 섞여 나와 추가. 일본어 검색어('市場')는 이름에 市場이 든 이자카야가 더 많아 쓰지 않음 |

### 2-2. `get_spot_detail` — 상세정보 조회 (F3003)
| 항목 | 내용 |
|---|---|
| 외부 API | Google Place Details · **Enterprise 등급**(월 1,000회 무료) |
| 언제 쓰는가 | 코스에 넣을 후보가 **그날 몇 시에 여는지, 휴무인지** 확인해야 할 때 (코스 후보만 부름) |
| 입력 | `place_id` (필수), `visit_date` (YYYY-MM-DD, 필수) |
| 출력 | `place_id`, `name`, `rating`, `visit_date`, `open_hours` (예: `[["10:00","17:00"]]`), `closed_that_day`, `weekday_text` |
| 실패 | 빈 place_id · 날짜 형식 → `BAD_ARGUMENT` / 없는 place_id(HTTP 400) → `NOT_FOUND` |
| 판단 규칙 | 자정을 넘기면 `"18:30"~"25:00"`처럼 24를 더함. 24시간 영업은 `00:00~24:00`. **영업시간 정보가 없으면 `open_hours: None`, `closed_that_day: None`** (Tool은 값을 채우지 않음). 판단 단계에서 실내 시설은 제외하고, 사찰 · 신사 · 거리 · 공원(야외 명소)만 '시간 제약 없음'으로 계산하며 답변에 밝힘 (11-19) |

### 2-3. `get_walking_times` — 판단용 보조 Tool: 도보 시간 (F3008)
| 항목 | 내용 |
|---|---|
| 외부 API | Google Routes API Route Matrix (`travelMode: WALK`) · **Essentials 등급**(월 10,000회 무료, 요소 1개당 1회) |
| 언제 쓰는가 | 방문 순서와 도착 시각을 계산하려고 **지점 사이 도보 시간**이 필요할 때. 모든 쌍을 한 번에 받으므로 순서를 바꾸는 재계획에서는 다시 부르지 않음 |
| 입력 | `place_ids` (장소 place_id 목록), `origin` (현재 위치: `{lat, lng}` 또는 place_id, 선택), `return_point` (복귀 지점: place_id 또는 `{lat, lng}`, 선택. `origin`과 같으면 한 지점으로 계산), `extra_points` (place_id 가 없는 지점 `[{label, lat, lng}]` — 코스에 식사를 넣을 때 HotPepper 가게, 이름표 `hp:가게id`). 지점은 합쳐서 2~10곳 |
| 출력 | `mode: "WALK"`, `pairs[]`: `from`, `to`(place_id 또는 좌표 지점은 `"origin"` · `"return"`), `walk_min`, `distance_m`(경로 없으면 `None`) / `points`(계산한 지점 이름표), `return_is_origin`, `note` |
| 실패 | 지점 2곳 미만 · 14곳 초과(2026-11-20 10곳 → 14곳: 출발 · 판단 후보 최대 10곳 · 식사 후보 2곳 · 복귀) · 같은 지점 중복 · 좌표 오류 → `BAD_ARGUMENT` / 계산 결과 없음 → `NO_DATA` / 할당량 초과(HTTP 429) → `RATE_LIMIT` |
| 비고 | **일본은 대중교통 경로가 나오지 않음**(TRANSIT 확인: `ZERO_RESULTS` 또는 도보만). 도보 시간만 다룸. Route Matrix는 지점 수의 제곱만큼 요소를 셈(5곳 = 25요소, 식사 후보 2곳을 더하면 7~8곳 = 49~64요소). 판단 후보 수는 요청한 곳 수에 맞춰 정하므로(`judge.pool_size`: 가장 큰 곳 수 + 1, 최소 4 · 최대 10) 평소 2~3곳 요청은 그대로이고, 9곳 이상 요청이면 최대 14곳 = 196요소 |

### 2-4. `search_restaurants` — 보조 정보 검색: 식당 (F3004)
| 항목 | 내용 |
|---|---|
| 외부 API | HotPepper グルメ API (`format=json`) |
| 언제 쓰는가 | **식사**를 말했을 때(식당 목록 — 그중 영업시간 · 예산을 판단할 수 있는 2곳은 **코스 시간표의 식사 후보**가 됨), 또는 **카페 · 디저트**를 말했을 때(카페 목록, `genre=G014`). 둘 다면 따로 두 번 불러 합침(각 3곳). search_spots가 준 좌표나 현재 위치를 넘김 |
| 입력 | `lat`, `lng` (필수), `keyword` (**일본어만** 넘김 — 한국어면 결과가 비어 Agent가 버림. 예: 居酒屋 · ラーメン), `radius_m` (300 · 500 · 1000 · 2000 · 3000), `genre` (`G014` = カフェ・スイーツ. 장르 마스터 API 로 11-19 확인한 17개 중 지금 쓰는 것) |
| 출력 | `shops[]`: `id`, `name`, `genre`, `open_text`, `close_text`, `budget_code`, `budget_name`, `budget_text`, `address`, `lat`, `lng`, `url`, `catch`(가게 소개 문구 · 일본어, 없으면 장르 소개 문구, 둘 다 없으면 `None`. 화면 한 줄 설명용, 판단에 안 씀) / `total_available`. / `genre_code`(장르 코드, 예: G013 — **구현됨** 2026-11-20). 원문 `genre`는 바꾸지 않고, 화면이 이 코드로 한국어 이름표(`frontend/js/labels.js`의 `GENRE_KO`, 장르 마스터 API 2026-11-20 조회 17개)를 찾아 "라멘 (ラーメン)"처럼 옆에 덧붙임. 표에 없는 코드는 원문만. 대화 응답 `shops[]` · 코스 식사에도 실림(화면 설계서 결정 11 · 작업 B) |
| 예산 | 판단에는 `budget_code` · `budget_name`(정해진 17단계 구간, 예: B002 "2001～3000円")을 씀. `budget_text`(average)는 자유 형식이라 화면 표시용으로만 씀. 없으면 `None` → 판단 불가 |
| 실패 | 좌표 없음 · 반경 값 오류 · 모르는 장르 코드 → `BAD_ARGUMENT` / 본문 오류 2000 → `INVALID_KEY`, 3000 → `BAD_ARGUMENT` / 결과 없음 → `NO_DATA` |
| 비고 | **오류도 HTTP 200** → 본문 `results.error` 확인. `open_text`는 자유 형식(「火: 11:00～21:00水、木…」, 「翌0:00」)이라 판단 단계 파서가 해석. 해석 못 하면 판단 불가. `close_text`에 광고 문구가 섞일 수 있음 |
| 이용 조건 | 크레딧 표시 필수, **캐시 24시간 안에 갱신**, 제3자 DB 복제 금지 |
| F3004 대응 | 후보(Google Places)와 **다른 출처**. 사용자 확인용 `name` · `address` · `url` 반환. 결과 없음은 `NO_DATA`. HotPepper 가게를 Google 장소와 임의로 같은 곳으로 묶지 않음(Google 평점 등을 붙이지 않음) |

### 2-5. `get_weather` — 판단 · 재계획용 날씨
| 항목 | 내용 |
|---|---|
| 외부 API | OpenWeatherMap 5일 · 3시간 예보 (무료 플랜: 분당 60회, 월 1,000,000회) |
| 언제 쓰는가 | 코스 시간대의 **비 소식**이 판단에 필요할 때 |
| 입력 | `area` **또는** `lat` · `lng` (좌표가 우선), `target_date` (필수, 오늘~4일 뒤, 일본 시각) |
| 출력 | `area`, `date`, `searched`: `lat`, `lng`, `by` / `precip_prob_max`, `temp_max`, `temp_min`, `slots[]`: `time`, `pop`(%), `desc` / `note`(오늘이면 "남은 시간대만") |
| 실패 | area · 좌표 모두 없음 · 날짜 형식 → `BAD_ARGUMENT` / 범위 밖 · 그날 예보 없음 → `NO_DATA` / HTTP 401 → `INVALID_KEY`(새 키는 활성화 전) / 429 → `RATE_LIMIT` |
| 판단 규칙 | **`precip_prob_max`(하루 최대)로 판단하지 않음.** 장소에 머무는 시간이 걸친 `slots` 구간의 `pop ≥ 60`이면 실외 불가 |
| 이용 조건 | 화면에 "Weather data © OpenWeather" 표기 |

### 2-6. `get_jpy_rate` — 예산 판단용 환율 (+ 화면 원화 표시)
| 항목 | 내용 |
|---|---|
| 외부 API | 한국은행 ECOS 통계표 `731Y001`, 항목 `0000002`(원/일본엔(100엔)), 일별 |
| 언제 쓰는가 | 사용자가 식사 **상한 금액을 원화로** 말해, 엔화로만 오는 식당 가격대(HotPepper `budget`, Google `priceRange`)와 비교해야 할 때. 단순 환율 질문("지금 엔화 환율 얼마야?")에도 씀. **구현됨 (2026-11-20):** 화면에서 식당 엔 가격 옆에 원화 어림값을 보여 주려고, 식당이 있는 응답에서는 Agent 판단과 상관없이 같은 값을 `{krw_per_jpy, used_date, estimated}`로 싣습니다 — 대화 `ChatOut.jpy_rate`, 계획 상세(`?names=true`) · 계획 지도의 `jpy_rate`. Agent가 이미 받았으면 그 값을 쓰고, 아니면 표시용 함수 `display_rate`(3-1)가 부릅니다. 못 받으면 `null`(응답은 정상). 화면 설계서 16절 결정 10 · 16-1절 작업 A |
| 판단에서 쓰는 곳 | 기획서 4-2 조건 6: 식당 예산 구간 상한(엔) × `krw_per_jpy` ≤ 1인 상한(원) |
| 입력 | `search_date` (선택, 기본 오늘 KST, 미래 불가) |
| 출력 | `krw_per_jpy`, `requested_date`, `used_date`, `estimated`, `note`, `source` |
| 실패 | 날짜 형식 · 미래 → `BAD_ARGUMENT` / `INFO-100` → `INVALID_KEY` / `INFO-200` → `NO_DATA` / `ERROR-3xx` → `BAD_ARGUMENT` / `ERROR-602` → `RATE_LIMIT` |
| 비고 | 오류도 HTTP 200. 주말 · 공휴일이면 최근 10일 중 가장 가까운 영업일 값을 쓰고 `estimated: true`로 밝힘. **키가 URL 경로에 들어가므로 오류에 URL을 남기지 않음** |

---

## 3. Tool로 두지 않는 작업
| 작업 | 맡는 곳 | 이유 |
|---|---|---|
| 도착 · 출발 시각 계산, 제약 판단, 방문 순서 고르기 | 실행 흐름의 judge 단계 (순수 함수) | 모델 판단이 필요 없는 계산. 결과가 항상 같아야 검증할 수 있음 |
| 계획 저장 · 수정 · 삭제 | 실행 흐름 → 저장소 | 사용자가 이미 정한 값을 다룸 |
| HotPepper 영업시간 문자열 해석 | judge 단계의 파서 | 규칙으로 처리 가능. 해석 못 하면 판단 불가 |
| 지역 이름 → 좌표 | `AREAS` 표 | 모델이 좌표를 지어내지 못하게 |
| 화면 표시용 다시 조회 (계획 상세 · 지도) | 아래 3-1의 표시용 함수 (API 라우터가 직접 부름) | Agent의 판단에 쓰지 않음. 저장하지 않은 이름 · 좌표 · 경로를 보여 줄 때만 받음 |

### 3-1. 표시용 함수 (Agent Tool 아님 · `registry.py`에 등록하지 않음)
같은 `ok()` · `fail()` 형식과 실패 코드를 쓰고, `Tool.run()`의 응답 캐시(4-4)를 쓰려고 `Tool`로 감싸기만 합니다(`app/plan_route.py`). 결과는 응답에만 싣고 저장하지 않습니다(NF3007, Google 약관 14.3 · 19.3).

| 함수 | 외부 API · 필드 | 출력 | 쓰는 곳 |
|---|---|---|---|
| `get_place_name(place_id)` (`tools/places.py`) | Place Details `id,displayName,types,location` — displayName이 **Pro**, 나머지는 Essentials라 등급은 Pro 그대로 | `place_id`, `name`, `types`, `lat`, `lng` | 계획 상세(`?names=true`: 이름 · 한 줄 설명), 계획 지도(이름 · 좌표) |
| `get_shop_names(shop_ids)` (`tools/hotpepper.py`) | HotPepper 가게 id 조회(최대 20개 한 번에) | `names`, `catches`, `shops`(`{id: {name, lat, lng, url, genre, genre_code, budget_code, budget_name}}`). `genre`는 장르 이름 원문, 값이 없으면 `None`. **구현됨 (2026-11-20):** `genre` · `genre_code` · `budget_code` · `budget_name`은 계획 화면의 장르 · 예산 · 원화 표시용으로 `PlanItemOut`(`?names=true`) · `RoutePoint`에 그대로 실림(화면 설계서 결정 12 · 작업 C) | 계획 상세, 계획 지도 |
| `display_rate()` (`app/jpy_rate.py`) | `get_jpy_rate`(ECOS)를 그대로 부름. **일본 날짜 단위 캐시**(하루 1번 고시) — 앞 영업일 값을 쓴 추정값(`estimated`)은 `TOOL_CACHE_TTL_SEC`(1시간)만, 실패는 담지 않음. Agent가 받은 값은 `remember()`로 넣어 같은 날 다시 부르지 않음 | `{krw_per_jpy, used_date, estimated}` 또는 `None`(실패 · 예외 — 오류 원문 · URL 없음, NF3002 · NF3003) | 식당이 있는 대화 응답 `ChatOut.jpy_rate`, 식당이 있는 계획 상세(`?names=true`) · 계획 지도 `jpy_rate` (작업 A) |
| `get_walking_route(points)` (`tools/routes.py`) | Routes API **Compute Routes** (`travelMode: WALK`), 필드 마스크 `routes.polyline.encodedPolyline,routes.legs.duration,routes.legs.distanceMeters` → **Essentials 등급**(월 10,000회 무료). 경유지 10곳 이하만(11곳부터 Pro) | `polyline`(인코딩 폴리라인), `legs[]`: `duration_min`, `distance_m` | 계획 지도 `GET /api/plans/{id}/route`. **구현됨 (2026-11-20):** 대화 응답의 메인 지도 경로 `ChatOut.course.path` — `plan_route.walking_path`가 출발 → 장소 → 복귀 중 좌표 있는 지점으로 부름, 경유지 10곳 초과 · 2곳 미만이면 부르지 않음, 실패면 `null`, 계획 지도와 같은 1시간 캐시 (화면 설계서 결정 7 · 작업 D) |

- `get_walking_route` 입력: 지점 목록(`{lat, lng}` 또는 place_id 문자열) 2곳 이상, 순서대로 출발 → 경유 → 도착. 실패: 지점 2곳 미만 · 경유지 10곳 초과 · 좌표 형식 오류 → `BAD_ARGUMENT`, 경로 없음 → `NO_DATA`, 그 밖은 Google 공통 처리(`INVALID_KEY` · `RATE_LIMIT` · `UPSTREAM_ERROR`)
- 판단용 도보 시간은 계속 `get_walking_times`(Route Matrix)가 맡습니다. Compute Routes는 지도에 길 모양을 그릴 때만 부릅니다

---

## 4. 등록 및 확장 방법

### 4-1. 등록
```python
# backend/app/tools/registry.py
TOOLS = {t.name: t for t in [
    Tool(name="search_spots",
         description="사용자가 ... 갈 곳을 정하지 않았을 때 부른다. ...",   # '언제 쓰는지'를 적는다
         parameters={...JSON Schema...},
         func=search_spots),
    ...
]}

def catalog():   # Agent에게 넘기는 것은 이름 · 설명 · 입력 스키마뿐
    return [{"name": t.name, "description": t.description, "parameters": t.parameters}
            for t in TOOLS.values()]
```

### 4-2. 새 Tool 추가 절차
1. 외부 API 호출 함수를 만들고, 성공은 `ok(data)`, 실패는 `fail(code, message)`로 반환합니다. 판단에 쓸 값만 뽑습니다.
2. 실패 코드는 1-2절의 6개 안에서 고릅니다. 꼭 필요하면 하나씩 추가하고 이 문서에 적습니다.
3. `Tool(name, description, parameters, func)`으로 `TOOLS`에 등록합니다. description에는 **기능이 아니라 언제 쓰는지**를 적습니다.
4. `backend/tests/check_tools.py`에 **정상 · 빈 입력 · 키 없음 · 결과 없음** 네 줄을 추가하고, `tools/fake.py`에 그 API의 가짜 응답을 추가합니다.
5. 키가 필요하면 `config.py`에 키 이름 상수를, `.env.example`에 이름을 추가하고, 이 문서와 README의 출처 · 이용 조건 표를 갱신합니다. 키 값은 `config.get_key()`로 부를 때마다 읽습니다.

### 4-3. 시험 방법 (backend 폴더에서)
```bash
python -m tests.check_tools --fake      # 가짜 응답 모드: 키 · 네트워크 없이, 매번 같은 결과
python -m tests.check_tools             # 실제 외부 API (Google 무료 한도 소모)
python -m tests.check_tools --transit   # + 설계 확인: 일본 TRANSIT 경로
```
- 등록된 Tool 목록(이름 · 설명)이 먼저 찍히고, Tool마다 정상 · 실패 결과가 한 줄씩 찍힙니다.
- 이어서 좌표 입력, 실제 조회 기준(`searched` · `basis_note`), 영업시간 없는 장소(가짜 모드), 예산 구간, 응답 캐시를 확인합니다.
- **TRANSIT 확인**은 Tool이 아니라 설계 확인용입니다. 일본 대중교통 경로가 나오지 않는지(도보만이거나 `ZERO_RESULTS`) 확인합니다.

### 4-4. 응답 캐시
- `Tool.run()`이 같은 Tool · 같은 입력의 **성공 응답**을 메모리에 담아 두고 다시 돌려줍니다. 실패는 담지 않습니다(키를 고친 뒤에도 같은 실패가 나오지 않게).
- 유효 시간은 `config.TOOL_CACHE_TTL_SEC`(기본 3600초, 0이면 끔). HotPepper 이용 조건(캐시 24시간 안에 갱신)을 지킵니다. 프로세스 메모리에만 있고 파일 · DB에 쓰지 않습니다.
- 개별 시험은 `set_cache(False)`로 끄고 돌립니다.

### 4-5. 가짜 응답 모드 (`tools/fake.py`)
- 예제 `fake_kobis.py`처럼 `requests.get` · `requests.request`를 가로채 **만든 데이터**를 돌려줍니다. 외부 API 키는 연습용 키로 바꾸고, LLM(GMS) 키는 건드리지 않습니다.
- 실제 응답을 녹화하지 않는 이유: Google은 장소 이름 · 주소의 장기 저장을, HotPepper는 데이터 복제 저장을 이용 조건으로 금지합니다(NF3007).
- 들어 있는 것(모두 난바 근처): 가짜 미술관 A(10~17시, 월요일 휴무) · 가짜 시장 B(9~17시) · 가짜 전망대 C(10~22시) · **가짜 공원 D(영업시간 없음)** · 가짜 난바역, 식당 3곳(장르 코드 G001 · G013 · G014, 1곳은 영업시간 · 예산 없음), 18시 이후 강수확률 80%, 평일만 있는 환율, Compute Routes(지점을 직선으로 이은 진짜 형식의 인코딩 폴리라인, 거리 = 직선 × 1.25).
- 쓰는 곳: Tool 시험, 4단계 Agent 시험, 4.7 대표 시나리오 재현.
