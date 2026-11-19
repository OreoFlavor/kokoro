"""FastAPI 앱 — 라우터를 붙이고, 화면(index.html)이 부를 수 있게 CORS 를 연다 (대화 · 로그 API 는 8단계)

실행 (backend 폴더에서, app 폴더 바깥):
    cd backend
    uvicorn app.main:app --reload

화면은 터미널을 하나 더 열어 frontend 폴더에서 띄운다:
    cd frontend
    python -m http.server 5500      →  http://localhost:5500
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import config
from .api import plans
from .db import init_db

app = FastAPI(title="Japan Walk Planner")
init_db()                      # SQLite 테이블 준비 (backend/planner.db, .env 의 DB_PATH 로 바꿀 수 있음)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS, #브라우저에서는 localhost와 127.0.0.1을 별도로 인식
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(plans.router)