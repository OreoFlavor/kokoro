"""로깅 서브 Agent — 이벤트를 구독해 세션별 실행 로그에 그대로 덧붙인다 (F3013)

    · LLM 을 쓰지 않는다. 요약 · 가공 없이 받은 메시지를 그대로 JSON 으로 남긴다
    · 받는 즉시 동기로 저장한다 (예제 step5 의 bus.subscribe(log.append) 자리에 DB 저장을 꽂은 것)
    · 저장에 실패하면 예외를 올려 보내고, 버스가 삼킨다 — 대화는 계속된다
    · 메인 Agent 는 이 모듈을 import 하지 않는다. 연결은 바깥(main.py · 시험)에서 attach 한 줄로 한다
"""
import json

from ..db import connect


class LoggingAgent:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path
        self._bus = None

    def handle(self, msg: dict):
        """버스가 부르는 구독 함수. 메시지 한 건 = 행 한 줄."""
        payload = json.dumps(msg.get("payload") or {}, ensure_ascii=False, default=str)
        with connect(self.db_path) as con:
            con.execute("INSERT INTO events (session_id, seq, ts, event, payload) VALUES (?, ?, ?, ?, ?)",
                        (msg["session_id"], msg["seq"], msg["ts"], msg["event"], payload))

    def attach(self, bus):
        bus.subscribe(self.handle)
        self._bus = bus
        return self

    def detach(self):
        if self._bus is not None:
            self._bus.unsubscribe(self.handle)
            self._bus = None
