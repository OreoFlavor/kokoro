"""FastAPI 앱 — 대화 · 계획 · 실행 로그 API 세 묶음 (F3017)

    /api/chat    대화 (메인 Agent)               tags=chat
    /api/plans   계획 관리 (SQLite)              tags=plans
    /api/logs    실행 로그 (목록 · 상세 · 삭제)   tags=logs
    /api/config  화면 설정 (지도 화면용 브라우저 키) tags=config
/docs 에서 세 묶음이 따로 보인다.

실행 (backend 폴더에서, app 폴더 바깥):
    cd backend
    uvicorn app.main:app --reload

화면은 터미널을 하나 더 열어 frontend 폴더에서 띄운다:
    cd frontend
    python -m http.server 5500      →  http://localhost:5500

키 · 할당량 없이 화면만 볼 때: .env 에 FAKE_TOOLS=1 (가짜 외부 API), FAKE_LLM=1 (가짜 LLM)
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import config
from .api import chat, client_config, logs, plans
from .db import init_db
from .events import BUS
from .logging_agent import LoggingAgent

if config.FAKE_TOOLS:
    from .tools import fake
    fake.install()

app = FastAPI(title="Japan Walk Planner", description="일본 즉흥 도보 플래너 — 대화 · 계획 관리 · 실행 로그 API")
init_db()                      # SQLite 테이블 준비 (backend/planner.db, .env 의 DB_PATH 로 바꿀 수 있음)
LOGGER = LoggingAgent().attach(BUS)   # 로깅 서브 Agent 연결. 이 줄을 빼도 대화는 그대로 된다 (F3012)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS, #브라우저에서는 localhost와 127.0.0.1을 별도로 인식
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router)
app.include_router(plans.router)
app.include_router(logs.router)
app.include_router(client_config.router)
