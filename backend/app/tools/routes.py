"""Google Routes — 지점 사이 도보 시간 (F3008 판단용 보조 Tool)

Route Matrix (WALK). 재계획 때 다시 부르지 않도록 모든 쌍을 한 번에 받는다.
지점은 place_id 와, 현재 위치 · 복귀 지점 좌표를 함께 받는다.
extra_points: 이름표를 붙인 좌표 지점 (예: HotPepper 식당 — place_id 가 없어 좌표로 넣는다. 코스에 식사를 넣을 때)
"""
from .base import fail, ok
from .common import check_coord
from .places import _google

ROUTE_MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
COMPUTE_ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
MAX_POINTS = 14           # 지점(출발 · 판단 후보 최대 10곳 · 식사 후보 2곳 · 복귀) 최대 14곳 — 14×14 = 196 요소(Route Matrix 한도 625 안)
MAX_INTERMEDIATES = 10    # Compute Routes 경유지 — 11곳부터는 Pro 등급이 된다


def _point(value, label):
    """지점 하나 → (이름표, waypoint, 실패). 문자열은 place_id, {"lat","lng"} 는 좌표."""
    if isinstance(value, str) and value:
        return value, {"waypoint": {"placeId": value}}, None
    if isinstance(value, dict):
        coord, err = check_coord(value.get("lat"), value.get("lng"))
        if err:
            return None, None, fail("BAD_ARGUMENT", f"{label}: {err['error']['message']}")
        return label, {"waypoint": {"location": {"latLng": {"latitude": coord[0], "longitude": coord[1]}}}}, None
    return None, None, fail("BAD_ARGUMENT", f"{label}은 place_id 문자열이나 {{lat, lng}} 이어야 합니다.")


def get_walking_times(place_ids: list | None = None, origin=None, return_point=None, extra_points: list | None = None):
    place_ids = list(place_ids or [])
    labels, waypoints = [], []
    if origin is not None:                        # 현재 위치 (이름표 "origin")
        label, wp, err = _point(origin, "origin")
        if err:
            return err
        labels.append(label)
        waypoints.append(wp)
    for pid in place_ids:
        label, wp, err = _point(pid, "place_id")
        if err:
            return err
        labels.append(label)
        waypoints.append(wp)
    for ex in extra_points or []:                 # 식당처럼 place_id 가 없는 지점 — {"label", "lat", "lng"}
        if not isinstance(ex, dict) or not ex.get("label"):
            return fail("BAD_ARGUMENT", "extra_points 는 {label, lat, lng} 목록이어야 합니다.")
        label, wp, err = _point({"lat": ex.get("lat"), "lng": ex.get("lng")}, str(ex["label"]))
        if err:
            return err
        labels.append(label)
        waypoints.append(wp)
    return_is_origin = return_point is not None and return_point == origin
    if return_point is not None and not return_is_origin:   # 복귀 지점 (이름표 "return")
        label, wp, err = _point(return_point, "return")
        if err:
            return err
        labels.append(label)
        waypoints.append(wp)

    if len(waypoints) < 2:
        return fail("BAD_ARGUMENT", "지점(place_ids · origin · return_point)은 합쳐서 2곳 이상이어야 합니다.")
    if len(waypoints) > MAX_POINTS:
        return fail("BAD_ARGUMENT", f"도보 일정이므로 지점은 최대 {MAX_POINTS}곳까지입니다.")
    if len(set(labels)) != len(labels):
        return fail("BAD_ARGUMENT", "같은 지점이 두 번 들어 있습니다.")

    body, err = _google("POST", ROUTE_MATRIX_URL,
                        "originIndex,destinationIndex,duration,distanceMeters,condition",
                        {"origins": waypoints, "destinations": waypoints, "travelMode": "WALK"})
    if err:
        return err
    pairs = []
    for el in body if isinstance(body, list) else []:
        i, j = el.get("originIndex", 0), el.get("destinationIndex", 0)
        if i == j:
            continue
        exists = el.get("condition") == "ROUTE_EXISTS"
        sec = int(str(el.get("duration", "0s")).rstrip("s") or 0) if exists else None
        pairs.append({"from": labels[i], "to": labels[j],
                      "walk_min": round(sec / 60) if sec is not None else None,   # 경로 없으면 None
                      "distance_m": el.get("distanceMeters") if exists else None})
    if not pairs:
        return fail("NO_DATA", "도보 경로를 계산하지 못했습니다.")
    return ok({"mode": "WALK", "pairs": pairs,
               "points": labels,                    # 계산한 지점 이름표 (place_id · "origin" · "return")
               "return_is_origin": return_is_origin,   # 복귀 지점이 현재 위치와 같으면 "origin" 으로 계산
               "note": "도보 시간만 포함합니다. 전철 · 버스 시간은 Google API가 일본에서 제공하지 않습니다."})


# ── 지도 화면용 실제 도보 경로 — Compute Routes (Agent Tool 아님 · 레지스트리에 넣지 않는다) ──
# 판단에는 쓰지 않는다 (판단은 Route Matrix). 계획 지도 화면(GET /api/plans/{id}/route)에서 길 모양을 그릴 때만 부른다.
# 필드 마스크는 폴리라인 · 구간 시간 · 거리만 → Essentials 등급. 결과는 저장하지 않는다 (약관 19.3, NF3007).
def _route_waypoint(value, label):
    """Compute Routes 지점 — Route Matrix 와 달리 {"waypoint": …} 로 감싸지 않는다"""
    _, wp, err = _point(value, label)
    return (wp["waypoint"], None) if wp else (None, err)


def get_walking_route(points: list | None = None):
    points = list(points or [])
    if len(points) < 2:
        return fail("BAD_ARGUMENT", "경로를 그리려면 지점이 2곳 이상이어야 합니다.")
    if len(points) - 2 > MAX_INTERMEDIATES:
        return fail("BAD_ARGUMENT", f"경유지는 최대 {MAX_INTERMEDIATES}곳까지입니다 (Essentials 등급).")
    wps = []
    for i, pt in enumerate(points):
        wp, err = _route_waypoint(pt, f"points[{i}]")
        if err:
            return err
        wps.append(wp)
    body, err = _google("POST", COMPUTE_ROUTES_URL,
                        "routes.polyline.encodedPolyline,routes.legs.duration,routes.legs.distanceMeters",
                        {"origin": wps[0], "destination": wps[-1], "intermediates": wps[1:-1], "travelMode": "WALK"})
    if err:
        return err
    routes = body.get("routes") or []
    if not routes or not (routes[0].get("polyline") or {}).get("encodedPolyline"):
        return fail("NO_DATA", "도보 경로를 찾지 못했습니다.")
    r = routes[0]
    legs = []
    for leg in r.get("legs") or []:
        sec = int(str(leg.get("duration", "0s")).rstrip("s") or 0)
        legs.append({"duration_min": round(sec / 60), "distance_m": leg.get("distanceMeters")})
    return ok({"mode": "WALK", "polyline": r["polyline"]["encodedPolyline"], "legs": legs})
