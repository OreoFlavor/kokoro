"""가짜 응답 모드 — 키 · 네트워크 없이, 매번 같은 결과로 Tool 과 Agent 를 돌려 볼 때 쓴다

    python -m tests.check_tools --fake      처럼 --fake 를 붙이면 install() 이 불린다

예제 fake_kobis.py 와 같은 방식: requests.get · requests.request 를 가로채
진짜 API 응답의 '모양'만 흉내 낸 만든 데이터를 돌려준다.
실제 응답을 녹화해 두지 않는 이유: Google 은 장소 이름 · 주소의 장기 저장을, HotPepper 는
데이터의 복제 저장을 이용 조건으로 금지한다 (NF3007). 그래서 장소 · 가게는 모두 지어낸 것이다.

들어 있는 것 (모두 난바 근처)
    가짜 미술관 A   10:00~17:00, 월요일 휴무        (실내)
    가짜 시장 B     09:00~17:00                     (market → 실내로 봄)
    가짜 전망대 C   10:00~22:00
    가짜 공원 D     영업시간 없음 (야외 공원)         ← 시간 제약 없음으로 코스에 넣고 그 사실을 밝히는지 볼 때
    가짜 갤러리 F   영업시간 없음 (실내)             ← 판단하지 않고 제외되는지 볼 때
    가짜 간판 G     리뷰 11건                       ← 검색 순서가 앞이어도 뒤로 밀리는지 볼 때
    가짜 도매시장 H wholesaler                      ← 검색 단계에서 빠지는지 볼 때
    가짜 카페 I     카페 (10~19시)                  ← '카페' 검색에만 나옴. 종류를 더해 달라고 하면 코스에 들어가는지 볼 때
    가짜 난바역     복귀 지점 검색용 ("역"이 들어간 검색어)
    가짜 식당 시장  식당 유형 — 관광지 검색에서는 빠져야 함
    식당 3곳        그중 1곳은 영업시간 · 예산이 비어 있음
    도보 경로       Compute Routes — 지점을 직선으로 이은 폴리라인(진짜와 같은 인코딩), 거리는 직선 × 1.25
    날씨            18시 이후 강수확률 80%, 그 전 10%
    환율            평일만 값이 있음 (주말이면 직전 평일 값 → estimated)
과제 제출물의 실제 동작에는 쓰지 않는다. 시험 · 시연 재현용이다.
"""
import math
import os
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

import requests

from .. import config
from .base import clear_cache
from .common import JST

FAKE_KEY = "FAKE-KEY-123"
KEY_NAMES = [config.GOOGLE_KEY_NAME, config.HOTPEPPER_KEY_NAME, config.WEATHER_KEY_NAME, config.ECOS_KEY_NAME]

MUSEUM_ID, MARKET_ID, TOWER_ID, PARK_ID, STATION_ID = (
    "FAKE_MUSEUM_A", "FAKE_MARKET_B", "FAKE_TOWER_C", "FAKE_PARK_D", "FAKE_STATION_NAMBA")
FOOD_ID = "FAKE_FOOD_E"     # 이름에 '시장'이 든 식당 — 관광지 후보에서 빠져야 한다 (search_spots 의 식당 거르기)
GALLERY_ID = "FAKE_GALLERY_F"      # 영업시간 없는 실내 시설 — 야외 명소가 아니므로 판단하지 않고 제외
SIGN_ID = "FAKE_SIGN_G"            # 리뷰가 적은 관광지 — 검색 순서가 앞이어도 뒤로 밀려야 한다
WHOLESALE_ID = "FAKE_WHOLESALE_H"  # 도매시장 — 검색 단계에서 빠져야 한다
CAFE_ID = "FAKE_CAFE_I"            # 카페 — '카페' 검색에만 나온다 (사용자가 직접 원하면 식당 거르기를 끔)

# place_id → (이름, 좌표, 유형, 영업시간(open, close) 또는 None, 휴무 요일(Google: 0=일요일))
SPOTS = {
    # 검색 결과 맨 앞 — 리뷰가 적어 뒤로 밀리는지 본다
    SIGN_ID: ("가짜 간판 G", (34.6661, 135.5008), ["tourist_attraction"], ((10, 0), (20, 0)), set()),
    MUSEUM_ID: ("가짜 미술관 A", (34.6680, 135.5030), ["museum", "tourist_attraction"], ((10, 0), (17, 0)), {1}),
    MARKET_ID: ("가짜 시장 B", (34.6655, 135.5065), ["market", "tourist_attraction"], ((9, 0), (17, 0)), set()),
    TOWER_ID: ("가짜 전망대 C", (34.6700, 135.4990), ["tourist_attraction"], ((10, 0), (22, 0)), set()),
    PARK_ID: ("가짜 공원 D", (34.6630, 135.4980), ["park"], None, set()),
    STATION_ID: ("가짜 난바역", (34.6659, 135.5013), ["train_station", "transit_station"], ((0, 0), None), set()),
    FOOD_ID: ("가짜 식당 시장", (34.6664, 135.5020), ["korean_restaurant", "restaurant", "food"], ((11, 0), (22, 0)), set()),
    GALLERY_ID: ("가짜 갤러리 F", (34.6672, 135.5035), ["art_gallery"], None, set()),
    WHOLESALE_ID: ("가짜 도매시장 H", (34.6668, 135.5040), ["wholesaler", "market"], ((5, 0), (14, 0)), set()),
    CAFE_ID: ("가짜 카페 I", (34.6666, 135.5025), ["cafe", "food"], ((10, 0), (19, 0)), set()),
}

# place_id → (평점, 리뷰 수). 없으면 '모름' (뒤로 밀림). 가짜 간판 G 는 리뷰가 적어 뒤로 밀려야 한다
RATINGS = {MUSEUM_ID: (4.3, 1200), MARKET_ID: (4.1, 850), TOWER_ID: (4.4, 3100), PARK_ID: (4.0, 640),
           STATION_ID: (3.9, 9000), FOOD_ID: (4.3, 363), GALLERY_ID: (4.2, 300), SIGN_ID: (4.6, 11),
           WHOLESALE_ID: (4.0, 3385), CAFE_ID: (4.5, 900)}

SHOPS = [
    {"id": "J_FAKE_001", "name": "가짜 이자카야 가", "genre": {"code": "G001", "name": "居酒屋"}, "catch": "(가짜) 難波駅すぐ 名物串カツ",
     "lat": 34.6662, "lng": 135.5022,
     "open": "月～日: 17:00～翌0:00", "close": "無休",
     "budget": {"code": "B003", "name": "3001～4000円", "average": "3500円"}},
    {"id": "J_FAKE_002", "name": "가짜 라멘 나", "genre": {"code": "G013", "name": "ラーメン", "catch": "(가짜) 濃厚スープの一杯"}, "catch": "",
     "lat": 34.6670, "lng": 135.5000,
     "open": "11:00～21:00", "close": "水",
     "budget": {"code": "B001", "name": "1001～1500円", "average": "1000円"}},
    {"id": "J_FAKE_003", "name": "가짜 카페 다", "genre": {"code": "G014", "name": "カフェ・スイーツ"}, "lat": 34.6650, "lng": 135.5040,
     "open": "", "close": "", "budget": {}},
]


class _Response:
    def __init__(self, body, code=200):
        self.body, self.status_code = body, code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error (fake)")

    def json(self):
        return self.body


def _meters(a, b):
    """두 좌표 사이 직선 거리(m)"""
    r = 6371000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ── Google (requests.request) ───────────────────────────────
def _periods(hours, closed_days):
    if hours is None:
        return None
    (oh, om), close = hours
    if close is None:                                   # 24시간 영업: close 없음
        return [{"open": {"day": 0, "hour": 0, "minute": 0}}]
    ch, cm = close
    return [{"open": {"day": d, "hour": oh, "minute": om}, "close": {"day": d, "hour": ch, "minute": cm}}
            for d in range(7) if d not in closed_days]


def _place(pid):
    name, (lat, lng), types, _, _ = SPOTS[pid]
    rating, count = RATINGS.get(pid, (None, None))
    out = {"id": pid, "displayName": {"text": name}, "location": {"latitude": lat, "longitude": lng},
           "types": types, "formattedAddress": f"(가짜 주소) 오사카 난바 {pid}"}
    if rating is not None:
        out["rating"], out["userRatingCount"] = rating, count
    return out


def _waypoint_coord(wp):
    w = wp.get("waypoint", {})
    if "placeId" in w:
        spot = SPOTS.get(w["placeId"])
        return spot[1] if spot else None
    ll = w.get("location", {}).get("latLng", {})
    return (ll.get("latitude"), ll.get("longitude"))


def encode_polyline(coords):
    """Google 인코딩 폴리라인 (지도 화면이 decodePath 로 풀 수 있는 형식)"""
    out, prev = [], (0, 0)
    for lat, lng in coords:
        cur = (round(lat * 1e5), round(lng * 1e5))
        for v in (cur[0] - prev[0], cur[1] - prev[1]):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1f)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        prev = cur
    return "".join(out)


def fake_request(method, url, headers=None, json=None, timeout=None, **_):
    if (headers or {}).get("X-Goog-Api-Key") != FAKE_KEY:
        return _Response({"error": {"message": "API key not valid. Please pass a valid API key."}}, 400)
    body = json or {}
    if url.endswith("places:searchText"):
        query = body.get("textQuery", "")
        rect = body.get("locationRestriction", {}).get("rectangle", {})
        low, high = rect.get("low", {}), rect.get("high", {})
        want_station = "역" in query
        want_cafe = "카페" in query
        places = []
        for pid, (_, (lat, lng), types, _, _) in SPOTS.items():
            if "zzzz" in query or (pid == STATION_ID) != want_station:
                continue
            if ("cafe" in types) != want_cafe:              # 카페는 '카페' 검색에만, '카페' 검색엔 카페만
                continue
            if low and not (low["latitude"] <= lat <= high["latitude"] and low["longitude"] <= lng <= high["longitude"]):
                continue
            places.append(_place(pid))
        return _Response({"places": places} if places else {})
    if "/places/" in url:                               # Place Details
        pid = urlparse(url).path.rsplit("/", 1)[-1]
        if pid not in SPOTS:
            return _Response({"error": {"message": f"Not a valid Place ID: {pid}"}}, 400)
        out = _place(pid)
        out["rating"] = 4.0
        periods = _periods(SPOTS[pid][3], SPOTS[pid][4])
        if periods is not None:
            out["regularOpeningHours"] = {"periods": periods, "weekdayDescriptions": ["(가짜 영업시간)"]}
        return _Response(out)
    if url.endswith("computeRouteMatrix"):
        origins = body.get("origins", [])
        rows = []
        for i, o in enumerate(origins):
            for j, d in enumerate(body.get("destinations", [])):
                a, b = _waypoint_coord(o), _waypoint_coord(d)
                if a is None or b is None:
                    rows.append({"originIndex": i, "destinationIndex": j, "condition": "ROUTE_NOT_FOUND"})
                    continue
                dist = round(_meters(a, b) * 1.25)      # 직선보다 25% 돌아간다고 본다
                rows.append({"originIndex": i, "destinationIndex": j, "condition": "ROUTE_EXISTS",
                             "distanceMeters": dist, "duration": f"{round(dist / 80 * 60)}s"})   # 분당 80m
        return _Response(rows)
    if url.endswith("computeRoutes"):                    # 지도 화면용 도보 경로
        wps = [body.get("origin", {})] + body.get("intermediates", []) + [body.get("destination", {})]
        coords = [_waypoint_coord({"waypoint": w}) for w in wps]
        if any(c is None for c in coords):
            return _Response({})                         # 진짜도 경로가 없으면 빈 응답
        legs = []
        for a, b in zip(coords, coords[1:]):
            dist = round(_meters(a, b) * 1.25)
            legs.append({"distanceMeters": dist, "duration": f"{round(dist / 80 * 60)}s"})
        return _Response({"routes": [{"legs": legs, "polyline": {"encodedPolyline": encode_polyline(coords)}}]})
    return _Response({"error": {"message": "unknown fake url"}}, 404)


# ── HotPepper · OpenWeatherMap · ECOS (requests.get) ─────────
RANGE_M = {1: 300, 2: 500, 3: 1000, 4: 2000, 5: 3000}


def _hotpepper(params):
    if params.get("key") != FAKE_KEY:
        return _Response({"results": {"error": [{"code": 2000, "message": "invalid key"}]}})
    if params.get("id"):                                 # 가게 ID 로 다시 조회 (계획 상세의 이름 표시)
        ids = set(str(params["id"]).split(","))
        shops = [{**s, "address": f"(가짜 주소) 오사카 난바 {s['id']}",
                  "urls": {"pc": f"https://example.com/fake-hotpepper/{s['id']}"}} for s in SHOPS if s["id"] in ids]
        return _Response({"results": {"results_available": len(shops), "shop": shops}})
    genre_name = {"G014": "カフェ・スイーツ"}.get(params.get("genre"))
    here = (float(params["lat"]), float(params["lng"]))
    limit = RANGE_M.get(int(params.get("range", 3)), 1000)
    kw = params.get("keyword") or ""
    shops = []
    for s in SHOPS:
        if _meters(here, (s["lat"], s["lng"])) > limit:
            continue
        if kw and kw not in s["name"] + s["genre"]["name"]:
            continue
        if genre_name and s["genre"]["name"] != genre_name:
            continue
        shops.append({**s, "address": f"(가짜 주소) 오사카 난바 {s['id']}",
                      "urls": {"pc": f"https://example.com/fake-hotpepper/{s['id']}"}})
    return _Response({"results": {"results_available": len(shops), "shop": shops}})


def _weather(params):
    if params.get("appid") != FAKE_KEY:
        return _Response({"cod": 401, "message": "Invalid API key"}, 401)
    now = datetime.now(JST)
    start = now.replace(hour=now.hour - now.hour % 3, minute=0, second=0, microsecond=0)
    items = []
    for k in range(40):                                 # 5일 × 3시간
        t = start + timedelta(hours=3 * k)
        rain = t.hour >= 18
        items.append({"dt": int(t.timestamp()), "pop": 0.8 if rain else 0.1,
                      "main": {"temp": 12.0 if not rain else 9.0},
                      "weather": [{"description": "비" if rain else "맑음"}]})
    return _Response({"list": items})


def _ecos(url):
    parts = urlparse(url).path.split("/")
    i = parts.index("StatisticSearch")
    # .../StatisticSearch/{key}/json/kr/1/10/731Y001/D/{start}/{end}/0000002
    key, start, end = parts[i + 1], parts[i + 8], parts[i + 9]
    if key != FAKE_KEY:
        return _Response({"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}})
    d0, d1 = datetime.strptime(start, "%Y%m%d").date(), datetime.strptime(end, "%Y%m%d").date()
    if d1 < date(1990, 1, 1):
        return _Response({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}})
    rows, d = [], d0
    while d <= d1:
        if d.weekday() < 5:                             # 평일만 고시
            rows.append({"TIME": d.strftime("%Y%m%d"), "DATA_VALUE": "835.23"})
        d += timedelta(days=1)
    return _Response({"StatisticSearch": {"row": rows}})


def fake_get(url, params=None, timeout=None, **_):
    params = params or {}
    if "hotpepper" in url:
        return _hotpepper(params)
    if "openweathermap" in url:
        return _weather(params)
    if "ecos.bok.or.kr" in url:
        return _ecos(url)
    return _Response({}, 404)


# ── 켜기 ────────────────────────────────────────────────────
def install():
    """가짜 응답 모드 켜기 — 외부 API 키를 연습용 키로 바꾸고 requests 를 가로챈다. LLM(GMS) 키는 건드리지 않는다.
    시험 스크립트 한 번 동안만 쓰므로 되돌리는 함수는 두지 않는다 (프로세스가 끝나면 원래대로)."""
    for n in KEY_NAMES:
        os.environ[n] = FAKE_KEY
    requests.get, requests.request = fake_get, fake_request
    clear_cache()
