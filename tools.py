"""일본 즉흥 도보 플래너 Tool

쓰는 법:
    1. .env.example 을 .env 로 복사하고 키를 채운다 (키 발급 절차는 README 참고). 코드에는 적지 않는다
    2. python tools.py  → Tool 목록과 Tool 마다 정상 · 빈 입력 · 키 없음 · 결과 없음 결과가 찍힌다

지킬 약속 (tools_start.py 와 같다)
    · 성공도 실패도 ok() · fail() 로 돌려준다. 예외를 밖으로 던지지 않는다
    · 응답 원본을 통째로 넘기지 않는다. 판단에 쓸 값만 뽑는다
    · 비어 있는 값은 "" 나 0 으로 채우지 않는다 (None 으로 둔다)
    · 오류 메시지에 API 키나 키가 든 주소를 넣지 않는다

Tool 목록 (모두 외부 API Tool, 자세한 명세는 docs/Tool정의서.md)
    ③-1 search_spots        F3002  Google Places Text Search   — 지역 반경 안 관광지 후보
    ③-2 get_spot_detail     F3003  Google Place Details        — 그날 영업시간 · 휴무
    ③-3 get_walking_times   F3004  Google Route Matrix (WALK)  — 장소 사이 도보 시간
    ③-4 search_restaurants  F3004  HotPepper グルメ            — 주변 식당, 영업시간 문자열
    ③-5 get_weather         판단   OpenWeatherMap              — 3시간 단위 강수확률, 기온 (4일 뒤까지)
    ③-6 get_jpy_rate        판단   한국은행 ECOS               — 엔 → 원 환율 (원화 예산과 엔화 가격대 비교)
"""
import math
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable

import requests
from dotenv import load_dotenv

load_dotenv()             # .env 의 키를 환경변수로 읽는다

# ── ① 약속: 성공도 실패도 같은 모양 ──────────────────────────
def ok(data):
    return {"ok": True, "data": data}

def fail(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}

# 실패 코드
#   BAD_ARGUMENT    입력이 규격과 다르다 (빈 값 · 형식 틀림 · 모르는 인자 · 범위 밖)
#   INVALID_KEY     키가 없거나 틀렸다 (권한 없음 · 활성화 전 키 포함)
#   NOT_FOUND       찾는 대상이 없다 (없는 place_id)
#   NO_DATA         조회는 됐지만 결과가 비었다
#   RATE_LIMIT      호출 한도를 넘었다                    ← 이 도메인에서 추가
#   UPSTREAM_ERROR  외부 API 가 응답하지 않았다 (시간 초과 · 서버 오류)

# ── ② Tool 명함: 이름 · 설명 · 입력 규격 · 함수 ──────────────
@dataclass
class Tool:
    name: str             # 이름표
    description: str      # 언제 쓰는지 (모델이 읽는다)
    parameters: dict      # 입력 규격 (JSON Schema)
    func: Callable        # 실제로 일하는 함수

    def run(self, **kwargs):
        try:
            return self.func(**kwargs)
        except TypeError:
            return fail("BAD_ARGUMENT", "입력값이 규약과 다릅니다.")
        except Exception:
            return fail("UPSTREAM_ERROR", "Tool 실행 중 오류입니다.")

# ── 공통 도우미 ──────────────────────────────────────────────
JST = timezone(timedelta(hours=9))     # 일본 시각 (한국 시각과 같다)

# 모델이 좌표를 지어내지 못하게, 지원 지역을 고정 표로 둔다. 모르는 지역은 BAD_ARGUMENT.
AREAS = {
    "난바": (34.6659, 135.5013), "우메다": (34.7025, 135.4959), "신사이바시": (34.6750, 135.5010),
    "교토역": (34.9858, 135.7588), "기온": (35.0037, 135.7750),
    "신주쿠": (35.6896, 139.7006), "시부야": (35.6580, 139.7016), "긴자": (35.6717, 139.7650),
    "아사쿠사": (35.7118, 139.7966),
    "하카타": (33.5902, 130.4207), "텐진": (33.5911, 130.3989),
    "삿포로역": (43.0687, 141.3508),
}

def _area(area):
    if not area:
        return None, fail("BAD_ARGUMENT", "area는 필수입니다.")
    if area not in AREAS:
        return None, fail("BAD_ARGUMENT", f"지원하지 않는 지역입니다. 가능한 값: {', '.join(AREAS)}")
    return AREAS[area], None

def _parse_date(s, name):
    try:
        return date.fromisoformat(s), None
    except (TypeError, ValueError):
        return None, fail("BAD_ARGUMENT", f"{name}는 YYYY-MM-DD 형식이어야 합니다.")

# ── ③ 외부 API Tool ──────────────────────────────────────────

# ③-0 Google 공통 호출 (Places · Routes 가 같은 키를 쓴다)
GOOGLE_KEY_NAME = "GOOGLE_MAPS_API_KEY"
PLACES_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
PLACES_DETAIL_URL = "https://places.googleapis.com/v1/places/{place_id}"
ROUTE_MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"     # 설계 확인(TRANSIT)용

def _google(method, url, field_mask, body=None):
    key = os.getenv(GOOGLE_KEY_NAME)
    if not key:
        return None, fail("INVALID_KEY", f"{GOOGLE_KEY_NAME}가 없습니다.")
    headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": field_mask}   # 필요한 필드만 → 요금 등급이 정해진다
    try:
        res = requests.request(method, url, headers=headers, json=body, timeout=15)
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

# ③-1 F3002 후보 관광지 — Text Search (Pro 등급 필드만: 영업시간은 넣지 않는다)
# 실내로 보는 장소 유형 (비 예보 때 우선)
INDOOR_TYPES = {"museum", "art_gallery", "aquarium", "shopping_mall", "department_store",
                "movie_theater", "library", "bowling_alley", "market", "store"}

def _rect(center, radius_km):
    """중심 ± 반경으로 사각형 (Text Search 의 locationRestriction 은 사각형만 받는다)"""
    dlat = radius_km / 111.0
    dlng = radius_km / (111.0 * max(0.2, math.cos(math.radians(center[0]))))
    return {"rectangle": {"low": {"latitude": center[0] - dlat, "longitude": center[1] - dlng},
                          "high": {"latitude": center[0] + dlat, "longitude": center[1] + dlng}}}

def search_spots(area: str, query: str = "관광 명소", radius_km: float = 1.0, indoor_only: bool = False):
    coord, err = _area(area)
    if err:
        return err
    if not query:
        return fail("BAD_ARGUMENT", "query는 비울 수 없습니다.")
    if not (0.3 <= radius_km <= 2.0):
        return fail("BAD_ARGUMENT", "도보 일정이므로 radius_km는 0.3~2.0 사이여야 합니다.")
    body, err = _google("POST", PLACES_SEARCH_URL,
                        "places.id,places.displayName,places.location,places.types,places.formattedAddress",
                        {"textQuery": query, "languageCode": "ko", "regionCode": "JP",
                         "locationRestriction": _rect(coord, radius_km), "pageSize": 20})
    if err:
        return err
    spots = []
    for pl in body.get("places", []):              # 판단에 쓸 값만
        types = pl.get("types", [])
        indoor = bool(INDOOR_TYPES & set(types))
        if indoor_only and not indoor:
            continue
        loc = pl.get("location", {})
        spots.append({"place_id": pl.get("id"), "name": (pl.get("displayName") or {}).get("text"),
                      "lat": loc.get("latitude"), "lng": loc.get("longitude"),
                      "types": types, "indoor": indoor, "address": pl.get("formattedAddress")})
    if not spots:
        return fail("NO_DATA", f"{area} 반경 {radius_km}km에 '{query}' 결과가 없습니다.")
    return ok({"area": area, "query": query, "spots": spots})

# ③-2 F3003 관광지 상세 — Place Details (영업시간은 Enterprise 등급: 코스에 넣을 후보만 부른다)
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
    day, err = _parse_date(visit_date, "visit_date")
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

# ③-3 F3004 장소 사이 도보 시간 — Route Matrix (WALK). 재계획 때 다시 부르지 않도록 모든 쌍을 한 번에 받는다.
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

# ③-4 F3004 주변 식당 — HotPepper
HOTPEPPER_URL = "http://webservice.recruit.co.jp/hotpepper/gourmet/v1/"
HOTPEPPER_KEY_NAME = "HOTPEPPER_API_KEY"
RANGE_CODE = {300: 1, 500: 2, 1000: 3, 2000: 4, 3000: 5}     # 반경(m) → HotPepper range 값

def search_restaurants(lat: float, lng: float, keyword: str | None = None, radius_m: int = 1000):
    if lat is None or lng is None:
        return fail("BAD_ARGUMENT", "lat, lng는 필수입니다. (search_spots가 준 좌표나 현재 위치를 넘긴다)")
    if radius_m not in RANGE_CODE:
        return fail("BAD_ARGUMENT", f"radius_m은 {list(RANGE_CODE)} 중 하나여야 합니다.")
    key = os.getenv(HOTPEPPER_KEY_NAME)
    if not key:
        return fail("INVALID_KEY", f"{HOTPEPPER_KEY_NAME}가 없습니다.")
    params = {"key": key, "lat": lat, "lng": lng, "range": RANGE_CODE[radius_m],
              "count": 20, "format": "json"}
    if keyword:
        params["keyword"] = keyword
    try:
        res = requests.get(HOTPEPPER_URL, params=params, timeout=10)
        res.raise_for_status()
        results = res.json().get("results", {})
    except (requests.RequestException, ValueError):   # 오류 원문에는 키가 든 주소가 섞인다
        return fail("UPSTREAM_ERROR", "HotPepper API를 부르지 못했습니다.")

    errors = results.get("error")                     # 오류여도 HTTP 200 — 본문으로 판단
    if errors:
        first = errors[0] if isinstance(errors, list) else errors
        code = int(first.get("code", 1000))
        if code == 2000:
            return fail("INVALID_KEY", "HotPepper 키가 틀렸습니다.")
        if code == 3000:
            return fail("BAD_ARGUMENT", "HotPepper 요청 파라미터가 잘못되었습니다.")
        return fail("UPSTREAM_ERROR", "HotPepper 서버 오류입니다.")

    shops = results.get("shop", [])
    if not shops:
        return fail("NO_DATA", "주변에 조건에 맞는 식당이 없습니다.")
    return ok({"shops": [{                            # 판단에 쓸 값만
        "id": s.get("id"), "name": s.get("name"), "genre": (s.get("genre") or {}).get("name"),
        "open_text": s.get("open") or None,           # 자유 형식 문자열 — 판단 단계에서 파싱
        "close_text": s.get("close") or None,
        "budget_text": (s.get("budget") or {}).get("average") or None,
        "address": s.get("address"), "lat": s.get("lat"), "lng": s.get("lng"),
        "url": (s.get("urls") or {}).get("pc"),
    } for s in shops], "total_available": results.get("results_available")})

# ③-5 날씨 — OpenWeatherMap 5일 · 3시간 예보
WEATHER_URL = "https://api.openweathermap.org/data/2.5/forecast"
WEATHER_KEY_NAME = "OPENWEATHER_API_KEY"

def get_weather(area: str, target_date: str):
    coord, err = _area(area)
    if err:
        return err
    day, err = _parse_date(target_date, "target_date")
    if err:
        return err
    today = datetime.now(JST).date()
    if not (today <= day <= today + timedelta(days=4)):
        return fail("NO_DATA", "무료 예보는 오늘부터 4일 뒤(일본 시각)까지만 조회할 수 있습니다.")
    key = os.getenv(WEATHER_KEY_NAME)
    if not key:
        return fail("INVALID_KEY", f"{WEATHER_KEY_NAME}가 없습니다.")
    try:
        res = requests.get(WEATHER_URL, params={"lat": coord[0], "lon": coord[1], "appid": key,
                                                "units": "metric", "lang": "kr"}, timeout=10)
    except requests.RequestException:              # 오류 원문에는 키가 든 주소가 섞인다
        return fail("UPSTREAM_ERROR", "날씨 API를 부르지 못했습니다.")
    if res.status_code == 401:                     # 새로 받은 키는 활성화까지 시간이 걸릴 수 있다
        return fail("INVALID_KEY", "OpenWeatherMap 키가 틀렸거나 아직 활성화되지 않았습니다.")
    if res.status_code == 429:
        return fail("RATE_LIMIT", "OpenWeatherMap 호출 한도를 넘었습니다.")
    if res.status_code != 200:
        return fail("UPSTREAM_ERROR", f"날씨 API 오류 (HTTP {res.status_code})")
    try:
        items = res.json().get("list", [])
    except ValueError:
        return fail("UPSTREAM_ERROR", "날씨 응답을 해석하지 못했습니다.")

    # 3시간 단위 예보 중 그날(일본 시각)에 해당하는 것만 모은다
    slots = [it for it in items
             if datetime.fromtimestamp(it.get("dt", 0), JST).date() == day]
    if not slots:
        return fail("NO_DATA", f"{day} 예보가 응답에 없습니다.")
    pops = [it.get("pop") for it in slots if isinstance(it.get("pop"), (int, float))]
    temps = [it["main"]["temp"] for it in slots if isinstance((it.get("main") or {}).get("temp"), (int, float))]
    return ok({"area": area, "date": day.isoformat(),
               "precip_prob_max": round(max(pops) * 100) if pops else None,   # 0~100 (%). 판단에는 slots 를 쓴다
               "temp_max": max(temps) if temps else None,
               "temp_min": min(temps) if temps else None,
               "slots": [{"time": datetime.fromtimestamp(it["dt"], JST).strftime("%H:%M"),
                          "pop": round(it["pop"] * 100) if isinstance(it.get("pop"), (int, float)) else None,
                          "desc": ((it.get("weather") or [{}])[0]).get("description")} for it in slots],
               "note": "그날 남은 시간대만 포함" if day == today else None})

# ③-6 엔 → 원 환율 — 한국은행 ECOS (예산 판단: 식당 가격대가 엔화로만 오므로 원화 상한과 비교할 때 쓴다)
# 통계표 731Y001 「주요국 통화의 대원화환율」, 항목 0000002 「원/일본엔(100엔)」, 일별(D)
ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/10/731Y001/D/{start}/{end}/0000002"
ECOS_KEY_NAME = "ECOS_API_KEY"

def get_jpy_rate(search_date: str | None = None):
    if search_date:
        requested, err = _parse_date(search_date, "search_date")
        if err:
            return err
    else:
        requested = datetime.now(JST).date()       # 기본값: 오늘
    if requested > datetime.now(JST).date():
        return fail("BAD_ARGUMENT", "미래 날짜의 환율은 조회할 수 없습니다. 날짜를 비우면 최신 환율을 씁니다.")
    key = os.getenv(ECOS_KEY_NAME)
    if not key:
        return fail("INVALID_KEY", f"{ECOS_KEY_NAME}가 없습니다.")

    # 주말 · 공휴일 · 아직 고시 전이면 그날 값이 없다 → 최근 10일을 한 번에 받아 가장 가까운 영업일 값을 쓴다
    url = ECOS_URL.format(key=key, start=(requested - timedelta(days=10)).strftime("%Y%m%d"),
                          end=requested.strftime("%Y%m%d"))
    try:
        res = requests.get(url, timeout=10)
        res.raise_for_status()
        body = res.json()
    except (requests.RequestException, ValueError):   # 오류 원문에는 키가 든 주소가 섞인다
        return fail("UPSTREAM_ERROR", "환율 API를 부르지 못했습니다.")

    if "RESULT" in body:                              # ECOS 는 오류도 HTTP 200 + RESULT.CODE 로 준다
        code = str(body["RESULT"].get("CODE", ""))
        if code == "INFO-200":
            return fail("NO_DATA", f"{requested} 기준 최근 10일 환율이 없습니다.")
        if code == "INFO-100":                        # 인증키 오류
            return fail("INVALID_KEY", "ECOS 인증키가 유효하지 않습니다.")
        if code.startswith("ERROR-3"):                # 요청 형식 오류 (예: ERROR-301 조회건수)
            return fail("BAD_ARGUMENT", f"ECOS 요청 형식이 잘못되었습니다. ({code})")
        if code == "ERROR-602":
            return fail("RATE_LIMIT", "ECOS 호출 한도를 넘었습니다.")
        return fail("UPSTREAM_ERROR", f"ECOS 오류입니다. ({code})")

    rows = [r for r in body.get("StatisticSearch", {}).get("row", []) if r.get("DATA_VALUE")]
    if not rows:
        return fail("NO_DATA", f"{requested} 기준 최근 10일 환율이 없습니다.")
    last = max(rows, key=lambda r: r["TIME"])          # 가장 최근 영업일
    used = datetime.strptime(last["TIME"], "%Y%m%d").date()
    rate = float(str(last["DATA_VALUE"]).replace(",", "")) / 100     # 100엔 기준 → 1엔 기준
    return ok({"krw_per_jpy": round(rate, 4),
               "requested_date": requested.isoformat(), "used_date": used.isoformat(),
               "estimated": used != requested,         # 요청일과 다르면 추정임을 밝힌다
               "note": None if used == requested else f"{requested} 환율이 없어 {used} 환율을 썼습니다.",
               "source": "한국은행 ECOS 731Y001 원/일본엔(100엔) 매매기준율"})

# ── ④ 등록: 이름으로 찾는 Tool 목록 ──────────────────────────
AREA_SCHEMA = {"type": "string", "enum": list(AREAS)}

TOOLS = {t.name: t for t in [
    Tool(name="search_spots",
         description="사용자가 일본의 한 지역에서 일정을 원하고 갈 곳을 정하지 않았을 때 부른다. "
                     "그 지역 반경 안(도보 범위)의 관광지 후보와 place_id를 준다. 비 예보가 있으면 indoor_only=true로 부른다.",
         parameters={"type": "object",
                     "properties": {
                         "area": AREA_SCHEMA,
                         "query": {"type": "string", "description": "예: 관광 명소, 사찰, 박물관, 쇼핑", "default": "관광 명소"},
                         "radius_km": {"type": "number", "minimum": 0.3, "maximum": 2.0, "default": 1.0},
                         "indoor_only": {"type": "boolean", "default": False}},
                     "required": ["area"]},
         func=search_spots),
    Tool(name="get_spot_detail",
         description="코스에 넣을 후보가 그날 몇 시에 여는지, 휴무인지 확인해야 할 때 부른다. "
                     "search_spots가 준 place_id와 방문 날짜를 넘긴다. 영업시간이 없으면 판단하지 않는다.",
         parameters={"type": "object",
                     "properties": {"place_id": {"type": "string"},
                                    "visit_date": {"type": "string", "format": "date"}},
                     "required": ["place_id", "visit_date"]},
         func=get_spot_detail),
    Tool(name="get_walking_times",
         description="코스에 넣을 장소들(2~10곳)의 방문 순서와 도착 시각을 계산하려고 장소 사이 도보 시간이 필요할 때 부른다. "
                     "모든 쌍을 한 번에 받으므로 순서를 바꿔 재계획할 때는 다시 부르지 않는다.",
         parameters={"type": "object",
                     "properties": {"place_ids": {"type": "array", "items": {"type": "string"},
                                                  "minItems": 2, "maxItems": 10}},
                     "required": ["place_ids"]},
         func=get_walking_times),
    Tool(name="search_restaurants",
         description="코스에 식사를 넣어야 할 때 그 주변 식당을 찾는다. search_spots가 준 lat, lng나 현재 위치를 넘긴다. "
                     "영업시간은 문자열로만 오므로 확인할 수 없으면 판단하지 않는다.",
         parameters={"type": "object",
                     "properties": {
                         "lat": {"type": "number"}, "lng": {"type": "number"},
                         "keyword": {"type": "string", "description": "일본어 키워드 권장 (예: 居酒屋, ラーメン)"},
                         "radius_m": {"type": "integer", "enum": list(RANGE_CODE), "default": 1000}},
                     "required": ["lat", "lng"]},
         func=search_restaurants),
    Tool(name="get_weather",
         description="코스 시간대의 비 소식이 판단에 필요할 때 부른다. 오늘부터 4일 뒤까지만 예보가 있다.",
         parameters={"type": "object",
                     "properties": {"area": AREA_SCHEMA,
                                    "target_date": {"type": "string", "format": "date"}},
                     "required": ["area", "target_date"]},
         func=get_weather),
    Tool(name="get_jpy_rate",
         description="사용자가 예산을 원화로 말했거나 엔화 가격을 원화로 비교해야 할 때 부른다.",
         parameters={"type": "object",
                     "properties": {"search_date": {"type": "string", "format": "date"}}},
         func=get_jpy_rate),
]}

def catalog():
    """Agent 에게 넘기는 것은 이름 · 설명 · 입력 규격뿐"""
    return [{"name": t.name, "description": t.description,
             "parameters": t.parameters} for t in TOOLS.values()]

if __name__ == "__main__":
    for c in catalog():                           # 등록한 목록 — Tool 정의서와 대조한다
        print("[Tool]", c["name"], "—", c["description"])

    def trial(tool_name, name, **args):
        r = TOOLS[tool_name].run(**args)
        shown = r["data"] if r["ok"] else f'{r["error"]["code"]} — {r["error"]["message"]}'
        print(f"  {r['ok']!s:<5} {name:<6} → {str(shown)[:160]}")
        return r

    def without_key(key_name, fn):                # 키 없음: 잠깐 비우고 부른다
        key = os.environ.pop(key_name, None)
        try:
            return fn()
        finally:
            if key is not None:
                os.environ[key_name] = key

    soon = (date.today() + timedelta(days=2)).isoformat()      # 예보 범위 안
    far = (date.today() + timedelta(days=30)).isoformat()      # 예보 범위 밖

    print("\n[search_spots]")
    r = trial("search_spots", "정상", area="난바")
    trial("search_spots", "빈 입력", area="")
    without_key(GOOGLE_KEY_NAME, lambda: trial("search_spots", "키 없음", area="난바"))
    trial("search_spots", "결과 없음", area="난바", query="zzzzzz없는장소", radius_km=0.3)

    print("[get_spot_detail]")
    ids = [x["place_id"] for x in r["data"]["spots"][:4]] if r["ok"] else []
    trial("get_spot_detail", "정상", place_id=ids[0] if ids else "ChIJ-dummy", visit_date=soon)
    trial("get_spot_detail", "빈 입력", place_id="", visit_date=soon)
    without_key(GOOGLE_KEY_NAME, lambda: trial("get_spot_detail", "키 없음", place_id="x", visit_date=soon))
    trial("get_spot_detail", "결과 없음", place_id="ChIJ_not_a_real_place_id", visit_date=soon)

    print("[get_walking_times]")
    trial("get_walking_times", "정상", place_ids=ids if len(ids) >= 2 else ["a", "b"])
    trial("get_walking_times", "빈 입력", place_ids=[])
    without_key(GOOGLE_KEY_NAME, lambda: trial("get_walking_times", "키 없음", place_ids=["a", "b"]))

    print("[search_restaurants]")
    lat, lng = AREAS["난바"]
    trial("search_restaurants", "정상", lat=lat, lng=lng, keyword="居酒屋")
    trial("search_restaurants", "빈 입력", lat=None, lng=None)
    without_key(HOTPEPPER_KEY_NAME, lambda: trial("search_restaurants", "키 없음", lat=lat, lng=lng))
    trial("search_restaurants", "결과 없음", lat=lat, lng=lng, keyword="zzzzzz없는가게", radius_m=300)

    print("[get_weather]")
    trial("get_weather", "정상", area="난바", target_date=soon)
    trial("get_weather", "빈 입력", area="", target_date=soon)
    without_key(WEATHER_KEY_NAME, lambda: trial("get_weather", "키 없음", area="난바", target_date=soon))
    trial("get_weather", "결과 없음", area="난바", target_date=far)

    print("[get_jpy_rate]")
    trial("get_jpy_rate", "정상")
    trial("get_jpy_rate", "빈 입력", search_date="2026/11/18")
    without_key(ECOS_KEY_NAME, lambda: trial("get_jpy_rate", "키 없음"))
    trial("get_jpy_rate", "결과 없음", search_date="1960-01-06")

    # 설계 확인용 (Tool 아님): 일본 대중교통 경로가 정말 안 나오는지 — 기획 검증 기록에 남긴다
    # 주의: 가까운 거리는 TRANSIT 으로 요청해도 '도보만' 경로가 온다. steps 의 이동 수단까지 봐야 한다.
    if len(ids) >= 2:
        body, err = _google("POST", ROUTES_URL, "routes.duration,routes.legs.steps.travelMode",
                            {"origin": {"placeId": ids[0]}, "destination": {"placeId": ids[1]},
                             "travelMode": "TRANSIT"})
        if err:
            print("  [확인] TRANSIT →", err["error"]["code"])
        elif not body.get("routes"):
            print("  [확인] TRANSIT → 경로 없음 (ZERO_RESULTS)")
        else:
            modes = {s.get("travelMode") for s in body["routes"][0]["legs"][0].get("steps", [])}
            print("  [확인] TRANSIT →", body["routes"][0]["duration"], "/ 단계 이동 수단:", modes,
                  "(도보만이면 실제 대중교통 경로가 아님)" if modes <= {"WALK"} else "")
