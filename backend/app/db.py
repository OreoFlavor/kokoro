"""SQLite 연결 · 테이블 생성 — 6단계에서 events 를 먼저 만들고, 7단계에서 plans · plan_items 를 더한다

연결은 호출마다 새로 연다. FastAPI 의 sync 엔드포인트는 스레드풀에서 돌기 때문에
연결 하나를 스레드끼리 나눠 쓰지 않는다 (sqlite3 의 check_same_thread 문제를 피한다).

events — 실행 로그 (F3013 · F3014)
    id          자동 증가. 저장된 순서 = 발생 순서 (구독자가 받는 즉시 동기로 넣으므로)
    session_id  세션 단위 구분
    seq         버스가 매긴 세션 안 순번 (서버를 다시 켜면 1부터 다시 센다. 순서는 id 로 본다)
    ts          발생 시각 (밀리초, 시간대 포함)
    event       이벤트 이름 (점 표기: step.enter, tool.call …)
    payload     JSON 원문 그대로
    수정 금지 — UPDATE 를 막는 트리거를 둔다. 삭제만 된다 (F3014)
"""
import sqlite3
from contextlib import closing, contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT    NOT NULL,
    seq        INTEGER NOT NULL,
    ts         TEXT    NOT NULL,
    event      TEXT    NOT NULL,
    payload    TEXT    NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, id);
CREATE TRIGGER IF NOT EXISTS events_no_update
BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, '실행 로그는 수정할 수 없습니다');
END;
"""

@contextmanager
def connect(path: str | None = None):
    """with connect() as con: … — 정상 종료면 commit, 예외면 rollback, 끝나면 닫는다.
    테이블은 IF NOT EXISTS 라 열 때마다 확인해도 비용이 작다 (DB 파일을 지워도 다시 만든다)."""
    path = path or config.DB_PATH
    with closing(sqlite3.connect(path, timeout=5)) as con:
        con.row_factory = sqlite3.Row
        con.executescript(SCHEMA)
        with con:
            yield con


def init_db(path: str | None = None):
    """테이블을 미리 만든다 (서버 시작 시). 이미 있으면 그대로 둔다."""
    with connect(path):
        pass
