"""대화 맥락 Memory (F3010) — 세션별로 '요약'만 보관한다

보관함: 조건(사용자가 말한 것), 확정 코스 요약(place_id · 이름 · 도착 · 출발), 출발 · 복귀 지점, 최근 대화 몇 턴
보관하지 않음: Tool 원본 응답(상세 · 도보 시간 · 식당 목록 · 캐시), 다른 세션의 내용, API 키 · 오류 원문

LangGraph 체크포인터(MemorySaver)를 쓰지 않는 이유:
체크포인터는 단계마다 State 전체를 이력으로 쌓는다. 시험해 보니 요청 1건에 체크포인트 7개가 쌓였고
그중 3개에 Tool 원본(영업시간 상세)이 남았다. 그래서 respond 가 만든 요약만 이 저장소에 넣는다.
프로세스 메모리에만 있다 (서버를 다시 켜면 비워진다).
"""
import copy
import threading

MAX_TURNS = 3                  # 기억할 최근 대화 수 (직전 요청과 응답 반영용)
MAX_SESSIONS = 500             # 오래된 세션부터 지운다

# Memory 요약에 들어가도 되는 칸 — 이 밖의 값은 저장하지 않는다
ALLOWED_KEYS = {"conditions", "course", "origin", "return_point", "turns", "last_intent", "course_feasible", "updated_at",
                "shown"}           # shown: 이 세션에서 추천한 place_id (다른 곳 추천 때 뺀다, 이름 없이 id 만)


class SessionMemory:
    def __init__(self):
        self._data: dict[str, dict] = {}
        self._lock = threading.Lock()

    def get(self, session_id: str) -> dict | None:
        with self._lock:
            m = self._data.get(session_id)
            return copy.deepcopy(m) if m else None

    def save(self, session_id: str, summary: dict | None):
        if not summary:
            return
        clean = {k: v for k, v in summary.items() if k in ALLOWED_KEYS}
        with self._lock:
            self._data.pop(session_id, None)            # 최근 저장을 맨 뒤로
            self._data[session_id] = copy.deepcopy(clean)
            while len(self._data) > MAX_SESSIONS:
                self._data.pop(next(iter(self._data)))

    def clear(self, session_id: str | None = None):
        with self._lock:
            if session_id is None:
                self._data.clear()
            else:
                self._data.pop(session_id, None)


MEMORY = SessionMemory()       # 서버 전체가 함께 쓰는 기본 저장소
