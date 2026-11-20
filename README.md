# 어쩌다 마주친 일본

일본 여행 중 현재 위치와 남은 시간을 입력하면, 외부 API로 영업시간·도보 이동·날씨·식당 정보를 확인하고 복귀 시각에 맞는 도보 코스를 제안하는 Agent 플래너입니다. 생성한 코스는 날짜별로 저장·조회·수정·삭제할 수 있습니다.

Python 3.11 · FastAPI · SQLite · LangGraph/LangChain · HTML/CSS/JavaScript · Vue.js 3(CDN)를 사용합니다. 로컬 시연용이며 인증·사용자별 데이터 접근 제어는 구현하지 않았습니다.

![대표 코스 화면](docs/images/verify/R1_course_screen.png)

## 제출 산출물

원문 `AI코어프로젝트_3회차_요구사항정의서.pdf` 6장(28~30쪽)의 8종 산출물에 대응합니다.

| 번호 | 산출물 | 파일 |
|---|---|---|
| 1 | 요구사항 정의서·기획 검증 | [요구사항 정의서](docs/요구사항정의서_일본즉흥도보플래너.md) |
| 2 | Agent 단계·입출력·재계획·이벤트·Memory | [Agent 설계서](docs/Agent설계서_일본즉흥도보플래너.md) |
| 3 | Tool 입출력·실패·등록·확장 | [Tool 정의서](docs/Tool정의서.md) |
| 4 | 백엔드 API 계약 | [API 명세서](docs/API명세서_일본즉흥도보플래너.md), [OpenAPI](docs/openapi.json) |
| 5 | 확인 항목·시나리오·차이·증빙 | [검증 결과](docs/검증결과_일본즉흥도보플래너.md), [실행 로그 13건](docs/실행로그샘플), [검증 로그](docs/검증로그), [화면 캡처](docs/images/verify) |
| 6 | 셀프 체크리스트 | [셀프체크리스트.xlsx](셀프체크리스트.xlsx) |
| 7 | 구현 소스 | [백엔드](backend/app), [프론트엔드](frontend), [시험 코드](backend/tests) |
| 8 | 개요·실행·기능·키·출처 | 이 README |

추가 설계 자료: [기획서](docs/기획서_일본즉흥도보플래너.md), [화면 설계서](docs/화면설계서_일본즉흥도보플래너.md), [API 가입 가이드](docs/API_가입가이드_일본여행.md).

## 구현 기능과 상태

| 범위 | 구현 내용 |
|---|---|
| F3001~F3004 Tool | 5종 외부 API를 6개 Tool로 래핑. 장소 후보·상세·도보 시간·식당·날씨·환율 |
| F3005~F3011 Agent | 조건 분석, 규칙 기반 계획 수립, Tool 통합, 제약 계산, 최대 3회 재계획, 세션 요약 Memory, 근거를 포함한 응답 |
| F3012~F3014 로깅 | 이벤트 발행과 구독 분리, LLM 없는 SQLite 저장, 로그 목록·상세·삭제. 수정 불가 |
| F3015~F3016 계획 | 날짜·시각·방문 ID 저장, 목록·상세·전체 수정·삭제, 시간 겹침 안내 |
| F3017~F3019 서버·UI | FastAPI, 대화·계획·지도 화면, 실행 이력·재계획·처리 중·오류 안내 |
| F3020~F3023 심화 | 미선택·미구현. 이상 징후 평가, Planner·Worker, RAG, Calendar는 제공하지 않음 |

**알려진 미해결 사항:** “2~3곳”을 재계획에서 1곳까지 줄이는 문제, “30분 남았는데”의 LLM 시간 추출 실패가 있습니다. 따라서 필수 기능 전체 통과로 표시하지 않습니다. 실제 시나리오·원인·수정 필요 사항은 [검증 결과 3절](docs/검증결과_일본즉흥도보플래너.md)에 있습니다. 이번 산출물 정리에서는 실행 코드를 수정하지 않았습니다.

## 실행 방법

Python 3.10 이상이 필요하며 프로젝트는 Python 3.11을 사용했습니다. 아래 명령은 저장소 루트에서 시작하는 Windows PowerShell 기준입니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

이미 `.env`가 있으면 복사 명령을 생략하고 기존 키를 유지합니다. `.env`에 아래 키를 설정합니다. 가상환경 활성화 없이 실행 파일 경로를 직접 사용해도 됩니다.

터미널 1: 백엔드

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

터미널 2: 프론트엔드

```powershell
.\.venv\Scripts\python.exe -m http.server 5500 --bind 127.0.0.1 --directory frontend
```

- 대화: [http://localhost:5500](http://localhost:5500)
- 계획: [http://localhost:5500/plans.html](http://localhost:5500/plans.html)
- Swagger: [http://localhost:8000/docs](http://localhost:8000/docs)
- 시연 시각 고정: `http://localhost:5500/index.html?now=2026-11-21T15:00:00%2B09:00`
- 지도: 저장 계획의 지도 버튼 또는 `map.html?id=계획ID`.

프론트엔드는 같은 호스트의 8000번 포트로 API를 호출합니다. Vue CDN과 외부 API·지도에는 인터넷 연결이 필요합니다. 위치 권한을 허용하지 않아도 지원 지역 이름으로 요청할 수 있습니다. 일본 밖 기기 위치는 코스 출발지로 사용하지 않습니다.

키 없이 화면을 볼 때는 `.env`에 `FAKE_TOOLS=1`, `FAKE_LLM=1`을 설정한 뒤 서버를 다시 실행합니다. 이는 가짜 응답 시연이며 실제 API 검증과 다릅니다. 실제 모드는 두 값을 `0`으로 둡니다. 지도용 키가 없으면 지도 안내와 텍스트 코스를 표시합니다.

기본 DB는 `backend/planner.db`이며 `DB_PATH`로 별도 파일을 지정할 수 있습니다. 검증 시 기존 계획과 섞이지 않게 별도 DB를 사용합니다. 서버를 재시작하면 Memory와 Tool 캐시는 사라지고 SQLite 계획·로그는 남습니다. 계획 저장 형식은 같은 날짜 안의 시각만 지원합니다.

## API 키 발급·설정

| 환경변수 | 발급/설정 요약 |
|---|---|
| GOOGLE_MAPS_API_KEY | [Google Cloud](https://console.cloud.google.com) 프로젝트·결제 설정 후 Places API (New), Routes API 활성화. 서버용 키에 사용할 API 및 환경에 맞는 제한 적용 |
| GOOGLE_MAPS_BROWSER_KEY | 별도 Maps JavaScript API 키. HTTP referrer를 localhost:5500·127.0.0.1:5500으로 제한하고 지도 API만 허용 |
| HOTPEPPER_API_KEY | [Recruit 웹서비스 등록](https://webservice.recruit.co.jp/register/) 후 키 발급 |
| OPENWEATHER_API_KEY | [OpenWeather](https://openweathermap.org) 가입 후 API Keys에서 확인. 5일/3시간 예보 사용 |
| ECOS_API_KEY | [한국은행 ECOS Open API](https://ecos.bok.or.kr/api/) 가입·인증키 신청 |
| GMS_API_KEY | [SSAFY GMS](https://gms.ssafy.io/web/)에서 사용 가능한 키 설정 |
| GMS_BASE_URL | 기본 `https://gms.ssafy.io/gmsapi/api.openai.com/v1` |
| LLM_MODEL | 기본 `gpt-4o-mini` |

자세한 절차는 [가입 가이드](docs/API_가입가이드_일본여행.md), 변수 목록은 [.env.example](.env.example)을 참고합니다. `.env`·DB를 Git에 포함하지 않습니다. 브라우저 키는 지도 로딩에 필요한 공개 클라이언트 설정이며 서버용 키와 분리합니다.

주요 실행 설정: `MAX_REPLAN=3`, `RECURSION_LIMIT=30`, `TOOL_TIMEOUT_SEC=15`, `TOOL_CACHE_TTL_SEC=3600`, `LLM_TIMEOUT_SEC=30`, `LLM_MAX_RETRIES=1`. `WORKER_MAX_RETRY=2`는 심화용 예약 설정으로 현재 사용하지 않습니다.

## 사용 예시

1. “난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳”을 요청합니다.
2. 답변의 도착·출발·늦어도 출발할 시각, 제외 사유 및 실행 과정 패널을 확인합니다.
3. 같은 대화에서 “같은 조건에서 복귀만 19시까지로 바꿔줘”로 조건을 바꿉니다.
4. 계획 저장 버튼으로 저장하고 내 계획에서 조회·수정·삭제합니다. 겹치는 계획은 저장 후 함께 안내합니다.

코스 체류 시간은 계획용 가정입니다. 야외 명소의 영업시간을 확인하지 못한 경우와 밤 방문은 현장에서 개방 여부를 확인해야 합니다. 수정한 계획은 시간 순서만 검증하며 영업시간·도보 가능성을 자동 재검증하지 않습니다.

## 실행 구조

`backend/app/agent`는 분석·계획·실행·판단·응답, `tools`는 외부 API, `events`는 발행/구독, `logging_agent`는 기록, `api`는 chat/plans/logs/config 경로를 담당합니다. `store.py`와 `db.py`는 SQLite 계획·이벤트를 관리합니다. `frontend/index.html`, `plans.html`, `map.html`이 API 응답을 표시합니다.

LLM은 조건 추출과 최종 문장 생성에 사용하고, 작업 순서·재계획 전략·시각 계산은 코드로 처리합니다. 로깅 Agent는 같은 프로세스에서 구독자로 동작하며 LLM을 호출하지 않습니다. 상세 그래프와 상태 필드는 [Agent 설계서](docs/Agent설계서_일본즉흥도보플래너.md)에 있습니다.

## 검증 재현

다음은 외부 API를 호출하지 않는 가짜 응답 기반 점검 예시입니다.

```powershell
cd backend
..\.venv\Scripts\python.exe -m tests.check_agent
..\.venv\Scripts\python.exe -m tests.check_memory
..\.venv\Scripts\python.exe -m tests.check_events
..\.venv\Scripts\python.exe -m tests.check_plans
..\.venv\Scripts\python.exe -m tests.check_api
..\.venv\Scripts\python.exe -m tests.test_judge
..\.venv\Scripts\python.exe -m tests.check_tools --fake
```

`check_tools`를 `--fake` 없이 실행하면 실제 API와 키를 사용합니다. 다른 점검 파일의 실행 옵션은 각 파일 맨 위 설명을 따릅니다. 기존 검증 출력은 12개 시험 파일의 결과이며, `test_judge` 내부에만 13개 개별 시험이 있습니다. 시험 파일 수를 전체 테스트 케이스 수와 혼동하지 않습니다.

실제 대표 요청 13건은 [검증 결과](docs/검증결과_일본즉흥도보플래너.md)에 최종 응답·이벤트·차이·시간과 함께 정리했습니다. 외부 검색과 날씨는 변하므로 과거의 재계획 횟수를 현재 실행에 보장하지 않습니다. 기록된 R1 Agent 처리 시간은 20.582초이며 HTTP 왕복·지도 후처리·화면 렌더 시간은 포함하지 않습니다.

## 외부 데이터 출처·이용 조건

아래는 **2026-11-18~20 기존 기획 조사 기록**을 정리한 내용입니다. 최신 가격·약관을 이번 문서 작업에서 재확인한 것은 아닙니다. 상세 조사 근거는 [요구사항 정의서 2-1절](docs/요구사항정의서_일본즉흥도보플래너.md)과 가입 가이드를 따릅니다.

| API·출처 | 사용 데이터 | 기존 조사에서 확인한 제한·표시·보관 정책 |
|---|---|---|
| [Google Maps Platform](https://developers.google.com/maps) Places·Routes | 장소·영업시간·도보 이동 | SKU별 무료 사용량/과금과 할당량 확인. 기획 기록상 월 무료 Essentials 10,000·Pro 5,000·Enterprise 1,000. Google Maps 출처 표시. 계획은 place_id만 저장하고 장소 이름·주소·Google 좌표·경로는 조회 시 재확보 |
| [HotPepper 웹서비스](https://webservice.recruit.co.jp/) | 식당·장르·예산 구간·영업 문자열 | 수치 한도 미명시, 운영상 제한 가능. `Powered by ホットペッパーグルメ Webサービス` 크레딧/링크 유지. 캐시 24시간 내 갱신, 프로젝트 기본 1시간. 계획에는 가게 ID만 저장 |
| [OpenWeather](https://openweathermap.org/) | 3시간 구간 강수확률·기온 | 기존 조사상 무료 분당 60회·월 1,000,000회. `Weather data © OpenWeather` 출처 표시, ODbL 조건 기록 |
| [한국은행 ECOS](https://ecos.bok.or.kr/api/) | 원/엔 환율 | 기존 공식 답변 조사상 3분 300회 이상 시 30분 제한. 환율 날짜 캐시 사용. `환율: 한국은행 ECOS` 표시. 인증키 유효기간/연장 확인 |

데이터 보관은 계획·Memory·로그를 구분해야 합니다. 영구 계획에는 ID와 일정, 자체 지역/기기 좌표를 저장하지만, Memory 코스 요약에는 이름·시각, 로그에는 사용자 문장과 Tool 인자가 들어갈 수 있습니다. ‘앱 어디에도 이름·좌표를 보관하지 않는다’는 뜻은 아닙니다. DB는 커밋하지 않으며 사용자 위치를 포함한 계획은 삭제 시 해당 계획 데이터와 함께 제거됩니다. 로그와 Memory 삭제는 별개입니다.

### 화면 이름표 출처

`frontend/js/labels.js`의 HotPepper 장르 한국어 이름 17개는 2026-11-20 장르 마스터 API(api_version 1.30) 조회 내용을 바탕으로 직접 붙인 이름입니다. 일본어 원문은 유지하고 한국어를 함께 표시하며, 표에 없는 코드는 원문을 사용합니다. 기존 README의 출처 기록을 유지했습니다.
