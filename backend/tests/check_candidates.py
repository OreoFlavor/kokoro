"""후보 고르기 확인 — 11-19 실제 조회 검토에서 정한 규칙 (가짜 응답 모드)

    ① 기본 검색 종류: 관광 명소 · 사찰 신사 · 박물관 · 전망대 · 시장
    ② 검색 순서는 그대로, 평점 · 리뷰 수가 기준보다 낮거나 모르는 곳은 뒤로 (빼지는 않음)
    ③ 영업시간이 없는 사찰 · 신사 · 거리 · 공원은 '시간 제약 없음'으로 코스에 넣고 답변에 밝힘
    ④ 종류를 번갈아 채움 · 도매시장은 검색 단계에서 제외

실행 (backend 폴더에서):
    python -m tests.check_candidates
"""
from app import config
from app.agent import make_graph, run_agent
from app.agent.fakes import fake_analyze, fake_answer
from app.agent.judge import filter_candidates, judge, meal_places, open_air_kind
from app.agent.memory import SessionMemory
from app.agent.nodes import DEFAULT_KINDS, build_facts, ira, kinds_mode_of, low_signal, promote_popular
from app.tools import fake as fake_mode
from app.tools.hotpepper import search_restaurants
from app.tools.places import is_indoor
from app.tools.base import set_cache
from tests.check_agent import at, check

F = fake_mode


def main():
    fake_mode.install()
    set_cache(False)
    app = make_graph(fake_analyze, fake_answer)

    # ── ① 기본 검색 종류 ─────────────────────────────────────────────────────
    print("\n[①] 기본 검색 종류")
    s = run_agent(app, "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳", now=at("15:00"), memory_store=None)
    queries = [x["args"]["query"] for x in s["tool_log"] if x["tool"] == "search_spots" and x["args"]["query"] != "난바역"]
    check(queries == DEFAULT_KINDS == ["관광 명소", "사찰 신사", "박물관", "전망대", "시장"],
          f"종류를 말하지 않으면 다섯 종류로 검색: {queries}")

    # ── ② 평점 · 리뷰 적은 곳은 뒤로 ─────────────────────────────────────────
    print("\n[②] 평점 · 리뷰가 적은 곳은 뒤로 (빼지는 않음)")
    names = [c["name"] for c in s["candidates"]]
    print("   후보 순서:", names)
    check(names[-1] == "가짜 간판 G", "검색 결과 맨 앞이던 '가짜 간판 G'(리뷰 11건)가 후보 맨 뒤로")
    check(F.SIGN_ID not in s["details"], "뒤로 밀려 상세 조회도 하지 않음 (판단할 4곳이 먼저 참)")
    check(any("뒤로" in e for e in s["evidence"]), "근거에 '평점 · 리뷰가 적은 곳은 뒤로'가 남음")
    check(low_signal({"rating": 4.6, "reviews": 11}) and low_signal({"rating": 3.1, "reviews": 500})
          and low_signal({"rating": None, "reviews": None}) and not low_signal({"rating": 4.1, "reviews": 21554}),
          f"기준: 평점 {config.SPOT_MIN_RATING} 미만 · 리뷰 {config.SPOT_MIN_REVIEWS}건 미만 · 모름 → 뒤로")

    # ── ④ 번갈아 채우기 · 도매시장 제외 ──────────────────────────────────────
    print("\n[④] 종류를 번갈아 채우기 · 도매시장 제외")
    check(names[:3] == ["가짜 미술관 A", "가짜 전망대 C", "가짜 갤러리 F"],
          "첫 바퀴: 종류마다 1곳씩 (관광 명소1 → 사찰 신사1 → 박물관1)")
    check(F.WHOLESALE_ID not in [c["place_id"] for c in s["candidates"]], "도매시장(wholesaler)은 후보에 없음")

    # ── ③ 영업시간 없는 야외 명소 ─────────────────────────────────────────────
    print("\n[③] 영업시간 없는 야외 명소")
    excl = {e["name"]: e["reason"] for e in s["judged"]["excluded"]}
    check("가짜 갤러리 F" in excl and "영업시간" in excl["가짜 갤러리 F"], "실내 시설(갤러리)은 영업시간이 없으면 그대로 제외")
    check("가짜 공원 D" not in excl, "야외 공원은 영업시간이 없어도 판단 대상")
    s2 = run_agent(app, "난바, 19시 30분까지 난바역으로 돌아와야 해. 2~3곳", now=at("16:30"), memory_store=None)
    stops = s2["judged"]["course"]["stops"] if s2["feasible"] else []
    park = next((x for x in stops if x["place_id"] == F.PARK_ID), None)
    print("   코스:", [(x["name"], x["arrive"], x["depart"], x.get("open_air")) for x in stops])
    check(park and park["open_air"] == "공원" and park["close"] is None, "코스에 들어간 공원은 open_air='공원', 폐장 시각 없음")
    line = next(x for x in s2["facts"] if x.startswith(f"{stops.index(park) + 1}. 가짜 공원 D"))
    check("야외 공원이라 시간 제약 없이 계산" in line and "폐장" not in line, "코스 줄에 '시간 제약 없이 계산'을 밝히고 폐장 시각은 쓰지 않음")
    check(any(x.startswith("안내: 가짜 공원 D") and "현장에서 확인" in x for x in s2["facts"]), "안내 줄로 한 번 더 밝힘")
    check("가짜 공원 D" in s2["answer"] and "시간 제약" in s2["answer"], "답변에도 나옴")

    print("   유형 판정 (2026-11-19 실제 조회의 유형)")
    cases = {
        "센소지": (["buddhist_temple", "place_of_worship", "tourist_attraction"], "사찰"),
        "아사쿠사 신사": (["shinto_shrine", "place_of_worship"], "신사"),
        "신주쿠 교엔": (["garden", "park", "tourist_attraction"], "공원"),
        "도톤보리": (["tourist_attraction", "point_of_interest"], "거리"),
        "나카미세도리": (["tourist_attraction", "point_of_interest", "establishment"], "거리"),
        "노무라 빌딩 전망로비": (["observation_deck", "tourist_attraction"], None),
        "오쿠야마 상점가(시장)": (["market", "point_of_interest"], None),
        "가짜 갤러리 F": (["art_gallery"], None),
    }
    wrong = {n: open_air_kind(t) for n, (t, want) in cases.items() if open_air_kind(t) != want}
    check(not wrong, f"야외 명소 판정 8건이 기대와 같음 {wrong or ''}")
    check([ira(w) for w in ("공원", "사찰", "신사", "거리")] == ["공원이라", "사찰이라", "신사라", "거리라"], "조사 '이라 · 라'")

    print("   판단 함수 단위")
    places = [{"place_id": "T", "name": "절", "types": ["buddhist_temple"], "detail_ok": True, "open_hours": None,
               "closed_that_day": None}]
    usable, excluded = filter_candidates(places, 15 * 60)
    check(usable and usable[0]["open_air"] == "사찰" and not excluded, "영업시간 없는 사찰 → 판단 대상 (open_air)")
    walks = {("O", "T"): 10, ("T", "O"): 10}
    r = judge(places=places, walks=walks, slots=[], now_min=22 * 60, deadline_min=23 * 60 + 30,
              origin="O", return_label="O", counts=[1])
    check(r["feasible"] and r["course"]["stops"][0]["latest_depart"] == "23:20",
          "밤 22시에도 넣되 늦어도 출발 시각은 복귀 시각으로만 역산 (23:30 − 도보 10분)")
    rain = [{"time": "21:00", "pop": 90}]
    r = judge(places=places, walks=walks, slots=rain, now_min=22 * 60, deadline_min=23 * 60 + 30,
              origin="O", return_label="O", counts=[1])
    check(not r["feasible"] and "rain" in r["fail_kinds"], "야외 명소는 비 예보 조건은 그대로 적용")

    # ── ⑤ 사용자가 말한 종류: 그것만(only) / 평소 코스에 더하기(add) ────────────
    print("\n[⑤] 사용자가 말한 종류 — 그것만 / 더하기")
    cases = {"공원 위주로 걸어서 2곳": "only", "박물관만 보고 싶어": "only", "중간에 카페 들르고 싶어": "add",
             "쇼핑하고 공원도 가고 싶어": "add", "소품샵 구경하고 싶어": "only"}
    got = {t: kinds_mode_of(None, t) for t in cases}
    check(got == cases, f"표현으로 방식 판정: {got}")
    check(kinds_mode_of("add", "2만 원 이하로 공원 가고 싶어") == "add", "'2만 원'의 '만'은 '그것만'으로 보지 않음 (모델 판단 유지)")

    def searched(st):
        return [x["args"]["query"] for x in st["tool_log"] if x["tool"] == "search_spots" and "역" not in x["args"]["query"]]

    s = run_agent(app, "난바, 18시까지 난바역으로 돌아와야 해. 공원 위주로 2곳", now=at("15:00"), memory_store=None)
    check(searched(s) == ["공원"] and s["conditions"]["kinds_mode"] == "only", f"'위주로' → 그 종류로만 검색: {searched(s)}")

    s = run_agent(app, "난바, 18시까지 난바역으로 돌아와야 해. 중간에 카페 들르고 싶어", now=at("15:00"), memory_store=None)
    q = searched(s)
    check(q == ["카페"] + DEFAULT_KINDS, f"'중간에 … 들르고' → 카페 + 기본 다섯 종류: {q}")
    check(F.CAFE_ID in [c["place_id"] for c in s["candidates"]], "카페 검색은 식당 · 카페 거르기를 끔 (카페가 후보에 있음)")
    stops = [x["place_id"] for x in s["judged"]["course"]["stops"]] if s["feasible"] else []
    print("   코스:", [x["name"] for x in s["judged"]["course"]["stops"]] if s["feasible"] else None)
    check(F.CAFE_ID in stops and s["judged"].get("must_met"), "코스에 카페가 1곳 들어감 (must_met)")
    check(len(stops) >= 2 and any(p != F.CAFE_ID for p in stops), "카페만 도는 코스가 아니라 평소 볼거리와 섞임")
    check(F.FOOD_ID not in [c["place_id"] for c in s["candidates"]], "기본 종류 검색('시장' 등)에서는 식당 거르기가 그대로")

    # 더해 달라고 한 곳을 넣을 수 없으면: 빼고 다시 계산 + must_missed (답변에서 밝힘)
    def pl(pid, hours, types):
        return {"place_id": pid, "name": pid, "types": types, "detail_ok": True, "open_hours": hours,
                "closed_that_day": False}
    places = [pl("SIGHT", [("10:00", "20:00")], ["museum"]), pl("CAFE", [("10:00", "15:30")], ["cafe"])]
    walks = {(a, b): 10 for a in ("O", "SIGHT", "CAFE") for b in ("O", "SIGHT", "CAFE") if a != b}
    kw = dict(places=places, walks=walks, slots=[], now_min=15 * 60, deadline_min=18 * 60,
              origin="O", return_label="O", counts=[2, 1])
    r = judge(**kw, must_any={"CAFE"})
    check(r["feasible"] and r.get("must_missed") and [x["place_id"] for x in r["course"]["stops"]] == ["SIGHT"],
          "카페가 15:30에 닫아 넣을 수 없으면 카페 없이 코스를 짜고 must_missed")
    places[1]["open_hours"] = [("10:00", "19:00")]
    r = judge(**kw, must_any={"CAFE"})
    check(r["feasible"] and r.get("must_met") and "CAFE" in [x["place_id"] for x in r["course"]["stops"]],
          "넣을 수 있으면 카페가 든 코스 (must_met)")
    j = {"feasible": True, "count": 1, "must_missed": True, "course": {"stops": [], "walk_back": 5, "return_arrive": "17:00",
                                                                      "total_walk": 5}}
    facts = build_facts({"intent": "course", "judged": j, "conditions": {"kinds": ["카페"], "return_time": "18:00"},
                         "origin": {"name": "출발"}, "return_point": {"name": "복귀"}, "candidates": [], "now": at("15:00")})
    check(any("카페" in x and "그것 없이" in x for x in facts), "답변 재료에 '요청한 카페를 넣지 못해 그것 없이 짰다'")

    # ── ⑥ 카페 · 식당은 실내 ─────────────────────────────────────────────────
    print("\n[⑥] 카페 · 식당은 실내")
    check(is_indoor(["cafe", "food"]) and is_indoor(["ramen_restaurant"]) and not is_indoor(["park"]),
          "카페 · 라멘집은 실내, 공원은 실외")
    s = run_agent(app, "난바, 18시까지 난바역으로 돌아와야 해. 중간에 카페 들르고 싶어", now=at("15:00"), memory_store=None)
    cafe = next(c for c in s["candidates"] if c["place_id"] == F.CAFE_ID)
    check(cafe["indoor"], "후보의 카페가 indoor=True (비 예보에도 '실외라 불가'로 빠지지 않음)")
    rain = [{"time": "15:00", "pop": 90}]
    places = [{"place_id": "C", "name": "C", "types": ["cafe"], "indoor": True, "detail_ok": True,
               "open_hours": [("10:00", "19:00")], "closed_that_day": False}]
    r = judge(places=places, walks={("O", "C"): 5, ("C", "O"): 5}, slots=rain, now_min=15 * 60,
              deadline_min=17 * 60, origin="O", return_label="O", counts=[1])
    check(r["feasible"], "강수확률 90% 구간에도 카페는 코스에 들어감")

    # ── ⑦ 인기 장소는 종류마다 1곳만 앞으로 ───────────────────────────────────
    print("\n[⑦] 인기 장소 1곳만 앞으로 (리뷰 {}건 이상)".format(config.SPOT_POPULAR_REVIEWS))
    spots = [{"name": "영향당", "reviews": 230}, {"name": "본당", "reviews": 642}, {"name": "센소지", "reviews": 101869},
             {"name": "이마도 신사", "reviews": 4330}, {"name": "카미나리몬", "reviews": 39178}]
    got = [x["name"] for x in promote_popular(spots)]
    print("   아사쿠사 '사찰 신사' 실제 순서 →", got)
    check(got == ["센소지", "영향당", "본당", "이마도 신사", "카미나리몬"],
          "가장 인기 있는 센소지만 맨 앞, 카미나리몬(인기 2위)은 원래 자리 → 같은 경내가 두 칸을 다 차지하지 않음")
    check([x["name"] for x in promote_popular(spots[:2])] == ["영향당", "본당"], "인기 장소가 없으면 순서 그대로")

    # ── ⑧ 다른 곳 추천해 줘 ──────────────────────────────────────────────────
    print("\n[⑧] '다른 곳 추천해 줘' — 이전에 추천한 곳 빼기")
    store = SessionMemory()
    s1 = run_agent(app, "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳", now=at("15:00"), session_id="o1", memory_store=store)
    first = [x["place_id"] for x in s1["judged"]["course"]["stops"]]
    s2 = run_agent(app, "다른 곳 추천해줘", now=at("15:00"), session_id="o1", memory_store=store)
    print("   1차:", [x["name"] for x in s1["judged"]["course"]["stops"]])
    print("   2차:", [x["name"] for x in s2["judged"]["course"]["stops"]] if s2["feasible"] else None, "/ 제외", len(s2["avoid"]))
    check(s2["follow_up"] and s2["conditions"]["return_time"] == "18:00" and s2["conditions"]["area"] == "난바",
          "조건(지역 · 복귀 시각)은 이어받음")
    check(set(first) <= set(s2["avoid"]) and not set(first) & {c["place_id"] for c in s2["candidates"]},
          "1차 코스 장소는 후보에서 빠짐")
    check(s2["feasible"] and not set(first) & {x["place_id"] for x in s2["judged"]["course"]["stops"]},
          "2차 코스는 1차와 겹치지 않음")
    check(any("이전에 추천한" in n for n in s2["notes"]), "답변에 '이전에 추천한 N곳은 빼고 다시 찾았다'")
    shown = store.get("o1")["shown"]
    check(set(first) | {x["place_id"] for x in s2["judged"]["course"]["stops"]} <= set(shown),
          f"Memory 에 추천한 place_id 가 쌓임 ({len(shown)}곳, 이름 없이 id 만)")
    s3 = run_agent(app, "같은 조건에서 복귀만 19시로 바꿔줘", now=at("15:00"), session_id="o1", memory_store=store)
    check(not s3["avoid"], "'다른 곳'이라고 하지 않은 후속 요청은 아무것도 빼지 않음")
    s4 = run_agent(app, "신주쿠, 20시까지 2곳 돌고 싶어", now=at("15:00"), session_id="o1", memory_store=store)
    check(not s4["avoid"] and not any("이전에 추천한" in n for n in s4["notes"]),
          "새 지역 요청은 '다른 곳'으로 보지 않음 (표현으로만 판단 — 진짜 LLM 이 잘못 켠 일이 있었음)")

    print("   복귀 지점 = 지역 이름만이면 버림")
    for area, place, want in (("신주쿠", "신주쿠", None), ("교토역", "교토역", "교토역")):
        raw = {"area": area, "return_place": place, "return_time": "20:00"}
        app3 = make_graph(lambda *a, _r=raw, **k: {**fake_analyze(*a, **k), **_r}, fake_answer)
        st = run_agent(app3, f"{area}, 20시까지 2곳 돌고 싶어", now=at("15:00"), memory_store=None)
        check(st["conditions"].get("return_place") == want,
              f"area={area}, 모델 return_place={place} → {st['conditions'].get('return_place')}")

    # ── ⑨ HotPepper 카페 장르 ─────────────────────────────────────────────────
    print("\n[⑨] 카페 · 디저트 가게 정보 → HotPepper 장르 G014")
    def hp_calls(st):
        return [x["args"] for x in st["tool_log"] if x["tool"] == "search_restaurants"]

    s = run_agent(app, "난바, 19시까지 난바역 복귀, 끝나고 디저트 먹을 가게도 알려줘", now=at("15:00"), memory_store=None)
    calls = hp_calls(s)
    check([c.get("genre") for c in calls] == ["G014"], f"식사 말 없이 디저트 · 카페만 → 카페 장르 목록 1번: {calls}")
    check(s["shops_raw"] and all(x["genre"] == "カフェ・スイーツ" for x in s["shops_raw"]),
          f"카페 · 스위츠 가게만: {[x['name'] for x in s['shops_raw']]}")
    s = run_agent(app, "난바, 19시까지 난바역 복귀, 저녁 포함해서 2~3곳", now=at("15:00"), memory_store=None)
    check([c.get("genre") for c in hp_calls(s)] == [None], "카페 말이 없는 식사 요청은 장르 지정 없이 1번 (지금처럼)")
    s = run_agent(app, "난바, 19시까지 난바역 복귀, 저녁 먹을 식당이랑 카페도 알려줘", now=at("15:00"), memory_store=None)
    calls = hp_calls(s)
    genres = {x["genre"] for x in s["shops_raw"]}
    check([c.get("genre") for c in calls] == [None, "G014"] and "カフェ・スイーツ" in genres and len(genres) > 1,
          f"식사 + 카페 → 식당 목록과 카페 목록을 따로 찾아 합침: {sorted(genres)}")

    print("   분석 보정 (진짜 LLM 이 실제로 낸 값)")
    raw = {"intent": "course", "intent_reason": "-", "area": "난바", "return_place": "난바역", "return_time": "19:00",
           "kinds": ["식당", "카페"], "kinds_mode": "add", "include_meal": True, "meal_keyword": "저녁"}
    app2 = make_graph(lambda *a, **k: {**fake_analyze(*a, **k), **raw}, fake_answer)
    s = run_agent(app2, "난바, 19시까지 난바역 복귀, 저녁 먹을 식당이랑 카페도 알려줘", now=at("15:00"), memory_store=None)
    check(s["conditions"]["kinds"] == ["카페"], f"식사를 원하면 '식당'은 코스 종류에서 뺌 (식당은 목록으로): {s['conditions']['kinds']}")
    check(s["conditions"]["meal_keyword"] is None and all("keyword" not in c for c in hp_calls(s)),
          "한국어 키워드('저녁')는 HotPepper 에 넘기지 않음 (결과가 비어 버리므로)")
    check(search_restaurants(34.66, 135.50, genre="G999")["error"]["code"] == "BAD_ARGUMENT", "모르는 장르 코드 → BAD_ARGUMENT")
    found = search_restaurants(34.66, 135.50, radius_m=3000)["data"]["shops"]
    print("   장르:", [(x["genre_code"], x["genre"]) for x in found])
    check(found and all(x["genre_code"] for x in found)
          and {(x["genre_code"], x["genre"]) for x in found} <= {("G001", "居酒屋"), ("G013", "ラーメン"), ("G014", "カフェ・スイーツ")},
          "가게마다 장르 코드(genre_code)가 오고, 원문 장르 이름(genre)은 그대로 (결정 11)")

    # ── ⑩ 식사를 코스 시간표에 넣기 ──────────────────────────────────────────
    print("\n[⑩] 식사를 코스 시간표에 넣기")
    s = run_agent(app, "난바, 19시까지 난바역 복귀, 저녁 포함해서 2~3곳", now=at("15:00"), memory_store=None)
    stops = s["judged"]["course"]["stops"]
    meal = next((x for x in stops if x.get("meal")), None)
    print("   코스:", [("식사 " if x.get("meal") else "") + f"{x['name']} {x['arrive']}~{x['depart']}" for x in stops])
    check(s["conditions"]["meal_time"] == "dinner" and meal and s["judged"].get("meal_met"), "'저녁 포함' → 코스에 식사 1곳 (meal_met)")
    check(meal and "17:00" <= meal["arrive"] <= "20:30" and meal["stay"] == 60, f"저녁 시간대(17:00~20:30)에 도착, 식사 60분: {meal and meal['arrive']}")
    check(sum(1 for x in stops if not x.get("meal")) >= 2, "볼거리 곳 수(2~3곳)는 식사와 별도로 지킴")
    wcall = next(x for x in s["tool_log"] if x["tool"] == "get_walking_times")
    check(len(wcall["args"].get("extra_points") or []) == 2, "식사 후보 2곳의 좌표가 도보 시간표에 들어감 (extra_points)")
    check(any(x.startswith(f"{stops.index(meal) + 1}. 식사:") for x in s["facts"])
          and any(x.startswith("식당(보조 정보): [코스의 식사]") for x in s["facts"]), "답변: 코스 줄에 식사 + 끝에 가게 링크")
    check(meal["shop_id"] not in [x.get("id") for x in s["shops"]], "코스에 넣은 가게는 아래 식당 목록에서 빠짐")
    check(meal.get("genre_code") and meal.get("genre") and all(x.get("genre_code") for x in s["shops"]),
          "코스의 식사 · 식당 목록에도 장르 코드 (화면 한국어 이름표용)")
    from app.api.chat import _course, _shops
    out_meal = next(x for x in _course(s)["stops"] if x.get("meal"))
    check(out_meal["genre_code"] == meal["genre_code"] and all(x["genre_code"] for x in _shops(s)),
          "대화 응답(course.stops · shops)에 genre_code 가 실림")
    from app.api.chat import _plan_draft
    draft = _plan_draft(s, at("15:00"), "t")
    item = next(i for i in draft["items"] if i["kind"] == "restaurant")
    check(item["source"] == "hotpepper" and item["place_id"] == meal["shop_id"], "계획 초안: 식사는 hotpepper 가게 id 로 (이름 없이)")

    s = run_agent(app, "난바, 16시까지 난바역 복귀, 점심 포함 2곳", now=at("12:00"), memory_store=None)
    meal = next((x for x in s["judged"]["course"]["stops"] if x.get("meal")), None)
    check(meal and "11:00" <= meal["arrive"] <= "14:00", f"'점심' → 11:00~14:00에 도착: {meal and meal['arrive']}")

    s = run_agent(app, "난바, 17시까지 난바역 복귀, 저녁 포함해서 2곳", now=at("15:00"), memory_store=None)
    check(s["feasible"] and s["judged"].get("meal_missed") and not any(x.get("meal") for x in s["judged"]["course"]["stops"]),
          "17시 복귀면 저녁을 넣을 수 없음 → 식사 없이 코스 (meal_missed)")
    check(any("식사를 코스에 넣지 못했다" in x and "17:00~20:30" in x for x in s["facts"]), "넣지 못한 이유(식사 시간대)를 밝힘")

    print("   판단 함수 단위")
    shop = {"id": "S1", "name": "가게", "open_text": "11:00～21:00", "lat": 1, "lng": 1, "budget_name": "2001～3000円"}
    m, _ = meal_places([shop], meal_time="dinner", budget_krw=30000, krw_per_jpy=9.0)
    check(m and m[0]["meal_window"] == (17 * 60, 20 * 60 + 30), "예산 3만 원(≈3,333엔) ≥ 상한 3,000엔 → 후보, 저녁 시간대 붙음")
    m, skipped = meal_places([shop], meal_time="dinner", budget_krw=20000, krw_per_jpy=9.0)
    check(not m and "예산 상한 3000엔 초과" in skipped[0], "예산 2만 원(≈2,222엔) < 상한 3,000엔 → 식사 후보에서 뺌")
    m, skipped = meal_places([{**shop, "open_text": "月: 11:00～15:00 火: 17:00～22:00"}], meal_time="dinner")
    check(not m and "해석하지 못함" in skipped[0], "요일마다 다른 영업시간 → 판단 불가라 넣지 않음 (지어내지 않음)")

    # ── ⑪ 야외 명소 밤 방문 안내 ─────────────────────────────────────────────
    print("\n[⑪] 야외 명소가 밤 시간대에 걸리면 현장 확인 안내")
    temple = [{"place_id": "T", "name": "절", "types": ["buddhist_temple"], "detail_ok": True, "open_hours": None,
               "closed_that_day": None}]
    for now_m, want in ((15 * 60, False), (18 * 60 + 30, True)):
        r = judge(places=temple, walks={("O", "T"): 10, ("T", "O"): 10}, slots=[], now_min=now_m,
                  deadline_min=23 * 60, origin="O", return_label="O", counts=[1])
        check(r["course"]["stops"][0]["night"] is want, f"{now_m // 60}시대 방문 → night={want}")
        facts = build_facts({"intent": "course", "judged": {**r, "count": 1}, "conditions": {"return_time": "23:00"},
                             "origin": {"name": "출발"}, "return_point": {"name": "복귀"}, "candidates": [],
                             "now": at(f"{now_m // 60:02d}:{now_m % 60:02d}")})
        has = any(x.startswith("안내(밤 방문 주의)") and "현장에서 개방 여부를 꼭 확인" in x for x in facts)
        check(has is want, "밤이면 '밤 방문 주의 — 현장에서 개방 여부를 꼭 확인' 안내" if want else "낮이면 일반 안내만")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
