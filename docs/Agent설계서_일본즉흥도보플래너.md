# Agent 설계서 — 어쩌다 마주친 일본

작성일: 2026-11-20. 원문 요구사항정의서 2.4·2.5·6장과 현재 `backend/app` 구현을 대조한 제출 문서다. 설계 의도와 구현이 다른 부분은 숨기지 않고 명시한다. 심화 F3020~F3023은 적용하지 않았다.

## 1. 구성과 책임

| 영역 | 구현 파일 (`backend/app/` 기준) | 책임 |
|---|---|---|
| 대화 API | `api/chat.py`, `schemas.py` | 입력 검증, 세션 ID, 요청별 trace 수집, 화면 응답 및 저장 초안 생성 |
| 메인 Agent | `agent/graph.py`, `agent/nodes.py`, `agent/state.py` | 분석 → 계획 → 실행 → 판단 → 응답, 조건부 분기 및 재계획 |
| LLM | `agent/llm.py`, `agent/prompts.py` | 요청을 Analysis 형식으로 분석하고 확인된 사실을 문장으로 표현 |
| 계산 | `agent/judge.py` | 시각·영업시간·비·예산 비교, 순서 탐색, 복귀 기준 역산 |
| Tool | `tools/registry.py`, `tools/base.py`, 개별 API 모듈 | 6개 외부 API Tool 등록, 공통 성공/실패 형식, 응답 캐시 |
| Memory | `agent/memory.py` | 세션별 요약만 프로세스 메모리에 보관 |
| 이벤트 | `events/bus.py` | 발행·구독, 세션 순번, 요청별 수집, 구독자 예외 격리 |
| 로깅 Agent | `logging_agent/subscriber.py`, `logging_agent/logs.py` | 이벤트를 SQLite에 저장, 목록·상세·삭제. LLM 없음 |
| 계획 저장 | `store.py`, `db.py`, `api/plans.py` | 계획 CRUD, 동일 날짜의 시간 겹침 안내 |

## 2. 그래프와 단계별 입출력

```mermaid
flowchart TD
    A["analyze: 의도·조건 분석"] -->|"코스 또는 환율 요청"| P["plan: 작업 순서 구성"]
    A -->|"인사·사용법·조건 누락"| R["respond: 응답·Memory 갱신"]
    P -->|"실행할 작업 있음"| E["execute: Tool 호출·통합"]
    P -->|"재계획 전략 없음"| R
    E -->|"코스 판단 가능"| J["judge: 제약 계산"]
    E -->|"치명적 실패·환율 요청"| R
    J -->|"충족 또는 상한"| R
    J -->|"불충족·상한 미만"| P
```

`StateGraph(State)`로 컴파일한다. START는 analyze, respond 다음은 END다. 노드별 변경분을 dict로 반환하고 LangGraph가 상태에 반영한다.

| 단계 | 주요 입력 | 주요 출력 | LLM 사용 |
|---|---|---|---|
| analyze | user, now, location, 이전 memory | intent, conditions, user_conditions, missing, follow_up, changed, resume, avoid | `with_structured_output(Analysis)`로 의도와 조건 추출 |
| plan | intent, conditions, judged, candidates, details, replan_count | plan_steps, strategy, 변경 조건·후보, replan_count, stop_reason | 없음. 규칙으로 순서·전략 결정 |
| execute | plan_steps, conditions, 이전 Tool 결과 | origin, return_point, candidates, details, walks, slots, shops_raw, rate, evidence, tool_errors, fatal | 없음. Tool 레지스트리에서 함수 실행 |
| judge | 후보 상세·도보·날씨·식당·환율, 기준 시각·제약 | judged, feasible, shops, stop_reason | 없음. Python 계산 |
| respond | 판단 결과, 제외 사유, 근거, notes, fatal | facts, answer, memory | 일반 응답에서 사용. 치명적 Tool 오류는 고정 문구 |

### 2.1 분석 및 안전장치

- 의도는 `course`, `rate`, `chitchat`, `help`다. 지원 지역 또는 일본 내 기기 좌표와, 복귀 시각 또는 남은 시간이 코스의 필수 조건이다.
- 조건은 위치·복귀 지점/시각·남은 시간·최소/최대 곳 수·종류·실내 선호·식사·예산 등으로 나눈다. 현재 시각은 JST로 해석한다.
- `ground_conditions`가 원문 근거 없는 추출값을 제거하고 `decision/drop_ungrounded`를 기록한다. 누락 조건은 `missing`으로 두고 Tool 실행 전에 되묻는다.
- 단, “30분 남았는데”를 실제 LLM이 잘못 분석해 되묻기로 끝난 사례가 있다. 이는 올바른 시간 추출의 성공 사례가 아니다([검증 결과](검증결과_일본즉흥도보플래너.md)).

### 2.2 작업 순서와 Tool 사이의 데이터 전달

일반 코스의 `plan_steps`는 다음 순서다.

1. `resolve_points`: `search_spots`로 복귀 장소의 place_id 확보. 현재 위치가 없으면 복귀 지점 또는 지역 중심에서 출발한다고 밝힌다.
2. `search_candidates`: `search_spots`로 종류별 후보 검색. 기본 반경 1km, 관광 명소·사찰 신사·박물관·전망대·시장을 사용한다.
3. `weather`: `get_weather`로 해당 날짜의 3시간 구간 예보 조회.
4. `details`: 후보 place_id와 방문 날짜를 `get_spot_detail`에 전달.
5. `restaurants`: 식사·카페 요청이 있을 때 `search_restaurants`에 위치·키워드 전달.
6. `rate`: 식사 요청과 원화 예산이 함께 있을 때 `get_jpy_rate` 호출.
7. `walking`: 출발·복귀·관광 후보 ID와 식사 후보 좌표를 `get_walking_times`에 전달.

환율 질문은 `rate`만 계획하고 judge를 건너뛴다. “여기 30분 더”는 `resume_points → weather → details → walking`으로 남은 코스를 판단한다. 화면에 식당이 있으면 원화 표시를 위한 환율 조회가 API 응답 조립에서 추가될 수 있다. 이 조회와 지도 폴리라인 조회는 Agent의 6개 Tool 실행 이력과 별개다.

현재 운영 그래프는 **LLM이 분석한 조건에 따라 코드가 Tool을 선택·배치**한다. 과거 `bind_tools()` 선택 시험과 운영 그래프를 혼동하지 않는다. Planner·Worker 심화 구조나 매 단계 LLM 자율 Tool 선택을 구현했다고 주장하지 않는다.

## 3. 판단식과 탐색 한계

시각은 기준 날짜 0시부터 경과한 분으로 변환한다.

- 도착ᵢ = 앞 장소 출발 + 구간 도보 시간
- 출발ᵢ = 도착ᵢ + 체류 시간
- 영업 제약: 개장 ≤ 도착ᵢ, 출발ᵢ ≤ 폐장
- 복귀 제약: 마지막 출발 + 복귀 도보 ≤ 복귀 제한 시각
- 늦어도 출발할 시각ᵢ = 복귀 제한 시각 − 이후 모든 도보 시간 − 이후 장소 체류 시간
- 실외 방문과 겹치는 예보 구간의 강수확률이 60% 이상이면 불가
- 원화 식사 상한 비교: 식당 예산 구간 상한(엔) × 원/엔 환율 ≤ 사용자 상한(원)

체류는 실제 체류 관측값이 아니라 계획용 기본값이다: 박물관 60분, 시장·쇼핑몰 40분, 사찰·신사·카페 30분, 공원·전망대 20분, 식사 60분, 나머지 30분. 대기·혼잡 시간을 실제 값처럼 만들지 않는다. 따라서 추천 시각은 이 체류 가정을 사용한 계획이며 현장 소요시간 보장은 아니다.

판단 후보 수는 `min(10, max(4, 요청 최대 곳 수 + 1))`이다. 후보 순서를 탐색하며 실패 분기를 일찍 제외하고 탐색 노드 수는 200,000으로 제한한다. 이 제한 때문에 모든 외부 후보 전체에 대한 전역 최적해를 보장하지 않는다. 식사는 최대 2개 가게를 후보로 삼아 1곳을 코스에 넣으며, 아침 07:00~10:00·점심 11:00~14:00·저녁 17:00~20:30 도착 조건을 적용한다.

영업시간 미확인 시설은 제외한다. 단, 사찰·신사·거리·공원으로 판정한 야외 명소는 영업시간을 채우지 않고 해당 조건을 생략한 계산임을 밝힌다. 밤 시간대에는 현장 개방 확인을 안내한다. 식당 영업시간 문자열을 해석하지 못하거나 필요한 예산 정보를 얻지 못하면 그 식당을 판단 후보에서 제외한다.

## 4. 재계획과 실패 처리

충족 코스가 없고 상한 미만일 때 plan으로 돌아가 적용 가능한 첫 전략을 선택한다.

| 우선순위 | 전략 | 조건과 변경 | 다시 수행할 단계 |
|---|---|---|---|
| 1 | indoor | 비로 실패했고 아직 실내만 검색하지 않았으면 실내로 전환 | 후보·상세·도보 |
| 2 | replace | 예비 후보가 있고 실패 횟수가 기록된 장소가 있으면 가장 자주 실패한 장소 교체 | 상세·도보 |
| 3 | reduce | **현재 구현:** count_exact가 false이고 최소 곳 수가 1보다 크면 최소값 1 감소 | Tool 없이 재판단 |
| 4 | radius | 반경이 2km 미만이면 0.5km 확대 | 후보·상세·도보 |

**미해결 차이:** 설계는 사용자가 곳 수를 말하지 않았을 때만 reduce를 허용한다. 구현은 범위 지정 “2~3곳”도 `count_exact=false`로 취급하여 1곳으로 줄인다. R2는 이 문제가 드러난 사례이므로 ‘원래 요청 충족’으로 판정하지 않는다. 현재 문서 작업에서 실행 코드는 수정하지 않았다.

실제 전략을 적용할 때만 `replan_count`가 증가한다. 초기 계획은 0회다. 기본 `MAX_REPLAN=3`, `RECURSION_LIMIT=30`이다. judge에서 상한을 판단하며 적용할 전략이 없으면 남은 횟수와 관계없이 `no_strategy`로 끝낸다. 그래프 재귀 상한이나 예외도 안내 응답으로 바꾼다.

필수 데이터 호출의 키 오류·한도 오류는 재계획으로 해결하지 않는다. 다만 보조 식당 조회 실패는 식당을 빼고 나머지 코스로 계속할 수 있다(R4). 따라서 ‘모든 INVALID_KEY는 전체 실행 중단’은 아니다. 응답 LLM 실패 시 facts로 대체하며, 답변에 근거 없는 시각이 있으면 `answer_guard`가 판단 사실로 대체한다.

## 5. 캐시와 Memory

| 구분 | 내용 | 수명·범위 |
|---|---|---|
| 요청 내 State cache | Tool 이름+정렬된 인자별 결과 | 한 요청의 재계획 동안 재사용. 이 경로는 새로운 tool.call 이벤트를 발행하지 않음 |
| Tool 공통 캐시 | 같은 이름·입력의 성공 응답만 저장 | 프로세스 메모리, 기본 3,600초. 여기서 반환되면 이벤트에 0ms가 찍힐 수 있음 |
| 화면 환율 캐시 | 표시용 환율 | `jpy_rate.py`의 날짜 기준 관리 |
| 세션 Memory | 사용자 조건, 코스 요약, 출발·복귀 지점, 추천했던 ID, 최근 대화 | 프로세스 메모리, 최대 500세션·최근 3턴, 재시작 시 소멸 |

Memory에는 Tool 응답 전체, 상세·도보 원문, 식당 목록, State cache를 넣지 않는다. 허용 키는 `conditions`, `course`, `origin`, `return_point`, `turns`, `last_intent`, `course_feasible`, `updated_at`, `shown`이다. 코스 요약에는 이름·시각 등이 포함되므로 ‘ID만 기억한다’는 표현은 `shown` 목록과 영구 계획 저장에 한정한다.

동일 session_id의 후속 요청은 이전 조건에 명시된 변경만 합친다. 복귀 시각 변경 시 이전 duration_min을 비우고, 새 지역이면 이전 복귀 장소를 무조건 이어받지 않는다. “다른 곳”은 추천했던 place_id를 제외한다. 재계획이 바꾼 반경·실내 조건을 사용자 원래 조건으로 오인해 저장하지 않도록 `user_conditions`를 따로 보관한다. 저장 계획/로그 삭제와 Memory 초기화는 별개다.

## 6. 이벤트와 로깅 Agent

```mermaid
flowchart TD
    M["메인 Agent"] -->|"emit"| B["EventBus"]
    B -->|"요청별 collect"| T["대화 응답 trace"]
    B -->|"subscribe"| L["LoggingAgent"]
    L -->|"동기 INSERT"| D["SQLite events"]
    D --> Q["로그 조회·삭제 API"]
```

메인 Agent는 로깅 구현을 import하지 않는다. `main.py`에서 `LoggingAgent().attach(BUS)`로 연결한다. 이벤트 수집·저장에는 LLM을 사용하지 않으며 구독자 오류는 버스에서 격리한다. 별도 프로세스가 아니라 같은 프로세스의 분리된 구독 모듈이다. 동기 저장이므로 저장 지연은 요청 처리 시간에 영향을 줄 수 있다.

공통 필드: `event`, `session_id`, `seq`, `ts`, `payload`. `ts`는 시간대가 포함된 실제 실행 시각이며, 시연용 `now`와 구별한다.

| 이벤트 | payload의 핵심 값 |
|---|---|
| session.start | user, now, has_location, follow_up |
| step.enter | step |
| step.exit | step, duration_ms, ok; 실패 시 error_type; 분석 시 intent·reason |
| tool.call | tool, args |
| tool.result | tool, ok, error_code, duration_ms |
| decision | kind, value, reason: 의도, 조건 제거, 후속 변경, 응답 대체 등 |
| replan | count, strategy, reason |
| session.end | intent, stop_reason, error_type, answer의 앞 80자 |

로깅 Agent는 **발행된 이벤트 payload를 그대로** 저장한다. 그러나 `tool.result` 이벤트 자체에는 Tool 반환 data 전체가 없다. 따라서 실행 로그 샘플의 ‘원문’은 외부 API 원문이 아니라 저장된 이벤트 원문이다. 응답 요약과 함께 보아야 하며, 로그만으로 모든 계산 입력을 재생할 수는 없다.

SQLite events는 `id` 증가 순으로 조회한다. `seq`는 서버 재시작 시 초기화될 수 있다. UPDATE 방지 트리거가 있고 API도 조회·삭제만 제공한다. 로깅 구독 해제 후 응답/trace 정상·저장 로그 404인 증거는 `실행로그샘플/11_로깅Agent분리.json`에 있다.

## 7. 영구 저장과 적용 범위

계획은 `plans`, 방문 순서는 `plan_items`, 로그는 `events`에 저장한다. Google 장소는 place_id, HotPepper는 가게 ID를 저장하고 이름·주소·지도 경로는 조회 시 다시 가져온다. 기기 위치나 자체 지역 중심 좌표는 출발·복귀 지점에 저장될 수 있다. 현재 구현에는 사용자 인증이나 소유권 분리가 없으므로 로컬 시연 범위다.

F3020 이상 징후 평가, F3021 Planner·Worker, F3022 RAG, F3023 Calendar는 미선택·미구현이다. `WORKER_MAX_RETRY` 설정과 관련 라이브러리 설치만으로 심화 구현을 인정하지 않는다.

관련 문서: [Tool 정의서](Tool정의서.md), [API 명세서](API명세서_일본즉흥도보플래너.md), [검증 결과](검증결과_일본즉흥도보플래너.md).
