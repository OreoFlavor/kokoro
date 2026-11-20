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
    summary: str | None = None     # 한 줄 설명 (저장하지 않음, names=true 일 때만). Google: 유형 · 실내/야외, HotPepper: 가게 소개 문구
    # 식당(source=hotpepper)만, names=true 일 때 가게 id 로 다시 조회 (저장하지 않음, 화면설계서 16절 결정 12)
    genre: str | None = None        # HotPepper 장르 이름 원문 (일본어, 예: ラーメン)
    genre_code: str | None = None   # 장르 코드 (예: G013) — 화면의 한국어 장르 이름표용
    budget_code: str | None = None  # 예산 구간 코드 (예: B001)
    budget_name: str | None = None  # 예산 구간 (예: 1001～1500円) — 화면이 원화 어림값을 계산
    url: str | None = None          # HotPepper 가게 페이지


class PlanPoint(BaseModel):
    """출발 · 복귀 지점. place 는 place_id 만 (Google 좌표는 저장하지 않음), device · area 는 좌표"""
    kind: Literal["device", "area", "place"] = Field(description="device: 현재 위치 · area: 지역 중심 · place: Google 장소(복귀 지점 등)")
    place_id: str | None = Field(default=None, max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def _shape(self):
        if self.kind == "place":
            if not self.place_id:
                raise ValueError("kind=place 면 place_id 가 필요합니다.")
            self.lat = self.lng = None              # Google 장소 좌표는 저장하지 않는다 (약관 14.3)
        else:
            if self.lat is None or self.lng is None:
                raise ValueError(f"kind={self.kind} 면 lat · lng 가 필요합니다.")
            self.place_id = None
        return self


class PlanPointOut(PlanPoint):
    name: str | None = None        # 저장하지 않는다. names=true · 지도에서만 채운다


class PlanIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    plan_date: date
    start_time: str = Field(pattern=HHMM)
    end_time: str = Field(pattern=HHMM, description="복귀 시각")
    area: str | None = Field(default=None, max_length=50)
    source_session_id: str | None = Field(default=None, max_length=64)
    items: list[PlanItemIn] = Field(default_factory=list, max_length=20)
    origin: PlanPoint | None = Field(default=None, description="출발 지점 (없으면 장소 1번부터)")
    return_point: PlanPoint | None = Field(default=None, description="복귀 지점 (없으면 마지막 장소까지)")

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


class JpyRate(BaseModel):
    """화면 원화 어림값용 환율 (16절 결정 10). 원화 계산(엔 구간 × krw_per_jpy)은 화면이 한다"""
    krw_per_jpy: float               # 1엔당 원 (ECOS 100엔 기준 값 / 100)
    used_date: date                  # 실제로 쓴 고시일
    estimated: bool = False          # 오늘 값이 없어 가장 가까운 앞 영업일 값을 썼으면 True


class PlanOut(BaseModel):
    plan_id: int
    title: str
    plan_date: date
    start_time: str
    end_time: str
    area: str | None = None
    source_session_id: str | None = None
    items: list[PlanItemOut] = []
    origin: PlanPointOut | None = None
    return_point: PlanPointOut | None = None
    created_at: datetime
    updated_at: datetime | None = None
    names_warning: str | None = None     # 이름 다시 조회가 실패했을 때 안내 (계획 자체는 그대로 보여 준다)
    jpy_rate: JpyRate | None = None      # names=true 이고 식당이 있을 때만. 못 받으면 None → 화면은 원화를 숨김


class PlanSaved(PlanOut):
    """저장 · 수정 결과. 같은 날짜에 시간이 겹치는 계획이 있으면 저장은 하고 함께 알린다 (F3015)"""
    overlaps: list[PlanBrief] = []


# ── 계획 지도 화면 (UI-03, GET /api/plans/{id}/route) — 이름 · 좌표 · 경로는 응답에만 싣고 저장하지 않는다 ──
class RoutePlan(BaseModel):
    plan_id: int
    title: str
    plan_date: date
    start_time: str
    end_time: str


class RoutePoint(BaseModel):
    seq: int
    place_id: str
    source: Literal["google", "hotpepper"]
    kind: Literal["spot", "restaurant", "activity"]
    name: str | None = None
    lat: float | None = None           # 좌표를 못 받으면 None — 지도에서 빼고 목록에만 보여 준다
    lng: float | None = None
    arrive: str
    depart: str
    url: str | None = None             # HotPepper 가게 페이지 (Google 장소는 None)
    # 식당만 (Google 장소는 None) — 다시 조회한 값, 저장하지 않음 (화면설계서 16절 결정 12)
    genre: str | None = None           # 장르 이름 원문 (일본어)
    genre_code: str | None = None      # 장르 코드 (예: G013)
    budget_code: str | None = None     # 예산 구간 코드 (예: B001)
    budget_name: str | None = None     # 예산 구간 (예: 1001～1500円)


class RouteLeg(BaseModel):
    from_seq: int
    to_seq: int
    duration_min: int | None = None
    distance_m: int | None = None


class RouteEndpoint(BaseModel):
    """출발(seq 0) · 복귀(seq = 장소 수 + 1) 지점 — legs 의 from_seq · to_seq 와 맞춘다"""
    seq: int
    kind: Literal["device", "area", "place"]
    place_id: str | None = None
    name: str | None = None
    lat: float | None = None
    lng: float | None = None


class PlanRoute(BaseModel):
    plan: RoutePlan
    origin: RouteEndpoint | None = None
    return_point: RouteEndpoint | None = None
    points: list[RoutePoint] = []
    path: str | None = None            # Compute Routes 인코딩 폴리라인. 그리지 못하면 None → 화면은 직선 점선
    legs: list[RouteLeg] = []          # 좌표가 있는 장소끼리의 구간 (path 가 None 이면 빈 목록)
    warnings: list[str] = []
    jpy_rate: JpyRate | None = None    # 식당이 있을 때만 (화면 원화 어림값용, 결정 10). 못 받으면 None


# ── 대화 (POST /api/chat) ─────────────────────────────────────
class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    session_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$",
                                   description="있으면 이전 대화를 이어 간다 (Memory). 없으면 새로 만들어 응답에 돌려준다")
    location: Location | None = Field(default=None, description="브라우저 '현재 위치 사용'")
    now: datetime | None = Field(default=None, description="시험 · 시연용 기준 시각. 시간대가 없으면 일본 시각으로 본다")


class Stop(BaseModel):
    place_id: str
    name: str | None = None          # 응답에만 싣는다 (저장하지 않음)
    summary: str | None = None       # 한 줄 설명 — 관광지: 유형 · 실내/야외 · 평점, 식사: HotPepper 가게 소개 문구(일본어). 없으면 None
    indoor: bool = False
    walk_from_prev: int | None = None
    arrive: str
    depart: str
    stay: int | None = None
    close: str | None = None         # 영업시간 정보가 없는 야외 명소는 None
    latest_depart: str | None = None
    open_air: str | None = None      # '사찰' · '신사' · '공원' · '거리' — 영업시간 정보 없이 시간 제약 없음으로 계산한 곳
    night: bool = False              # 야외 명소인데 밤 시간대(18시 이후 · 6시 전)에 걸림 — 현장 확인 안내를 붙인다
    meal: bool = False               # 코스에 넣은 식사 (HotPepper 가게). place_id 는 'hp:가게id'
    shop_id: str | None = None
    url: str | None = None
    address: str | None = None
    genre: str | None = None         # 식사: 장르 이름 원문 (일본어)
    genre_code: str | None = None    # 식사: 장르 코드 — 화면의 한국어 이름표용 (결정 11)
    budget_name: str | None = None
    lat: float | None = None         # 화면 지도 마커용. 응답에만 싣고 저장하지 않는다 (Google 약관 14.3 · NF3007)
    lng: float | None = None


class MapPoint(BaseModel):
    """출발 · 복귀 지점 (지도 마커용, 저장하지 않음)"""
    name: str | None = None
    lat: float | None = None
    lng: float | None = None


class Course(BaseModel):
    stops: list[Stop]
    walk_back: int | None = None
    return_arrive: str | None = None
    total_walk: int | None = None
    return_point: str | None = None          # 복귀 지점 이름 (기존 칸 그대로)
    origin_point: MapPoint | None = None     # 출발 지점 (현재 위치 · 지역 중심 · 복귀 지점)
    end_point: MapPoint | None = None        # 복귀 지점 좌표
    path: str | None = None                  # 메인 지도 실제 도보 경로 (Compute Routes 인코딩 폴리라인, 출발 → 장소 → 복귀).
                                             # 좌표 2곳 미만 · 경유지 10곳 초과 · 실패면 None → 화면은 회색 점선. 저장하지 않음 (결정 7)


class Excluded(BaseModel):
    place_id: str | None = None
    name: str | None = None
    reason: str


class Shop(BaseModel):
    """보조 정보 (F3004 HotPepper). 코스 시간표에는 넣지 않는다"""
    id: str | None = None
    name: str | None = None
    status: str | None = None        # 가능 · 불가 · 판단 불가
    reasons: list[str] = []
    address: str | None = None
    url: str | None = None
    genre: str | None = None         # 장르 이름 원문 (일본어) — 바꾸지 않는다
    genre_code: str | None = None    # 장르 코드 (예: G013) — 화면이 GENRE_KO 로 한국어 이름을 옆에 덧붙임 (결정 11)
    budget: str | None = None
    summary: str | None = None       # HotPepper 가게 소개 문구 (일본어 원문). 없으면 None


class TraceItem(BaseModel):
    seq: int
    ts: str
    event: str                       # session.start · step.enter · tool.call · decision · replan …
    payload: dict


class ToolError(BaseModel):
    tool: str
    code: str
    message: str


class ChatOut(BaseModel):
    session_id: str
    status: Literal["ok", "clarify", "infeasible", "rate_limited", "setup_required", "error"]
    intent: str | None = None
    answer: str
    course: Course | None = None
    excluded: list[Excluded] = []
    shops: list[Shop] = []
    trace: list[TraceItem] = []      # 이번 요청의 실행 단계 · Tool 호출을 실행 순서대로 (F3019)
    replan_points: list[int] = []    # trace 안에서 재계획이 일어난 seq
    warnings: list[str] = []         # 판단에 쓴 가정 · 기준 변경 안내
    tool_errors: list[ToolError] = []
    setup_hint: str | None = None    # API 키 누락 등 설정 안내 (키 값 · 오류 원문은 넣지 않는다, NF3002)
    plan_draft: PlanIn | None = None  # 코스를 그대로 POST /api/plans 로 보낼 수 있는 초안 (place_id 만)
    jpy_rate: JpyRate | None = None   # 식당(shops · 코스의 식사)이 있을 때 화면 원화 어림값용 환율 (결정 10). 못 받으면 None


# ── 화면 설정 (GET /api/config) ─────────────────────────────
class ClientConfig(BaseModel):
    maps_browser_key: str | None = None   # 비어 있으면 None — 화면이 '지도 키 설정 필요' 안내를 띄운다


# ── 실행 로그 (GET /api/logs …) ───────────────────────────────
class LogSession(BaseModel):
    session_id: str
    event_count: int
    request_count: int
    first_request: str | None = None
    started_at: str
    ended_at: str


class LogEvent(BaseModel):
    id: int
    seq: int
    ts: str
    event: str
    payload: dict
