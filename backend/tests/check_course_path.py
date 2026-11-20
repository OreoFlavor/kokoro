"""메인 지도 실제 도보 경로 확인 (화면설계서 16절 결정 7 · 6-6 · 16-1절 작업 D · NF3003) — TestClient + 가짜 응답 모드

실행 (backend 폴더에서):
    python -m tests.check_course_path

- 코스가 있는 POST /api/chat 응답의 course.path 가 출발 → 장소 → 복귀 순서의 인코딩 폴리라인인지
- 좌표가 없는 지점은 건너뛰고, 좌표 2곳 미만 · 경유지 10곳 초과면 Compute Routes 를 부르지 않고 null 인지
- 경로 실패 · 예외에도 대화 응답은 정상이고 path 만 null 인지, 1시간 캐시로 같은 코스는 다시 부르지 않는지
- 경로를 plan_draft · DB 에 남기지 않는지 (약관 19.3)
가짜 LLM · 가짜 Tool 응답(Compute Routes 는 지점을 직선으로 이은 진짜 형식의 폴리라인)이라 키 · 네트워크 없이 돈다.
"""
import os
import sqlite3
import tempfile

from app import config

DB = os.path.join(tempfile.mkdtemp(prefix="check_course_path_"), "path.db")
config.DB_PATH = DB                              # app.main 을 불러오기 전에

import requests                                  # noqa: E402
from fastapi.testclient import TestClient       # noqa: E402

from app import plan_route                       # noqa: E402
from app.agent.fakes import fake_analyze, fake_answer   # noqa: E402
from app.api import chat as chat_api             # noqa: E402
from app.main import app                         # noqa: E402
from app.tools import base as tool_base          # noqa: E402
from app.tools import fake as fake_mode          # noqa: E402
from app.tools.base import fail               # noqa: E402
from tests.check_agent import at, check          # noqa: E402
from tests.check_route import decode_polyline, near   # noqa: E402

R1 = "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳"
MEAL = "난바, 19시까지 난바역 복귀, 저녁 포함해서 2~3곳"


class Routes:
    """requests.request 를 감싸 Compute Routes 호출 횟수를 센다"""
    def __init__(self):
        self.n, self.orig = 0, requests.request

    def __enter__(self):
        def counted(method, url, *a, **k):
            self.n += url.endswith("computeRoutes")
            return self.orig(method, url, *a, **k)
        requests.request = counted
        return self

    def __exit__(self, *_):
        requests.request = self.orig


def pts(course):
    """경로가 지나야 할 지점 (좌표가 있는 것만, 순서대로)"""
    seq = [course["origin_point"], *course["stops"], course["end_point"]]
    return [(p["lat"], p["lng"]) for p in seq if p and p.get("lat") is not None and p.get("lng") is not None]


def main():
    fake_mode.install()
    chat_api.use_llm(fake_analyze, fake_answer)
    c = TestClient(app)

    def ask(message):
        r = c.post("/api/chat", json={"message": message, "now": at("15:00")})
        assert r.status_code == 200, (r.status_code, r.text)
        return r.json()

    # ── 1) 정상 — 출발 → 장소 → 복귀 ────────────────────────────────────────
    print("\n[1] 코스 답변 → course.path")
    tool_base.clear_cache()
    with Routes() as rt:
        out = ask(R1)
    course = out["course"]
    want = pts(course)
    path = decode_polyline(course["path"] or "")
    print("   지점:", want, "| 폴리라인 점", len(path), "개 | Compute Routes", rt.n, "회")
    check(out["status"] == "ok" and course["path"] and rt.n == 1, "코스가 있으면 path(인코딩 폴리라인)가 오고 Compute Routes 1회")
    check(course["origin_point"] and course["end_point"] and len(want) == len(course["stops"]) + 2,
          "출발 · 복귀 지점과 장소 모두 좌표가 있음")
    check(near(path[0], want[0]) and near(path[-1], want[-1])
          and all(any(near(q, p) for q in path) for p in want),
          "경로가 출발 지점에서 시작해 장소를 순서대로 지나 복귀 지점에서 끝남")
    idx = [next(i for i, q in enumerate(path) if near(q, p)) for p in want[1:-1]]
    check(idx == sorted(idx), "장소를 stops[] 순서대로 지남")

    print("\n[2] 같은 코스를 다시 → 1시간 캐시")
    with Routes() as rt:
        again = ask(R1)
    check(again["course"]["path"] == course["path"] and rt.n == 0, f"같은 지점이면 캐시에서 (Compute Routes {rt.n}회)")

    print("\n[3] 식사가 들어간 코스")
    with Routes() as rt:
        meal = ask(MEAL)["course"]
    m = next(st for st in meal["stops"] if st["meal"])
    check(meal["path"] and any(near(q, (m["lat"], m["lng"])) for q in decode_polyline(meal["path"])),
          "식사 장소(HotPepper 좌표)도 경로에 포함")

    # ── 4) 좌표 건너뛰기 · 부르지 않는 경우 (walking_path 직접) ────────────────
    print("\n[4] 좌표 없는 지점 · 2곳 미만 · 경유지 초과")
    a, b, d = {"lat": 34.668, "lng": 135.503}, {"lat": 34.6655, "lng": 135.5065}, {"lat": 34.6659, "lng": 135.5013}
    tool_base.clear_cache()
    with Routes() as rt:
        p = plan_route.walking_path([a, {"lat": None, "lng": None, "name": "좌표 없음"}, None, b, d])
    q = decode_polyline(p or "")
    check(p and rt.n == 1 and near(q[0], (a["lat"], a["lng"])) and near(q[-1], (d["lat"], d["lng"])),
          "좌표 없는 지점 · 없는 출발(None)은 건너뛰고 나머지로 경로")
    with Routes() as rt:
        one = plan_route.walking_path([None, a, {"lat": None, "lng": 1}, None])
        many = plan_route.walking_path([{"lat": 34.66 + k * 1e-3, "lng": 135.50} for k in range(13)])
        twelve = plan_route.walking_path([{"lat": 34.66 + k * 1e-3, "lng": 135.51} for k in range(12)])
    check(one is None and many is None and twelve and rt.n == 1,
          "좌표 2곳 미만 · 경유지 11곳(13지점)이면 부르지 않고 None, 경유지 10곳(12지점)까지는 부름 (Essentials 등급)")

    # ── 5) 실패 → path 만 null (NF3003) ─────────────────────────────────────
    print("\n[5] Compute Routes 실패 · 예외 · 키 틀림")
    tool_base.clear_cache()
    real_fn = plan_route._ROUTE.func              # 판단용 Route Matrix 는 그대로 두고 Compute Routes 만 실패시킨다
    plan_route._ROUTE.func = lambda **_: fail("RATE_LIMIT", "quota")
    r = c.post("/api/chat", json={"message": R1, "now": at("15:00")})
    plan_route._ROUTE.func = real_fn
    check(r.status_code == 200 and r.json()["status"] == "ok" and r.json()["course"]["stops"]
          and r.json()["course"]["path"] is None and "quota" not in r.text, "경로만 실패하면 대화는 정상, path 는 null (원문 숨김)")

    tool_base.clear_cache()
    plan_route._ROUTE.func, real_fn = (lambda **_: 1 / 0), plan_route._ROUTE.func
    r = c.post("/api/chat", json={"message": R1, "now": at("15:00")})
    plan_route._ROUTE.func = real_fn
    check(r.status_code == 200 and r.json()["status"] == "ok" and r.json()["course"]["path"] is None
          and "ZeroDivision" not in r.text, "경로 조회 중 예외가 나도 대화는 정상, path 는 null")

    tool_base.clear_cache()
    os.environ[config.GOOGLE_KEY_NAME] = "WRONG-KEY"
    path_alone = plan_route.walking_path([a, b])
    os.environ[config.GOOGLE_KEY_NAME] = fake_mode.FAKE_KEY
    check(path_alone is None, "Google 키가 틀리면 None (화면은 회색 점선)")

    # ── 6) 저장하지 않음 (약관 19.3) ────────────────────────────────────────
    print("\n[6] plan_draft · DB 에 경로 없음")
    tool_base.clear_cache()
    out = ask(R1)
    draft = out["plan_draft"]
    check(draft and "path" not in str(draft) and out["course"]["path"] not in str(draft),
          "plan_draft 에 path 가 없음")
    saved = c.post("/api/plans", json=draft)
    check(saved.status_code == 201, "초안을 그대로 저장할 수 있음")
    with sqlite3.connect(DB) as con:
        cols = [row[1] for t in ("plans", "plan_items") for row in con.execute(f"PRAGMA table_info({t})")]
        dump = " ".join(str(v) for t in ("plans", "plan_items") for row in con.execute(f"SELECT * FROM {t}") for v in row)
    check(not set(cols) & {"path", "polyline"} and out["course"]["path"] not in dump, "DB 에 경로를 남기지 않음")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
