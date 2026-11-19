"""이벤트 발행 · 로깅 서브 Agent 확인 (요구사항정의서 4.3 · F3012 ~ F3014) — 가짜 응답 모드

실행 (backend 폴더에서):
    python -m tests.check_events            가짜 LLM
    python -m tests.check_events --gms      진짜 LLM(GMS)으로 분석 · 응답 (Tool 은 가짜 응답)

DB 는 임시 폴더의 시험 전용 파일을 쓴다 (backend/planner.db 는 건드리지 않는다).
"""
import ast
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from app.agent import make_graph, run_agent
from app.agent.fakes import fake_analyze, fake_answer
from app.agent.memory import SessionMemory
from app.events import EventBus
from app.logging_agent import LoggingAgent, delete_session_log, get_session_log, list_sessions
from app.tools import fake as fake_mode
from app.tools.base import set_cache
from tests.check_agent import at, check

REQUEST = "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳"
STEPS = {"analyze", "plan", "execute", "judge", "respond"}


def outcome(s, exact):
    """같은 결과인지 비교할 값. 가짜 LLM 은 답변 문장까지 같고, 진짜 LLM 은 문장이 실행마다 달라서
    판단 결과(의도 · 충족 · 코스 시간표)만 비교한다 — 로깅이 결과를 바꾸지 않았는지 보는 것이 목적"""
    course = [(c["place_id"], c["arrive"], c["depart"]) for c in (s.get("memory") or {}).get("course") or []]
    base = (s.get("intent"), s.get("feasible"), course)
    return base + (s.get("answer"),) if exact else base


def counted(fn, counter, key):
    def run(*a, **k):
        counter[key] += 1
        return fn(*a, **k)
    return run


def main():
    fake_mode.install()
    set_cache(False)
    gms = "--gms" in sys.argv
    if gms:
        from app.agent.llm import make_llm_fns
        fns = make_llm_fns()
        if fns is None:
            sys.exit("GMS_API_KEY 가 없습니다.")
        base_analyze, base_answer = fns
        print("== 진짜 LLM(GMS) + 가짜 Tool 응답 ==")
    else:
        base_analyze, base_answer = fake_analyze, fake_answer
        print("== 가짜 LLM + 가짜 Tool 응답 ==")

    calls = {"analyze": 0, "answer": 0}
    bus = EventBus()                             # 시험 전용 버스
    app = make_graph(counted(base_analyze, calls, "analyze"), counted(base_answer, calls, "answer"), bus.emit)
    tmp = tempfile.mkdtemp(prefix="check_events_")
    db = os.path.join(tmp, "events.db")

    def run(user, sid, store=None, now="15:00"):
        return run_agent(app, user, now=at(now), session_id=sid, memory_store=store, emit=bus.emit)

    # ── 1) 로깅 Agent 없이 — 발행이 구독자에 의존하지 않는다 ─────────────────
    print("\n[1] 로깅 Agent 를 연결하지 않고 실행")
    s0 = run(REQUEST, "nolog")
    check(s0.get("feasible") and s0.get("answer"), "구독자 0명이어도 메인 Agent 가 정상 응답")
    calls_without = dict(calls)

    # ── 2) 로깅 Agent 연결 — 요청 1건의 이벤트 ───────────────────────────────
    print("\n[2] 로깅 Agent 연결 후 요청 1건")
    seen = []
    bus.subscribe(seen.append)                   # 발행된 원본 메시지 (저장본과 비교용)
    agent = LoggingAgent(db).attach(bus)
    for k in calls:
        calls[k] = 0
    s1 = run(REQUEST, "s1")
    check(outcome(s1, not gms) == outcome(s0, not gms),
          "로깅을 붙여도 결과가 같다" + (" (의도 · 충족 · 코스)" if gms else " (답변 문장까지)"))
    check(calls == calls_without, f"LLM 호출 횟수가 로깅 연결 전과 같다 {calls} — 로깅 Agent 는 LLM 을 부르지 않는다")

    log1 = get_session_log("s1", db)
    names = [e["event"] for e in log1]
    print("   이벤트 순서:", " → ".join(names))
    check(names[0] == "session.start" and names[-1] == "session.end", "session.start 로 시작해 session.end 로 끝남")
    entered = {e["payload"]["step"] for e in log1 if e["event"] == "step.enter"}
    exited = {e["payload"]["step"] for e in log1 if e["event"] == "step.exit"}
    check(entered == STEPS and exited == STEPS, f"5개 단계의 진입 · 종료 이벤트: {sorted(entered)}")
    check(all(isinstance(e["payload"].get("duration_ms"), int) for e in log1 if e["event"] == "step.exit"),
          "단계 종료에 소요 시간(duration_ms)")
    tc = [e for e in log1 if e["event"] == "tool.call"]
    tr = [e for e in log1 if e["event"] == "tool.result"]
    check(tc and len(tc) == len(tr), f"Tool 호출 요청 {len(tc)}건 · 응답 {len(tr)}건")
    check(all("args" in e["payload"] and e["payload"].get("tool") for e in tc), "Tool 호출 요청에 tool · args")
    check(all(isinstance(e["payload"].get("duration_ms"), int) and "ok" in e["payload"] and "error_code" in e["payload"]
              for e in tr), "Tool 응답에 ok · error_code · duration_ms")
    check(len(tc) == len([x for x in s1["tool_log"] if not x["cached"]]), "Tool 이벤트 수 = 실제 호출 수 (캐시 사용은 호출 아님)")

    # ── 3) LLM 판단과 그 이유 ─────────────────────────────────────────────────
    print("\n[3] LLM 판단과 이유")
    a_exit = next(e for e in log1 if e["event"] == "step.exit" and e["payload"]["step"] == "analyze")
    check(a_exit["payload"].get("intent") == "course" and a_exit["payload"].get("reason"),
          f"analyze 종료 이벤트에 의도와 이유: {a_exit['payload'].get('intent')} / {a_exit['payload'].get('reason')}")
    dec = [e for e in log1 if e["event"] == "decision" and e["payload"].get("kind") == "intent"]
    check(dec and dec[0]["payload"].get("reason"), "decision(kind=intent) 에 판단 값과 이유")

    # ── 4) 원본 그대로 · 순서대로 저장 ───────────────────────────────────────
    print("\n[4] 받은 그대로, 발생 순서대로 저장")
    pub = [m for m in seen if m["session_id"] == "s1"]
    check([(m["seq"], m["event"], m["payload"]) == (e["seq"], e["event"], e["payload"]) for m, e in zip(pub, log1)]
          == [True] * len(pub) and len(pub) == len(log1), f"발행 {len(pub)}건 = 저장 {len(log1)}건, 내용 · 순서 일치")
    check([e["seq"] for e in log1] == list(range(1, len(log1) + 1)), "seq 가 1부터 빠짐없이 증가")
    check(all(m["session_id"] == "s1" and m["ts"] for m in pub), "모든 이벤트에 session_id · ts")

    # ── 5) 세션 구분 ──────────────────────────────────────────────────────────
    print("\n[5] 세션 단위 구분")
    store = SessionMemory()
    run("고마워!", "s2", store)
    run(REQUEST, "s3", store)
    run("같은 조건에서 복귀만 19시로 바꿔줘", "s3", store)        # 같은 세션의 두 번째 요청
    log2, log3 = get_session_log("s2", db), get_session_log("s3", db)
    check(not any(e["event"].startswith("tool.") for e in log2), "인사 세션(s2)에는 Tool 이벤트가 없다")
    check(len(log1) == len(get_session_log("s1", db)), "다른 세션을 실행해도 s1 로그는 그대로")
    with sqlite3.connect(db) as con:
        mixed = con.execute("SELECT COUNT(*) FROM events WHERE session_id NOT IN ('s1','s2','s3')").fetchone()[0]
    check(mixed == 0, "로깅을 연결하지 않았던 nolog 세션은 저장되지 않음")
    check([e["event"] for e in log3].count("session.start") == 2, "같은 세션의 후속 요청은 같은 로그에 이어짐")
    check([e["seq"] for e in log3] == list(range(1, len(log3) + 1)), "후속 요청에서도 seq 가 이어짐")
    follow = [e for e in log3 if e["event"] == "session.start"][1]
    check(follow["payload"].get("follow_up") is True, "두 번째 session.start 에 follow_up=True")

    # ── 6) 목록 · 상세 · 삭제 ────────────────────────────────────────────────
    print("\n[6] 목록 · 상세 · 삭제 (F3014)")
    lst = list_sessions(db)
    print("   목록:", [(x["session_id"], x["request_count"], x["event_count"]) for x in lst])
    check([x["session_id"] for x in lst] == ["s3", "s2", "s1"], "목록: 세션 단위, 최근 순")
    check(next(x for x in lst if x["session_id"] == "s1")["first_request"] == REQUEST, "목록에 첫 요청 문장")
    check(next(x for x in lst if x["session_id"] == "s3")["request_count"] == 2, "목록에 요청 수")
    check(delete_session_log("s2", db) == len(log2) and get_session_log("s2", db) == [], "s2 삭제")
    check({x["session_id"] for x in list_sessions(db)} == {"s1", "s3"}, "삭제가 목록에 바로 반영")
    check(delete_session_log("없는세션", db) == 0, "없는 세션 삭제는 0건")

    # ── 7) 수정 불가 ─────────────────────────────────────────────────────────
    print("\n[7] 실행 로그 수정 불가")
    import app.logging_agent.logs as logs_mod
    funcs = [n for n in dir(logs_mod) if callable(getattr(logs_mod, n)) and not n.startswith("_")]
    check(not any(w in n.lower() for n in funcs for w in ("update", "edit", "modify", "put")),
          f"로그 함수는 목록 · 상세 · 삭제뿐: {[n for n in funcs if n.endswith(('log', 'sessions'))]}")
    try:
        with sqlite3.connect(db) as con:
            con.execute("UPDATE events SET event = 'x' WHERE session_id = 's1'")
        blocked = False
    except sqlite3.DatabaseError:
        blocked = True
    check(blocked, "DB 에서 직접 UPDATE 해도 트리거가 막음")

    # ── 8) 로깅 Agent 는 LLM 을 모른다 (코드 확인) ─────────────────────────────
    print("\n[8] 로깅 Agent 코드에 LLM 의존이 없다")
    pkg = Path(__file__).resolve().parents[1] / "app" / "logging_agent"
    imported = set()
    for f in pkg.glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add(("." * node.level) + (node.module or ""))
    bad = [m for m in imported if any(w in m for w in ("langchain", "openai", "llm", "agent", "config"))]
    print("   import:", sorted(imported))
    check(not bad, "logging_agent 가 LLM · 메인 Agent 모듈을 import 하지 않음")

    # ── 9) 저장 실패 · 고장 난 구독자 ────────────────────────────────────────
    print("\n[9] 저장 실패해도 대화는 정상")
    agent.detach()
    broken = LoggingAgent(os.path.join(tmp, "없는폴더", "x.db")).attach(bus)     # 열 수 없는 경로
    def explode(_msg):
        raise RuntimeError("구독자 고장")
    bus.subscribe(explode)
    s9 = run(REQUEST, "s9")
    check(s9.get("feasible") and outcome(s9, not gms) == outcome(s0, not gms), "저장 실패 · 구독자 예외에도 같은 결과")
    check(get_session_log("s9", db) == [], "떼어 낸 로깅 Agent 에는 기록되지 않음")
    broken.detach()
    bus.unsubscribe(explode)

    # ── 10) 세션 밖 emit 은 무시 ──────────────────────────────────────────────
    check(bus.emit("step.enter", step="x") is None, "session_scope 밖의 emit 은 발행하지 않음")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
