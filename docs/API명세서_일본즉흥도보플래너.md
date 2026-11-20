# API 명세서 — 어쩌다 마주친 일본

작성일: 2026-11-20. 원문 요구사항정의서 6장 산출물 4번. `backend/app/api/*.py`와 `schemas.py`의 현재 계약을 기준으로 작성했다. 전체 필드·기본값·제약은 [OpenAPI 스냅샷](openapi.json)을 함께 제공한다.

## 1. 공통 규칙

- 기본 주소: `http://localhost:8000`. Swagger: `/docs`, OpenAPI: `/openapi.json`.
- JSON 요청은 `Content-Type: application/json`. 별도 성공 envelope 없이 객체 또는 배열을 반환한다.
- 인증/인가 미구현. 로컬 시연용이며 session_id는 대화 구분자이지 인증 토큰이 아니다.
- 허용 프론트 Origin: `http://localhost:5500`, `http://127.0.0.1:5500`.
- 날짜 `YYYY-MM-DD`, 계획 시각 `HH:MM`(00:00~23:59), 생성/수정 일시는 ISO 8601.
- 삭제 성공은 HTTP 204, 응답 본문 없음. 형식 오류는 422. 없는 계획/로그는 404. 구현하지 않은 메서드는 405.
- 대화 처리 결과는 HTTP 200의 `status`로 구별한다. `setup_required`와 `infeasible`을 HTTP 오류로 해석하지 않는다.

## 2. 전체 경로

| 메서드 | 경로 | 요청 | 성공 응답 | 오류 |
|---|---|---|---|---|
| POST | `/api/chat` | ChatIn | 200 ChatOut | 422 |
| POST | `/api/plans` | PlanIn | 201 PlanSaved | 422 |
| GET | `/api/plans` | 없음 | 200 PlanBrief[] | — |
| GET | `/api/plans/{plan_id}` | 정수 ID, names=false | 200 PlanOut | 404·422 |
| PUT | `/api/plans/{plan_id}` | 정수 ID, PlanIn 전체 | 200 PlanSaved | 404·422 |
| DELETE | `/api/plans/{plan_id}` | 정수 ID | 204 | 404·422 |
| GET | `/api/plans/{plan_id}/route` | 정수 ID | 200 PlanRoute | 404·422 |
| GET | `/api/logs` | 없음 | 200 LogSession[] | — |
| GET | `/api/logs/{session_id}` | 문자열 ID | 200 LogEvent[] | 404 |
| DELETE | `/api/logs/{session_id}` | 문자열 ID | 204 | 404 |
| GET | `/api/config` | 없음 | 200 ClientConfig | — |

목록 API에는 페이지네이션·검색 파라미터가 없다. 계획 PATCH와 로그 POST·PUT·PATCH는 제공하지 않는다.

## 3. 대화

### ChatIn

| 필드 | 형식 | 필수/기본 | 제약 |
|---|---|---|---|
| message | string | 필수 | 길이 1~500 |
| session_id | string 또는 null | null | 최대 64자, 영문·숫자·밑줄·하이픈. 없으면 생성 |
| location | `{lat, lng}` 또는 null | null | 위도 -90~90, 경도 -180~180. Agent는 일본 밖 좌표를 사용하지 않음 |
| now | datetime 또는 null | null | 시험·시연 기준 시각. 시간대가 없으면 JST. 없으면 현재 시각 |

```json
{
  "message": "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳",
  "now": "2026-11-21T15:00:00+09:00"
}
```

후속 요청에는 이전 응답의 session_id를 넣는다. 서버 재시작 뒤에는 같은 ID여도 Memory가 남지 않는다.

### ChatOut

| 필드 | 형식 | 의미 |
|---|---|---|
| session_id, status, answer | string | 세션, 처리 상태, 최종 설명 |
| intent | string/null | course·rate·chitchat·help |
| course | Course/null | 확정 코스와 지도 표시 데이터 |
| excluded | Excluded[] | place_id·name(각 null 가능), reason |
| shops | Shop[] | 식당 보조 정보: 이름·주소·링크·장르·예산·판정·사유 |
| trace | TraceItem[] | 이번 요청의 seq·ts·event·payload |
| replan_points | integer[] | trace에서 replan이 발생한 seq |
| warnings | string[] | 출발 가정·실제 검색 기준·미확인 정보 안내 |
| tool_errors | ToolError[] | tool, code, message. 키 값·외부 오류 원문 없음 |
| setup_hint | string/null | 설정 필요 안내 |
| plan_draft | PlanIn/null | 그대로 계획 저장에 쓸 수 있는 초안. 자동 저장 아님 |
| jpy_rate | JpyRate/null | krw_per_jpy, used_date, estimated |

| status | 의미 |
|---|---|
| ok | 정상 응답. 인사·사용법도 포함하므로 course는 null일 수 있음 |
| clarify | 위치·시간 등 누락 조건을 되물음 |
| infeasible | 코스 조건 불충족, 재계획 상한 또는 전략 소진 |
| rate_limited | LLM 또는 필수 Tool 이용 한도 |
| setup_required | LLM/필수 Tool 키 등 설정 확인 필요 |
| error | 그래프 예외·재귀 상한·응답 조립 오류 |

`Course`는 `stops`와 `walk_back`, `return_arrive`, `total_walk`, `return_point`, `origin_point`, `end_point`, `path`를 가진다. stops의 각 `Stop`에는 place_id, name, arrive, depart, stay, walk_from_prev, close, latest_depart, indoor, open_air, night, meal, shop_id, url, address, genre, genre_code, budget_name, summary, lat, lng가 있다. nullable 여부와 기본값은 OpenAPI를 따른다. 시각 단위는 HH:MM, 이동/체류는 분이다. 지도 path는 인코딩 폴리라인이며 조회 실패 시 null이다.

식사 Stop의 place_id는 `hp:가게ID`지만, 저장 초안은 `source=hotpepper`와 접두어 없는 가게 ID를 사용한다. 화면은 직접 문자열을 가공하기보다 `plan_draft`를 저장에 사용한다.

실제 R1 응답은 [01_R1_한번에충족.json](실행로그샘플/01_R1_한번에충족.json)의 response에 있다. 이 샘플은 좌표·경로를 제거한 **응답 요약**이다. 전체 스키마나 완전한 HTTP 응답으로 혼동하지 않는다.

## 4. 계획 저장·수정

### PlanIn

| 필드 | 형식 | 필수/기본 | 제약 |
|---|---|---|---|
| title | string | 필수 | 1~100자 |
| plan_date | date | 필수 | 날짜 |
| start_time, end_time | string | 필수 | HH:MM, end > start |
| area | string/null | null | 최대 50자 |
| source_session_id | string/null | null | 최대 64자 |
| items | PlanItemIn[] | [] | 최대 20개 |
| origin, return_point | PlanPoint/null | null | 출발·복귀 지점 |

`PlanItemIn`: `place_id`(1~300자, 필수), `source`(google/hotpepper, 기본 google), `kind`(spot/restaurant/activity, 기본 spot), `arrive`·`depart`(HH:MM, 필수).

`PlanPoint`: kind가 `place`면 place_id가 필수이고 좌표는 null로 정리한다. kind가 `device` 또는 `area`면 lat·lng가 필수이고 place_id는 null로 정리한다. 장소 이름·주소는 입력 저장 필드가 아니다.

검증 규칙: 장소 출발 ≥ 도착, 첫 도착 ≥ 계획 시작, 다음 도착 ≥ 앞 출발, 마지막 출발 ≤ 계획 종료. 자정을 넘는 계획은 현재 단일 날짜/HH:MM 저장 형식에서 지원하지 않는다. 수정 시 영업시간·실제 도보 가능성을 Agent로 재검증하지 않으며 입력 시각 순서만 검증한다.

```json
{
  "title": "난바 오후 코스",
  "plan_date": "2026-11-21",
  "start_time": "15:00",
  "end_time": "18:00",
  "area": "난바",
  "items": [
    {
      "place_id": "ChIJQVW9eXLnAGARn-pUdRl0w4A",
      "source": "google",
      "kind": "spot",
      "arrive": "15:12",
      "depart": "15:42"
    }
  ]
}
```

POST는 새 계획을 생성한다. PUT은 같은 PlanIn 전체로 교체하며 items도 교체한다. 일부 필드만 보내는 PATCH 방식이 아니다. 응답 `PlanSaved`는 PlanOut에 `overlaps: PlanBrief[]`를 더한다.

시간 겹침은 같은 날짜이고 `기존 시작 < 새 종료 AND 새 시작 < 기존 종료`일 때다. 맞닿는 경계만 있으면 겹침이 아니다. 수정하는 자신의 plan_id는 제외한다. 겹쳐도 저장하고 201(생성) 또는 200(수정)과 overlaps를 반환한다.

## 5. 계획 조회·지도·삭제

- 목록 `PlanBrief[]`: plan_id, title, plan_date, start_time, end_time, area, item_count, created_at, updated_at. 날짜·시작 시각·ID 순.
- 상세 `PlanOut`: PlanIn 필드에 plan_id, created_at, updated_at, names_warning, jpy_rate를 더한다. items는 seq 및 조회용 name·summary·genre·genre_code·budget_code·budget_name·url 필드가 추가된 PlanItemOut이다.
- `?names=false`(기본): 저장값을 반환하며 조회용 이름 등은 null이다. `?names=true`: 외부 API에서 이름 등을 다시 조회한다. 실패해도 저장 계획을 반환하고 names_warning으로 알린다. 식당이 있으면 표시용 환율이 추가될 수 있다.
- 지도 `PlanRoute`: plan(요약), origin, return_point, points, path, legs, warnings, jpy_rate. points에는 seq·ID·출처·종류·시각·이름·좌표·식당 정보가 있다. legs는 from_seq, to_seq, duration_min, distance_m이다. origin은 seq 0, 복귀는 장소 수+1이다. API 실패 시에도 계획이 있으면 200과 warnings, path=null 등을 반환한다. 경로 미확인 시 화면의 점선은 실제 도보 경로가 아니다.
- DELETE는 해당 계획과 plan_items를 삭제한다. source_session_id의 실행 로그나 세션 Memory를 함께 지우지 않는다.

## 6. 실행 로그

`GET /api/logs`는 최근 세션 순의 목록을 반환한다. 각 `LogSession`: session_id, event_count, request_count, first_request, started_at, ended_at.

`GET /api/logs/{session_id}`는 `LogEvent[]`를 DB id 순으로 반환한다. 필드는 id, seq, ts, event, payload다. 같은 세션의 후속 요청 로그도 누적된다. 없는 세션·로깅을 분리한 세션은 404다. 로그 삭제 후 다시 조회해도 404다.

```json
[
  {
    "id": 30,
    "seq": 1,
    "ts": "2026-11-20T17:25:23.932+09:00",
    "event": "session.start",
    "payload": {
      "user": "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳",
      "now": "2026-11-21T15:00:00+09:00",
      "has_location": false,
      "follow_up": false
    }
  }
]
```

위 배열은 형식 설명용 실제 로그 **첫 1건 발췌**다. 전체 R1의 38건은 [실행 로그 샘플](실행로그샘플/01_R1_한번에충족.json)에 있다. 이벤트 종류와 payload는 [Agent 설계서](Agent설계서_일본즉흥도보플래너.md) 6절을 따른다.

## 7. 화면 설정 및 오류

`GET /api/config` → `{"maps_browser_key": null}` 또는 브라우저용 지도 키 문자열. 서버용 Google·GMS·HotPepper·OpenWeather·ECOS 키는 반환하지 않는다. Maps JavaScript 키는 화면 사용을 위해 전달하는 별도 키이므로 HTTP referrer 및 API 제한을 설정한다. 키 값을 문서나 스크린샷에 복사하지 않는다.

404 예시: `{"detail":"그런 코스 계획이 없습니다."}` 또는 `{"detail":"그 세션의 실행 로그가 없습니다."}`.

405 예시: `{"detail":"Method Not Allowed"}`. 로그 수정 API는 없고 DB에서도 UPDATE를 막는다.

422는 `detail` 배열로 loc, type, msg 및 입력 관련 정보를 반환한다. 빈 message, 잘못된 시각, 뒤집힌 계획 시간, 잘못된 좌표 등을 거부한다. 대화 내부의 Tool 오류는 이 형식과 달리 ChatOut.tool_errors에 들어간다.

검증 근거: [HTTP 호출 기록](검증로그/api_http_checks.txt), [FastAPI 문서 화면](images/verify/A1_fastapi_docs.png), [검증 결과](검증결과_일본즉흥도보플래너.md).
