"""화면 원화 어림값용 환율 (화면설계서 16절 결정 10 · 16-1절 작업 A) — Agent Tool 아님

식당 예산 구간(엔) 옆에 원화 어림값을 보여 주려고, 식당이 있는 응답(대화 · 계획 상세 · 계획 지도)에 환율을 싣는다.
원화 계산(엔 구간 × krw_per_jpy)은 화면이 한다. 백엔드는 {krw_per_jpy, used_date, estimated} 만 내려 준다.
- ECOS 값은 하루 한 번 고시되므로 **날짜(일본 시각) 단위로 캐시**한다. 다만 그날 값이 아직 없어 앞 영업일 값을 쓴
  결과(estimated)는 고시 뒤 바로 바뀌도록 일반 Tool 캐시 시간(config.TOOL_CACHE_TTL_SEC)만 둔다. 실패는 담지 않는다
- 실패해도 응답 전체는 정상(NF3003): None 을 돌려주고 화면은 원화만 숨긴다. 오류 원문 · URL(키 포함)은 싣지 않는다(NF3002)
"""
import logging
import time
from datetime import datetime

from . import config
from .tools.common import JST
from .tools.exchange import get_jpy_rate

log = logging.getLogger(__name__)

_cache: dict = {"day": None, "value": None, "until": 0.0}


def clear_cache():
    _cache.update(day=None, value=None, until=0.0)


def view(data: dict | None) -> dict | None:
    """get_jpy_rate 의 data → 화면에 내려 줄 세 값"""
    if not data or data.get("krw_per_jpy") is None:
        return None
    return {"krw_per_jpy": data["krw_per_jpy"], "used_date": data.get("used_date"),
            "estimated": bool(data.get("estimated"))}


def remember(data: dict | None, day=None):
    """Agent 가 예산 판단에 쓰려고 이미 받은 값이면 그대로 캐시에 넣는다 (같은 요청에서 두 번 부르지 않게)"""
    v = view(data)
    if v is None:
        return
    day = day or datetime.now(JST).date()
    if data.get("requested_date") not in (None, day.isoformat()):     # 다른 날짜를 물은 결과는 넣지 않는다
        return
    _cache.update(day=day, value=v, until=_until(v))


def _until(v: dict) -> float:
    return float("inf") if not v["estimated"] else time.monotonic() + max(config.TOOL_CACHE_TTL_SEC, 0)


def display_rate() -> dict | None:
    """오늘(일본 시각) 기준 최신 환율. 못 받으면 None"""
    today = datetime.now(JST).date()
    if _cache["day"] == today and _cache["value"] and time.monotonic() < _cache["until"]:
        return _cache["value"]
    try:
        out = get_jpy_rate()
    except Exception as e:                           # 표시용 값이라 어떤 실패도 응답을 깨뜨리지 않는다 (NF3003)
        log.warning("환율 조회 실패: %s", type(e).__name__)
        return None
    if not out["ok"]:
        log.info("환율 조회 실패: %s", out["error"]["code"])     # 코드만 남긴다 (메시지 · URL 은 남기지 않음)
        return None
    v = view(out["data"])
    if v:
        _cache.update(day=today, value=v, until=_until(v))
    return v
