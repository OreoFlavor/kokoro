"""judge.py 단위 시험 — LLM · 외부 API 없이 계산만 확인한다 (F3008)

실행 (backend 폴더에서):
    python -m tests.test_judge
pytest 없이 돈다. 실패하면 AssertionError 와 함께 멈춘다.
"""
from app.agent.judge import (budget_upper_jpy, filter_candidates, hm_to_min, judge, judge_shops,
                             latest_departures, min_to_hm, shop_open_ranges, stay_min)

NOW = hm_to_min("15:00")


def place(pid, hours, types=("museum",), indoor=True, closed=False, ok=True):
    return {"place_id": pid, "name": pid, "types": list(types), "indoor": indoor, "detail_ok": ok,
            "open_hours": hours, "closed_that_day": closed if hours is not None else None}


def walks_all(points, minutes=10):
    return {(a, b): minutes for a in points for b in points if a != b}


def test_time_helpers():
    assert hm_to_min("09:30") == 570 and hm_to_min("25:00") == 1500
    assert min_to_hm(570) == "09:30" and min_to_hm(1450) == "24:10"
    assert stay_min(["museum"]) == 60 and stay_min(["market"]) == 40 and stay_min(["park"]) == 20
    assert stay_min(["tourist_attraction"]) == 30


def test_filter_reasons():
    places = [place("A", [("10:00", "17:00")]),
              place("B", None),                                   # 영업시간 없음 → 판단하지 않음
              place("C", [], closed=True),                         # 휴무
              place("D", [("06:00", "13:00")]),                    # 15시 이후 영업 없음
              place("E", [("10:00", "17:00")], types=["wholesaler"]),
              place("F", [("10:00", "17:00")], ok=False)]          # 상세 실패
    usable, excluded = filter_candidates(places, NOW)
    assert [p["place_id"] for p in usable] == ["A"]
    reasons = {e["place_id"]: e["reason"] for e in excluded}
    assert "영업시간" in reasons["B"] and "휴무" in reasons["C"] and "이후" in reasons["D"]
    assert "유형" in reasons["E"] and "상세" in reasons["F"]


def test_feasible_course_and_times():
    # 15:00 출발 → A(박물관 60분) → B(시장 40분) → 복귀, 도보 모두 10분
    places = [place("A", [("10:00", "17:00")]), place("B", [("09:00", "17:00")], types=["market"])]
    pts = ["O", "A", "B"]
    r = judge(places=places, walks=walks_all(pts), slots=[], now_min=NOW,
              deadline_min=hm_to_min("18:00"), origin="O", return_label="O", counts=[2])
    assert r["feasible"] and r["count"] == 2
    s = r["course"]["stops"]
    # A 먼저: 15:10~16:10, B 16:20~17:00 → 복귀 17:10 / B 먼저: 15:10~15:50, A 16:00~17:00 → 복귀 17:10 (도보 같음)
    assert r["course"]["return_arrive"] == "17:10"
    assert r["course"]["total_walk"] == 30
    assert all(st["depart"] <= "17:00" for st in s)


def test_latest_departure_reverse_calc():
    # 역산: 마지막 장소는 18:00 − 복귀 도보 10 = 17:50, 그 앞은 17:50 − 체류 − 도보
    course = {"stops": [{"stay": 60, "walk_from_prev": 10}, {"stay": 40, "walk_from_prev": 10}], "walk_back": 10}
    latest = latest_departures(course, hm_to_min("18:00"))
    assert [min_to_hm(x) for x in latest] == ["17:00", "17:50"]
    # 폐장도 지켜야 한다: 복귀 19:00 이어도 17시에 닫는 장소는 17:00 보다 늦게 출발할 수 없다
    course = {"stops": [{"stay": 40, "walk_from_prev": 7, "close": hm_to_min("17:00")},
                        {"stay": 60, "walk_from_prev": 7, "close": hm_to_min("17:00")},
                        {"stay": 30, "walk_from_prev": 7, "close": hm_to_min("22:00")}], "walk_back": 8}
    latest = latest_departures(course, hm_to_min("19:00"))
    assert [min_to_hm(x) for x in latest] == ["15:53", "17:00", "18:52"]


def test_closes_and_return_late():
    # 17시 폐장 박물관(60분) — 16:30 이후 도착이면 불가 / 복귀 15:30 은 30분 안에 못 돎
    places = [place("A", [("10:00", "17:00")])]
    r = judge(places=places, walks={("O", "A"): 100, ("A", "O"): 10}, slots=[], now_min=NOW,
              deadline_min=hm_to_min("20:00"), origin="O", return_label="O", counts=[1])
    assert not r["feasible"] and "closes" in r["fail_kinds"]
    r = judge(places=places, walks=walks_all(["O", "A"]), slots=[], now_min=NOW,
              deadline_min=hm_to_min("15:30"), origin="O", return_label="O", counts=[1])
    assert not r["feasible"] and r["fail_kinds"] == ["return_late"]
    assert r["failures"] == {"A": 1}


def test_rain_only_for_outdoor_and_slot_based():
    slots = [{"time": "15:00", "pop": 10}, {"time": "18:00", "pop": 80}]
    park = place("P", [("00:00", "24:00")], types=["park"], indoor=False)   # 20분
    museum = place("M", [("10:00", "22:00")], indoor=True)
    base = dict(walks=walks_all(["O", "P", "M"]), slots=slots, origin="O", return_label="O",
                deadline_min=hm_to_min("23:00"), counts=[1])
    # 15시 구간(10%)에 공원 → 가능 (하루 최대 80%를 쓰지 않는다)
    assert judge(places=[park], now_min=NOW, **base)["feasible"]
    # 18시 구간(80%)에 공원 → 비로 불가, 실내 박물관은 가능
    r = judge(places=[park], now_min=hm_to_min("18:00"), **base)
    assert not r["feasible"] and r["fail_kinds"] == ["rain"]
    assert judge(places=[museum], now_min=hm_to_min("18:00"), **base)["feasible"]


def test_counts_range_prefers_more_places():
    places = [place(x, [("00:00", "24:00")], types=["park"]) for x in "ABC"]   # 각 20분
    r = judge(places=places, walks=walks_all(["O", "A", "B", "C"], 5), slots=[], now_min=NOW,
              deadline_min=hm_to_min("17:00"), origin="O", return_label="O", counts=[3, 2])
    assert r["count"] == 3
    # 시간이 모자라면 범위 안에서 2곳으로 (재계획이 아니라 판단 안에서)
    r = judge(places=places, walks=walks_all(["O", "A", "B", "C"], 5), slots=[], now_min=NOW,
              deadline_min=hm_to_min("16:00"), origin="O", return_label="O", counts=[3, 2])
    assert r["count"] == 2


def test_pool_and_reserve():
    places = [place(x, [("00:00", "24:00")], types=["park"]) for x in "ABCDEF"]
    r = judge(places=places, walks=walks_all(["O", *"ABCDEF"], 5), slots=[], now_min=NOW,
              deadline_min=hm_to_min("23:00"), origin="O", return_label="O", counts=[2])
    assert r["pool"] == list("ABCD") and r["reserve"] == list("EF")


def test_shops():
    assert shop_open_ranges("17:00～翌0:00") == [(1020, 1440)]
    assert shop_open_ranges("火: 11:00～21:00水: 12:00～20:00") is None          # 요일마다 다름 → 해석 안 함
    assert shop_open_ranges("") is None
    assert budget_upper_jpy("2001～3000円") == 3000 and budget_upper_jpy("～500円") == 500
    assert budget_upper_jpy("30001円～") is None
    shops = [{"name": "가", "open_text": "17:00～翌0:00", "budget_name": "3001～4000円"},
             {"name": "나", "open_text": "11:00～21:00", "budget_name": "1001～1500円"},
             {"name": "다", "open_text": "", "budget_name": None}]
    r = judge_shops(shops, at_min=hm_to_min("18:00"), budget_krw=20000, krw_per_jpy=8.35)
    st = {x["name"]: x["status"] for x in r}
    assert st == {"가": "불가", "나": "가능", "다": "판단 불가"}          # 4000엔 ≈ 33,400원 > 2만원
    r = judge_shops(shops[:1], at_min=hm_to_min("18:00"), budget_krw=20000, krw_per_jpy=None)
    assert r[0]["status"] == "판단 불가"                                 # 환율이 없으면 지어내지 않는다


# ── 후보 10곳 · 순서 탐색 (2026-11-20: JUDGE_POOL 4 → 10, 순열 전수 계산 → 깊이 우선 + 가지치기) ──
def _brute_best(places, walks, slots, now_min, deadline_min, k):
    """예전 방식(모든 순열 계산)으로 구한 최소 총 도보 — 탐색 결과와 같은지 비교용"""
    from itertools import permutations
    from app.agent.judge import simulate
    usable, _ = filter_candidates(places, now_min)
    stays = {p["place_id"]: stay_min(p.get("types")) for p in usable}
    best = None
    for order in permutations(usable, k):
        c, f = simulate(order, now_min=now_min, deadline_min=deadline_min, origin="O", return_label="O",
                        walks=walks, slots=slots, stays=stays)
        if c and (best is None or c["total_walk"] < best):
            best = c["total_walk"]
    return best


def test_pool_size_follows_requested_count():
    from app.agent.judge import JUDGE_POOL, pool_size
    assert pool_size([3, 2]) == 4 and pool_size([2]) == 4          # 평소(2~3곳)는 예전처럼 4곳만 조회 · 계산
    assert pool_size([5]) == 6 and pool_size([7, 6, 5]) == 8       # 요청한 가장 큰 수 + 예비 1곳
    assert pool_size([9]) == JUDGE_POOL == 10 and pool_size([12]) == 10


def test_five_places_course():
    # 예전에는 후보를 4곳만 써서 5곳 코스가 늘 불가였다
    places = [place(x, [("09:00", "22:00")]) for x in "ABCDEF"]       # 박물관 60분
    walks = walks_all(["O", *"ABCDEF"], 5)
    r = judge(places=places, walks=walks, slots=[], now_min=NOW, deadline_min=hm_to_min("22:00"),
              origin="O", return_label="O", counts=[5])
    assert r["feasible"] and r["count"] == 5 and len(r["pool"]) == 6
    # 시간이 모자라면 정확히 5곳은 불가 (곳 수를 줄이지 않는다)
    r = judge(places=places, walks=walks, slots=[], now_min=NOW, deadline_min=hm_to_min("19:00"),
              origin="O", return_label="O", counts=[5])
    assert not r["feasible"] and not r["short_of_candidates"]


def test_search_matches_brute_force():
    # 거리가 제각각인 후보 6곳 · 영업시간 섞임 — 탐색이 고른 총 도보가 모든 순열을 계산한 최솟값과 같아야 한다
    import random
    rnd = random.Random(7)
    ids = list("ABCDEF")
    for trial in range(30):
        places = [place(x, [(rnd.choice(["09:00", "15:00", "16:00"]), rnd.choice(["17:00", "18:00", "22:00"]))],
                        types=rnd.choice([("museum",), ("park",), ("cafe",)])) for x in ids]
        pts = ["O", *ids]
        walks = {(a, b): rnd.randint(3, 25) for a in pts for b in pts if a != b}
        deadline = hm_to_min(rnd.choice(["18:00", "19:30", "21:00"]))
        for k in (2, 3, 4):
            r = judge(places=places, walks=walks, slots=[], now_min=NOW, deadline_min=deadline,
                      origin="O", return_label="O", counts=[k])
            # 판단은 pool_size 만큼만 쓰므로 같은 후보로 비교
            from app.agent.judge import pool_size
            usable, _ = filter_candidates(places, NOW)
            pool_ids = [p["place_id"] for p in usable[:pool_size([k])]]
            want = _brute_best([p for p in places if p["place_id"] in pool_ids], walks, [], NOW, deadline, k)
            got = r["course"]["total_walk"] if r["feasible"] else None
            assert got == want, (trial, k, got, want)


def test_ten_candidates_fast():
    # 후보 10곳에서 9곳 코스 — 순열은 360만 가지지만 가지치기로 금방 끝나야 한다
    import time
    places = [place(x, [("00:00", "24:00")], types=["park"]) for x in "ABCDEFGHIJ"]   # 공원 20분
    walks = walks_all(["O", *"ABCDEFGHIJ"], 5)
    t0 = time.perf_counter()
    r = judge(places=places, walks=walks, slots=[], now_min=NOW, deadline_min=hm_to_min("23:00"),
              origin="O", return_label="O", counts=[9])
    took = time.perf_counter() - t0
    assert r["feasible"] and r["count"] == 9 and len(r["pool"]) == 10
    assert took < 3, f"{took:.2f}s"


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"\n{len(tests)}개 통과")
