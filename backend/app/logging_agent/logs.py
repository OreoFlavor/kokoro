"""실행 로그 조회 · 삭제 (F3014) — 목록 · 상세 · 삭제만 둔다. 수정 함수는 만들지 않는다.

기록을 고칠 수 있으면 관찰의 의미가 사라진다. DB 에도 UPDATE 를 막는 트리거가 있다 (db.py).
API 경로는 8단계에서 이 함수들 위에 붙인다.
"""
import json

from ..db import connect


def list_sessions(db_path: str | None = None) -> list[dict]:
    """세션 단위 목록. 최근에 기록된 세션이 먼저."""
    sql = """
        SELECT e.session_id,
               COUNT(*)  AS event_count,
               MIN(e.ts) AS started_at,
               MAX(e.ts) AS ended_at,
               (SELECT payload FROM events s
                 WHERE s.session_id = e.session_id AND s.event = 'session.start'
                 ORDER BY s.id LIMIT 1) AS first_start,
               SUM(e.event = 'session.start') AS request_count,
               MAX(e.id) AS last_id
          FROM events e
         GROUP BY e.session_id
         ORDER BY last_id DESC
    """
    with connect(db_path) as con:
        rows = con.execute(sql).fetchall()
    out = []
    for r in rows:
        first = json.loads(r["first_start"]) if r["first_start"] else {}
        out.append({"session_id": r["session_id"], "event_count": r["event_count"],
                    "request_count": r["request_count"], "first_request": first.get("user"),
                    "started_at": r["started_at"], "ended_at": r["ended_at"]})
    return out


def get_session_log(session_id: str, db_path: str | None = None) -> list[dict]:
    """특정 세션의 실행 로그를 실행 순서대로. 없는 세션이면 빈 목록."""
    with connect(db_path) as con:
        rows = con.execute("SELECT id, seq, ts, event, payload FROM events WHERE session_id = ? ORDER BY id",
                           (session_id,)).fetchall()
    return [{"id": r["id"], "seq": r["seq"], "ts": r["ts"], "event": r["event"],
             "payload": json.loads(r["payload"])} for r in rows]


def delete_session_log(session_id: str, db_path: str | None = None) -> int:
    """세션의 실행 로그를 지운다. 지운 행 수를 돌려준다 (0이면 없는 세션)."""
    with connect(db_path) as con:
        return con.execute("DELETE FROM events WHERE session_id = ?", (session_id,)).rowcount
