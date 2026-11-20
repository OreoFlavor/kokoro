# 어쩌다 마주친 일본 — 외부 API 가입 · 호출 가이드

> 이 프로젝트가 쓰는 외부 API의 키 발급 방법, 호출 예시, 자주 나는 오류를 정리했습니다. README의 "API 키 발급 및 설정 절차"를 쓸 때 참고하세요.
> 2026-11-18 기준입니다. ✅는 실제 호출이나 공식 문서로 확인한 내용이고, ⚠️는 직접 확인이 필요한 내용입니다.

## 한눈에 보기

| API | 맡는 Tool | `.env` 키 이름 | 무료 한도 | 강의장 호출 확인 |
|---|---|---|---|---|
| Google Places API (New) | `search_spots`, `get_spot_detail` | `GOOGLE_MAPS_API_KEY` | Text Search(Enterprise — 평점 · 리뷰 수 포함, 11-19 변경) 월 1,000회, Place Details(Enterprise) 월 1,000회 | ✅ |
| Google Routes API | `get_walking_times` | `GOOGLE_MAPS_API_KEY` (같은 키) | Route Matrix(Essentials) 월 10,000회 | ✅ |
| HotPepper グルメ (핫페퍼 구르메) | `search_restaurants` | `HOTPEPPER_API_KEY` | 수치 한도 없음 (운영상 제한 가능) | ✅ |
| OpenWeatherMap | `get_weather` | `OPENWEATHER_API_KEY` | 분당 60회, 월 1,000,000회 | ✅ |
| 한국은행 ECOS (예산 판단) | `get_jpy_rate` | `ECOS_API_KEY` | ✅ 3분 300회 이상 → 30분 제한 | ✅ |

---

## 1. Google Places API (New) · Routes API

결제 카드 등록이 필요하지만 SKU별 월 무료 한도가 있습니다(2025-03-01부터 월 $200 크레딧 대신 적용 ✅).

### 가입 순서
1. https://console.cloud.google.com 에 로그인하고 **새 프로젝트**를 만듭니다.
2. **결제** 메뉴에서 결제 계정을 만들고 프로젝트에 연결합니다. 연결하지 않으면 키가 있어도 403이 납니다.
   - ⚠️ 신규 가입자 무료 체험 상태에서는 직접 유료 계정으로 전환하기 전까지 자동 청구되지 않는 것으로 알려져 있습니다. 가입 화면의 안내를 직접 확인하세요.
3. **API 및 서비스 → 라이브러리**에서 `Places API (New)`와 `Routes API`를 각각 **사용** 설정합니다.
   - 이름이 비슷한 구버전 `Places API`가 따로 있으니 반드시 **(New)** 를 고르세요.
4. **API 및 서비스 → 사용자 인증 정보 → 사용자 인증 정보 만들기 → API 키**로 키를 만듭니다.
5. 키 편집 화면에서 제한을 겁니다.
   - **애플리케이션 제한사항:** IP 주소 → 호출할 PC의 공인 IP (https://api.ipify.org 에서 확인)
   - **API 제한사항:** Places API (New), Routes API 두 개만
6. **할당량 및 시스템 한도**에서 API별 하루 요청 수 상한을 낮게(예: 100~200) 겁니다. 무료 한도를 넘기 전에 429로 막힙니다.
7. **결제 → 예산 및 알림**에서 예산 알림을 설정합니다. 알림은 결제를 막지 않습니다.
8. 키를 `.env`의 `GOOGLE_MAPS_API_KEY`에 넣습니다.

### 호출
```
POST https://places.googleapis.com/v1/places:searchText
  헤더: X-Goog-Api-Key: ... / X-Goog-FieldMask: places.id,places.displayName,places.location,places.types
  본문: {"textQuery": "박물관", "languageCode": "ko", "locationRestriction": {"rectangle": {...}}}

GET  https://places.googleapis.com/v1/places/{place_id}?languageCode=ko
  헤더: X-Goog-FieldMask: id,displayName,regularOpeningHours,rating

POST https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix
  헤더: X-Goog-FieldMask: originIndex,destinationIndex,duration,distanceMeters,condition
  본문: {"origins": [...], "destinations": [...], "travelMode": "WALK"}
```
- ✅ **필드 마스크로 요금 등급이 정해집니다.** 요청 하나에 가장 비싼 필드의 등급이 매겨지므로, 후보 검색에는 영업시간 필드를 넣지 않습니다.
- ✅ **일본은 대중교통 경로가 나오지 않습니다.** TRANSIT으로 요청하면 `ZERO_RESULTS`가 오거나, 가까운 거리는 도보만으로 된 경로가 옵니다.
- ✅ Route Matrix는 오류도 `[ {error} ]` 목록으로 감싸서 줍니다.
- ✅ **이용 조건:** `place_id`는 무기한 저장 가능, 좌표는 최대 30일까지 캐시, 이름 · 주소는 저장하지 말고 필요할 때 다시 조회. 지도 없이 보여 줄 때는 Google Maps 출처 표기(로고 또는 "Google Maps")가 필요합니다.

### 자주 나는 오류
| 증상 | 원인 |
|---|---|
| 400 "API key not valid" | 키를 잘못 복사함 |
| 400 "Place ID ... is not valid" | 없는 place_id → Tool은 `NOT_FOUND`로 바꿈 |
| 403 | 결제 계정 미연결, API 미사용 설정(특히 구버전 Places API를 켬), IP 제한에 현재 PC가 없음, 제한 설정이 아직 반영되지 않음 |
| 429 | 하루 상한에 도달 |

---

## 2. HotPepper グルメ (핫페퍼 구르메)

### 가입 순서
1. https://webservice.recruit.co.jp/register/ 에서 **이메일**을 넣고 이용약관과 개인정보 처리방침에 동의합니다.
2. 인증 메일의 링크를 누르면 API 키가 메일로 옵니다.
3. 받은 키를 `.env`의 `HOTPEPPER_API_KEY`에 넣습니다.

### 호출
```
GET http://webservice.recruit.co.jp/hotpepper/gourmet/v1/
    ?key=...&lat=34.6659&lng=135.5013&range=3&keyword=居酒屋&count=20&format=json
```
- ✅ `format=json`을 빼면 XML로 옵니다.
- ✅ `range`: 1=300m, 2=500m, 3=1km(기본값), 4=2km, 5=3km
- ✅ **오류가 나도 HTTP 상태는 항상 200**입니다. 응답 본문의 `results.error`를 확인해야 합니다. 오류 코드는 1000(서버 오류), 2000(키 · 인증 오류), 3000(파라미터 오류)입니다.
- ✅ 응답 필드: `results.shop[]`의 `id, name, address, lat, lng, open, close, budget.average, genre.name, urls.pc`
- `open`은 「火: 11:00～21:00水、木…」, 「17:00～翌0:00」 같은 **자유 형식 문자열**입니다. 해석하지 못한 가게는 임의로 판단하지 말고 "판단 불가"로 남기세요(F3008).
- ✅ **이용 조건:**
  - 크레딧 표시 필수: "Powered by ホットペッパーグルメ Webサービス" (http://webservice.recruit.co.jp/ 링크 포함, 변경 금지)
  - 캐시는 24시간 안에 갱신
  - 데이터를 제3자 DB에 복제 저장 금지

---

## 3. 한국은행 ECOS 환율 (예산 판단)

> 처음에는 한국수출입은행 환율 API를 쓰려고 했습니다. 그런데 2026-11-18에 확인해 보니 키와 상관없이 모든 요청이 점검 안내 페이지(503)로 넘어가서 ECOS로 바꿨습니다.

### 가입 순서
1. https://ecos.bok.or.kr/api/ 에서 회원가입을 한 뒤 **인증키 신청**을 합니다.
2. 받은 키를 `.env`의 `ECOS_API_KEY`에 넣습니다.
3. 키를 받기 전에는 `sample`이라는 값으로 시험할 수 있습니다. 단, 한 번에 **10건까지만** 조회됩니다.

### 호출
```
GET https://ecos.bok.or.kr/api/StatisticSearch/{인증키}/json/kr/1/10/731Y001/D/20261108/20261118/0000002
```
- ✅ 통계표 `731Y001`(주요국 통화의 대원화환율)의 항목 `0000002`(원/일본엔(100엔)), 일별(`D`) 데이터입니다.
- ✅ 응답은 `StatisticSearch.row[]`이고, 각 행에 `TIME`(YYYYMMDD)과 `DATA_VALUE`(100엔당 원)가 들어 있습니다.
- ✅ **오류도 HTTP 200으로 옵니다.** 응답 본문의 `RESULT.CODE`를 확인해야 합니다.
  - `INFO-100`: 인증키 오류
  - `INFO-200`: 데이터 없음
  - `ERROR-301`: 조회 건수 오류 (sample 키로 10건을 넘겨 요청했을 때)
- 인증키가 **URL 경로 안에** 들어갑니다. 오류 메시지나 로그에 URL을 그대로 남기지 마세요(NF3002).
- 주말이나 공휴일에는 그날 값이 없습니다. `tools.py`는 최근 10일 치를 한 번에 받아 가장 가까운 영업일 값을 쓰고, `estimated: true`와 `note`로 그 사실을 밝힙니다.
- ✅ 이용 조건(2026-11-18 확인): 약관상 상업적 이용 가능, **"ECOS에서 제공된 정보"임을 표시**해야 함. 3분 안에 300회 이상 호출하면 30분간 제한(`ERROR-602`). 인증키 이용기간 2년(연장 가능). 자세한 내용은 요구사항정의서 2-1절

---

## 4. OpenWeatherMap 날씨

> 처음에는 키가 필요 없는 Open-Meteo를 쓰려고 했습니다. 그런데 강의장 네트워크에서 연결 시간이 초과돼서(2026-11-18 확인) OpenWeatherMap으로 바꿨습니다.

### 가입 순서
1. https://openweathermap.org 에 가입합니다. 무료 플랜이면 충분합니다.
2. **가입 인증 메일의 링크를 누릅니다.** 인증하지 않으면 키가 활성화되지 않습니다.
3. **API keys** 화면에서 키를 복사해 `.env`의 `OPENWEATHER_API_KEY`에 넣습니다.
4. ⚠️ 새로 받은 키는 **활성화까지 시간이 걸릴 수 있습니다.** 그동안에는 401이 나고, Tool은 `INVALID_KEY`로 돌려줍니다.

### 호출
```
GET https://api.openweathermap.org/data/2.5/forecast?lat=34.6659&lon=135.5013&appid=...&units=metric&lang=kr
```
- 5일 치 예보가 **3시간 단위**로 옵니다. `list[]`의 각 항목에 `dt`(유닉스 시각), `main.temp`(기온), `pop`(강수확률 0~1), `weather[0].description`(날씨 설명)이 들어 있습니다.
- `tools.py`는 일본 시각 기준으로 그날 항목만 모아 시간대별 강수확률과 최고 · 최저 기온을 돌려줍니다. 범위는 오늘부터 4일 뒤까지입니다.
- 판단에는 **하루 최대 강수확률이 아니라 코스 시간대 구간 값**을 쓰세요.
- ✅ **이용 조건:** 무료 플랜 분당 60회 · 월 1,000,000회, ODbL 라이선스. 화면에 보이는 곳에 출처 표기 필요(권장 문구 "Weather data © OpenWeather").

---

## 키 설정 후 점검 순서
1. `.env.example`을 복사해 `.env`를 만들고 키를 넣습니다. **`.env`는 절대 저장소에 올리지 않습니다.**
2. `python tools.py`를 실행합니다.
3. Tool마다 **정상 / 빈 입력 / 키 없음 / 결과 없음** 네 줄이 나오면 통과입니다. `정상` 줄이 `True`인지 확인하세요.
4. Google Tool의 `정상` 줄이 `INVALID_KEY`이면 1장의 "자주 나는 오류"를 확인하세요.
