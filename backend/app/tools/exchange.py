"""한국은행 ECOS — 엔 → 원 환율 (F3008 예산 판단용 보조 Tool)

식당 가격대가 엔화로만 오므로 원화 상한과 비교할 때 쓴다.
통계표 731Y001 「주요국 통화의 대원화환율」, 항목 0000002 「원/일본엔(100엔)」, 일별(D)
ECOS 는 키가 URL 경로에 들어가므로 오류 문구에 URL 을 절대 넣지 않는다 (NF3002).
"""
from datetime import datetime, timedelta

import requests

from .. import config
from .base import fail, ok
from .common import JST, parse_date

ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/10/731Y001/D/{start}/{end}/0000002"


def get_jpy_rate(search_date: str | None = None):
    if search_date:
        requested, err = parse_date(search_date, "search_date")
        if err:
            return err
    else:
        requested = datetime.now(JST).date()       # 기본값: 오늘
    if requested > datetime.now(JST).date():
        return fail("BAD_ARGUMENT", "미래 날짜의 환율은 조회할 수 없습니다. 날짜를 비우면 최신 환율을 씁니다.")
    key = config.get_key(config.ECOS_KEY_NAME)
    if not key:
        return fail("INVALID_KEY", f"{config.ECOS_KEY_NAME}가 없습니다.")

    # 주말 · 공휴일 · 아직 고시 전이면 그날 값이 없다 → 최근 10일을 한 번에 받아 가장 가까운 영업일 값을 쓴다
    url = ECOS_URL.format(key=key, start=(requested - timedelta(days=10)).strftime("%Y%m%d"),
                          end=requested.strftime("%Y%m%d"))
    try:
        res = requests.get(url, timeout=config.TOOL_TIMEOUT_SEC)
        res.raise_for_status()
        body = res.json()
    except (requests.RequestException, ValueError):   # 오류 원문에는 키가 든 주소가 섞인다
        return fail("UPSTREAM_ERROR", "환율 API를 부르지 못했습니다.")

    if "RESULT" in body:                              # ECOS 는 오류도 HTTP 200 + RESULT.CODE 로 준다
        code = str(body["RESULT"].get("CODE", ""))
        if code == "INFO-200":
            return fail("NO_DATA", f"{requested} 기준 최근 10일 환율이 없습니다.")
        if code == "INFO-100":                        # 인증키 오류
            return fail("INVALID_KEY", "ECOS 인증키가 유효하지 않습니다.")
        if code.startswith("ERROR-3"):                # 요청 형식 오류 (예: ERROR-301 조회건수)
            return fail("BAD_ARGUMENT", f"ECOS 요청 형식이 잘못되었습니다. ({code})")
        if code == "ERROR-602":
            return fail("RATE_LIMIT", "ECOS 호출 한도를 넘었습니다.")
        return fail("UPSTREAM_ERROR", f"ECOS 오류입니다. ({code})")

    rows = [r for r in body.get("StatisticSearch", {}).get("row", []) if r.get("DATA_VALUE")]
    if not rows:
        return fail("NO_DATA", f"{requested} 기준 최근 10일 환율이 없습니다.")
    last = max(rows, key=lambda r: r["TIME"])          # 가장 최근 영업일
    used = datetime.strptime(last["TIME"], "%Y%m%d").date()
    rate = float(str(last["DATA_VALUE"]).replace(",", "")) / 100     # 100엔 기준 → 1엔 기준
    return ok({"krw_per_jpy": round(rate, 4),
               "requested_date": requested.isoformat(), "used_date": used.isoformat(),
               "estimated": used != requested,         # 요청일과 다르면 추정임을 밝힌다
               "note": None if used == requested else f"{requested} 환율이 없어 {used} 환율을 썼습니다.",
               "source": "한국은행 ECOS 731Y001 원/일본엔(100엔) 매매기준율"})
