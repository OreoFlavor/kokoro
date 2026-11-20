"""LangGraph State — 노드끼리 주고받는 쪽지 (예제 step3 의 State 를 이 도메인에 맞게 늘린 것)

노드는 바꾼 칸만 dict 로 돌려준다.
"""
from typing import Literal, TypedDict

from pydantic import BaseModel, Field


class State(TypedDict, total=False):
    # 입력
    session_id: str
    user: str                  # 사용자 요청 문장
    now: str                   # 기준 시각 (ISO, 일본 시각). 시험 · 시연에서는 덮어쓴다
    location: dict | None      # 사용자 기기 좌표 {"lat", "lng"} ("현재 위치 사용")
    memory: dict | None        # 같은 세션의 이전 요약 (F3010). respond 가 새 요약으로 바꿔 돌려준다

    # 후속 요청 (F3010)
    follow_up: bool            # 이전 조건을 이어받았는가
    changed: list              # 이번 요청에서 바뀐 조건 이름
    user_conditions: dict      # 사용자가 말한 조건 (재계획이 바꾼 반경 · 실내는 빼고 Memory 에 남긴다)
    resume: dict | None        # "여기 30분 더" — {"stop", "start_min", "extend_min", "remaining"}
    avoid: list                # "다른 곳 추천해 줘" — 이 세션에서 이미 추천한 place_id (후보에서 뺀다)

    # analyze (F3005)
    intent: str                # course · rate · chitchat · help
    intent_reason: str
    conditions: dict           # 기준 · 선호 · 제약 조건 (말하지 않은 값은 None)
    missing: list              # 되물어야 할 조건 ["location", "time"]
    notes: list                # 답변에 밝힐 안내 (추정 · 기준 변경 · 날씨 미확인 등)

    # plan (F3006 · F3009)
    plan_steps: list           # 이번에 실행할 단계 이름 (이후 단계에서 참조)
    strategy: str | None       # 재계획 전략 (replace · reduce · indoor · radius)
    replan_count: int
    replan_reasons: list
    stop_reason: str | None    # limit · no_strategy · fatal · recursion

    # execute (F3007)
    origin: dict               # 출발 지점 {"label", "lat"/"lng" 또는 place_id, "name"}
    return_point: dict         # 복귀 지점 (같은 모양)
    candidates: list           # 후보 장소 (판단 순서대로)
    replaced: list             # 재계획으로 뺀 장소 {"place_id", "name", "reason"}
    details: dict              # place_id → get_spot_detail data (실패면 None)
    walks: dict                # "from|to" → 도보 분
    slots: list                # 그날 3시간 구간 강수확률
    shops_raw: list            # search_restaurants data.shops
    rate: dict | None          # get_jpy_rate data
    cache: dict                # Tool+인자 → 결과 (재계획 때 다시 부르지 않는다)
    tool_log: list             # Tool 호출 이력 {"tool", "args", "ok", "code", "cached"}
    tool_errors: list          # 실패한 Tool 과 사유
    evidence: list             # 답변에 붙일 근거 Tool 결과 요약
    fatal: dict | None         # 다시 해도 같은 실패 (INVALID_KEY · RATE_LIMIT) → 재계획하지 않고 안내

    # judge (F3008)
    judged: dict
    feasible: bool
    shops: list                # 식당 판단 결과 (보조 정보)

    # respond (F3011)
    facts: list                # 응답 모델에게 넘기는 '이 값만 사용' 목록
    answer: str


class Analysis(BaseModel):
    """analyze 노드에서 모델이 채우는 양식 (예제 step4 의 Plan 과 같은 방식). description 이 곧 지시문."""
    intent: str = Field(description="course · rate · chitchat · help 중 하나. "
                                    "course = 지금부터 갈 곳 · 코스 · 근처 장소를 추천해 달라고 '요청'함 "
                                    "(예: '근처 추천해줘', '2시간 동안 어디 갈까'). 위치 · 시간이 빠져 있어도 요청이면 course. "
                                    "chitchat = 인사 · 감사 · 후기만 있고 새 요청이 없음 (예: '안녕', '고마워! 잘 다녀왔어'). "
                                    "rate = 환율 질문. help = 이 서비스 사용법 질문 (예: '어떻게 써?')")
    intent_reason: str = Field(description="그 의도로 본 이유 한 문장")
    area: str | None = Field(None, description="지원 지역 이름 중 사용자가 말한 것. 말하지 않았거나 목록에 없으면 비움")
    use_location: bool = Field(False, description="사용자가 '여기', '지금 위치', '근처'처럼 현재 위치를 기준으로 말했으면 true")
    return_place: str | None = Field(None, description="돌아갈 장소 이름(예: 난바역). 말하지 않았으면 비움")
    return_time: str | None = Field(None, description="돌아가야 하는 시각 HH:MM (24시간). 말하지 않았으면 비움")
    duration_min: int | None = Field(None, description="남은 시간(분). '2시간'이면 120. 말하지 않았으면 비움")
    count_min: int | None = Field(None, description="돌 곳 수의 최소. '2~3곳'이면 2, '세 곳'이면 3. 말하지 않았으면 비움")
    count_max: int | None = Field(None, description="돌 곳 수의 최대. '2~3곳'이면 3, '세 곳'이면 3. 말하지 않았으면 비움")
    count_exact: bool = Field(False, description="'꼭 세 곳', '세 곳'처럼 정확한 수로 말했으면 true, 범위로 말했으면 false")
    kinds: list[str] = Field(default_factory=list, description="가고 싶은 장소 종류 검색어(예: 박물관, 시장, 전망대, 공원, 카페, 소품샵). 말하지 않았으면 []")
    kinds_mode: Literal["only", "add"] = Field("only", description="kinds 를 말한 방식. '공원 위주로', '박물관만' → only (그 종류로만 코스). "
                                                                 "'중간에 카페 들르고', '공원도 넣어줘' → add (평소 볼거리에 그 종류를 더함). kinds 가 [] 이면 only")
    indoor_only: bool = Field(False, description="실내만 원하거나 '비 오면 실내'라고 했으면 true")
    include_meal: bool = Field(False, description="식사 · 저녁 · 점심을 코스에 넣어 달라고 했거나, 식당 · 카페 · 디저트 가게 "
                                                  "정보를 알려 달라고 했으면 true")
    meal_keyword: str | None = Field(None, description="원하는 음식 종류를 일본어 키워드로(예: ラーメン, 居酒屋). 말하지 않았으면 비움")
    budget_krw: int | None = Field(None, description="식사 1인 상한 금액을 원화로 말했으면 그 금액(원). 아니면 비움")
    budget_jpy: int | None = Field(None, description="식사 1인 상한 금액을 엔화로 말했으면 그 금액(엔). 아니면 비움")
    follow_up: bool = Field(False, description="직전 요청의 조건을 이어받아 일부만 바꾸는 말이면 true "
                                               "(예: '같은 조건에서 19시까지로', '한 곳만 더', '여기 30분 더 있을래'). 새 지역 · 새 일정이면 false")
    extend_min: int | None = Field(None, description="지금 있는 장소에 더 머물겠다고 한 시간(분). '30분 더 있을래' → 30. 아니면 비움")
