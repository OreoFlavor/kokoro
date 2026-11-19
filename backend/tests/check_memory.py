"""대화 맥락 Memory 확인 (F3010 · 요구사항정의서 4.2 "같은 조건에서 하나만 바꿔서") — 가짜 응답 모드

실행 (backend 폴더에서):
    python -m tests.check_memory            가짜 LLM
    python -m tests.check_memory --gms      진짜 LLM(GMS)으로 분석 · 응답 (Tool 은 가짜 응답)
"""
import json
import sys

from app.agent import make_graph, run_agent
from app.agent.fakes import fake_analyze, fake_answer
from app.agent.memory import ALLOWED_KEYS, SessionMemory
from app.tools import fake as fake_mode
from app.tools.base import set_cache
from tests.check_agent import at, check, show

RAW_KEYS = ("open_hours", "weekday_text", "pairs", "shops", "slots", "cache", "tool_log", "details", "walks")


def main():
    fake_mode.install()
    set_cache(False)
    if "--gms" in sys.argv:
        from app.agent.llm import make_llm_fns
        llm_analyze, llm_answer = make_llm_fns()
        print("== 진짜 LLM(GMS) + 가짜 Tool 응답 ==")
    else:
        llm_analyze, llm_answer = fake_analyze, fake_answer
        print("== 가짜 LLM + 가짜 Tool 응답 ==")
    app = make_graph(llm_analyze, llm_answer)
    store = SessionMemory()                      # 시험 전용 저장소

    # 1) 첫 요청 → 요약이 저장되고 Tool 원본은 없다
    s = run_agent(app, "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳", now=at("15:00"),
                  session_id="s1", memory_store=store)
    show("1) s1 첫 요청", s)
    m = store.get("s1")
    print("   Memory:", json.dumps({k: m[k] for k in ("conditions", "course")}, ensure_ascii=False)[:300], "…")
    check(m and s["feasible"] and len(m["course"]) == s["judged"]["count"], "조건 · 확정 코스 요약이 Memory 에 저장됨")
    check(set(m) <= ALLOWED_KEYS and not any(k in json.dumps(m, ensure_ascii=False) for k in RAW_KEYS),
          f"Memory 에 Tool 원본(상세 · 도보 · 식당 · 캐시)이 없음 — 칸: {sorted(m)}")
    first_course = [x["place_id"] for x in m["course"]]

    # 2) 같은 세션, 하나만 바꿔서 → 바뀐 조건만 갱신
    s = run_agent(app, "같은 조건에서 복귀만 19시로 바꿔줘", now=at("15:00"), session_id="s1", memory_store=store)
    show("2) s1 '같은 조건에서 복귀만 19시로'", s)
    c = s["conditions"]
    check(s["follow_up"] and c["return_time"] == "19:00", "복귀 시각만 19:00 으로 바뀜")
    check(c["area"] == "난바" and c["return_place"] == "난바역" and (c["count_min"], c["count_max"]) == (2, 3),
          "나머지 조건(지역 · 복귀 지점 · 곳 수)은 유지됨")
    check(s["changed"] == ["return_time"] and any("바뀐 것" in n for n in s["notes"]), "바뀐 조건을 답변에 밝힘")
    check(store.get("s1")["conditions"]["return_time"] == "19:00", "Memory 도 새 조건으로 갱신됨")

    # 3) 다른 세션은 섞이지 않는다
    s = run_agent(app, "같은 조건에서 복귀만 19시로 바꿔줘", now=at("15:00"), session_id="s2", memory_store=store)
    show("3) s2 같은 말 (이전 맥락 없음)", s)
    check(not s["follow_up"] and "location" in s["missing"], "다른 세션의 조건을 쓰지 않고 위치를 되물음")

    # 4) "여기 30분 더 있을래" — 첫 장소에 머무는 중 (15:20)
    course = store.get("s1")["course"]
    here = course[0]
    s = run_agent(app, "여기 30분 더 있을래", now=at("15:20"), session_id="s1", memory_store=store)
    show(f"4) s1 '여기 30분 더 있을래' (15:20, {here['name']} {here['arrive']}~{here['depart']})", s)
    r = s.get("resume") or {}
    check(r.get("stop", {}).get("place_id") == here["place_id"], f"지금 머무는 장소를 찾음: {here['name']}")
    check(s["origin"]["label"] == here["place_id"] and r["start_min"] == int(here["depart"][:2]) * 60 + int(here["depart"][3:]) + 30,
          "현재 장소의 출발 시각만 30분 늦춤")
    check({x["place_id"] for x in s["candidates"]} <= {x["place_id"] for x in course[1:]}, "남은 코스만 다시 판단")
    check(s["conditions"]["return_time"] == "19:00", "복귀 시각 등 나머지 조건은 유지")
    from app.agent.judge import min_to_hm
    start = min_to_hm(r["start_min"])
    check(s["feasible"], "남은 코스를 다시 판단해 답함")
    st = s["judged"]["course"]["stops"]
    check(all(x["arrive"] >= start for x in st), f"남은 장소는 모두 늦춘 출발({start}) 뒤에 도착")
    gone = {x["place_id"] for x in course[1:]} - {x["place_id"] for x in st}
    check(all(any(d["place_id"] == g for d in s["judged"]["dropped"]) for g in gone) and
          all(any(f.startswith(f"제외: {x['name']}") for f in s["facts"]) and x["name"] in s["answer"]
              for x in course[1:] if x["place_id"] in gone),
          f"빠진 장소는 제외 사유와 함께 밝힘: {[x['name'] for x in course[1:] if x['place_id'] in gone]}")
    new_mem = store.get("s1")["course"]
    check(new_mem[0]["place_id"] == here["place_id"] and new_mem[0]["depart"] == start,
          f"Memory 코스: 현재 장소 출발 {here['depart']} → {new_mem[0]['depart']}, 이어서 새 코스")

    # 5) 새 지역 요청은 이전 조건을 이어받지 않는다
    s = run_agent(app, "신주쿠, 20시까지 2곳 돌고 싶어", now=at("15:00"), session_id="s1", memory_store=store)
    show("5) s1 새 요청 '신주쿠, 20시까지 2곳'", s)
    check(not s["follow_up"] and s["conditions"]["area"] == "신주쿠" and not s["conditions"].get("return_place"),
          "새 지역 요청이면 이전 복귀 지점(난바역)을 이어받지 않고, 말하지 않은 복귀 지점도 지어내지 않음")

    # 6) 인사는 Memory 의 조건 · 코스를 지우지 않는다
    before = store.get("s1")
    run_agent(app, "고마워!", now=at("15:00"), session_id="s1", memory_store=store)
    after = store.get("s1")
    check(after["conditions"] == before["conditions"] and len(after["turns"]) <= 3, "인사는 조건 · 코스를 건드리지 않고, 대화는 최근 3턴만")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
