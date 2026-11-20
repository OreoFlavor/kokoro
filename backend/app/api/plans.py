"""코스 계획 라우터 (F3015 · F3016)

prefix 덕분에 경로 앞부분(/api/plans)을 한 번만 적는다.
1일차 라우터 모양을 그대로 두고, 저장소만 메모리 → SQLite(store.py)로 바꿨다.
    POST   /api/plans              저장 + 같은 날짜 시간이 겹치는 계획(overlaps)
    GET    /api/plans              목록 (핵심 값 · 생성 일시. 장소 이름은 부르지 않는다)
    GET    /api/plans/{id}         상세. ?names=true 면 장소 이름을 다시 조회해 붙인다 (NF3007: 이름은 저장하지 않음)
    GET    /api/plans/{id}/route   지도 화면용 이름 · 좌표 · 실제 도보 경로 (저장하지 않음, 실패해도 200 + warnings)
    PUT    /api/plans/{id}         수정 + overlaps
    DELETE /api/plans/{id}         삭제 → 204
"""
from fastapi import APIRouter, HTTPException

from .. import store
from ..place_names import attach_names
from ..jpy_rate import display_rate
from ..plan_route import build_route
from ..schemas import PlanBrief, PlanIn, PlanOut, PlanRoute, PlanSaved

router = APIRouter(prefix="/api/plans", tags=["plans"])
NOT_FOUND = "그런 코스 계획이 없습니다."


@router.post("", response_model=PlanSaved, status_code=201)
def create_plan(plan: PlanIn):
    saved, overlaps = store.create_plan(plan.model_dump())
    return {**saved, "overlaps": overlaps}


@router.get("", response_model=list[PlanBrief])    # 실제 주소는 /api/plans
def list_plans():
    return store.list_plans()


@router.get("/{plan_id}", response_model=PlanOut)
def get_plan(plan_id: int, names: bool = False):
    plan = store.get_plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if not names:
        return plan
    return {**attach_names(plan), "jpy_rate": _rate_if_shops(plan)}


@router.get("/{plan_id}/route", response_model=PlanRoute)
def get_plan_route(plan_id: int):
    plan = store.get_plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return {**build_route(plan), "jpy_rate": _rate_if_shops(plan)}


def _rate_if_shops(plan: dict) -> dict | None:
    """식당이 있는 계획이면 화면 원화 어림값용 환율 (결정 10, 날짜 단위 캐시 — 상세 · 지도를 연달아 열어도 ECOS 1회)"""
    if any(it["source"] == "hotpepper" for it in plan.get("items") or []):
        return display_rate()
    return None


@router.put("/{plan_id}", response_model=PlanSaved)
def update_plan(plan_id: int, plan: PlanIn):
    out = store.update_plan(plan_id, plan.model_dump())
    if out is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    saved, overlaps = out
    return {**saved, "overlaps": overlaps}


@router.delete("/{plan_id}", status_code=204)
def delete_plan(plan_id: int):
    if not store.delete_plan(plan_id):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
