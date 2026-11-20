"""계획 상세에 보여 줄 장소 이름 · 한 줄 설명을 다시 조회한다 (NF3007)

Google 장소 이름과 HotPepper 가게 정보는 저장하면 안 되므로, 계획에는 id 만 두고 상세를 볼 때 이름만 받는다.
목록 화면에서는 부르지 않는다 (할당량 절약 — 목록은 제목 · 날짜 · 시각만 보여 준다).
조회가 실패해도 계획은 그대로 보여 주고, 이름 칸만 비운 채 안내를 붙인다.
한 줄 설명은 같은 호출에서 받은 값으로 만든다(추가 호출 없음): Google 은 유형(평점은 등급이 올라가 받지 않음),
HotPepper 는 가게 소개 문구. 식당은 같은 호출에서 장르 · 예산 구간 · 링크도 붙인다(화면설계서 16절 결정 12).
"""
from .place_summary import shop_summary, spot_summary
from .plan_route import SHOP_FIELDS, point_name
from .tools.hotpepper import get_shop_names
from .tools.places import get_place_name


def attach_names(plan: dict) -> dict:
    items = plan.get("items") or []
    failed = 0
    names: dict[str, str | None] = {}
    summaries: dict[str, str | None] = {}
    for pid in dict.fromkeys(it["place_id"] for it in items if it["source"] == "google"):
        out = get_place_name(pid)
        names[pid] = out["data"]["name"] if out["ok"] else None
        summaries[pid] = spot_summary(out["data"].get("types")) if out["ok"] else None
        failed += not out["ok"]
    shop_ids = [it["place_id"] for it in items if it["source"] == "hotpepper"]
    shop_info: dict[str, dict] = {}
    if shop_ids:
        out = get_shop_names(shop_ids)
        if out["ok"]:
            names.update({i: out["data"]["names"].get(i) for i in shop_ids})
            summaries.update({i: shop_summary(out["data"].get("catches", {}).get(i)) for i in shop_ids})
            shop_info = out["data"].get("shops", {})
            failed += sum(1 for i in set(shop_ids) if not out["data"]["names"].get(i))
        else:
            failed += len(set(shop_ids))

    def view(it: dict) -> dict:
        # 식당만: 장르(원문 · 코드) · 예산 구간 · 링크 — 같은 가게 조회에 들어 있음, 저장하지 않음 (결정 12)
        d = (shop_info.get(it["place_id"]) or {}) if it["source"] == "hotpepper" else {}
        return {**it, "name": names.get(it["place_id"]), "summary": summaries.get(it["place_id"]),
                **{k: d.get(k) for k in SHOP_FIELDS}}

    plan = {**plan, "items": [view(it) for it in items]}
    # 출발 · 복귀 지점 이름 (Google 장소면 이름만 다시 조회 — 장소 목록에 같은 place_id 가 있으면 그 이름을 씀)
    for key in ("origin", "return_point"):
        pt = plan.get(key)
        if not pt:
            continue
        if pt["kind"] == "place" and pt["place_id"] not in names:
            out = get_place_name(pt["place_id"])
            names[pt["place_id"]] = out["data"]["name"] if out["ok"] else None
            failed += not out["ok"]
        plan[key] = {**pt, "name": point_name(pt, plan.get("area"), {k: {"name": v} for k, v in names.items()})}
    if failed:
        plan["names_warning"] = f"장소 {failed}곳의 이름을 불러오지 못했습니다. 계획 내용은 그대로입니다."
    return plan
