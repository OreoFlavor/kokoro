# Tool 정의서 (초안) — 일본 즉흥 도보 플래너

> 제출 산출물 **3) Tool 정의서**의 1일차 초안입니다(요구사항정의서 6장). 지금 `tools.py`에 구현된 내용을 기준으로 썼습니다.
> 산출물 항목: ① Tool별 이름 · 설명 · 입력 파라미터 · 출력 구조 ② 실패 케이스와 처리 방식 ③ 등록 및 확장 방법
> 2일차 구현에서 바뀔 부분은 **🔧 변경 예정**으로 표시했습니다.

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
🔧 변경 예정: 브라우저 현재 위치(좌표)도 받기. 좌표는 사용자 기기가 주는 값이라 모델이 지어낼 걱정이 없음

---

## 2. Tool 명세

### 2-1. `search_spots` — 후보 조회 (F3002)
| 항목 | 내용 |
|---|---|
| 외부 API | Google Places API (New) Text Search · **Pro 등급**(월 5,000회 무료). 영업시간 필드는 넣지 않음 |
| 언제 쓰는가 | 사용자가 한 지역에서 일정을 원하고 **갈 곳을 정하지 않았을 때**. 비 예보가 있으면 `indoor_only=true` |
| 입력 | `area` (지역 표의 이름, 필수), `query` (기본 "관광 명소"), `radius_km` (0.3~2.0, 기본 1.0), `indoor_only` (기본 false) |
| 출력 | `area`, `query`, `spots[]`: `place_id`, `name`(한국어), `lat`, `lng`, `types`, `indoor`, `address` |
| 실패 | 빈 area · 지원 안 하는 지역 · 반경 범위 밖 → `BAD_ARGUMENT` / 결과 없음 → `NO_DATA` |
| 다음 Tool로 | `place_id` → `get_spot_detail`, `get_walking_times` / `lat`, `lng` → `search_restaurants` |
| 비고 | `indoor`는 유형(museum, art_gallery, aquarium, shopping_mall, market 등)으로 판정. "관광 명소"는 24시간 공원이 많아 **종류별 검색어** 권장 |

### 2-2. `get_spot_detail` — 상세정보 조회 (F3003)
| 항목 | 내용 |
|---|---|
| 외부 API | Google Place Details · **Enterprise 등급**(월 1,000회 무료) |
| 언제 쓰는가 | 코스에 넣을 후보가 **그날 몇 시에 여는지, 휴무인지** 확인해야 할 때 (코스 후보만 부름) |
| 입력 | `place_id` (필수), `visit_date` (YYYY-MM-DD, 필수) |
| 출력 | `place_id`, `name`, `rating`, `visit_date`, `open_hours` (예: `[["10:00","17:00"]]`), `closed_that_day`, `weekday_text` |
| 실패 | 빈 place_id · 날짜 형식 → `BAD_ARGUMENT` / 없는 place_id(HTTP 400) → `NOT_FOUND` |
| 판단 규칙 | 자정을 넘기면 `"18:30"~"25:00"`처럼 24를 더함. 24시간 영업은 `00:00~24:00`. **영업시간 정보가 없으면 `open_hours: None`, `closed_that_day: None` → 판단하지 않고 제외** |

### 2-3. `get_walking_times` — 판단용 보조 Tool: 도보 시간 (F3008)
| 항목 | 내용 |
|---|---|
| 외부 API | Google Routes API Route Matrix (`travelMode: WALK`) · **Essentials 등급**(월 10,000회 무료, 요소 1개당 1회) |
| 언제 쓰는가 | 방문 순서와 도착 시각을 계산하려고 **지점 사이 도보 시간**이 필요할 때. 모든 쌍을 한 번에 받으므로 순서를 바꾸는 재계획에서는 다시 부르지 않음 |
| 입력 | `place_ids` (2~10개) |
| 출력 | `mode: "WALK"`, `pairs[]`: `from`, `to`, `walk_min`, `distance_m`(경로 없으면 `None`), `note` |
| 실패 | 2개 미만 · 10개 초과 → `BAD_ARGUMENT` / 계산 결과 없음 → `NO_DATA` |
| 비고 | **일본은 대중교통 경로가 나오지 않음**(TRANSIT 확인: `ZERO_RESULTS` 또는 도보만). 도보 시간만 다룸 |
| 🔧 변경 예정 | 현재 위치 · 복귀 지점을 **좌표**로도 받기 (Route Matrix는 좌표 waypoint 지원) |

### 2-4. `search_restaurants` — 보조 정보 검색: 식당 (F3004)
| 항목 | 내용 |
|---|---|
| 외부 API | HotPepper グルメ API (`format=json`) |
| 언제 쓰는가 | 코스에 **식사를 넣어야 할 때**. search_spots가 준 좌표나 현재 위치를 넘김 |
| 입력 | `lat`, `lng` (필수), `keyword` (일본어 권장, 예: 居酒屋 · ラーメン), `radius_m` (300 · 500 · 1000 · 2000 · 3000) |
| 출력 | `shops[]`: `id`, `name`, `genre`, `open_text`, `close_text`, `budget_text`, `address`, `lat`, `lng`, `url` / `total_available` |
| 🔧 변경 예정 | 예산 판단용으로 `budget.code` · `budget.name`(정해진 17단계 구간, 예: B002 "2001～3000円")을 함께 돌려줌. `budget_text`(average)는 자유 형식이라 화면 표시용으로만 씀 |
| 실패 | 좌표 없음 · 반경 값 오류 → `BAD_ARGUMENT` / 본문 오류 2000 → `INVALID_KEY`, 3000 → `BAD_ARGUMENT` / 결과 없음 → `NO_DATA` |
| 비고 | **오류도 HTTP 200** → 본문 `results.error` 확인. `open_text`는 자유 형식(「火: 11:00～21:00水、木…」, 「翌0:00」)이라 판단 단계 파서가 해석. 해석 못 하면 판단 불가. `close_text`에 광고 문구가 섞일 수 있음 |
| 이용 조건 | 크레딧 표시 필수, **캐시 24시간 안에 갱신**, 제3자 DB 복제 금지 |
| F3004 대응 | 후보(Google Places)와 **다른 출처**. 사용자 확인용 `name` · `address` · `url` 반환. 결과 없음은 `NO_DATA`. HotPepper 가게를 Google 장소와 임의로 같은 곳으로 묶지 않음(Google 평점 등을 붙이지 않음) |

### 2-5. `get_weather` — 판단 · 재계획용 날씨
| 항목 | 내용 |
|---|---|
| 외부 API | OpenWeatherMap 5일 · 3시간 예보 (무료 플랜: 분당 60회, 월 1,000,000회) |
| 언제 쓰는가 | 코스 시간대의 **비 소식**이 판단에 필요할 때 |
| 입력 | `area` (필수), `target_date` (오늘~4일 뒤, 일본 시각) |
| 출력 | `area`, `date`, `precip_prob_max`, `temp_max`, `temp_min`, `slots[]`: `time`, `pop`(%), `desc` / `note`(오늘이면 "남은 시간대만") |
| 실패 | 빈 area · 날짜 형식 → `BAD_ARGUMENT` / 범위 밖 · 그날 예보 없음 → `NO_DATA` / HTTP 401 → `INVALID_KEY`(새 키는 활성화 전) / 429 → `RATE_LIMIT` |
| 판단 규칙 | **`precip_prob_max`(하루 최대)로 판단하지 않음.** 장소에 머무는 시간이 걸친 `slots` 구간의 `pop ≥ 60`이면 실외 불가 |
| 🔧 변경 예정 | 좌표 입력 추가 |
| 이용 조건 | 화면에 "Weather data © OpenWeather" 표기 |

### 2-6. `get_jpy_rate` — 예산 판단용 환율
| 항목 | 내용 |
|---|---|
| 외부 API | 한국은행 ECOS 통계표 `731Y001`, 항목 `0000002`(원/일본엔(100엔)), 일별 |
| 언제 쓰는가 | 사용자가 식사 **상한 금액을 원화로** 말해, 엔화로만 오는 식당 가격대(HotPepper `budget`, Google `priceRange`)와 비교해야 할 때. 단순 환율 질문("지금 엔화 환율 얼마야?")에도 씀 |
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

---

## 4. 등록 및 확장 방법

### 4-1. 등록
```python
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
4. `python tools.py`의 시험 호출에 **정상 · 빈 입력 · 키 없음 · 결과 없음** 네 줄을 추가하고 결과를 확인합니다.
5. 키가 필요하면 `.env.example`에 이름을 추가하고, 이 문서와 README의 출처 · 이용 조건 표를 갱신합니다.

### 4-3. 시험 방법
```bash
python tools.py
```
- 등록된 Tool 목록(이름 · 설명)이 먼저 찍히고, Tool마다 정상 · 실패 결과가 한 줄씩 찍힙니다.
- 마지막 줄의 **TRANSIT 확인**은 Tool이 아니라 설계 확인용입니다. 일본 대중교통 경로가 나오지 않는지(도보만이거나 `ZERO_RESULTS`) 확인합니다.
