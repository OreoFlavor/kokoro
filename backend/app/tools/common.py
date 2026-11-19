"""여러 Tool 이 같이 쓰는 도우미 — 일본 시각, 지원 지역, 날짜 해석"""
from datetime import date, timedelta, timezone

from .base import fail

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

AREA_SCHEMA = {"type": "string", "enum": list(AREAS)}


def area_coord(area):
    """지역 이름 → (좌표, 실패). 표에 없는 지역은 실패."""
    if not area:
        return None, fail("BAD_ARGUMENT", "area는 필수입니다.")
    if area not in AREAS:
        return None, fail("BAD_ARGUMENT", f"지원하지 않는 지역입니다. 가능한 값: {', '.join(AREAS)}")
    return AREAS[area], None


def parse_date(s, name):
    """YYYY-MM-DD → (date, 실패)"""
    try:
        return date.fromisoformat(s), None
    except (TypeError, ValueError):
        return None, fail("BAD_ARGUMENT", f"{name}는 YYYY-MM-DD 형식이어야 합니다.")
