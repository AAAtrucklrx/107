# -*- coding: utf-8 -*-
"""query_activities —— 青春科大（第二课堂）活动实时查询工具（P4-B）。

读取 young.ustc.edu.cn「报名中」活动（账号隔离的15分钟加密缓存），
支持关键词/分类/时间窗过滤；学校鉴权失效不借用共享账号或历史快照。
"""
from __future__ import annotations

import html as _html
import re
import time
from datetime import date, datetime, timedelta, timezone

from langchain_core.tools import tool

from config import YOUNG_SNAPSHOT_PATH, YOUNG_TOKEN
from utils.logger import get_logger
from utils.semester_time import semester_now

log = get_logger("xiaowo.tools.activities")

_CACHE_TTL = 900  # 秒；与客户端活动新鲜期一致
_cache: dict = {"ts": 0.0, "acts": None, "err": ""}
# 详情补全缓存（item_id -> detail dict，进程级；避免重复打平台）
_detail_cache: dict = {}


def _young_service():
    """An explicitly bound school client never inherits the administrator's token."""
    from services.jw_session import current_client
    from services.young_session import young_for_client
    client = current_client()
    return young_for_client(client) if client is not None else None


def _activity_fetched_at():
    service = _young_service()
    cache = service.activity_cache if service is not None else _cache
    return datetime.fromtimestamp(cache["ts"], timezone.utc).isoformat().replace("+00:00", "Z")


def _outcome(outcome: str, **payload) -> dict:
    return {"outcome": outcome, "scope": "account", "source": "青春科大 · 当前账号",
            "fetched_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z") if outcome in {"ok", "empty"} else None,
            "complete": outcome in {"ok", "empty"},
            "retryable": outcome in {"partial", "unavailable"}, **payload}


def _young_error(exc):
    auth = exc.code in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH", "AUTH_REQUIRED"}
    return _outcome("auth_required" if auth else "unavailable",
                    error=exc.message, error_code=exc.code, source="unavailable")


def _current_young_overview() -> dict:
    from services.jw_session import current_client
    from services.session_ctx import current_student
    from xiaowo_web.academic.young import young_overview
    from xiaowo_web.auth.models import Principal
    from xiaowo_web.errors import ApiError
    client = current_client()
    sid = str(getattr(client, "student_id", "") or "")
    if client is None or not sid or (current_student() and current_student() != sid):
        raise ApiError(409, "YOUNG_AUTH_REQUIRED", "请先连接当前账号的青春科大学校会话。")
    return young_overview(Principal(sid, "cas", {}, False, ""))


def _personal_result(section: str) -> dict:
    from xiaowo_web.errors import ApiError
    try:
        data = _current_young_overview()
    except ApiError as exc:
        auth = exc.status_code in {401, 403, 409}
        return _outcome("auth_required" if auth else "unavailable", error=exc.message, error_code=exc.code)
    sections = data.get("sections") or {}
    selected = sections.get(section) or {}
    complete = selected.get("status") == "ok" and selected.get("complete") is True
    source_info = data.get("source") or {}
    source = ("青春科大 · 本人缓存（上次成功）" if source_info.get("stale") else source_info.get("label")) or "青春科大 · 本人数据"
    base = {"source": source, "fetched_at": selected.get("fetched_at", data.get("fetched_at")),
            "limitations": list(data.get("limitations") or [])}
    if section == "pending_activities":
        rows = data.get(section) or []
        return _outcome("ok" if rows and complete else "empty" if complete else "partial", **base,
                        activities=rows, pending_activities=rows, count=len(rows),
                        complete=complete, message=("当前没有待参与活动。" if complete and not rows else
                            "仅显示青春科大待参与列表，不代表全部报名或参与历史。" if complete else
                            "待参与活动未能完整读取，请稍后重试；不能据此判断没有报名活动。"))
    profile = data.get("profile") or {}
    labels_complete = (sections.get("labels") or {}).get("complete") is True
    # Missing module values remain unknown, never zero or an invented deficit.
    base["limitations"].append("当前未取得适用的认定或毕业学时要求，不能据此计算还差多少学时。")
    return _outcome("ok" if complete and labels_complete else "partial", **base, complete=complete and labels_complete,
                    profile=profile, labels=data.get("labels") or [],
                    message="以下为青春科大当前本人五育数据；未返回的学时显示为未知。")


@tool
def get_my_young_overview() -> dict:
    """读取当前学校账号的本人五育学时和兴趣标签；不接受学号，不推算毕业差额。"""
    return _personal_result("profile")


@tool
def get_my_young_pending() -> dict:
    """读取当前学校账号的待参与活动；仅此列表，不代表全部报名或参与历史。"""
    return _personal_result("pending_activities")

# ── 活动描述的富文本清洗（2026-09-17）────────────────────────────────────────
# 背景：young 返回的 description 本身就是 HTML。实测 19 条报名中活动里 14 条含
# `<p>/<strong>/<br />` 或 `&ldquo;/&middot;/&mdash;` 这类实体，而前端只认 `<br>` + 5 个
# 实体 → 卡片和详情里把标签原样显示出来（用户看到的"乱码"）。在**工具出口统一清洗**，
# 这样 API、给 LLM 的工具摘要、推荐逻辑拿到的是同一份干净文本。
_BLOCK_TAG_RE = re.compile(r"<\s*(?:br|/p|/div|/li|/h[1-6]|/tr|/table|/section)\s*/?\s*>", re.I)
_ANY_TAG_RE = re.compile(r"<[^>]{0,2000}>")   # 长 href 的 <a> 常超 200 字符
# 实体解码统一用标准库 html（覆盖全部 HTML5 命名实体）。手写表不够用 —— 实测有活动把
# 颜文字写成 `（｡&ograve; &forall; &oacute;｡）`，这类不常见实体残留下来照样是"乱码"。
_LEFTOVER_ENTITY_RE = re.compile(r"&[a-zA-Z][a-zA-Z0-9]{1,9};")


def _plain_text(value) -> str:
    """HTML 富文本 → 可读纯文本：块级标签转换行、剥掉其余标签、解实体、压空行。

    顺序讲究：**先剥标签再解实体** —— 这样 `&lt;script&gt;` 解出来是字面文本，
    不会被当成标签再剥一次（渲染端本来就转义，不存在注入面）。
    """
    text = str(value or "")
    if not text:
        return ""
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = _ANY_TAG_RE.sub("", text)

    # 解两遍：兼容 `&amp;ldquo;` 这种二次转义（utf-8 下 html.unescape 不抛异常）
    for _ in range(2):
        text = _html.unescape(text)
    # 兜底：仍解不出的非法实体名（如 `&foo;`）直接丢掉，绝不让 `&xxx;` 显示给用户
    text = _LEFTOVER_ENTITY_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _enrich_places(acts, max_fill: int = 4, gap: float = 0.6):
    """列表缺地点/联系方式时用详情接口（/mobile/item/queryItemById）逐个兜底。

    实测 2026-09-02：仅 needPlaceApply=1 的活动在列表带 placeInfo，其余需详情查询；
    详情 142 字段包含 placeInfo/xq/linkMan/tel/formName。最多补 max_fill 条、
    每次间隔 gap 秒防打爆平台；任何异常只跳过该条（不阻断主流程）。
    """
    from services.young_client import YoungService
    from services.young_session import YoungSessionError
    personal = _young_service()
    svc = personal if personal is not None else YoungService.from_token(YOUNG_TOKEN)
    cache = personal.detail_cache if personal is not None else _detail_cache
    filled = 0
    for a in acts:
        if filled >= max_fill:
            break
        item_id = getattr(a, "id", "")
        if not item_id or getattr(a, "place_info", ""):
            continue
        if personal is not None:
            personal.check_access()
        detail = cache.get(item_id)
        if detail is None:
            try:
                detail = svc.fetch_item_detail(item_id)
            except YoungSessionError as exc:
                if exc.code == "YOUNG_AUTH_REQUIRED":
                    raise
                # Details are optional; a complete, current list remains usable.
                break
            except Exception as e:  # noqa: BLE001
                log.debug("活动详情补全失败 (%s)", type(e).__name__)
                detail = None
            if detail:
                if personal is not None:
                    personal.check_access()
                cache[item_id] = detail
            time.sleep(gap)
        if not isinstance(detail, dict):
            continue
        if not a.place_info:
            a.place_info = str(detail.get("placeInfo") or "")
        if not a.xq:
            a.xq = str(detail.get("xq") or "")
        if not a.contact:
            parts = [str(x).strip() for x in (detail.get("linkMan"), detail.get("tel")) if x]
            a.contact = " ".join(parts)
        if not a.form:
            a.form = str(detail.get("formName") or "")
        filled += 1
    return acts


def _fetch_enrolment_cached():
    """账号/学校连接隔离的完整列表；仅临时故障可显示24小时内旧数据。"""
    now = time.time()
    personal = _young_service()
    if personal is not None:
        personal.begin_query()
        cache = personal.activity_cache
        from dataclasses import fields
        from services.personal_resource_cache import current_cache, connection_generation
        from services.young_client import YoungActivity
        from services.young_session import YoungSessionError
        persistent = current_cache()
        if persistent is not None:
            # Store display DTOs, never the school's raw response or access token.
            names = tuple(field.name for field in fields(YoungActivity) if field.name != "raw")
            def load():
                rows = personal.fetch_enrolment_activities()
                personal.check_access()
                return [{name: getattr(row, name) for name in names} for row in rows]
            value = persistent.fetch(personal.student_id, connection_generation(personal.client),
                                     "young_activities", "enrolment", load, freshness=_CACHE_TTL,
                                     source="young", fallback_on_error=lambda exc: isinstance(exc, YoungSessionError)
                                     and exc.code not in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH"})
            personal.check_access()
            acts = [YoungActivity(**row) for row in value["data"]]
            warning = "显示本账号上次成功活动，请联网更新后再报名。" if value.get("stale") else ""
            cache.update(ts=value["fetched_at"], acts=acts, err=warning)
            return acts, warning or None
        if cache["acts"] is not None and now - cache["ts"] < _CACHE_TTL:
            personal.check_access()
            return cache["acts"], cache["err"] or None
        # Authenticated failure must not inherit another account's token/snapshot.
        acts = personal.fetch_enrolment_activities()
        personal.check_access()
        cache.update(ts=now, acts=acts, err="")
        return acts, None
    # Account-visible data is not a public feed. Anonymous users must connect
    # their own school session; a shared token or personal snapshot is forbidden.
    from services.young_session import YoungSessionError
    raise YoungSessionError("YOUNG_AUTH_REQUIRED", "请先连接学校账号，再查询青春科大可报名活动。")


def _load_snapshot_activities():
    """读快照「报名中」段 → YoungActivity 列表（字段同构，含 stale 标记用 description 前缀）。"""
    import json

    from services.young_client import YoungActivity
    snap_file = YOUNG_SNAPSHOT_PATH  # 单一来源 config.YOUNG_SNAPSHOT_PATH（crawl_young 写入、activity_profile 同读）
    try:
        snap = json.loads(snap_file.read_text(encoding="utf-8"))
        acts = [YoungActivity(
            id=a.get("id", ""), name=a.get("name", ""),
            start_time=a.get("start"), end_time=a.get("end"),
            apply_start=a.get("apply_start"), apply_end=a.get("apply_end"),
            organizer=a.get("organizer", ""), category=a.get("category", ""),
            module=a.get("module", ""), fav_count=a.get("fav_count", 0),
            people_num=a.get("people_num", 0), service_hour=a.get("service_hour", ""),
            description=_plain_text(a.get("description", "")),
            place_info=a.get("place_info", ""), xq=a.get("xq", ""),
            contact=a.get("contact", ""), form=a.get("form", ""),
        ) for a in snap.get("enrolment") or []]
        return acts, snap.get("fetched_at", "")
    except Exception as e:  # noqa: BLE001
        log.warning(f"活动快照读取失败: {type(e).__name__}")
        return [], ""


def _bj_today(now: datetime | None = None) -> datetime:
    """北京时区当前日期（活动时间为北京时间；容器 TZ 可能是 UTC，今日/本周判定必须锚定北京）。"""
    from zoneinfo import ZoneInfo
    try:
        if now is not None and now.tzinfo is not None:
            return now.astimezone(ZoneInfo("Asia/Shanghai"))
    except Exception:  # noqa: BLE001
        pass
    return datetime.now(ZoneInfo("Asia/Shanghai"))


_WEEKDAY_INDEX = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}


def _covers_day(act, day: date) -> bool:
    """活动在目标当天**进行中**（含跨天活动）。

    只看开始日会把跨天活动（"09-06~10-11 摄影大赛"在 09-20 仍可参加）漏掉，
    也会把已结束的活动（"09-13~09-19"在 09-20 已经结束）算进来——两边都实测踩到。
    """
    start = act.start_dt
    if start is None:
        deadline = act.apply_deadline
        return deadline is not None and deadline.date() == day
    end = getattr(act, "end_dt", None) or start
    return start.date() <= day <= end.date()


def _nearest_weekday(today: date, index: int) -> date:
    """最近的"周 index"（含今天；已过去则算下一周）。"""
    monday = today - timedelta(days=today.isoweekday() - 1)
    target = monday + timedelta(days=index - 1)
    if target < today:
        target += timedelta(days=7)
    return target


def _in_window(act, window: str, now: datetime) -> bool | None:
    """时间窗过滤：返回 None 表示无窗口信息不过滤。

    顺序**必须**是：今天/明天/后天 → 周末 → **具体星期** → 即将截止 → 本周。
    实测坑（2026-09-18）：原来只有「本周/这周」那种宽窗，而 `"这周" in "这周日"` 为真 →
    问"这周日"会把**整周**活动都算命中，卡片于是把周六活动当成周日的推荐给了用户。
    """
    if not window:
        return None
    w = window.strip()
    explicit = re.fullmatch(r"(?:(20\d{2})[-年])?(\d{1,2})[-月](\d{1,2})[日号]?", w)
    if explicit:
        try:
            return _covers_day(act, date(int(explicit.group(1) or _bj_today(now).year),
                                         int(explicit.group(2)), int(explicit.group(3))))
        except ValueError:
            return False
    deadline = act.apply_deadline
    today = _bj_today(now).date()
    if "今日" in w or "今天" in w:
        return _covers_day(act, today)
    if "明天" in w:
        return _covers_day(act, today + timedelta(days=1))
    if "后天" in w:
        return _covers_day(act, today + timedelta(days=2))
    if "周末" in w:
        return _covers_day(act, _nearest_weekday(today, 6)) or _covers_day(act, _nearest_weekday(today, 7))
    m_day = re.search(r"(?:周|星期)([一二三四五六日天])", w)
    if m_day:
        index = _WEEKDAY_INDEX[m_day.group(1)]
        target = _nearest_weekday(today, index)
        if "下周" in w:
            target += timedelta(days=7)
        return _covers_day(act, target)
    if "截止" in w or "快" in w:  # 即将截止（3 天内）
        if deadline is None:
            return False
        return 0 <= (deadline - now).total_seconds() <= 3 * 86400
    if "本周" in w or "这周" in w or "本周内" in w:
        monday = today - timedelta(days=today.isoweekday() - 1)
        return any(_covers_day(act, monday + timedelta(days=offset)) for offset in range(7))
    return None


def _activity_window_label(window: str, now: datetime) -> str:
    """时间窗 → 人话标签："周日" → "周日（2026-09-20）"，用于卡片标题与正文。"""
    w = str(window or "").strip()
    if not w:
        return ""
    today = _bj_today(now).date()
    if "今日" in w or "今天" in w:
        return f"今天（{today.isoformat()}）"
    if "明天" in w:
        return f"明天（{(today + timedelta(days=1)).isoformat()}）"
    if "后天" in w:
        return f"后天（{(today + timedelta(days=2)).isoformat()}）"
    m_day = re.search(r"(?:周|星期)([一二三四五六日天])", w)
    if m_day:
        index = _WEEKDAY_INDEX[m_day.group(1)]
        day = _nearest_weekday(today, index)
        if "下周" in w:
            day = day + timedelta(days=7)
        name = "周日" if index == 7 else f"周{'一二三四五六'[index - 1]}"
        if "下周" in w:
            name = f"下{name}"
        return f"{name}（{day.isoformat()}）"
    if "周末" in w:
        return "本周末"
    if "本周" in w or "这周" in w:
        return "本周"
    if "截止" in w or "快" in w:
        return "即将截止（3 天内）"
    return w


# 活动返回条数安全上限。limit<=0 视为「全部」——实际条数受平台活动总量约束。
# 旧实现硬编码 min(limit, 20)：活动界面因此最多只能看到 20 条（2026-09-15 修）。
_ACTIVITY_LIMIT_CEILING = 500
_ACTIVITY_DEFAULT_LIMIT = 8


def _resolve_activity_limit(limit, total: int) -> int:
    """把 limit 解析为实际取用条数：**<=0 表示全部**，否则上限 _ACTIVITY_LIMIT_CEILING。

    返回 >=1 的整数，可直接用于切片与推荐器 top_n（切片对超出长度自动截断）。
    """
    if limit is None:
        limit = _ACTIVITY_DEFAULT_LIMIT  # 与函数签名默认值保持一致，避免显式 None 被当成「全部」
    try:
        n = int(limit)
    except (TypeError, ValueError):
        n = _ACTIVITY_DEFAULT_LIMIT
    if n <= 0:
        return max(1, int(total))
    return max(1, min(n, _ACTIVITY_LIMIT_CEILING))


@tool
def query_activities(keyword: str = "", category: str = "",
                     time_window: str = "", limit: int = _ACTIVITY_DEFAULT_LIMIT,
                     student_id: str = None, module: str = "") -> dict:
    """查询青春科大（第二课堂）当前可报名的活动列表（实时数据）。

    Args:
        keyword: 关键词，匹配活动名/简介/主办方（如 "讲座"、"辩论"、"志愿服务"）
        category: 分类过滤（如 "单次项目"、"系列项目"）
        time_window: 时间窗（"今天"/"明天"/"后天"/"周X"/"周末"/"本周"/"即将截止"）
        module: 五育模块过滤（d德/z智/t体/m美/l劳）
        limit: 返回条数上限（默认 8；**传 0 或负数表示返回全部**）
        student_id: 学号（登录用户自动注入）

    Returns:
        {"count": N, "activities": [...], "fetched_at": ...,
         "source": "实时数据（青春科大 young.ustc.edu.cn）"} 或 {"error": ...}
    """
    return _query_activities(keyword, category, time_window, limit, student_id, module)


def browse_activities(keyword="", category="", time_window="", limit=0, student_id=""):
    """Fast list path: recommendations and optional details must not block browsing."""
    return _query_activities(keyword, category, time_window, limit, student_id, rank=False, enrich=False)


def _query_activities(keyword="", category="", time_window="", limit=_ACTIVITY_DEFAULT_LIMIT,
                      student_id=None, module="", *, rank=True, enrich=True):
    from services.jw_session import current_client
    from services.young_session import YoungSessionError
    client = current_client()
    if client is not None:
        if student_id and student_id != client.student_id:
            return _outcome("auth_required", error="只能查询当前登录用户的活动", error_code="YOUNG_IDENTITY_MISMATCH")
        student_id = client.student_id
    try:
        acts, err = _fetch_enrolment_cached()
    except YoungSessionError as exc:
        return _young_error(exc)
    if acts is None:
        return _outcome("unavailable", error=err or "青春科大活动暂时不可用，请稍后重试。")

    source = ("实时数据（青春科大 young.ustc.edu.cn）" if not err
              else f"本地缓存（青春科大快照）——{err}")

    now = semester_now()
    kw = (keyword or "").strip().lower()
    cat = (category or "").strip()
    out = []
    for a in acts:
        if kw:
            hay = f"{a.name} {a.description} {a.organizer}".lower()
            if kw not in hay:
                continue
        if module and str(getattr(a, "module", "") or "").lower() != module.lower():
            continue
        if cat and cat not in (a.category or ""):
            continue
        keep = _in_window(a, time_window, now)
        if keep is False:
            continue
        out.append(a)

    # 2026-09-04 接线推荐引擎：紧迫度+课表空闲+热度+(登录)个性化 四因子 + MMR 多样性，
    # 全部推荐附带理由；推荐器失败/异常时回退原始顺序（降级不报错）
    reasons: dict[int, str] = {}
    if rank:
        try:
            from services.activity_recommender import FreeTimeMatcher, recommend

            matcher = None
            personal_profile = None
            if student_id:
                from services.service_container import ServiceContainer
                from services.activity_profile import get_profile
                db = ServiceContainer().db
                try:
                    matcher = FreeTimeMatcher.from_db(db, student_id)
                except Exception:  # noqa: BLE001 — 课表解析失败 → 空闲因子中性
                    matcher = None
                try:
                    personal_profile = get_profile(db, student_id)
                except Exception:  # noqa: BLE001 — 画像不可用 → 退回三因子
                    personal_profile = None

            ranked = recommend(
                out,
                matcher=matcher,
                now=now,
                top_n=_resolve_activity_limit(limit, len(out)),
                personal_profile=personal_profile,
            )
            if ranked:
                out = [item["activity"] for item in ranked]
                reasons = {id(item["activity"]): str(item.get("reason", "") or "") for item in ranked}
        except Exception as e:  # noqa: BLE001
            log.warning(f"活动推荐引擎异常，回退原始顺序: {type(e).__name__}")

    out = out[: _resolve_activity_limit(limit, len(out))]

    # 2026-09-02：展示集补全地点/联系人（仅实时模式；快照回退时 token 多已失效，详情接口同样不可用）
    if enrich and not err:
        try:
            out = _enrich_places(out)
        except YoungSessionError as exc:
            return _young_error(exc)

    try:
        fetched_at = _activity_fetched_at()
    except YoungSessionError as exc:
        return _young_error(exc)
    window_label = _activity_window_label(time_window, now) if time_window else ""
    if time_window and not out:
        # 窗口内没有命中：**不要**把别天的活动塞进卡片（实测用户问"周日"却拿到周六那批），
        # 如实说明并保留窗口标签，正文/卡片都能看出这是哪一天的结果
        return {
            **_outcome("empty"),
            "owner": {"student_id": student_id or ""},
            "count": 0,
            "total_enrolment": len(acts),
            "activities": [],
            "window": time_window,
            "window_label": window_label,
            "message": (
                f"{window_label or time_window}没有正在报名的活动"
                "（活动是陆续上架的，可以换个时间窗或过两天再看看）。"
            ),
            "fetched_at": fetched_at,
            "source": source,
        }

    return {
        **_outcome("ok" if out else "empty"),
        "owner": {"student_id": student_id or ""},
        "message": "" if out else "当前没有符合条件的可报名活动。",
        "count": len(out),
        "total_enrolment": len(acts),
        "window": time_window,
        "window_label": window_label,
        "activities": [{
            "id": a.id,
            "name": a.name,
            "organizer": a.organizer,
            "category": a.category,
            "module": getattr(a, "module", None),
            "start": a.start_time,
            "end": a.end_time,
            "apply_start": a.apply_start,
            "apply_end": a.apply_end,
            "place": a.place_info,
            "campus": a.xq,
            "contact": a.contact,
            "form": a.form,
            "people_num": a.people_num,
            "service_hour": a.service_hour,
            # 2026-09-17：清洗 HTML 且不再截断到 120 字（详情弹窗与卡片共用该字段；
            # 卡片的三行截断交给 CSS -webkit-line-clamp，自带省略号）
            "description": _plain_text(a.description),
            "reason": reasons.get(id(a), ""),
        } for a in out],
        "fetched_at": fetched_at,
        "source": source,
    }
