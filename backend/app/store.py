"""계획 저장소 (F3015 · F3016) — SQLite. 라우터는 이 파일의 함수만 안다.

1일차에는 메모리(PLANS dict)였다. 예제 주석대로 SQLite 로 바꿔도 라우터 모양은 그대로 둔다.
장소는 place_id · 가게 id 만 저장한다. 이름은 저장하지 않는다 (NF3007, 이름 다시 조회는 place_names.py).

겹침: 같은 날짜에서 [start, end) 구간이 겹치면 겹친 것으로 본다. 한 계획의 복귀 시각 = 다른 계획의 시작이면 겹치지 않는다.
겹쳐도 저장은 막지 않고, 겹치는 계획 목록을 함께 돌려준다 (F3015).
"""
from datetime import datetime

from .db import POINT_COLS, connect

PLAN_COLS = ("title", "plan_date", "start_time", "end_time", "area", "source_session_id", *POINT_COLS)
ITEM_COLS = ("place_id", "source", "kind", "arrive", "depart")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _brief(row) -> dict:
    return {k: row[k] for k in ("plan_id", "title", "plan_date", "start_time", "end_time", "area",
                                "item_count", "created_at", "updated_at")}


BRIEF_SQL = """
    SELECT p.*, (SELECT COUNT(*) FROM plan_items i WHERE i.plan_id = p.plan_id) AS item_count
      FROM plans p
"""


def _overlaps(con, plan_date: str, start: str, end: str, exclude_id: int | None) -> list[dict]:
    rows = con.execute(BRIEF_SQL + """
         WHERE p.plan_date = ? AND p.start_time < ? AND ? < p.end_time AND p.plan_id IS NOT ?
         ORDER BY p.start_time, p.plan_id""", (plan_date, end, start, exclude_id)).fetchall()
    return [_brief(r) for r in rows]


def _write_items(con, plan_id: int, items: list[dict]):
    con.execute("DELETE FROM plan_items WHERE plan_id = ?", (plan_id,))
    con.executemany(
        "INSERT INTO plan_items (plan_id, seq, place_id, source, kind, arrive, depart) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(plan_id, i, *(it[k] for k in ITEM_COLS)) for i, it in enumerate(items, 1)])


def _read(con, plan_id: int) -> dict | None:
    row = con.execute("SELECT * FROM plans WHERE plan_id = ?", (plan_id,)).fetchone()
    if row is None:
        return None
    items = con.execute("SELECT seq, place_id, source, kind, arrive, depart FROM plan_items "
                        "WHERE plan_id = ? ORDER BY seq", (plan_id,)).fetchall()
    plan = {k: v for k, v in dict(row).items() if k not in POINT_COLS}
    for prefix, key in (("origin", "origin"), ("return", "return_point")):
        pt = {k: row[f"{prefix}_{k}"] for k in ("kind", "place_id", "lat", "lng")}
        plan[key] = pt if pt["kind"] else None
    return {**plan, "items": [dict(r) for r in items]}


def _values(data: dict) -> tuple:
    d = {**data, "plan_date": str(data["plan_date"])}
    for prefix, key in (("origin", "origin"), ("return", "return_point")):
        pt = data.get(key) or {}
        d.update({f"{prefix}_{k}": pt.get(k) for k in ("kind", "place_id", "lat", "lng")})
    return tuple(d.get(k) for k in PLAN_COLS)


def create_plan(data: dict, db_path: str | None = None) -> tuple[dict, list[dict]]:
    """저장하고 (저장한 계획, 겹치는 계획 목록)을 돌려준다."""
    with connect(db_path) as con:
        cur = con.execute(f"INSERT INTO plans ({', '.join(PLAN_COLS)}, created_at) "
                          f"VALUES ({', '.join('?' * (len(PLAN_COLS) + 1))})",
                          (*_values(data), _now()))
        plan_id = cur.lastrowid
        _write_items(con, plan_id, data.get("items") or [])
        plan = _read(con, plan_id)
        return plan, _overlaps(con, plan["plan_date"], plan["start_time"], plan["end_time"], plan_id)


def list_plans(db_path: str | None = None) -> list[dict]:
    """목록 — 날짜 · 시작 시각 순. 핵심 값과 생성 일시."""
    with connect(db_path) as con:
        rows = con.execute(BRIEF_SQL + " ORDER BY p.plan_date, p.start_time, p.plan_id").fetchall()
    return [_brief(r) for r in rows]


def get_plan(plan_id: int, db_path: str | None = None) -> dict | None:
    with connect(db_path) as con:
        return _read(con, plan_id)


def update_plan(plan_id: int, data: dict, db_path: str | None = None) -> tuple[dict, list[dict]] | None:
    """핵심 값 · 장소를 통째로 바꾼다 (PUT). 없는 계획이면 None. 수정 뒤에도 겹침을 알린다."""
    with connect(db_path) as con:
        sets = ", ".join(f"{k} = ?" for k in PLAN_COLS)
        cur = con.execute(f"UPDATE plans SET {sets}, updated_at = ? WHERE plan_id = ?",
                          (*_values(data), _now(), plan_id))
        if cur.rowcount == 0:
            return None
        _write_items(con, plan_id, data.get("items") or [])
        plan = _read(con, plan_id)
        return plan, _overlaps(con, plan["plan_date"], plan["start_time"], plan["end_time"], plan_id)


def delete_plan(plan_id: int, db_path: str | None = None) -> bool:
    with connect(db_path) as con:
        return con.execute("DELETE FROM plans WHERE plan_id = ?", (plan_id,)).rowcount > 0
