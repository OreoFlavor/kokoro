"""Google Routes — 장소 사이 도보 시간 (F3008 판단용 보조 Tool)

Route Matrix (WALK). 재계획 때 다시 부르지 않도록 모든 쌍을 한 번에 받는다.
"""
from .base import fail, ok
from .places import _google

ROUTE_MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"


def get_walking_times(place_ids: list):
    if not place_ids or len(place_ids) < 2:
        return fail("BAD_ARGUMENT", "place_ids는 2개 이상이어야 합니다.")
    if len(place_ids) > 10:
        return fail("BAD_ARGUMENT", "도보 일정이므로 장소는 최대 10곳까지입니다.")
    wp = [{"waypoint": {"placeId": pid}} for pid in place_ids]
    body, err = _google("POST", ROUTE_MATRIX_URL,
                        "originIndex,destinationIndex,duration,distanceMeters,condition",
                        {"origins": wp, "destinations": wp, "travelMode": "WALK"})
    if err:
        return err
    pairs = []
    for el in body if isinstance(body, list) else []:
        i, j = el.get("originIndex", 0), el.get("destinationIndex", 0)
        if i == j:
            continue
        exists = el.get("condition") == "ROUTE_EXISTS"
        sec = int(str(el.get("duration", "0s")).rstrip("s") or 0) if exists else None
        pairs.append({"from": place_ids[i], "to": place_ids[j],
                      "walk_min": round(sec / 60) if sec is not None else None,   # 경로 없으면 None
                      "distance_m": el.get("distanceMeters") if exists else None})
    if not pairs:
        return fail("NO_DATA", "도보 경로를 계산하지 못했습니다.")
    return ok({"mode": "WALK", "pairs": pairs,
               "note": "도보 시간만 포함합니다. 전철 · 버스 시간은 Google API가 일본에서 제공하지 않습니다."})
