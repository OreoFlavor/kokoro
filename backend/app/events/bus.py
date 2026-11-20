"""이벤트 버스 (F3012) — 메인 Agent 는 발행만 하고, 누가 듣는지 모른다

예제 step5 의 EventBus(subscribe · publish)를 그대로 따른다. 예제에 더한 것:
    · seq   — 세션 안 발생 순번. 예제의 ts 는 초 단위라 같은 초의 이벤트 순서를 가릴 수 없다
    · ts    — 밀리초까지, 시간대 포함
    · 세션 묶기 — 그래프는 한 번 컴파일해 두고 요청마다 session_id 만 다르다.
      run_agent 가 session_scope(sid) 안에서 그래프를 돌리면 BUS.emit(event, **payload) 가
      지금 세션의 session_id 를 붙여 발행한다. 노드의 emit 호출 모양은 그대로 둔다.
    · 구독자 오류는 삼키고 경고만 남긴다 — 로깅이 고장 나도 대화는 계속된다 (F3013 "저장에 실패해도")
    · collect() — 요청 하나에서 발행된 이벤트를 따로 모은다. 화면용 trace(F3019)는 로그 DB 를 읽지 않고 이것을 쓴다

메시지 모양: {"event", "session_id", "seq", "ts", "payload"}
"""
import contextvars
import logging
import threading
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime

log = logging.getLogger(__name__)

MAX_SEQ_SESSIONS = 1000        # 순번을 기억할 세션 수 (오래된 세션부터 잊는다)

_current_session: contextvars.ContextVar[str | None] = contextvars.ContextVar("session_id", default=None)
_collector: contextvars.ContextVar[list | None] = contextvars.ContextVar("collector", default=None)


@contextmanager
def collect():
    """이 안에서 발행된 이벤트를 목록에 모은다 — /api/chat 이 화면에 보여 줄 trace (F3019).
    구독자(로깅 Agent)와 상관없이 모이므로, 로깅이 멈춰도 화면의 실행 이력은 그대로 나온다."""
    box: list = []
    token = _collector.set(box)
    try:
        yield box
    finally:
        _collector.reset(token)


@contextmanager
def session_scope(session_id: str):
    """이 안에서 발행하는 이벤트는 session_id 로 묶인다."""
    token = _current_session.set(session_id)
    try:
        yield
    finally:
        _current_session.reset(token)


def current_session() -> str | None:
    return _current_session.get()


class EventBus:
    def __init__(self):
        self._subs = []
        self._seq: OrderedDict[str, int] = OrderedDict()
        self._lock = threading.Lock()

    def subscribe(self, fn):
        if fn not in self._subs:
            self._subs.append(fn)
        return fn

    def unsubscribe(self, fn):
        if fn in self._subs:
            self._subs.remove(fn)

    def _next_seq(self, session_id: str) -> int:
        with self._lock:
            n = self._seq.pop(session_id, 0) + 1
            self._seq[session_id] = n                  # 최근 세션을 맨 뒤로
            while len(self._seq) > MAX_SEQ_SESSIONS:
                self._seq.popitem(last=False)
            return n

    def publish(self, event: str, session_id: str, **payload) -> dict:
        msg = {"event": event, "session_id": session_id, "seq": self._next_seq(session_id),
               "ts": datetime.now().astimezone().isoformat(timespec="milliseconds"),
               "payload": payload}
        box = _collector.get()
        if box is not None:
            box.append(msg)
        for fn in list(self._subs):
            try:
                fn(msg)
            except Exception as e:                     # 구독자가 고장 나도 메인 흐름은 계속
                log.warning("이벤트 구독자 오류(%s): %s", getattr(fn, "__qualname__", fn), type(e).__name__)
        return msg

    def emit(self, event: str, **payload):
        """make_graph · run_agent 에 넘기는 emit. 지금 세션(session_scope)이 없으면 발행하지 않는다."""
        sid = _current_session.get()
        if sid is None:
            return None
        return self.publish(event, sid, **payload)


BUS = EventBus()               # 서버 전체가 함께 쓰는 버스
