"""Tool 개별 호출 확인 (요구사항정의서 4.1) — 1일차 tools.py 의 시험을 옮긴 것

실행 (backend 폴더에서):
    python -m tests.check_tools              Tool 목록 + Tool 마다 정상 · 빈 입력 · 키 없음 · 결과 없음
    python -m tests.check_tools --transit    + 설계 확인: 일본 대중교통(TRANSIT) 경로가 나오는지

실제 외부 API 를 부른다 (Google 무료 한도 소모 주의).
"""
import os
import sys
from datetime import date, timedelta

from app import config
from app.tools import TOOLS, catalog
from app.tools.common import AREAS
from app.tools.places import _google

ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"     # 설계 확인(TRANSIT)용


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


def check_transit(ids):
    """설계 확인용 (Tool 아님): 일본 대중교통 경로가 정말 안 나오는지 — 기획 검증 기록에 남긴다
    주의: 가까운 거리는 TRANSIT 으로 요청해도 '도보만' 경로가 온다. steps 의 이동 수단까지 봐야 한다."""
    if len(ids) < 2:
        print("  [확인] TRANSIT → 장소가 2곳 미만이라 건너뜀")
        return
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


def main():
    for c in catalog():                           # 등록한 목록 — Tool 정의서와 대조한다
        print("[Tool]", c["name"], "—", c["description"])

    soon = (date.today() + timedelta(days=2)).isoformat()      # 예보 범위 안
    far = (date.today() + timedelta(days=30)).isoformat()      # 예보 범위 밖

    print("\n[search_spots]")
    r = trial("search_spots", "정상", area="난바")
    trial("search_spots", "빈 입력", area="")
    without_key(config.GOOGLE_KEY_NAME, lambda: trial("search_spots", "키 없음", area="난바"))
    trial("search_spots", "결과 없음", area="난바", query="zzzzzz없는장소", radius_km=0.3)

    print("[get_spot_detail]")
    ids = [x["place_id"] for x in r["data"]["spots"][:4]] if r["ok"] else []
    trial("get_spot_detail", "정상", place_id=ids[0] if ids else "ChIJ-dummy", visit_date=soon)
    trial("get_spot_detail", "빈 입력", place_id="", visit_date=soon)
    without_key(config.GOOGLE_KEY_NAME, lambda: trial("get_spot_detail", "키 없음", place_id="x", visit_date=soon))
    trial("get_spot_detail", "결과 없음", place_id="ChIJ_not_a_real_place_id", visit_date=soon)

    print("[get_walking_times]")
    trial("get_walking_times", "정상", place_ids=ids if len(ids) >= 2 else ["a", "b"])
    trial("get_walking_times", "빈 입력", place_ids=[])
    without_key(config.GOOGLE_KEY_NAME, lambda: trial("get_walking_times", "키 없음", place_ids=["a", "b"]))

    print("[search_restaurants]")
    lat, lng = AREAS["난바"]
    trial("search_restaurants", "정상", lat=lat, lng=lng, keyword="居酒屋")
    trial("search_restaurants", "빈 입력", lat=None, lng=None)
    without_key(config.HOTPEPPER_KEY_NAME, lambda: trial("search_restaurants", "키 없음", lat=lat, lng=lng))
    trial("search_restaurants", "결과 없음", lat=lat, lng=lng, keyword="zzzzzz없는가게", radius_m=300)

    print("[get_weather]")
    trial("get_weather", "정상", area="난바", target_date=soon)
    trial("get_weather", "빈 입력", area="", target_date=soon)
    without_key(config.WEATHER_KEY_NAME, lambda: trial("get_weather", "키 없음", area="난바", target_date=soon))
    trial("get_weather", "결과 없음", area="난바", target_date=far)

    print("[get_jpy_rate]")
    trial("get_jpy_rate", "정상")
    trial("get_jpy_rate", "빈 입력", search_date="2026/11/18")
    without_key(config.ECOS_KEY_NAME, lambda: trial("get_jpy_rate", "키 없음"))
    trial("get_jpy_rate", "결과 없음", search_date="1960-01-06")

    if "--transit" in sys.argv:
        check_transit(ids)


if __name__ == "__main__":
    main()
