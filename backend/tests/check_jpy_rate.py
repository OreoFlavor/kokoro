"""화면 원화 어림값용 환율 확인 (화면설계서 16절 결정 10 · 16-1절 작업 A · NF3002 · NF3003) — TestClient + 가짜 응답 모드

실행 (backend 폴더에서):
    python -m tests.check_jpy_rate

- 식당(shops · 코스의 식사)이 있는 대화 응답에만 jpy_rate = {krw_per_jpy, used_date, estimated} 가 오는지
- Agent 가 예산 판단에 이미 받은 환율이면 다시 부르지 않는지, 날짜 단위 캐시로 ECOS 를 하루 1번만 부르는지
- 계획 상세(?names=true) · 계획 지도(/route)에도 식당이 있으면 같은 값이 오는지
- 환율 실패 · 예외에도 응답은 정상이고 jpy_rate 만 null 인지, 응답에 키 · URL 이 없는지
가짜 LLM · 가짜 Tool 응답이라 키 · 네트워크 없이 돈다. DB 는 임시 폴더의 시험 전용 파일을 쓴다.
"""
import os
import tempfile
from datetime import date, datetime, timedelta

from app import config

config.DB_PATH = os.path.join(tempfile.mkdtemp(prefix="check_jpy_rate_"), "rate.db")   # app.main 을 불러오기 전에

import requests                                  # noqa: E402
from fastapi.testclient import TestClient       # noqa: E402

from app import jpy_rate                         # noqa: E402
from app.agent.fakes import fake_analyze, fake_answer   # noqa: E402
from app.api import chat as chat_api             # noqa: E402
from app.main import app                         # noqa: E402
from app.tools import exchange                   # noqa: E402
from app.tools import fake as fake_mode          # noqa: E402
from app.tools.base import set_cache             # noqa: E402
from app.tools.common import JST                 # noqa: E402
from tests.check_agent import at, check          # noqa: E402
from tests.check_plans import ITEMS_A, plan      # noqa: E402

NO_MEAL = "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳"
MEAL = "난바, 19시까지 난바역 복귀, 저녁 포함해서 2~3곳"
MEAL_BUDGET = "난바, 19시까지 난바역 복귀, 저녁 포함 2~3곳, 1인 2만원 이하"
FAKE_RATE = round(835.23 / 100, 4)               # 가짜 ECOS 값 (100엔 = 835.23원)


class Ecos:
    """requests.get 을 감싸 ECOS 호출 횟수를 센다 (주소에 키가 있으므로 주소는 남기지 않는다)"""
    def __init__(self):
        self.n, self.orig = 0, requests.get

    def __enter__(self):
        def counted(url, *a, **k):
            self.n += "ecos.bok.or.kr" in url
            return self.orig(url, *a, **k)
        requests.get = counted
        return self

    def __exit__(self, *_):
        requests.get = self.orig


def main():
    fake_mode.install()
    set_cache(False)                             # Tool 응답 캐시는 끄고 날짜 단위 캐시만 본다
    chat_api.use_llm(fake_analyze, fake_answer)
    c = TestClient(app)
    today = datetime.now(JST).date()

    def ask(message):
        r = c.post("/api/chat", json={"message": message, "now": at("15:00")})
        assert r.status_code == 200, (r.status_code, r.text)
        return r.json()

    # ── 1) 식당이 없으면 환율을 부르지 않는다 ─────────────────────────────────
    print("\n[1] 식당 없는 코스")
    jpy_rate.clear_cache()
    with Ecos() as e:
        out = ask(NO_MEAL)
    check(out["status"] == "ok" and not out["shops"]
          and not any(st["meal"] for st in out["course"]["stops"]), "식당 · 식사가 없는 응답")
    check(out["jpy_rate"] is None and e.n == 0, f"jpy_rate 는 null, ECOS 호출 0회 ({e.n})")

    # ── 2) 식사가 있으면 예산 판단과 상관없이 조회 ────────────────────────────
    print("\n[2] 저녁 포함 (예산 말 없음 → Agent 는 환율을 부르지 않음)")
    with Ecos() as e:
        out = ask(MEAL)
    r = out["jpy_rate"]
    print("   jpy_rate:", r, "| ECOS 호출", e.n, "회")
    check(any(st["meal"] for st in out["course"]["stops"]) or out["shops"], "코스에 식사(또는 식당 목록)가 있음")
    check("get_jpy_rate" not in [t["payload"].get("tool") for t in out["trace"] if t["event"] == "tool.call"],
          "Agent 는 예산 판단을 하지 않았으므로 get_jpy_rate 를 부르지 않음")
    check(r and set(r) == {"krw_per_jpy", "used_date", "estimated"} and r["krw_per_jpy"] == FAKE_RATE,
          f"jpy_rate = {{krw_per_jpy, used_date, estimated}}, 1엔 = {FAKE_RATE}원")
    used = date.fromisoformat(r["used_date"])
    check(used <= today and r["estimated"] == (used != today),
          "used_date 는 오늘 또는 앞 영업일, 오늘이 아니면 estimated=true (가짜 ECOS 는 평일만 고시)")
    check(e.n == 1, "표시용으로 ECOS 1회")

    print("\n[3] 같은 날 다시 물으면 날짜 단위 캐시")
    with Ecos() as e:
        out2 = ask(MEAL)
    check(out2["jpy_rate"] == r and (e.n == 0 or r["estimated"]),
          f"같은 날에는 ECOS 를 다시 부르지 않음 ({e.n}회, 추정값이면 1시간 캐시)")

    # ── 4) Agent 가 예산 판단에 이미 받은 값이면 그대로 ───────────────────────
    print("\n[4] 1인 2만원 (Agent 가 예산 판단에 환율을 씀)")
    jpy_rate.clear_cache()
    with Ecos() as e:
        out = ask(MEAL_BUDGET)
    calls = [t["payload"].get("tool") for t in out["trace"] if t["event"] == "tool.call"]
    print("   jpy_rate:", out["jpy_rate"], "| ECOS 호출", e.n, "회")
    check("get_jpy_rate" in calls and out["jpy_rate"] and out["jpy_rate"]["krw_per_jpy"] == FAKE_RATE,
          "Agent 가 받은 환율을 응답 jpy_rate 에도 실음")
    check(e.n == 1, "같은 요청에서 표시용으로 다시 부르지 않음 (ECOS 1회)")
    with Ecos() as e:
        ask(MEAL)
    check(e.n == 0, "Agent 가 받은 값이 날짜 캐시에도 들어가 다음 응답은 ECOS 0회")

    # ── 5) 환율 실패 → 응답은 정상, jpy_rate 만 null (NF3003 · NF3002) ─────────
    print("\n[5] ECOS 키가 틀림 · 예외")
    jpy_rate.clear_cache()
    os.environ[config.ECOS_KEY_NAME] = "WRONG-ECOS-KEY"
    r = c.post("/api/chat", json={"message": MEAL, "now": at("15:00")})
    os.environ[config.ECOS_KEY_NAME] = fake_mode.FAKE_KEY
    out = r.json()
    check(r.status_code == 200 and out["status"] == "ok" and out["course"] and out["jpy_rate"] is None,
          "키가 틀려도 대화 응답은 정상, jpy_rate 만 null")
    check("WRONG-ECOS-KEY" not in r.text and "ecos.bok.or.kr" not in r.text, "응답에 키 · ECOS 주소가 없음 (NF3002)")
    check(jpy_rate._cache["value"] is None, "실패는 캐시에 담지 않음 (키를 고치면 바로 다시 조회)")

    real = exchange.requests.get
    exchange.requests.get = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom https://ecos.bok.or.kr/KEY"))
    r = c.post("/api/chat", json={"message": MEAL, "now": at("15:00")})
    exchange.requests.get = real
    check(r.status_code == 200 and r.json()["status"] == "ok" and r.json()["jpy_rate"] is None
          and "boom" not in r.text, "환율 조회 중 예외가 나도 응답은 정상 (원문 숨김)")

    # ── 6) 날짜가 바뀌면 · 추정값은 1시간 뒤 다시 조회 ────────────────────────
    print("\n[6] 캐시 만료")
    jpy_rate.clear_cache()
    first = jpy_rate.display_rate()
    jpy_rate._cache["day"] = today - timedelta(days=1)
    with Ecos() as e:
        jpy_rate.display_rate()
    check(first and e.n == 1, "날짜가 바뀌면 다시 조회")
    jpy_rate.clear_cache()
    jpy_rate.remember({"krw_per_jpy": 9.1, "used_date": "2026-01-02", "estimated": True,
                       "requested_date": today.isoformat()})
    check(jpy_rate.display_rate()["krw_per_jpy"] == 9.1, "추정값도 캐시 시간 안에는 그대로")
    jpy_rate._cache["until"] = 0
    with Ecos() as e:
        v = jpy_rate.display_rate()
    check(e.n == 1 and v["krw_per_jpy"] == FAKE_RATE, "추정값은 캐시 시간이 지나면 다시 조회 (오늘 값이 고시됐을 수 있음)")
    jpy_rate.clear_cache()
    jpy_rate.remember({"krw_per_jpy": 9.9, "used_date": "2026-01-02", "estimated": True, "requested_date": "2026-01-02"})
    check(jpy_rate._cache["value"] is None, "다른 날짜를 물은 Agent 결과는 오늘 캐시에 넣지 않음")

    # ── 7) 계획 상세 · 계획 지도 ─────────────────────────────────────────────
    print("\n[7] 계획 상세(names=true) · 계획 지도")
    jpy_rate.clear_cache()
    a = c.post("/api/plans", json=plan("식당 있음", "15:00", "18:00", day="2026-12-29", items=ITEMS_A)).json()
    g = c.post("/api/plans", json=plan("식당 없음", "15:00", "18:00", day="2026-12-30", items=ITEMS_A[:2])).json()
    with Ecos() as e:
        d = c.get(f"/api/plans/{a['plan_id']}?names=true").json()
        rt = c.get(f"/api/plans/{a['plan_id']}/route").json()
    print("   상세:", d["jpy_rate"], "| 지도:", rt["jpy_rate"], "| ECOS 호출", e.n, "회")
    check(d["jpy_rate"] and d["jpy_rate"]["krw_per_jpy"] == FAKE_RATE and rt["jpy_rate"] == d["jpy_rate"],
          "식당이 있는 계획 → 상세 · 지도에 같은 jpy_rate")
    check(e.n == 1, "상세 → 지도를 연달아 열어도 ECOS 1회 (날짜 캐시)")
    with Ecos() as e:
        plain = c.get(f"/api/plans/{a['plan_id']}").json()
        nd = c.get(f"/api/plans/{g['plan_id']}?names=true").json()
        nr = c.get(f"/api/plans/{g['plan_id']}/route").json()
    check(plain.get("jpy_rate") is None, "기본 상세(names 없음)에는 환율 없음")
    check(nd["jpy_rate"] is None and nr["jpy_rate"] is None and e.n == 0, "식당이 없는 계획은 환율을 부르지 않음")
    jpy_rate.clear_cache()
    os.environ[config.ECOS_KEY_NAME] = "WRONG-ECOS-KEY"
    rd = c.get(f"/api/plans/{a['plan_id']}?names=true")
    rr = c.get(f"/api/plans/{a['plan_id']}/route")
    os.environ[config.ECOS_KEY_NAME] = fake_mode.FAKE_KEY
    check(rd.status_code == 200 and rr.status_code == 200 and rd.json()["jpy_rate"] is None
          and rr.json()["jpy_rate"] is None and rd.json()["items"][2]["budget_name"],
          "환율 실패 → 상세 · 지도는 그대로, jpy_rate 만 null")
    check("WRONG-ECOS-KEY" not in rd.text + rr.text, "응답에 키가 없음 (NF3002)")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
