"""HotPepper グルメ — 주변 식당 (F3004 보조 정보 검색)

후보(Google Places)와 출처가 다르다. 사용자 확인용 이름 · 주소 · 링크를 돌려준다.
이용 조건: 크레딧 표시 필수, 캐시 24시간 안에 갱신, 제3자 DB 복제 금지.
"""
import requests

from .. import config
from .base import fail, ok

HOTPEPPER_URL = "http://webservice.recruit.co.jp/hotpepper/gourmet/v1/"
RANGE_CODE = {300: 1, 500: 2, 1000: 3, 2000: 4, 3000: 5}     # 반경(m) → HotPepper range 값


GENRES = {"G014": "カフェ・スイーツ"}       # 지금 쓰는 장르 코드 (장르 마스터 API 로 11-19 확인. 전체 17개)


def search_restaurants(lat: float, lng: float, keyword: str | None = None, radius_m: int = 1000,
                       genre: str | None = None):
    if lat is None or lng is None:
        return fail("BAD_ARGUMENT", "lat, lng는 필수입니다. (search_spots가 준 좌표나 현재 위치를 넘긴다)")
    if genre is not None and genre not in GENRES:
        return fail("BAD_ARGUMENT", f"genre는 {list(GENRES)} 중 하나여야 합니다.")
    if radius_m not in RANGE_CODE:
        return fail("BAD_ARGUMENT", f"radius_m은 {list(RANGE_CODE)} 중 하나여야 합니다.")
    key = config.get_key(config.HOTPEPPER_KEY_NAME)
    if not key:
        return fail("INVALID_KEY", f"{config.HOTPEPPER_KEY_NAME}가 없습니다.")
    params = {"key": key, "lat": lat, "lng": lng, "range": RANGE_CODE[radius_m],
              "count": 20, "format": "json"}
    if keyword:
        params["keyword"] = keyword
    if genre:
        params["genre"] = genre
    try:
        res = requests.get(HOTPEPPER_URL, params=params, timeout=config.TOOL_TIMEOUT_SEC)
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
        # 장르 코드 — 화면이 한국어 장르 이름표(frontend/js/labels.js GENRE_KO)를 찾는 열쇠. 원문 genre 는 그대로 둔다 (결정 11)
        "genre_code": (s.get("genre") or {}).get("code") or None,
        # 가게 소개 문구(일본어 원문) — 화면 한 줄 설명용. 판단에는 쓰지 않는다
        "catch": s.get("catch") or (s.get("genre") or {}).get("catch") or None,
        "open_text": s.get("open") or None,           # 자유 형식 문자열 — 판단 단계에서 파싱
        "close_text": s.get("close") or None,
        # 예산 판단은 정해진 17단계 구간(code · name, 예: B002 "2001～3000円")으로 한다.
        # average 는 "ランチ…/ディナー…" 같은 자유 형식이라 화면 표시용으로만 쓴다.
        "budget_code": (s.get("budget") or {}).get("code") or None,
        "budget_name": (s.get("budget") or {}).get("name") or None,
        "budget_text": (s.get("budget") or {}).get("average") or None,
        "address": s.get("address"), "lat": s.get("lat"), "lng": s.get("lng"),
        "url": (s.get("urls") or {}).get("pc"),
    } for s in shops], "total_available": results.get("results_available")})


# ── 계획 상세 · 지도 표시용 가게 정보 다시 조회 (Agent Tool 아님) ──
# 이용 조건: 가게 정보는 복제 저장 금지 → 계획에는 가게 id 만 두고, 보여 줄 때 다시 받는다. (한 번에 최대 20개)
def get_shop_names(shop_ids: list[str]):
    ids = [i for i in dict.fromkeys(shop_ids or []) if i][:20]
    if not ids:
        return ok({"names": {}})
    key = config.get_key(config.HOTPEPPER_KEY_NAME)
    if not key:
        return fail("INVALID_KEY", f"{config.HOTPEPPER_KEY_NAME}가 없습니다.")
    try:
        res = requests.get(HOTPEPPER_URL, params={"key": key, "id": ",".join(ids), "count": len(ids), "format": "json"},
                           timeout=config.TOOL_TIMEOUT_SEC)
        res.raise_for_status()
        results = res.json().get("results", {})
    except (requests.RequestException, ValueError):
        return fail("UPSTREAM_ERROR", "HotPepper API를 부르지 못했습니다.")
    if results.get("error"):
        return fail("UPSTREAM_ERROR", "HotPepper에서 가게 이름을 받지 못했습니다.")
    shops = results.get("shop", [])
    return ok({"names": {s.get("id"): s.get("name") for s in shops},
               # 한 줄 설명용 소개 문구 (같은 호출에 들어 있다 — 추가 호출 없음)
               "catches": {s.get("id"): s.get("catch") or (s.get("genre") or {}).get("catch") or None for s in shops},
               # 계획 상세 · 지도 화면용 (같은 호출) — 저장하지 않는다.
               # 장르(원문 이름 · 코드)와 예산 구간은 화면의 장르 표시 · 원화 어림값용 (화면설계서 16절 결정 12)
               "shops": {s.get("id"): _shop_view(s) for s in shops}})


def _shop_view(s: dict) -> dict:
    genre, budget = s.get("genre") or {}, s.get("budget") or {}
    return {"name": s.get("name"), "lat": _num(s.get("lat")), "lng": _num(s.get("lng")),
            "url": (s.get("urls") or {}).get("pc"),
            "genre": genre.get("name") or None, "genre_code": genre.get("code") or None,
            "budget_code": budget.get("code") or None, "budget_name": budget.get("name") or None}


def _num(v):
    """HotPepper 좌표는 숫자 또는 문자열로 온다"""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
