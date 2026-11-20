"""계획 지도 화면 데이터 (UI-03, GET /api/plans/{id}/route) — 화면설계서 10-1 · 10-5

계획에는 place_id(식당은 HotPepper 가게 id)만 저장돼 있으므로 지도를 열 때 이름 · 좌표를 다시 받고,
좌표가 있는 장소를 순서대로 이어 Compute Routes(WALK)로 실제 도보 경로를 받는다.
- 저장하지 않는다(약관 14.3 · 19.3, NF3007): 응답에만 싣는다. Tool 응답 캐시(1시간)는 30일 · 24시간 이내라 쓴다
- 실패해도 200: 경로를 못 받으면 path=None · legs=[] 와 warnings 문장. 원문 오류 · 키는 넣지 않는다(NF3002)
- 경로 범위: 출발 지점(seq 0) → 장소 1번 … 마지막 → 복귀 지점(seq 장소 수 + 1). 지점이 저장돼 있지 않으면 그 끝은 빼고 잇는다
  (16절 결정 4: place 는 place_id 로 좌표를 다시 받고, device · area 는 저장한 좌표를 쓴다)
"""
from .tools.base import Tool
from .tools.hotpepper import get_shop_names
from .tools.places import get_place_name
from .tools.routes import MAX_INTERMEDIATES, get_walking_route

# Agent 레지스트리에는 넣지 않고, Tool.run() 의 응답 캐시만 쓰려고 감싼다
_PLACE = Tool("get_place_name", "계획 화면 표시용 이름 · 좌표", {}, get_place_name)
_SHOPS = Tool("get_shop_names", "계획 화면 표시용 가게 정보", {}, get_shop_names)
_ROUTE = Tool("get_walking_route", "계획 지도용 도보 경로", {}, get_walking_route)

# 계획 상세 · 지도에 싣는 식당 정보 (get_shop_names 의 shops 값, 화면설계서 16절 결정 12)
SHOP_FIELDS = ("url", "genre", "genre_code", "budget_code", "budget_name")

ROUTE_FAIL ="실제 도보 경로를 불러오지 못해 순서만 직선으로 표시했습니다."
REASONS = {
    "INVALID_KEY": "Google 경로 API 키 설정을 확인해 주세요.",
    "RATE_LIMIT": "Google 경로 API 호출 한도에 닿았습니다. 잠시 뒤 다시 열어 주세요.",
    "NO_DATA": "장소 사이 도보 경로가 없습니다.",
}


def point_name(pt: dict, area: str | None, info: dict) -> str | None:
    """출발 · 복귀 지점 이름 (저장하지 않음): place 는 다시 조회한 이름, 지역 중심 · 현재 위치는 정해 둔 이름"""
    if pt["kind"] == "place":
        return (info.get(pt["place_id"]) or {}).get("name")
    if pt["kind"] == "area":
        return f"{area} 중심" if area else "지역 중심"
    return "출발 위치 (현재 위치)"


def _endpoint(pt: dict | None, seq: int, area: str | None, info: dict) -> dict | None:
    if not pt:
        return None
    d = (info.get(pt.get("place_id")) or {}) if pt["kind"] == "place" else pt
    return {"seq": seq, "kind": pt["kind"], "place_id": pt.get("place_id"), "name": point_name(pt, area, info),
            "lat": d.get("lat"), "lng": d.get("lng")}


def walking_path(points: list[dict | None]) -> str | None:
    """대화 응답 메인 지도용 도보 경로 (16절 결정 7 · 작업 D) — 인코딩 폴리라인 또는 None.
    points 는 순서대로 출발 → 장소들 → 복귀. 좌표가 없는 지점은 건너뛴다.
    좌표 2곳 미만 · 경유지 10곳 초과(Essentials 등급 유지 — 부르지 않음) · 실패면 None. 응답에만 싣고 저장하지 않는다(19.3).
    _ROUTE.run() 의 1시간 응답 캐시를 계획 지도와 함께 쓴다(같은 코스를 다시 보면 호출 0회)"""
    located = [{"lat": p["lat"], "lng": p["lng"]} for p in points
               if p and p.get("lat") is not None and p.get("lng") is not None]
    if len(located) < 2 or len(located) - 2 > MAX_INTERMEDIATES:
        return None
    out = _ROUTE.run(points=located)
    return out["data"].get("polyline") if out["ok"] else None


def build_route(plan: dict) -> dict:
    items = sorted(plan.get("items") or [], key=lambda it: it["seq"])
    warnings: list[str] = []
    ends = [p for p in (plan.get("origin"), plan.get("return_point")) if p and p["kind"] == "place"]

    info: dict[str, dict] = {}
    for pid in dict.fromkeys([it["place_id"] for it in items if it["source"] == "google"]
                             + [p["place_id"] for p in ends]):
        out = _PLACE.run(place_id=pid)
        info[pid] = out["data"] if out["ok"] else {}
    shop_ids = list(dict.fromkeys(it["place_id"] for it in items if it["source"] == "hotpepper"))
    if shop_ids:
        out = _SHOPS.run(shop_ids=shop_ids)
        shops = out["data"].get("shops", {}) if out["ok"] else {}
        info.update({i: shops.get(i) or {} for i in shop_ids})

    points = []
    for it in items:
        d = info.get(it["place_id"]) or {}
        shop = it["source"] == "hotpepper"
        points.append({"seq": it["seq"], "place_id": it["place_id"], "source": it["source"], "kind": it["kind"],
                       "name": d.get("name"), "lat": d.get("lat"), "lng": d.get("lng"),
                       "arrive": it["arrive"], "depart": it["depart"],
                       # 식당만: 링크 · 장르 · 예산 구간 (같은 가게 조회에 들어 있음 — 추가 호출 없음, 결정 12)
                       **{k: d.get(k) if shop else None for k in SHOP_FIELDS}})

    origin = _endpoint(plan.get("origin"), 0, plan.get("area"), info)
    ret = _endpoint(plan.get("return_point"), len(items) + 1, plan.get("area"), info)
    has = lambda p: p is not None and p["lat"] is not None and p["lng"] is not None    # noqa: E731

    located = [p for p in points if has(p)]
    if missing := len(points) - len(located):
        warnings.append(f"장소 {missing}곳의 좌표를 불러오지 못해 지도에서 뺐습니다.")
    for label, end in (("출발", origin), ("복귀", ret)):
        if end is not None and not has(end):
            warnings.append(f"{label} 지점 좌표를 불러오지 못해 지도에서 뺐습니다.")
    located = ([origin] if has(origin) else []) + located + ([ret] if has(ret) else [])
    if unnamed := sum(1 for p in points if not p["name"]):
        warnings.append(f"장소 {unnamed}곳의 이름을 불러오지 못했습니다.")

    path, legs = None, []
    if len(located) < 2:
        if len(points) + (origin is not None) + (ret is not None) >= 2:
            warnings.append("좌표가 있는 장소가 2곳 미만이라 경로를 그리지 않았습니다.")
    elif len(located) - 2 > MAX_INTERMEDIATES:
        warnings.append(f"지점(출발 · 복귀 포함)이 {MAX_INTERMEDIATES + 2}곳을 넘어 실제 도보 경로 대신 순서만 직선으로 표시했습니다.")
    else:
        out = _ROUTE.run(points=[{"lat": p["lat"], "lng": p["lng"]} for p in located])
        if out["ok"] and len(out["data"]["legs"]) == len(located) - 1:
            path = out["data"]["polyline"]
            legs = [{"from_seq": a["seq"], "to_seq": b["seq"], **leg}
                    for a, b, leg in zip(located, located[1:], out["data"]["legs"])]
        else:
            code = None if out["ok"] else out["error"]["code"]
            warnings.append(ROUTE_FAIL + (f" ({REASONS[code]})" if code in REASONS else ""))

    return {"plan": {k: plan[k] for k in ("plan_id", "title", "plan_date", "start_time", "end_time")},
            "origin": origin, "return_point": ret,
            "points": points, "path": path, "legs": legs, "warnings": warnings}
