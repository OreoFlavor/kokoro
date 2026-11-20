"""계획 지도 데이터 확인 (화면설계서 10-1 · 10-5 · NF3007) — FastAPI TestClient + 가짜 응답 모드

실행 (backend 폴더에서):
    python -m tests.check_route

GET /api/plans/{id}/route 가 이름 · 좌표 · 실제 도보 경로(Compute Routes)를 묶어 돌려주는지,
실패해도 200 + warnings 로 끝나는지, 좌표 · 경로를 DB에 남기지 않는지 본다.
DB 는 임시 폴더의 시험 전용 파일을 쓴다 (backend/planner.db 는 건드리지 않는다).
"""
import os
import sqlite3
import tempfile

from app import config

TMP = tempfile.mkdtemp(prefix="check_route_")
DB = os.path.join(TMP, "plans.db")
config.DB_PATH = DB                              # app.main 을 불러오기 전에 바꾼다

import requests                                  # noqa: E402
from fastapi.testclient import TestClient       # noqa: E402

from app.main import app                         # noqa: E402
from app.tools import base as tool_base          # noqa: E402
from app.tools import fake as fake_mode          # noqa: E402
from app.tools import routes as routes_mod       # noqa: E402
from tests.check_agent import check              # noqa: E402
from tests.check_plans import ITEMS_A, plan      # noqa: E402


def decode_polyline(s):
    """Google 인코딩 폴리라인 → [(lat, lng)] (화면의 decodePath 와 같은 계산)"""
    coords, i, lat, lng = [], 0, 0, 0
    while i < len(s):
        vals = []
        for _ in range(2):
            shift = result = 0
            while True:
                b = ord(s[i]) - 63
                i += 1
                result |= (b & 0x1f) << shift
                shift += 5
                if b < 0x20:
                    break
            vals.append(~(result >> 1) if result & 1 else result >> 1)
        lat, lng = lat + vals[0], lng + vals[1]
        coords.append((lat / 1e5, lng / 1e5))
    return coords


def near(a, b):
    return abs(a[0] - b[0]) < 1e-4 and abs(a[1] - b[1]) < 1e-4


def item(pid, arrive, depart, source="google", kind="spot"):
    return {"place_id": pid, "source": source, "kind": kind, "arrive": arrive, "depart": depart}


def main():
    fake_mode.install()
    c = TestClient(app)
    spot = lambda pid: fake_mode.SPOTS[pid][1]      # noqa: E731
    shop = next(s for s in fake_mode.SHOPS if s["id"] == "J_FAKE_001")

    # ── 1) 정상 — 이름 · 좌표 · 경로 · 구간 ─────────────────────────────────
    print("\n[1] 장소 3곳 (Google 2 · HotPepper 1) → 이름 · 좌표 · 실제 도보 경로")
    a = c.post("/api/plans", json=plan("난바 지도", "15:00", "18:00", items=ITEMS_A)).json()
    r = c.get(f"/api/plans/{a['plan_id']}/route")
    out = r.json()
    print("   점:", [(p["seq"], p["name"], p["lat"], p["lng"]) for p in out["points"]])
    print("   구간:", out["legs"], "| warnings:", out["warnings"])
    check(r.status_code == 200 and out["plan"]["title"] == "난바 지도" and out["plan"]["end_time"] == "18:00",
          "계획 머리 정보 (제목 · 날짜 · 시작~복귀)")
    check([p["name"] for p in out["points"]] == ["가짜 미술관 A", "가짜 시장 B", "가짜 이자카야 가"],
          "장소 이름을 다시 조회 (Google 2곳 · HotPepper 1곳)")
    check(near((out["points"][0]["lat"], out["points"][0]["lng"]), spot(fake_mode.MUSEUM_ID))
          and near((out["points"][2]["lat"], out["points"][2]["lng"]), (shop["lat"], shop["lng"])),
          "좌표: Google 은 Place Details location, HotPepper 는 가게 좌표")
    check(out["points"][2]["url"] and out["points"][0]["url"] is None, "식당만 HotPepper 링크")
    p3 = out["points"][2]
    print("   식당 정보:", {k: p3[k] for k in ("genre", "genre_code", "budget_code", "budget_name")})
    check(p3["genre"] == "居酒屋" and p3["genre_code"] == "G001" and p3["budget_code"] == "B003"
          and p3["budget_name"] == "3001～4000円", "식당은 장르(원문 · 코드) · 예산 구간도 (결정 12)")
    check(all(out["points"][k][f] is None for k in (0, 1) for f in ("genre", "genre_code", "budget_code", "budget_name")),
          "Google 장소에는 식당 정보 칸이 비어 있다")
    path = decode_polyline(out["path"] or "")
    check(len(path) >= 2 and near(path[0], spot(fake_mode.MUSEUM_ID)) and near(path[-1], (shop["lat"], shop["lng"])),
          "path 는 인코딩 폴리라인이고 1번 장소 → 마지막 장소")
    check([(lg["from_seq"], lg["to_seq"]) for lg in out["legs"]] == [(1, 2), (2, 3)]
          and all(lg["duration_min"] and lg["distance_m"] for lg in out["legs"]), "구간마다 도보 분 · 거리")
    check(out["warnings"] == [], "정상이면 안내 없음")

    # ── 2) 좌표가 없는 장소는 지도에서만 빼고, 구간은 그 장소를 건너뛴다 ───────
    print("\n[2] 없는 place_id 가 섞임")
    b = c.post("/api/plans", json=plan("일부 없음", "09:00", "12:00", day="2026-12-23", items=[
        item(fake_mode.MUSEUM_ID, "09:10", "09:40"), item("NO_SUCH_PLACE", "09:50", "10:10"),
        item(fake_mode.TOWER_ID, "10:20", "10:50")])).json()
    out = c.get(f"/api/plans/{b['plan_id']}/route").json()
    print("   warnings:", out["warnings"])
    check(len(out["points"]) == 3 and out["points"][1]["lat"] is None, "목록에는 3곳 모두, 빠진 곳은 좌표 None")
    check(out["path"] and [(lg["from_seq"], lg["to_seq"]) for lg in out["legs"]] == [(1, 3)], "경로 · 구간은 좌표가 있는 곳끼리 (1 → 3)")
    check(any("좌표" in w for w in out["warnings"]), "좌표를 못 받은 곳이 있다고 안내")

    # ── 3) 장소 1곳 · 경유지 초과 → path 없음 ────────────────────────────────
    print("\n[3] 장소 1곳 / 12곳 넘음")
    one = c.post("/api/plans", json=plan("한 곳", "09:00", "10:00", day="2026-12-24",
                                         items=[item(fake_mode.MUSEUM_ID, "09:10", "09:40")])).json()
    out = c.get(f"/api/plans/{one['plan_id']}/route").json()
    check(out["path"] is None and out["legs"] == [] and out["warnings"] == [] and len(out["points"]) == 1,
          "1곳이면 경로 없이 점만 (안내 불필요)")
    many = [item(fake_mode.MUSEUM_ID if k % 2 else fake_mode.MARKET_ID, f"{9 + k // 2:02d}:{(k % 2) * 30:02d}",
                 f"{9 + k // 2:02d}:{(k % 2) * 30 + 20:02d}") for k in range(13)]
    m = c.post("/api/plans", json=plan("열세 곳", "09:00", "16:00", day="2026-12-25", items=many)).json()
    calls = []
    orig = requests.request
    requests.request = lambda *a_, **k_: (calls.append(a_[1]), orig(*a_, **k_))[1]
    out = c.get(f"/api/plans/{m['plan_id']}/route").json()
    requests.request = orig
    print("   warnings:", out["warnings"])
    check(out["path"] is None and out["legs"] == [] and len(out["points"]) == 13
          and not any(u.endswith("computeRoutes") for u in calls),
          "경유지가 10곳을 넘으면 Compute Routes 를 부르지 않음 (Essentials 등급 유지)")
    check(any("직선" in w for w in out["warnings"]), "순서만 직선으로 표시한다고 안내")

    # ── 4) 경로 API 실패 → 200 + path None + 사유 (원문 · 키 없음) ──────────────
    print("\n[4] Compute Routes 실패")
    tool_base.clear_cache()
    real = routes_mod._google
    routes_mod._google = lambda *a_, **k_: (None, {"ok": False, "error": {"code": "RATE_LIMIT", "message": "quota"}})
    r = c.get(f"/api/plans/{a['plan_id']}/route")
    routes_mod._google = real
    out = r.json()
    print("   warnings:", out["warnings"])
    check(r.status_code == 200 and out["path"] is None and out["legs"] == [] and len(out["points"]) == 3,
          "경로만 실패하면 200, path None · 점은 그대로")
    check(any("한도" in w for w in out["warnings"]) and "quota" not in str(out), "사유는 정해 둔 문장 (원문 숨김)")

    print("\n[5] Google 키가 틀림")
    tool_base.clear_cache()
    os.environ[config.GOOGLE_KEY_NAME] = "WRONG-KEY"
    r = c.get(f"/api/plans/{a['plan_id']}/route")
    os.environ[config.GOOGLE_KEY_NAME] = fake_mode.FAKE_KEY
    out = r.json()
    print("   warnings:", out["warnings"])
    check(r.status_code == 200 and out["path"] is None and out["points"][0]["lat"] is None
          and out["points"][2]["lat"] is not None, "Google 장소는 좌표 없음, HotPepper 가게는 그대로, 200")
    check("WRONG-KEY" not in str(out), "응답에 키가 없음 (NF3002)")

    # ── 6) 캐시 · 404 · 저장하지 않음 ────────────────────────────────────────
    print("\n[6] 캐시 · 없는 계획 · 저장 안 함")
    tool_base.clear_cache()
    c.get(f"/api/plans/{a['plan_id']}/route")
    calls.clear()
    requests.request = lambda *a_, **k_: (calls.append(a_[1]), orig(*a_, **k_))[1]
    c.get(f"/api/plans/{a['plan_id']}/route")
    requests.request = orig
    check(calls == [], "같은 계획을 다시 열면 1시간 캐시에서 (Google 호출 0회)")
    r = c.get("/api/plans/999999/route")
    check(r.status_code == 404 and r.json()["detail"] == "그런 코스 계획이 없습니다.", "없는 계획은 404")
    with sqlite3.connect(DB) as con:
        cols = [row[1] for t in ("plans", "plan_items") for row in con.execute(f"PRAGMA table_info({t})")]
        dump = " ".join(str(v) for t in ("plans", "plan_items") for row in con.execute(f"SELECT * FROM {t}") for v in row)
    check(not set(cols) & {"lat", "lng", "path", "polyline", "name"}, f"plans · plan_items 에 좌표 · 경로 칸이 없다: {cols}")
    check(not any(w in dump for w in ("34.66", "135.50", "가짜 미술관")), "DB 내용에 좌표 · 이름이 없다")

    # ── 7) 출발 · 복귀 지점 (16절 결정 4) ───────────────────────────────────
    print("\n[7] 현재 위치에서 출발 → 장소 2곳 → 난바역 복귀")
    dev = {"lat": 34.6640, "lng": 135.5000}
    e = c.post("/api/plans", json=plan("현재 위치 출발", "15:00", "18:00", day="2026-12-26", items=ITEMS_A[:2],
                                       origin={"kind": "device", **dev},
                                       return_point={"kind": "place", "place_id": fake_mode.STATION_ID})).json()
    out = c.get(f"/api/plans/{e['plan_id']}/route").json()
    print("   출발:", out["origin"], "| 복귀:", out["return_point"])
    print("   구간:", [(lg["from_seq"], lg["to_seq"], lg["duration_min"]) for lg in out["legs"]])
    check(out["origin"]["seq"] == 0 and out["origin"]["kind"] == "device"
          and near((out["origin"]["lat"], out["origin"]["lng"]), (dev["lat"], dev["lng"])),
          "출발 지점: 저장한 현재 위치 좌표 (seq 0)")
    check(out["return_point"]["seq"] == 3 and out["return_point"]["name"] == "가짜 난바역"
          and near((out["return_point"]["lat"], out["return_point"]["lng"]), spot(fake_mode.STATION_ID)),
          "복귀 지점: place_id 로 이름 · 좌표를 다시 받음 (seq = 장소 수 + 1)")
    path = decode_polyline(out["path"] or "")
    check(path and near(path[0], (dev["lat"], dev["lng"])) and near(path[-1], spot(fake_mode.STATION_ID)),
          "경로가 출발 지점에서 시작해 복귀 지점에서 끝남")
    check([(lg["from_seq"], lg["to_seq"]) for lg in out["legs"]] == [(0, 1), (1, 2), (2, 3)],
          "첫 구간(출발 → 1번) · 복귀 구간(마지막 → 복귀)까지 도보 분 · 거리")

    print("\n[8] 지역 중심에서 출발해 같은 곳으로 복귀 · 장소 1곳")
    ctr = {"kind": "area", "lat": 34.6659, "lng": 135.5013}
    f = c.post("/api/plans", json=plan("지역 중심 왕복", "15:00", "17:00", day="2026-12-27", items=ITEMS_A[:1],
                                       origin=ctr, return_point=ctr)).json()
    out = c.get(f"/api/plans/{f['plan_id']}/route").json()
    check(out["origin"]["name"] == "난바 중심" and out["return_point"]["seq"] == 2 and out["path"]
          and [(lg["from_seq"], lg["to_seq"]) for lg in out["legs"]] == [(0, 1), (1, 2)],
          "장소가 1곳이어도 출발 · 복귀가 있으면 왕복 경로를 그림")
    detail = c.get(f"/api/plans/{e['plan_id']}?names=true").json()
    check(detail["origin"]["name"] == "출발 위치 (현재 위치)" and detail["return_point"]["name"] == "가짜 난바역"
          and not detail.get("names_warning"), "계획 상세(names=true)에도 출발 · 복귀 지점 이름")

    # ── 9) 식당 정보 — 예산이 없는 가게 · 가게 조회 실패 (결정 12) ─────────────
    print("\n[9] 예산 없는 식당 · HotPepper 키가 틀림")
    g = c.post("/api/plans", json=plan("카페 들름", "13:00", "15:00", day="2026-12-28", items=[
        item(fake_mode.MUSEUM_ID, "13:10", "13:40"),
        item("J_FAKE_003", "13:50", "14:30", source="hotpepper", kind="restaurant")])).json()
    out = c.get(f"/api/plans/{g['plan_id']}/route").json()
    cafe = out["points"][1]
    detail = c.get(f"/api/plans/{g['plan_id']}?names=true").json()["items"][1]
    print("   카페:", {k: cafe[k] for k in ("genre", "genre_code", "budget_code", "budget_name", "url")})
    check(cafe["genre"] == "カフェ・スイーツ" and cafe["genre_code"] == "G014" and cafe["url"]
          and cafe["budget_code"] is None and cafe["budget_name"] is None,
          "예산이 없는 가게는 예산 칸만 None (화면은 원화를 숨김)")
    check(all(detail[k] == cafe[k] for k in ("genre", "genre_code", "budget_code", "budget_name", "url")),
          "계획 상세(names=true)와 지도가 같은 식당 정보")
    tool_base.clear_cache()
    os.environ[config.HOTPEPPER_KEY_NAME] = "WRONG-KEY"
    r = c.get(f"/api/plans/{g['plan_id']}/route")
    rd = c.get(f"/api/plans/{g['plan_id']}?names=true")
    os.environ[config.HOTPEPPER_KEY_NAME] = fake_mode.FAKE_KEY
    cafe, detail = r.json()["points"][1], rd.json()["items"][1]
    check(r.status_code == 200 and rd.status_code == 200
          and all(x[k] is None for x in (cafe, detail) for k in ("genre", "genre_code", "budget_name", "url"))
          and rd.json()["names_warning"], "가게 조회가 실패해도 200, 식당 정보 칸만 비우고 안내")
    check("WRONG-KEY" not in r.text + rd.text, "응답에 키가 없음 (NF3002)")
    with sqlite3.connect(DB) as con:
        dump = " ".join(str(v) for t in ("plans", "plan_items") for row in con.execute(f"SELECT * FROM {t}") for v in row)
    check(not any(w in dump for w in ("カフェ", "居酒屋", "G014", "円", "fake-hotpepper")), "DB 에 장르 · 예산 · 링크가 없다")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
