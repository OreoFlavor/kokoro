"""제약 적합성 판단 (F3008) — LLM 없이 계산만 하는 순수 함수

예제 step3 의 latest_start() 처럼 "계산은 코드가 한다". 모델에게 시키면 틀려도 근거를 댈 수 없다.
시각은 모두 '기준 날짜 0시부터 몇 분'(정수)으로 다룬다. 자정을 넘기면 1440 이상이 된다.

계산식 (기획서 4-2)
    도착ᵢ = 출발ᵢ₋₁ + 도보(i-1 → i),  출발ᵢ = 도착ᵢ + 체류ᵢ,  첫 출발 = 현재 시각
    조건: 개장 ≤ 도착ᵢ 이고 출발ᵢ ≤ 폐장 / 마지막 출발 + 복귀 도보 ≤ 복귀 시각 /
          실외 장소는 머무는 시간에 걸친 3시간 구간 강수확률 ≥ 60% 이면 불가
    역산 기준: 늦어도 출발할 시각ᵢ = 복귀 시각 − (i 이후 남은 도보 합) − (i 이후 남은 체류 합)
"""
import re

RAIN_POP = 60                 # 이 이상이면 실외 불가 (%)
SLOT_MIN = 180                # OpenWeatherMap 예보 구간 길이 (3시간)
JUDGE_POOL = 10               # 순서를 계산할 후보 수 상한 (요청한 곳 수에 맞춰 pool_size() 만큼만 씀)
SEARCH_NODE_CAP = 200_000     # 순서 탐색에서 살펴볼 지점 수 상한 (넘으면 그때까지 찾은 가장 좋은 코스로)


def pool_size(counts) -> int:
    """판단에 쓸 후보 수: 요청한 가장 큰 곳 수 + 1(예비 1곳), 최소 4 · 최대 JUDGE_POOL.
    2~3곳 요청은 지금처럼 4곳만 상세 조회 · 도보 시간 계산을 하고, 5곳이면 6곳, 9곳 이상이면 10곳."""
    need = max([c for c in counts or [] if c is not None] or [0])
    return min(JUDGE_POOL, max(4, need + 1))
EXCLUDE_TYPES = {"wholesaler"}    # 관광 후보가 아닌 유형 (설계 시험에서 도매시장이 섞였던 문제)

# 영업시간 정보가 없어도 코스에 넣는 야외 명소 (11-19 결정) — 경내 · 거리 · 공원은 보통 늘 열려 있다.
# 영업시간을 지어내지 않고 '시간 제약 없음'으로 계산하며, 답변에 그 사실을 밝힌다.
OPEN_AIR_TYPES = [("사찰", {"buddhist_temple", "hindu_temple"}), ("신사", {"shinto_shrine"}),
                  ("사찰 · 신사", {"place_of_worship"}),
                  ("공원", {"park", "city_park", "national_park", "garden", "plaza"})]
# '거리'는 Google 유형이 따로 없다 → 관광 유형만 있고 건물 안 시설 · 상점 · 식당 유형이 없는 곳 (예: 도톤보리, 나카미세도리)
STREET_TYPES = {"tourist_attraction", "historical_landmark", "cultural_landmark", "historical_place"}
VENUE_TYPES = {"museum", "art_gallery", "art_museum", "history_museum", "observation_deck", "store", "shopping_mall",
               "department_store", "amusement_park", "amusement_center", "aquarium", "zoo", "market", "movie_theater",
               "night_club", "ferris_wheel", "tourist_information_center", "restaurant", "food", "cafe", "bar",
               "lodging", "hotel", "event_venue", "performing_arts_theater", "bowling_alley"}


# 야외 명소가 이 시간대에 걸리면 '밤'으로 보고 현장 확인 안내를 따로 붙인다 (경내 · 공원 문이 닫혔거나 어두울 수 있음)
NIGHT_FROM, NIGHT_TO = 18 * 60, 6 * 60


def is_night(arrive: int, depart: int) -> bool:
    return depart > NIGHT_FROM or arrive < NIGHT_TO


# ── 식사를 코스 시간표에 넣기 (11-19) ─────────────────────────
MEAL_STAY = 60                # 식사 시간 (분)
MAX_MEALS = 2                 # 식사 후보 가게 수 (도보 시간표에 들어가는 지점 수를 줄이려고)
# 식사 시작(가게 도착) 시각 범위. 말하지 않았으면(그냥 '식사') 영업시간 안이면 언제든
MEAL_WINDOWS = {"breakfast": (7 * 60, 10 * 60), "lunch": (11 * 60, 14 * 60), "dinner": (17 * 60, 20 * 60 + 30)}
MEAL_NAMES = {"breakfast": "아침", "lunch": "점심", "dinner": "저녁"}
MEAL_FIELDS = ("shop_id", "url", "address", "genre", "genre_code", "budget_name", "catch")


def meal_places(shops, *, meal_time=None, budget_krw=None, budget_jpy=None, krw_per_jpy=None):
    """HotPepper 가게 → 코스에 넣을 식사 후보 (판단 불가인 가게는 넣지 않는다 — 값을 지어내지 않음)
    → (후보 목록, 뺀 이유 목록)"""
    out, skipped = [], []
    limit = budget_jpy if budget_jpy else (budget_krw / krw_per_jpy if budget_krw and krw_per_jpy else None)
    for s in shops or []:
        ranges = shop_open_ranges(s.get("open_text"))
        if not ranges:
            skipped.append(f"{s.get('name')}: 영업시간 문자열을 해석하지 못함")
            continue
        if s.get("lat") is None or s.get("lng") is None:
            skipped.append(f"{s.get('name')}: 좌표 없음")
            continue
        if budget_krw or budget_jpy:
            upper = budget_upper_jpy(s.get("budget_name"))
            if limit is None or upper is None:
                skipped.append(f"{s.get('name')}: 예산을 비교할 수 없음")
                continue
            if upper > limit:
                skipped.append(f"{s.get('name')}: 예산 상한 {upper}엔 초과")
                continue
        out.append({"place_id": f"hp:{s.get('id')}", "shop_id": s.get("id"), "name": s.get("name"),
                    "types": ["restaurant"], "indoor": True, "detail_ok": True, "closed_that_day": False,
                    "open_hours": [(min_to_hm(a), min_to_hm(b)) for a, b in ranges],
                    "meal": True, "meal_window": MEAL_WINDOWS.get(meal_time),
                    "lat": s.get("lat"), "lng": s.get("lng"), "url": s.get("url"), "address": s.get("address"),
                    "genre": s.get("genre"), "genre_code": s.get("genre_code"),
                    "budget_name": s.get("budget_name"), "catch": s.get("catch")})
        if len(out) >= MAX_MEALS:
            break
    return out, skipped


def open_air_kind(types) -> str | None:
    """영업시간 없이도 넣을 야외 명소면 그 종류('사찰' · '신사' · '공원' · '거리'), 아니면 None"""
    t = set(types or [])
    for label, kinds in OPEN_AIR_TYPES:
        if t & kinds:
            return label
    if t & STREET_TYPES and not t & VENUE_TYPES and not any(x.endswith("_restaurant") or x.endswith("_store") for x in t):
        return "거리"
    return None


# 체류 시간 기본값 (기획서 4-2). 먼저 맞는 유형을 쓴다.
STAY_RULES = [
    ({"museum", "art_gallery"}, 60),
    ({"market", "shopping_mall", "department_store"}, 40),
    ({"buddhist_temple", "hindu_temple", "shinto_shrine", "place_of_worship", "church"}, 30),
    ({"park", "observation_deck", "plaza"}, 20),
    ({"cafe", "coffee_shop", "tea_house", "dessert_shop", "bakery", "ice_cream_shop"}, 30),
    ({"restaurant", "food"}, 60),
]
STAY_DEFAULT = 30


# ── 시각 도우미 ─────────────────────────────────────────────
def hm_to_min(hm: str) -> int:
    """'09:30' → 570, '25:00' → 1500 (자정 넘김)"""
    h, m = hm.split(":")
    return int(h) * 60 + int(m)


def min_to_hm(m: int) -> str:
    """570 → '09:30'. 자정을 넘기면 '24:10' 처럼 그대로 적는다."""
    return f"{m // 60:02d}:{m % 60:02d}"


def stay_min(types) -> int:
    t = set(types or [])
    for kinds, minutes in STAY_RULES:
        if t & kinds:
            return minutes
    return STAY_DEFAULT


# ── 후보 걸러내기 (판단 전) ──────────────────────────────────
def filter_candidates(places: list, now_min: int):
    """판단할 수 있는 후보와 제외 목록. 제외에는 사유를 남긴다 — 값을 지어내지 않는다.
    places: [{place_id, name, types, indoor, detail_ok, open_hours, closed_that_day}]"""
    usable, excluded = [], []
    for p in places:
        reason = None
        if not p.get("detail_ok"):
            reason = "상세정보를 가져오지 못함"
        elif set(p.get("types") or []) & EXCLUDE_TYPES:
            reason = "관광 후보가 아닌 유형"
        elif p.get("open_hours") is None and open_air_kind(p.get("types")):
            p = {**p, "open_air": open_air_kind(p.get("types"))}       # 시간 제약 없이 계산 (영업시간을 지어내지 않음)
        elif p.get("open_hours") is None:
            reason = "영업시간 정보가 없어 판단하지 않음"
        elif p.get("closed_that_day"):
            reason = "그날 휴무"
        elif not p.get("open_air") and not any(hm_to_min(c) > now_min for _, c in p["open_hours"]):
            reason = "기준 시각 이후 영업 구간이 없음"
        if reason:
            excluded.append({"place_id": p["place_id"], "name": p.get("name"), "reason": reason})
        else:
            usable.append(p)
    return usable, excluded


# ── 한 순서를 따라가며 계산 ──────────────────────────────────
def _rainy(a: int, d: int, slots: list) -> bool:
    """[a, d) 에 걸친 3시간 구간 중 강수확률 ≥ 60% 가 있는가 (하루 최대값은 쓰지 않는다)"""
    for s in slots or []:
        if s.get("pop") is None:
            continue
        start = hm_to_min(s["time"])
        if start < d and start + SLOT_MIN > a and s["pop"] >= RAIN_POP:
            return True
    return False


def _in_hours(a: int, d: int, open_hours) -> bool:
    return any(hm_to_min(o) <= a and d <= hm_to_min(c) for o, c in open_hours)


def simulate(order, *, now_min, deadline_min, origin, return_label, walks, slots, stays):
    """순서 하나를 계산한다 → (코스 또는 None, 실패 정보 또는 None)
    실패 정보: {"place_id", "kind", "detail"} — kind: not_open · closes · rain · no_route · return_late"""
    t, prev, stops, total_walk = now_min, origin, [], 0
    for p in order:
        pid = p["place_id"]
        w = walks.get((prev, pid))
        if w is None:
            return None, {"place_id": pid, "kind": "no_route", "detail": "도보 경로를 계산하지 못함"}
        a = t + w
        d = a + stays[pid]
        mw = p.get("meal_window")
        if mw and not (mw[0] <= a <= mw[1]):
            return None, {"place_id": pid, "kind": "meal_time",
                          "detail": f"식사 도착 {min_to_hm(a)}이 식사 시간대({min_to_hm(mw[0])}~{min_to_hm(mw[1])}) 밖"}
        if not p.get("open_air") and not _in_hours(a, d, p["open_hours"]):
            opens = min(hm_to_min(o) for o, _ in p["open_hours"])
            kind = "not_open" if a < opens else "closes"
            hours = ", ".join(f"{o}~{c}" for o, c in p["open_hours"])
            return None, {"place_id": pid, "kind": kind,
                          "detail": f"{min_to_hm(a)} 도착 · {min_to_hm(d)} 출발이 영업 구간({hours}) 밖"}
        if not p.get("indoor") and _rainy(a, d, slots):
            return None, {"place_id": pid, "kind": "rain",
                          "detail": f"{min_to_hm(a)}~{min_to_hm(d)} 강수확률 {RAIN_POP}% 이상 구간 (실외)"}
        close = None if p.get("open_air") else next(
            hm_to_min(c) for o, c in p["open_hours"] if hm_to_min(o) <= a and d <= hm_to_min(c))
        stops.append({"place_id": pid, "name": p.get("name"), "indoor": bool(p.get("indoor")),
                      "walk_from_prev": w, "arrive": a, "depart": d, "stay": stays[pid], "close": close,
                      "open_air": p.get("open_air"),           # 영업시간 정보 없음 — 폐장 없이 계산한 야외 명소
                      "lat": p.get("lat"), "lng": p.get("lng"),   # 화면 지도 마커용 (계산에는 쓰지 않음, 저장하지 않음)
                      **({"meal": True, **{k: p.get(k) for k in MEAL_FIELDS}} if p.get("meal") else {})})
        total_walk += w
        t, prev = d, pid
    w_back = walks.get((prev, return_label))
    if w_back is None:
        return None, {"place_id": prev, "kind": "no_route", "detail": "복귀 도보 경로를 계산하지 못함"}
    back = t + w_back
    if back > deadline_min:
        # 복귀 초과는 체류가 가장 긴 곳 탓으로 센다 (들를 곳이 없으면 복귀 자체가 늦음)
        blame = max(order, key=lambda p: stays[p["place_id"]])["place_id"] if order else "(복귀)"
        return None, {"place_id": blame, "kind": "return_late",
                      "detail": f"복귀 예상 {min_to_hm(back)} > 복귀 시각 {min_to_hm(deadline_min)}"}
    return {"stops": stops, "walk_back": w_back, "return_arrive": back,
            "total_walk": total_walk + w_back}, None


def latest_departures(course, deadline_min):
    """역산 기준 (F3008): 장소마다 늦어도 몇 시에 출발해야 복귀 시각과 폐장 시각을 모두 지키는지.
    뒤에서부터: 마지막 장소는 min(복귀 시각 − 복귀 도보, 그 장소 폐장),
    그 앞은 min(다음 장소의 '늦어도 출발' − 다음 체류 − 다음까지 도보, 그 장소 폐장)."""
    stops = course["stops"]
    latest = [0] * len(stops)
    nxt = deadline_min - course["walk_back"]
    for i in range(len(stops) - 1, -1, -1):
        close = stops[i].get("close")
        latest[i] = min(nxt, close) if close is not None else nxt
        nxt = latest[i] - stops[i]["stay"] - stops[i]["walk_from_prev"]
    return latest


# ── 판단 본체 ───────────────────────────────────────────────
def judge(*, places, walks, slots, now_min, deadline_min, origin, return_label,
          counts, stay_override=None, must_any=None, meals=None):
    """후보를 걸러내고, 가능한 순서를 모두 계산해 가장 좋은 코스를 고른다.
    counts: 시도할 곳 수 (큰 수부터. 예: 범위 "2~3곳" → [3, 2], "꼭 세 곳" → [3]).
            0 은 '들르지 않고 바로 복귀' — "여기 30분 더" 뒤 남은 장소를 모두 빼야 하는지 볼 때만 쓴다
    must_any: 이 place_id 중 적어도 1곳은 코스에 넣는다 ("중간에 카페 들르고 싶어"처럼 종류를 더해 달라고 했을 때).
              그런 코스가 없으면 빼고 다시 계산해 must_missed=True 로 알린다 (답변에서 밝힘)
    고르는 기준: 곳 수가 많은 것 → 총 도보 시간이 짧은 것"""
    kw = dict(places=places, walks=walks, slots=slots, now_min=now_min, deadline_min=deadline_min, origin=origin,
              return_label=return_label, counts=counts, stay_override=stay_override)
    # 넣어 달라고 한 것(종류 · 식사)을 모두 넣은 코스부터 → 식사 빼고 → 종류 빼고 → 둘 다 빼고
    attempts = [(must_any, meals)]
    if meals:
        attempts.append((must_any, None))
    if must_any:
        attempts.append((None, meals))
    if must_any and meals:
        attempts.append((None, None))
    for i, (mu, me) in enumerate(attempts):
        r = _judge(**kw, must=set(mu) if mu else None, meals=me or None)
        if r["feasible"] or i == len(attempts) - 1:
            if r["feasible"]:
                if must_any:
                    r["must_met" if mu else "must_missed"] = True
                if meals:
                    r["meal_met" if me else "meal_missed"] = True
            return r


def _judge(*, places, walks, slots, now_min, deadline_min, origin, return_label, counts, stay_override, must,
           meals=None):
    usable, excluded = filter_candidates(places, now_min)
    size = pool_size(counts)
    pool, reserve = usable[:size], usable[size:]
    stays = {p["place_id"]: (stay_override or stay_min(p.get("types"))) for p in usable}
    stays.update({m["place_id"]: MEAL_STAY for m in meals or []})

    failures, kinds, why = {}, set(), {}
    stats = {"tried": 0}

    def fail_at(f):
        failures[f["place_id"]] = failures.get(f["place_id"], 0) + 1
        kinds.add(f["kind"])
        why.setdefault(f["place_id"], f["detail"])

    for k in counts:
        if k > len(pool) or k < 0:
            continue
        order = _search(pool, k, meals, must, now_min=now_min, deadline_min=deadline_min, origin=origin,
                        return_label=return_label, walks=walks, slots=slots, stays=stays, on_fail=fail_at, stats=stats)
        best = None
        if order is not None:
            # 고른 순서는 기존 계산(simulate)으로 다시 계산해 코스 형식을 그대로 만든다
            best, _ = simulate(order, now_min=now_min, deadline_min=deadline_min, origin=origin,
                               return_label=return_label, walks=walks, slots=slots, stays=stays)
        tried = stats["tried"]
        if best:
            latest = latest_departures(best, deadline_min)
            for s, ld in zip(best["stops"], latest):
                s["latest_depart"] = ld
            used = {s["place_id"] for s in best["stops"]}
            dropped = [{"place_id": p["place_id"], "name": p.get("name"),        # 판단했지만 코스에 못 넣은 후보 (F3011 제외 사유)
                        "reason": "코스에 넣으면 조건을 못 지킴" + (f" — {why[p['place_id']]}" if p["place_id"] in why else "")}
                       for p in pool if p["place_id"] not in used]
            return {"feasible": True, "count": k, "course": _fmt_course(best), "dropped": dropped,
                    "excluded": excluded, "pool": [p["place_id"] for p in pool],
                    "reserve": [p["place_id"] for p in reserve], "tried_orders": tried,
                    "failures": failures, "fail_kinds": sorted(kinds)}
    names = {p["place_id"]: p.get("name") for p in usable}
    return {"feasible": False, "count": None, "course": None, "excluded": excluded,
            "pool": [p["place_id"] for p in pool], "reserve": [p["place_id"] for p in reserve],
            "tried_orders": stats["tried"], "failures": failures, "fail_kinds": sorted(kinds),
            "failure_names": {names.get(pid, pid): n for pid, n in failures.items()},
            "short_of_candidates": not any(0 <= k <= len(pool) for k in counts)}


def _stop_fail(p, a, d, slots):
    """장소 하나의 조건 (simulate 와 같은 규칙) — 어기면 실패 정보, 지키면 None"""
    pid = p["place_id"]
    mw = p.get("meal_window")
    if mw and not (mw[0] <= a <= mw[1]):
        return {"place_id": pid, "kind": "meal_time",
                "detail": f"식사 도착 {min_to_hm(a)}이 식사 시간대({min_to_hm(mw[0])}~{min_to_hm(mw[1])}) 밖"}
    if not p.get("open_air") and not _in_hours(a, d, p["open_hours"]):
        opens = min(hm_to_min(o) for o, _ in p["open_hours"])
        hours = ", ".join(f"{o}~{c}" for o, c in p["open_hours"])
        return {"place_id": pid, "kind": "not_open" if a < opens else "closes",
                "detail": f"{min_to_hm(a)} 도착 · {min_to_hm(d)} 출발이 영업 구간({hours}) 밖"}
    if not p.get("indoor") and _rainy(a, d, slots):
        return {"place_id": pid, "kind": "rain", "detail": f"{min_to_hm(a)}~{min_to_hm(d)} 강수확률 {RAIN_POP}% 이상 구간 (실외)"}
    return None


def _search(pool, k, meals, must, *, now_min, deadline_min, origin, return_label, walks, slots, stays, on_fail, stats):
    """장소 k곳(+ 식사가 있으면 식사 1곳을 아무 자리에)의 방문 순서 중 총 도보가 가장 짧은 것 → 순서(튜플) 또는 None.
    모든 순열을 다 계산하지 않고 한 곳씩 이어 가며(깊이 우선) 조건을 바로 확인한다:
      · 그 자리에서 영업시간 · 비 · 식사 시간대를 어기면 그 뒤는 보지 않음 (실패 사유는 on_fail 로 기록)
      · 지금까지 도보 합이 이미 찾은 코스의 총 도보 이상이면 그 뒤는 보지 않음 (더 좋아질 수 없음)
      · 가까운 곳부터 이어 가 좋은 코스를 일찍 찾게 함
    후보 10곳 · 5곳 코스처럼 순열이 수만 가지여도 대부분 일찍 잘린다. 그래도 SEARCH_NODE_CAP 을 넘으면 멈추고 찾은 것 중 최선을 쓴다."""
    target = k + (1 if meals else 0)
    best = {"walk": float("inf"), "order": None}
    nodes = [0]

    def dfs(order, used, t, prev, walk_sum, meal_used, n_places):
        if nodes[0] >= SEARCH_NODE_CAP:
            return
        nodes[0] += 1
        if len(order) == target:
            if must and not any(p["place_id"] in must for p in order):   # 더해 달라고 한 종류가 없는 순서는 건너뜀
                return
            stats["tried"] += 1
            w_back = walks.get((prev, return_label))
            if w_back is None:
                on_fail({"place_id": prev, "kind": "no_route", "detail": "복귀 도보 경로를 계산하지 못함"})
                return
            back = t + w_back
            if back > deadline_min:
                # 복귀 초과는 체류가 가장 긴 곳 탓으로 센다 (들를 곳이 없으면 복귀 자체가 늦음)
                blame = max(order, key=lambda p: stays[p["place_id"]])["place_id"] if order else "(복귀)"
                on_fail({"place_id": blame, "kind": "return_late",
                         "detail": f"복귀 예상 {min_to_hm(back)} > 복귀 시각 {min_to_hm(deadline_min)}"})
                return
            if walk_sum + w_back < best["walk"]:
                best["walk"], best["order"] = walk_sum + w_back, tuple(order)
            return
        nxt = [p for p in pool if p["place_id"] not in used] if n_places < k else []
        if meals and not meal_used:
            nxt += list(meals)
        nxt.sort(key=lambda p: walks.get((prev, p["place_id"]), float("inf")))
        for p in nxt:
            pid = p["place_id"]
            w = walks.get((prev, pid))
            if w is None:
                stats["tried"] += 1
                on_fail({"place_id": pid, "kind": "no_route", "detail": "도보 경로를 계산하지 못함"})
                continue
            if walk_sum + w >= best["walk"]:
                continue
            a = t + w
            d = a + stays[pid]
            if d > deadline_min:          # 머물다 나오기만 해도 복귀 시각을 넘김 → 그 뒤 어떤 순서도 불가
                stats["tried"] += 1
                on_fail({"place_id": pid, "kind": "return_late",
                         "detail": f"출발 {min_to_hm(d)}이 복귀 시각 {min_to_hm(deadline_min)}보다 늦음"})
                continue
            f = _stop_fail(p, a, d, slots)
            if f:
                stats["tried"] += 1
                on_fail(f)
                continue
            is_meal = bool(p.get("meal"))
            order.append(p); used.add(pid)
            dfs(order, used, d, pid, walk_sum + w, meal_used or is_meal, n_places + (0 if is_meal else 1))
            order.pop(); used.discard(pid)

    dfs([], set(), now_min, origin, 0, False, 0)
    stats["capped"] = stats.get("capped", False) or nodes[0] >= SEARCH_NODE_CAP
    return best["order"]


def _fmt_course(c):
    return {"stops": [{**s, "arrive": min_to_hm(s["arrive"]), "depart": min_to_hm(s["depart"]),
                       "close": min_to_hm(s["close"]) if s["close"] is not None else None,
                       "night": bool(s.get("open_air")) and is_night(s["arrive"], s["depart"]),
                       "latest_depart": min_to_hm(s["latest_depart"])} for s in c["stops"]],
            "walk_back": c["walk_back"], "return_arrive": min_to_hm(c["return_arrive"]),
            "total_walk": c["total_walk"]}


# ── 식당 (F3004 보조 정보 · 판단 조건 5 · 6) ─────────────────
_RANGE = re.compile(r"(\d{1,2}):(\d{2})\s*[～~\-]\s*(翌)?(\d{1,2}):(\d{2})")
_WEEKDAY = re.compile(r"[月火水木金土日祝]")
_BUDGET = re.compile(r"(\d+)\s*円")


def shop_open_ranges(text):
    """HotPepper 영업시간 문자열 → [(시작분, 끝분)] 또는 None(해석 못 함).
    요일마다 시간이 다르게 적힌 문자열은 해석하지 않는다 (판단 불가)."""
    if not text:
        return None
    ranges = []
    for h1, m1, nxt, h2, m2 in _RANGE.findall(text):
        a, b = int(h1) * 60 + int(m1), int(h2) * 60 + int(m2)
        if nxt or b <= a:
            b += 1440
        ranges.append((a, b))
    if not ranges:
        return None
    if _WEEKDAY.search(text) and len(set(ranges)) > 1:
        return None
    return sorted(set(ranges))


def budget_upper_jpy(budget_name):
    """'2001～3000円' → 3000, '～500円' → 500, '30001円～' → None (상한 없음)"""
    if not budget_name:
        return None
    nums = [int(n) for n in _BUDGET.findall(budget_name.replace(",", ""))]
    if not nums or budget_name.strip().endswith("～"):
        return None
    return max(nums)


def judge_shops(shops, *, at_min, budget_krw=None, budget_jpy=None, krw_per_jpy=None):
    """식당마다 '가능 · 불가 · 판단 불가'와 사유. 확인용 이름 · 주소 · 링크는 그대로 넘긴다."""
    out = []
    for s in shops or []:
        status, reasons = "가능", []
        ranges = shop_open_ranges(s.get("open_text"))
        if ranges is None:
            status, reasons = "판단 불가", ["영업시간 문자열을 해석하지 못함"]
        elif not any(a <= at_min < b for a, b in ranges):
            status, reasons = "불가", [f"{min_to_hm(at_min)}에 영업하지 않음"]
        if (budget_krw or budget_jpy) and status != "판단 불가":
            upper = budget_upper_jpy(s.get("budget_name"))
            if upper is None:
                status, reasons = "판단 불가", reasons + ["예산 구간 상한을 알 수 없음"]
            elif budget_jpy is not None:
                if upper > budget_jpy:
                    status, reasons = "불가", reasons + [f"예산 상한 {upper}엔 > {budget_jpy}엔"]
            elif krw_per_jpy is None:
                status, reasons = "판단 불가", reasons + ["환율을 가져오지 못해 원화 비교 불가"]
            elif upper * krw_per_jpy > budget_krw:
                status, reasons = "불가", reasons + [f"예산 상한 {upper}엔 ≈ {round(upper * krw_per_jpy):,}원 > {budget_krw:,}원"]
        out.append({"name": s.get("name"), "address": s.get("address"), "url": s.get("url"),
                    "genre": s.get("genre"), "genre_code": s.get("genre_code"),
                    "budget_name": s.get("budget_name"), "catch": s.get("catch"),
                    "status": status, "reasons": reasons})
    return out
