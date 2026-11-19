"""Tool 공통 약속 — 성공도 실패도 같은 모양, Tool 명함

지킬 약속
    · 성공도 실패도 ok() · fail() 로 돌려준다. 예외를 밖으로 던지지 않는다
    · 응답 원본을 통째로 넘기지 않는다. 판단에 쓸 값만 뽑는다
    · 비어 있는 값은 "" 나 0 으로 채우지 않는다 (None 으로 둔다)
    · 오류 메시지에 API 키나 키가 든 주소를 넣지 않는다 (NF3002)
"""
import copy
import json
import time
from dataclasses import dataclass
from typing import Callable

from .. import config


# ── 약속: 성공도 실패도 같은 모양 ────────────────────────────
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


# ── 응답 캐시: 같은 Tool · 같은 입력이면 메모리에서 돌려준다 ──────
# 개발 중 반복 호출로 Google 무료 한도를 쓰지 않으려는 것. 성공한 응답만 담는다
# (키 없음 · 일시 오류 같은 실패를 담아 두면 고친 뒤에도 같은 실패가 나온다).
# 이용 조건: HotPepper 는 캐시를 24시간 안에 갱신해야 한다 → 유효 시간은 config.TOOL_CACHE_TTL_SEC (기본 1시간).
_CACHE: dict[str, tuple[float, dict]] = {}
_cache_on = True


def set_cache(enabled: bool):
    """캐시 켜기 · 끄기. 끄면 담아 둔 것도 비운다 (Tool 개별 시험은 끄고 돌린다)."""
    global _cache_on
    _cache_on = enabled
    _CACHE.clear()


def clear_cache():
    _CACHE.clear()


def _cache_key(name, kwargs):
    return name + ":" + json.dumps(kwargs, sort_keys=True, ensure_ascii=False, default=str)


# ── Tool 명함: 이름 · 설명 · 입력 규격 · 함수 ────────────────
@dataclass
class Tool:
    name: str             # 이름표
    description: str      # 언제 쓰는지 (모델이 읽는다)
    parameters: dict      # 입력 규격 (JSON Schema)
    func: Callable        # 실제로 일하는 함수

    def run(self, **kwargs):
        use_cache = _cache_on and config.TOOL_CACHE_TTL_SEC > 0
        key = _cache_key(self.name, kwargs) if use_cache else None
        if use_cache and key in _CACHE:
            saved_at, result = _CACHE[key]
            if time.monotonic() - saved_at < config.TOOL_CACHE_TTL_SEC:
                return copy.deepcopy(result)       # 받은 쪽이 고쳐도 캐시는 그대로
            del _CACHE[key]
        try:
            result = self.func(**kwargs)
        except TypeError:
            return fail("BAD_ARGUMENT", "입력값이 규약과 다릅니다.")
        except Exception:
            return fail("UPSTREAM_ERROR", "Tool 실행 중 오류입니다.")
        if use_cache and result.get("ok"):
            _CACHE[key] = (time.monotonic(), copy.deepcopy(result))
        return result
