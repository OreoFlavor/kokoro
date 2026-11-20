"""가짜 LLM (예제 step3 의 fake_plan · fake_answer 와 같은 역할) — GMS 없이 그래프를 시험한다

문장을 이해하지 않고 정해 둔 표현만 정규식으로 골라낸다. 시험 문장에만 맞춘 대역이다.
진짜 모델은 llm.py 에서 같은 모양(llm_analyze · llm_answer)으로 끼운다.
"""
import re

from ..tools.common import AREAS

_KOR_NUM = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5}


def _num(s):
    return int(s) if s.isdigit() else _KOR_NUM.get(s)


def fake_analyze(user: str, now, has_location: bool, memory=None) -> dict:
    text = user.strip()
    out = {"intent": "course", "intent_reason": "코스 요청으로 봄 (가짜 분석)", "area": None,
           "use_location": False, "return_place": None, "return_time": None, "duration_min": None,
           "count_min": None, "count_max": None, "count_exact": False, "kinds": [], "indoor_only": False,
           "include_meal": False, "meal_keyword": None, "budget_krw": None, "budget_jpy": None,
           "follow_up": False, "extend_min": None, "kinds_mode": "only"}
    out["follow_up"] = bool(memory) and bool(re.search(r"같은 조건|그대로|대신|바꿔|더 있을|만\s", text))
    if m := re.search(r"(\d+)\s*분\s*더", text):
        out["extend_min"] = int(m.group(1))
    if re.search(r"안녕|고마워|감사", text):
        return {**out, "intent": "chitchat", "intent_reason": "인사 · 감사 표현 (가짜 분석)"}
    if re.search(r"어떻게 써|사용법|뭘 할 수", text):
        return {**out, "intent": "help", "intent_reason": "사용법 질문 (가짜 분석)"}
    if "환율" in text:
        return {**out, "intent": "rate", "intent_reason": "환율 질문 (가짜 분석)"}

    out["area"] = next((a for a in AREAS if a in text and not text.split(a, 1)[1].startswith("역")), None)
    out["use_location"] = bool(re.search(r"지금 위치|현재 위치|근처", text))
    if m := re.search(r"(\S+역)", text):
        out["return_place"] = m.group(1)
    if m := re.search(r"(\d{1,2})시(?:\s*(\d{1,2})분)?\s*(까지|로)", text):
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        out["return_time"] = f"{h:02d}:{mi:02d}"
    if m := re.search(r"(\d+)\s*시간", text):
        out["duration_min"] = int(m.group(1)) * 60
    if m := re.search(r"(\d+)\s*분\s*남", text):
        out["duration_min"] = int(m.group(1))
    if m := re.search(r"(\d)\s*~\s*(\d)\s*곳", text):
        out["count_min"], out["count_max"] = int(m.group(1)), int(m.group(2))
    elif m := re.search(r"(한|두|세|네|다섯|\d)\s*곳", text):
        n = _num(m.group(1))
        out["count_min"] = out["count_max"] = n
        out["count_exact"] = True
    out["indoor_only"] = bool(re.search(r"실내", text))
    out["kinds"] = [k for k in ("공원", "카페", "소품샵", "쇼핑", "박물관", "시장", "전망대", "사찰", "신사") if k in text]
    out["kinds_mode"] = "add" if re.search(r"도\s|중간에|들르|들러|끼워|추가", text) else "only"
    out["include_meal"] = bool(re.search(r"저녁|점심|식사|밥", text))
    if m := re.search(r"(\d+)\s*만\s*원", text):
        out["budget_krw"] = int(m.group(1)) * 10000
    return out


def fake_answer(user: str, intent: str, facts: list) -> str:
    """판단 결과를 그대로 줄 단위로 돌려준다 (숫자를 만들지 않는다)"""
    return "\n".join(facts) if facts else "(Tool 없이 답함)"
