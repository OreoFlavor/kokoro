"""메인 Agent 그래프 — 분석 → 계획 → 실행 → 판단 → 응답 (요구사항정의서 4.2)

예제 step3 의 make_graph 구조를 그대로 따른다.
    · llm_analyze · llm_answer 를 '꽂는' 구조 — 가짜(fakes.py)를 꽂으면 리허설, GMS(llm.py)를 꽂으면 실전
    · emit 은 로깅의 자리. 기본값이 아무것도 안 하는 함수라 로깅을 연결하지 않아도 그래프가 돈다 (F3012)
    · 노드를 고치지 않고 감싸서(traced) step.enter · step.exit 를 발행한다
예제에 없던 것: plan 노드, judge → plan 재계획 루프와 상한(NF3004), recursion_limit 이중 안전장치.

    analyze ──(인사 · 사용법 · 되묻기)──────────────────────────▶ respond
       │
       ▼
     plan ──▶ execute ──▶ judge ──(충족)─────────────────────▶ respond
       ▲         │          │
       │         └(치명적 실패 · 환율 질문)────────────────────▶ respond
       └──(불충족 · 재계획 < 3)┘   (불충족 · 상한 · 전략 없음) ──▶ respond
"""
import time
import uuid

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph

from .. import config
from ..events import session_scope
from .judge import judge as judge_fn_default
from .memory import MEMORY
from .nodes import NO_TOOL_INTENTS, make_nodes
from .state import State


def _noop(*_, **__):
    return None


def make_graph(llm_analyze, llm_answer, emit=_noop, judge_fn=judge_fn_default):
    # 체크포인터는 붙이지 않는다. Memory 는 memory.py 의 요약 저장소 (이유는 memory.py 참고)
    nodes = make_nodes(llm_analyze, llm_answer, emit, judge_fn)

    def traced(name, fn):                         # 단계 진입 · 종료 기록 (노드는 그대로)
        def run(s):
            emit("step.enter", step=name)
            t0 = time.perf_counter()
            try:
                out = fn(s)
            except Exception as e:                # 노드가 실패해도 종료 이벤트는 남기고 올려 보낸다
                emit("step.exit", step=name, duration_ms=round((time.perf_counter() - t0) * 1000),
                     ok=False, error_type=type(e).__name__)
                raise
            extra = {"intent": out.get("intent"), "reason": out.get("intent_reason")} if name == "analyze" else {}
            emit("step.exit", step=name, duration_ms=round((time.perf_counter() - t0) * 1000), ok=True, **extra)
            return out
        return run

    g = StateGraph(State)
    for name, fn in nodes.items():
        g.add_node(name, traced(name, fn))
    g.add_edge(START, "analyze")
    g.add_conditional_edges("analyze",           # Tool 이 필요 없거나 되물어야 하면 바로 응답
                            lambda s: "respond" if s["intent"] in NO_TOOL_INTENTS or s["missing"] else "plan",
                            ["plan", "respond"])
    g.add_conditional_edges("plan",              # 적용할 재계획 전략이 없으면 횟수를 쓰지 않고 응답
                            lambda s: "respond" if s.get("stop_reason") == "no_strategy" else "execute",
                            ["execute", "respond"])
    g.add_conditional_edges("execute",           # 치명적 실패(키 · 한도)는 재계획하지 않는다. 환율 질문은 판단이 없다
                            lambda s: "respond" if s.get("fatal") or s["intent"] != "course" else "judge",
                            ["judge", "respond"])
    g.add_conditional_edges("judge",             # 재계획 루프와 상한 (F3009 · NF3004)
                            lambda s: "respond" if s["feasible"] or s.get("stop_reason") == "limit" else "plan",
                            ["plan", "respond"])
    g.add_edge("respond", END)
    return g.compile()


def run_agent(app, user, *, now=None, location=None, session_id=None, memory_store=MEMORY, emit=_noop):
    """그래프 한 번 실행. recursion_limit 을 넘거나 예외가 나도 서비스가 죽지 않게 안내 문장으로 바꾼다 (NF3003 · NF3004).
    같은 session_id 면 이전 요약(Memory)을 넘기고, 끝나면 새 요약만 저장한다 (F3010). memory_store=None 이면 기억하지 않는다.
    session_scope(sid) 안에서 돌리므로 BUS.emit 이 이 세션 번호를 붙여 발행한다 (F3012).
    emit 은 session.start · session.end 를 발행할 자리 — 그래프에 넘긴 emit 과 같은 것을 넘긴다."""
    sid = session_id or uuid.uuid4().hex[:8]
    cfg = {"recursion_limit": config.RECURSION_LIMIT}
    prev = memory_store.get(sid) if memory_store else None
    with session_scope(sid):
        emit("session.start", user=user, now=now, has_location=bool(location), follow_up=bool(prev))
        try:
            out = app.invoke({"session_id": sid, "user": user, "now": now, "location": location, "memory": prev},
                             config=cfg)
            if memory_store:
                memory_store.save(sid, out.get("memory"))
        except GraphRecursionError:
            out = {"session_id": sid, "stop_reason": "recursion",
                   "answer": "처리 단계가 너무 많아 멈췄습니다(재계획 상한). 조건을 조금 바꿔 다시 요청해 주세요."}
        except Exception as e:                    # 오류 원문은 화면에 띄우지 않는다 (NF3002)
            if type(e).__name__ == "RateLimitError":   # LLM(GMS) 호출 한도 — openai 를 import 하지 않고 이름으로 본다
                out = {"session_id": sid, "stop_reason": "llm_rate_limit", "error_type": "RateLimitError",
                       "answer": "지금 AI 서비스 이용량이 많아 요청을 처리하지 못했습니다. 잠시 뒤 다시 요청해 주세요."}
            else:
                out = {"session_id": sid, "stop_reason": "error", "error_type": type(e).__name__,
                       "answer": "요청을 처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요."}
        emit("session.end", intent=out.get("intent"), stop_reason=out.get("stop_reason"),
             error_type=out.get("error_type"), answer=str(out.get("answer") or "")[:80])
    return out
