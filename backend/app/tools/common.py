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


COORD_SCHEMA = {"type": "number", "description": "사용자 기기가 준 현재 위치 좌표만 넘긴다. 지어내지 않는다."}


def check_coord(lat, lng):
    """좌표 → (좌표, 실패). 둘 다 있어야 하고 범위 안이어야 한다."""
    if lat is None or lng is None:
        return None, fail("BAD_ARGUMENT", "lat, lng는 함께 넘겨야 합니다.")
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return None, fail("BAD_ARGUMENT", "lat, lng는 숫자여야 합니다.")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None, fail("BAD_ARGUMENT", "lat, lng 범위가 잘못되었습니다.")
    return (lat, lng), None


def resolve_center(area=None, lat=None, lng=None):
    """검색 중심 정하기 → (좌표, 기준, 실패). 좌표가 있으면 좌표가 우선, 없으면 지역 표의 중심 좌표.
    기준(by)은 "coords" 또는 "area" — 지역 이름을 중심 좌표로 바꾼 것이면 결과에 밝힌다 (F3002)."""
    if lat is not None or lng is not None:
        coord, err = check_coord(lat, lng)
        return coord, "coords", err
    coord, err = area_coord(area)
    return coord, "area", err


def basis_note(area, coord, by):
    """요청(지역 이름)과 실제 조회 기준(중심 좌표)이 다를 때 밝히는 문구. 좌표로 조회했으면 None."""
    if by != "area":
        return None
    return f"'{area}'는 미리 정한 중심 좌표({coord[0]:.4f}, {coord[1]:.4f})를 기준으로 조회했습니다."


def parse_date(s, name):
    """YYYY-MM-DD → (date, 실패)"""
    try:
        return date.fromisoformat(s), None
    except (TypeError, ValueError):
        return None, fail("BAD_ARGUMENT", f"{name}는 YYYY-MM-DD 형식이어야 합니다.")
