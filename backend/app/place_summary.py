"""장소 한 줄 설명 — 화면의 경로 · 계획 상세에 이름 아래 보여 준다

지어내지 않는다: LLM 을 쓰지 않고, 이미 받은 값으로만 만든다.
- Google 장소: 유형(types) · 실내 · 야외 명소 · 평점 · 리뷰 수 → "사찰 · 야외 · 평점 4.6 (리뷰 10.2만)"
- HotPepper 가게: 가게가 직접 쓴 소개 문구(catch, 일본어). 없으면 장르 소개 문구(genre.catch)
저장하지 않는다(NF3007): 응답에만 싣고, 계획 상세는 볼 때 다시 조회한 값으로 만든다.
"""
from .agent.judge import open_air_kind
from .tools.places import is_indoor

# 먼저 맞는 유형을 이름표로 쓴다 (구체적인 것 → 넓은 것)
TYPE_LABELS = [
    ({"buddhist_temple"}, "사찰"), ({"shinto_shrine"}, "신사"), ({"hindu_temple", "church", "place_of_worship"}, "종교 시설"),
    ({"castle"}, "성"),
    ({"art_museum", "art_gallery"}, "미술관"), ({"history_museum", "museum"}, "박물관"),
    ({"observation_deck"}, "전망대"), ({"aquarium"}, "수족관"), ({"zoo"}, "동물원"),
    ({"amusement_park", "amusement_center"}, "놀이 시설"), ({"ferris_wheel"}, "관람차"),
    ({"garden", "botanical_garden"}, "정원"), ({"park", "city_park", "national_park", "plaza"}, "공원"),
    ({"market"}, "시장"), ({"shopping_mall"}, "쇼핑몰"), ({"department_store"}, "백화점"),
    ({"performing_arts_theater", "movie_theater"}, "공연 · 영화"),
    ({"cafe", "coffee_shop", "tea_house"}, "카페"), ({"dessert_shop", "bakery", "ice_cream_shop"}, "디저트"),
    ({"historical_landmark", "historical_place", "monument"}, "역사 명소"), ({"cultural_landmark"}, "문화 명소"),
    ({"tourist_information_center"}, "관광 안내소"),
    ({"tourist_attraction"}, "관광 명소"),
]


def _type_label(types) -> str | None:
    ts = set(types or [])
    for kinds, label in TYPE_LABELS:
        if ts & kinds:
            return label
    if any(t.endswith("_restaurant") for t in ts) or "restaurant" in ts:
        return "식당"
    return None


def _count(n: int) -> str:
    if n >= 10000:
        return f"{n / 10000:.1f}".rstrip("0").rstrip(".") + "만"
    return f"{n:,}"


def spot_summary(types=None, rating=None, reviews=None) -> str | None:
    """Google 장소 한 줄. 아는 값이 없으면 None (화면은 그 줄을 숨긴다)"""
    parts = []
    label = _type_label(types)
    if label:
        parts.append(label)
    if open_air_kind(types):
        parts.append("야외")
    elif types and is_indoor(types):
        parts.append("실내")
    if rating:
        parts.append(f"평점 {rating:.1f}" + (f" (리뷰 {_count(reviews)})" if reviews else ""))
    return " · ".join(parts) or None


def shop_summary(catch=None, genre_catch=None) -> str | None:
    """HotPepper 가게 한 줄 — 가게 소개 문구, 없으면 장르 소개 문구 (원문 그대로, 일본어)"""
    text = (catch or "").strip() or (genre_catch or "").strip()
    return text or None
