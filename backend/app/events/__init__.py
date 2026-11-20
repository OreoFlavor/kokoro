"""실행 이벤트 발행 · 구독 (F3012). 메인 Agent 는 이 모듈만 알고, 로깅 Agent 는 모른다.

    from app.events import BUS
    app = make_graph(llm_analyze, llm_answer, BUS.emit)
    run_agent(app, "…", emit=BUS.emit)
"""
from .bus import BUS, EventBus, collect, current_session, session_scope

__all__ = ["BUS", "EventBus", "collect", "current_session", "session_scope"]
