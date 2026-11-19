"""메인 Agent 노드 — analyze · plan · execute · judge · respond (F3005 ~ F3011)

예제 step3 의 make_graph 안쪽 함수들을 이 도메인에 맞게 늘린 것.
LLM 은 analyze(의도 · 조건)와 respond(문장) 두 곳에서만 쓴다. plan 은 규칙, execute · judge 는 코드.
"""
import json
import re
import time
from datetime import datetime

from .. import config
from ..tools import TOOLS, fail
from ..tools.common import AREAS, JST
from .judge import JUDGE_POOL, _rainy, filter_candidates, hm_to_min, judge_shops, min_to_hm
from .memory import MAX_TURNS

DEFAULT_KINDS = ["박물관", "시장", "전망대"]     # 종류를 말하지 않았을 때 (기획 검증: "관광 명소"는 24시간 공원이 많음)
PER_KIND = 2                                   # 검색어마다 후보 몇 곳
DEFAULT_RADIUS = 1.0
MAX_RADIUS = 2.0
RADIUS_STEP = 0.5
FATAL_CODES = {"INVALID_KEY", "RATE_LIMIT"}    # 다시 해도 같은 실패 → 재계획하지 않고 안내
NO_TOOL_INTENTS = {"chitchat", "help"}
STATION_TYPES = {"train_station", "transit_station", "subway_station"}
COND_KEYS = ("area", "use_location", "return_place", "return_time", "duration_min", "count_min", "count_max",
             "count_exact", "kinds", "indoor_only", "include_meal", "meal_keyword", "budget_krw", "budget_jpy")
COND_NAMES = {"area": "지역", "return_place": "복귀 지점", "return_time": "복귀 시각", "duration_min": "남은 시간(분)",
              "count_min": "최소 곳 수", "count_max": "최대 곳 수", "kinds": "종류", "indoor_only": "실내만",
              "include_meal": "식사 포함", "meal_keyword": "음식", "budget_krw": "예산(원)", "budget_jpy": "예산(엔)"}
REQUEST_WORDS = re.compile(r"추천|코스|어디\s*(갈|가)|갈\s*곳|돌\s*(곳|고)|짜\s*줘|가볼|가 볼")


def now_of(state) -> datetime:
    """기준 시각 — 덮어쓴 값이 있으면 그것, 없으면 지금 (일본 시각)"""
    if state.get("now"):
        t = datetime.fromisoformat(state["now"])
        return t.astimezone(JST) if t.tzinfo else t.replace(tzinfo=JST)
    return datetime.now(JST)


def counts_of(cond) -> list:
    """시도할 곳 수 (큰 수부터). 정확한 수면 그 수만, 범위면 범위 안, 말하지 않았으면 2~3곳"""
    if cond.get("count_exact") and cond.get("count_max"):
        return [cond["count_max"]]
    hi = cond.get("count_max") or 3
    lo = cond.get("count_min") or (2 if not cond.get("count_max") else hi)
    return list(range(hi, max(lo, 1) - 1, -1))


def deadline_of(cond, now: datetime):
    """복귀 시각(분). 복귀 시각을 말했으면 그것, 남은 시간을 말했으면 지금 + 남은 시간"""
    now_min = now.hour * 60 + now.minute
    if cond.get("return_time"):
        return hm_to_min(cond["return_time"])
    if cond.get("duration_min"):
        return now_min + int(cond["duration_min"])
    return None


def start_min_of(state) -> int:
    """첫 출발 시각(분) — 보통 지금, "여기 30분 더"면 현재 장소의 늦춘 출발 시각"""
    if state.get("resume"):
        return state["resume"]["start_min"]
    now = now_of(state)
    return now.hour * 60 + now.minute


# 모델이 채운 값이 실제 문장에 근거가 있는지 확인하는 표현 — 없으면 그 값을 버린다 (4.2: 임의로 채우지 않는다)
_GROUNDS = {
    "duration_min": r"\d+\s*(시간|분)|(한|두|세|네|다섯)\s*시간|반나절",
    "return_time": r"\d{1,2}\s*(시|:)",
    "count_min": r"곳|군데|\d+\s*개|(한|두|세|네|다섯)\s*개",
    "count_max": r"곳|군데|\d+\s*개|(한|두|세|네|다섯)\s*개",
    "budget_krw": r"원|만\s*원",
    "budget_jpy": r"엔|円",
    "return_place": r"역|호텔|숙소|으로|로\s*(돌아|복귀)|까지",
    "extend_min": r"\d+\s*분|시간",
    "use_location": r"현재\s*위치|지금\s*위치|내\s*위치|근처|여기",
}
FOLLOW_WORDS = re.compile(r"같은\s*조건|그대로|아까|방금|대신|바꿔|바꾸|만\s|더\s*있을|한\s*곳\s*더")


def ground_conditions(cond: dict, text: str) -> list:
    """문장에 근거가 없는 조건을 비우고, 비운 이름을 돌려준다"""
    dropped = []
    for k, pattern in _GROUNDS.items():
        if cond.get(k) not in (None, False, [], "") and not re.search(pattern, text):
            cond[k] = None
            dropped.append(k)
    for k in ("return_place", "area"):                       # 장소 이름은 그 이름이 문장에 실제로 있어야 한다
        v = cond.get(k)
        if v and str(v).replace(" ", "") not in text.replace(" ", ""):
            cond[k] = None
            dropped.append(k)
    if cond.get("count_min") is None and cond.get("count_max") is None:
        cond["count_exact"] = False
    return dropped


def make_nodes(llm_analyze, llm_answer, emit, judge_fn):
    # ── Tool 호출 (예제 run_tool): 앞뒤로 이벤트, 없는 Tool 은 NOT_FOUND, 같은 입력은 캐시 ──
    def run_tool(state, name, **args):
        key = name + ":" + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        if key in state["cache"]:                                  # 재계획 때 이미 받은 결과 (F3009)
            out = state["cache"][key]
            state["tool_log"].append({"tool": name, "args": args, "ok": out["ok"],
                                      "code": None if out["ok"] else out["error"]["code"], "cached": True})
            return out
        emit("tool.call", tool=name, args=args)
        t0 = time.perf_counter()
        tool = TOOLS.get(name)
        out = tool.run(**args) if tool else fail("NOT_FOUND", f"없는 Tool: {name}")
        ms = round((time.perf_counter() - t0) * 1000)
        code = None if out["ok"] else out["error"]["code"]
        emit("tool.result", tool=name, ok=out["ok"], error_code=code, duration_ms=ms)
        state["cache"][key] = out
        state["tool_log"].append({"tool": name, "args": args, "ok": out["ok"], "code": code, "cached": False})
        if not out["ok"]:
            state["tool_errors"].append({"tool": name, "code": code, "message": out["error"]["message"]})
        return out

    def where_args(cond, state):
        """검색 기준: 기기 좌표가 있으면 좌표, 없으면 지역 이름"""
        loc = state.get("location")
        if loc and (cond.get("use_location") or not cond.get("area")):
            return {"lat": loc["lat"], "lng": loc["lng"]}
        return {"area": cond["area"]}

    # ── ① analyze (F3005): 모델은 의도와 조건만 채운다. 빠진 조건 판단은 코드가 ──
    def analyze(state):
        now = now_of(state)
        memory = state.get("memory")
        raw = llm_analyze(state["user"], now, bool(state.get("location")), memory)
        cond = {k: raw.get(k) for k in COND_KEYS + ("extend_min",)}
        notes = []
        dropped = ground_conditions(cond, state["user"])
        if dropped:                                                          # 모델이 추측해 넣은 값 → 버린다
            emit("decision", kind="drop_ungrounded", value=dropped, reason="요청 문장에 근거가 없는 조건")
        if cond["area"] and cond["area"] not in AREAS:                       # 지원 지역 밖이면 채우지 않는다
            notes.append(f"'{cond['area']}'는 지원하지 않는 지역이라 위치로 쓰지 않았습니다.")
            cond["area"] = None
        if cond["return_time"] and not re.fullmatch(r"\d{1,2}:\d{2}", str(cond["return_time"])):
            cond["return_time"] = None
        now_min = now.hour * 60 + now.minute
        if cond["return_time"] and hm_to_min(cond["return_time"]) <= now_min:   # "6시까지" → 18:00
            h, m = map(int, cond["return_time"].split(":"))
            cond["return_time"] = f"{h + 12:02d}:{m:02d}" if h < 12 and (h + 12) * 60 + m > now_min else None
            if cond["return_time"] is None:
                notes.append("복귀 시각이 이미 지났습니다.")
        if cond.get("count_min") and cond.get("count_min") == cond.get("count_max"):   # "세 곳" = 정확한 수 → 줄이지 않는다
            cond["count_exact"] = True
        cond["kinds"] = [k for k in (cond.get("kinds") or []) if k] or None
        extend_min = cond.pop("extend_min", None)
        if extend_min:                      # "여기 30분 더": 30분은 머무는 시간이지 남은 시간이 아니고, '여기'는 기기 좌표가 아니다
            if cond.get("duration_min") == extend_min:
                cond["duration_min"] = None
            cond["use_location"] = False

        # ── 후속 요청 (F3010): 이번 문장에서 말한 조건만 덮어쓰고 나머지는 이전 값을 유지한다 ──
        prev = (memory or {}).get("conditions") or {}
        said = {k for k in COND_KEYS if cond.get(k) not in (None, False, [], "")}
        explicit = (bool(raw.get("follow_up")) or bool(extend_min)          # 이어서 바꾸는 말이라고 분명히 함
                    or bool(FOLLOW_WORDS.search(state["user"])))           # 모델이 놓쳐도 표현으로 한 번 더 본다
        follow_up = bool(prev) and (explicit or (raw.get("intent") in (None, "course")
                                                 and not (said & {"area", "use_location", "return_time", "duration_min"})))
        new_area = "area" in said and prev.get("area") and cond["area"] != prev.get("area")
        if follow_up and new_area and not FOLLOW_WORDS.search(state["user"]):   # 다른 지역을 말하면 새 일정
            follow_up = False
        changed = []
        if follow_up:
            merged = dict(prev)
            for k in said:
                merged[k] = cond[k]
            if said & {"count_min", "count_max"}:                            # 곳 수는 세 칸을 함께 바꾼다
                merged["count_exact"] = bool(cond.get("count_exact"))
            if new_area and "return_place" not in said:                      # 복귀 지점은 지역에 묶인 값
                merged["return_place"] = None
            if "return_time" in said:                                        # 복귀 기준은 하나만
                merged["duration_min"] = None
            elif "duration_min" in said:
                merged["return_time"] = None
            changed = sorted(k for k in said if prev.get(k) != cond.get(k))
            cond = merged
            emit("decision", kind="follow_up", value=changed, reason="이전 조건을 이어받아 바뀐 조건만 갱신")
            if changed:
                notes.append("이전 조건에서 바뀐 것: " + ", ".join(
                    f"{COND_NAMES.get(k, k)} {prev.get(k) if prev.get(k) not in (None, False) else '없음'} → {cond.get(k)}"
                    for k in changed) + " (나머지 조건은 그대로)")
        cond["radius_km"] = DEFAULT_RADIUS
        user_conditions = {k: cond.get(k) for k in COND_KEYS}

        # ── "여기 30분 더 있을래": 이전 코스에서 지금 머무는 장소를 찾고, 그 출발만 늦춘다 ──
        resume = None
        if extend_min:
            course = (memory or {}).get("course") or []
            here = next((i for i, s in enumerate(course)
                         if hm_to_min(s["arrive"]) <= now_min < hm_to_min(s["depart"])), None)
            if here is None:
                notes.append(f"이전 코스에서 지금({min_to_hm(now_min)}) 머무는 장소를 찾지 못해 {extend_min}분 연장을 반영하지 못했습니다.")
            else:
                stop = course[here]
                resume = {"stop": stop, "extend_min": int(extend_min), "remaining": course[here + 1:],
                          "start_min": hm_to_min(stop["depart"]) + int(extend_min)}
                notes.append(f"{stop['name']}에서 {extend_min}분 더 머물러 {min_to_hm(resume['start_min'])}에 출발하는 것으로 "
                             f"남은 코스를 다시 판단했습니다 (원래 출발 {stop['depart']}).")
                emit("decision", kind="extend_stay", value=extend_min, reason=f"현재 장소 {stop['name']}")

        intent = raw.get("intent") or "course"
        if intent not in ("course", "rate", "chitchat", "help"):
            intent = "course"
        if follow_up and explicit and intent in ("chitchat", "help"):        # 이전 요청을 이어 바꾸는 말 → 코스
            intent = "course"
        if intent == "chitchat" and REQUEST_WORDS.search(state["user"]):     # 요청 표현이 있으면 인사가 아니다
            emit("decision", kind="intent_override", value="course",
                 reason=f"모델은 chitchat 으로 봤지만 요청 표현이 있음")
            intent = "course"
        missing = []
        if intent == "course":
            if not cond["area"] and not state.get("location"):
                missing.append("location")
            if not cond["return_time"] and not cond["duration_min"]:
                missing.append("time")
        emit("decision", kind="intent", value=intent, reason=raw.get("intent_reason"))
        if missing:
            emit("decision", kind="clarify", value=missing, reason="계산할 기준(위치 · 복귀 시각)이 없음")
        return {"intent": intent, "intent_reason": raw.get("intent_reason"), "conditions": cond,
                "follow_up": follow_up, "changed": changed, "user_conditions": user_conditions, "resume": resume,
                "missing": missing, "notes": notes, "replan_count": 0, "replan_reasons": [],
                "strategy": None, "stop_reason": None, "candidates": [], "replaced": [], "details": {},
                "walks": {}, "slots": [], "shops_raw": [], "rate": None, "cache": {}, "tool_log": [],
                "tool_errors": [], "evidence": [], "fatal": None, "judged": {}, "feasible": False,
                "shops": [], "plan_steps": []}

    # ── ② plan (F3006 · F3009): 규칙으로 Tool 순서를 정한다. 재계획이면 실패 원인에 맞는 전략 ──
    def plan(state):
        cond = dict(state["conditions"])
        if not state.get("judged"):                                       # 첫 계획
            if state["intent"] == "rate":
                steps = ["rate"]
            elif state.get("resume"):                                     # "여기 30분 더" → 남은 코스만 다시 판단
                steps = ["resume_points", "weather", "details", "walking"]
            else:
                steps = (["resolve_points"] + ["search_candidates", "weather", "details", "walking"]
                         + (["restaurants"] if cond.get("include_meal") else [])
                         + (["rate"] if cond.get("include_meal") and cond.get("budget_krw") else []))
            return {"plan_steps": steps, "strategy": None}

        if state.get("resume"):             # "30분 더"는 남은 코스만 다시 본다 — 새 후보를 찾지 않는다 (0곳 = 바로 복귀까지 이미 계산함)
            return {"strategy": None, "plan_steps": [], "stop_reason": "no_strategy"}
        j = state["judged"]
        kinds = set(j.get("fail_kinds") or [])
        cands = list(state["candidates"])
        fetched = [c for c in cands if c["place_id"] in state["details"]]
        reserve = [c for c in cands if c["place_id"] not in state["details"]]
        strategy, steps, reason, replaced = None, [], "", list(state["replaced"])

        if "rain" in kinds and not cond.get("indoor_only"):
            strategy, steps = "indoor", ["search_candidates", "details", "walking"]
            cond["indoor_only"] = True
            reason = "비 예보 구간의 실외 장소가 막혀 실내 장소로 다시 검색"
        elif reserve and j.get("failures"):
            pid = max(j["failures"], key=j["failures"].get)               # 실패 사유에 가장 많이 나온 장소
            out = next((c for c in fetched if c["place_id"] == pid), None)
            if out:
                cands = [c for c in cands if c["place_id"] != pid]
                replaced.append({"place_id": pid, "name": out.get("name"),
                                 "reason": f"판단 실패 {j['failures'][pid]}회로 예비 후보와 교체"})
                strategy, steps = "replace", ["details", "walking"]
                reason = f"'{out.get('name')}'을(를) 예비 후보 '{reserve[0].get('name')}'(으)로 교체"
        if strategy is None and not cond.get("count_exact") and min(counts_of(cond)) > 1:
            strategy, steps = "reduce", []
            cond["count_min"] = min(counts_of(cond)) - 1
            cond["count_max"] = cond.get("count_max") or 3
            reason = f"곳 수를 {cond['count_min']}곳까지 줄여 다시 판단 (곳 수를 정해 말하지 않았음)"
        if strategy is None and cond.get("radius_km", DEFAULT_RADIUS) < MAX_RADIUS:
            cond["radius_km"] = min(MAX_RADIUS, cond.get("radius_km", DEFAULT_RADIUS) + RADIUS_STEP)
            strategy, steps = "radius", ["search_candidates", "details", "walking"]
            reason = f"교체할 예비 후보가 없어 반경을 {cond['radius_km']}km로 넓혀 새 후보를 검색"
        if strategy is None:                                              # 적용할 전략이 없다 → 횟수를 쓰지 않고 응답
            return {"strategy": None, "plan_steps": [], "stop_reason": "no_strategy"}

        count = state["replan_count"] + 1
        emit("replan", count=count, strategy=strategy, reason=reason)
        return {"conditions": cond, "candidates": cands, "replaced": replaced, "strategy": strategy,
                "plan_steps": steps, "replan_count": count,
                "replan_reasons": state["replan_reasons"] + [f"{count}회: {reason}"]}

    # ── ③ execute (F3007): 계획대로 Tool 을 부르고, 앞 결과를 다음 입력으로 넘긴다 ──
    def execute(state):
        s = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
             for k, v in state.items()}                                   # 이 노드에서 고칠 사본
        cond, notes, ev = s["conditions"], s["notes"], s["evidence"]
        now = now_of(s)
        fatal = None

        def check_fatal(out, tool):
            nonlocal fatal
            if not out["ok"] and out["error"]["code"] in FATAL_CODES and fatal is None:
                fatal = {"tool": tool, "code": out["error"]["code"], "message": out["error"]["message"]}

        for step in s["plan_steps"]:
            if fatal:
                break
            if step == "resume_points":                                   # 지금 머무는 장소에서 다시 출발 (F3010)
                r, mem = s["resume"], s.get("memory") or {}
                st = r["stop"]
                s["origin"] = {"label": st["place_id"], "place_id": st["place_id"], "name": st["name"],
                               "lat": st.get("lat"), "lng": st.get("lng")}
                s["return_point"] = dict(mem.get("return_point") or s["origin"])
                s["candidates"] = [{k: x.get(k) for k in ("place_id", "name", "types", "indoor", "lat", "lng")}
                                   for x in r["remaining"]]
                ev.append(f"Memory → 현재 장소 {st['name']}, 남은 장소 {len(r['remaining'])}곳")

            elif step == "resolve_points":                                # 출발 · 복귀 지점
                loc = s.get("location")
                ret = None
                if cond.get("return_place"):
                    out = run_tool(s, "search_spots", **where_args(cond, s), query=cond["return_place"],
                                   radius_km=DEFAULT_RADIUS)
                    check_fatal(out, "search_spots")
                    if out["ok"]:
                        sp = out["data"]["spots"][0]
                        ret = {"label": sp["place_id"], "place_id": sp["place_id"], "name": sp["name"],
                               "lat": sp["lat"], "lng": sp["lng"]}
                        ev.append(f"search_spots('{cond['return_place']}') → 복귀 지점 {sp['name']}")
                    else:
                        notes.append(f"복귀 지점 '{cond['return_place']}'을(를) 찾지 못해 출발 지점으로 돌아온다고 보고 계산했습니다.")
                if loc:
                    origin = {"label": "origin", "lat": loc["lat"], "lng": loc["lng"], "name": "현재 위치"}
                elif ret:
                    origin = dict(ret)
                    notes.append(f"현재 위치를 받지 못해 복귀 지점({ret['name']})에서 출발한다고 보고 계산했습니다.")
                else:
                    lat, lng = AREAS[cond["area"]]
                    origin = {"label": "origin", "lat": lat, "lng": lng, "name": f"{cond['area']} 중심"}
                    notes.append(f"현재 위치를 받지 못해 '{cond['area']}' 중심 좌표에서 출발한다고 보고 계산했습니다.")
                s["origin"], s["return_point"] = origin, ret or dict(origin)

            elif step == "search_candidates":                             # F3002 후보
                kinds = cond.get("kinds") or DEFAULT_KINDS
                seen = {r["place_id"] for r in s["replaced"]} | {s["return_point"].get("place_id")}
                found, basis = [], None
                for kw in kinds:
                    out = run_tool(s, "search_spots", **where_args(cond, s), query=kw,
                                   radius_km=cond.get("radius_km", DEFAULT_RADIUS),
                                   indoor_only=bool(cond.get("indoor_only")))
                    check_fatal(out, "search_spots")
                    if not out["ok"]:
                        continue
                    basis = basis or out["data"]
                    picked = [sp for sp in out["data"]["spots"]
                              if sp["place_id"] not in seen and not set(sp["types"]) & STATION_TYPES][:PER_KIND]
                    seen |= {sp["place_id"] for sp in picked}
                    found += picked
                    ev.append(f"search_spots('{kw}', 반경 {out['data']['searched']['radius_km']}km) → {len(out['data']['spots'])}곳 중 {len(picked)}곳")
                # 재검색이면 새 결과로 바꾸되, 이미 상세를 받은 후보는 뒤에 이어 둔다 (캐시 재사용)
                keep = [c for c in s["candidates"] if c["place_id"] not in {f["place_id"] for f in found}
                        and not (cond.get("indoor_only") and not c.get("indoor"))]
                s["candidates"] = found + keep
                if basis and basis.get("basis_note") and basis["basis_note"] not in notes:
                    notes.append(basis["basis_note"])

            elif step == "weather":                                       # F3008 비 판단용
                out = run_tool(s, "get_weather", **where_args(cond, s), target_date=now.date().isoformat())
                if out["ok"]:
                    s["slots"] = [{"time": x["time"], "pop": x["pop"]} for x in out["data"]["slots"]]
                    ev.append(f"get_weather({now.date()}) → 3시간 구간 {len(s['slots'])}개")
                else:
                    notes.append(f"날씨를 확인하지 못해({out['error']['code']}) 비 조건은 판단하지 않았습니다.")

            elif step == "details":                                       # F3003 — 판단할 4곳이 찰 때까지만 부른다
                now_min = start_min_of(s)                         # "30분 더"면 늦춘 출발 시각 기준
                before = set(s["details"])
                for c in s["candidates"]:
                    fetched = [x for x in s["candidates"] if x["place_id"] in s["details"]]
                    usable, _ = filter_candidates([_place_of(x, s["details"]) for x in fetched], now_min)
                    if len(usable) >= JUDGE_POOL:
                        break
                    if c["place_id"] in s["details"]:
                        continue
                    out = run_tool(s, "get_spot_detail", place_id=c["place_id"], visit_date=now.date().isoformat())
                    check_fatal(out, "get_spot_detail")
                    if fatal:
                        break
                    s["details"][c["place_id"]] = out["data"] if out["ok"] else None
                in_use = [c["place_id"] for c in s["candidates"] if c["place_id"] in s["details"]]
                reused = [pid for pid in in_use if pid in before]
                for pid in reused:                                        # 재계획 때 이미 받은 상세는 다시 부르지 않는다 (F3009)
                    s["tool_log"].append({"tool": "get_spot_detail", "args": {"place_id": pid}, "ok": True,
                                          "code": None, "cached": True})
                ev.append(f"get_spot_detail × {len(in_use)}곳 (새로 {len(in_use) - len(reused)}곳, 재사용 {len(reused)}곳)")

            elif step == "walking":                                       # F3008 도보 시간 (현재 위치 · 후보 · 복귀)
                now_min = start_min_of(s)
                fetched = [x for x in s["candidates"] if x["place_id"] in s["details"]]
                usable, _ = filter_candidates([_place_of(x, s["details"]) for x in fetched], now_min)
                pool = [p["place_id"] for p in usable[:JUDGE_POOL]]
                o, r = s["origin"], s["return_point"]
                labels = [o["label"]] + pool + ([r["label"]] if r["label"] != o["label"] else [])
                need = [(a, b) for a in labels for b in labels if a != b and f"{a}|{b}" not in s["walks"]]
                if len(labels) >= 2 and need:
                    args = {"place_ids": pool}
                    args["origin"] = o["place_id"] if o.get("place_id") else {"lat": o["lat"], "lng": o["lng"]}
                    if r["label"] != o["label"]:
                        args["return_point"] = r["place_id"] if r.get("place_id") else {"lat": r["lat"], "lng": r["lng"]}
                    out = run_tool(s, "get_walking_times", **args)
                    check_fatal(out, "get_walking_times")
                    if out["ok"]:
                        for p in out["data"]["pairs"]:
                            s["walks"][f"{p['from']}|{p['to']}"] = p["walk_min"]
                        ev.append(f"get_walking_times({len(labels)}지점) → {len(out['data']['pairs'])}쌍 도보 시간")
                elif len(labels) >= 2:                                    # 필요한 쌍을 이미 다 받았다 → 다시 부르지 않는다
                    s["tool_log"].append({"tool": "get_walking_times", "args": {"points": labels}, "ok": True,
                                          "code": None, "cached": True})
                    ev.append(f"get_walking_times({len(labels)}지점) → 이미 받은 도보 시간 재사용")

            elif step == "restaurants":                                   # F3004 보조 정보
                o = s["origin"]
                out = run_tool(s, "search_restaurants", lat=o["lat"], lng=o["lng"],
                               keyword=cond.get("meal_keyword"))
                if out["ok"]:
                    s["shops_raw"] = out["data"]["shops"][:5]
                    ev.append(f"search_restaurants → {len(out['data']['shops'])}곳 중 {len(s['shops_raw'])}곳")
                else:
                    notes.append(f"식당 정보를 가져오지 못했습니다({out['error']['code']}). 식당 없이 코스를 짰습니다.")

            elif step == "rate":
                out = run_tool(s, "get_jpy_rate")
                if out["ok"]:
                    s["rate"] = out["data"]
                    ev.append(f"get_jpy_rate → 1엔 = {out['data']['krw_per_jpy']}원 ({out['data']['used_date']})")
                    if out["data"].get("note"):
                        notes.append(out["data"]["note"])
                else:
                    notes.append(f"환율을 가져오지 못했습니다({out['error']['code']}).")

        keys = ("origin", "return_point", "candidates", "details", "walks", "slots", "shops_raw", "rate",
                "cache", "tool_log", "tool_errors", "evidence", "notes")
        return {**{k: s.get(k) for k in keys}, "fatal": fatal,
                **({"stop_reason": "fatal"} if fatal else {})}

    # ── ④ judge (F3008): 계산은 코드가 ──
    def judge_node(state):
        cond, now = state["conditions"], now_of(state)
        now_min = start_min_of(state)                   # 첫 출발 시각 (보통 지금, "30분 더"면 늦춘 시각)
        fetched = [c for c in state["candidates"] if c["place_id"] in state["details"]]
        places = [_place_of(c, state["details"]) for c in fetched]
        walks = {tuple(k.split("|", 1)): v for k, v in state["walks"].items()}
        o, r = state["origin"], state["return_point"]
        j = judge_fn(places=places, walks=walks, slots=state["slots"], now_min=now_min,
                     deadline_min=deadline_of(cond, now), origin=o["label"], return_label=r["label"],
                     counts=(list(range(len(state["resume"]["remaining"]), -1, -1)) if state.get("resume")
                             else counts_of(cond)))          # "30분 더"면 남은 곳 전부 → 하나씩 빼며 → 바로 복귀까지
        shops = []
        if state["shops_raw"]:
            at = hm_to_min(j["course"]["return_arrive"]) if j.get("feasible") else now_min
            shops = judge_shops(state["shops_raw"], at_min=at, budget_krw=cond.get("budget_krw"),
                                budget_jpy=cond.get("budget_jpy"),
                                krw_per_jpy=(state.get("rate") or {}).get("krw_per_jpy"))
        stop = None
        if not j.get("feasible") and state["replan_count"] >= config.MAX_REPLAN:
            stop = "limit"
        return {"judged": j, "feasible": bool(j.get("feasible")), "shops": shops,
                **({"stop_reason": stop} if stop else {})}

    # ── ⑤ respond (F3011): 모델은 판단 결과만 보고 문장을 만든다 ──
    def respond(state):
        facts = build_facts(state)
        # 보조 정보(식당 이름 · 주소 · 링크) · 근거 · 출처 줄은 모델에게 맡기지 않고 코드가 끝에 붙인다
        # (F3011 — 모델이 빠뜨리거나 고칠 수 없게. 링크 · 크레딧은 이용 조건이기도 하다)
        fixed = ("식당(보조 정보):", "근거:", "출처:")
        tail = [x for x in facts if x.startswith(fixed)]
        body = [x for x in facts if not x.startswith(fixed)]
        try:
            answer = llm_answer(state["user"], state.get("intent"), body)
        except Exception as e:                                            # 오류 원문은 띄우지 않는다
            emit("decision", kind="answer_fallback", value=type(e).__name__, reason="응답 LLM 호출 실패")
            answer = "\n".join(body)
        if tail:
            answer = answer.rstrip() + "\n\n" + "\n".join(tail)
        return {"facts": facts, "answer": answer, "memory": build_memory(state, answer)}

    return {"analyze": analyze, "plan": plan, "execute": execute, "judge": judge_node, "respond": respond}


def build_memory(state, answer) -> dict:
    """다음 요청에 넘길 요약 (F3010). Tool 원본(상세 · 도보 시간 · 식당 · 캐시)은 넣지 않는다."""
    prev = state.get("memory") or {}
    now = now_of(state)
    turns = ((prev.get("turns") or []) + [{"user": state["user"], "answer": str(answer)[:300]}])[-MAX_TURNS:]
    mem = {**prev, "turns": turns, "last_intent": state.get("intent"), "updated_at": now.isoformat()}
    if state.get("intent") != "course":                       # 인사 · 사용법 · 환율은 조건 · 코스를 건드리지 않는다
        return mem

    cond = dict(state.get("user_conditions") or {})
    if cond.get("duration_min") and not cond.get("return_time"):   # "30분 남았어"는 그 시각 기준 → 복귀 시각으로 바꿔 둔다
        cond["return_time"] = min_to_hm(deadline_of(cond, now))
        cond["duration_min"] = None
    mem["conditions"] = cond
    for k in ("origin", "return_point"):
        if state.get(k):
            mem[k] = {x: state[k].get(x) for x in ("label", "place_id", "name", "lat", "lng")}

    j = state.get("judged") or {}
    if j.get("feasible"):
        info = {c["place_id"]: c for c in state.get("candidates", [])}
        new = [{"place_id": s["place_id"], "name": s["name"], "arrive": s["arrive"], "depart": s["depart"],
                **{k: info.get(s["place_id"], {}).get(k) for k in ("types", "indoor", "lat", "lng")}}
               for s in j["course"]["stops"]]
        r = state.get("resume")
        if r:                                                 # 지금 장소까지의 이전 코스 + 늦춘 출발 + 새로 판단한 남은 코스
            old = prev.get("course") or []
            here = next(i for i, s in enumerate(old) if s["place_id"] == r["stop"]["place_id"])
            new = old[:here] + [{**old[here], "depart": min_to_hm(r["start_min"])}] + new
            mem["origin"] = prev.get("origin", mem.get("origin"))
        mem["course"], mem["course_feasible"] = new, True
    return mem


def _place_of(c, details):
    d = details.get(c["place_id"])
    return {"place_id": c["place_id"], "name": c.get("name"), "types": c.get("types"), "indoor": c.get("indoor"),
            "detail_ok": d is not None, "open_hours": d.get("open_hours") if d else None,
            "closed_that_day": d.get("closed_that_day") if d else None}


# ── 응답에 넘길 '이 값만 사용' 목록 ─────────────────────────
SOURCES = ("출처: 장소 · 도보 시간 Google Maps / 식당 Powered by ホットペッパーグルメ Webサービス / "
           "Weather data © OpenWeather / 환율: 한국은행 ECOS")


def build_facts(state) -> list:
    f = []
    intent = state.get("intent")
    if intent == "chitchat":
        return ["인사 · 감사 표현이다. Tool 없이 짧게 답한다."]
    if intent == "help":
        return ["사용법 안내: 지역(또는 현재 위치)과 돌아갈 시각 · 장소를 말하면 걸어서 돌 코스를 짜 준다.",
                "예: '난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳'"]
    if state.get("missing"):
        ask = {"location": "어느 지역(또는 현재 위치)에서 출발하는지", "time": "몇 시까지 어디로 돌아가야 하는지(또는 남은 시간)"}
        return ["되묻기: " + ", ".join(ask[m] for m in state["missing"]) + "를 물어본다. 코스는 아직 짜지 않는다."] \
            + [f"안내: {n}" for n in state.get("notes", [])]
    if state.get("fatal"):
        fa = state["fatal"]
        what = "API 키 설정(.env)을 확인" if fa["code"] == "INVALID_KEY" else "호출 한도를 넘었으니 잠시 뒤 다시 시도"
        f.append(f"설정 안내: {fa['tool']} 실패({fa['code']}) — {what}해 달라고 안내한다. 재계획하지 않았다.")
    if intent == "rate":
        r = state.get("rate")
        f.append(f"환율: 1엔 = {r['krw_per_jpy']}원 ({r['used_date']} 기준)" if r else "환율을 가져오지 못했다.")
        f += [f"안내: {n}" for n in state.get("notes", [])]
        return f + ["출처: 한국은행 ECOS"]

    j = state.get("judged") or {}
    cond = state.get("conditions", {})
    if j.get("feasible") and j["count"] == 0:
        c = j["course"]
        f.append(f"남은 장소를 모두 빼야 복귀 시각에 맞는다: {state['origin']['name']}에서 {min_to_hm(start_min_of(state))} 출발 → "
                 f"{state['return_point']['name']} {c['return_arrive']} 도착 예상 (도보 {c['walk_back']}분)")
    elif j.get("feasible"):
        c = j["course"]
        f.append(f"추천 코스 ({j['count']}곳, 출발 {state['origin']['name']}):")
        for i, st in enumerate(c["stops"], 1):
            f.append(f"{i}. {st['name']} — 도착 {st['arrive']} · 출발 {st['depart']} (체류 {st['stay']}분, "
                     f"앞에서 도보 {st['walk_from_prev']}분, 늦어도 {st['latest_depart']}에 출발해야 함 — 폐장 {st['close']} · 복귀 시각 기준 역산)")
        f.append(f"복귀: {state['return_point']['name']} {c['return_arrive']} 도착 예상 (도보 {c['walk_back']}분, "
                 f"총 도보 {c['total_walk']}분, 복귀 시각 {min_to_hm(deadline_of(cond, now_of(state)))})")
        markets = {x["place_id"] for x in state["candidates"] if "market" in (x.get("types") or [])}
        if any(st["place_id"] in markets and _rainy(hm_to_min(st["arrive"]), hm_to_min(st["depart"]), state.get("slots"))
               for st in c["stops"]):                                     # 비 예보 시간에 시장에 머물 때만
            f.append("안내: 시장 · 상점가는 실내로 판단했지만 일부 실외일 수 있다.")
    elif not state.get("fatal"):
        f.append("조건을 모두 만족하는 코스를 찾지 못했다.")
        if j.get("failure_names"):
            f.append("판단 실패가 많았던 곳: " + ", ".join(f"{k}({v}회)" for k, v in j["failure_names"].items()))
        if j.get("fail_kinds"):
            kind_txt = {"closes": "폐장 전에 다 못 봄", "not_open": "개장 전 도착", "rain": "비 예보(실외)",
                        "return_late": "복귀 시각 초과", "no_route": "도보 경로 없음"}
            f.append("실패 이유: " + ", ".join(kind_txt.get(k, k) for k in j["fail_kinds"]))
        if j.get("short_of_candidates"):
            f.append("판단할 수 있는 후보 수가 요청한 곳 수보다 적다.")
        stop = state.get("stop_reason")
        if stop == "limit":
            f.append(f"재계획 상한({config.MAX_REPLAN}회)에 도달해 멈췄다.")
        elif stop == "no_strategy":
            f.append("더 적용할 재계획 전략이 없어 멈췄다 (반경 최대 · 예비 후보 없음).")
        f.append("조건 조정 제안: " + ("곳 수를 줄이거나 " if cond.get("count_exact") else "") + "복귀 시각을 늦추면 다시 짜 볼 수 있는지 되묻는다.")
    for r in state.get("replan_reasons", []):
        f.append(f"재계획 {r}")
    for e in (j.get("excluded") or []) + (j.get("dropped") or []):
        f.append(f"제외: {e['name']} — {e['reason']}")
    for r in state.get("replaced", []):
        f.append(f"제외: {r['name']} — {r['reason']}")
    if cond.get("radius_km", DEFAULT_RADIUS) != DEFAULT_RADIUS:
        f.append(f"안내: 후보를 찾으려고 반경을 {DEFAULT_RADIUS}km에서 {cond['radius_km']}km로 넓혀 검색했다.")
    for s in state.get("shops", []):
        f.append(f"식당(보조 정보): {s['name']} · {s['genre']} · 예산 {s['budget_name'] or '정보 없음'} · {s['status']}"
                 + (f"({', '.join(s['reasons'])})" if s["reasons"] else "") + f" · {s['address']} · {s['url']}")
    for n in state.get("notes", []):
        f.append(f"안내: {n}")
    for e in state.get("tool_errors", []):
        if not state.get("fatal") or e["tool"] != state["fatal"]["tool"]:
            label = "결과 없음" if e["code"] == "NO_DATA" else "Tool 실패"     # NO_DATA 는 조회는 됐지만 비어 있음
            f.append(f"{label}: {e['tool']} {e['code']} — {e['message']}")
    if state.get("evidence"):
        f.append("근거: " + " / ".join(state["evidence"]))
    f.append("안내: 영업시간은 Google 정보 기준이라 실제와 다를 수 있다.")
    f.append(SOURCES)
    return f
