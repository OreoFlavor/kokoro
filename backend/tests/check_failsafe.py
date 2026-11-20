"""실패 안내 · 안전장치 확인 — 11-19 실제 호출에서 찾은 문제 A · B · C · E (가짜 응답 모드)

    A  계산을 못 했는데 LLM 이 시각을 지어냄 → 치명적 실패는 정해 둔 안내, 근거 없는 시각은 안전장치가 막음
    B  일본 밖 좌표(Swagger 예시 -90, -180)를 출발지로 씀 → 무시하고 안내, 출발지도 검색 기준과 같은 규칙
    C  호출 한도인데 status=setup_required → rate_limited 로 구분
    E  관광지 '시장' 검색에 식당 · 장보기 가게가 섞임 → 유형으로 거름

실행 (backend 폴더에서):
    python -m tests.check_failsafe
"""
import os
import tempfile

import requests

from app import config

config.DB_PATH = os.path.join(tempfile.mkdtemp(prefix="check_failsafe_"), "fs.db")

from fastapi.testclient import TestClient       # noqa: E402

from app.agent.fakes import fake_analyze, fake_answer   # noqa: E402
from app.agent.nodes import _times, unsupported_times   # noqa: E402
from app.api import chat as chat_api             # noqa: E402
from app.main import app                         # noqa: E402
from app.tools import fake as fake_mode          # noqa: E402
from app.tools.base import set_cache             # noqa: E402
from app.tools.places import is_food_place, search_spots   # noqa: E402
from tests.check_agent import at, check          # noqa: E402

R1 = "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳"


def decisions(out, kind):
    return [t["payload"] for t in out["trace"] if t["event"] == "decision" and t["payload"].get("kind") == kind]


def walk_origin(out):
    calls = [t["payload"]["args"] for t in out["trace"] if t["event"] == "tool.call" and t["payload"]["tool"] == "get_walking_times"]
    return calls[0].get("origin") if calls else None


def main():
    fake_mode.install()
    set_cache(False)
    chat_api.use_llm(fake_analyze, fake_answer)
    c = TestClient(app)

    def ask(message, **kw):
        r = c.post("/api/chat", json={"message": message, "now": at("15:00"), **kw})
        assert r.status_code == 200, (r.status_code, r.text)
        return r.json()

    # ── A-1 · C) Google 호출 한도 → 정해 둔 안내, LLM 안 부름, rate_limited ──────────
    print("\n[A-1 · C] 도보 경로(Route Matrix) 호출 한도")
    original = requests.request

    def limited(method, url, **kw):
        if url.endswith("computeRouteMatrix"):
            return fake_mode._Response({"error": {"message": "Quota exceeded"}}, 429)
        return original(method, url, **kw)

    calls = {"answer": 0}

    def counting_answer(*a, **k):
        calls["answer"] += 1
        return fake_answer(*a, **k)
    chat_api.use_llm(fake_analyze, counting_answer)
    requests.request = limited
    out = ask(R1)
    requests.request = original
    print("   답변:", out["answer"].split("\n\n근거")[0].replace("\n", " / "))
    check(out["status"] == "rate_limited", f"status=rate_limited (이전: setup_required) → {out['status']}")
    check(out["setup_hint"] is None, "호출 한도는 설정 안내가 아님 (setup_hint 없음)")
    check(calls["answer"] == 0 and decisions(out, "fixed_answer"), "응답 LLM 을 부르지 않고 정해 둔 안내로 답함 (decision fixed_answer)")
    body = out["answer"].split("\n\n근거")[0]
    check(not _times(body), "답변 본문에 시각이 하나도 없음")
    check("이용량 한도" in body and "잠시 뒤" in body and "찾아 둔 후보" in body, "한도 안내 + 다시 시도 + 후보 이름(시각 없이)")
    check(out["course"] is None and out["plan_draft"] is None, "코스 · 계획 초안 없음")
    chat_api.use_llm(fake_analyze, fake_answer)

    # ── A-2) Google 키 누락 → setup_required, 키 이름만 ──────────────────────────
    print("\n[A-2] Google 키 누락")
    key = os.environ.pop(config.GOOGLE_KEY_NAME)
    out = ask(R1)
    os.environ[config.GOOGLE_KEY_NAME] = key
    check(out["status"] == "setup_required" and out["setup_hint"], "status=setup_required + 설정 안내")
    check(config.GOOGLE_KEY_NAME in out["answer"] and fake_mode.FAKE_KEY not in str(out), "답변에 키 이름만 있고 키 값은 없음")

    # ── A-3) 안전장치: LLM 이 근거 없는 시각을 넣으면 판단 결과로 바꿈 ──────────────
    print("\n[A-3] 안전장치 — 판단 결과에 없는 시각")

    def inventing_answer(user, intent, facts):
        return fake_answer(user, intent, facts) + "\n참고로 오후 5시 15분쯤 잠깐 쉬어 가세요."
    chat_api.use_llm(fake_analyze, inventing_answer)
    out = ask(R1)
    g = decisions(out, "answer_guard")
    check(g and "오후 5시 15분" in g[0]["value"], f"decision answer_guard 에 걸린 시각: {g[0]['value'] if g else None}")
    check("오후 5시 15분" not in out["answer"] and out["course"]["stops"][0]["arrive"] in out["answer"],
          "지어낸 시각은 빠지고 판단 결과(도착 시각 등)는 남음")
    chat_api.use_llm(fake_analyze, fake_answer)
    out = ask(R1)
    check(not decisions(out, "answer_guard"), "판단 결과만 쓴 답변은 그대로 통과")

    print("   시각 대조 단위 시험")
    facts = ["1. 가짜 시장 B — 도착 15:07 · 출발 15:47", "복귀: 17:39 도착 예상 (복귀 시각 18:00)"]
    check(unsupported_times("오후 3시 7분 도착, 6시까지 복귀", facts) == [], "'오후 3시 7분'=15:07, '6시'=18:00 으로 읽어 통과")
    check(unsupported_times("3시간 정도 걸려요, 체류 40분", facts) == [], "'3시간' · '40분'은 시각이 아님")
    check(unsupported_times("17:30 도착", facts) == ["17:30"], "판단 결과에 없는 17:30 은 걸림")
    check(unsupported_times("5시 반에 출발", facts) == ["5시 반"], "'5시 반'(17:30)도 걸림")

    # ── A-4 · C) GMS 호출 한도 → rate_limited ────────────────────────────────────
    print("\n[A-4 · C] LLM(GMS) 호출 한도")

    class RateLimitError(Exception):             # openai.RateLimitError 와 같은 이름
        pass

    def limited_llm(*a, **k):
        raise RateLimitError("429 secret-detail")
    chat_api.use_llm(limited_llm, fake_answer)
    out = ask(R1)
    check(out["status"] == "rate_limited" and "AI 서비스" in out["answer"] and "secret-detail" not in str(out),
          "status=rate_limited + 'AI 서비스 이용량' 안내 (오류 원문 숨김)")
    chat_api.use_llm(fake_analyze, fake_answer)

    # ── B) 일본 밖 좌표 · 출발지 규칙 ─────────────────────────────────────────────
    print("\n[B] 현재 위치 좌표")
    out = ask(R1, location={"lat": -90, "lng": -180})
    print("   안내:", out["warnings"][:2])
    check(decisions(out, "ignore_location") and any("일본 밖" in w for w in out["warnings"]), "일본 밖 좌표는 쓰지 않고 안내")
    o = walk_origin(out)
    check(not isinstance(o, dict) or o.get("lat") != -90, f"도보 계산 출발지가 남극이 아님: {o}")
    check(out["status"] == "ok" and out["course"], "코스가 정상으로 나옴 (이전: 모든 후보 탈락)")
    namba = {"lat": 34.6668, "lng": 135.5010}
    out = ask(R1, location=namba)
    o = walk_origin(out)
    check(not isinstance(o, dict) and any("지역을 말해" in w for w in out["warnings"]),
          "지역을 말했으면 검색처럼 출발지도 지역 기준 (복귀 지점에서 출발) + 그 사실을 안내")
    out = ask("현재 위치에서 18시까지 난바역으로 돌아와야 해. 2~3곳", location=namba)
    o = walk_origin(out)
    check(isinstance(o, dict) and abs(o["lat"] - namba["lat"]) < 1e-6, f"'현재 위치'라고 하면 기기 좌표에서 출발: {o}")

    # ── E) 관광지 후보에서 식당 · 장보기 가게 빼기 ────────────────────────────────
    print("\n[E] 관광지 후보 — 식당 · 장보기 가게 거르기")
    r = search_spots(area="난바", query="시장")
    ids = [s["place_id"] for s in r["data"]["spots"]]
    check(fake_mode.FOOD_ID not in ids and r["data"]["food_skipped"] >= 1, f"이름에 '시장'이 든 식당은 빠짐 (뺀 수 {r['data']['food_skipped']})")
    r = search_spots(area="난바", query="시장", exclude_food=False)
    check(fake_mode.FOOD_ID in [s["place_id"] for s in r["data"]["spots"]], "exclude_food=False(복귀 지점 찾기)면 그대로 나옴")
    real = {   # 2026-11-19 실제 조회 '시장'(신주쿠) 결과의 유형
        "자갈치시장": (["korean_restaurant", "restaurant", "food", "point_of_interest"], True),
        "장터": (["supermarket", "asian_grocery_store", "grocery_store", "food_store", "food", "store"], True),
        "My Basket": (["grocery_store", "market", "food_store", "food", "store"], True),
        "Sakananohokushin": (["deli", "japanese_restaurant", "meal_takeaway", "market", "food_store", "restaurant"], True),
        "신주쿠의 눈": (["cultural_landmark", "tourist_attraction", "point_of_interest"], False),
        "가짜 시장 B": (["market", "tourist_attraction"], False),
        "식당가가 있는 관광 시장": (["market", "tourist_attraction", "food", "restaurant"], False),
    }
    wrong = [n for n, (t, want) in real.items() if is_food_place(t) != want]
    check(not wrong, f"실제 유형 7건 판정이 기대와 같음 {('틀림: ' + str(wrong)) if wrong else ''}")
    out = ask(R1)
    check(fake_mode.FOOD_ID not in str(out["trace"]) and fake_mode.FOOD_ID not in str(out["excluded"]),
          "대화 결과의 후보 · 제외 목록에도 식당이 없음")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
