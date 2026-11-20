"""대화 라우터 (F3017 · F3019) — POST /api/chat

요청 하나 = run_agent 한 번. 세션 번호가 있으면 Memory 를 이어 가고(F3010), 없으면 새로 만들어 돌려준다.
    · trace: 이번 요청에서 발행된 이벤트를 collect() 로 따로 모은 것 — 로그 DB 를 읽지 않는다.
      로깅 Agent 가 멈춰도 화면의 실행 이력은 그대로 나온다 (F3012 분리 · F3019 표시)
    · plan_draft: 코스를 그대로 POST /api/plans 에 보낼 수 있는 초안. place_id 만 담는다 (NF3007)
    · 오류: run_agent 가 예외를 안내 문장으로 바꾼다. 응답에는 키 값 · 오류 원문을 넣지 않는다 (NF3002 · NF3003)
"""
import logging
import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import ValidationError

from .. import config
from ..agent import make_graph, run_agent
from ..agent.judge import hm_to_min
from ..events import BUS, collect
from ..jpy_rate import display_rate, remember, view
from ..place_summary import shop_summary, spot_summary
from ..plan_route import walking_path
from ..schemas import ChatIn, ChatOut, PlanIn
from ..tools.common import JST

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])

SETUP_LLM = "LLM(GMS) 연결 설정이 필요합니다. 프로젝트 루트 .env 의 GMS_API_KEY 를 확인한 뒤 서버를 다시 켜 주세요."
SETUP_TOOL = "{tool} 호출에 필요한 API 키 설정을 확인해 주세요. (.env 의 키 이름과 사용 설정)"

_graph = {"app": None}


def use_llm(llm_analyze, llm_answer):
    """시험에서 LLM 함수를 바꿔 끼울 때 쓴다."""
    _graph["app"] = make_graph(llm_analyze, llm_answer, BUS.emit)


def _app():
    """그래프는 처음 부를 때 한 번 만든다. GMS 키가 없으면 None (서버는 켜 두고 설정 안내)."""
    if _graph["app"] is None:
        if config.FAKE_LLM:
            from ..agent.fakes import fake_analyze, fake_answer
            fns = (fake_analyze, fake_answer)
        else:
            from ..agent.llm import make_llm_fns
            fns = make_llm_fns()
        if fns is None:
            return None
        _graph["app"] = make_graph(*fns, BUS.emit)
    return _graph["app"]


def _now_iso(now: datetime | None) -> str | None:
    if now is None:
        return None
    return (now if now.tzinfo else now.replace(tzinfo=JST)).isoformat()


def _course(s: dict) -> dict | None:
    j = s.get("judged") or {}
    if not s.get("feasible") or not j.get("course"):
        return None
    c = j["course"]
    ret = s.get("return_point") or {}
    info = {x["place_id"]: x for x in s.get("candidates") or []}
    stops = [{**st, "summary": shop_summary(st.get("catch")) if st.get("meal") else
              spot_summary(*(info.get(st["place_id"], {}).get(k) for k in ("types", "rating", "reviews")))}
             for st in c.get("stops") or []]
    origin_point, end_point = _map_point(s.get("origin")), _map_point(ret)
    return {**c, "stops": stops, "return_point": ret.get("name"),
            "origin_point": origin_point, "end_point": end_point,
            "path": _path([origin_point, *stops, end_point])}


def _path(points: list) -> str | None:
    """메인 지도 실제 도보 경로 (16절 결정 7). 어떤 실패도 대화 응답을 깨뜨리지 않는다 — None 이면 화면은 회색 점선 (NF3003)"""
    try:
        return walking_path(points)
    except Exception as e:
        log.warning("코스 경로 조회 실패: %s", type(e).__name__)
        return None


def _map_point(p: dict | None) -> dict | None:
    """지도 마커용 지점 (이름 · 좌표만). 좌표가 없으면 None"""
    if not p or p.get("lat") is None or p.get("lng") is None:
        return None
    return {"name": p.get("name"), "lat": p["lat"], "lng": p["lng"]}


def _excluded(s: dict) -> list[dict]:
    j = s.get("judged") or {}
    out = [{"place_id": e.get("place_id"), "name": e.get("name"), "reason": e.get("reason") or "제외"}
           for e in (j.get("excluded") or []) + (j.get("dropped") or [])]
    out += [{"place_id": r.get("place_id"), "name": r.get("name"), "reason": r.get("reason") or "재계획으로 교체"}
            for r in s.get("replaced") or []]
    return out


def _shops(s: dict) -> list[dict]:
    return [{"name": x.get("name"), "status": x.get("status"), "reasons": x.get("reasons") or [],
             "address": x.get("address"), "url": x.get("url"), "genre": x.get("genre"), "genre_code": x.get("genre_code"), "budget": x.get("budget_name"),
             "summary": shop_summary(x.get("catch"))}
            for x in s.get("shops") or []]


def _jpy_rate(s: dict, course: dict | None, shops: list[dict]) -> dict | None:
    """식당(shops 또는 코스의 식사 장소)이 있는 응답이면 화면 원화 어림값용 환율 (16절 결정 10).
    Agent 가 예산 판단에 쓰려고 이미 받았으면 그 값을 쓰고, 아니면 따로 조회한다(날짜 단위 캐시).
    실패하면 None — 대화 응답은 그대로 (NF3003)"""
    has_meal = any(st.get("meal") for st in (course or {}).get("stops") or [])
    if not (shops or has_meal):
        return None
    if s.get("rate"):
        remember(s["rate"])
        return view(s["rate"])
    return display_rate()


def _status(s: dict) -> str:
    """화면이 다음 할 일을 고를 수 있게: 기다리기(rate_limited) · 설정 확인(setup_required) · 조건 바꾸기(infeasible) …"""
    if s.get("stop_reason") == "llm_rate_limit":
        return "rate_limited"
    if s.get("stop_reason") in ("error", "recursion"):
        return "error"
    if s.get("fatal"):
        return "rate_limited" if s["fatal"].get("code") == "RATE_LIMIT" else "setup_required"
    if s.get("missing"):
        return "clarify"
    if s.get("intent") == "course" and not s.get("feasible"):
        return "infeasible"
    return "ok"


def _setup_hint(s: dict) -> str | None:
    """설정을 고쳐야 할 때만 (키 누락 · 틀림). 호출 한도는 기다리면 되므로 설정 안내가 아니다 — 답변이 안내한다."""
    f = s.get("fatal")
    if not f or f.get("code") == "RATE_LIMIT":
        return None
    return SETUP_TOOL.format(tool=f.get("tool", "외부 API"))


def _plan_point(p: dict | None) -> dict | None:
    """Memory 의 출발 · 복귀 지점 → 계획 저장 형식 (16절 결정 4).
    Google 장소면 place_id 만, 현재 위치 · 지역 중심이면 좌표 (Google 좌표는 저장하지 않음)"""
    if not p:
        return None
    if p.get("place_id"):
        return {"kind": "place", "place_id": p["place_id"]}
    if p.get("lat") is None or p.get("lng") is None:
        return None
    return {"kind": "device" if p.get("name") == "현재 위치" else "area", "lat": p["lat"], "lng": p["lng"]}


def _plan_draft(s: dict, now_iso: str | None, sid: str) -> dict | None:
    """확정 코스를 계획 저장 형식으로. 이름은 넣지 않는다 (place_id 만, NF3007). 형식에 맞지 않으면 None."""
    mem = s.get("memory") or {}
    course = mem.get("course") if mem.get("course_feasible") and s.get("feasible") else None
    if not course:
        return None
    cond = mem.get("conditions") or {}
    now = datetime.fromisoformat(now_iso).astimezone(JST) if now_iso else datetime.now(JST)
    start = min([now.strftime("%H:%M")] + [c["arrive"] for c in course], key=hm_to_min)
    end = cond.get("return_time") or ((s.get("judged") or {}).get("course") or {}).get("return_arrive")
    area = cond.get("area")
    body = {"title": f"{area} 즉흥 코스" if area else "즉흥 코스", "plan_date": now.date().isoformat(),
            "start_time": start, "end_time": end, "area": area, "source_session_id": sid,
            "origin": _plan_point(mem.get("origin")), "return_point": _plan_point(mem.get("return_point")),
            "items": [({"place_id": c["shop_id"], "source": "hotpepper", "kind": "restaurant"} if c.get("meal") else
                       {"place_id": c["place_id"], "source": "google", "kind": "spot"})
                      | {"arrive": c["arrive"], "depart": c["depart"]} for c in course]}
    try:
        return PlanIn(**body).model_dump(mode="json")
    except (ValidationError, TypeError):           # 자정을 넘는 코스 등 — 초안만 생략, 답변은 그대로
        return None


@router.post("", response_model=ChatOut)
def chat(req: ChatIn):
    sid = req.session_id or uuid.uuid4().hex[:12]
    app = _app()
    if app is None:
        return {"session_id": sid, "status": "setup_required", "answer": SETUP_LLM, "setup_hint": SETUP_LLM}

    now_iso = _now_iso(req.now)
    location = req.location.model_dump() if req.location else None
    with collect() as events:
        s = run_agent(app, req.message, now=now_iso, location=location, session_id=sid, emit=BUS.emit)
    trace = [{k: m[k] for k in ("seq", "ts", "event", "payload")} for m in events]
    try:                                           # 형식 검사까지 여기서 — 밖에서 실패하면 500 이 된다
        course, shops = _course(s), _shops(s)
        return ChatOut(**{
            "session_id": sid, "status": _status(s), "intent": s.get("intent"),
            "answer": str(s.get("answer") or ""),
            "course": course, "excluded": _excluded(s), "shops": shops,
            "trace": trace, "replan_points": [m["seq"] for m in trace if m["event"] == "replan"],
            "warnings": list(s.get("notes") or []),
            "tool_errors": [{"tool": e.get("tool", ""), "code": e.get("code", ""), "message": e.get("message", "")}
                            for e in s.get("tool_errors") or []],
            "setup_hint": _setup_hint(s), "plan_draft": _plan_draft(s, now_iso, sid),
            "jpy_rate": _jpy_rate(s, course, shops),
        })
    except Exception as e:                         # 응답 조립이 실패해도 500 대신 안내 (오류 원문은 숨김)
        log.warning("chat 응답 조립 실패: %s", type(e).__name__)
        return {"session_id": sid, "status": "error", "trace": trace,
                "answer": str(s.get("answer") or "요청을 처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요.")}
