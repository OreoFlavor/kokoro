"""요청 · 응답 형식. 라우터가 가져다 쓴다.

계획 = 즉흥 코스 하나 (F3015): 날짜, 시작 · 복귀 시각, 장소별 도착 · 출발, 생성 일시.
이용 조건(NF3007): 장소는 place_id(Google) · 가게 id(HotPepper)만 저장한다. 이름 · 주소는 저장하지 않고
상세를 볼 때 다시 조회한다 (GET /api/plans/{id}?names=true). 사용자가 붙인 제목 · 지역 이름은 자유롭게 저장한다.
"""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"          # 00:00 ~ 23:59


def _min(hm: str) -> int:
    h, m = hm.split(":")
    return int(h) * 60 + int(m)


class PlanItemIn(BaseModel):
    place_id: str = Field(min_length=1, max_length=300, description="Google place_id 또는 HotPepper 가게 id")
    source: Literal["google", "hotpepper"] = "google"
    kind: Literal["spot", "restaurant", "activity"] = "spot"     # 관광 · 식당 · 놀거리
    arrive: str = Field(pattern=HHMM)
    depart: str = Field(pattern=HHMM)

    @model_validator(mode="after")
    def _order(self):
        if _min(self.depart) < _min(self.arrive):
            raise ValueError("depart 는 arrive 보다 빠를 수 없습니다.")
        return self


class PlanItemOut(PlanItemIn):
    seq: int
    name: str | None = None        # 저장하지 않는다. names=true 로 조회할 때만 채운다


class PlanIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    plan_date: date
    start_time: str = Field(pattern=HHMM)
    end_time: str = Field(pattern=HHMM, description="복귀 시각")
    area: str | None = Field(default=None, max_length=50)
    source_session_id: str | None = Field(default=None, max_length=64)
    items: list[PlanItemIn] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _times(self):
        start, end = _min(self.start_time), _min(self.end_time)
        if end <= start:
            raise ValueError("end_time(복귀 시각)은 start_time 보다 늦어야 합니다.")
        prev = start
        for i, it in enumerate(self.items, 1):
            if _min(it.arrive) < prev:
                raise ValueError(f"{i}번째 장소의 도착이 시작 시각이나 앞 장소의 출발보다 빠릅니다.")
            prev = _min(it.depart)
        if prev > end:
            raise ValueError("마지막 장소의 출발이 복귀 시각보다 늦습니다.")
        return self


class PlanBrief(BaseModel):
    """목록 · 겹침 알림에 쓰는 요약"""
    plan_id: int
    title: str
    plan_date: date
    start_time: str
    end_time: str
    area: str | None = None
    item_count: int = 0
    created_at: datetime
    updated_at: datetime | None = None


class PlanOut(BaseModel):
    plan_id: int
    title: str
    plan_date: date
    start_time: str
    end_time: str
    area: str | None = None
    source_session_id: str | None = None
    items: list[PlanItemOut] = []
    created_at: datetime
    updated_at: datetime | None = None
    names_warning: str | None = None     # 이름 다시 조회가 실패했을 때 안내 (계획 자체는 그대로 보여 준다)


class PlanSaved(PlanOut):
    """저장 · 수정 결과. 같은 날짜에 시간이 겹치는 계획이 있으면 저장은 하고 함께 알린다 (F3015)"""
    overlaps: list[PlanBrief] = []
