# -*- coding: utf-8 -*-
"""当前账号活动推荐画像。

平台兴趣标签与已记录五育学时仅在当前请求中用于排序；缺失值保持未知。
仅显式点击/收藏按账号写入加密短缓存，不再保存展示或对话查询行为。
"""
from __future__ import annotations

from datetime import datetime

from utils.logger import get_logger

log = get_logger("xiaowo.activity_profile")

_ACTION_WEIGHTS = {"favorited": 3.0, "clicked": 2.0}


def _db():
    from services.service_container import ServiceContainer
    return ServiceContainer().db


def ensure_tables(db=None) -> None:
    """幂等建表（老库兼容：schema.sql 已含，这里兜底）。"""
    db = db or _db()
    db.execute("""CREATE TABLE IF NOT EXISTS activity_preferences (
        student_id TEXT PRIMARY KEY,
        labels TEXT DEFAULT '[]',
        snapshot_at TEXT DEFAULT '')""")
    db.execute("""CREATE TABLE IF NOT EXISTS activity_interactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id TEXT NOT NULL,
        activity_id TEXT DEFAULT '',
        activity_name TEXT DEFAULT '',
        action TEXT NOT NULL,
        category TEXT DEFAULT '',
        organizer TEXT DEFAULT '',
        ts TEXT DEFAULT CURRENT_TIMESTAMP)""")


# 模块字母 → 五育名（平台 item_module 字典：d德 z智 t体 m美 l劳，实测 2026-08-22）
_MODULE_MAP = {"d": "德", "z": "智", "t": "体", "m": "美", "l": "劳"}
_PERIOD_FIELDS = {"德": "periodVirtue", "智": "periodWisdom", "体": "periodBody",
                  "美": "periodPretty", "劳": "periodWork"}


def _live_profile(student_id: str) -> dict:
    """Read verified current-account data only; absent data reduces ranking."""
    from services.jw_session import current_client
    from services.young_session import young_for_client, YoungSessionError
    from xiaowo_web.academic.young import _number
    client = current_client()
    empty = {"student_id": student_id, "labels": [], "snapshot_at": "", "module_hours": {}}
    if client is None or not student_id or client.student_id != student_id:
        return empty
    service = young_for_client(client)
    service.begin_query()
    raw = service.fetch_my_profile()  # YoungSession verifies returned username.
    if raw.get("username") != student_id:
        return empty
    hours = {name: value for name, field in _PERIOD_FIELDS.items()
             if (value := _number(raw.get(field))) is not None}
    try:
        labels = service.fetch_my_labels()
    except YoungSessionError:
        labels = []
    return {"student_id": student_id, "labels": labels, "module_hours": hours,
            "snapshot_at": datetime.now().isoformat(), "source": "young_live"}


def load_module_hours(student_id: str) -> dict[str, float]:
    """Compatibility API, now guarded current-account Young data."""
    try:
        return _live_profile(student_id)["module_hours"]
    except Exception:
        return {}


def load_platform_labels(student_id: str) -> tuple[list[dict], str]:
    try:
        profile = _live_profile(student_id)
        return profile["labels"], profile["snapshot_at"]
    except Exception:
        return [], ""


def get_profile(db, student_id: str) -> dict:
    """Current-account in-memory ranking input; never persist implicit interests."""
    try:
        return _live_profile(student_id)
    except Exception:
        return {"student_id": student_id, "labels": [], "snapshot_at": "", "module_hours": {}}


def record_interaction(db, student_id: str, activity: dict | object, action: str) -> None:
    """Only explicit preferences may be stored, in the account's encrypted cache."""
    if action not in {"clicked", "favorited"}:
        return
    from services.jw_session import current_client
    from services.personal_resource_cache import current_cache, connection_generation
    client, cache = current_client(), current_cache()
    if client is None or client.student_id != student_id or cache is None:
        return
    generation = cache.generation(student_id)
    connection = connection_generation(client)
    previous = cache.get(student_id, connection, "activity_interactions", "all")
    rows = list((previous or {}).get("data") or [])
    geta = lambda key: activity.get(key, "") if isinstance(activity, dict) else getattr(activity, key, "")
    rows.append({"action": action, "category": str(geta("category") or ""),
                 "organizer": str(geta("organizer") or "")})
    cache.put(student_id, connection, "activity_interactions", "all", rows[-100:],
              source="explicit_preference", expected_generation=generation)


def behavior_weights(db, student_id: str) -> dict[str, float]:
    """Use only explicitly stored, current-account preferences; old telemetry is ignored."""
    from services.jw_session import current_client
    from services.personal_resource_cache import current_cache, connection_generation
    client, cache = current_client(), current_cache()
    if client is None or client.student_id != student_id or cache is None:
        return {}
    previous = cache.get(student_id, connection_generation(client), "activity_interactions", "all")
    rows = (previous or {}).get("data") or []
    raw = {}
    for row in rows:
        weight = _ACTION_WEIGHTS.get(row.get("action"), 0)
        for key in (row.get("category"), row.get("organizer")):
            if key:
                raw[key] = raw.get(key, 0) + weight
    maximum = max(raw.values(), default=0)
    return {key: round(value / maximum, 4) for key, value in raw.items()} if maximum else {}


def label_names(profile: dict) -> list[str]:
    return [str(l.get("name", "")) for l in (profile.get("labels") or []) if l.get("name")]


def personal_score(activity, profile: dict, weights: dict[str, float]) -> tuple[float, str]:
    """个性化因子 0~1 + 理由。

    组成（取最大者）：
    1. 行为权重（类别/主办方命中）；
    2. 平台标签词命中活动名/简介；
    3. 均衡补短板（用户要求"注意均衡"）：活动所属模块学时越低加分越高，
       推荐低学时模块（德智体美劳）活动以助平衡发展。
    """
    name = (getattr(activity, "name", "") or "")
    desc = (getattr(activity, "description", "") or "")
    organizer = (getattr(activity, "organizer", "") or "")
    category = (getattr(activity, "category", "") or "")
    text = f"{name} {desc}"

    best, reason = 0.0, ""
    for key in (category, organizer):
        w = weights.get(key, 0.0)
        if w > best:
            best, reason = w, f"你近期关注{('「'+key+'」类') if key == category else ('主办方「'+key+'」')}活动"

    hit_labels = [n for n in label_names(profile) if n and (n in text or n[:2] in text)]
    if hit_labels:
        lab_score = min(1.0, 0.5 + 0.15 * len(hit_labels))
        if lab_score > best:
            best, reason = lab_score, f"匹配你的兴趣标签「{hit_labels[0]}」"

    # 均衡补短板：模块学时缺口归一化（缺口/最高模块学时），封顶 0.85
    hours = profile.get("module_hours") or {}
    module_letter = (getattr(activity, "module", "") or "").strip().lower()
    module_name = _MODULE_MAP.get(module_letter, "")
    if hours and module_name and module_name in hours:
        hmax = max(hours.values())
        cur = hours.get(module_name, 0.0)
        if hmax > 0:
            gap = (hmax - cur) / hmax
            if gap >= 0.2:  # 缺口 ≥20% 才值得提示，避免微小差距噪音
                balance = round(min(0.85, 0.3 + gap * 0.55), 4)
                low = min(hours, key=hours.get)
                if balance > best:
                    best, reason = balance, (
                        f"补足「{module_name}」模块学时（当前 {cur:g}h，"
                        f"最高模块「{max(hours, key=hours.get)}」{hmax:g}h，最低「{low}」{hours[low]:g}h）")
    return round(best, 4), reason
