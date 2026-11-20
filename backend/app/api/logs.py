"""실행 로그 라우터 (F3014) — 목록 · 상세 · 삭제만. 수정(PUT · PATCH) 경로는 두지 않는다.

    GET    /api/logs                 세션 단위 목록 (최근 순)
    GET    /api/logs/{session_id}    그 세션의 실행 로그를 실행 순서대로
    DELETE /api/logs/{session_id}    삭제 → 204
기록을 고칠 수 있으면 관찰의 의미가 사라진다. DB 에도 UPDATE 를 막는 트리거가 있다 (db.py).
"""
from fastapi import APIRouter, HTTPException

from ..logging_agent import delete_session_log, get_session_log, list_sessions
from ..schemas import LogEvent, LogSession

router = APIRouter(prefix="/api/logs", tags=["logs"])
NOT_FOUND = "그 세션의 실행 로그가 없습니다."


@router.get("", response_model=list[LogSession])
def list_logs():
    return list_sessions()


@router.get("/{session_id}", response_model=list[LogEvent])
def get_log(session_id: str):
    rows = get_session_log(session_id)
    if not rows:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return rows


@router.delete("/{session_id}", status_code=204)
def delete_log(session_id: str):
    if delete_session_log(session_id) == 0:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
