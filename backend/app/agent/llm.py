"""진짜 LLM (SSAFY GMS) — 예제 step4 처럼 가짜 자리에 같은 모양으로 끼운다

    llm_analyze(user, now, has_location) → dict      (Analysis 양식, with_structured_output)
    llm_answer(user, intent, facts)      → str       ('이 값만 사용' 프롬프트)
"""
from .. import config
from .prompts import ANALYZE, ANSWER, area_list
from .state import Analysis

WEEKDAYS = "월화수목금토일"


def memory_brief(memory) -> str:
    """모델에게 보여 줄 이전 맥락 — 조건과 코스 이름 · 시각만 (Tool 원본은 Memory 에 없다)"""
    if not memory:
        return "없음"
    cond = {k: v for k, v in (memory.get("conditions") or {}).items() if v not in (None, False, [], "")}
    course = [f"{s['name']} {s['arrive']}~{s['depart']}" for s in memory.get("course") or []]
    return f"조건 {cond} / 코스 {course or '없음'}"


def make_llm_fns():
    """(llm_analyze, llm_answer). GMS 키가 없으면 None — 호출하는 쪽이 설정 안내로 바꾼다."""
    llm = config.get_llm()
    if llm is None:
        return None
    analyzer = llm.with_structured_output(Analysis)

    def llm_analyze(user, now, has_location, memory=None):
        prompt = ANALYZE.format(now=now.strftime("%Y-%m-%d %H:%M"), weekday=WEEKDAYS[now.weekday()] + "요일",
                                areas=area_list(), has_location="있음" if has_location else "없음",
                                memory=memory_brief(memory), user=user)
        return analyzer.invoke(prompt).model_dump()

    def llm_answer(user, intent, facts):
        prompt = ANSWER.format(user=user, intent=intent, facts="\n".join(f"- {f}" for f in facts) or "(없음)")
        return llm.invoke(prompt).content

    return llm_analyze, llm_answer
