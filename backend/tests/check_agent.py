"""메인 Agent 확인 (요구사항정의서 4.2 · NF3004) — 가짜 응답 모드에서 돈다 (외부 API 키 · 네트워크 불필요)

실행 (backend 폴더에서):
    python -m tests.check_agent            가짜 LLM (GMS 없이)
    python -m tests.check_agent --gms      진짜 LLM(GMS)으로 분석 · 응답 (Tool 은 여전히 가짜 응답)
    python -m tests.check_agent --quiet    답변 본문은 줄이고 확인 결과만

기준 시각은 내일(월요일이면 모레) 15:00 일본 시각으로 고정한다 — 가짜 데이터의 미술관은 월요일 휴무.
"""
import os
import sys
from datetime import datetime, timedelta

from app import config
from app.agent import make_graph, run_agent
from app.agent.fakes import fake_analyze, fake_answer
from app.agent.judge import judge as real_judge
from app.tools import fake as fake_mode
from app.tools.base import set_cache
from app.tools.common import JST

QUIET = "--quiet" in sys.argv
EVENTS = []


def emit(event, **payload):                     # 6단계 전까지는 리스트에 모으기만 한다 (예제 step5 의 log.append)
    EVENTS.append({"event": event, **payload})


def base_day():
    d = datetime.now(JST).date() + timedelta(days=1)
    return d + timedelta(days=1) if d.weekday() == 0 else d


def at(hm):
    return f"{base_day().isoformat()}T{hm}:00+09:00"


def real_calls(state):
    return [x for x in state.get("tool_log", []) if not x["cached"]]


def show(title, state):
    calls = real_calls(state)
    cached = [x for x in state.get("tool_log", []) if x["cached"]]
    print(f"\n━━ {title}")
    print(f"   의도={state.get('intent')} 조건={ {k: v for k, v in (state.get('conditions') or {}).items() if v} }")
    print(f"   빠진 조건={state.get('missing')} 재계획={state.get('replan_count')} 멈춤={state.get('stop_reason')} "
          f"충족={state.get('feasible')} Tool 호출={len(calls)}회 캐시 사용={len(cached)}회")
    for r in state.get("replan_reasons", []):
        print("   재계획", r)
    if not QUIET:
        print("   ── 답변 ──")
        for line in str(state.get("answer", "")).splitlines():
            print("   " + line)


def check(cond, msg):
    print(("   ✅ " if cond else "   ❌ ") + msg)
    assert cond, msg


def no_duplicate_calls(state):
    keys = [(x["tool"], str(sorted(x["args"].items()))) for x in real_calls(state)]
    return len(keys) == len(set(keys))


def main():
    fake_mode.install()
    set_cache(False)                             # Tool 캐시 대신 Agent 의 재계획 캐시가 동작하는지 본다
    if "--gms" in sys.argv:
        from app.agent.llm import make_llm_fns
        fns = make_llm_fns()
        if fns is None:
            sys.exit("GMS_API_KEY 가 없습니다.")
        llm_analyze, llm_answer = fns
        print("== 진짜 LLM(GMS) + 가짜 Tool 응답 ==")
    else:
        llm_analyze, llm_answer = fake_analyze, fake_answer
        print("== 가짜 LLM + 가짜 Tool 응답 ==")
    app = make_graph(llm_analyze, llm_answer, emit)

    print("\n[그래프 구조] (4.2: 분석 → 계획 → 실행 → 판단 → 응답)")
    print(app.get_graph().draw_mermaid())
    nodes = set(app.get_graph().nodes) - {"__start__", "__end__"}
    check(nodes == {"analyze", "plan", "execute", "judge", "respond"}, f"노드 5개: {sorted(nodes)}")

    # R1 한 번에 충족
    s = run_agent(app, "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳", now=at("15:00"))
    show("R1 한 번에 충족 — 난바, 18시까지 난바역, 2~3곳", s)
    check(s["feasible"] and s["replan_count"] == 0, "재계획 없이 코스를 찾음")
    check(s["conditions"]["budget_krw"] is None and s["conditions"]["include_meal"] is False,
          "요청에 없던 조건(예산 · 식사)이 채워지지 않음")
    stops = s["judged"]["course"]["stops"]
    check(all("latest_depart" in x for x in stops), "장소마다 역산 기준(늦어도 출발할 시각)이 있음")
    check(all(x["arrive"] in s["answer"] and x["depart"] in s["answer"] and x["latest_depart"] in s["answer"]
              for x in stops) and s["judged"]["course"]["return_arrive"] in s["answer"],
          "응답의 시각(도착 · 출발 · 늦어도 출발 · 복귀)이 판단 계산 값과 일치")
    check(s["conditions"]["duration_min"] is None, "말하지 않은 남은 시간(duration)이 채워지지 않음")
    check(any(e["name"] == "가짜 갤러리 F" and "영업시간 정보가 없어" in e["reason"] for e in s["judged"]["excluded"]),
          "영업시간 없는 실내 시설(가짜 갤러리 F)은 판단하지 않고 제외 사유를 남김")
    check("근거:" in s["answer"], "응답에 근거 Tool 결과가 있음")
    names = [x["tool"] for x in real_calls(s)]
    check(names.index("search_spots") < names.index("get_spot_detail") < names.index("get_walking_times"),
          "앞 Tool 결과가 다음 Tool 입력으로: search_spots → get_spot_detail → get_walking_times")

    # Tool 이 필요 없는 요청
    s = run_agent(app, "고마워! 덕분에 잘 다녀왔어", now=at("15:00"))
    show("Tool 불필요 — 고마워", s)
    check(s["intent"] == "chitchat" and not s.get("tool_log") and not s.get("plan_steps"),
          "Tool 없이 응답, 계획 단계를 건너뜀")

    # 되물어야 하는 요청
    s = run_agent(app, "근처 추천해줘", now=at("15:00"))
    show("되묻기 — 근처 추천해줘 (위치 · 시간 없음)", s)
    check(set(s["missing"]) == {"location", "time"} and not s.get("tool_log"), "Tool 을 부르기 전에 되물음")

    # 상한 · 전략 소진 (R3)
    s = run_agent(app, "난바, 30분 남았는데 세 곳 돌고 싶어", now=at("15:00"))
    show("R3 상한 쪽 — 30분 남았는데 세 곳", s)
    check(not s["feasible"] and s["stop_reason"] in ("limit", "no_strategy"), "멈추고 사유와 함께 응답")
    check(s["conditions"]["count_exact"] and s["conditions"]["count_max"] == 3, "사용자가 말한 곳 수(3)는 줄이지 않음")
    check(any(x.startswith("조건 조정 제안") for x in s["facts"]) and ("늦추" in s["answer"] or "줄이" in s["answer"]),
          "조건 조정(곳 수 줄이기 · 복귀 시각 늦추기)을 되물음")
    check(no_duplicate_calls(s), "재계획 중 같은 Tool · 같은 입력을 다시 부르지 않음 (캐시 재사용)")
    check(any(x["cached"] for x in s["tool_log"]), "재계획 때 캐시를 실제로 사용함")

    # Tool 하나 실패 (R4) — HotPepper 키를 비움
    key = os.environ.pop(config.HOTPEPPER_KEY_NAME)
    s = run_agent(app, "난바, 19시까지 난바역 복귀, 저녁 포함해서 2~3곳", now=at("15:00"))
    os.environ[config.HOTPEPPER_KEY_NAME] = key
    show("R4 Tool 하나 실패 — 식당 키 없음", s)
    check(s["feasible"] and any(e["tool"] == "search_restaurants" for e in s["tool_errors"]),
          "식당 Tool 이 실패해도 관광 코스는 제시")
    check(any("식당 정보를 가져오지 못했습니다" in x for x in s["facts"]) and "식당" in s["answer"]
          and ("못" in s["answer"] or "없" in s["answer"]),
          "실패 사실을 답변에 밝힘")

    # 식당 보조 정보 + 예산 (F3004 · F3008 조건 6)
    s = run_agent(app, "난바, 19시까지 난바역 복귀, 저녁 포함 2~3곳, 1인 2만원 이하", now=at("15:00"))
    show("보조 정보 — 저녁 포함, 1인 2만원", s)
    check(bool(s["shops"]) and all(x["name"] in s["answer"] and x["address"] in s["answer"] and x["url"] in s["answer"]
                                   for x in s["shops"]), "응답에 식당 이름 · 주소 · 링크를 함께 제시")
    museum = next(x for x in s["judged"]["course"]["stops"] if "미술관" in x["name"])
    check(museum["latest_depart"] <= museum["close"], f"역산 기준이 폐장도 지킴: 미술관 늦어도 {museum['latest_depart']} ≤ 폐장 {museum['close']}")
    check({x["status"] for x in s["shops"]} >= {"판단 불가"}, "예산 · 영업시간을 확인할 수 없는 가게는 판단 불가로 남김")

    # 치명적 실패 — Google 키 없음 → 재계획하지 않음
    key = os.environ.pop(config.GOOGLE_KEY_NAME)
    s = run_agent(app, "난바, 18시까지 난바역 복귀, 2~3곳", now=at("15:00"))
    os.environ[config.GOOGLE_KEY_NAME] = key
    show("치명적 실패 — Google 키 없음", s)
    check(s["fatal"] and s["fatal"]["code"] == "INVALID_KEY" and s["replan_count"] == 0, "재계획하지 않고 설정 안내")

    # 환율 질문
    s = run_agent(app, "지금 엔화 환율 얼마야?", now=at("15:00"))
    show("환율 질문", s)
    check(s["intent"] == "rate" and [x["tool"] for x in real_calls(s)] == ["get_jpy_rate"], "환율 Tool 하나만 부름")

    # NF3004 — 판단이 항상 불충족이어도 재계획 3회 뒤 멈춘다
    print("\n[NF3004 재계획 상한]")

    def always_fail(**kw):
        r = real_judge(**kw)
        return {**r, "feasible": False, "course": None, "count": None, "fail_kinds": ["closes"], "failures": {}}

    EVENTS.clear()
    app_fail = make_graph(llm_analyze, llm_answer, emit, judge_fn=always_fail)
    s = run_agent(app_fail, "난바, 18시까지 난바역 복귀", now=at("15:00"))
    replans = [e for e in EVENTS if e["event"] == "replan"]
    show("항상 불충족인 가짜 judge", s)
    check(s["replan_count"] == config.MAX_REPLAN and s["stop_reason"] == "limit", f"재계획 {config.MAX_REPLAN}회 뒤 상한으로 멈춤")
    check([e["count"] for e in replans] == [1, 2, 3], f"replan 이벤트가 count 1~3으로 세 번만: {[e['count'] for e in replans]}")
    check(EVENTS[-1]["event"] == "step.exit" and EVENTS[-1]["step"] == "respond", "respond 에 도달해 끝남")

    saved = config.RECURSION_LIMIT                 # 이중 안전장치: recursion_limit 을 넘으면 오류 대신 안내
    config.RECURSION_LIMIT = 5
    s = run_agent(app_fail, "난바, 18시까지 난바역 복귀", now=at("15:00"))
    config.RECURSION_LIMIT = saved
    check(s["stop_reason"] == "recursion" and "멈췄습니다" in s["answer"], "recursion_limit 초과 → 예외 없이 상한 안내")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
