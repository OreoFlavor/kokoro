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


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"\n{len(tests)}개 통과")
