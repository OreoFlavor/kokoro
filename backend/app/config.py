"""실행 설정 — 요구사항정의서 1.2 "실행 설정 (API 키, 모델, 재계획 상한, Worker 재시도 상한)"

키 값은 .env 에만 둔다 (NF3001). 이 파일에는 키의 '이름'과 키가 아닌 설정만 적는다.
.env 는 프로젝트 루트에 있다. load_dotenv() 는 이 파일 위치에서 위쪽 폴더로 올라가며 .env 를 찾는다.

키는 import 할 때 읽어 두지 않고 get_key() 로 부를 때마다 읽는다.
Tool 시험에서 키를 잠깐 비우는 방식(os.environ.pop)이 그대로 동작하게 하려는 것이다.
"""
import os

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    """정수 설정. .env 에 없거나 숫자가 아니면 기본값."""
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


# ── API 키 (이름만. 값은 .env) ─────────────────────────────
GOOGLE_KEY_NAME = "GOOGLE_MAPS_API_KEY"      # Places · Routes (서버에서만 쓴다)
MAPS_BROWSER_KEY_NAME = "GOOGLE_MAPS_BROWSER_KEY"   # 지도 화면용 Maps JavaScript API 키 (브라우저에 전달됨 → 리퍼러 · API 제한 필수)
HOTPEPPER_KEY_NAME = "HOTPEPPER_API_KEY"
WEATHER_KEY_NAME = "OPENWEATHER_API_KEY"
ECOS_KEY_NAME = "ECOS_API_KEY"
GMS_KEY_NAME = "GMS_API_KEY"                 # LLM (SSAFY GMS)


def get_key(name: str) -> str | None:
    """키 값을 부를 때마다 읽는다. 비어 있으면 None — 호출하는 쪽이 INVALID_KEY 로 바꾼다."""
    return os.getenv(name) or None


# ── LLM (SSAFY GMS, OpenAI 호환) ────────────────────────────
GMS_BASE_URL = os.getenv("GMS_BASE_URL", "https://gms.ssafy.io/gmsapi/api.openai.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
LLM_TIMEOUT_SEC = _int("LLM_TIMEOUT_SEC", 30)      # 막히면 오래 기다리지 않는다 (예제 step1)
LLM_MAX_RETRIES = _int("LLM_MAX_RETRIES", 1)

# ── Agent ───────────────────────────────────────────────────
MAX_REPLAN = _int("MAX_REPLAN", 3)                 # 재계획 상한 (F3009 · NF3004)
RECURSION_LIMIT = _int("RECURSION_LIMIT", 30)      # LangGraph 이중 안전장치 (정상 최대 약 14단계)
WORKER_MAX_RETRY = _int("WORKER_MAX_RETRY", 2)     # 심화 F3021 Worker 재시도 상한 (필수 구현에서는 안 씀)

# ── Tool ────────────────────────────────────────────────────
TOOL_CACHE_TTL_SEC = _int("TOOL_CACHE_TTL_SEC", 3600)   # 응답 캐시 유효 시간. 0이면 끔 (HotPepper 이용 조건: 24시간 안에 갱신)
TOOL_TIMEOUT_SEC = _int("TOOL_TIMEOUT_SEC", 15)    # 외부 API 한 번의 대기 시간 (1일차 tools.py 의 Google 15초 · 그 밖 10초 중 긴 쪽)

# ── 후보 고르기 ──────────────────────────────────────────────
# 검색 순서(관련도)는 그대로 두되, 평점이나 리뷰 수가 이 값보다 낮은(또는 모르는) 곳은 뒤로 보낸다
SPOT_MIN_RATING = float(os.getenv("SPOT_MIN_RATING", "3.5"))
SPOT_MIN_REVIEWS = _int("SPOT_MIN_REVIEWS", 100)
# 리뷰가 이만큼 넘는 '인기 장소'는 종류마다 1곳만 맨 앞으로 당긴다 (예: 센소지 10만 · 카미나리몬 3.9만 · 신주쿠 교엔 4.6만)
SPOT_POPULAR_REVIEWS = _int("SPOT_POPULAR_REVIEWS", 10000)

# ── 저장소 (SQLite) ─────────────────────────────────────────
# 기본은 backend/planner.db. 시험은 임시 파일을 따로 쓴다.
DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "planner.db"))

# ── 시연 · 화면 개발용 가짜 모드 (.env 에 1 을 넣으면 켜짐. 제출 동작은 0) ──
FAKE_TOOLS = os.getenv("FAKE_TOOLS", "0") == "1"   # 외부 API 대신 가짜 응답 (할당량 · 키 없이 화면 확인)
FAKE_LLM = os.getenv("FAKE_LLM", "0") == "1"       # GMS 대신 가짜 LLM

# ── 서버 ────────────────────────────────────────────────────
CORS_ORIGINS = ["http://localhost:5500", "http://127.0.0.1:5500"]   # frontend 를 띄우는 주소


def get_llm():
    """GMS 에 연결한 ChatOpenAI. 키가 없으면 None (호출하는 쪽이 안내로 바꾼다)."""
    key = get_key(GMS_KEY_NAME)
    if not key:
        return None
    from langchain_openai import ChatOpenAI     # 서버 기동을 가볍게 — 쓸 때만 불러온다
    return ChatOpenAI(model=LLM_MODEL, api_key=key, base_url=GMS_BASE_URL,
                      timeout=LLM_TIMEOUT_SEC, max_retries=LLM_MAX_RETRIES)
