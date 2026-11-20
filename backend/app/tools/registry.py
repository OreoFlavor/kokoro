"""Tool 등록 — 이름으로 찾는 Tool 목록과, Agent 에게 넘기는 명세 (F3001)

새 Tool 을 추가할 때: 함수를 모듈에 만들고 → 아래 TOOLS 에 Tool(...) 한 줄을 더한다.
설명(description)에는 기능이 아니라 '언제 쓰는지'를 적는다. 모델은 이 문장만 보고 고른다.
"""
from .base import Tool
from .common import AREA_SCHEMA, COORD_SCHEMA
from .exchange import get_jpy_rate
from .hotpepper import GENRES, RANGE_CODE, search_restaurants
from .places import get_spot_detail, search_spots
from .routes import get_walking_times
from .weather import get_weather

TOOLS = {t.name: t for t in [
    Tool(name="search_spots",
         description="사용자가 일본의 한 지역(또는 현재 위치)에서 일정을 원하고 갈 곳을 정하지 않았을 때 부른다. "
                     "그 반경 안(도보 범위)의 관광지 후보와 place_id를 준다. 복귀 지점(예: 난바역)의 place_id를 얻을 때도 쓴다. "
                     "area 또는 lat·lng 중 하나를 넘긴다. 비 예보가 있으면 indoor_only=true로 부른다.",
         parameters={"type": "object",
                     "properties": {
                         "area": AREA_SCHEMA,
                         "lat": COORD_SCHEMA, "lng": COORD_SCHEMA,
                         "query": {"type": "string", "description": "예: 관광 명소, 사찰, 박물관, 쇼핑", "default": "관광 명소"},
                         "radius_km": {"type": "number", "minimum": 0.3, "maximum": 2.0, "default": 1.0},
                         "indoor_only": {"type": "boolean", "default": False},
                         "exclude_food": {"type": "boolean", "default": True,
                                          "description": "식당 · 장보기 가게를 후보에서 뺀다. 복귀 지점을 찾을 때는 false"}}},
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
         description="코스에 넣을 장소들의 방문 순서와 도착 시각을 계산하려고 지점 사이 도보 시간이 필요할 때 부른다. "
                     "현재 위치(origin)와 복귀 지점(return_point)을 함께 넘기면 출발 · 복귀 도보 시간도 받는다. "
                     "지점은 합쳐서 2~10곳. 모든 쌍을 한 번에 받으므로 순서를 바꿔 재계획할 때는 다시 부르지 않는다.",
         parameters={"type": "object",
                     "properties": {
                         "place_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
                         "origin": {"description": "현재 위치. 사용자 기기 좌표 {lat, lng} 또는 place_id",
                                    "anyOf": [{"type": "string"},
                                              {"type": "object", "properties": {"lat": {"type": "number"}, "lng": {"type": "number"}},
                                               "required": ["lat", "lng"]}]},
                         "return_point": {"description": "복귀 지점. place_id(예: search_spots로 찾은 역) 또는 {lat, lng}. 현재 위치와 같으면 생략",
                                          "anyOf": [{"type": "string"},
                                                    {"type": "object", "properties": {"lat": {"type": "number"}, "lng": {"type": "number"}},
                                                     "required": ["lat", "lng"]}]},
                         "extra_points": {"description": "place_id 가 없는 지점(예: HotPepper 식당)을 이름표와 좌표로. 코스에 식사를 넣을 때",
                                          "type": "array", "items": {"type": "object",
                                                                     "properties": {"label": {"type": "string"},
                                                                                    "lat": {"type": "number"}, "lng": {"type": "number"}},
                                                                     "required": ["label", "lat", "lng"]}}}},
         func=get_walking_times),
    Tool(name="search_restaurants",
         description="코스에 식사를 넣어야 할 때 그 주변 식당을 찾는다. search_spots가 준 lat, lng나 현재 위치를 넘긴다. "
                     "영업시간은 문자열로만 오므로 확인할 수 없으면 판단하지 않는다.",
         parameters={"type": "object",
                     "properties": {
                         "lat": {"type": "number"}, "lng": {"type": "number"},
                         "keyword": {"type": "string", "description": "일본어 키워드 권장 (예: 居酒屋, ラーメン)"},
                         "radius_m": {"type": "integer", "enum": list(RANGE_CODE), "default": 1000},
                         "genre": {"type": "string", "enum": list(GENRES),
                                   "description": "G014 = 카페 · 디저트. 카페 · 디저트 가게를 원할 때만"}},
                     "required": ["lat", "lng"]},
         func=search_restaurants),
    Tool(name="get_weather",
         description="코스 시간대의 비 소식이 판단에 필요할 때 부른다. area 또는 lat·lng 중 하나를 넘긴다. "
                     "오늘부터 4일 뒤까지만 예보가 있다.",
         parameters={"type": "object",
                     "properties": {"area": AREA_SCHEMA,
                                    "lat": COORD_SCHEMA, "lng": COORD_SCHEMA,
                                    "target_date": {"type": "string", "format": "date"}},
                     "required": ["target_date"]},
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
