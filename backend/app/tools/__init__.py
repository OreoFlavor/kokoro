"""외부 API Tool 묶음 — 자세한 명세는 docs/Tool정의서.md

    search_spots        F3002  Google Places Text Search   — 지역 반경 안 관광지 후보      (places.py)
    get_spot_detail     F3003  Google Place Details        — 그날 영업시간 · 휴무          (places.py)
    search_restaurants  F3004  HotPepper グルメ            — 주변 식당 이름 · 주소 · 링크  (hotpepper.py)
    get_walking_times   F3008  Google Route Matrix (WALK)  — 장소 사이 도보 시간           (routes.py)
    get_weather         F3008  OpenWeatherMap              — 3시간 단위 강수확률           (weather.py)
    get_jpy_rate        F3008  한국은행 ECOS               — 엔 → 원 환율                  (exchange.py)
"""
from .base import Tool, fail, ok
from .registry import TOOLS, catalog

__all__ = ["TOOLS", "Tool", "catalog", "fail", "ok"]
