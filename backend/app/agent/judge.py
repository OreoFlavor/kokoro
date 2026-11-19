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
from itertools import permutations

RAIN_POP = 60                 # 이 이상이면 실외 불가 (%)
SLOT_MIN = 180                # OpenWeatherMap 예보 구간 길이 (3시간)
JUDGE_POOL = 4                # 순서를 계산할 후보 수 (4곳이면 최대 24가지)
EXCLUDE_TYPES = {"wholesaler"}    # 관광 후보가 아닌 유형 (설계 시험에서 도매시장이 섞였던 문제)

# 체류 시간 기본값 (기획서 4-2). 먼저 맞는 유형을 쓴다.
STAY_RULES = [
    ({"museum", "art_gallery"}, 60),
    ({"market", "shopping_mall", "department_store"}, 40),
    ({"buddhist_temple", "hindu_temple", "shinto_shrine", "place_of_worship", "church"}, 30),
    ({"park", "observation_deck", "plaza"}, 20),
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
        elif p.get("open_hours") is None:
            reason = "영업시간 정보가 없어 판단하지 않음"
        elif p.get("closed_that_day"):
            reason = "그날 휴무"
        elif not any(hm_to_min(c) > now_min for _, c in p["open_hours"]):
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
        if not _in_hours(a, d, p["open_hours"]):
            opens = min(hm_to_min(o) for o, _ in p["open_hours"])
            kind = "not_open" if a < opens else "closes"
            hours = ", ".join(f"{o}~{c}" for o, c in p["open_hours"])
            return None, {"place_id": pid, "kind": kind,
                          "detail": f"{min_to_hm(a)} 도착 · {min_to_hm(d)} 출발이 영업 구간({hours}) 밖"}
        if not p.get("indoor") and _rainy(a, d, slots):
            return None, {"place_id": pid, "kind": "rain",
                          "detail": f"{min_to_hm(a)}~{min_to_hm(d)} 강수확률 {RAIN_POP}% 이상 구간 (실외)"}
        close = next(hm_to_min(c) for o, c in p["open_hours"] if hm_to_min(o) <= a and d <= hm_to_min(c))
        stops.append({"place_id": pid, "name": p.get("name"), "indoor": bool(p.get("indoor")),
                      "walk_from_prev": w, "arrive": a, "depart": d, "stay": stays[pid], "close": close})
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
          counts, stay_override=None):
    """후보를 걸러내고, 가능한 순서를 모두 계산해 가장 좋은 코스를 고른다.
    counts: 시도할 곳 수 (큰 수부터. 예: 범위 "2~3곳" → [3, 2], "꼭 세 곳" → [3]).
            0 은 '들르지 않고 바로 복귀' — "여기 30분 더" 뒤 남은 장소를 모두 빼야 하는지 볼 때만 쓴다
    고르는 기준: 곳 수가 많은 것 → 총 도보 시간이 짧은 것"""
    usable, excluded = filter_candidates(places, now_min)
    pool, reserve = usable[:JUDGE_POOL], usable[JUDGE_POOL:]
    stays = {p["place_id"]: (stay_override or stay_min(p.get("types"))) for p in usable}

    failures, kinds, tried, why = {}, set(), 0, {}
    for k in counts:
        if k > len(pool) or k < 0:
            continue
        best = None
        for order in permutations(pool, k):
            tried += 1
            course, fail = simulate(order, now_min=now_min, deadline_min=deadline_min, origin=origin,
                                    return_label=return_label, walks=walks, slots=slots, stays=stays)
            if fail:
                failures[fail["place_id"]] = failures.get(fail["place_id"], 0) + 1
                kinds.add(fail["kind"])
                why.setdefault(fail["place_id"], fail["detail"])
                continue
            if best is None or course["total_walk"] < best["total_walk"]:
                best = course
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
            "tried_orders": tried, "failures": failures, "fail_kinds": sorted(kinds),
            "failure_names": {names.get(pid, pid): n for pid, n in failures.items()},
            "short_of_candidates": not any(0 <= k <= len(pool) for k in counts)}


def _fmt_course(c):
    return {"stops": [{**s, "arrive": min_to_hm(s["arrive"]), "depart": min_to_hm(s["depart"]),
                       "close": min_to_hm(s["close"]),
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
                    "genre": s.get("genre"), "budget_name": s.get("budget_name"),
                    "status": status, "reasons": reasons})
    return out
