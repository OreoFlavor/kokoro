"""백엔드 API 확인 (요구사항정의서 4.5 · F3017 · F3019 · NF3002 · NF3003) — FastAPI TestClient + 가짜 응답 모드

실행 (backend 폴더에서):
    python -m tests.check_api            가짜 LLM
    python -m tests.check_api --gms      진짜 LLM(GMS)으로 분석 · 응답 (Tool 은 가짜 응답)

DB 는 임시 폴더의 시험 전용 파일을 쓴다 (backend/planner.db 는 건드리지 않는다).
"""
import os
import sys
import tempfile

from app import config

config.DB_PATH = os.path.join(tempfile.mkdtemp(prefix="check_api_"), "api.db")   # app.main 을 불러오기 전에

from fastapi.testclient import TestClient       # noqa: E402

from app.api import chat as chat_api             # noqa: E402
from app.agent.fakes import fake_analyze, fake_answer   # noqa: E402
from app.main import LOGGER, app                 # noqa: E402
from app.events import BUS                       # noqa: E402
from app.tools import fake as fake_mode          # noqa: E402
from app.tools.base import set_cache             # noqa: E402
from tests.check_agent import at, check          # noqa: E402

R1 = "난바, 18시까지 난바역으로 돌아와야 해. 걸어서 2~3곳"


def events(out):
    return [t["event"] for t in out["trace"]]


def main():
    fake_mode.install()
    set_cache(False)
    gms = "--gms" in sys.argv
    if gms:
        from app.agent.llm import make_llm_fns
        fns = make_llm_fns()
        if fns is None:
            sys.exit("GMS_API_KEY 가 없습니다.")
        chat_api.use_llm(*fns)
        print("== 진짜 LLM(GMS) + 가짜 Tool 응답 ==")
    else:
        chat_api.use_llm(fake_analyze, fake_answer)
        print("== 가짜 LLM + 가짜 Tool 응답 ==")
    c = TestClient(app)

    def ask(message, sid=None, now="15:00", **kw):
        body = {"message": message, "now": at(now), **kw}
        if sid:
            body["session_id"] = sid
        r = c.post("/api/chat", json=body)
        assert r.status_code == 200, (r.status_code, r.text)
        return r.json()

    # ── 1) 세 경로 묶음과 형식 (4.5 · /docs) ──────────────────────────────────
    print("\n[1] /docs — 세 경로 묶음과 요청 · 응답 형식")
    spec = c.get("/openapi.json").json()
    paths = spec["paths"]
    print("   경로:", {p: sorted(m.upper() for m in v) for p, v in paths.items()})
    tags = {t for v in paths.values() for op in v.values() for t in op.get("tags", [])}
    # 필수 세 묶음(F3017) + 화면 설정(config, 지도 키 — 요구사항 외 추가)
    check({"chat", "plans", "logs"} <= tags and tags <= {"chat", "plans", "logs", "config"},
          f"tags 세 묶음이 따로 (+ 화면 설정 config): {sorted(tags)}")
    check({"/api/chat", "/api/plans", "/api/plans/{plan_id}", "/api/logs", "/api/logs/{session_id}"} <= set(paths),
          "대화 · 계획 · 로그가 서로 다른 경로")
    check(not ({"put", "patch"} & set(paths["/api/logs/{session_id}"])), "로그 경로에 수정(PUT · PATCH) 없음")
    schemas = spec["components"]["schemas"]
    check({"ChatIn", "ChatOut", "PlanIn", "PlanSaved", "LogSession", "LogEvent"} <= set(schemas),
          "요청 · 응답이 Pydantic 모델로 정의됨 (ChatIn · ChatOut · PlanIn · PlanSaved · LogSession · LogEvent)")
    check(c.get("/docs").status_code == 200, "/docs 화면이 열림")

    # ── 2) 대화 — 답변 · 코스 · 실행 이력 (F3019) ─────────────────────────────
    print("\n[2] 대화 한 번 — 답변과 함께 실행 단계 · Tool 이력")
    out = ask(R1)
    sid = out["session_id"]
    print("   상태:", out["status"], "| 세션:", sid, "| trace", len(out["trace"]), "건")
    check(out["status"] == "ok" and out["answer"] and sid, "세션 번호 없이 보내면 새로 만들어 돌려줌")
    check(out["course"] and len(out["course"]["stops"]) >= 2, f"코스 {len(out['course']['stops'])}곳 (도착 · 출발 · 늦어도 출발)")
    check(all(s["latest_depart"] for s in out["course"]["stops"]), "장소마다 늦어도 출발할 시각")
    print("   한 줄 설명:", [(s["name"], s["summary"]) for s in out["course"]["stops"]])
    check(all(s["summary"] for s in out["course"]["stops"] if not s["meal"]),
          "관광지마다 한 줄 설명 (유형 · 실내/야외 · 평점 — 받은 값으로만)")
    check(out["excluded"] and all(e["reason"] for e in out["excluded"]), "제외한 후보에 사유")
    ev = events(out)
    check(ev[0] == "session.start" and ev[-1] == "session.end", "trace 가 session.start ~ session.end 실행 순서")
    check([t["seq"] for t in out["trace"]] == sorted(t["seq"] for t in out["trace"]), "trace 가 seq 순서")
    check("tool.call" in ev and "tool.result" in ev and ev.count("step.enter") == 5, "trace 에 5단계 진입 · Tool 호출 이력")
    check(any(t["event"] == "decision" and t["payload"].get("kind") == "intent" for t in out["trace"]), "trace 에 LLM 판단과 이유")

    # ── 3) 계획 초안 → 저장 (place_id 만) ────────────────────────────────────
    print("\n[3] plan_draft 를 그대로 계획으로 저장")
    d = out["plan_draft"]
    check(d and [i["place_id"] for i in d["items"]] == [s["place_id"] for s in out["course"]["stops"]],
          "초안의 장소 = 코스 장소 (순서 그대로)")
    check(all("name" not in i for i in d["items"]) and d["source_session_id"] == sid, "초안에는 이름이 없고 만든 세션이 있음")
    print("   초안:", d["title"], d["plan_date"], d["start_time"], "~", d["end_time"])
    print("   출발 · 복귀:", d["origin"], d["return_point"])
    check(d["return_point"]["kind"] == "place" and d["return_point"]["place_id"] == fake_mode.STATION_ID
          and d["return_point"]["lat"] is None and d["origin"] == d["return_point"],
          "초안에 복귀 지점(난바역 place_id만) · 출발 지점(위치를 안 줘서 복귀 지점에서 출발)")
    r = c.post("/api/plans", json=d)
    check(r.status_code == 201, f"초안을 POST /api/plans 로 그대로 저장 ({r.status_code})")
    loc = ask("현재 위치 근처에서 18시까지 2곳", location={"lat": 34.6668, "lng": 135.5011})
    dl = loc["plan_draft"] or {}
    print("   현재 위치 요청 초안 출발:", dl.get("origin"))
    check((dl.get("origin") or {}).get("kind") == "device"
          and ((dl.get("origin") or {}).get("lat"), (dl.get("origin") or {}).get("lng")) == (34.6668, 135.5011),
          "현재 위치로 찾은 코스는 출발 지점에 그 좌표를 담음 (16절 결정 4)")

    # ── 4) 같은 세션 이어 가기 (Memory) ──────────────────────────────────────
    print("\n[4] 같은 session_id 로 후속 요청")
    out2 = ask("같은 조건에서 복귀만 19시로 바꿔줘", sid)
    check(out2["session_id"] == sid and out2["status"] == "ok", "같은 세션 번호가 그대로")
    check(out2["plan_draft"] and out2["plan_draft"]["end_time"] == "19:00", "이전 조건을 이어받아 복귀 시각만 19:00")
    check(events(out2).count("session.start") == 1, "trace 는 이번 요청 것만 (이전 요청 이벤트는 섞이지 않음)")

    # ── 5) 실행 로그 API (F3014) ─────────────────────────────────────────────
    print("\n[5] 실행 로그 API")
    lst = c.get("/api/logs").json()
    row = next((x for x in lst if x["session_id"] == sid), None)
    check(row and row["request_count"] == 2 and row["first_request"] == R1, "목록에 세션 · 요청 수 · 첫 요청")
    detail = c.get(f"/api/logs/{sid}").json()
    check([e["id"] for e in detail] == sorted(e["id"] for e in detail), "상세가 실행 순서대로")
    check([(e["seq"], e["event"]) for e in detail[-len(out2["trace"]):]] == [(t["seq"], t["event"]) for t in out2["trace"]],
          "로그 상세의 마지막 요청 = 화면 trace (같은 이벤트가 두 곳으로)")
    check(c.put(f"/api/logs/{sid}", json={}).status_code == 405, "로그 수정 요청 → 405")
    check(c.delete(f"/api/logs/{sid}").status_code == 204 and c.get(f"/api/logs/{sid}").status_code == 404, "삭제 → 204, 다시 조회 → 404")

    # ── 6) 재계획 지점 구분 ──────────────────────────────────────────────────
    print("\n[6] 재계획 지점")
    out3 = ask("난바, 30분 남았는데 세 곳 돌고 싶어")
    rp = out3["replan_points"]
    print("   상태:", out3["status"], "| 재계획 seq:", rp)
    check(rp and all(t["event"] == "replan" for t in out3["trace"] if t["seq"] in rp), "replan_points 가 trace 의 replan 이벤트를 가리킴")
    check(out3["status"] in ("infeasible", "ok"), "재계획 뒤에도 응답 (상한 · 전략 없음이면 사유와 함께)")

    # ── 7) Tool 이 필요 없는 요청 · 되묻기 ────────────────────────────────────
    print("\n[7] 인사 · 되묻기")
    out4 = ask("고마워! 덕분에 잘 다녀왔어")
    check(out4["course"] is None and out4["plan_draft"] is None and "tool.call" not in events(out4), "인사는 Tool 없이 답함")
    out5 = ask("근처 추천해줘")
    check(out5["status"] == "clarify" and "tool.call" not in events(out5), f"위치 · 시각이 없으면 되묻기 (status={out5['status']})")

    # ── 8) 로깅 Agent 를 떼도 대화 · trace 는 그대로 ─────────────────────────
    print("\n[8] 로깅 Agent 를 떼고 대화")
    LOGGER.detach()
    out6 = ask(R1)
    check(out6["status"] == "ok" and out6["trace"], "로깅이 없어도 답변 · trace 가 나옴 (trace 는 로그 DB 를 읽지 않음)")
    check(c.get(f"/api/logs/{out6['session_id']}").status_code == 404, "그 세션은 로그에 저장되지 않음")
    LOGGER.attach(BUS)

    # ── 9) 오류 안내 — 500 없이, 키 · 원문 없이 (NF3002 · NF3003) ─────────────
    print("\n[9] 오류 안내")
    key = os.environ.pop(config.GOOGLE_KEY_NAME)
    out7 = ask(R1)
    os.environ[config.GOOGLE_KEY_NAME] = key
    check(out7["status"] == "setup_required" and out7["setup_hint"], f"Google 키 누락 → 설정 안내: {out7['setup_hint']}")

    def boom(*a, **k):
        raise RuntimeError("secret-detail-xyz")
    chat_api.use_llm(boom, fake_answer)
    out8 = ask(R1)
    check(out8["status"] == "error" and "secret-detail-xyz" not in str(out8), "LLM 예외 → 200 + 일반 안내 (오류 원문 숨김)")

    chat_api._graph["app"] = None                # GMS 키가 없는 서버
    gms_key, fake_llm = os.environ.pop(config.GMS_KEY_NAME, None), config.FAKE_LLM
    config.FAKE_LLM = False
    out9 = ask(R1)
    if gms_key:
        os.environ[config.GMS_KEY_NAME] = gms_key
    config.FAKE_LLM = fake_llm
    check(out9["status"] == "setup_required" and "GMS_API_KEY" in out9["setup_hint"], "GMS 키 누락 → 서버는 켜진 채 설정 안내")
    check(all(v not in str(x) for x in (out7, out8, out9) for v in (fake_mode.FAKE_KEY, gms_key or "@@")),
          "응답 어디에도 키 값이 없음")

    # ── 10) 요청 형식 검사 ───────────────────────────────────────────────────
    print("\n[10] 잘못된 요청 → 422")
    chat_api.use_llm(fake_analyze, fake_answer)
    check(c.post("/api/chat", json={"message": ""}).status_code == 422, "빈 메시지")
    check(c.post("/api/chat", json={"message": "안녕", "session_id": "a b/c"}).status_code == 422, "세션 번호에 허용하지 않는 문자")
    check(c.post("/api/chat", json={"message": "안녕", "location": {"lat": 999, "lng": 0}}).status_code == 422, "좌표 범위 밖")

    print("\n모든 확인 통과")


if __name__ == "__main__":
    main()
