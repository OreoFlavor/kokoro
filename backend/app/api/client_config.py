"""화면 설정 라우터 — GET /api/config

지도 화면이 Maps JavaScript API 를 불러올 때 쓸 브라우저용 키를 내려준다.
    · 키 값은 .env 의 GOOGLE_MAPS_BROWSER_KEY 에만 둔다. HTML · JS 파일과 저장소에는 적지 않는다 (NF3001).
    · 이 키는 Google 설계상 브라우저에 전달되는 키다. 보호는 숨기기가 아니라 콘솔의 제한으로 한다:
      HTTP 리퍼러(localhost:5500 · 127.0.0.1:5500), API(Maps JavaScript API만), 하루 할당량 상한.
    · 서버용 GOOGLE_MAPS_API_KEY(Places · Routes)는 절대 내려주지 않는다.
"""
from fastapi import APIRouter

from .. import config
from ..schemas import ClientConfig

router = APIRouter(prefix="/api/config", tags=["config"])


@router.get("", response_model=ClientConfig)
def client_config():
    return {"maps_browser_key": config.get_key(config.MAPS_BROWSER_KEY_NAME)}
