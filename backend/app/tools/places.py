"""Google Places — 후보 조회(F3002) · 상세정보 조회(F3003)

Google 공통 호출 _google() 은 Routes(routes.py)도 같은 키로 쓴다.
"""
import math

import requests

from .. import config
from .base import fail, ok
from .common import basis_note, parse_date, resolve_center

PLACES_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
PLACES_DETAIL_URL = "https://places.googleapis.com/v1/places/{place_id}"


# ── Google 공통 호출 (Places · Routes 가 같은 키를 쓴다) ──────
def _google(method, url, field_mask, body=None):
    key = config.get_key(config.GOOGLE_KEY_NAME)
    if not key:
        return None, fail("INVALID_KEY", f"{config.GOOGLE_KEY_NAME}가 없습니다.")
    headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": field_mask}   # 필요한 필드만 → 요금 등급이 정해진다
    try:
        res = requests.request(method, url, headers=headers, json=body, timeout=config.TOOL_TIMEOUT_SEC)
    except requests.RequestException:              # 오류 원문에는 키가 섞일 수 있다
        return None, fail("UPSTREAM_ERROR", "Google API를 부르지 못했습니다.")
    if res.status_code == 200:
        try:
            return res.json(), None
        except ValueError:
            return None, fail("UPSTREAM_ERROR", "Google 응답을 해석하지 못했습니다.")
    try:
        err_body = res.json()
        if isinstance(err_body, list):             # Route Matrix 는 오류도 [ {...} ] 목록으로 감싼다
            err_body = err_body[0] if err_body else {}
        msg = str(err_body.get("error", {}).get("message", ""))
    except (ValueError, AttributeError):
        msg = ""
    if res.status_code == 400 and "API key" in msg:
        return None, fail("INVALID_KEY", "Google API 키가 유효하지 않습니다.")
    if res.status_code == 400 and "Place ID" in msg:
        return None, fail("NOT_FOUND", "그런 장소(place_id)가 없습니다.")
    if res.status_code == 403:
        return None, fail("INVALID_KEY", "Google API 키 권한이 없습니다. (API 사용 설정 · 키 제한 · 결제 연결 확인)")
    if res.status_code == 404:
        return None, fail("NOT_FOUND", "대상을 찾지 못했습니다.")
    if res.status_code == 429:
        return None, fail("RATE_LIMIT", "Google API 할당량을 넘었습니다.")
    if res.status_code == 400:
        return None, fail("BAD_ARGUMENT", "Google API 요청 형식이 잘못되었습니다.")
    return None, fail("UPSTREAM_ERROR", f"Google API 오류 (HTTP {res.status_code})")


# ── F3002 후보 관광지 — Text Search (Enterprise 등급: 평점 · 리뷰 수 포함. 영업시간은 넣지 않는다) ──
# 실내로 보는 장소 유형 (비 예보 때 우선)
INDOOR_TYPES = {"museum", "art_gallery", "aquarium", "shopping_mall", "department_store",
                "movie_theater", "library", "bowling_alley", "market", "store"}

INDOOR_FOOD_TYPES = {"cafe", "coffee_shop", "tea_house", "dessert_shop", "bakery", "ice_cream_shop", "restaurant",
                     "food_court", "bar", "pub"}

# 관광지 후보에서 뺄 장소 — 식당 · 카페 · 장보기 가게 (식당은 HotPepper 가 따로 맡는다)
# 2026-11-19 실제 조회: '시장'(신주쿠)에 korean_restaurant '자갈치시장', supermarket '장터',
# market 유형이 붙은 슈퍼 체인이 섞여 나옴. 일본어 '市場'은 이름에 市場이 든 이자카야 · 스시집이 더 많았다.
FOOD_TYPES = {"food", "restaurant", "cafe", "coffee_shop", "bar", "pub", "wine_bar", "bakery", "deli",
              "meal_takeaway", "meal_delivery", "food_store", "grocery_store", "supermarket",
              "convenience_store", "liquor_store", "ice_cream_shop", "dessert_shop", "confectionery"}
# 식당 유형이 있어도 관광지로 볼 유형 (예: 관광 시장, 전망 식당이 있는 랜드마크)
SIGHT_TYPES = {"tourist_attraction", "cultural_landmark", "historical_landmark", "historical_place", "monument",
               "museum", "art_gallery", "observation_deck", "aquarium", "zoo", "amusement_park", "park",
               "garden", "shrine", "temple", "place_of_worship", "shopping_mall", "department_store"}


def is_indoor(types) -> bool:
    """실내로 보는 곳 — 비 예보 때 판단에 쓴다. 카페 · 식당도 실내 (11-19: 빠져 있어 비 오면 카페가 '실외라 불가'로 빠졌음)"""
    ts = set(types or [])
    return bool(ts & INDOOR_TYPES) or any(t in INDOOR_FOOD_TYPES or t.endswith("_restaurant") for t in ts)


def is_food_place(types) -> bool:
    """식당 · 장보기 가게이고 관광지 유형은 없는 곳"""
    ts = set(types or [])
    food = any(t in FOOD_TYPES or t.endswith("_restaurant") or t.endswith("_grocery_store") for t in ts)
    return food and not (ts & SIGHT_TYPES)


def _rect(center, radius_km):
    """중심 ± 반경으로 사각형 (Text Search 의 locationRestriction 은 사각형만 받는다)"""
    dlat = radius_km / 111.0
    dlng = radius_km / (111.0 * max(0.2, math.cos(math.radians(center[0]))))
    return {"rectangle": {"low": {"latitude": center[0] - dlat, "longitude": center[1] - dlng},
                          "high": {"latitude": center[0] + dlat, "longitude": center[1] + dlng}}}


def search_spots(area: str | None = None, query: str = "관광 명소", radius_km: float = 1.0,
                 indoor_only: bool = False, lat: float | None = None, lng: float | None = None,
                 exclude_food: bool = True):
    coord, by, err = resolve_center(area, lat, lng)     # 좌표가 있으면 좌표, 없으면 지역 표의 중심
    if err:
        return err
    if not query:
        return fail("BAD_ARGUMENT", "query는 비울 수 없습니다.")
    if not (0.3 <= radius_km <= 2.0):
        return fail("BAD_ARGUMENT", "도보 일정이므로 radius_km는 0.3~2.0 사이여야 합니다.")
    body, err = _google("POST", PLACES_SEARCH_URL,
                        # rating · userRatingCount 는 Enterprise 등급 필드 (월 무료 1,000회) — 평점 낮은 곳을 뒤로 보낼 때 쓴다
                        "places.id,places.displayName,places.location,places.types,places.formattedAddress,"
                        "places.rating,places.userRatingCount",
                        {"textQuery": query, "languageCode": "ko", "regionCode": "JP",
                         "locationRestriction": _rect(coord, radius_km), "pageSize": 20})
    if err:
        return err
    spots, food_skipped = [], 0
    for pl in body.get("places", []):              # 판단에 쓸 값만
        types = pl.get("types", [])
        if exclude_food and is_food_place(types):  # 관광지 후보에 식당 · 장보기 가게를 넣지 않는다 (복귀 지점 찾기는 끔)
            food_skipped += 1
            continue
        indoor = is_indoor(types)
        if indoor_only and not indoor:
            continue
        loc = pl.get("location", {})
        spots.append({"place_id": pl.get("id"), "name": (pl.get("displayName") or {}).get("text"),
                      "lat": loc.get("latitude"), "lng": loc.get("longitude"),
                      "types": types, "indoor": indoor, "address": pl.get("formattedAddress"),
                      "rating": pl.get("rating"), "reviews": pl.get("userRatingCount")})
    where = area if by == "area" else f"({coord[0]:.4f}, {coord[1]:.4f})"
    if not spots:
        return fail("NO_DATA", f"{where} 반경 {radius_km}km에 '{query}' 결과가 없습니다.")
    return ok({"area": area, "query": query,
               # 실제로 조회한 기준 (F3002) — 반경 기본값 적용 여부와 지역 → 좌표 변환을 그대로 보여 준다
               "searched": {"lat": coord[0], "lng": coord[1], "radius_km": radius_km, "by": by},
               "basis_note": basis_note(area, coord, by),
               "food_skipped": food_skipped,       # 식당 · 장보기 가게라 뺀 수
               "spots": spots})


# ── F3003 관광지 상세 — Place Details (영업시간은 Enterprise 등급: 코스에 넣을 후보만 부른다) ──
def _hours_on(periods, day):
    """regularOpeningHours.periods 에서 그 날짜의 영업 구간 [('09:00','17:00'), ...]. 자정 넘김은 '25:00' 처럼 적는다."""
    gday = (day.weekday() + 1) % 7               # Google: 0=일요일
    out = []
    for p in periods:
        o, c = p.get("open"), p.get("close")
        if o is None:
            continue
        if c is None:                             # close 없음 = 24시간 영업
            return [("00:00", "24:00")]
        if o.get("day") != gday:
            continue
        ch = c.get("hour", 0) + (24 if c.get("day") != o.get("day") else 0)
        out.append((f'{o.get("hour", 0):02d}:{o.get("minute", 0):02d}', f'{ch:02d}:{c.get("minute", 0):02d}'))
    return out


def get_spot_detail(place_id: str, visit_date: str):
    if not place_id:
        return fail("BAD_ARGUMENT", "place_id는 필수입니다. (search_spots가 준 값을 넘긴다)")
    day, err = parse_date(visit_date, "visit_date")
    if err:
        return err
    body, err = _google("GET", PLACES_DETAIL_URL.format(place_id=place_id) + "?languageCode=ko",
                        "id,displayName,regularOpeningHours,rating,types")
    if err:
        return err
    hours = body.get("regularOpeningHours")
    periods = (hours or {}).get("periods")
    today_hours = _hours_on(periods, day) if periods else None
    return ok({"place_id": body.get("id", place_id),
               "name": (body.get("displayName") or {}).get("text"),
               "rating": body.get("rating"),
               "visit_date": day.isoformat(),
               # 영업시간 정보가 없으면 None — 임의로 채우지 않고 '판단 불가'로 남긴다
               "open_hours": today_hours,
               "closed_that_day": today_hours == [] if today_hours is not None else None,
               "weekday_text": (hours or {}).get("weekdayDescriptions")})


# ── 계획 상세 · 지도 표시용 이름 · 좌표 다시 조회 (Agent Tool 아님 · 레지스트리에 넣지 않는다) ──
# 이용 조건(NF3007): Google 장소 이름 · 좌표는 저장하지 않는다. 계획에는 place_id 만 두고, 보여 줄 때 다시 받는다.
def get_place_name(place_id: str):
    if not place_id:
        return fail("BAD_ARGUMENT", "place_id는 필수입니다.")
    # types · location 은 Essentials 필드라 displayName(Pro)과 함께 받아도 요금 등급이 그대로다
    # (types: 한 줄 설명용, location: 지도 화면 마커용). 평점 · 리뷰 수는 Enterprise 등급이라 받지 않는다.
    body, err = _google("GET", PLACES_DETAIL_URL.format(place_id=place_id) + "?languageCode=ko",
                        "id,displayName,types,location")
    if err:
        return err
    loc = body.get("location") or {}
    return ok({"place_id": body.get("id", place_id), "name": (body.get("displayName") or {}).get("text"),
               "types": body.get("types") or [], "lat": loc.get("latitude"), "lng": loc.get("longitude")})
