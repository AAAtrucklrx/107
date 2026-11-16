"""Current-account Young data, with a small explicit client-cache contract."""
from __future__ import annotations

import math
from datetime import datetime, timezone

from services.jw_session import current_client
from services.young_session import YoungSessionError, young_for_client
from xiaowo_web.auth.models import Principal
from xiaowo_web.errors import ApiError

_MODULES = (("virtue", "德"), ("wisdom", "智"), ("body", "体"), ("pretty", "美"), ("work", "劳"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return None
    return result if math.isfinite(result) and result >= 0 else None


def _text(value, limit=200) -> str:
    # Never stringify raw upstream objects into a client-visible field.
    return str(value)[:limit] if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _profile(raw: dict) -> dict:
    return {"total_hours": _number(raw.get("periodTotal")), "modules": [
        {"key": key, "name": name, "hours": _number(raw.get("period" + key.title())),
         "score": _number(raw.get("record" + key.title()))} for key, name in _MODULES
    ]}


def _check_binding(client, principal: Principal) -> None:
    # Preserve actual bearer revocation as 401, rather than Young's 409 re-login.
    guard = getattr(client.session, "_xiaowo_access_guard", None) if client is not None else None
    if guard is not None:
        guard()
    if (principal.auth_mode != "cas" or client is None or not client.is_logged_in
            or client.student_id != principal.principal_id):
        raise ApiError(409, "YOUNG_AUTH_REQUIRED", "请先使用学校账号登录，再同步青春科大本人数据。")


def young_overview(principal: Principal) -> dict:
    client = current_client()
    _check_binding(client, principal)
    result = {
        "schema_version": 1, "owner": {"student_id": principal.principal_id}, "fetched_at": _now(),
        "source": {"kind": "young_live", "label": "青春科大 · 本人数据", "stale": False},
        "profile": _profile({}), "labels": [], "pending_activities": [], "sections": {},
        "limitations": ["待参与活动仅包含青春科大待参与列表，不代表全部报名或参与历史。"],
    }
    from services.personal_resource_cache import current_cache, connection_generation
    cache = current_cache()
    service = None
    def fetch_section(method, convert):
        nonlocal service
        if service is None:
            service = young_for_client(client)
            service.begin_query()
        return convert(getattr(service, method)())
    sections = (
        ("profile", "个人档案", "fetch_my_profile", _profile),
        ("labels", "兴趣标签", "fetch_my_labels",
         lambda rows: [{"id": _text(row.get("id")), "name": _text(row.get("name")),
                        "chosen_at": _text(row.get("chosen_at"), 64)} for row in rows]),
        ("pending_activities", "待参与活动", "fetch_tobe_involved",
         lambda rows: [{"id": _text(row.get("id")), "item_id": _text(row.get("itemId")),
                        "name": _text(row.get("itemName") or row.get("name")),
                        "start_time": _text(row.get("st"), 64), "end_time": _text(row.get("et"), 64),
                        "state": _text(row.get("state"), 64)} for row in rows]),
    )
    for key, label, fetch, convert in sections:
        _check_binding(client, principal)
        try:
            value = (cache.fetch(principal.principal_id, connection_generation(client), "young", key,
                                lambda: fetch_section(fetch, convert), freshness=900, source="young",
                                fallback_on_error=lambda exc: isinstance(exc, YoungSessionError) and exc.code not in {"YOUNG_IDENTITY_MISMATCH", "YOUNG_AUTH_REQUIRED"})
                     if cache else None)
            result[key] = value["data"] if value else fetch_section(fetch, convert)
            stamp = datetime.fromtimestamp(value["fetched_at"], timezone.utc).isoformat().replace("+00:00", "Z") if value else _now()
            stale = bool(value and value["stale"])
            result["sections"][key] = {"status": "unavailable" if stale else "ok", "fetched_at": stamp, "complete": not stale}
            if stale:
                result["sections"][key]["error"] = "YOUNG_UNAVAILABLE"
                result["source"]["stale"] = True
                result["limitations"].append(f"{label}同步暂不可用，显示24小时内的上次成功缓存。")
        except YoungSessionError as exc:
            _check_binding(client, principal)
            if exc.code == "YOUNG_IDENTITY_MISMATCH":
                raise ApiError(403, exc.code, "青春科大档案与当前登录账号不一致，未返回个人数据。") from None
            if exc.code == "YOUNG_AUTH_REQUIRED":
                raise ApiError(409, exc.code, "青春科大学校会话已失效，请重新登录学校账号。") from None
            code = "YOUNG_TIMEOUT" if exc.code == "YOUNG_TIMEOUT" else "YOUNG_UNAVAILABLE"
            result["sections"][key] = {"status": "unavailable", "fetched_at": None, "complete": False, "error": code}
            result["limitations"].append(f"{label}暂时无法同步，请稍后重试。")
    _check_binding(client, principal)
    result["fetched_at"] = _now()
    return result
