"""Tool 공통 약속 — 성공도 실패도 같은 모양, Tool 명함

지킬 약속
    · 성공도 실패도 ok() · fail() 로 돌려준다. 예외를 밖으로 던지지 않는다
    · 응답 원본을 통째로 넘기지 않는다. 판단에 쓸 값만 뽑는다
    · 비어 있는 값은 "" 나 0 으로 채우지 않는다 (None 으로 둔다)
    · 오류 메시지에 API 키나 키가 든 주소를 넣지 않는다 (NF3002)
"""
from dataclasses import dataclass
from typing import Callable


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


# ── Tool 명함: 이름 · 설명 · 입력 규격 · 함수 ────────────────
@dataclass
class Tool:
    name: str             # 이름표
    description: str      # 언제 쓰는지 (모델이 읽는다)
    parameters: dict      # 입력 규격 (JSON Schema)
    func: Callable        # 실제로 일하는 함수

    def run(self, **kwargs):
        try:
            return self.func(**kwargs)
        except TypeError:
            return fail("BAD_ARGUMENT", "입력값이 규약과 다릅니다.")
        except Exception:
            return fail("UPSTREAM_ERROR", "Tool 실행 중 오류입니다.")
