"""계획 저장소 확인 (요구사항정의서 4.4 · F3015 · F3016 · NF3007) — FastAPI TestClient + 가짜 응답 모드

실행 (backend 폴더에서):
    python -m tests.check_plans

DB 는 임시 폴더의 시험 전용 파일을 쓴다 (backend/planner.db 는 건드리지 않는다).
장소 이름 다시 조회(?names=true)는 가짜 응답 모드라 외부 API 를 부르지 않는다.
"""
import os
import sqlite3
import tempfile

from app import config

TMP = tempfile.mkdtemp(prefix="check_plans_")
DB = os.path.join(TMP, "plans.db")
config.DB_PATH = DB                              # app.main 을 불러오기 전에 바꾼다 (init_db 가 이 파일에 만든다)

from fastapi.testclient import TestClient       # noqa: E402

from app.main import app                         # noqa: E402
from app.tools import fake as fake_mode          # noqa: E402
from tests.check_agent import check              # noqa: E402

DAY, OTHER_DAY = "2026-12-20", "2026-12-21"


def plan(title, start, end, day=DAY, items=None, **kw):
    return {"title": title, "plan_date": day, "start_time": start, "end_time": end, "area": "난바",
            "items": items if items is not None else [], **kw}


ITEMS_A = [
    {"place_id": fake_mode.MUSEUM_ID, "source": "google", "kind": "spot", "arrive": "15:10", "depart": "15:50"},
    {"place_id": fake_mode.MARKET_ID, "source": "google", "kind": "spot", "arrive": "16:00", "depart": "16:40"},
    {"place_id": "J_FAKE_001", "source": "hotpepper", "kind": "restaurant", "arrive": "17:00", "depart": "17:40"},
]


def main():
    fake_mode.install()
    c = TestClient(app)

    # ── 1) 저장 · 목록 · 상세 (F3015) ─────────────────────────────────────────
    print("\n[1] 저장 · 목록 · 상세")
    r = c.post("/api/plans", json=plan("난바 오후 코스", "15:00", "18:00", items=ITEMS_A, source_session_id="s1"))
    check(r.status_code == 201, f"저장 201 ({r.status_code})")
    a = r.json()
    check(a["created_at"] and a["updated_at"] is None, f"생성 일시가 함께 저장됨: {a['created_at']}")
    check(a["overlaps"] == [], "겹치는 계획 없음 → overlaps 빈 목록")
    check([(i["seq"], i["place_id"], i["arrive"], i["depart"]) for i in a["items"]]
          == [(n, x["place_id"], x["arrive"], x["depart"]) for n, x in enumerate(ITEMS_A, 1)], "장소별 place_id · 도착 · 출발이 순서대로")
    lst = c.get("/api/plans").json()
    row = next(p for p in lst if p["plan_id"] == a["plan_id"])
    check(all(row[k] for k in ("title", "plan_date", "start_time", "end_time", "created_at")) and row["item_count"] == 3,
          f"목록에 핵심 값 · 생성 일시 · 장소 수: {row['plan_date']} {row['start_time']}~{row['end_time']} {row['title']} ({row['item_count']}곳)")
    d = c.get(f"/api/plans/{a['plan_id']}").json()
    check(d["title"] == "난바 오후 코스" and d["created_at"] == a["created_at"] and d["source_session_id"] == "s1",
          "상세에 핵심 값 · 생성 일시 · 만든 세션")

    # ── 2) 겹침 알림 ─────────────────────────────────────────────────────────
    print("\n[2] 같은 날짜에 시간이 겹치면 저장은 하고 알림")
    b = c.post("/api/plans", json=plan("저녁 코스", "17:00", "19:00")).json()
    check(b["plan_id"] and [o["plan_id"] for o in b["overlaps"]] == [a["plan_id"]], "17~19시 → 저장됨 + A(15~18시)와 겹침 알림")
    cc = c.post("/api/plans", json=plan("밤 코스", "18:00", "20:00")).json()
    check([o["plan_id"] for o in cc["overlaps"]] == [b["plan_id"]], "18~20시 → B 와만 겹침 (A 의 복귀 18:00 = 시작이면 겹침 아님)")
    dd = c.post("/api/plans", json=plan("다음 날 코스", "15:00", "18:00", day=OTHER_DAY)).json()
    check(dd["overlaps"] == [], "다른 날짜의 같은 시간은 겹침 아님")
    check(len(c.get("/api/plans").json()) == 4, "겹쳐도 4건 모두 저장됨")

    # ── 3) 이름은 저장하지 않고 다시 조회 (NF3007) ────────────────────────────
    print("\n[3] 장소 이름은 저장하지 않고 상세에서 다시 조회")
    check(all(i["name"] is None for i in d["items"]), "기본 상세에는 이름이 없다 (저장하지 않았으므로)")
    n = c.get(f"/api/plans/{a['plan_id']}?names=true").json()
    print("   다시 조회한 이름:", [i["name"] for i in n["items"]])
    check([i["name"] for i in n["items"]] == ["가짜 미술관 A", "가짜 시장 B", "가짜 이자카야 가"] and not n.get("names_warning"),
          "names=true → Google 2곳 · HotPepper 1곳 이름을 다시 받아 붙임")
    print("   한 줄 설명:", [i["summary"] for i in n["items"]])
    check(n["items"][0]["summary"] and "박물관" in n["items"][0]["summary"] and n["items"][2]["summary"] == "(가짜) 難波駅すぐ 名物串カツ",
          "names=true → 한 줄 설명도 같은 호출로 (Google 유형 · HotPepper 가게 소개 문구)")
    check(all(i.get("summary") is None for i in d["items"]), "기본 상세에는 한 줄 설명도 없다 (저장하지 않음)")
    shop = n["items"][2]
    print("   식당 정보:", {k: shop[k] for k in ("genre", "genre_code", "budget_code", "budget_name", "url")})
    check(shop["genre"] == "居酒屋" and shop["genre_code"] == "G001" and shop["budget_code"] == "B003"
          and shop["budget_name"] == "3001～4000円" and shop["url"].endswith("/J_FAKE_001"),
          "names=true → 식당은 장르(원문 · 코드) · 예산 구간 · 링크도 같은 호출로 (결정 12)")
    check(all(i[k] is None for i in n["items"][:2] for k in ("genre", "genre_code", "budget_code", "budget_name", "url")),
          "Google 장소에는 식당 정보 칸이 비어 있다")
    check(all(i.get(k) is None for i in d["items"] for k in ("genre", "budget_name", "url")),
          "기본 상세에는 식당 정보도 없다 (저장하지 않음)")
    with sqlite3.connect(DB) as con:
        cols = [r[1] for t in ("plans", "plan_items") for r in con.execute(f"PRAGMA table_info({t})")]
        dump = " ".join(str(v) for t in ("plans", "plan_items") for row in con.execute(f"SELECT * FROM {t}") for v in row)
    check(not set(cols) & {"name", "address"}, f"plans · plan_items 에 이름 · 주소 칸이 없다: {cols}")
    check(not any(w in dump for w in ("가짜 미술관", "가짜 시장", "가짜 이자카야", "주소")), "DB 내용에 장소 이름 · 주소가 없다")
    check(not set(cols) & {"genre", "genre_code", "budget_code", "budget_name", "url"}
          and not any(w in dump for w in ("居酒屋", "G001", "B003", "4000円", "fake-hotpepper")),
          "DB 에 식당 장르 · 예산 · 링크를 남기지 않는다 (NF3007)")
    bad = c.post("/api/plans", json=plan("이름 실패", "09:00", "10:00", day="2026-12-22",
                                         items=[{"place_id": "NO_SUCH_PLACE", "arrive": "09:10", "depart": "09:30"}])).json()
    r = c.get(f"/api/plans/{bad['plan_id']}?names=true")
    check(r.status_code == 200 and r.json()["names_warning"] and r.json()["items"][0]["name"] is None,
          "이름 조회가 실패해도 계획은 보여 주고 안내만 붙임")
    c.delete(f"/api/plans/{bad['plan_id']}")

    # ── 4) 수정 (F3016) ──────────────────────────────────────────────────────
    print("\n[4] 수정")
    new_items = ITEMS_A[:1]
    r = c.put(f"/api/plans/{a['plan_id']}", json=plan("난바 짧은 코스", "15:00", "16:30", items=new_items))
    u = r.json()
    check(r.status_code == 200 and u["title"] == "난바 짧은 코스" and u["end_time"] == "16:30" and len(u["items"]) == 1,
          "제목 · 복귀 시각 · 장소 수정")
    check(u["created_at"] == a["created_at"] and u["updated_at"], "생성 일시는 그대로, 수정 일시가 생김")
    check(u["overlaps"] == [], "16:30 으로 줄이자 B(17시~)와 더는 겹치지 않음")
    row = next(p for p in c.get("/api/plans").json() if p["plan_id"] == a["plan_id"])
    check(row["title"] == "난바 짧은 코스" and row["item_count"] == 1, "수정이 목록에 바로 반영")
    u2 = c.put(f"/api/plans/{a['plan_id']}", json=plan("다음 날로 옮김", "16:00", "17:00", day=OTHER_DAY)).json()
    check([o["plan_id"] for o in u2["overlaps"]] == [dd["plan_id"]], "다른 날로 옮겨 겹치면 수정 결과에도 겹침 알림")
    check(c.put("/api/plans/99999", json=plan("x", "10:00", "11:00")).status_code == 404, "없는 계획 수정 → 404")

    # ── 5) 삭제 (F3016) ──────────────────────────────────────────────────────
    print("\n[5] 삭제")
    check(c.delete(f"/api/plans/{b['plan_id']}").status_code == 204, "삭제 → 204")
    check(b["plan_id"] not in [p["plan_id"] for p in c.get("/api/plans").json()], "삭제가 목록에 바로 반영")
    check(c.get(f"/api/plans/{b['plan_id']}").status_code == 404, "지운 계획 상세 → 404")
    check(c.delete(f"/api/plans/{b['plan_id']}").status_code == 404, "다시 삭제 → 404")
    c.delete(f"/api/plans/{a['plan_id']}")
    with sqlite3.connect(DB) as con:
        left = con.execute("SELECT COUNT(*) FROM plan_items WHERE plan_id = ?", (a["plan_id"],)).fetchone()[0]
    check(left == 0, "계획을 지우면 장소 목록(plan_items)도 함께 지워짐")

    # ── 6) 입력 검증 ─────────────────────────────────────────────────────────
    print("\n[6] 잘못된 입력은 저장하지 않음 (422)")
    cases = {
        "복귀가 시작보다 빠름": plan("x", "18:00", "15:00"),
        "시각 형식 틀림(25:00)": plan("x", "15:00", "25:00"),
        "제목 없음": plan("", "15:00", "18:00"),
        "장소 출발 < 도착": plan("x", "15:00", "18:00", items=[{"place_id": "p", "arrive": "16:00", "depart": "15:30"}]),
        "장소가 복귀 뒤": plan("x", "15:00", "18:00", items=[{"place_id": "p", "arrive": "17:30", "depart": "18:30"}]),
        "장소 순서 거꾸로": plan("x", "15:00", "18:00", items=[{"place_id": "p", "arrive": "16:00", "depart": "16:30"},
                                                            {"place_id": "q", "arrive": "15:10", "depart": "15:40"}]),
    }
    before = len(c.get("/api/plans").json())
    for name, body in cases.items():
        check(c.post("/api/plans", json=body).status_code == 422, name)
    check(len(c.get("/api/plans").json()) == before, "검증에 걸린 요청은 저장되지 않음")

    # ── 7) 출발 · 복귀 지점 저장 (16절 결정 4) ───────────────────────────────
    print("\n[7] 출발 · 복귀 지점 저장")
    body = plan("지점 저장", "09:00", "11:00", day="2026-12-28",
                items=[{"place_id": fake_mode.MUSEUM_ID, "arrive": "09:10", "depart": "09:40"}],
                origin={"kind": "device", "lat": 34.6640, "lng": 135.5000},
                return_point={"kind": "place", "place_id": fake_mode.STATION_ID, "lat": 1.0, "lng": 2.0})
    r = c.post("/api/plans", json=body)
    saved = r.json()
    check(r.status_code == 201 and saved["origin"] == {"kind": "device", "place_id": None, "lat": 34.664, "lng": 135.5,
                                                         "name": None},
          "현재 위치 출발: 좌표 저장 (로컬 프로젝트라 저장하기로 함)")
    check(saved["return_point"]["place_id"] == fake_mode.STATION_ID and saved["return_point"]["lat"] is None,
          "Google 장소 복귀 지점: place_id 만, 함께 온 좌표는 버림 (약관 14.3)")
    check(c.get(f"/api/plans/{saved['plan_id']}").json()["origin"]["lat"] == 34.664, "다시 읽어도 그대로")
    for name, pt in [("place 인데 place_id 없음", {"kind": "place"}), ("device 인데 좌표 없음", {"kind": "device"}),
                     ("모르는 종류", {"kind": "home", "lat": 1, "lng": 2})]:
        check(c.post("/api/plans", json={**body, "origin": pt}).status_code == 422, f"검증: {name} → 422")
    no_pts = c.post("/api/plans", json=plan("지점 없음", "12:00", "13:00", day="2026-12-28")).json()
    check(no_pts["origin"] is None and no_pts["return_point"] is None, "지점 없이 저장해도 됨 (기존 형식 그대로)")

    # 기존 DB(지점 칸이 없는 plans 테이블)를 열면 칸을 더하는지
    old = os.path.join(TMP, "old.db")
    with sqlite3.connect(old) as con:
        con.execute("CREATE TABLE plans (plan_id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, "
                    "plan_date TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, area TEXT, "
                    "source_session_id TEXT, created_at TEXT NOT NULL, updated_at TEXT)")
        con.execute("INSERT INTO plans (title, plan_date, start_time, end_time, created_at) "
                    "VALUES ('옛 계획', '2026-12-01', '09:00', '10:00', 'x')")
    from app import store
    old_plan = store.get_plan(1, db_path=old)
    check(old_plan["title"] == "옛 계획" and old_plan["origin"] is None, "기존 DB 를 열면 지점 칸을 더하고 옛 계획은 그대로")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
