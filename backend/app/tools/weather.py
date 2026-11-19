"""OpenWeatherMap 5일 · 3시간 예보 — 코스 시간대 강수확률 (F3008 판단용 보조 Tool)"""
from datetime import datetime, timedelta

import requests

from .. import config
from .base import fail, ok
from .common import JST, parse_date, resolve_center

WEATHER_URL = "https://api.openweathermap.org/data/2.5/forecast"


def get_weather(area: str | None = None, target_date: str | None = None,
                lat: float | None = None, lng: float | None = None):
    coord, by, err = resolve_center(area, lat, lng)     # 좌표가 있으면 좌표, 없으면 지역 표의 중심
    if err:
        return err
    day, err = parse_date(target_date, "target_date")
    if err:
        return err
    today = datetime.now(JST).date()
    if not (today <= day <= today + timedelta(days=4)):
        return fail("NO_DATA", "무료 예보는 오늘부터 4일 뒤(일본 시각)까지만 조회할 수 있습니다.")
    key = config.get_key(config.WEATHER_KEY_NAME)
    if not key:
        return fail("INVALID_KEY", f"{config.WEATHER_KEY_NAME}가 없습니다.")
    try:
        res = requests.get(WEATHER_URL, params={"lat": coord[0], "lon": coord[1], "appid": key,
                                                "units": "metric", "lang": "kr"},
                           timeout=config.TOOL_TIMEOUT_SEC)
    except requests.RequestException:              # 오류 원문에는 키가 든 주소가 섞인다
        return fail("UPSTREAM_ERROR", "날씨 API를 부르지 못했습니다.")
    if res.status_code == 401:                     # 새로 받은 키는 활성화까지 시간이 걸릴 수 있다
        return fail("INVALID_KEY", "OpenWeatherMap 키가 틀렸거나 아직 활성화되지 않았습니다.")
    if res.status_code == 429:
        return fail("RATE_LIMIT", "OpenWeatherMap 호출 한도를 넘었습니다.")
    if res.status_code != 200:
        return fail("UPSTREAM_ERROR", f"날씨 API 오류 (HTTP {res.status_code})")
    try:
        items = res.json().get("list", [])
    except ValueError:
        return fail("UPSTREAM_ERROR", "날씨 응답을 해석하지 못했습니다.")

    # 3시간 단위 예보 중 그날(일본 시각)에 해당하는 것만 모은다
    slots = [it for it in items
             if datetime.fromtimestamp(it.get("dt", 0), JST).date() == day]
    if not slots:
        return fail("NO_DATA", f"{day} 예보가 응답에 없습니다.")
    pops = [it.get("pop") for it in slots if isinstance(it.get("pop"), (int, float))]
    temps = [it["main"]["temp"] for it in slots if isinstance((it.get("main") or {}).get("temp"), (int, float))]
    return ok({"area": area, "date": day.isoformat(),
               "searched": {"lat": coord[0], "lng": coord[1], "by": by},
               "precip_prob_max": round(max(pops) * 100) if pops else None,   # 0~100 (%). 판단에는 slots 를 쓴다
               "temp_max": max(temps) if temps else None,
               "temp_min": min(temps) if temps else None,
               "slots": [{"time": datetime.fromtimestamp(it["dt"], JST).strftime("%H:%M"),
                          "pop": round(it["pop"] * 100) if isinstance(it.get("pop"), (int, float)) else None,
                          "desc": ((it.get("weather") or [{}])[0]).get("description")} for it in slots],
               "note": "그날 남은 시간대만 포함" if day == today else None})
