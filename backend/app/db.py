"""SQLite 연결 · 테이블 생성 — 6단계 events(실행 로그), 7단계 plans · plan_items(계획)

plans · plan_items — 계획 (F3015 · F3016)
    장소는 place_id(Google) · 가게 id(HotPepper)만 저장한다. 이름 · 주소는 저장하지 않는다 (NF3007 이용 조건)
    출발 · 복귀 지점 (2026-11-20, 화면설계서 16절 결정 4): 종류(device · area · place)와
      place 면 place_id 만, device(현재 위치) · area(지역 중심)면 좌표를 저장한다. Google 장소 좌표는 저장하지 않는다(약관 14.3).
      현재 위치 좌표는 사용자 위치(개인정보)지만 로컬에서만 쓰는 프로젝트라 저장하기로 함 — 계획을 지우면 함께 지워진다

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

CREATE TABLE IF NOT EXISTS plans (
    plan_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title             TEXT NOT NULL,
    plan_date         TEXT NOT NULL,          -- YYYY-MM-DD
    start_time        TEXT NOT NULL,          -- HH:MM
    end_time          TEXT NOT NULL,          -- HH:MM (복귀 시각)
    area              TEXT,
    source_session_id TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT
    -- origin_* · return_* 칸은 POINT_COLS 로 더한다 (기존 DB 에도 같은 방법으로 붙도록)
);
CREATE INDEX IF NOT EXISTS idx_plans_date ON plans(plan_date, start_time);
CREATE TABLE IF NOT EXISTS plan_items (
    plan_id  INTEGER NOT NULL REFERENCES plans(plan_id) ON DELETE CASCADE,
    seq      INTEGER NOT NULL,
    place_id TEXT    NOT NULL,                -- Google place_id 또는 HotPepper 가게 id. 이름 · 주소는 저장하지 않는다 (NF3007)
    source   TEXT    NOT NULL DEFAULT 'google',
    kind     TEXT    NOT NULL DEFAULT 'spot',
    arrive   TEXT    NOT NULL,
    depart   TEXT    NOT NULL,
    PRIMARY KEY (plan_id, seq)
);
"""

# 출발 · 복귀 지점 칸 — 기존 planner.db 에는 없으므로 열 때 없으면 ALTER TABLE 로 더한다
POINT_COLS = {f"{p}_{k}": t for p in ("origin", "return")
              for k, t in (("kind", "TEXT"), ("place_id", "TEXT"), ("lat", "REAL"), ("lng", "REAL"))}


def _migrate(con):
    have = {r[1] for r in con.execute("PRAGMA table_info(plans)")}
    for col, typ in POINT_COLS.items():
        if col not in have:
            con.execute(f"ALTER TABLE plans ADD COLUMN {col} {typ}")


@contextmanager
def connect(path: str | None = None):
    """with connect() as con: … — 정상 종료면 commit, 예외면 rollback, 끝나면 닫는다.
    테이블은 IF NOT EXISTS 라 열 때마다 확인해도 비용이 작다 (DB 파일을 지워도 다시 만든다)."""
    path = path or config.DB_PATH
    with closing(sqlite3.connect(path, timeout=5)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")       # 계획을 지우면 plan_items 도 함께 지운다
        con.executescript(SCHEMA)
        _migrate(con)
        with con:
            yield con


def init_db(path: str | None = None):
    """테이블을 미리 만든다 (서버 시작 시). 이미 있으면 그대로 둔다."""
    with connect(path):
        pass
