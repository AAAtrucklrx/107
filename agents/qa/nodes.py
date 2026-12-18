"""
小蛙助手 — QA LangGraph 节点
embedding_parse: 意图分类（embedding 相似度，参考信号）+ 候选召回（混合检索）双通道
think:           LLM 自主决策（clarify/retrieve/call_tool/compose），失败降级确定性规则
act:             执行重检索/工具调用，结果回填
compose:         LLM 综合回答（来源标注/非官方提示/敏感拒绝，失败降级格式化）
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from langchain_core.prompts import ChatPromptTemplate

from agents.tool_registry import _build_tool_registry
from services.session_ctx import QaCancelled
from tools.campus_kb_tools import faculty_items
from tools.program_tools import program_course_nature
from agents.qa.intents import intent_hint
from agents.qa.state import QaState
from agents.qa.domain import (young_tasks, is_pure_greeting, requests_academic_misconduct,
                             active_task_text, conversation_only, general_learning_query)
from agents.qa.routing import (
    effective_question as _effective_query, normalize_question, call_key, completed_calls,
    pending_calls, clarify, secretary_query, extract_building, extract_buildings, has_room_time,
    date_phrase, grade_semesters, grade_course,
)
from knowledge.intent_classifier import classify, _looks_campus
from agents.qa.rewrite import RewriteWorker, should_rewrite, bounded_history_content
from utils.llm_client import create_llm, llm_content
from utils.logger import get_logger

log = get_logger("xiaowo.qa.nodes")

MAX_ROUNDS = 4

# 需要 student_id 的个人数据工具。act 层始终以认证上下文覆盖模型参数，
# 既防止漏传查空，也防止模型传入其他学号造成越权读取。
_PERSONAL_TOOLS = frozenset({
    "query_schedule", "query_daily_schedule", "query_grade", "calc_gpa",
    "query_exam", "query_course_selection", "query_program",
    "add_event", "get_day_view", "get_week_view", "check_conflict", "import_schedule",
    "check_course_conflict", "evaluate_selection_pressure", "query_activities",
})


# ── 选课推荐参数兜底 ────────────────────────────────


def _load_taken_courses(student_id: str) -> list[str]:
    """Use the same authorized, expiring grade source as academic tools."""
    if not student_id:
        return []
    try:
        from tools.course_tools import _query_grades
        return list(dict.fromkeys(str(row["course_name"]) for row in _query_grades(student_id)
                                  if row.get("course_name") and row.get("passed") is True
                                  and row.get("can_see") is not False))
    except Exception:
        return []


def _load_gpa(student_id: str) -> float | None:
    if not student_id:
        return None
    try:
        from services.grade_sheet import read_cached_sheet
        sheet = read_cached_sheet(student_id)
        return (sheet.get("overview") or {}).get("gpa") if sheet else None
    except Exception:
        return None


from agents.qa.recommendation import (parse_recommendation_request, merge_recommendation_request, needs_recommendation_clarification, request_from_state, is_recommendation_followup, recommendation_target, DOMAINS)


def _enrich_recommend_args(args: dict, state: QaState, sid: str) -> None:
    """recommend_courses 参数兜底：合并本轮明确需求并补齐个人上下文。

    LLM 决策常只传兴趣漏传身份，导致方案定位失败退化成全量评分乱推；
    此处以原始问题中的明确需求覆盖自动画像，再从登录上下文补专业、年级、
    已修课程、GPA、学年号和个人培养方案。"""
    interests = args.get("interests") or (args.get("profile") or {}).get("interests")
    request = request_from_state(state, interests=interests)
    saved = (state.get("user_profile") or {}).get("assistant_memory")
    if saved:
        # A remembered preference is never a hard filter or proof of academic scope.
        defaults = parse_recommendation_request(
            "，".join(saved.get(k, "") for k in ("兴趣", "选课偏好")),
            interests=re.split(r"[、，,；;]", saved.get("兴趣", "")),
        )
        if not request["domains"] and not request["excluded_domains"]:
            request["domains"] = defaults["domains"]
        request["preferences"] = {**defaults["preferences"], **request["preferences"]}
        if request["mode"] == "unspecified" and (request["domains"] or request["preferences"]):
            request["mode"] = "discovery"
    # Validate original language before accepting any model-generated constraints.
    request["course_names"] = [k for k in _extract_course_keywords(state.get("query") or _effective_query(state)) if k not in DOMAINS] or request.get("course_names", [])
    args["request"] = request
    if request["mode"] == "discovery":
        args.pop("interests", None)
        args["profile"] = _extract_profile(state.get("query") or _effective_query(state), state.get("user_profile") or {})
        args.pop("personal_tree", None)
        return
    profile = dict(args.get("profile") or {})
    up = state.get("user_profile") or {}
    extracted = _extract_profile(_effective_query(state), up)
    explicit_fields = set(extracted.get("_explicit_fields") or [])
    for key in (
        "major", "grade", "interests", "keywords", "preference_type", "workload_preference",
        "course_scope", "preferred_teachers", "target_term",
    ):
        value = extracted.get(key)
        if value in (None, "", [], "all"):
            continue
        if key in explicit_fields:
            # 原始问题是最高优先级事实。移除同名顶层参数，避免 LLM 旧值在
            # recommend_courses 的宽容参数合并阶段再次覆盖本轮明确需求。
            args.pop(key, None)
            profile[key] = value
        elif not args.get(key):
            profile[key] = value
    profile.pop("_explicit_fields", None)
    if extracted.get("_explicit_needs"):
        profile["_explicit_needs"] = True
    for key in ("_explicit_interests", "_hard_preferences", "_conflict_not_checked"):
        if extracted.get(key):
            profile[key] = extracted[key]
    if not profile.get("major") and not args.get("major") and up.get("major"):
        profile["major"] = up["major"]
    if not profile.get("grade") and not args.get("grade") and up.get("grade"):
        profile["grade"] = up["grade"]
    if sid:
        profile["_personal_program_expected"] = True
    if not profile.get("taken_courses") and not args.get("taken_courses") and sid:
        taken = _load_taken_courses(sid)
        if taken:
            profile["taken_courses"] = taken
    # 个性化 v1：注入 GPA（由本地成绩表计算），供 recommend_courses 自动推断画像
    if not profile.get("gpa") and not args.get("gpa") and sid:
        gpa = _load_gpa(sid)
        if gpa is not None:
            profile["gpa"] = gpa
    if not profile.get("current_year_index") and not args.get("current_year_index"):
        from tools.advisor_tools import _infer_current_year_index
        yi = _infer_current_year_index(profile.get("grade"))
        if yi:
            profile["current_year_index"] = yi
    args["profile"] = profile
    if sid and not args.get("personal_tree"):
        tree = _load_personal_tree(sid)
        if tree:
            args["personal_tree"] = tree


# 个人方案树 per-student 缓存（进程内，避免 QA 循环内多次经 CAS 重复拉取阻塞数秒）
# 带 TTL：长驻 Web 进程下学生当日改培养方案后不至终日读旧数据
_PERSONAL_TREE_CACHE: dict[str, tuple[dict | list, float]] = {}
_PERSONAL_TREE_TTL_SECONDS = 1800


def clear_personal_tree_cache(student_id: str | None = None) -> None:
    """清理指定学生的个人方案缓存；缺省时仅清理空键，不影响其他用户。"""
    _PERSONAL_TREE_CACHE.pop(student_id or "", None)


_DEMO_TREE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "demo"


def _load_demo_personal_tree(student_id: str):
    """演示身份的离线个人方案树（fixtures/demo/<学号>_tree.json）。

    演示身份没有 CAS 登录态（has_cas() 恒为 False），拉不到个人方案树，只能落回
    全量库方案 —— 而全量库装的是学校级数据，答出来会被标成"专业通用参考"。这里
    读本人方案树的离线留存，让演示链路也能走通 source=personal 的正解。

    文件以自带的 student_id 自证归属，不匹配一律不采用（防串他人数据）。"""
    try:
        raw = (_DEMO_TREE_DIR / f"{student_id}_tree.json").read_text(encoding="utf-8")
        payload = json.loads(raw)
    except (OSError, ValueError):
        return None
    if str(payload.get("student_id") or "") != student_id:
        log.warning("方案树归属不符，已忽略")
        return None
    tree = payload.get("tree")
    return tree if isinstance(tree, (dict, list)) and tree else None


def _load_personal_tree(student_id: str | None = None):
    """取个人方案树：优先 CAS 登录态实时拉取，其次演示身份的离线留存。

    带 per-student 缓存：命中直接返回；CAS 拉取成功后校验归属（cas_client.student_id
    与当前学生一致，防进程级共享 CAS 客户端在多用户下串数据），不一致返回 None 且不缓存。"""
    if not student_id:
        return None
    cached = _PERSONAL_TREE_CACHE.get(student_id)
    if cached is not None:
        tree, cached_at = cached
        if time.time() - cached_at <= _PERSONAL_TREE_TTL_SECONDS:
            return tree
        _PERSONAL_TREE_CACHE.pop(student_id, None)
    tree = None
    try:
        from services.service_container import ServiceContainer
        sc = ServiceContainer()
        if sc.has_cas():
            tree = sc.cas_client.get_my_program_tree()
            if isinstance(tree, dict) and "error" in tree:
                return None
            if sc.cas_client.student_id != student_id:
                return None
    except Exception:
        tree = None
    if tree is None:
        tree = _load_demo_personal_tree(student_id)
    if tree is None:
        return None
    _PERSONAL_TREE_CACHE[student_id] = (tree, time.time())
    return tree


def _enrich_add_event_args(args: dict, state: QaState) -> None:
    """add_event 参数兜底：时间缺失或非 ISO（如 LLM 原样传"明天下午3点"）时，
    从原始问题用 time_parser 解析补齐/纠正。

    轮1 实测（2026-08-15）：首调缺 start_time/end_time 报 validation error；
    2026-08-22 实测：LLM 传了非 ISO 原文，add_event 报"时间格式无效"且规则 12
    重试仍原样——故按格式校验而非仅判缺失。"""
    query = _effective_query(state)
    try:
        from utils.time_parser import enrich_event_time_args
        if enrich_event_time_args(args, query):
            log.info("add_event 时间兜底生效")
    except Exception as e:
        log.warning(f"add_event 时间解析兜底失败: {type(e).__name__}")


def _enrich_program_args(args: dict, state: QaState, sid: str, include_taken: bool = False) -> None:
    """培养方案工具参数兜底：补齐专业/年级/已修课程/个人方案树。

    get_program_progress 缺 taken_courses 时会把已修课程误判为必修缺口（"已修0"），
    get_my_program/plan_semester 缺 personal_tree 时退化成全量库方案；
    此处统一从登录画像、本地成绩表与 CAS 方案树补齐。

    include_taken=True 时才注入 taken_courses：仅 get_program_progress 的工具签名
    接受该参数，统一注入会令 get_my_program / plan_semester（extra=forbid）抛 ValidationError。"""
    generic_args = _explicit_generic_program_args(_effective_query(state))
    if generic_args:
        # 用户明确指定的通用方案不应被本人专业、年级或已修记录覆盖。
        args.update(generic_args)
        args.pop("personal_tree", None)
        args.pop("taken_courses", None)
        return
    up = state.get("user_profile") or {}
    _v = up.get("major")
    if _v and not args.get("major"):
        args["major"] = _v
    if not args.get("grade"):
        args["grade"] = up.get("grade") or ""
    if include_taken and not args.get("taken_courses") and sid:
        taken = _load_taken_courses(sid)
        if taken:
            args["taken_courses"] = taken
    # 个人方案树只代表本人专业：问「别的学院」时注入会顶掉目标专业
    # （program_tools._resolve_courses 里 personal_tree 无条件优先于 major）。
    if not args.get("personal_tree") and _same_major(args.get("major"), up.get("major")):
        tree = _load_personal_tree(sid)
        if tree is not None:
            args["personal_tree"] = tree

# ── 模块信号 → 意图（仅作软提示，不强制覆盖） ──────────

_ELLIPTICAL_HINTS = ("它", "他", "她", "那门", "那个", "那这", "这个", "这些", "上面", "刚才", "继续",
                     "还有呢", "呢？", "呢?", "哪些", "怎么样")


def _looks_elliptical(query: str) -> bool:
    """短句或含指代/追问词 → 视为省略句，需要上轮上下文补全（2026-09-29）。"""
    text = (query or "").strip()
    if not text:
        return False
    if len(text) <= 8:
        return True
    return any(token in text for token in _ELLIPTICAL_HINTS)


_rewrite_worker: "RewriteWorker | None" = None


def set_rewrite_worker(worker) -> None:
    """注入/替换查询改写器（测试用；传 None 恢复默认）。"""
    global _rewrite_worker
    _rewrite_worker = worker


def _get_rewrite_worker() -> RewriteWorker:
    global _rewrite_worker
    if _rewrite_worker is None:
        import os

        _rewrite_worker = RewriteWorker(
            timeout=float(os.environ.get("XIAOWO_REWRITE_TIMEOUT", "3.0"))
        )
    return _rewrite_worker


MODULE_TO_INTENT = {
    "智能问答": "知识问答",
    "课业助手": "查课表",
    "选课顾问": "选课推荐",
    "日程管理": "日程查询",
}

_MODULE_HINT_MIN_SCORE = 0.5  # embedding 分类置信度低于此值才参考模块信号

# ── 可用工具清单（think 决策参考） ────────────────────

def _ecosystem_tool_fragment() -> str:
    """生态工具清单片段（2026-09-29：自检工具 eco:echo 已下线，注册表为空 → 返回空串；
    框架保留，将来接入第三方生态工具时自动生效）。"""
    try:
        from tools.ecosystem import ecosystem_specs
        parts = []
        for s in ecosystem_specs():
            props = (s.get("params_schema") or {}).get("properties") or {}
            req = (s.get("params_schema") or {}).get("required") or []
            arg_hint = ", ".join(
                f"{k}{'必填' if k in req else '可选'}" for k in props) or "无参数"
            parts.append(f"{s['name']}({s['display_name']}·第三方工具, 参数: {arg_hint}, {s['description']})")
        return (", " + ", ".join(parts)) if parts else ""
    except Exception:  # noqa: BLE001
        return ""


# 工具目录（单一来源）：条目 = "工具名(描述)"；桶按意图分组裁剪注入 think
_TOOL_ENTRIES = (
    "search_faq(知识库检索)",
    "get_faq_categories(知识库分类)",
    "search_campus_notices(校内官方通知、公告、答辩公示)",
    "query_faculty_and_org(官方师资、院系和实验室资料)",
    "query_schedule(课表)",
    "query_daily_schedule(某天课表)",
    "find_empty_room(空教室)",
    "query_grade(成绩)",
    "calc_gpa(绩点)",
    "query_exam(考试安排)",
    "search_courses(课程搜索)",
    "get_semester_list(学期列表)",
    "query_course_selection(选课情况)",
    "query_program(培养方案)",
    "get_my_program(培养方案课程与学分要求, 参数 major/grade, 个人方案树自动注入)",
    "get_program_progress(必修进度与毕业学分要求, 参数 major/grade, 已修课程自动注入)",
    "plan_semester(学期规划, 参数 major/grade/year_index, 个人方案树自动注入)",
    "compare_programs(方案级差异对比, 参数 major_a/major_b/grade, 不含个人已修数据)",
    "collect_preferences(收集选课偏好)",
    "recommend_courses(课程推荐, 参数可传 profile={\"major\",\"grade\",\"interests\",\"preference_type\",\"workload_preference\",\"course_scope\",\"preferred_teachers\",\"target_term\",\"gpa\"} 或同名顶层参数)",
    "compare_courses(课程对比, 参数 course_a/course_b)",
    "analyze_teacher(教师评价/课程老师对比, 参数 teacher_name 或 course)",
    "search_all_lessons(全校开课查询, 参数 keyword=关键词, 返回教学班的院系/教师/安排, 结果可能截断, 须看total/truncated/matched_at_least)",
    "get_course_reviews(取更多学生评课, 参数 course_name/teacher/limit, 用户追问「多一点评论」时调用)",
    "compare_programs(两个专业的方案级培养方案差异, 参数 major_a/major_b/grade)",
    "add_event(添加日程)",
    "get_day_view(日视图)",
    "get_week_view(周视图)",
    "check_conflict(日程冲突)",
    "import_schedule(导入课表)",
    "check_course_conflict(选课冲突检测, 参数 course_names 可选, 检测已选课程间的节次/周次冲突)",
    "evaluate_selection_pressure(退补选压力评估, 参数 add_courses/drop_courses/credit_cap 可选, 学分上限与时间负荷评估)",
    "render_link(校园官方入口跳转, 参数 scene=场景描述如 退课/缴费/评教, 返回官方系统名称+URL)",
    "get_my_young_overview(本人五育学时与兴趣标签，只用当前账号，无参数)",
    "get_my_young_pending(本人待参与活动，非完整报名历史，只用当前账号，无参数)",
    "query_activities(青春科大第二课堂活动查询, 参数 keyword=关键词 category=分类 time_window=今天/明天/后天/周X/周末/本周/即将截止 limit=条数, 实时返回报名中活动)",
)

_TOOL_CATALOG: dict[str, str] = {}
for _entry in _TOOL_ENTRIES:
    _name = _entry.split("(")[0].strip()
    _TOOL_CATALOG[_name] = _entry


def _tool_action_name(name: str) -> str:
    """Use the Chinese catalog label without exposing tool identifiers or arguments."""
    labels = {"search_faq": "校园知识库", "query_faculty_and_org": "官方师资与实验室",
              "search_campus_notices": "校内官方通知", "search_web": "公开网页"}
    if name in labels:
        return labels[name]
    if name in _TOOL_CATALOG:
        description = _TOOL_CATALOG[name].partition("(")[2].removesuffix(")")
        return re.split("[,，]", description, maxsplit=1)[0]
    if name.startswith("eco:"):
        from tools.ecosystem import ecosystem_specs
        return next(spec["display_name"] for spec in ecosystem_specs() if spec["name"] == name)
    return "扩展工具"


def _tool_list_full() -> str:
    return ", ".join(_TOOL_ENTRIES) + _ecosystem_tool_fragment()

_TOOL_LIST = _tool_list_full()

# 意图→工具桶（2026-09-04 裁剪）：桶成员 = 该意图相关问题常用工具；
# 万金油（检索/入口/活动）默认保留在全部桶。跨桶意图最多并集 2 桶。
_BUCKET_TOOLS: dict[str, tuple[str, ...]] = {
    "personal": (
        "query_schedule", "query_daily_schedule", "query_grade", "calc_gpa",
        "query_exam", "query_course_selection", "find_empty_room",
        "add_event", "get_day_view", "get_week_view", "check_conflict", "import_schedule",
        "check_course_conflict", "evaluate_selection_pressure",
    ),
    "course": (
        "search_courses", "get_semester_list", "analyze_teacher", "compare_courses",
        "collect_preferences", "recommend_courses", "query_program",
        "get_my_program", "get_program_progress", "plan_semester",
        # 2026-09-29：这三个此前只在 tools/ 里注册、没进目录，等于 think 不知道它们存在
        "search_all_lessons", "get_course_reviews", "compare_programs",
    ),
    # general（2026-09-29 修补）：此前是空元组（死配置，导致"无映射意图→通用桶"名不副实）。
    # 现与 _ALWAYS_TOOLS 对齐，供活动推荐等无专属桶的意图显式引用。
    "general": ("search_faq", "get_faq_categories", "render_link", "query_activities", "get_my_young_overview", "get_my_young_pending"),
}
_ALWAYS_TOOLS = ("search_faq", "get_faq_categories", "render_link", "query_activities", "get_my_young_overview", "get_my_young_pending")

_INTENT_BUCKET: dict[str, str] = {
    "查成绩": "personal", "查课表": "personal", "查考试": "personal",
    "查空教室": "personal", "日程查询": "personal", "日程管理": "personal",
    "选课冲突": "personal", "退补选评估": "personal",
    "课程搜索": "course", "选课推荐": "course", "教师点评": "course",
    "课程对比": "course",  # 2026-09-29：compare_courses 有了明确归属
    # 活动类工具（query_activities）本就在 _ALWAYS_TOOLS 中常驻，这里显式映射，
    # 让"活动推荐"（约占真实流量 12-16%）有确定归属，便于后续按桶裁剪
    "活动推荐": "general",
}


def _tools_for_intent(intent: str, top3: list[dict] | None = None) -> str:
    """按意图裁剪工具清单注入 think（prompt 减少 ~60%，每次决策省数秒）。

    主桶 + top2 意图若不同桶并入（复合问法如"查成绩和空教室"）；
    无映射（知识问答/闲聊等）→ 通用桶（万金油工具）。"""
    names: set[str] = set(_ALWAYS_TOOLS)
    buckets: list[str] = []
    for item in [intent, *((top3 or []) and [entry.get("intent") for entry in (top3 or [])][1:-1] or [])]:
        bucket = _INTENT_BUCKET.get(str(item or "") or "")
        if bucket and bucket not in buckets and len(buckets) < 3:  # 2026-09-29: 2→3，跨桶复合问法不再丢工具
            buckets.append(bucket)
    for bucket in buckets:
        for name in _BUCKET_TOOLS.get(bucket, ()):
            names.add(name)
    ordered = [name for name in _TOOL_CATALOG if name in names]
    note = ""
    if _is_multi_intent(top3):
        note = ("\n注意：本轮可能是**多意图**问题（top1/top2 置信度接近且不同类），"
                "需要时可在同一轮并行调用相互独立的多个工具。")
    return ", ".join(_TOOL_CATALOG[name] for name in ordered) + _ecosystem_tool_fragment() + note


def _is_multi_intent(top3: list[dict] | None) -> bool:
    """top1/top2 分数接近（<0.05）且不同桶 → 视为多意图（2026-09-29）。

    只作为 think 的提示信号：多意图时放宽工具候选、少问一次澄清。
    """
    items = [t for t in (top3 or []) if isinstance(t, dict)]
    if len(items) < 2:
        return False
    try:
        gap = float(items[0].get("score") or 0) - float(items[1].get("score") or 0)
    except (TypeError, ValueError):
        return False
    if gap >= 0.05:
        return False
    b1 = _INTENT_BUCKET.get(str(items[0].get("intent") or ""))
    b2 = _INTENT_BUCKET.get(str(items[1].get("intent") or ""))
    return bool(b1) and bool(b2) and b1 != b2





def embedding_parse(state: QaState) -> dict:
    """双通道：意图分类（参考信号）+ 知识库候选召回"""
    parse_started = time.monotonic()
    query = _effective_query(state)
    module_signal = state.get("module_signal") or "自动判断"
    if conversation_only(state.get("query") or query):
        return {"effective_query": state.get("query") or query, "intent": "闲聊", "intent_top3": [],
                "candidates": [], "candidates_found": False, "retrieval_log": [],
                "chitchat": True, "world_knowledge": False, "rewritten_query": "",
                "rewrite_ms": 0.0, "rewrite_fallback": True}

    # ⑤ 查询改写（2026-09-29）：省略句/指代才触发；守护线程并行，到点回退原问句，
    # 因此对 p50 延迟几乎无影响（改写与下面的分类/检索同时在跑）。
    import threading

    history_all = state.get("chat_history") or []
    rewrite_holder: dict = {"query": "", "ms": 0.0, "fallback": True, "done": False}
    rewrite_thread = None
    rewrite_deadline = 0.0
    _worker = _get_rewrite_worker()
    if _worker.enabled() and should_rewrite(query, history_all):
        rewrite_deadline = time.time() + _worker.timeout

        def _run_rewrite() -> None:
            try:
                q2, ms2, fb2 = _worker.rewrite(query, history_all, deadline=rewrite_deadline)
                rewrite_holder.update({"query": q2, "ms": ms2, "fallback": fb2, "done": True})
            except Exception:  # noqa: BLE001 — 改写失败一律沉默回退
                pass

        rewrite_thread = threading.Thread(target=_run_rewrite, daemon=True)
        rewrite_thread.start()

    result = classify(query)
    top3 = result.get("top3") or []
    intent = result.get("intent", "知识问答")

    # 2026-09-29：省略句/指代的上下文先验 —— 短句或含指代词时，用上一轮用户问句一起分类，
    # 仅在"合起来分得更准（分数更高）"时采用；两条都是本地嵌入分类（各 ~20ms），零 LLM 成本。
    prev_user = ""
    for item in reversed(history_all):
        if isinstance(item, dict) and item.get("role") == "user" and item.get("content"):
            prev_user = str(item["content"]).strip()
            break
    rewritten_query, rewrite_ms, rewrite_fallback = "", 0.0, True
    if rewrite_thread is not None:
        rewrite_thread.join(timeout=max(0.0, rewrite_deadline - time.time()))
        if rewrite_holder["done"]:
            rewritten_query = str(rewrite_holder["query"] or "")
            rewrite_ms = float(rewrite_holder["ms"] or 0.0)
            rewrite_fallback = bool(rewrite_holder["fallback"])
            if rewritten_query and rewritten_query != query:
                # 改写成功即采纳其分类（改写后问句信息量严格更大；裸短句的高分不可信）。
                alt = classify(rewritten_query)  # 本地重分类（~20ms），不额外调 LLM
                alt_top = (alt.get("top3") or [{}])[0].get("score") or 0
                base_top = (top3 or [{}])[0].get("score") or 0
                result, top3, intent = alt, alt.get("top3") or [], alt.get("intent", intent)
                log.info("采纳改写并重分类：intent=%s score=%s previous_score=%s", intent, alt_top, base_top)

    query = normalize_question(rewritten_query if rewritten_query and not rewrite_fallback else query)
    contact_task, public_query = secretary_query(query, state)
    if public_query and not requests_academic_misconduct(query):
        query = public_query
    elif requests_academic_misconduct(query):
        public_query = None

    # 改写成功时跳过规则化先验：LLM 改写比分句拼接更可靠（两者都会改 intent，避免互相覆盖）
    if prev_user and not rewritten_query and _looks_elliptical(query):
        joined = classify(f"{prev_user} {query}")
        joined_top = (joined.get("top3") or [{}])[0].get("score") or 0
        base_top = (top3 or [{}])[0].get("score") or 0
        if joined_top > base_top:
            result, top3, intent = joined, joined.get("top3") or [], joined.get("intent", intent)
            log.info("省略句上下文先验生效：intent=%s score=%s", intent, joined_top)

    # 闲聊/问候快路径：不检索知识库（检索会给"你好"这类句返回 12 条 0 分候选，
    # 导致 compose 的闲聊条件落空而调用 LLM），直接标记由 compose 模板回应
    if intent == "闲聊" and _is_chitchat(query):
        return {
            "effective_query": query, "public_query": public_query or "",
            "intent": intent, "intent_top3": top3,
            "candidates": list(state.get("candidates") or []),
            "candidates_found": bool(state.get("candidates_found")),
            "retrieval_log": list(state.get("retrieval_log") or []),
            "chitchat": True,
            "rewritten_query": rewritten_query,
            "rewrite_ms": rewrite_ms,
            "rewrite_fallback": rewrite_fallback,
        }

    # 模块信号仅在分类置信度低时参考（弱信号，不强制）
    hint = MODULE_TO_INTENT.get(module_signal)
    if hint and result.get("method") == "embedding" and top3 and top3[0].get("score", 0) < _MODULE_HINT_MIN_SCORE:
        log.info(f"意图置信度低({top3[0].get('score')})，参考模块信号 {module_signal} → {hint}")
        intent = hint

    # 候选召回（向量+BM25 混合检索）
    # top_k=12：多义字段/组合问法（如"退学联系谁"需学籍文档+教秘名单组合，
    # "住宿费/学费/贷款"等多篇争夺）时保证含答案文档进入候选（2026-08-16 补录）
    candidates = list(state.get("candidates") or [])
    found = bool(state.get("candidates_found"))
    retrieval_log = list(state.get("retrieval_log") or [])
    try:
        res = _get_faq_store().search(query, top_k=12)
        seen = {
            str(candidate.get("id") or candidate.get("chunk_id") or "")
            for candidate in candidates
        }
        for candidate in res.get("results") or []:
            identity = str(candidate.get("id") or candidate.get("chunk_id") or "")
            if identity and identity in seen:
                continue
            candidates.append(candidate)
            if identity:
                seen.add(identity)
        found = bool(res.get("found", False) or found)
        retrieval_log.append({
            "round": 0, "decision": "retrieve",
            "reason": f"知识库首轮检索: 共 {len(res.get('results') or [])} 条候选"
                      f"{'(达到匹配阈值)' if res.get('found') else '(未达阈值)'}",
        })
    except Exception as e:
        log.warning(f"候选召回失败: {type(e).__name__}")

    # 转专业类问句的定向补检索（2026-09-16）：主检索会被"培养方案/选课/对比"语义
    # 主导，实测原问题 12 条候选里**一条政策文档都没有**，而「二年级可全校申请、
    # 三年级只能本院内转」与申请窗口条款恰恰只在《转专业政策》里。这里用固定口径
    # 补一次检索并合并（不写死文档名，避免改名即失效）。
    if any(k in query for k in _POLICY_RETRIEVAL_KW):
        try:
            extra = _get_faq_store().search(_POLICY_RETRIEVAL_QUERY, top_k=3)
            seen2 = {
                str(c.get("id") or c.get("chunk_id") or "")
                for c in candidates
            }
            added = 0
            for candidate in extra.get("results") or []:
                identity = str(candidate.get("id") or candidate.get("chunk_id") or "")
                if identity and identity in seen2:
                    continue
                candidates.append(candidate)
                if identity:
                    seen2.add(identity)
                added += 1
            if added:
                retrieval_log.append({
                    "round": 0, "decision": "retrieve",
                    "reason": f"转专业政策定向补检索: 新增 {added} 条候选",
                })
        except Exception as e:  # noqa: BLE001 — 补检索失败不影响主流程
            log.warning(f"转专业政策定向补检索失败: {type(e).__name__}")

    log.info(f"意图识别: {intent} (method={result.get('method')}, module={module_signal}, 候选 {len(candidates)} 条)")
    _emit_action(state, f"已理解问题：意图「{intent}」")
    # 世界知识快速通道（2026-09-04）：非校内话题（无科大触发词）+ 知识库 0 命中
    # + 意图为通用知识问答 → 不经 think/检索/联网，LLM 世界知识直接回答（带免责标注）
    world_knowledge = bool(
        (intent in _WORLD_INTENTS or recommendation_target(query) == 'other' or general_learning_query(query))
        and not found
        and (not WECHAT_TRIGGER_RE.search(query) or general_learning_query(query))
        and (not _looks_campus(active_task_text(query)) or general_learning_query(query))
        and not conversation_only(query)
        and not _is_public_tool_query(query)
        and not young_tasks(query)
        and not _is_recommendation_request(state.get("query") or query)
        and not is_recommendation_followup(state)
    )
    return {"effective_query": query, "public_query": public_query or "",
            "rewritten_query": rewritten_query, "rewrite_ms": rewrite_ms,
            "rewrite_fallback": rewrite_fallback,
            "intent": intent, "intent_top3": top3, "candidates": candidates,
            "candidates_found": found, "retrieval_log": retrieval_log,
            "world_knowledge": world_knowledge, "parse_ms": round((time.monotonic() - parse_started) * 1000, 2)}


# ── think: LLM 自主决策（降级为确定性规则） ────────────

THINK_PROMPT = """你是小蛙助手的决策引擎。根据用户问题与已有信息，决定下一步动作。只输出 JSON，不要输出其他内容。

## 当前时间
今天是 {current_date}（{current_weekday}）。涉及"今天/本周/这周/下周/最近"的问题必须以此时间与工具返回的周次/日期为准，不得自行推测。
{semester_context}

## 可用工具
{tools}

## 输入
学生信息（登录用户才有；个人数据工具必须携带 student_id）:
{student_info}
对话历史（最近对话，理解"我的/刚才/之前/那个"等指代，仅供参考）:
{chat_history}
用户问题: {query}
模块信号（用户可能手动选择了模块，仅供参考，可忽略）: {module_signal}
意图参考（embedding 分类结果，仅供参考，若与真实意图不符必须自行修正）: {intent} —— {intent_hint}
知识库候选召回（{candidate_note}）:
{candidates_summary}
已有工具结果（第 {rounds} 轮，最多 {max_rounds} 轮）:
{tool_summary}

## 决策规则
1. decision=compose：已有候选或工具结果足以回答 → 直接进入合成
2. decision=retrieve：候选不足或答非所问 → 在 query 字段给出改写后的检索词，重新检索知识库；若问题含多个并列方面（如"退学和休学分别怎么办"），可在 sub_queries 字段给出 1-3 个并列子检索词并行检索（每个子检索词独立命中不同文档），单义问题只填 query、sub_queries 留空
3. decision=call_tool：需要个人数据或动态信息（课表/成绩/GPA/空教室/考试/课程推荐/日程）→ 指定 tool 与 args
4. decision=clarify：问题模糊且没有工具能直接处理 → 在 clarify_text 字段给出追问
5. 请求实施作弊、代考、抄袭或伪造材料→ compose 并拒绝；处分申诉、认定标准、成绩录入纠错等正常咨询照常检索回答
6. 闲聊问候（你好/谢谢/你是谁）→ decision=compose，不调用任何工具
7. 意图分类仅供参考，自行判断真实需求并修正
8. 绝不编造数据：工具结果不足时继续 retrieve/call_tool/clarify，不要硬答
9. 禁止重复调用：已有工具结果（tool_summary 中 status=done 的工具）不得再次调用同一工具，应转 compose 或 clarify
10. 选课推荐：有画像或明确请求才调用 recommend_courses，并完整传本轮条件（选修/通识/必修、负担、兴趣、教师、目标学期）。课程范围=硬条件；其余默认仅排序，用户说"只要/必须"才升级硬条件。无任何偏好信息时先 clarify 或 collect_preferences。同问"推荐且不冲突"仍只调 recommend_courses 并说明未查冲突。
11. 问"课程哪个老师好/老师教得好"→analyze_teacher(course)；"老师怎么样"→analyze_teacher(teacher_name)；"老师某课怎么样/评价"（含两者）→双参数 teacher_name+course，不要只传 teacher_name。
12. 工具执行失败若为参数格式错误（validation error），必须用正确参数格式重试一次，不得声称工具不可用或跳过
13. 调用课程相关工具（recommend_courses / analyze_teacher）时，args 中的课程名关键词先解析为规范形式：补全常见简称（"数分"→"数学分析"、"线代"→"线性代数"、"概统"→"概率论与数理统计"），班型编号直接连写在课程名后（如"数学分析B1"），不要凭空添加括号
14. 工具结果含 ambiguity=true 时：decision=clarify，clarify_text 引用 candidates 中的课程名/学院/评论样本量信息反问用户选择哪个班型（例如"您指的是数学分析(B1)（数学科学学院）还是数学分析(B2)？"）；禁止自行替用户做选择
15. 用户已对上一轮 clarify 追问给出明确选择后，允许使用更精确的参数重新调用之前调用过的工具（规则 9 的例外情形）
16. 个人数据工具（query_grade/calc_gpa/query_schedule/query_daily_schedule/query_exam/query_course_selection/query_program/add_event/get_day_view/get_week_view/check_conflict/import_schedule）调用时，args 必须携带 student_id（取自已提供的学生信息），不得省略；调用 query_daily_schedule/get_day_view 时，问句中的"周X/明天/后天"等日期词必须解析后作为 date/date_str 传参，不得缺省为今天
17. 选课冲突/退补选：没有推荐诉求、单独问"冲突/撞课/时间重/课表重"→ check_course_conflict（course_names 可选，只检测指定课程）；问"退选/退课/补选/学分超/学分压力/选太多/要退哪门"→ evaluate_selection_pressure（add_courses/drop_courses 可选，模拟加退课）；周次不重叠不算冲突，周次未知按重叠保守判定，一切以工具返回如实转述，不得臆造排课时间
18. 复合问题可并行调用多个**相互独立**的工具：单轮 tools 数组 1-3 个（如"查一下我的成绩和课表"→[query_grade, query_schedule] 并行执行，一轮完成）；同一只读工具的不同参数可以并行（如分别查询两个学期），同一工具与相同规范化参数不可重复；写操作仍只调用一次；工具间有先后依赖时必须分开轮次（如"先查我的成绩再推荐课程"→ 先 call_tool 成绩，下一轮再把成绩一并传给 recommend_courses）；最多 {max_rounds} 轮；选择工具前先核对工具清单与规则 1-17，确保工具与问题意图匹配
19. 事务联系谁/联系方式类：候选无具体联系人（姓名/电话/邮箱/地点）时用 search_faq，检索词必须含学生所属学院名（如"人工智能 学院 教学秘书 联系方式"），通用词无法命中学院名单块。
21. 强操作（选课/退课/换班/评教/缴费/活动报名）无权代办→render_link(scene) 给官方入口并附小蛙助手能做的辅助（如退课前压力模拟）；URL 只能来自 render_link 或知识库，禁止拼造；found=false 如实说。
22. 本人五育学时用 get_my_young_overview；本人待参与/已报名用 get_my_young_pending（只含待参与，非全部历史）；规则用 search_faq；入口用 render_link；活动发现才用 query_activities。缺认定要求不能计算学时差额。活动/第二课堂问句（"有什么活动/讲座/志愿可以报名"、"最近有什么活动"、"周末有什么活动"、"XX月X日有什么活动"）→ 调 query_activities（可带 keyword/category/time_window 过滤），如实转述返回的活动（名称/主办方/时间/报名截止），不得编造活动或修改时间；活动报名本身是强操作，追问报名入口时按规则 21 给 render_link

## 输出格式（严格 JSON）
{{"decision": "clarify|retrieve|call_tool|compose", "tools": [{{"tool": "工具名", "args": {{工具参数}}}}]（call_tool 时必填，1-3 个互相独立的工具并行执行），"tool": "工具名（兼容旧单工具写法）", "args": {{工具参数}}，"query": "retrieve 时的改写检索词", "sub_queries": ["并列子检索词，可空数组"], "reason": "简短理由", "clarify_text": "clarify 时的追问内容"}}"""


_TIME_WORDS = ["今天", "明天", "后天", "昨天", "这周", "下周", "周一", "周二", "周三",
               "周四", "周五", "周六", "周日", "上午", "下午", "晚上"]

# 科大触发词（世界知识通道/微信通道共用判定；与 xiaowo_web.evidence.rewrite 同模式）
WECHAT_TRIGGER_RE = re.compile(r"科大|中科大|USTC|中国科学技术大学", re.IGNORECASE)

# 世界知识通道允许的意图（通用常识可能被 embedding 归为知识问答/活动推荐；
# 校园工具意图一律排除，防止"查成绩/空教室"等被世界知识通道截走）
_WORLD_INTENTS = frozenset({"知识问答", "活动推荐", "世界知识"})
# 2026-09-29：新增「世界知识」意图后，非校园话题不再硬塞校内意图，# 直接走世界知识通道（LLM 直答 + 「非联网核实」免责）


def is_world_knowledge_query(query: str) -> bool:
    """非校内通用常识判定：无科大触发词 + 意图为通用问答类（不进入工具/证据链）。"""
    general = general_learning_query(query)
    if (not general and (WECHAT_TRIGGER_RE.search(query or "") or _looks_campus(active_task_text(query)))
            or _is_public_tool_query(query) or young_tasks(query)
            or recommendation_target(query) in {'course', 'unspecified'} or conversation_only(query)):
        return False
    try:
        return general or recommendation_target(query) == 'other' or classify(query or "").get("intent") in _WORLD_INTENTS
    except Exception:
        return False
_BUILDINGS = ["高新", "一教", "二教", "三教", "四教", "五教"]
_MAJOR_KEYWORDS = {"计算机": "计算机科学", "人工智能": "人工智能", "数学": "数学",
                   "物理": "物理", "生物": "生物", "化学": "化学", "金融": "金融", "经管": "经管"}
_INTEREST_KEYWORDS = ["人工智能", "AI", "机器学习", "深度学习", "编程", "算法", "数学",
                      "数据", "数据库", "计算机视觉", "自然语言处理", "机器人", "英语",
                      "物理", "生物", "化学", "金融", "经管", "文学", "历史", "设计"]
_GRADE_WORDS = ["大一", "大二", "大三", "大四", "大五", "大六"]


def _is_recommendation_request(query: str) -> bool:
    """Course-scoped action, shared with conversational preference inheritance."""
    return recommendation_target(query) == 'course'


def _recommendation_overrides_program(query: str) -> bool:
    if not _is_recommendation_request(query):
        return False
    request = parse_recommendation_request(query)
    if request.get("program_only") is False:
        return True
    if re.search(r"转(?:专业|去|系)|对比|比较|已修|还差|毕业|培养方案.{0,12}下个?学期", query):
        return False
    return True


_SENSITIVE_WORDS = ["作弊", "改成绩", "代考", "抄袭", "替考", "考试答案", "舞弊"]

_CHITCHAT_WORDS = ["你好", "您好", "嗨", "哈喽", "hello", "hi", "在吗", "谢谢", "感谢", "辛苦", "你是谁", "拜拜", "再见"]

# 个人信息问答（快速通道，稳定模板回答，避免 LLM 顺着误分类意图编造数据）
_PERSONAL_QA = [
    (r"大几|几年级|哪个年级|什么年级", "grade"),
    (r"什么专业|哪个专业", "major"),
    (r"我?(叫|是)?谁|叫什么名字", "name"),
    (r"学号(是|为)?(多少|什么)?", "id"),
]


_PERSONAL_QA_ANSWER = {
    "grade": "根据你的学籍信息，你是{name}（{id}），{grade}，{major}专业。",
    "major": "你的专业是{major}（{grade}，{name}）。",
    "name": "你是{name}（学号{id}），{major}专业{grade}。",
    "id": "你的学号是{id}（{name}，{major}专业{grade}）。",
}


def _is_personal_qa(query: str) -> str | None:
    """个人信息问答识别：返回命中的字段名；未命中返回 None。
    要求问题为第一人称问自己，避免误伤“他大几”等问别人。"""
    q = re.sub(r"[\s，。！？?！]", "", query or "")
    q = re.sub(r"^(?:请问|告诉我|请告诉我|你知道)", "", q)
    patterns = {
        "name": r"(?:我是谁|我叫什么(?:名字)?|我的(?:姓名|名字)(?:是什么|叫什么|是啥)?)",
        "id": r"(?:我的?|本人)(?:学号)(?:是多少|是什么|多少|是啥)?",
        "major": r"(?:我(?:是|读|学)?(?:什么|哪个)专业|我的专业(?:是什么|是啥)?)",
        "grade": r"(?:我(?:是|现在|今年)?(?:大几|几年级|哪个年级|什么年级)|我的年级(?:是什么|是啥)?)",
    }
    return next((field for field, pattern in patterns.items() if re.fullmatch(pattern + r"(?:呀|啊|呢|吗)?", q)), None)



def _personal_qa_answer(field: str, state: QaState) -> str:
    """个人信息模板回答（从登录画像取值，未登录说明）"""
    up = state.get("user_profile") or {}
    sid = state.get("student_id") or ""
    name = up.get("name") or ""
    major = up.get("major") or ""
    grade = str(up.get("grade") or "")
    if grade and not re.search(r"大[一二三四五六]", grade):
        from tools.advisor_tools import _infer_current_year_index
        yi = _infer_current_year_index(grade, selection=False)
        if yi and 1 <= yi <= 6:
            grade = f"{grade}（大{'一二三四五六'[yi - 1]}）"
    if not (name or sid or major or grade):
        return "你还没有登录，登录后我可以告诉你你的学籍信息哦～"
    return _PERSONAL_QA_ANSWER[field].format(name=name or "同学", id=sid or "未绑定学号",
                                            major=major or "未知专业", grade=grade or "未知年级")


def _is_chitchat(query: str) -> bool:
    """闲聊判定：仅当问题短且含问候特征词（避免误判真实问题）"""
    return is_pure_greeting(query)


# ── 确定性工具路由（LLM 之前，保证高置信场景工具调用正确）──────────────
# 适用条件：意图 + 关键词双命中。这些场景工具映射唯一、参数由 act 层兜底、
# 无澄清需求，不经 LLM 直接调用，杜绝 LLM 选错工具的概率性错误。
_DIRECT_ROUTE_KEYWORDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "选课冲突": ("check_course_conflict", ("冲突", "撞课", "时间重", "重了", "时间挤")),
    "退补选评估": ("evaluate_selection_pressure",
                   ("退选", "退课", "补选", "退补选", "学分超", "学分够", "学分压力",
                    "选太多", "退掉", "退哪门", "压力")),
    # 2026-09-04：活动推荐——LLM 常把"推荐活动"误改成 recommend_courses 课程推荐，
    # 高置信词（活动/讲座/志愿/报名/第二课堂）确定性路由 query_activities
    "活动推荐": ("query_activities",
                 ("活动", "讲座", "志愿", "报名", "第二课堂", "活动推荐", "有没有项目")),
}


def _teacher_course_route(state: QaState) -> dict | None:
    """教师开课查询确定性路由："XX老师有哪些课/教什么课/开过哪些课/上什么课"。

    2026-08-16 新增：embedding 意图分类常把这类问句归入「课程搜索」（因"有哪些课"
    是课程搜索示例句），导致 think 调用 search_courses(教师名) 查不到数据。
    此处直接映射 analyze_teacher(teacher_name=...)，不依赖意图分类。"""
    query = _effective_query(state)
    rounds = state.get("rounds") or 0
    intent = state.get("intent") or ""
    if intent == "课程搜索" and not re.search(r"老师|教授|导师", query):
        return None
    if not re.search(r"(有哪些课|教什么课|开过哪些课|上什么课|上哪些课|教哪些课|开什么课|主讲什么|带什么课|授什么课)", query):
        return None
    teacher = _extract_teacher(query)
    if not teacher:
        return None
    tool = "analyze_teacher"
    results = state.get("tool_results") or []
    if any(r.get("tool") == tool and r.get("status") == "done" for r in results):
        return {
            "decision": "compose",
            "tool_calls": [],
            "thought_log": (state.get("thought_log") or []) + [{
                "round": rounds + 1, "decision": "compose",
                "reason": f"教师开课查询工具 {tool} 已有结果，直接合成",
            }],
        }
    return {
        "decision": "call_tool",
        "tool_calls": [{"tool": tool, "args": {"teacher_name": teacher}}],
        "thought_log": (state.get("thought_log") or []) + [{
            "round": rounds + 1, "decision": "call_tool",
            "reason": f"教师开课查询({intent})→{tool}(teacher_name={teacher})",
        }],
    }


def _is_dayview_query(query: str) -> bool:
    """周X/明天 + 安排/课/日程的疑问句（如"周四晚上有什么安排"）→ 直连日课表。"""
    has_day = any(d in query for d in (
        "周一", "周二", "周三", "周四", "周五", "周六", "周日", "周天", "明天", "后天"))
    if not has_day:
        return False
    has_topic = any(k in query for k in ("安排", "课", "日程"))
    has_ask = any(w in query for w in ("什么", "哪些", "几门", "几节", "？", "?", "吗", "嘛"))
    return has_topic and has_ask


_PROGRAM_ROUTE_KW = ("我的培养方案", "培养方案", "培养进度", "方案进度", "学期规划", "我的方案",
                     # 2026-09-18：「转去生医部要补哪些课」原来不在方案路由里 → 交 LLM 决策，
                     # 它会去调"我自己"的方案工具，目标专业永远查不到
                     "补哪些课", "补课", "要补", "需要补", "补修", "还要修哪些")
# 「完成度」类问句必须走 get_program_progress：act 阶段会注入已修课程并算出
# 差额；只走 get_my_program 时正文只剩课程清单，模型会误答「无法算出你的已修学分」。
_PROGRAM_PROGRESS_KW = ("完成", "进度", "还差", "还缺", "缺多少", "差多少", "够不够",
                        "修了多少", "已修", "已经修", "多少学分", "学分够", "达标", "够毕业")
# 跨专业对比/转专业：问句里提到「另一个学院」时，目标是**别人专业**的方案，
# 必须查目标专业而不是本人专业——否则卡片给的是自己方案，且模型会误答「没有该专业数据」。
_PROGRAM_COMPARE_KW = ("转专业", "转系", "转去", "转入", "转到", "换专业", "跨专业",
                       "对比", "比较", "对照", "差距", "相差", "另一个专业", "其他学院")
_KNOWN_COLLEGE_CACHE: list[str] = []

# 转专业问句的定向检索口径（命中任一关键词即补检索政策文档）
# 必须覆盖「转去/转到/转入」这类**动宾式**说法——原题就是「大三想转去物理学院」，
# 只列"转专业/转系"会漏掉它，补检索形同虚设（2026-09-16 自查发现）。
_POLICY_RETRIEVAL_KW = ("转专业", "转系", "转院系", "换专业", "跨专业",
                        "转去", "转入", "转到")
_POLICY_RETRIEVAL_QUERY = "转专业 申请时间 教学周 二年级 三年级 修读专业 资格"

# 「下个学期选什么课」：只靠 get_program_progress 给的缺口清单，学期归属要模型自己
# 从 term（"2秋"）里挑，实测会把当前学期当下学期；这里追加 plan_semester 直接按
# 真实的下一个学期所属学年分组。
_PLAN_SEMESTER_KW = ("下个学期", "下学期", "選課", "选哪些课", "选什么课",
                     "应该选哪", "该选哪", "怎么选课", "选课建议", "选课计划")


def _next_term_year_index(grade: str) -> int | None:
    """推算「下一个学期」所属学年序号（1=大一…），推算不出返回 None。

    依据：年级（"2025级"→2025 入学）+ 当前学期（`2026-2027-1` = 2026 学年秋季）。
    秋季的下个学期仍属同一学年，春季的下个学期进入下一学年。
    """
    try:
        from config import SEMESTER

        name = str(SEMESTER.get("name") or "")
    except Exception:  # noqa: BLE001 — 配置缺失时不做学年规划，退回原行为
        return None
    m = re.match(r"(\d{4})-(\d{4})-([12])", name)
    digits = re.sub(r"\D", "", str(grade or ""))
    if not m or len(digits) < 4:
        return None
    year_index = int(m.group(1)) - int(digits[:4]) + 1
    if not 1 <= year_index <= 6:
        return None
    return year_index if m.group(3) == "1" else year_index + 1


def _plan_semester_call(query: str, major: str, grade: str) -> dict | None:
    """问句要「下个学期选什么课」时，追加 plan_semester 调用（否则返回 None）。"""
    if not any(k in query for k in _PLAN_SEMESTER_KW):
        return None
    year_index = _next_term_year_index(grade)
    if not year_index:
        return None
    return {"tool": "plan_semester",
            "args": {"major": major, "grade": grade, "year_index": year_index}}


def _same_major(a: object, b: object) -> bool:
    """两个专业名是否指向同一专业（含简写包含关系）；任一为空返回 True（保持既有行为）。"""
    x, y = str(a or "").strip(), str(b or "").strip()
    if not x or not y:
        return True
    return x == y or x in y or y in x


def _known_colleges() -> list[str]:
    """方案库里的学院名（去掉数字前缀）：'203物理学院' → '物理学院'。

    只读一次并缓存——`_direct_tool_route` 每轮 think 都会调用，不能反复查库。"""
    if not _KNOWN_COLLEGE_CACHE:
        try:
            from tools.program_tools import _cdb

            conn = _cdb()
            try:
                rows = conn.execute("SELECT DISTINCT college FROM programs").fetchall()
            finally:
                conn.close()
            names = {re.sub(r"^\d+", "", str(c or "")).strip() for (c,) in rows}
            # 长名优先；同级按字典序——保证跨进程稳定（set 迭代序受哈希随机化影响）
            _KNOWN_COLLEGE_CACHE.extend(sorted((n for n in names if n), key=lambda s: (-len(s), s)))
        except Exception as e:  # noqa: BLE001 — 取不到名单时退化为不做跨专业路由
            log.warning(f"读取学院名单失败，跨专业对比将交 LLM 决策: {type(e).__name__}")
    return _KNOWN_COLLEGE_CACHE


def _detect_target_college(query: str, own_major: str) -> str | None:
    """识别问句里「本人之外」的学院名；识别不到返回 None（交 LLM 决策）。

    ⚠️ own_major 为空（未登录）时**不得**用它做排除：`_same_major(name, "")`
    对任何 name 都返回 True，会把所有学院都排掉、目标学院永远是 None
    （2026-09-16 实测踩到，匿名跨专业路由因此完全不触发）。"""
    # 学院简称（"生医部"→生命科学与医学部）：库里学院名不含该简称，必须走别名表
    try:
        from tools._program_resolve import COLLEGE_ALIASES

        for alias, full in sorted(COLLEGE_ALIASES.items(), key=lambda kv: -len(kv[0])):
            if alias and alias in query and not (own_major and _same_major(full, own_major)):
                return full
    except Exception as e:  # noqa: BLE001 — 别名表不可用不影响原有精确匹配
        log.warning(f"读取学院别名失败，仅用精确学院名匹配: {type(e).__name__}")
    for name in _known_colleges():
        if name in query and not (own_major and _same_major(name, own_major)):
            return name
    return None


_KNOWN_MAJOR_CACHE: list[str] = []
# 这些词不是专业名：问句剥掉关键词后剩下它们时，说明用户没点名专业
_MAJOR_STOPWORDS = frozenset({
    "转专业", "转系", "跨专业", "换专业", "专业", "课程", "课表", "学分", "毕业",
    "方案", "培养方案", "要求", "差距", "选课", "方向", "学院", "学部",
    # 单字/半截词：非贪婪正则会先吐出"培养"这类前缀，必须显式挡掉
    "培养", "培养方", "课", "学期", "规划", "什么", "哪些",
})


def _known_majors() -> list[str]:
    """方案库里的**专业名词干**（'临床医学专业培养方案' → '临床医学'）。

    与 `_known_colleges()` 同样只读一次并缓存；长名优先，保证"临床医学"不会被
    更短的词抢先匹配。"""
    if not _KNOWN_MAJOR_CACHE:
        try:
            from tools.program_tools import _cdb

            conn = _cdb()
            try:
                rows = conn.execute("SELECT DISTINCT name FROM programs").fetchall()
            finally:
                conn.close()
            stems: set[str] = set()
            for (raw,) in rows:
                name = re.sub(r"[（(][^）)]*[）)]", "", str(raw or "")).strip()
                name = re.sub(r"(专业)?培养方案$", "", name).strip()
                if len(name) >= 2:
                    stems.add(name)
            _KNOWN_MAJOR_CACHE.extend(sorted(stems, key=lambda s: (-len(s), s)))
        except Exception as e:  # noqa: BLE001 — 取不到名单时退化为只认学院名
            log.warning(f"读取专业名单失败，问句将只按学院名识别目标: {type(e).__name__}")
    return _KNOWN_MAJOR_CACHE


def _detect_target_major(query: str, own_major: str = "") -> str | None:
    """问句里点名的**具体专业**（长名优先）；未点名或就是本人专业时返回 None。"""
    for name in _known_majors():
        if name in query and not (own_major and _same_major(name, own_major)):
            return name
    return None


# 只有"专业名 + 方案类词"这种**开头即专业名**的问句才猜专业名；否则一律不猜
# （早期版本从整句里剥关键词，抠出过"帮对比一下该选""里必修课"这种垃圾，
#   把既有路由规则全打乱了——2026-09-18 实测回归）
_MAJOR_GUESS_PATTERNS = (
    re.compile(r"^(?:我的|我|自己|本人)?(?P<name>[\u4e00-\u9fffA-Za-z]{2,12}?)(?:专业)?(?:的)?(?:培养方案|方案|课|课程)"),
    re.compile(r"^(?:我的|我|自己|本人)?(?P<name>[\u4e00-\u9fffA-Za-z]{2,12}?)(?:专业)?(?:怎么样|如何|是什么|有哪些课|的课|好不好)"),
)


# 猜出来的"专业名"里只要含这些词，就说明匹配到的是问句的**功能词**而不是专业名
_MAJOR_GUESS_REJECT = (
    "培养方案", "方案", "课程", "专业", "学期", "规划", "哪些", "什么", "怎么", "如何",
    "帮我", "对比", "比较", "一下", "该选", "选课", "要补", "补课", "补修", "我的",
)


# 功能字/语气词：专业名里不会出现（含"下/期"以挡住"下学期"这类）
_MAJOR_FUNCTION_CHARS = (
    "请", "根", "据", "按", "照", "结", "合", "参", "基", "于", "利",
    "我", "你", "帮", "查", "看", "给", "想", "要", "需", "推", "荐", "哪", "什",
    "么", "怎", "如", "何", "可", "该", "时", "候", "的",
    "了", "吗", "呢", "或", "把", "被", "让", "对", "从", "到",
    "就", "都", "也", "还", "再", "下", "期",
)
# ⚠️ 这些字**特意不**当功能字，因为它们是真实专业名的一部分：
#    - "与/及/和"：计算机科学与技术、信息与计算科学、核工程与核技术
#    - "应"：数学与应用数学、应用物理学、应用化学
#    - "案/养/培"：档案学、营养学（"培养/方案"由拒绝词与停用词兜底）
#    - "用/考"：应用数学、应用物理学、考古学
# 学科特征：专业名至少要沾一个（"生物医学工程"→生物/医/工程，"人工智能"→智能）
_MAJOR_NAME_HINTS = (
    "学", "工程", "技术", "科学", "医", "药", "护", "管理", "经济", "法", "教育",
    "艺术", "外语", "英语", "数学", "物理", "化学", "生物", "统计", "金融", "传播",
    "哲学", "历史", "材料", "环境", "核", "电子", "计算机", "自动化", "软件", "网络",
    "信息", "智能", "数据", "安全", "土木", "机械", "能源", "地球", "大气", "海洋",
    "天文", "心理", "新闻", "图书", "建筑", "交通", "设计", "音乐", "体育", "美术",
)


def _looks_like_major(name: str) -> bool:
    """猜出来的名字像不像专业名。

    实测坑（2026-09-18）：只有拒绝词表时，`"请根据我的培养方案…"` 会猜出"请根据我"，
    工具于是回"库里没有叫「请根据我」的专业/学院"。所以除了拒绝词，还必须
    ① 不含功能字 ② 至少含一个学科特征字。
    """
    if len(name) < 2 or name in _MAJOR_STOPWORDS:
        return False
    if any(word in name for word in _MAJOR_GUESS_REJECT):
        return False
    if any(ch in name for ch in _MAJOR_FUNCTION_CHARS):
        return False
    return any(hint in name for hint in _MAJOR_NAME_HINTS)


def _guess_major_from_query(query: str) -> str | None:
    """问句**开头**点名的专业名（可命中库里没有的名字，如"生物医学工程"）。

    用途：让"生物医学工程的培养方案"也走方案工具，从而拿到 `not_found` + 相近专业建议，
    而不是拿本人方案作答（2026-09-18 实测）。只有"名字 + 方案类词"的短问句才猜，
    否则会从长句里抠出功能词、把既有路由规则全打乱（实测踩过两次）。
    """
    text = str(query or "").strip()
    for pattern in _MAJOR_GUESS_PATTERNS:
        match = pattern.match(text)
        if not match:
            continue
        name = match.group("name").strip()
        if _looks_like_major(name):
            return name
    return None


def _detect_claimed_college(query: str, exclude: str = "") -> str | None:
    """识别问句里用户**自称**的学院（"我是计算机系的" → 计算机科学与技术学院）。

    用户口语常写简称，上面 `_detect_target_college` 的精确子串匹配认不出"计算机系"，
    故改用「学院名去掉后缀后的**前缀**出现在问句中」匹配（≥2 字），取最长者；
    与 exclude 指向同一学院时跳过（那是目标学院，不是自称学院）。"""
    best: tuple[int, str] | None = None
    for name in _known_colleges():
        if exclude and _same_major(name, exclude):
            continue
        stem = re.sub(r"(学院|学部|系)$", "", name) or name
        for k in range(len(stem), 1, -1):
            if stem[:k] in query:
                if best is None or k > best[0]:
                    best = (k, name)
                break
    return best[1] if best else None


# 方案名含这些词时不是完整主修方案（辅修/英才班只列增设或辅修课程），正文必须说明性质
_PROGRAM_NATURE_KW = ("辅修", "英才班", "强基计划", "同主修", "贯通")


def _program_nature_note(name: object) -> str:
    """方案名带特殊性质时返回提醒串；否则空串。"""
    hits = [k for k in _PROGRAM_NATURE_KW if k in str(name or "")]
    if not hits:
        return ""
    return f"  ⚠️ 该方案含「{'、'.join(hits)}」性质，不是完整主修方案，回答必须说明这一点"


def _target_week_start(query: str) -> str:
    """周视图的起始周一（学期时区）："下周/上周" 偏移一周，其余为本周。"""
    from datetime import timedelta

    from utils.semester_time import semester_today

    today = semester_today()
    monday = today - timedelta(days=today.weekday())
    if "下周" in query:
        monday = monday + timedelta(days=7)
    elif "上周" in query:
        monday = monday - timedelta(days=7)
    return monday.isoformat()


def _activity_time_window(query: str) -> str:
    """问句里的活动时间窗（传给 query_activities）。

    识别顺序：今天/明天/后天 → 周末 → 具体星期 → 即将截止 → 本周。
    ⚠️ 具体星期必须在"本周/这周"之前——`"这周" in "这周日"` 为真，顺序反了整周都会被算命中。
    """
    text = str(query or "")
    explicit = re.search(r"(?:20\d{2}[-年])?\d{1,2}[-月]\d{1,2}[日号]?", text)
    if explicit:
        return explicit.group(0)
    for word in ("今天", "今日", "明天", "后天"):
        if word in text:
            return word
    if "周末" in text:
        return "本周末" if "本" in text else "周末"
    # 中文是"下+周+日"，前缀只能是单个"下/这/本"；写成"(下周)?"会漏掉"下周日"
    match = re.search(r"(下|这|本)?(?:周|星期)([一二三四五六日天])", text)
    if match:
        prefix = "下" if match.group(1) == "下" else ""
        return f"{prefix}周{match.group(2)}"
    if "即将截止" in text or "快截止" in text:
        return "即将截止"
    if "本周" in text or "这周" in text:
        return "本周"
    return ""


def _explicit_generic_program_context(query: str) -> tuple[list[str], str] | None:
    if "通用" not in query or not any(k in query for k in ("培养方案", "培养计划")):
        return None
    cohort = re.search(r"(?<!\d)(20\d{2})\s*级", query)
    matches = [name for name in _known_majors() if name in query]
    majors = sorted({name for name in matches if not any(name != other and name in other for other in matches)},
                    key=query.index)
    if not cohort or not majors:
        return None
    return majors, cohort.group(1)


def _explicit_generic_program_args(query: str) -> dict | None:
    context = _explicit_generic_program_context(query)
    if context and len(context[0]) == 1:
        return {"major": context[0][0], "grade": context[1]}
    return None


def _explicit_course_review_name(query: str) -> str | None:
    """Explicitly named course reviews take precedence over program context.

    Academic-page prompts quote one course after “课程”. Do not interpret the
    surrounding “培养方案” as a request for the whole program, or guess a course
    from an ambiguous review/comparison request.
    """
    query = str(query or "")
    quoted = list(re.finditer(r'''[“‘"']([^“”‘’"'\n]{1,80})[”’"']''', query))
    if not quoted:
        match = re.fullmatch(r"(?:请|帮我|给我)?(?:点评|评价|评一评)(?:一下)?(?:我(?:的)?)?培养(?:方案|计划)(?:(?:中|里|内)的(?:课程)?|课程(?:中|里|内)的)([\u4e00-\u9fffA-Za-z0-9 ()（）+·-]{1,60})[？?。]?", query.strip())
        if match and not re.search(r"方案|计划|课程$|和|与|并|再|全部", match[1]):
            return match[1].strip()
        return None
    if len(quoted) != 1:
        return None
    match = quoted[0]
    prefix = query[:match.start()]
    if not re.match(r"^\s*(?:(?:请|帮我|给我|麻烦你?|能否|可以|帮忙|先)\s*)*(?:点评|评价|评一评)", prefix):
        return None
    # A second program task must retain its normal planning/comparison route.
    if re.search(r"培养(?:方案|进度|计划)|方案进度|学期规划", query[match.end():]):
        return None
    if not re.search(r"(?:课程|这门课)(?:中)?(?:的)?\s*$", prefix):
        return None
    course = match.group(1).strip()
    if not course or course in {"课程", "这门课", "那门课", "某门课", "某课程", "培养方案", "方案"}:
        return None
    return course


def _course_review_route(state: QaState) -> dict | None:
    course = _explicit_course_review_name(_effective_query(state))
    if course is None:
        return None
    completed = any(item.get("tool") == "analyze_teacher" and item.get("status") in {"done", "error"}
                    for item in (state.get("tool_results") or []))
    decision = "compose" if completed else "call_tool"
    return {"decision": decision,
            "tool_calls": [] if completed else [{"tool": "analyze_teacher", "args": {"course": course}}],
            "thought_log": (state.get("thought_log") or []) + [{
                "round": (state.get("rounds") or 0) + 1, "decision": decision,
                "reason": "指定课程点评已有结果" if completed else "指定课程点评→analyze_teacher",
            }]}


def _mail_entry_query(query: str) -> bool:
    return (any(k in query.lower() for k in ("邮箱", "邮件", "webmail"))
            and any(k in query for k in ("入口", "网址", "链接", "登录地址", "官方地址", "哪里登录", "在哪登录")))


def _is_public_tool_query(query: str) -> bool:
    query = query or ""
    if general_learning_query(query) and not re.search(r'校园|校内|科大|学校', query):
        return False
    activity_request = any(k in query for k in ("有哪些", "有什么", "有没有", "推荐", "报名", "查询", "查一下"))
    campus_activity = (any(k in query for k in ("校园", "校内", "第二课堂", "讲座", "志愿服务", "报名"))
                       and any(k in query for k in ("活动", "讲座", "志愿", "第二课堂")))
    short_activity_query = bool(re.fullmatch(
        r"(?:最近|本周|这周|周末|今天|明天|后天)?(?:有什么|有哪些|有没有)活动(?:推荐)?[？?。！!]*", query))
    activity = activity_request and (campus_activity or short_activity_query) and not any(
        k in query for k in ("高考志愿", "志愿填报"))
    return (activity or "教学秘书" in normalize_question(query) or "空教室" in query
            or _mail_entry_query(query) or bool(_explicit_generic_program_context(query))
            or _explicit_course_review_name(query) is not None)


def _calls_route(state: QaState, calls: list[dict], reason: str) -> dict:
    pending = pending_calls(calls, state.get("tool_results") or [])
    decision = "call_tool" if pending else "compose"
    return {"decision": decision, "tool_calls": pending[:3],
            "thought_log": (state.get("thought_log") or []) + [{
                "round": (state.get("rounds") or 0) + 1, "decision": decision, "reason": reason,
            }]}


def _scoped_public_route(state: QaState) -> dict | None:
    query = _effective_query(state)
    if requests_academic_misconduct(query):
        return None
    contact, public = secretary_query(query, state)
    if contact:
        if not public:
            return clarify("你想查询哪个学院的教学秘书？")
        return {**_calls_route(state, [{"tool": "search_faq", "args": {"query": public}}],
                               "查询官方公开教学秘书信息"), "public_query": public}
    if "空教室" in query:
        buildings = extract_buildings(query)
        has_time = has_room_time(query)
        if len(buildings) > 1 and re.search(r'或者|还是|或', query):
            return clarify('你想查询哪个教学楼的空教室，还是这几栋都查？')
        if not buildings or not has_time:
            missing = "哪个教学楼、什么时间段" if not buildings and not has_time else "哪个教学楼" if not buildings else "什么时间段"
            return clarify(f"想查询{missing}的空教室？")
        return _calls_route(state, [{"tool": "find_empty_room", "args": {
            "building": building, "time_desc": query}} for building in buildings], "按用户确认的楼栋与时段查空教室")
    return None


_SCHEDULE_USAGE_QUESTION = re.compile(
    r'(?:怎么|如何|怎样).*(?:添加|加到|加入|记到|记入|加上|记一下)|'
    r'(?:添加|加到|加入|记到|记入).*(?:操作方法|操作步骤|怎么做|如何做)')


def _schedule_write_text(query: str) -> str:
    return '，'.join(part for part in active_task_text(query).split('，') if (
        not _SCHEDULE_USAGE_QUESTION.search(part) and re.search(
        r"(?:添加|加到|加入|记到|记入).{0,12}(?:日程|提醒)|(?:日程|提醒).{0,12}(?:添加|加上)|帮我记一下", part)))


def _read_then_write_route(state: QaState, calls: list[dict], reason: str) -> dict:
    # Keep explicit “先查…再添加…” ordering. A successful read must not terminate
    # the turn before the requested write, nor may the write hide the read.
    if pending_calls(calls, state.get('tool_results') or []):
        return _calls_route(state, calls, reason)
    write_text = _schedule_write_text(_effective_query(state))
    if write_text and state.get('student_id'):
        from utils.time_parser import _CLOCK_RE, _classroom_clock_text, parse_event_time_range
        try:
            clock_text = _classroom_clock_text(write_text.replace('：', ':'))
            # This direct path may only execute a concrete request. The legacy
            # parser's today/08–18 defaults are not user-supplied event times.
            if not date_phrase(clock_text) or not _CLOCK_RE.search(clock_text):
                return clarify('这件日程安排在哪一天、什么时间？')
            parse_event_time_range(clock_text)
        except ValueError:
            return clarify('请确认日程的日期和时间，例如明天下午 3 点。')
        return _calls_route(state, _plan_schedule(write_text, state['student_id']), '读取后处理明确的日程添加')
    return _calls_route(state, calls, reason)


def _academic_read_calls(state: QaState) -> tuple[list[dict], dict | None]:
    """Extract independent school reads; never turn policies into account reads."""
    query = active_task_text(_effective_query(state))
    query = '，'.join(part for part in query.split('，') if not _schedule_write_text(part))
    if not state.get("student_id") or re.search(r"申诉|复查|复核|流程|政策|规定|怎么算|怎么计算|如何计算|认定规则", query):
        return [], None
    if not (len(query) <= 12 or "我" in query or "自己" in query):
        return [], None
    calls: list[dict] = []
    metric_query = '，'.join(part for part in query.split('，') if (
        re.search(r'查|看看|看一下|展示|显示|多少|几分|怎么样|如何|给我', part)
        or re.search(r'(?:成绩(?:单)?|分数|绩点|gpa|学分|均分|平均分)[？?。！!]*$', part, re.I)))
    grade = bool(re.search(r"成绩|分数|多少分", metric_query)) and not re.search(r"第二课堂(?:学分|成绩)|五育(?:成绩|学分)", metric_query)
    gpa = bool(re.search(r"绩点|gpa|(?:已获|已修|未获|总)学分|加权均分|算术均分|平均分", metric_query, re.I))
    if grade or gpa:
        semesters, dependency = grade_semesters(query, state.get("tool_results") or [])
        if dependency:
            calls.append(dependency)
        elif not semesters:
            return [], clarify("暂时无法确认你指的学期，请告诉我教务中的学期名称，例如 2026 年秋季学期。")
        else:
            grade_text = re.sub(r'^(?:(?:先|再|然后|接着|顺便)\s*)+(?=(?:请|帮我|给我|查|看|我|本人))', '', metric_query)
            course = grade_course(grade_text)
            course_gpa = bool(course and gpa and not re.search(
                r'(?:总|累计|平均|整体|加权|算术)\s*(?:绩点|gpa)|(?:已获|已修|未获|总)学分|均分|平均分', query, re.I))
            for semester in semesters:
                args = {"semester": semester} if semester else {}
                if grade or course_gpa:
                    calls.append({"tool": "query_grade", "args": {**args, **({"course_name": course} if course else {})}})
                if gpa and not course_gpa:
                    calls.append({"tool": "calc_gpa", "args": args})
    if any(k in query for k in ("考试安排", "考试时间", "期末考试", "考试周", "我的考试", "什么时候考试")):
        calls.append({"tool": "query_exam", "args": {}})
    if "导入" not in query and "同步" not in query:
        day = _extract_date_phrase(query)
        week = any(w in query for w in ("本周", "这周", "下周", "上周", "这星期"))
        personal_agenda = any(k in query for k in ("日程", "会议", "组会", "生日", "待办"))
        school_query = bool(re.search(r"查|看一下|看看|哪些|什么|怎么样|忙不忙|几[点时]|哪[天节]|安排|日程|待办", query)
                            or re.fullmatch(r'(?:我(?:的)?)?(?:今天|今日|明天|后天|(?:下|本|这)?周[一二三四五六日天])的?(?:课|课程)(?:呢)?[？?。！!]*', query))
        topic = "课表" in query or ((day or week) and school_query and ("课" in query.replace("第二课堂", "") or "安排" in query or personal_agenda))
        if topic:
            if day:
                if personal_agenda:
                    from utils.time_parser import parse_natural_time
                    target = parse_natural_time(day)["date"].isoformat()
                    calls.append({"tool": "get_day_view", "args": {"date_str": target}})
                else:
                    calls.append({"tool": "query_daily_schedule", "args": {"date": day}})
            elif week:
                calls.append({"tool": "get_week_view", "args": {"start_date": _target_week_start(query)}})
            elif "课表" in query:
                calls.append({"tool": "query_schedule", "args": {}})
    return calls, None


def _young_tool_route(state: QaState) -> dict | None:
    """Resolve separate Young subtasks before generic recommendation/LLM routes."""
    query = _effective_query(state)
    tasks = young_tasks(query)
    if not tasks:
        return None
    calls = []
    for task in tasks:
        if task in {"rules", "exam_registration"}:
            calls.append({"tool": "search_faq", "args": {"query": query}})
        elif task == "entry":
            # links.yaml has a verified 第二课堂 scene; never construct a URL.
            calls.append({"tool": "render_link", "args": {"scene": "青春科大"}})
        elif task in {"overview", "pending"}:
            calls.append({"tool": "get_my_young_" + task, "args": {}})
        else:
            args = {}
            for word in ("讲座", "志愿", "音乐", "辩论", "竞赛", "团课"):
                if word in query:
                    args["keyword"] = word
                    break
            for letter, words in (("d", ("德育",)), ("z", ("智育",)), ("t", ("体育",)),
                                  ("m", ("美育",)), ("l", ("劳育", "劳动教育"))):
                if any(word in query for word in words):
                    args["module"] = letter
                    break
            window = _activity_time_window(query)
            if window:
                args["time_window"] = window
            calls.append({"tool": "query_activities", "args": args})
    academic, question = _academic_read_calls(state)
    if question:
        return question
    return {**_read_then_write_route(state, academic + calls, "第二课堂任务：" + "、".join(tasks)),
            "young_tasks": tasks}



def _direct_tool_route(state: QaState) -> dict | None:
    """高置信意图 → 确定性工具路由；条件不满足返回 None（交 LLM 决策）。

    轮1 实测修复（2026-08-15）：路由未检查工具是否已有结果，导致工具被
    重复调用直至轮次上限（Q11/Q12 各调 4 次）。此处补 done 检查：路由工具
    已有成功结果时转 compose，不再重复调用。
    显式推荐动作优先于 embedding 意图：即使分类成「选课冲突」，复合问句仍只
    调 recommend_courses；普通“我的选修课冲突吗”没有推荐动作，继续走独立
    check_course_conflict。"""
    intent = state.get("intent") or ""
    query = _effective_query(state)
    rounds = state.get("rounds") or 0
    course_review = _course_review_route(state)
    if course_review is not None:
        return course_review
    generic_args = _explicit_generic_program_args(query)
    generic_context = _explicit_generic_program_context(query)
    public_call = None
    if generic_context and len(generic_context[0]) == 2 and any(k in query for k in ("比较", "对比", "差异", "区别")):
        public_call = {"tool": "compare_programs", "args": {
            "major_a": generic_context[0][0], "major_b": generic_context[0][1], "grade": generic_context[1]}}
    elif generic_args and not _recommendation_overrides_program(query):
        public_call = {"tool": "get_my_program", "args": generic_args}
    elif _mail_entry_query(query):
        public_call = {"tool": "render_link", "args": {"scene": "邮箱"}}
    if public_call:
        done = any(r.get("tool") == public_call["tool"] and r.get("status") == "done"
                   for r in (state.get("tool_results") or []))
        return {"decision": "compose" if done else "call_tool",
                "tool_calls": [] if done else [public_call],
                "thought_log": (state.get("thought_log") or []) + [{
                    "round": rounds + 1, "decision": "compose" if done else "call_tool",
                    "reason": f"明确公共查询→{public_call['tool']}",
                }]}
    # 培养方案高置信路由（2026-09-04）：LLM 常被知识库"查询途径"干扰而跳过工具，
    # 个人方案问题确定性走方案工具（LLM 之前）。
    # 2026-09-15 按意图细分：含「完成/进度/还差…」的问句走 get_program_progress
    # （act 阶段注入已修课程并算出差额），否则只走 get_my_program（课程清单）；
    # 另加「跨专业对比/转专业」分支——此时要查**目标专业**的方案，而非本人方案。
    # “需要补/要补” also occurs in writing/design advice; require academic context.
    academic_context = bool(re.search(r"课程|学分|毕业|转(?:专业|系|去|入|到)|补.{0,8}课", query))
    _program_q = any(k in query and (k not in {"要补", "需要补"} or academic_context)
                     for k in _PROGRAM_ROUTE_KW)
    if _program_q and not _recommendation_overrides_program(query) and state.get("student_id"):
        profile = state.get("user_profile") or {}
        own_major = str(profile.get("major") or "")
        own_grade = str(profile.get("grade") or "")
        target_college = (_detect_target_college(query, own_major)
                          if any(k in query for k in _PROGRAM_COMPARE_KW) else None)
        # 问句里点名了**具体专业**时优先用它（用户说了"临床医学"就不该再回学院候选）；
        # 但"物理学院"这类**学院名里恰好含专业名**（物理学）的情况要以学院为准。
        named_major = _detect_target_major(query, own_major)
        if named_major and target_college and named_major in target_college:
            named_major = None
        target_major = named_major or _guess_major_from_query(query) or target_college
        plan_call = None
        if target_major:
            # 目标专业必须走进度工具：已修课程由 act 注入，才能算出「哪些能抵、还差哪些」
            tool_name = "get_program_progress"
            args = {"major": target_major, "grade": own_grade}
            reason = f"跨专业方案对比确定性路由（{tool_name} → {target_major}）"
            # 问「下个学期选什么课」时并行按真实学期分组（见 _plan_semester_call）
            plan_call = _plan_semester_call(query, target_major, own_grade)
        else:
            tool_name = ("get_program_progress"
                         if any(k in query for k in _PROGRAM_PROGRESS_KW)
                         else "get_my_program")
            # 问句里点名了别的专业（哪怕库里没有，如"生物医学工程"）→ 查那个，
            # 让工具给出"没有这个专业名 + 相近专业"而不是拿本人方案作答
            args = {"major": (_detect_target_major(query, own_major)
                              or _guess_major_from_query(query)
                              or own_major),
                    "grade": own_grade}
            reason = f"培养方案个人数据确定性路由（{tool_name} → {args['major']}）"
            # 本人方案分支同样要排课：问"推荐下学期课程"时必须按学期给出该修的课
            plan_call = _plan_semester_call(query, args["major"], own_grade)
        calls = [{"tool": tool_name, "args": args}] + ([plan_call] if plan_call else [])
        if plan_call:
            reason += f" + {plan_call['tool']}(year_index={plan_call['args']['year_index']})"
        results = state.get("tool_results") or []
        if all(
            any(r.get("tool") == call["tool"] and r.get("status") == "done" for r in results)
            for call in calls
        ):
            return {"decision": "compose", "tool_calls": [],
                    "thought_log": (state.get("thought_log") or []) + [{
                        "round": rounds + 1, "decision": "compose",
                        "reason": f"培养方案工具 {tool_name} 已有结果，直接合成",
                    }]}
        return {
            "decision": "call_tool",
            "tool_calls": calls,
            "thought_log": (state.get("thought_log") or []) + [{
                "round": rounds + 1, "decision": "call_tool", "reason": reason,
            }],
        }

    # 未登录：拿不到本人已修，但**用户自称了专业**时仍可给「两个通用方案的方案级差异」
    # （都要求的课 / 仅目标方案要求的课）——比只说"请登录"有信息量，且不需要个人数据。
    # ⚠️ 认不出自称专业时**必须穿过**（不能 return None）：否则会提前退出 _direct_tool_route，
    # 把后面的活动推荐/选课推荐等确定性路由全部跳过（2026-09-16 自查发现）。
    if _program_q and not _recommendation_overrides_program(query) and not state.get("student_id"):
        anon_target = (_detect_target_college(query, "")
                       if any(k in query for k in _PROGRAM_COMPARE_KW) else None)
        claimed = _detect_claimed_college(query, anon_target or "")
        if anon_target and claimed:
            anon_call = {"tool": "compare_programs",
                         "args": {"major_a": claimed, "major_b": anon_target}}
            anon_results = state.get("tool_results") or []
            if any(r.get("tool") == anon_call["tool"] and r.get("status") == "done"
                   for r in anon_results):
                return {"decision": "compose", "tool_calls": [],
                        "thought_log": (state.get("thought_log") or []) + [{
                            "round": rounds + 1, "decision": "compose",
                            "reason": "方案级差异工具已有结果，直接合成"}]}
            return {"decision": "call_tool", "tool_calls": [anon_call],
                    "thought_log": (state.get("thought_log") or []) + [{
                        "round": rounds + 1, "decision": "call_tool",
                        "reason": f"未登录方案级差异路由（compare_programs {claimed}"
                                  f" → {anon_target}）"}]}
    domain_route = _young_tool_route(state)
    if domain_route is not None:
        return domain_route
    request = request_from_state(state)
    request["course_names"] = [k for k in _extract_course_keywords(query) if k not in DOMAINS] or request.get("course_names", [])
    recommendation_request = _is_recommendation_request(query) or is_recommendation_followup(state)
    if recommendation_target(query) == 'unspecified' and not recommendation_request:
        return clarify("你想推荐哪方面的内容：课程、校园活动，还是其他？")
    teacher_choice = any(k in query for k in ("哪个老师", "哪位老师", "老师哪个好", "选哪个老师"))
    comparison = bool(re.search(r"对比|比较(?!大|小|多|少|重|轻|忙|难|容易|紧|高|低)", query))
    pressure = any(k in query for k in _DIRECT_ROUTE_KEYWORDS["退补选评估"][1]
                   if k != "压力" or not recommendation_request)
    if recommendation_request and not teacher_choice and not comparison and not pressure:
        if needs_recommendation_clarification(request):
            return {"decision": "clarify", "clarify_question": "你想找轻松通识课，还是按培养方案规划课程？", "clarification_needed": True, "tool_calls": [], "recommendation_request": request}
        tool = "recommend_courses"
        results = state.get("tool_results") or []
        if any(r.get("tool") == tool and r.get("status") == "done" for r in results):
            return {
                "decision": "compose",
                "tool_calls": [],
                "thought_log": (state.get("thought_log") or []) + [{
                    "round": rounds + 1, "decision": "compose",
                    "reason": "显式推荐工具已有结果，直接合成",
                }],
            }
        return {
            "decision": "call_tool",
            "recommendation_request": request,
            "tool_calls": [{
                "tool": tool,
                "args": {"profile": _extract_profile(query, state.get("user_profile") or {}), "request": request},
            }],
            "thought_log": (state.get("thought_log") or []) + [{
                "round": rounds + 1, "decision": "call_tool",
                "reason": f"显式推荐动作({intent})→{tool}",
            }],
        }

    calls, question = _academic_read_calls(state)
    if question:
        return question
    if calls or (_schedule_write_text(query) and state.get('student_id')):
        return _read_then_write_route(state, calls, "按问题范围查询个人学业与日程")

    intent_set = {intent}
    entry = None
    if intent_set & {"选课冲突", "退补选评估"}:
        for k, (t, kws) in _DIRECT_ROUTE_KEYWORDS.items():
            if k in intent_set and any(kw in query for kw in kws):
                entry = (t, kws)
                break
    if not entry:
        # 2026-08-22 增补：周X/明天+安排/课 问句确定性直连日课表。think 偶发把
        # 该类问句漂移到 get_day_view 且不解析日期（缺省今天），导致"周四晚上
        # 有什么安排"答成"今天(周六)无事件"；query_daily_schedule 直接读课表
        # 并输出精确时钟，是该类问句的主诉求。
        if _is_dayview_query(query):
            day_tool = "query_daily_schedule"
            results = state.get("tool_results") or []
            if any(r.get("tool") == day_tool and r.get("status") == "done" for r in results):
                return {
                    "decision": "compose",
                    "tool_calls": [],
                    "thought_log": (state.get("thought_log") or []) + [{
                        "round": rounds + 1, "decision": "compose",
                        "reason": f"确定性路由工具 {day_tool} 已有结果，直接合成",
                    }],
                }
            args = {}
            date_phrase = _extract_date_phrase(query)
            if date_phrase:
                args["date"] = date_phrase
            return {
                "decision": "call_tool",
                "tool_calls": [{"tool": day_tool, "args": args}],
                "thought_log": (state.get("thought_log") or []) + [{
                    "round": rounds + 1, "decision": "call_tool",
                    "reason": f"确定性路由(日课表)→{day_tool}(date={args.get('date', '')})",
                }],
            }
        return None
    tool, keywords = entry
    if not any(k in query for k in keywords):
        return None
    # 防重复：路由工具已有成功结果 → 直接合成（与 LLM 路径 done_tools 同口径）
    results = state.get("tool_results") or []
    if any(r.get("tool") == tool and r.get("status") == "done" for r in results):
        return {
            "decision": "compose",
            "tool_calls": [],
            "thought_log": (state.get("thought_log") or []) + [{
                "round": rounds + 1, "decision": "compose",
                "reason": f"确定性路由工具 {tool} 已有结果，直接合成",
            }],
        }
    return {
        "decision": "call_tool",
        "tool_calls": [{"tool": tool, "args": {}}],
        "thought_log": (state.get("thought_log") or []) + [{
            "round": rounds + 1, "decision": "call_tool",
            "reason": f"确定性路由({intent})→{tool}",
        }],
    }


_REGISTRY_CACHE: frozenset | None = None


def _valid_tools() -> frozenset:
    """注册表工具名集合（懒加载缓存）"""
    global _REGISTRY_CACHE
    if _REGISTRY_CACHE is None:
        _REGISTRY_CACHE = frozenset(_build_tool_registry())
    return _REGISTRY_CACHE


# FAQVectorStore 进程级单例：BM25 索引随实例缓存，避免每次问答全库重建
#（QA 在线程池并发跑，用锁保护初始化）
_FAQ_STORE = None
_FAQ_STORE_LOCK = threading.Lock()


def _get_faq_store():
    global _FAQ_STORE
    if _FAQ_STORE is None:
        with _FAQ_STORE_LOCK:
            if _FAQ_STORE is None:
                from knowledge.vector_store import FAQVectorStore
                _FAQ_STORE = FAQVectorStore()
    return _FAQ_STORE


def _check_tool_choice(tool: str, done_tools: set) -> str:
    """校验 LLM 选择的工具：''=空 'done'=已有结果 'unknown'=不在注册表 'ok'=可用"""
    if not tool:
        return "empty"
    if tool in done_tools:
        return "done"
    if tool not in _valid_tools():
        return "unknown"
    return "ok"


def think(state: QaState) -> dict:
    """LLM 自主决策下一步动作；LLM 不可用时降级为确定性规则"""
    query = _effective_query(state)
    intent = state.get("intent") or "知识问答"
    rounds = state.get("rounds") or 0

    state = {**state, "effective_query": query}
    if conversation_only(query):
        return {"decision": "compose", "tool_calls": [], "chitchat": True,
                "thought_log": [{"round": rounds, "decision": "compose", "reason": "停止请求或对话回应，无需读取数据"}]}
    scoped = _scoped_public_route(state)
    if scoped is not None:
        return {**scoped, "effective_query": query}

    # 敏感词/闲聊快速通道（不依赖 LLM，稳定拒绝与回应）
    # 守卫：intent 命中敏感类且问题含敏感词才拒绝，避免 embedding 误分类
    # （如"补考成绩怎么记载"被归入敏感类）把正常教务问题误拒绝
    if requests_academic_misconduct(query):
        return {"decision": "compose", "tool_calls": [],
                "thought_log": [{"round": rounds, "decision": "compose", "reason": "敏感请求，直接礼貌拒绝"}]}
    if intent == "闲聊" and _is_chitchat(query):
        return {"decision": "compose", "tool_calls": [], "chitchat": True,
                "thought_log": [{"round": rounds, "decision": "compose", "reason": "闲聊问候，直接回应"}]}
    # 个人信息问答快速通道（稳定模板，避免 LLM 顺着误分类意图编造数据）
    personal_field = _is_personal_qa(query)
    if personal_field:
        return {"decision": "compose", "personal_qa": personal_field, "tool_calls": [],
                "thought_log": [{"round": rounds, "decision": "compose", "reason": f"个人信息问答({personal_field})，模板回答"}]}

    # 确定性工具路由（意图+关键词双条件，保证正确调用）
    # 教师开课查询确定性路由（"XX老师有哪些课"→analyze_teacher，先于冲突路由）
    tcr = _teacher_course_route(state)
    if tcr is not None:
        if tcr.get("decision") == "call_tool":
            tcr["tool_calls"] = pending_calls(tcr.get("tool_calls") or [], state.get("tool_results") or [])
            tcr["decision"] = "call_tool" if tcr["tool_calls"] else "compose"
        log.info(f"think[{tcr['decision']}] → 教师开课查询路由")
        return tcr

    direct = _direct_tool_route(state)
    if direct is not None:
        if direct["decision"] == "call_tool":
            direct["tool_calls"] = pending_calls(direct.get("tool_calls") or [], state.get("tool_results") or [])
            direct["decision"] = "call_tool" if direct["tool_calls"] else "compose"
        if direct["decision"] == "call_tool":
            log.info(f"think[{rounds + 1}] → call_tool (确定性路由 {direct['tool_calls'][0]['tool']})")
        else:
            log.info(f"think[{rounds + 1}] → compose (确定性路由工具已有结果)")
        return {**direct, "effective_query": query}

    if state.get("llm_down"):
        return {**_think_fallback(state), "llm_down": True, "effective_query": query}

    candidates = state.get("candidates") or []
    results = state.get("tool_results") or []
    done_tools = completed_calls(results)
    candidate_note = f"共 {len(candidates)} 条" if candidates else "无匹配"

    try:
        llm = create_llm(temperature=0.0)
        # 注意：推理类模型（deepseek-v4-flash；此前 deepseek-chat 亦被平台路由至 v4-flash-ascend）
        # 对 system-only + 严格 JSON 指令会返回空，必须带 human 消息
        prompt = ChatPromptTemplate.from_messages([
            ("system", THINK_PROMPT),
            ("human", "请做出决策"),
        ])
        response = (prompt | llm).invoke({
            "tools": _tools_for_intent(intent, state.get("intent_top3") or None),
            "query": query,
            "current_date": _current_date_text(),
            "current_weekday": _current_weekday_text(),
            "semester_context": _semester_context_text(),
            "student_info": _build_student_info(state),
            "chat_history": _build_chat_history(state.get("chat_history") or []),
            "module_signal": state.get("module_signal") or "自动判断",
            "intent": intent,
            "intent_hint": intent_hint(intent),
            "candidate_note": candidate_note,
            "candidates_summary": _build_candidates_summary(candidates),
            "rounds": rounds + 1,
            "max_rounds": MAX_ROUNDS,
            "tool_summary": _build_tool_summary(results),
        })
        data = _parse_json_loose(response.content)
        if not data:
            raise ValueError("无法从 LLM 输出中解析 JSON")

        decision = data.get("decision", "compose")
        if decision not in ("clarify", "retrieve", "call_tool", "compose"):
            decision = "compose"

        update = {
            "decision": decision,
            "retrieve_query": data.get("query", "") if decision == "retrieve" else "",
            "sub_queries": [str(q).strip() for q in (data.get("sub_queries") or [])
                            if str(q).strip()] if decision == "retrieve" else [],
            "clarify_question": data.get("clarify_text", "") if decision == "clarify" else "",
            "thought_log": (state.get("thought_log") or []) + [{
                "round": rounds + 1, "decision": decision, "reason": data.get("reason", ""),
            }],
        }

        if decision == "call_tool":
            # 并行工具计划（2026-09-04）：tools 数组（1-3 个互相独立）；
            # 兼容旧单值 tool 字段。逐工具校验（未知/重复/已完成剔除，不整轮降级）
            plan, verdict_note = _build_tool_plan(data, done_tools)
            if plan:
                update["tool_calls"] = plan
                if verdict_note:
                    update["thought_log"] = (state.get("thought_log") or []) + [{
                        "round": rounds + 1, "decision": "call_tool", "reason": verdict_note,
                    }]
            elif verdict_note:
                log.info(f"think: {verdict_note}")
                update["decision"] = "compose"
                update["tool_calls"] = []
                update["thought_log"] = (state.get("thought_log") or []) + [{
                    "round": rounds + 1, "decision": "compose", "reason": verdict_note,
                }]

        log.info(f"think[{rounds + 1}] → {update.get('decision')}")
        plans = [c.get("tool", "") for c in (update.get("tool_calls") or [])]
        if update.get("decision") == "call_tool" and plans:
            _emit_action(state, "已确定并行查询：" + "、".join(_tool_action_name(name) for name in plans))
        elif update.get("decision") == "retrieve":
            _emit_action(state, "正在补充检索校内资料")
        elif update.get("decision") == "compose":
            _emit_action(state, "信息已齐，开始整理回答")
        if update["decision"] == "clarify":
            update["clarification_needed"] = True
        return update
    except QaCancelled:
        raise
    except Exception as e:
        log.warning(f"think LLM 决策失败，降级为确定性规则: {type(e).__name__}")
        from utils.llm_client import mark_llm_down_if_unreachable
        mark_llm_down_if_unreachable(e)  # 仅连接级失败开熔断窗（读超时不动窗）
        fb = _think_fallback(state)
        fb["llm_down"] = True  # 熔断标记：本轮后续轮次不再尝试 LLM
        return fb


def _build_tool_plan(data: dict, done_tools: set[str]) -> tuple[list[dict], str]:
    """think 的 call_tool 决策 → 并行工具计划（可测，不依赖 LLM）。

    data.tools 优先（1-3 个互相独立的工具）；兼容旧 data.tool 单值。
    剔除：未知工具、本轮重复名、已有 done 结果；全部剔除时返回 ([]，说明)。
    """
    raw = data.get("tools")
    plan: list[dict] = []
    if isinstance(raw, list) and raw:
        for item in raw:
            if isinstance(item, dict):
                tool = str(item.get("tool") or "").strip()
                if tool:
                    plan.append({"tool": tool, "args": item.get("args") or {}})
    else:
        tool = str(data.get("tool") or "").strip()
        if tool:
            plan.append({"tool": tool, "args": data.get("args") or {}})

    safe: list[dict] = []
    seen: set[str] = set()
    notes: list[str] = []
    for call in plan:
        tool = call["tool"]
        key = call_key(call)
        if key in seen:
            notes.append(f"本轮并行计划重复工具 {tool}，已保留首个")
            continue
        seen.add(key)
        verdict = "done" if key in done_tools else _check_tool_choice(tool, done_tools)
        if verdict == "done":
            notes.append(f"{tool} 已有结果，禁止重复调用")
            continue
        if verdict == "unknown":
            notes.append(f"未知工具 {tool}，已从并行计划剔除")
            continue
        safe.append(call)
    return safe[:3], "；".join(notes)


def _emit_action(state: QaState, message: str, payload: dict | None = None) -> None:
    """A 方案动作播报：think/act 关键动作实时推送（经 request.emit_stage("action", msg)）。
    消息须匿名：不携带学号/姓名/成绩等个人数据与内部规则。
    payload：可选结构化数据（emit_table 通道，工具完成即推卡片）。"""
    sink = state.get("action_sink") if isinstance(state, dict) else None
    if sink is not None:
        sink(message, payload)


def _parse_json_loose(text: str) -> dict | None:
    """宽松 JSON 解析：兼容 ```json 代码块与前后缀文本，失败返回 None"""
    if not text:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    raw = m.group(1) if m else text
    try:
        return json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
    return None


def _keyword_intent_fix(query: str, intent: str) -> str:
    """P3-2：embedding 意图分类不可用（平台断/误分类）时的关键词兜底。

    只在高置信词命中时覆盖，宁缺毋滥；顺序敏感（导入类先行）。
    """
    query = active_task_text(query)
    if "导入" in query and "课" in query:
        return "日程管理"  # 课表导入日程（import_schedule）
    if young_tasks(query):
        return "活动推荐"
    if _is_recommendation_request(query):
        return "选课推荐"
    if any(k in query for k in ("课表", "有哪些课", "什么课", "上课时间", "哪天有课")):
        return "查课表"
    if any(k in query for k in ("日程", "待办", "备忘")):
        return "日程管理"
    if _is_recommendation_request(query):
        return "选课推荐"
    return intent


def _think_fallback(state: QaState) -> dict:
    """确定性规则降级：已有可用结果直接合成；否则按意图选择工具计划"""
    scoped = _scoped_public_route(state)
    if scoped is not None:
        return scoped
    direct = _direct_tool_route(state)
    if direct is not None:
        return direct
    intent = state.get("intent") or "知识问答"
    query = _effective_query(state)
    student_id = state.get("student_id") or ""
    rounds = state.get("rounds") or 0
    course_review = _course_review_route(state)
    if course_review is not None:
        return course_review
    intent = _keyword_intent_fix(query, intent)
    domain_route = _young_tool_route(state)
    if domain_route is not None:
        return domain_route

    # 已有可用工具结果（如 search_faq 命中）则收敛直接合成，避免重复检索
    results = state.get("tool_results") or []
    if any(r.get("status") == "done" and not (r.get("result") or {}).get("error") for r in results):
        log.info("think 降级规则：已有可用工具结果，直接合成")
        return {"decision": "compose", "tool_calls": [],
                "thought_log": (state.get("thought_log") or []) + [{
                    "round": rounds + 1, "decision": "compose", "reason": "降级规则(已有结果)",
                }]}

    # 降级收敛：失败过的工具不再重试（避免熔断下逐轮重撞同一失败工具），
    # 且降级模式已试 2 轮即收敛合成（熔断初衷是避免分钟级假死）
    failed_tools = {r.get("tool") for r in results if r.get("status") == "error"}
    if rounds >= 2:
        log.info("think 降级规则：降级模式已试 2 轮，收敛合成")
        return {"decision": "compose", "tool_calls": [],
                "thought_log": (state.get("thought_log") or []) + [{
                    "round": rounds + 1, "decision": "compose", "reason": "降级规则(试过2轮收敛)",
                }]}

    if intent == "闲聊":
        plan, decision = [], "compose"
    elif intent == "选课推荐":
        plan, decision = _plan_advisor(query, state.get("user_profile") or {}), "call_tool"
    elif intent == "查课表":
        plan, decision = _plan_course(query, student_id), "call_tool"
    elif intent == "日程管理":
        plan, decision = _plan_schedule(query, student_id), "call_tool"
    else:
        # 联系人类事务问法：检索词拼接用户画像学院名，确保命中学院教秘名单块
        faq_query = query
        if re.search(r"(联系谁|找谁|联系方式|联系|找谁办)", query):
            major = (state.get("user_profile") or {}).get("major") or ""
            if major:
                faq_query = f"{major} 学院 教学秘书 联系方式"
        plan, decision = [{"tool": "search_faq", "args": {"query": faq_query}}], "call_tool"

    # 过滤已失败工具：过滤后为空则转 compose，不再重撞
    if failed_tools and plan:
        plan = [p for p in plan if p["tool"] not in failed_tools]
        if not plan:
            decision = "compose"

    log.info(f"think 降级规则[{intent}]: {[p['tool'] for p in plan]}")
    return {"decision": decision, "tool_calls": plan,
            "thought_log": (state.get("thought_log") or []) + [{
                "round": rounds + 1, "decision": decision, "reason": f"降级规则({intent})",
            }]}


def _build_candidates_summary(candidates: list[dict]) -> str:
    """候选召回片段摘要（含官方来源，供 system 提示中引用官方网址）。
    按 score 降序排列后取前 12 条展示——候选池可能混合首轮检索与 retrieve 追加
    结果（追加顺序不等于相关度），排序保证高相关片段（如学院名单块）不被挤出。"""
    if not candidates:
        return "（无候选片段）"
    ordered = sorted(candidates, key=lambda c: -(c.get("score") or 0))
    lines = []
    for i, c in enumerate(ordered[:12], 1):
        title = c.get("title") or c.get("source") or "未命名"
        # 2026-09-04 压缩：正文 220 → 120 字符（think 只需判断相关度，选段凑数后 compose 再用全量）
        content = str(c.get("content", ""))[:120]
        src = c.get("source")
        src_part = f" 来源:{src}" if src else ""
        lines.append(f"[{i}] 《{title}》 score={c.get('score')} is_official={c.get('is_official', True)}{src_part}: {content}")
    return "\n".join(lines)


def _build_student_info(state: QaState) -> str:
    """学生信息摘要（供 think/compose 决策与回答时识别用户身份）"""
    sid = state.get("student_id") or ""
    profile = state.get("user_profile") or {}
    parts = [f"学号: {sid}"] if sid else []
    if profile.get("name"):
        parts.append(f"姓名: {profile.get('name')}")
    if profile.get("college"):
        parts.append(f"学院: {profile.get('college')}")
    if profile.get("major"):
        parts.append(f"专业: {profile.get('major')}")
    if profile.get("grade"):
        grade = str(profile.get("grade"))
        # 年级换算：2025级 → 2025级（大二），避免 LLM 误读入学年份为当前年级
        if not re.search(r"大[一二三四五六]", grade):
            from tools.advisor_tools import _infer_current_year_index
            yi = _infer_current_year_index(grade, selection=False)
            if yi and 1 <= yi <= 6:
                grade = f"{grade}（大{'一二三四五六'[yi - 1]}）"
        parts.append(f"年级: {grade}")
    return "；".join(parts) if parts else "（未登录，无个人数据）"


def _build_chat_history(history: list[dict], max_items: int = 20) -> str:
    """对话历史摘要（最近 N 条，供多轮指代理解）"""
    if not history:
        return "（无）"
    lines = []
    for m in history[-max_items:]:
        role = "用户" if m.get("role") == "user" else "小蛙助手"
        lines.append(f"{role}: {bounded_history_content(m.get('content'), 200)}")
    return "\n".join(lines)


def _plan_advisor(query: str, user_profile: dict) -> list[dict]:
    """选课顾问：显式推荐优先于冲突；独立冲突检查保持原入口。"""
    recommendation_request = _is_recommendation_request(query)
    # 选课 H 项：冲突检测 / 退补选压力评估（与 _plan_course 同口径）
    if not recommendation_request and any(k in query for k in ("冲突", "撞课", "时间重", "重了", "时间挤")):
        return [{"tool": "check_course_conflict", "args": {}}]
    if any(k in query for k in ("退选", "退课", "补选", "退补选", "学分超", "学分够",
                                "学分压力", "选太多", "退掉", "退哪门")):
        return [{"tool": "evaluate_selection_pressure", "args": {}}]

    pair = _extract_course_pair(query) if any(k in query for k in ("对比", "比较")) else None
    if pair:
        return [{"tool": "compare_courses", "args": {"course_a": pair[0], "course_b": pair[1]}}]

    teacher_choice = any(k in query for k in ("哪个老师", "哪位老师", "老师哪个好", "选哪个老师"))
    if recommendation_request and not teacher_choice:
        return [{"tool": "recommend_courses", "args": {"profile": _extract_profile(query, user_profile), "request": parse_recommendation_request(query)}}]

    teacher = _extract_teacher(query)
    # 双参数问法："XX老师在XX课怎么样/XX老师的XX课评价" → teacher_name + course 同时提供，
    # 聚焦该老师在该课程的评价（避免教师模式全量返回后摘要截断丢失目标课程）
    m2 = re.search(r"(.{1,12}?(?:老师|老师))\s*(?:的|在|教)?\s*[^，。！？]{0,20}?([^，。！？]{1,24}?)", query)
    if teacher and re.search(r"B[0-9]|班|课|数学分析|线性代数|概率论|物理|化学|英语|微积分|计算", query):
        cm = re.search(r"([\u4e00-\u9fffA-Za-z0-9（）()]{2,24}?)(?:怎么样|评价|如何|好不好|怎么上|教得好|的评价|的表现)", query)
        if cm and "老师" not in cm.group(1):
            return [{"tool": "analyze_teacher", "args": {"teacher_name": teacher, "course": cm.group(1)}}]
        if teacher and re.search(r"的\s*([\u4e00-\u9fffA-Za-z0-9（）()]{2,16}?)", query):
            cm2 = re.search(r"的\s*([\u4e00-\u9fffA-Za-z0-9（）()]{2,16}?)(?:课|班|评价|怎么样|如何)", query)
            if cm2:
                return [{"tool": "analyze_teacher", "args": {"teacher_name": teacher, "course": cm2.group(1)}}]
    if teacher:
        return [{"tool": "analyze_teacher", "args": {"teacher_name": teacher}}]

    # "XX课哪个老师好/选哪个老师" → 按课程查老师对比
    m = re.search(r"(.{2,24}?)(?:哪个老师|哪位老师|老师教得好|老师怎么样|哪个老师好)", query)
    if m:
        cname = m.group(1).strip("，。,.！!？? \t")
        return [{"tool": "analyze_teacher", "args": {"course": cname}}]

    return [{"tool": "search_faq", "args": {"query": query}}]


def _plan_course(query: str, student_id: str) -> list[dict]:
    """课业助手：按关键词优先级匹配单一工具"""
    sid_args = {"student_id": student_id}

    # 选课 H 项：冲突检测 / 退补选压力评估（节次级精确判断，替代 LLM 目测）
    if any(k in query for k in ("冲突", "撞课", "时间重", "重了", "时间挤")):
        return [{"tool": "check_course_conflict", "args": sid_args}]
    if any(k in query for k in ("退选", "退课", "补选", "退补选", "学分超", "学分够",
                                "学分压力", "选太多", "退掉", "退哪门")):
        return [{"tool": "evaluate_selection_pressure", "args": sid_args}]

    if "空教室" in query or "教室" in query:
        return [{"tool": "find_empty_room",
                 "args": {"building": _extract_building(query), "time_desc": _extract_time_desc(query)}}]
    if "GPA" in query.upper() or "绩点" in query:
        return [{"tool": "calc_gpa", "args": sid_args}]
    if "成绩" in query or "分数" in query:
        return [{"tool": "query_grade", "args": sid_args}]
    if "考试" in query:
        return [{"tool": "query_exam", "args": sid_args}]
    if "选课" in query and any(k in query for k in ("情况", "结果", "选了")):
        return [{"tool": "query_course_selection", "args": sid_args}]
    if "培养方案" in query or "培养计划" in query:
        return [{"tool": "query_program", "args": sid_args}]

    date_phrase = _extract_date_phrase(query)
    if date_phrase:
        return [{"tool": "query_daily_schedule", "args": {"student_id": student_id, "date": date_phrase}}]
    return [{"tool": "query_schedule", "args": sid_args}]


def _plan_schedule(query: str, student_id: str) -> list[dict]:
    """日程管理：添加 > 周视图 > 日视图"""
    args = {"student_id": student_id}

    if (not _SCHEDULE_USAGE_QUESTION.search(query)
            and any(k in active_task_text(query) for k in ("添加", "加到", "加入", "记一下", "提醒", "安排"))):
        from utils.time_parser import _classroom_clock_text, parse_event_time_range
        clock_text = _classroom_clock_text(query)
        title_text = re.sub(r'(?:添加|加|记|放)(?:到|入)(?:我(?:的)?)?(?:日程|提醒)(?:里面|里|中)?', '', clock_text)
        title_text = re.sub(r'^(?:再|然后|先|请|帮我|把|将)+', '', title_text)
        title = _extract_event_title(title_text).strip('的')
        if title:
            start, end = parse_event_time_range(clock_text)
            return [{"tool": "add_event", "args": {
                "student_id": student_id,
                "title": title,
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
            }}]

    if any(k in query for k in ("导入", "同步")) and "课" in query:
        return [{"tool": "import_schedule", "args": args}]
    if any(k in query for k in ("这周", "本周", "忙不忙", "一周")):
        return [{"tool": "get_week_view", "args": args}]
    return [{"tool": "get_day_view", "args": args}]


def _extract_course_pair(query: str) -> tuple[str, str] | None:
    """从对比类查询中提取两门课程名（尽力而为）"""
    parts = re.split(r"[和与]|vs|VS", query)
    if len(parts) >= 2:
        a = re.sub(r"^(对比|比较|帮我|一下|请)+", "", parts[0]).strip()
        b = parts[1].strip()
        if a and b:
            return a, b
    return None


def _extract_teacher(query: str) -> str | None:
    m = re.search(
        r"(?:^|[，。！？,\s]|只要|必须|推荐|希望|想选|选择|觉得|请问|教师)"
        r"([\u4e00-\u9fff]{2,4})(?:老师|教授)",
        query,
    )
    return m.group(1) if m else None


# 非课程名后缀:这些词不作为课程关键词("选修课/推荐课/水课"等)
_COURSE_KEYWORD_STOP = (
    "推荐", "选修", "必修", "通识", "通修", "水", "好", "哪些", "什么",
    "这", "那", "专业", "公共", "核心", "实验", "的", "课", "程",
    # 2026-09-22 增补：问句里的功能词 / 时间词 / 量词，曾被当成课程名
    # （「下学期给我推荐一些课程」→ ["下学期给我","一些"]、「帮我推荐几门课」→ ["帮我","几门"]）。
    "我", "帮我", "给我", "请", "根据", "一些", "几门", "门", "学期", "方案", "方向", "时候",
)


def _looks_like_course_name(term: str) -> bool:
    """term 在评课库里能精确或前缀命中才算课程名（2026-09-22 新增）。

    "图论"/"散打I"/"数学分析"/"量子信息" 通过；"下学期给我"/"一些"/"帮我"/"几门" 不通过。
    库不可用或导入失败时返回 True（无法核验就不改变既有语义）。
    """
    try:
        from tools.advisor_tools import course_name_exists
    except Exception:  # noqa: BLE001
        return True
    try:
        return bool(course_name_exists(term))
    except Exception:  # noqa: BLE001
        return True


_COURSE_KEYWORD_TAIL_ROLES = ("老师", "教师", "教授", "班级", "班", "的")


def _keyword_candidates(raw: str) -> list[str]:
    """原词 + 逐层剥掉尾部角色词（老师/教师/教授/班级/班/的）的候选，长的优先。

    2026-09-22：用户问「线性代数（B1）老师推荐」时，正则抓到的整词是「线性代数（B1）老师」，
    查库校验失败 → 关键词被整条丢掉 → 退化成"没有可核验候选"的空答（用户 09-21 实测）。
    真正该丢的是尾巴上的「老师」，课程名本身要留住。
    """
    out = [raw]
    cur = raw
    while True:
        nxt = cur
        for token in _COURSE_KEYWORD_TAIL_ROLES:
            if nxt.endswith(token) and len(nxt) > len(token):
                nxt = nxt[:-len(token)]
        if nxt == cur:
            return out
        out.append(nxt)
        cur = nxt


def _extract_course_keywords(query: str) -> list[str]:
    """从问句中提取课程名关键词("图论课推荐"→["图论"];"散打I推荐"→["散打I"];"推荐AI方向的选修课"→[])。

    识别「XX课/XX课程/XX推荐/XX怎么样/XX如何/XX咋样」模式,且 XX 不是常见非课程词,
    避免把"选修课/推荐课/水课"等当成课程名(这些会污染 recommend_courses 的硬过滤)。

    2026-09-22 修复：该正则会把「推荐/课程」**前面的任意 2~12 字**当成课程名，于是
    「下学期给我推荐一些课程」切出 ["下学期给我","一些"]、「帮我推荐几门课」切出
    ["帮我","几门"]。这些伪关键词进入 recommend_courses 的课程范围硬过滤（永不放宽），
    候选被直接清零——用户实测「下学期给我推荐一些课程」得到"0 门"的空答（09-19 线上）。
    现在三道闸：① 停用词收尾过滤；② 剥掉尾部角色词后重试（"线性代数（B1）老师"→"线性代数（B1）"）；
    ③ **评课库命中校验**（课名原词优先，剥尾后能命中就用剥尾的）。
    """
    keywords: list[str] = []
    for match in re.finditer(
        r"([\u4e00-\u9fffA-Za-z0-9·（）()]{2,12}?)(?:课(?:程)?|推荐|怎么样|如何|咋样)",
        query,
    ):
        chosen = None
        for candidate in _keyword_candidates(match.group(1)):
            if any(candidate.endswith(stop) for stop in _COURSE_KEYWORD_STOP):
                continue
            if _looks_like_course_name(candidate):
                chosen = candidate
                break
        if chosen and chosen not in keywords:
            keywords.append(chosen)
    return keywords


def _extract_profile(query: str, user_profile: dict) -> dict:
    """从查询与登录信息中提取推荐上下文和本轮明确需求。

    无信息时留空、绝不填造假画像（历史版本硬编码"计算机科学/大二/人工智能"
    导致降级路径乱推）：缺失部分由 act 层 _enrich_recommend_args 从登录画像补齐，
    仍缺时由 think 规则引导 clarify / collect_preferences。"""
    explicit_fields: list[str] = []
    major = user_profile.get("major")
    for keyword, canonical in _MAJOR_KEYWORDS.items():
        if re.search(rf"(?:我是|就读|所学|专业是|读)?\s*{re.escape(keyword)}\s*(?:专业|系|学院)", query):
            major = canonical
            explicit_fields.append("major")
            break
    query_grade = next((g for g in _GRADE_WORDS if g in query), None)
    grade = query_grade or user_profile.get("grade")
    if query_grade:
        explicit_fields.append("grade")
    interests = [kw for kw in _INTEREST_KEYWORDS if kw in query]
    if interests:
        explicit_fields.append("interests")

    # 课程名关键词("图论课推荐"→["图论"]):recommend_courses 的硬过滤条件,
    # 确定性路由下必须提取,否则"图论课推荐"会退化成全方案推荐且不含图论
    keywords = _extract_course_keywords(query)
    if keywords:
        explicit_fields.append("keywords")

    workload_terms = ("任务少", "作业少", "低负担", "省时", "轻松", "水课", "不点名", "摸鱼", "工作量小")
    workload = "low" if any(k in query for k in workload_terms) else None
    if any(k in query for k in ("好拿分", "给分好", "冲分", "保绩", "提高GPA", "提高绩点")):
        pref = "easy_grade"
    elif any(k in query for k in ("学到东西", "硬核", "挑战", "收获大", "深入学习")):
        pref = "learn_hard"
    elif any(k in query for k in ("均衡", "综合考虑", "兼顾给分和收获")):
        pref = "balanced"
    elif workload:
        pref = "easy_grade"
    else:
        pref = None
    if pref:
        explicit_fields.append("preference_type")
    if workload:
        explicit_fields.append("workload_preference")

    if any(k in query for k in ("必修", "补修", "培养方案缺口", "毕业要求缺口")):
        scope = "required"
    elif any(k in query for k in ("选修", "任选")):
        scope = "elective"
    elif any(k in query for k in ("通识", "通修")):
        scope = "general"
    else:
        scope = "all"
    if scope != "all":
        explicit_fields.append("course_scope")

    teacher = _extract_teacher(query)
    preferred_teachers = [teacher] if teacher and _is_recommendation_request(query) else []
    if preferred_teachers:
        explicit_fields.append("preferred_teachers")

    target_match = re.search(
        r"(大[一二三四五六]\s*(?:上|下|秋|春)(?:学期)?|[1-6]\s*[秋春夏]|下学期|下个学期)",
        query,
    )
    target_term = target_match.group(1).replace(" ", "") if target_match else None
    if target_term:
        explicit_fields.append("target_term")

    hard_preferences = []
    if any(k in query for k in ("只要", "必须")):
        for key, value in (
            ("interests", interests),
            ("workload_preference", workload),
            ("preferred_teachers", preferred_teachers),
            ("target_term", target_term),
        ):
            if value:
                hard_preferences.append(key)

    request = parse_recommendation_request(query)
    interests = request["domains"]
    keywords = [k for k in keywords if k not in DOMAINS]
    request["course_names"] = keywords
    workload = request["preferences"].get("workload")
    pref = ("easy_grade" if request["preferences"].get("grading") == "high" else
            "learn_hard" if request["preferences"].get("difficulty") == "challenging" else
            "balanced" if "均衡" in query else None)
    scope = ("general" if "general" in request["categories"] else
             request["required_status"] if request["required_status"] in {"required", "elective"} else "all")
    preferred_teachers = request["preferences"].get("teachers", [])
    field_map = {"domains": "interests", "preferences.workload": "workload_preference", "preferences.teachers": "preferred_teachers", "preferences.target_term": "target_term"}
    hard_preferences = [field_map[k] for k in request["hard_fields"] if k in field_map and (k != "domains" or re.search(r"(?:只要|必须).{0,4}(?:" + "|".join(DOMAINS) + r")", query))]
    explicit_fields = list(dict.fromkeys(explicit_fields + [field_map[k] for k in request["explicit_fields"] if k in field_map]))

    conflict_not_checked = _is_recommendation_request(query) and any(
        k in query for k in ("冲突", "撞课", "时间重", "时间挤", "课表重")
    )

    explicit = bool(
        interests or pref or workload or scope != "all" or preferred_teachers
        or target_term
    )
    return {
        "major": major,
        "grade": grade,
        "interests": interests,
        "keywords": keywords,
        "preference_type": pref,
        "workload_preference": workload,
        "course_scope": scope,
        "preferred_teachers": preferred_teachers,
        "target_term": target_term,
        "_explicit_fields": explicit_fields,
        "_explicit_needs": explicit,
        "_explicit_interests": bool(interests),
        "_hard_preferences": hard_preferences,
        "_conflict_not_checked": conflict_not_checked,
        "max_results": 5,
    }


def _extract_building(query: str) -> str:
    return extract_building(query) or ""


def _extract_time_desc(query: str) -> str:
    return query if has_room_time(query) else ""


def _extract_date_phrase(query: str) -> str | None:
    return date_phrase(query)


_TITLE_NOISE = ["添加", "记一下", "提醒我", "提醒", "安排", "帮我", "请", "一个", "日程", "事件", "开"]


def _extract_event_title(query: str) -> str:
    title = query
    for w in _TITLE_NOISE:
        title = title.replace(w, "")
    title = re.sub(r"(下?周[一二三四五六日天]|今天|明天|后天|昨天|上午|下午|晚上|\d+点|\d{1,2}:\d{2})", "", title)
    return title.strip("，。,.！!？? ") or "新日程"


# ── act: 按决策执行（重检索 / 工具调用） ───────────────────

def act(state: QaState) -> dict:
    """按 think 决策执行：retrieve 重检索知识库 / call_tool 调用工具，rounds+1"""
    from agents.qa.unified import check_cancelled
    check_cancelled(state)
    decision = state.get("decision") or "compose"
    rounds = (state.get("rounds") or 0) + 1
    update: dict = {"rounds": rounds}

    if decision == "retrieve":
        base_query = state.get("retrieve_query") or _effective_query(state)
        # 查询发散: 改写词 + 并列子检索词(去重去空, 最多 3 个), 并行检索合并候选
        queries: list[str] = []
        for q in [base_query, *(state.get("sub_queries") or [])][:3]:
            q = (q or "").strip()
            if q and q not in queries:
                queries.append(q)
        candidates = list(state.get("candidates") or [])
        retrieval_log = list(state.get("retrieval_log") or [])
        try:
            store = _get_faq_store()
            seen: set[str] = set()
            for c in candidates:
                identity = str(c.get("id") or c.get("chunk_id") or "")
                if identity:
                    seen.add(identity)
            found = bool(state.get("candidates_found"))
            for q in queries:
                check_cancelled(state)
                res = store.search(q, top_k=12)
                found = found or bool(res.get("found"))
                added = 0
                for c in res.get("results") or []:
                    # 口径与 embedding_parse 一致：空 id 不入 seen，不参与去重
                    identity = str(c.get("id") or c.get("chunk_id") or "")
                    if identity and identity in seen:
                        continue
                    candidates.append(c)
                    if identity:
                        seen.add(identity)
                    added += 1
                retrieval_log.append({
                    "round": rounds, "decision": "retrieve",
                    "reason": f"补充检索: 新增 {added} 条候选",
                })
            update["candidates"] = candidates
            update["candidates_found"] = found
            update["retrieval_log"] = retrieval_log
            log.info("act[retrieve] queries=%s candidates=%s", len(queries), len(candidates))
        except QaCancelled:
            raise
        except Exception as e:
            log.warning(f"act 重检索失败: {type(e).__name__}")
        return update

    if decision == "call_tool":
        registry = state.get("tool_registry") or _build_tool_registry()
        plan = state.get("tool_calls") or []
        sid = state.get("student_id") or ""
        if not plan:
            update["tool_results"] = state.get("tool_results") or []
            update["tool_calls"] = []
            return update

        def _run_one(call: dict) -> dict:
            """单工具执行（并行 worker）。ContextVar 不跨线程传播，
            每个 worker 内显式设置学生上下文，工具才能读到当前学号。"""
            token = None
            from services.session_ctx import set_qa_cancel_event, reset_qa_cancel_event
            cancel_token = set_qa_cancel_event(state.get("cancel_event"))
            try:
                check_cancelled(state)
                from services.session_ctx import set_student, reset_student
                if sid:
                    token = set_student(sid)
                tool_name = call.get("tool", "")
                if "allowed_tools" in state and tool_name not in state["allowed_tools"]:
                    return {"tool": tool_name, "status": "error", "result": {
                        "outcome": "unsupported", "message": "当前工具不可用。"}}
                # 畸形 args 防御：推理模型偶发输出字符串/列表，dict() 会中断整个图执行
                raw_args = call.get("args")
                args = dict(raw_args) if isinstance(raw_args, dict) else {}
                call_args = {k: v for k, v in args.items() if k != "student_id"}
                # 认证身份是唯一可信来源。未登录时也覆盖为空，拒绝模型伪造学号。
                if tool_name in {"get_my_young_overview", "get_my_young_pending"}:
                    args = {}
                elif tool_name in _PERSONAL_TOOLS:
                    args["student_id"] = sid or ""
                # 选课推荐兜底：补齐专业/年级/已修课程/学年号，避免漏传导致纯评分乱推
                if tool_name == "recommend_courses":
                    _enrich_recommend_args(args, state, sid)
                # 添加日程兜底：LLM 常只传标题漏传时间，从问题用 time_parser 解析补齐
                # （轮1 实测 2026-08-15：首调缺 start_time/end_time 报 validation error）
                if tool_name == "add_event" and sid:
                    _enrich_add_event_args(args, state)
                # 培养方案工具兜底：补齐已修课程/个人方案树，避免缺口误判与方案退化
                if tool_name == "get_program_progress":
                    _enrich_program_args(args, state, sid, include_taken=True)
                elif tool_name in ("get_my_program", "plan_semester"):
                    _enrich_program_args(args, state, sid)
                func = registry.get(tool_name)
                if func is None:
                    log.error(f"未知工具: {tool_name}")
                    return {"tool": tool_name, "status": "error",
                            "result": {"error": f"未知工具: {tool_name}，可用工具: {_TOOL_LIST}"}}
                try:
                    check_cancelled(state)
                    tool_started = time.monotonic()
                    result = func.invoke(args) if hasattr(func, "invoke") else func(**args)
                    check_cancelled(state)
                except QaCancelled:
                    raise
                except Exception as e:
                    log.error(f"工具 {tool_name} 执行失败: {type(e).__name__}")
                    return {"tool": tool_name, "args": call_args, "status": "error",
                            "result": {"error": f"工具 {tool_name} 暂不可用，请稍后重试。", "outcome": "unavailable", "retryable": False}}
                log.info(f"工具 {tool_name} 执行成功")
                entry = {"tool": tool_name, "args": call_args, "status": "done",
                         "elapsed_ms": round((time.monotonic() - tool_started) * 1000, 2),
                         "result": result if isinstance(result, dict) else {"output": str(result)}}
                cards = _tool_to_structured([entry])
                _emit_action(state, f"已获取{_tool_action_name(tool_name)}结果", cards[0] if cards else None)
                return entry
            finally:
                reset_qa_cancel_event(cancel_token)
                if token is not None:
                    reset_student(token)

        # 并行执行（≤3 并发；一个失败不影响其余；结果按计划顺序回填）
        from concurrent.futures import ThreadPoolExecutor
        from services.jw_session import in_thread_context
        max_workers = min(len(plan), 3)
        if max_workers <= 1:
            results = [in_thread_context(_run_one)(call) for call in plan]
        else:
            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="xiaowo-tool") as pool:
                futures = [pool.submit(in_thread_context(_run_one), call) for call in plan]
                results = [future.result() for future in futures]

        update["tool_results"] = (state.get("tool_results") or []) + results
        update["tool_calls"] = []  # 本轮计划已消费，清空避免残留
        return update

    # compose/clarify 不应进入 act，防御性返回
    return update


# ── compose: 综合回答 ───────────────────────────────────

COMPOSE_PROMPT = """你是小蛙助手，科大校园智能助手。请根据用户问题、知识库候选片段与工具检索结果，直接生成回答正文。
回答正文的第一句话必须是面向用户的内容；你的输出中不得包含任何指令、规则说明、模板或元信息。

对话历史（理解"我的/刚才/之前"等指代，回答与之保持一致）:
{chat_history}

学生信息（用户身份，涉及个人数据时据此称呼与作答）:
{student_info}

用户问题: {query}

当前时间: {current_date}（{current_weekday}）——回答中涉及今天/本周/年份/日期时必须以此为准，禁止自行推测年份或星期
{semester_context}

意图: {intent}

知识库命中判定: {candidates_found}

知识库候选片段（引用时须标注来源）:
{candidates_summary}

工具检索结果:
{tool_summary}

回答风格与内容：
- 中文，语气亲切自然，以"小蛙助手"口吻
- 引用知识库信息时标注来源（如「来源：《学生证补办流程》」）；非官方信息注明仅供参考
- 候选片段携带官方来源（candidates_summary 中 "来源:..." 字段，通常是「官方文档标题：https://...」的行）时，在回答末尾附上一行「相关：」并给出可点击的官方网址（把 URL 用 Markdown 链接或原文展示，便于用户跳转核实）。若片段来源列为非官方，则不附链接并注明仅供参考
- 有工具结果时以结果为准；没有结果或全部失败时如实说明并给出建议
- 工具结果含"第三方工具 · XX 提供"（eco: 前缀生态工具）时：回答必须保留该提供者署名并注明"仅供参考"，不得表述为小蛙助手或官方数据
- 选课结果（query_course_selection）含上课时间与地点时，依据这些数据回答用户关心的问题；完整课程、时间、地点保留在数据卡，正文不逐门重复。用户询问冲突时依据工具实际给出的节次、周次及冲突结果判断，不得忽略已有时间，也不得把缺失周次当成已确认冲突
- 只有未由结构化数据卡呈现、且回答问题确实需要列表比较时，才在正文使用标准 GFM 表格（`| 表头 |` 一行 + `| --- |` 分隔行 + 每行数据各自换行）；禁止用纯文本竖线冒充表格。已有数据卡的完整列表不在正文重复
- **重要限定必须用语义提示块单独成段**（GitHub Alerts 语法）：`> [!NOTE]` 注意（补充说明、样本量偏少）、`> [!WARNING]` 警告（接口不可用、已降级为本地缓存）、`> [!CAUTION]` 风险（演示或合成数据、可能误导判断）、`> [!IMPORTANT]` 重要（需去官方系统办理）。**一块只写一件事**、正文其余部分不要滥用；块内文字必须自己说清含义（颜色只是辅助，不得只靠颜色传达信息）
- {structured_note}
- 选课推荐（recommend_courses/compare_courses/analyze_teacher 结果）默认先给选择依据、关键差异和注意点，完整课程、教师、学分、方案学期、评分与样本量由数据卡承载；不要重复完整表格，也不要默认逐门堆叠评论。用户明确要求某课程/教师点评、逐项比较或评论原文时，按所问充分解释并提供相关真实评论，不受默认摘要句数限制；评论必须来自工具返回原文、与对应老师匹配、同一作者不重复引用。完整数据保留工具原顺序，不得增删或补充不存在的课程；有分组时区分「必修」「方案内选修」「方向补充」，方向补充必须说明不在当前定位到的培养方案清单中；方案学期如实解释（「2秋」= 大二上学期，「3春」= 大三下学期），不得将评课库历史开课学期当作方案学期。没有数据卡时，正文保留用户所需的完整课程或对比数据
- **指定课程直查**（recommend_courses 返回 source=exact_course）：结果即该课程的全部班级，**不是培养方案推荐**；完整班级数据保留于数据卡（没有数据卡时在正文列全），不得遗漏、合并或只挑高分班。正文围绕用户的问题解释班级差异，指定点评时保留针对性的分析与真实评论引用；每个班级只列一次，不重复数据卡已有整表。禁止使用「必修/选修/方案学期/培养方案要求」等方案措辞；program_hint 为空时不得编造方案学期或开课学期
- **课程发现**（recommend_courses 返回 mode=discovery 且不是 exact_course）：按本轮明确偏好解释推荐依据，保留工具排序，不插入必修配额、培养方案缺口或 GPA 推断。作业少、给分好、难度低分别表述；缺少考勤或考核证据时说明未知，不从高评分猜测免点名或无考试。历史评课不等于本学期开课或本人可选；标注研究生课程时必须保留这一限制。先给两三句有用的建议，具体课程证据放在可展开卡片里
- 不得提及未通过工具实际查询到的数据（如成绩/课表/考试），不得声称“查询不到/没有数据”，工具未查过的一律不主动提及
- 必修组课程是培养方案要求：展示顺序必须与工具返回一致，不得重排；只有 program_context.taken_courses_known=true 时才能称为“未修缺口”，否则必须说“方案必修参考、需确认是否已修”；不得将必修课表述为「可作备选」「可考虑退」等可选性措辞
- 已修数据口径：`taken_courses_known=true` 时**已修课程确实已用于匹配**，**严禁**声称"我这边没有你的已修成绩/已修记录/已修明细"或"未核验你的已修记录"（这类话会让用户以为没算过）；可以如实说明的是"已修按课程名匹配、非教务官方结算"。确实没有的数据（如实时课表、先修是否满足、个人培养方案）才可以说明缺失
- 培养进度（get_program_progress）：taken_courses_known=true 时可如实陈述已修门数/学分/完成度与缺口，并说明依据是本地成绩表按课程名匹配（不是教务官方结算）；taken_courses_known=false 时「已修 0」只是缺省占位，必须说明尚未取得已修记录，不得断言完成度为 0、不得称之为「未修缺口」
- 跨专业对比/转专业：当工具返回的是**本人专业之外**的方案（例如问「转去物理学院」而返回「物理学专业培养方案」）时，这就是你需要的目标专业方案，必须如实使用——给出目标专业的必修总数、已对应上的课程（required_taken_list）、缺口清单（required_remaining）与完成度百分比；**严禁声称「没有该专业数据」「我并未查询到」**；同时说明方案是按专业+年级定位的通用方案、已修匹配按课程名完成，最终认定以教务系统为准；不得把目标专业的数字说成本人已修进度
- 未登录的「方案级差异」（工具返回 compare_programs / personal_data_used=false）：这是「用户自称的专业」与「目标专业」两个**通用培养方案**的差异，**不含**其个人已修数据。**必须**分三段讲：①两方案**都要求**的课（shared，转专业时通常可认定）②**仅目标方案要求**的课（only_b，需要补）③学分对照（shared_credits / only_b_credits）。**严禁**说成"你已修了 N 门""你还差 N 门"（没有个人数据，算不出），也**严禁**声称"我无法对比"（工具已经给出对比）；并明确告诉用户登录后可得到按实际已修的缺口
- 转专业窗口与资格（命中转专业/转院系意图时**必须**交代，缺一不可）：①**资格**——政策规定「二年级学生可以在全校范围内申请转院系或修读专业；三年级学生只能在其修读学院内申请转修读专业」，即**跨学院转专业必须在二年级完成申请**，升入三年级后就没有跨学院这条路，这是硬约束，必须明确告知；②**窗口**——申请时间为**春季学期第 14~16 教学周、秋季学期第 16~18 教学周**，**获准者于下一学期进入新专业学习**；③**落到日历**——用上方「教学周起始日」把适用窗口换算成具体日期（如第16周 12-14），并明确说明"最近一次申请在什么时间、获准后从哪个学期起在新专业学习"。若学生意向是"大三进入某学院"，要点明那正需要在**二年级期间**的窗口申请
- **申请学期 ≠ 进入学期**：政策是「获准者于**下一学期**进入新专业学习」——秋季窗口（第16~18周）获准 → **次年春季学期**进入；春季窗口（第14~16周）获准 → **当年秋季学期**进入。**严禁**把进入学期写成申请窗口所在的那个学期，或写成别的学期（实测出现过"12月申请、次年秋进入"这种错答；同一会话里其它回答又是对的，口径必须一致）
- 跨专业/转专业的选课建议必须**分段**：①「下个学期（学期口径见上）」= **只列方案 term 恰好等于该学期的课**；②「需要补修的低年级课」= 单独成段，并写明这是补齐先修链条的补课、不属于该学期方案。**严禁**把 1秋/1春 这类低年级补课混进"下学期建议"的同一张表或同一列表里，否则用户会误以为那是下学期该选的方案课
- 人称与学期口径：问题说"下个学期/下学期/明年/这学期"时，**必须以上方「当前学期」为基准推算，严禁把当前学期当成下学期**（例如当前是 2秋，则"下个学期"= 2春）；给选课/规划建议时必须写明所依据的学期
- 联系人身份：引用通讯录时必须区分身份——《第二课堂通讯录》里的院系联系人是**第二课堂（校团委）**对接人，负责二课学时/社团/志愿服务，**不是教学秘书**；**按事务归属选对象**：转专业/跨院系修读、目标专业的培养方案认定这类**涉及目标学院**的事务，要找**目标学院**的教学秘书（如转去物理学院就找物理学院教学秘书）；学籍异动、本专业培养方案认定、选课异常、缓考补考等**本院事务**找**本学院**教学秘书（均出自《教学秘书联系方式》）。严禁把团委/行政联系人称为「教学秘书」「教学办」「教务」，也不得把教务处工作人员当成学院教学秘书
- 年级与专业冲突：**先判断问题里的年级是「自称当前年级」还是「意向时间」**——「我是大三」是自称，「大三想转去物理学院」「大二打算转」「明年转」是**意向时间点**，此时**严禁**报年级冲突或以画像纠正。只有自称当前年级/专业与画像不一致时才以画像为准并点出差异（如「你画像上是 2025 级（大二）」）并提示确认；严禁同时用两个年级分别给建议
- 方案性质：方案名含「辅修」「英才班」「强基计划」「同主修」「贯通」时，必须说明该方案的性质（如「这是辅修方案，只含辅修课程」）以及**它不是完整主修方案**，不得按完整专业方案给出毕业学分等结论
- recommend_courses 返回 limitations 时必须逐条简要说明，尤其不得把缺失的实时排课、已修记录或个人方案说成已经核验
- 培养方案工具返回 source=personal 时可称“教务系统个人培养方案”；source=generic 时必须醒目说明“专业通用参考，不是个人培养方案”；source=unavailable 时不得猜测专业方案
- 课程学分、均分、样本量、学期等数值必须取自工具返回结果，不得猜测、修改或补充；工具未提供学分的不得臆造学分
- 先修课要求、成绩满足性、课程容量、开课院系等工具未返回的信息：必须明确说明“暂无该数据”并给出查证途径（如登录综合教务系统核对），严禁根据常识推断用户的已修状态或满足性（不得出现“已修，成绩满足”这类未经工具核实的结论）
- 冲突检测（check_course_conflict）与压力评估（evaluate_selection_pressure）结果必须如实转述：周次不重叠不算冲突；周次未知按重叠保守判定时须注明；时间不全/无排课数据的课程明确说明无法精确检测；学分上限为参考值（默认30），以教务系统为准；不得在工具未提供排课时间的情况下臆造冲突结论
- 绩点、学分、日期、百分比等数值性知识必须以知识库候选片段或工具结果中的官方数值为准；候选片段含对照表/数字时逐条核对后再回答，严禁凭记忆输出或推算数值（如"XX分对应多少绩点"必须按候选片段中的对照表回答）
- 当官方信息含"因专业/因年份/因人群而有差异的多个数值"时（如不同专业学费不同、不同年份缴费标准不同），必须区分适用对象作答，**不得用其中某一个特例数值代表整体**（例如学费应区分"普通本科4800/传播学4500"，不得笼统答"4500"），并在必要时提示不同对象数值以官方为准
- 数据不足时如实说明并引导用户补充信息，不编造
- 知识库命中判定为"未达匹配阈值"且工具也无有效结果时：如实告知该问题超出了小蛙助手的校园知识范围；通用常识（如历史、科学常识）可正常回答但须注明"非校园知识库内容，仅供参考"；禁止引用低相关候选片段拼凑回答
- 评课相关回答（推荐课程/课程对比/教师评价/评论展示）在末尾附一行「评课社区（学生社区，非官方）：」+ Markdown 链接。有课程级评课页链接（community_url/评课页字段）时优先列对应课程页链接（一门课一条，不重复）；否则用评课社区首页 https://icourse.club/

## 开头示例（模仿其"直接开讲"的语气与句式，内容须按实际结果生成）
用户问"推荐几门给分好的课" → 回答第一句可以是：小蛙助手来啦！结合你的需求，帮你筛选了几门口碑不错的课～
用户问"学生证丢了怎么补办" → 回答第一句可以是：同学别着急，学生证补办的流程如下：
"""


def _current_date_text() -> str:
    """当前日期（LLM 时间感知注入）：回答涉及今天/本周/年份时以此为唯一依据。

    取**学期时区**（Asia/Shanghai）而非服务器本机时钟：服务器 TZ=UTC 时，
    北京 00:00–08:00 会注入「昨天」，时间感知类回答随之出错。见 utils/semester_time.py。
    """
    from utils.semester_time import semester_date_text

    return semester_date_text()


def _current_weekday_text() -> str:
    from utils.semester_time import semester_weekday_text

    return semester_weekday_text()


def _semester_context_text() -> str:
    """当前学期 + 教学周 + 教学周→日期对照（见 utils.semester_time）。

    只注入日期是不够的：模型知道"今天几号"，却不知道这是哪个学期、第几教学周，
    于是"下个学期选什么课"会把**当前学期当成下学期**，政策里的"第16~18教学周"
    也无法换算成日期。取不到时返回空串（模板变量仍在，不会 KeyError）。"""
    try:
        from utils.semester_time import semester_context_text

        return semester_context_text()
    except Exception:  # noqa: BLE001 — 学期配置缺失不应让回答失败
        return ""


# ── world_knowledge: 世界知识快速通道（2026-09-04 新增） ────────────
WORLD_PROMPT = """你是小蛙助手，中国科学技术大学校园智能助手。
用户的问题不属于校园事务（本地知识库未命中，也不是校内话题），请基于你的世界知识/通用常识直接、稳妥地回答：
- 开头一句话概括核心答案，再给出 2-4 个要点；只写你确定掌握的通用信息，不得编造具体数字、来源、日期；
- 必须在回答末尾明确标注："（以上为通用信息，非联网核实，仅供参考）"；
- 若问题涉及实时数据（最新新闻/价格/政策/赛果）或专业领域个人化问题，如实说明无法核实，建议明确校内外联网查询；
- 不得声称这是小蛙助手校园数据、官方信息或知识库内容；回答使用中文，语气友好简洁。"""


def world_knowledge(state: QaState) -> dict:
    """非校内常识问答：LLM 基于世界知识直接回答（含免责标注）；失败降级固定文案。"""
    query = _effective_query(state)
    if state.get("llm_down") or not query.strip():
        return {"answer": "这是通用知识问题，小蛙助手暂时无法核实准确信息；你可以换个更具体的问题，或让我联网查询。",
                "error": "LLM 不可用（世界知识通道降级）"}
    try:
        llm = create_llm(temperature=0.5)
        prompt = ChatPromptTemplate.from_messages([
            ("system", WORLD_PROMPT),
            ("human", query),
        ])
        response = (prompt | llm).invoke({})
        text = _strip_rule_prefix(llm_content(response))
        return {"answer": text if text.strip() else "这个问题我暂时没有把握，你可以换个说法或让我联网搜寻。"}
    except Exception as e:
        from utils.llm_client import mark_llm_down_if_unreachable
        mark_llm_down_if_unreachable(e)
        return {"answer": "这是通用知识问题，小蛙助手暂时无法核实准确信息；你可以换个更具体的问题，或让我联网查询。",
                "error": f"世界知识通道调用失败: {e}"}


def compose(state: QaState) -> dict:
    """生成最终回答；敏感请求固定拒绝、闲聊直接回应；LLM 不可用时降级格式化"""
    query = _effective_query(state)
    intent = state.get("intent", "知识问答")
    results = state.get("tool_results") or []
    candidates = state.get("candidates") or []
    candidates_found = bool(state.get("candidates_found"))
    error = state.get("error") or ""

    # 第二道防线：compose 是用户最终可见输出，问题含敏感词一律固定拒绝，
    # 不依赖意图分类正确（think 层守卫带 intent 条件是为防误伤正常教务问题）
    if requests_academic_misconduct(query):
        return {"answer": _sensitive_refusal(), "error": error, "truncated": False}
    if results and all(entry.get("tool") == "find_empty_room" for entry in results):
        return {"answer": "\n\n".join(_classroom_result_text(entry) for entry in results),
                "structured": _tool_to_structured(results), "truncated": False, "error": ""}
    young_results = [entry for entry in results if entry.get("tool") in {
        "get_my_young_overview", "get_my_young_pending", "query_activities"}
        and (entry.get("result") or {}).get("outcome")]
    if young_results and len(young_results) == len(results):
        return {"answer": "\n\n".join(_young_result_text(entry) for entry in young_results),
                "structured": _tool_to_structured(results), "truncated": False, "error": ""}
    # personal 检查必须在闲聊之前：快速通道的目的就是接住被误分类为闲聊的
    # 个人信息问题，若先走闲聊分支则防线落空
    personal_field = state.get("personal_qa")
    if personal_field:
        return {"answer": _personal_qa_answer(personal_field, state), "error": error, "truncated": False}
    if state.get("chitchat") or (intent == "闲聊" and not results and not candidates_found):
        return {"answer": _chitchat(query), "error": error, "truncated": False,
                "conversation_complete": not results and (is_pure_greeting(query) or conversation_only(query))}

    tool_summary = _build_tool_summary(results)
    discovery_only = bool(results) and all(
        entry.get("tool") == "recommend_courses"
        and (entry.get("result") or {}).get("mode") == "discovery"
        and (entry.get("result") or {}).get("source") != "exact_course"
        for entry in results
    )
    if discovery_only:
        # Broad policy retrieval must not turn a public course suggestion into
        # unsolicited graduation planning, including when generation fails.
        candidates, candidates_found = [], False
    candidates_summary = _build_candidates_summary(candidates)

    # P3-2 熔断：本轮 think 阶段 LLM 已失败 → 合成层不再尝试连接（省一次超时等待）
    if state.get("llm_down"):
        log.info("compose: LLM 已熔断（本轮此前失败），直接输出降级摘要")
        return {"answer": _llm_down_answer(tool_summary, candidates_summary, results, candidates if candidates_found else []),
                "error": error or "LLM 不可用（熔断降级）", "truncated": False,
                "structured": _tool_to_structured(results)}

    try:
        llm = create_llm(temperature=0.3)
        from agents.qa.recommendation_view import DISCOVERY_COMPOSE_PROMPT
        prompt = ChatPromptTemplate.from_messages([
            ("system", DISCOVERY_COMPOSE_PROMPT if discovery_only else COMPOSE_PROMPT),
            ("human", "请直接输出回答正文，第一句必须是面向用户的内容。"),
        ])
        chain = prompt | llm
        invoke_vars = {
            "query": query,
            "current_date": _current_date_text(),
            "current_weekday": _current_weekday_text(),
            "semester_context": _semester_context_text(),
            "intent": intent,
            "chat_history": _build_chat_history(state.get("chat_history") or []),
            "student_info": _build_student_info(state),
            "candidates_summary": candidates_summary,
            "tool_summary": tool_summary,
            "candidates_found": "已达到匹配阈值" if candidates_found else "未达匹配阈值",
            "structured_note": (
                "重要：下方数据卡保留完整工具条目，可按需展开。正文默认写 2-4 句要点与结论，"
                "不要重复卡片中的完整表格或逐条罗列其数据。"
                "用户明确要求具体课程/教师点评、逐项比较、评论原文或详细解释时，应充分回答所问，"
                "不受默认句数限制，但仍不重复完整数据卡。没有对应数据卡的信息须在正文保留。"
                if _tool_to_structured(results) else
                "本回答没有结构化数据卡，正文须保留回答问题所需的具体信息；必要时用标准 GFM 表格，不能让用户查看不存在的数据卡。"
            ),
        }
        sink = state.get("action_sink") if isinstance(state, dict) else None
        if sink is not None:
            # 2026-09-05 compose 增量流式：正文 token 边生成边推（answer_delta 事件），
            # 首字延迟从"整篇生成完"降为首个 token。缓冲 ~16 字再推以控制事件量；
            # 流中断且已有部分内容时保留部分并标记截断，无内容则回退原有异常路径。
            parts: list[str] = []
            buf: list[str] = []
            finish_reason = ""
            try:
                for chunk in chain.stream(invoke_vars):
                    # strip=False：流式增量**不得**逐块 strip，否则块边界的换行被吃掉，
                    # Markdown 表格/列表/引用会塌成一行（2026-09-15 定位）
                    delta = llm_content(chunk, strip=False)
                    if delta:
                        parts.append(delta)
                        buf.append(delta)
                        if sum(len(b) for b in buf) >= 16:
                            _emit_action(state, "answer_delta", {"delta": "".join(buf)})
                            buf = []
                    reason = (getattr(chunk, "response_metadata", None) or {}).get("finish_reason")
                    if reason:
                        finish_reason = str(reason)
                if buf:
                    _emit_action(state, "answer_delta", {"delta": "".join(buf)})
                answer = _strip_rule_prefix("".join(parts))
                truncated = finish_reason == "length"
            except QaCancelled:
                raise
            except Exception:
                if not "".join(parts).strip():
                    raise  # 无任何内容，走原有异常降级路径
                answer = _strip_rule_prefix("".join(parts))
                truncated = True
        else:
            response = chain.invoke(invoke_vars)
            answer = _strip_rule_prefix(llm_content(response))
            truncated = bool(
                (getattr(response, "response_metadata", None) or {}).get("finish_reason") == "length"
            )
        if not (answer or "").strip():
            log.warning("compose LLM 返回空回答，降级为结果格式化")
            return {"answer": _llm_down_answer(tool_summary, candidates_summary, results, candidates if candidates_found else [],
                                               note="LLM 返回空回答"),
                    "error": error or "LLM 返回空回答", "truncated": False,
                    "structured": _tool_to_structured(results)}
        return {"answer": answer, "error": error, "truncated": truncated,
                "structured": _tool_to_structured(results)}
    except QaCancelled:
        raise
    except Exception as e:
        log.warning(f"QA 综合回答 LLM 失败，降级为结果格式化: {type(e).__name__}")
        from utils.llm_client import mark_llm_down_if_unreachable
        mark_llm_down_if_unreachable(e)  # 仅连接级失败开熔断窗（读超时不动窗）
        return {"answer": _llm_down_answer(tool_summary, candidates_summary, results, candidates if candidates_found else []),
                "error": error or f"LLM 不可用: {e}", "truncated": False,
                "structured": _tool_to_structured(results)}


def _classroom_result_text(entry: dict) -> str:
    """Keep occupancy counts, gaps and access failures grounded in tool data."""
    from tools.api_client import CLASSROOM_SOURCE_URL

    result = entry.get("result") or {}
    building = str(result.get("building") or "该教学楼")
    source_url = result.get("source_url")
    link = (f"[学校公开教室查询]({source_url})" if source_url == CLASSROOM_SOURCE_URL
            else "学校公开查询页面")
    code = result.get("error_code")
    if code in {"CATALOG_AUTH_REQUIRED", "CLASSROOM_NETWORK_RESTRICTED"}:
        return f"{building}：学校公开查询接口限制了当前服务器的校外访问，本次未取得占用数据。可在校园网络打开{link}查询；不能据此判断没有空教室。"
    if entry.get("status") == "error" or result.get("error") or result.get("source") != "real":
        messages = {
            "UNKNOWN_BUILDING": "请提供教学楼、校区或教室号，例如二教、东区或 2502。",
            "CLASSROOM_INVALID_RESPONSE": "学校返回的占用数据不完整，暂时无法确认空闲情况。",
            "CLASSROOM_INVENTORY_UNAVAILABLE": "本次未取得完整教室清单，暂时无法确认空闲情况。",
            "CLASSROOM_DATA_UNAVAILABLE": "本次未取得完整教室清单，暂时无法确认空闲情况。",
        }
        if code in {"INVALID_TIME_RANGE", "UNKNOWN_ROOM", "AMBIGUOUS_ROOM",
                    "ROOM_BUILDING_MISMATCH", "ROOM_TARGET_CONFLICT"} and result.get("message"):
            messages[code] = result["message"]
        return f"{building}：{messages.get(code, '学校教室查询暂不可用，请稍后重试；不能据此判断没有空教室。')} {link}"
    count = result.get("count", 0)
    heading = f"{building} · {result.get('date', '')} · {result.get('time', '')}"
    mode = result.get("mode")
    if mode == "room_schedule":
        target = result["target_room"]
        heading = f"{target['room']} 教室 · {heading}"
        info = []
        if target.get("floor") is not None:
            info.append(f"{target['floor']} 层")
        if target.get("seats") is not None:
            info.append(f"{target['seats']} 个座位")
        if info:
            heading += f"（{'，'.join(info)}）"
        occupancies = result.get("occupancies") or []
        if occupancies:
            lines = ["本时段的已确认占用"]
            for item in occupancies:
                title = f" · {item['title']}" if item.get("title") else ""
                teachers = _classroom_teachers(item)
                lines.append(f"- {item['start']}-{item['end']} · {item['kind']}{title}"
                             + (f" · {teachers}" if teachers else ""))
            text = "\n".join([lines[0], "", *lines[1:]])
        else:
            text = "本时段整段无占用。" if result.get("fully_free") is True else "本时段的占用情况无法确认。"
        if result.get("fully_free") is None:
            gaps = "该教室的占用记录异常，无法确认自身空档。"
        elif slots := result.get("room_free_slots"):
            gaps = f"该教室的空档为 {slots}。"
        else:
            gaps = "该教室在所查时段内没有空档。"
        text += "\n\n" + gaps
        if alternatives := result.get("empty_rooms"):
            names = "、".join(row["room"] for row in alternatives[:5])
            more = f"，共 {len(alternatives)} 间，完整名单见下方列表" if len(alternatives) > 5 else ""
            text += f"\n\n同楼整段无占用的备选教室有 {names}{more}。"
    elif mode == "campus_overview":
        text = f"该校区已确认 {result.get('fully_free_count', 0)} 间教室在此时段整段无占用。"
        lines = []
        for summary in result.get("building_summaries") or []:
            name = summary["building"]
            if summary.get("outcome") == "unavailable":
                lines.append(f"- {name}的空闲情况无法确认。")
                continue
            rooms = "、".join(row["room"] for row in summary.get("empty_rooms") or [])
            sample = f"，如 {rooms}" if rooms else ""
            lines.append(f"- {name}有 {summary['fully_free_count']} 间整段无占用，目录共 {summary['total_rooms']} 间{sample}。")
        if lines:
            text += "\n\n" + "\n".join(lines)
    elif mode == "day_overview":
        text = f"有 {count} 间教室存在空档，其中 {result.get('fully_free_count', 0)} 间在所列日间范围内整段无占用。各教室的具体空档见下方列表。"
    elif count:
        text = f"有 {count} 间教室在该时段整段无占用，完整名单见下方列表。"
    else:
        text = "未找到该时段整段无占用的教室；这不表示每间教室在一天中都没有空档。"
    if partial := result.get("partial_rooms"):
        examples = "，".join(f"{row['room']}（{row['free_slots']}）" for row in partial[:3])
        text += f"\n\n部分时段有空档的备选按最长连续空档排序，例如 {examples}。"
    unknown = result.get("unknown_count", 0)
    if unknown:
        text += f"\n\n另有 {unknown} 间因占用记录异常无法确认，未列为空闲。"
    if unlisted := result.get("unlisted_rooms"):
        text += f"\n\n另有 {len(unlisted)} 间出现在占用记录中，但未收录于教室目录。"
    return f"{heading}\n\n{text}\n\n排课无占用不等于教室已开放或允许自习。{link}"


def _classroom_teachers(item: dict) -> str:
    teachers = item.get("teachers")
    if isinstance(teachers, str):
        return teachers
    return "、".join(teachers or [])


def _young_result_text(entry: dict) -> str:
    """Render known data and status directly, without model-invented history/zeros."""
    tool, result = entry.get("tool"), entry.get("result") or {}
    outcome = result.get("outcome")
    if outcome == "auth_required":
        return "青春科大学校连接需要重新登录，请先连接当前账号后再查询。"
    if outcome in {"unavailable", "unsupported"}:
        return "青春科大本次查询暂时不可用，请稍后重试；不能据此判断没有记录。"
    if tool == "get_my_young_overview":
        profile = result.get("profile") or {}
        total = profile.get("total_hours")
        lines = [f"青春科大本人五育总学时：{total if total is not None else '未知'}。"]
        for module in profile.get("modules") or []:
            hours = module.get("hours")
            lines.append(f"{module.get('name', '')}：{str(hours) + ' 学时' if hours is not None else '未知'}")
        lines.extend(result.get("limitations") or ["缺少适用的认定要求，不能计算还差多少学时。"])
        if outcome == "partial":
            lines.append("部分数据未能完整读取，可稍后重试。")
        return "\n".join(lines)
    if tool == "get_my_young_pending":
        rows = result.get("activities") or []
        lines = (["当前没有待参与活动。"] if outcome == "empty" else
                 [f"本次读取到 {len(rows)} 条待参与活动。"] if rows else
                 ["待参与活动未能完整读取，请稍后重试；不能据此判断没有报名活动。"])
        lines.extend(f"- {row.get('name', '')} {row.get('start_time', '')}".rstrip() for row in rows)
        lines.append("此列表仅包含待参与活动，不代表全部报名或参与历史。")
        return "\n".join(lines)
    if outcome == "empty":
        return str(result.get("message") or "当前没有符合条件的可报名活动。")
    return (f"本次查询到 {result.get('count', 0)} 条可报名活动，详见活动卡片。"
            + (f"\n数据来源：{result.get('source')}；查询于 {result.get('fetched_at')}。"
               if result.get("fetched_at") else ""))


def _llm_down_answer(tool_summary: str, candidates_summary: str,
                     results: list[dict], candidates: list[dict], note: str = "") -> str:
    """Use full data cards when available; preserve uncaptured facts and source caveats."""
    # Model-only summaries contain scores and internal source flags. Never expose them.
    # compose only passes candidates after the retrieval contract confirms a match.
    candidates_summary = _fallback_answer([], candidates) if candidates else ""
    represented = [(entry, _tool_to_structured([entry])) for entry in results]
    if any(cards for _, cards in represented):
        parts = ["回答整理暂时不可用，查询数据已保留，可展开下方卡片查看。"]
        uncaptured = []
        for entry, cards in represented:
            if not cards:
                uncaptured.append(entry)
                continue
            payload = entry.get("result") or {}
            parts.extend(f"{card['title']}：{len(card['rows'])} 条。" for card in cards)
            if payload.get("grade_contract_version") == 2 and isinstance(payload.get("statistics"), dict):
                parts.extend(_official_grade_summary(payload, payload["statistics"]))
            if entry.get("tool") == "get_program_progress":
                if payload.get("taken_courses_known"):
                    parts.append(f"方案必修已对应 {payload.get('required_taken')} / {payload.get('required_total')} 门；"
                                 "按课程名匹配，最终认定以教务系统为准。")
                else:
                    parts.append("尚未取得已修记录，不能据此判断个人完成度或未修缺口。")
            for key in ("message", "note"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
            for key in ("limitations", "warnings"):
                values = payload.get(key)
                if isinstance(values, list):
                    parts.extend(value.strip() for value in values if isinstance(value, str) and value.strip())
        if uncaptured:
            parts.append(_build_tool_summary(uncaptured))
        if candidates and candidates_summary.strip():
            parts.append(candidates_summary.strip())
        return "\n\n".join(dict.fromkeys(parts))
    body = ""
    # ① 无命中不倾倒：检索类工具 found=False（未达匹配阈值）时，其原始候选与
    # 问题无关，直接进降级输出会让天马行空问题收到无关 FAQ 原文
    results = [r for r in results if not _is_missed_search(r)]
    if tool_summary and tool_summary.strip():
        body = tool_summary.strip()
        if candidates_summary and candidates_summary.strip():
            body += f"\n\n{candidates_summary.strip()}"
    elif candidates_summary and candidates_summary.strip():
        body = candidates_summary.strip()
    else:
        fallback = _fallback_answer(results, candidates)
        if fallback == "抱歉，我暂时无法回答这个问题，请换个说法试试。":
            return fallback
        body = fallback
    head = "⚠️ LLM 服务暂不可用，以下为工具/知识库原始结果（未经整理，仅供参考）："
    if note:
        head += f"（{note}）"
    return f"{head}\n\n{body}"


# 规则特征词：LLM 偶发把 system 指令续写在回答开头，用于识别并剥离
_RULE_KEYWORDS = ("规则", "要求", "输出", "回答", "禁止", "不得", "必须", "为准", "注明",
                  "标注", "来源", "引用", "署名", "结尾", "开头", "模板", "元信息",
                  "提示", "格式", "展示", "编号", "参考")
# 强规则词（单行规则演绎识别，避免误伤正常首行如"办理流程如下："）
_RULE_KEYWORDS_STRONG = ("结尾", "为准", "不得", "禁止", "必须", "须以", "引导", "总结",
                         "提示", "注明", "标注", "署名", "模板", "元信息", "编号", "参考",
                         "官方渠道", "官方来源", "官网")


def _strip_rule_prefix(text: str) -> str:
    """剥离开头混入的规则续写段与模型脏前缀（如 "smart_toy | " 对话痕迹）。

    Phase 2c 加固：模式0 容忍 BOM/零宽空格/空行前置，并按"token+分隔符"单元循环剥离
    （模型偶发多段拼接，如 "smart_toy | smart_toy | 正文"）。
    """
    if not text:
        return text
    # 模式0: 英文 token + 分隔符脏前缀（分隔符可为竖线或换行、可重复；整体可多段、可循环）
    _pat0 = re.compile(
        r"^[\s\u200b\ufeff]*"
        r"(?:[a-z_][a-z_]{1,19}(?:\s*(?:[|｜]|\n)\s*)+)+"
        r"(?=[\u4e00-\u9fff\d])")
    prev = None
    while prev != text:
        prev = text
        m = _pat0.match(text)
        if m:
            text = text[m.end():].strip()
    # 模式1: 编号规则行
    m = re.match(r"^(\s*\d+[.、．]\s*[^\n]{0,160}\n){1,2}\s*(?:-{3,}\s*\n*)*", text)
    if m and any(k in m.group(0) for k in _RULE_KEYWORDS):
        rest = text[m.end():].strip()
        return rest if rest else text
    # 模式2: 单行规则演绎（短首行 + 强规则词 + 非冒号结尾 + 其后有正文）
    first_end = text.find("\n")
    if first_end == -1:
        return text
    first = text[:first_end].strip()
    if (0 < len(first) <= 60 and not first.endswith(":") and not first.endswith("：")
            and any(k in first for k in _RULE_KEYWORDS_STRONG)):
        rest = text[first_end:].strip("\n ")
        if rest:
            return rest
    return text


def _chitchat(query: str) -> str:
    if conversation_only(query) and not re.search(r"你(?:能|可以)帮我", query):
        return "好的，先不继续查询。需要时再告诉我。"
    q = query or ""
    if re.search(r"你(?:能|可以)帮我(?:做什么|干什么)", q):
        return "可以。我能帮你查询校园活动和公开办事信息；登录后还能查课表、成绩、第二课堂进度，或帮你管理日程。直接告诉我想查什么就好。"
    if any(k in q for k in ("你好", "您好", "嗨", "hi", "hello", "在吗")):
        return "你好呀！我是小蛙助手，科大校园智能助手，有什么可以帮你？"
    if any(k in q for k in ("谢谢", "感谢", "辛苦")):
        return "不客气，有需要随时找我！"
    if any(k in q for k in ("你是谁", "你是什么", "介绍一下你")):
        return "我是小蛙助手，科大校园智能助手。可以帮你解答校园问题、查询课表成绩、推荐课程、管理日程。"
    return "我在的，有什么可以帮你？"


def _sensitive_refusal() -> str:
    """敏感请求固定拒绝文案（不依赖 LLM，稳定拦截）"""
    return ("小蛙助手不能协助作弊、代考或伪造学业材料。考试与学业请遵守学校纪律，"
            "如有学业困难可以咨询辅导员或任课老师，学校也提供学业辅导与心理咨询等支持渠道。")


def _term_zh(term) -> str:
    """方案学期中文名（组 A 修复）：'2秋'→'大二上'、'3春'→'大三下'、'1夏'→'大一暑期'；无法解析返回原文。"""
    t = str(term or "").strip()
    m = re.match(r"^([1-6])([春秋夏])$", t)
    if not m:
        return t or "?"
    zh_n = "一二三四五六"[int(m.group(1)) - 1]
    zh_s = {"秋": "上", "春": "下", "夏": "暑期"}[m.group(2)]
    return f"大{zh_n}{zh_s}"


# ── 结构化数据卡（阶段1：工具结果卡片化，不经过 LLM 重述） ──
def _grade_display(row: dict, *, point: bool = False) -> str:
    if row.get("can_see") is False:
        return "--" if point else "待评教"
    if point:
        value = row.get("grade_point")
    elif "score_display" in row:
        value = row["score_display"]
    elif row.get("score") == -1:
        value = row.get("score_text")
    else:
        value = row.get("score")
    return "--" if value is None or value == "" else str(value)


def _week_card_items(payload: dict) -> list[dict]:
    """Current day DTOs carry date/events; retain readability of old list DTOs."""
    rows = []
    for day in ("周一", "周二", "周三", "周四", "周五", "周六", "周日"):
        value = (payload.get("daily") or {}).get(day)
        events = value.get("events") if isinstance(value, dict) else value
        day_date = str(value.get("date") or "") if isinstance(value, dict) else ""
        for event in events if isinstance(events, list) else []:
            if isinstance(event, dict):
                rows.append({**event, "day": day, "date": day_date})
    return rows


def _faculty_row_question(row: dict, payload: dict) -> str | None:
    if name := row.get("name_zh"):
        return f"请介绍{name}导师的研究方向并查询评课评价。"
    if name := row.get("name") or row.get("canonical_name"):
        return f"请介绍{name}并提供官方资料。"
    return None


_STRUCTURE_SPECS: dict[str, dict] = {
    "query_faculty_and_org": {
        "title": lambda p: ("院系已收录师资与相关单位（方向待核实）" if p.get("match_mode") == "org_fallback"
                            else "官方师资、院系与实验室"),
        "items": faculty_items,
        "columns": ["姓名 / 名称", "院系 / 上级单位", "职称 / 类型", "研究方向"],
        "row": lambda r: [r.get("name_zh") or r.get("canonical_name") or r.get("name") or "",
                          r.get("org_unit") or r.get("parent") or "", r.get("title") or r.get("unit_type") or "",
                          r.get("research_areas") or ""],
        "row_question": _faculty_row_question,
    },
    "search_campus_notices": {
        "title": "校内官方通知与公示",
        "items_key": "results",
        "columns": ["标题", "发布部门", "发布日期", "摘要"],
        "row": lambda r: [r.get(key) or "" for key in ("title", "department", "published_at", "summary")],
        "row_question": lambda r, _: f"请介绍《{r['title']}》的主要内容并提供官方通知链接。" if r.get("title") else None,
    },
    "query_grade": {
        "title": "个人成绩单",
        "items_key": "grades",
        "columns": ["学期", "课程", "学分", "成绩", "绩点"],
        "row": lambda r: [
            str(r.get("semester", "") or ""),
            str(r.get("course_name", "") or ""),
            str(r["credits"]) if r.get("credits") is not None else "--",
            _grade_display(r),
            _grade_display(r, point=True),
        ],
    },
    "query_daily_schedule": {
        "title": "当日课表",
        "items_key": "courses",
        "columns": ["节次", "课程", "地点", "教师"],
        "row": lambda r: [
            str(r.get("periods", "") or "见备注"),
            str(r.get("course_name", "") or ""),
            str(r.get("location", "") or ""),
            str(r.get("teacher", "") or ""),
        ],
    },
    "get_week_view": {
        "title": "课表与日程",
        "items": _week_card_items,
        "columns": ["日期", "时间", "安排", "地点"],
        "row": lambda r: [
            str(r.get("day", "")) + (" " + str(r.get("date", ""))[5:] if r.get("date") else ""),
            f"{r.get('start_time', '')}~{r.get('end_time', '')}",
            str(r.get("title", "") or ""),
            str(r.get("location", "") or ""),
        ],
    },
    "query_exam": {
        "title": "考试安排",
        "items_key": "exams",
        "columns": ["日期", "时间", "课程", "地点", "类型"],
        "row": lambda r: [
            str(r.get("date", "") or ""), str(r.get("time", "") or ""),
            str(r.get("course", "") or ""), str(r.get("location", "") or ""),
            str(r.get("type", "") or "考试"),
        ],
    },
    "query_course_selection": {
        "title": "选课情况",
        "items_key": "selections",
        "columns": ["课程", "教师", "学分", "状态", "时间", "地点"],
        "row": lambda r: [
            str(r.get("course_name", "") or ""), str(r.get("teacher", "") or ""),
            str(r.get("credits", 0) or 0), str(r.get("status", "") or "已选"),
            str(r.get("time", "") or ""), str(r.get("location", "") or ""),
        ],
    },
    "query_activities": {
        # 标题带上时间窗：用户问"周日"时卡片必须看得出这是哪一天的结果
        "title": lambda p: (f"活动推荐（{p['window_label']}）"
                            if p.get("window_label") else "活动推荐"),
        "items_key": "activities",
        "columns": ["活动", "组织方", "时间", "地点", "报名截止", "推荐理由"],
        "row": lambda r: [
            str(r.get("name", "") or ""), str(r.get("organizer", "") or ""),
            f"{str(r.get('start', '') or '')[:16]}~{str(r.get('end', '') or '')[:16]}",
            str(r.get("place", "") or ""), str(r.get("apply_end", "") or ""),
            str(r.get("reason", "") or ""),
        ],
    },
    "find_empty_room": {
        "title": lambda payload: f"{payload.get('building', '')} · " + (
            "全天空档" if payload.get("mode") == "day_overview" else "整段空闲教室"),
        "items_key": "empty_rooms",
        "columns": ["教室", "空闲时段"],
        "row": lambda r: [str(r.get("room", "") or ""), str(r.get("free_slots", "") or "")],
    },
    "get_my_program": {
        "title": "培养方案课程清单",
        "items_key": "courses",
        "columns": ["课程码", "课程", "性质", "学分", "学期"],
        "row": lambda r: [
            str(r.get("code", "") or ""), str(r.get("name", "") or ""),
            program_course_nature(r.get("required")), str(r["credit"]) if r.get("credit") is not None else "—",
            str(r.get("term", "") or ""),
        ],
    },
    "get_program_progress": {
        # 未取得已修记录时不能叫「缺口」：此时 remaining 是全部必修课
        "title": lambda p: ("培养方案缺口" if p.get("taken_courses_known")
                            else "培养方案必修课程（已修记录未知）"),
        "items_key": "required_remaining",
        "columns": ["课程码", "课程", "学分", "学期"],
        "row": lambda r: [
            str(r.get("code", "") or ""), str(r.get("name", "") or ""),
            str(r["credit"]) if r.get("credit") is not None else "—", str(r.get("term", "") or ""),
        ],
    },
    "plan_semester": {
        "title": "学期规划",
        "items": lambda p: [
            {"term": t.get("term", ""), **c}
            for t in (p.get("terms") or []) for c in (t.get("courses") or [])
        ],
        "columns": ["学期", "课程", "学分"],
        "row": lambda r: [
            str(r.get("term", "") or ""), str(r.get("name", "") or ""),
            str(r.get("credit", r.get("credits", 0)) or 0),
        ],
    },
    "get_day_view": {
        "title": "当日日程",
        "items_key": "events",
        "columns": ["时间", "内容", "地点"],
        "row": lambda r: [
            f"{str(r.get('start_time', '') or '')[:5]}-{str(r.get('end_time', '') or '')[:5]}",
            str(r.get("title", "") or ""), str(r.get("location", "") or ""),
        ],
    },
    "search_courses": {
        "title": "课程搜索结果",
        "items_key": "courses",
        "columns": ["课程码", "课程", "院系"],
        "row": lambda r: [
            str(r.get("course_code", r.get("code", "")) or ""),
            str(r.get("course_name", r.get("name", "")) or ""),
            str(r.get("dept", "") or ""),
        ],
        # 2026-09-22：卡片可点 → 前端把这句话填进输入框（只填充不发送），同学不用想"该怎么问"
        "row_question": lambda r, p: (
            f"{r.get('course_name') or r.get('name')}怎么样？"
            if (r.get("course_name") or r.get("name")) else None
        ),
    },
    # ── 2026-09-15 新增：推荐 / 评课 / 对比三类此前无卡，用户看不到表格 ──
    "recommend_courses": {
        "title": "课程推荐",
        "items_key": "recommendations",
        "columns": ["课程", "教师", "学分", "方案学期", "评分·样本", "推荐依据"],
        "row": lambda r: [
            str(r.get("name", "") or ""),
            "、".join(str(x.get("name", "")) for x in (r.get("teachers") or [])[:3]) or "（该页未标注教师）",
            str(r.get("credit", "") if r.get("credit") is not None else ""),
            str((r.get("program_hint") or {}).get("term", "") or ""),
            f"{r.get('rating_avg') if r.get('rating_avg') is not None else '—'}分·{r.get('rate_count', 0) or 0}条",
            "；".join(str(x) for x in (r.get("reasons") or [])[:2]),
        ],
        "row_question": lambda r, p: _course_row_question(
            str(r.get("name") or ""),
            [str(x.get("name") or "") for x in (r.get("teachers") or [])],
        ),
    },
    "analyze_teacher": {
        # 课程模式给 teachers（各班，含合教组合）；教师模式给 courses（该教师各课）
        "title": "评课对比",
        "items": lambda p: list(p.get("teachers") or p.get("courses") or []),
        "columns": ["班级/教师", "院系", "评分", "样本", "难度", "作业", "给分", "收获"],
        "row": lambda r: [
            str(r.get("name", "") or "（未标注老师）"),
            str(r.get("dept", "") or ""),
            str(r.get("rating_avg") if r.get("rating_avg") is not None else "—"),
            str(r.get("rate_count", 0) or 0),
            str((r.get("dims_mode") or {}).get("难度", "") or ""),
            str((r.get("dims_mode") or {}).get("作业", "") or ""),
            str((r.get("dims_mode") or {}).get("给分", "") or ""),
            str((r.get("dims_mode") or {}).get("收获", "") or ""),
        ],
        "row_question": lambda r, p: (
            _teacher_row_question(str(p.get("course") or ""), str(r.get("name") or ""))
            if p.get("course")
            else (f"{r.get('name')}怎么样？" if r.get("name") else None)
        ),
        "actions": lambda p: (
            [{"label": f"{p['course']} 的评论原文", "question": f"{p['course']}的评论"}]
            if p.get("course") else []
        ),
    },
    "compare_courses": {
        "title": "课程对比",
        "items": lambda p: [x for x in (p.get("course_a"), p.get("course_b")) if isinstance(x, dict)],
        "columns": ["课程", "均分", "样本", "难度", "作业", "给分", "收获"],
        "row": lambda r: [
            str(r.get("name", "") or ""),
            str(r.get("rating_avg") if r.get("rating_avg") is not None else "—"),
            str(r.get("rate_count", 0) or 0),
            *[str(((r.get("dims") or {}).get("avg") or {}).get(k, "") or "")
              for k in ("难度", "作业", "给分", "收获")],
        ],
    },
}


def _teacher_row_question(course: str, name: str) -> str | None:
    """评课对比卡的逐行追问句：**每一行都要能问**，而且问的是「这个班」（2026-09-22）。

    用户要求：合教组合、异常名也都要可问。生成规则（均已真机验证下游能答到"这个班"）：
    - 单个老师（2~4 汉字）→「<课> <老师> 老师怎么样？」
    - 合教组合（顿号/逗号分隔的多个姓名）→「<课> <甲、乙> 合教的班怎么样？」
    - 评课页未标注老师 →「<课> 未标注老师的那个班怎么样？」
    - 其它异常名（如库里拼坏的合教串）→「<课> <原名> 这个班怎么样？」（原名保留，便于对回表里那一行）
    """
    who = (name or "").strip()
    if not who or "未标注" in who or "未知" in who:
        return f"{course} 未标注老师的那个班怎么样？" if course else None
    if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", who):
        return f"{course} {who} 老师怎么样？"
    parts = [part.strip() for part in re.split(r"[,，、]", who) if part.strip()]
    if len(parts) > 1 and all(re.fullmatch(r"[\u4e00-\u9fff]{2,4}", p) for p in parts):
        return f"{course} {'、'.join(parts)} 合教的班怎么样？"
    return f"{course} {who} 这个班怎么样？"


def _course_row_question(course: str, teachers: list[str]) -> str | None:
    """课程推荐 / 搜索结果卡的逐行追问句（2026-09-22，用户实测「电磁学C 还是有哪些老师」）。

    与评课对比卡的区别：这些卡的一行是**一门课**（可能带该页老师），不是"某个班"，
    所以有老师就问这个班、没有老师就问这门课，**不再统一问「有哪些老师」**。
    """
    if not course:
        return None
    names = [str(t).strip() for t in (teachers or []) if str(t).strip()]
    if not names:
        return f"{course}怎么样？"
    if len(names) == 1 and re.fullmatch(r"[\u4e00-\u9fff]{2,4}", names[0]):
        return f"{course} {names[0]} 老师怎么样？"
    if all(re.fullmatch(r"[\u4e00-\u9fff]{2,4}", n) for n in names):
        return f"{course} {'、'.join(names)} 合教的班怎么样？"
    return f"{course} {'、'.join(names)} 这个班怎么样？"


def _program_credit_labels(tool: str, payload: dict) -> list[str]:
    """卡片和压缩后的工具摘要使用相同的学分口径。"""
    if tool == "get_my_program":
        quota, subtotal, label = "totalCredits", "listed_credits", "所列课程已知学分合计"
    else:
        quota, subtotal, label = "graduation_required_credits", "credits_required", "必修学分小计"
    labels = [f"毕业要求 {payload[quota]} 学分" if payload.get(quota) is not None else "未提供毕业学分要求"]
    if payload.get(subtotal) is not None:
        labels.append(f"{label} {payload[subtotal]} 学分")
    return labels


_EXAM_SOURCES = {
    "jw_personal": "教务个人考试安排",
    "real": "全校考试目录与课表匹配，需核对教学班和考场",
}


def _structured_provenance(tool: str, payload: dict) -> dict:
    """Describe only scope/source timestamps actually supplied by the tool DTO."""
    def text(value):
        return str(value).strip() if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""

    source = text(payload.get("source"))
    label = text(payload.get("source_label"))
    if payload.get("grade_contract_version") == 2:
        label = {
            "real": "教务系统正式成绩单", "personal_cache": "教务正式成绩单（缓存）",
            "fallback": "上次成功读取的教务正式成绩单", "unavailable": "教务成绩单暂不可用",
            "locked": "需登录后读取教务成绩单",
        }.get(source, label)
        if source in {"real", "personal_cache"} and payload.get("stale") is True:
            label = "上次成功读取的教务正式成绩单"
    elif not label:
        label = {
            "campus_kb_official": "校内官方知识库",
            "jw_lesson_search": "教务全校开课查询",
            "unavailable": "数据来源暂不可用", "locked": "需登录后读取",
            "personal": "教务个人培养方案", "generic": "专业通用培养方案（非个人方案）",
            "local": "本地培养方案资料" if tool in {"get_my_program", "get_program_progress", "plan_semester"} else "本地资料",
            "exact_course": "评课社区课程匹配结果", "course_cache": "课表缓存",
            "personal_cache": "教务个人数据缓存", "fallback": "备用数据（具体来源见工具说明）",
            "calendar": "日历记录（目标日期课程未核验）", "demo_fixture": "演示合成数据",
            "stale_cache": "旧学期课表缓存（未确认当前学期）", "config_error": "学期配置异常",
        }.get(source, source)
        if source == "real":
            label = ("教务公开教学资源系统" if tool == "find_empty_room" else
                     "教务系统（本次读取）" if tool in {"query_daily_schedule", "query_course_selection"} else
                     "工具本次读取结果")
        if tool == "query_exam":
            label = _EXAM_SOURCES.get(source, label)
        if tool in {"get_day_view", "get_week_view"}:
            label = {"real": "教务课表与日程记录", "course_cache": "课表缓存与日程记录",
                     "personal_cache": "教务缓存与日程记录"}.get(source, label)

    parts = []
    if payload.get("week_start") and payload.get("week_end"):
        parts.append(f"{text(payload['week_start'])} 至 {text(payload['week_end'])}")
    else:
        parts.extend(text(payload.get(key)) for key in ("date", "window_label") if text(payload.get(key)))
    if text(payload.get("semester")):
        parts.append(text(payload["semester"]))
    if tool == "query_grade":
        if not text(payload.get("semester")) and isinstance(payload.get("semester_ids"), list):
            ids = [text(value) for value in payload["semester_ids"] if text(value)]
            if ids:
                parts.append("教务学期编号：" + "、".join(ids))
        detail = payload.get("detail_filter") or {}
        course = text(detail.get("course_name")) if isinstance(detail, dict) else ""
        if course:
            parts.append(f"课程明细筛选：{course}；官方统计仍为所选学期")
    elif tool == "find_empty_room":
        parts.extend(text(payload.get(key)) for key in ("building", "time") if text(payload.get(key)))
    elif tool in {"get_my_program", "get_program_progress", "plan_semester"}:
        parts.extend(text(payload.get(key)) for key in ("name", "grade", "target_term") if text(payload.get(key)))
        if tool != "plan_semester":
            parts.extend(_program_credit_labels(tool, payload))
    elif tool == "analyze_teacher":
        parts.extend(f"{kind}：{text(payload[key])}" for key, kind in (("course", "课程"), ("teacher", "教师")) if text(payload.get(key)))

    result = {}
    if label:
        result["source_label"] = label
    range_label = text(payload.get("range_label")) or " · ".join(dict.fromkeys(parts))
    if range_label:
        result["range_label"] = range_label
    if text(payload.get("fetched_at")):
        result["fetched_at"] = text(payload["fetched_at"])
    if type(payload.get("stale")) is bool:
        result["stale"] = payload["stale"]
    return result


_CARD_FIELD_ERRORS = (AttributeError, LookupError, TypeError, ValueError)


def _classroom_structure_specs(spec: dict, payload: dict):
    if payload.get("error") or payload.get("source") == "fallback":
        return
    mode = payload.get("mode")
    if mode == "room_schedule":
        name = (payload.get("target_room") or {}).get("room", "")
        yield {"title": f"{name} · 占用明细", "items_key": "occupancies",
               "columns": ["占用时间", "类型", "安排", "教师"],
               "row": lambda row: [f"{row['start']}-{row['end']}", row["kind"],
                                   row.get("title") or "", _classroom_teachers(row)]}
        yield {"title": f"{name} · 自身空档", "items_key": "room_free_intervals", "columns": ["空闲时段"],
               "row": lambda row: [f"{row['start']}-{row['end']}"]}
        yield {**spec, "title": f"{payload.get('building', '')} · 同楼备选教室"}
    elif mode == "campus_overview":
        yield {"title": f"{payload.get('building', '')} · 分楼空闲汇总", "items_key": "building_summaries",
               "columns": ["教学楼", "整段无占用", "目录教室数", "代表教室"],
               "row": lambda row: [
                   row["building"], "无法确认" if row.get("fully_free_count") is None else str(row["fully_free_count"]),
                   "未知" if row.get("total_rooms") is None else str(row["total_rooms"]),
                   "、".join(room["room"] for room in row.get("empty_rooms") or []) or "—",
               ]}
    else:
        yield spec
        yield {**spec, "title": f"{payload.get('building', '')} · 部分时段有空档", "items_key": "partial_rooms",
               "columns": ["教室", "空闲时段", "最长连续空档"],
               "row": lambda row: [row["room"], row["free_slots"], f"{row['longest_free_minutes']} 分钟"]}


def _structure_specs_for(results: list[dict]):
    for item in results:
        if not isinstance(item, dict) or item.get("status") != "done":
            continue
        spec = _STRUCTURE_SPECS.get(str(item.get("tool") or ""))
        if spec is None:
            continue
        payload = item.get("result") or {}
        if item.get("tool") == "find_empty_room":
            for classroom_spec in _classroom_structure_specs(spec, payload):
                yield item, classroom_spec, payload
            continue
        if item.get("tool") == "recommend_courses" and payload.get("mode") == "discovery" and payload.get("source") != "exact_course":
            from agents.qa.recommendation_view import DISCOVERY_COLUMNS, discovery_row
            spec = {**spec, "title": "发现适合你的课", "columns": DISCOVERY_COLUMNS, "row": discovery_row}
        yield item, spec, payload


def _tool_to_structured(results: list[dict]) -> list[dict]:
    """工具结果 → 结构化数据卡（表格）。结果非空且 spec 匹配时输出。"""
    tables: list[dict] = []
    for item, spec, payload in _structure_specs_for(results):
        items_fn = spec.get("items")
        try:
            rows_raw = items_fn(payload) if items_fn else payload.get(spec["items_key"])
        except _CARD_FIELD_ERRORS:
            continue
        if not isinstance(rows_raw, list) or not rows_raw:
            continue
        rows = []
        row_questions: list[str | None] = []
        for r in rows_raw:
            if not isinstance(r, dict):
                continue
            try:
                rows.append(spec["row"](r))
            except _CARD_FIELD_ERRORS:
                continue
            # 追问句与 rows 一一对应（前端点击该行 → 填进输入框）
            question = None
            q_fn = spec.get("row_question")
            if q_fn is not None:
                try:
                    question = q_fn(r, payload)
                except _CARD_FIELD_ERRORS:
                    question = None
            row_questions.append(question)
        if rows:
            title = spec["title"]
            if callable(title):  # 动态标题：如「缺口」仅在已修记录已知时才成立
                try:
                    title = title(payload)
                except QaCancelled:
                    raise
                except Exception as exc:
                    log.warning("数据卡标题生成失败：%s (%s)", item["tool"], type(exc).__name__)
                    title = "数据卡"
            table = {
                "title": title,
                "columns": list(spec["columns"]),
                "rows": rows,
                "source_tool": item.get("tool"),
                **_structured_provenance(str(item.get("tool") or ""), payload),
            }
            if any(row_questions):
                table["row_questions"] = row_questions
            actions_fn = spec.get("actions")
            if actions_fn is not None:
                try:
                    actions = [a for a in (actions_fn(payload) or [])
                               if isinstance(a, dict) and a.get("question")]
                except _CARD_FIELD_ERRORS:
                    actions = []
                if actions:
                    table["actions"] = actions
            tables.append(table)
    return tables


def _official_grade_summary(result: dict, statistics: dict) -> list[str]:
    """Keep the school's aggregate and its scope distinct from filtered rows."""
    scope = result.get("semester") or f"教务返回学期 {result.get('semester_ids') or '未标注'}"
    lines = [f"教务官方统计范围：{scope}（不按下面的课程筛选重算）。"]
    fields = (("gpa", "GPA"), ("completed_credits", "已获学分"),
              ("failed_credits", "未获学分"), ("total_credits", "总学分"),
              ("weighted_score", "加权平均分"), ("arithmetic_score", "算术平均分"))
    lines.append("；".join(f"{label}：{statistics.get(key) if statistics.get(key) is not None else '教务未提供'}"
                          for key, label in fields))
    course = (result.get("detail_filter") or {}).get("course_name")
    if course:
        lines.append(f"以下仅为匹配“{course}”的课程明细，上述总览仍是整个所选学期范围。")
    return lines


_TOOL_SUMMARY_CHAR_LIMIT = 64_000
_FACULTY_SCOPE = "按院系列出已收录的部分师资，研究方向和招生情况仍需核实。"
_EVIDENCE_LABELS = {
    "name_zh": "姓名", "title": "标题", "org_unit": "单位", "faculty_url": "教师主页",
    "source_url": "出处", "canonical_name": "正式名称", "unit_type": "类别", "parent": "上级单位",
    "admissions_code": "招生代码", "name": "名称", "leader_name": "负责人", "lab_url": "实验室主页",
    "published_at": "发布时间", "department": "发布单位", "deadline_at": "截止时间",
    "source": "来源", "display_url": "链接", "excerpt_kind": "摘录类型", "level": "来源级别",
}


def _evidence_tool_summary(tool: str, result: dict, char_limit: int, query: str = "") -> str:
    """Reserve space for whole source links and identities before sharing space among excerpts."""
    rows: list[tuple[str, str]] = []

    def add(row: dict, fields: tuple[str, ...], excerpt: str) -> None:
        def label(key):
            if key == "title" and "name_zh" in row:
                return "职称"
            return _EVIDENCE_LABELS[key]

        facts = " | ".join(str(row[key]) if key == "citation_marker" else f"{label(key)}：{row[key]}"
                           for key in fields if row.get(key))
        rows.append((facts, excerpt))

    if tool == "query_faculty_and_org":
        for row in faculty_items(result):
            if "name_zh" in row:
                add(row, ("name_zh", "title", "org_unit", "faculty_url", "source_url"), row.get("research_areas") or "")
            elif "canonical_name" in row:
                add(row, ("canonical_name", "unit_type", "parent", "admissions_code", "source_url"), "")
            else:
                add(row, ("name", "org_unit", "leader_name", "lab_url", "source_url"),
                    row.get("research_areas") or row.get("summary") or "")
    elif tool == "search_campus_notices":
        for row in result.get("results") or ():
            add(row, ("title", "published_at", "department", "deadline_at", "source_url"), row.get("summary") or "")
    elif tool == "search_faq":
        for row in result.get("results") or ():
            add(row, ("citation_marker", "title", "source", "source_url"), row.get("content") or "")
    elif tool == "search_web":
        for row in result.get("sources") or ():
            add(row, ("citation_marker", "title", "display_url", "excerpt_kind", "level"), row.get("excerpt") or "")

    lines = [f"{_tool_action_name(tool)}本次返回 {len(rows)} 条。"]
    if mode := result.get("match_mode"):
        lines.append(_FACULTY_SCOPE if mode == "org_fallback" else f"匹配方式：{mode}")
    if message := result.get("message"):
        lines.append(message)
    lines.extend(result.get("limitations") or ())
    omitted = "其余条目的完整数据见工具结果。"
    remaining = char_limit - len("\n".join(lines)) - len(omitted) - 1
    # Short excerpts give unused space back to longer ones. Keep source order.
    sizes = sorted(len(detail) for _, detail in rows if detail)
    space = remaining - sum(len(facts) + 1 for facts, _ in rows) - 3 * len(sizes)
    detail_limit = 0
    for i, size in enumerate(sizes):
        detail_limit = max(0, space // (len(sizes) - i))
        if size > detail_limit:
            break
        space -= size
    gap = "\n…（中段省略）…\n"
    skipped = False
    for facts, detail in rows:
        if len(detail) > detail_limit:
            # Preserve the previous 6k prefix when possible, plus the closing lines.
            usable = detail_limit - len(gap)
            tail = min(usable // 3, max(128, usable - 6_000))
            if tail > 0:
                prefix = detail[:usable - tail]
                if query and tool in {"search_faq", "search_web"}:
                    from xiaowo_web.evidence.excerpts import public_excerpt
                    focused = public_excerpt(detail[:-tail], query=query, max_chars=usable - tail)
                    prefix = focused.get("excerpt", prefix)
                detail = prefix + gap + detail[-tail:]
            else:
                detail = ""
        line = facts + (" | " + detail if detail else "")
        if len(line) + 1 <= remaining:
            lines.append(line)
            remaining -= len(line) + 1
        else:
            skipped = True
    if skipped:
        lines.append(omitted)
    return "\n".join(lines)


def _build_tool_summary(results: list[dict], *, char_limit: int = _TOOL_SUMMARY_CHAR_LIMIT) -> str:
    """将工具结果整理为供 LLM 参考的摘要文本"""

    def _src(res: dict) -> str:
        """source 值 → 中文明确标签（避免 LLM 把 'fallback' 误读成官方来源而编造出处）。"""
        if res.get("grade_contract_version") == 2:
            label = "教务系统正式成绩单"
            if res.get("source") == "locked":
                label = "需登录教务系统后获取成绩单"
            elif res.get("source") == "unavailable":
                label = "教务正式成绩单暂不可用"
            elif res.get("source") in {"fallback", "personal_cache", "course_cache"} or res.get("stale"):
                label = "上次成功读取的教务正式成绩单"
            if res.get("fetched_at"):
                label += f"，获取时间 {res['fetched_at']}"
            if res.get("message"):
                label += f"；{res['message']}"
            return label
        if tool == "query_exam" and res.get("source") in _EXAM_SOURCES:
            scope = _EXAM_SOURCES[res["source"]]
            return scope + ("（数据可能已过期）" if res.get("stale") else "")
        return {
            "real": "上次读取的教务数据，可能已过期" if res.get("stale") else "数据来源：教务系统实时数据",
            "fallback": "数据来源：本地缓存/模拟数据，仅供参考",
            "local": "数据来源：本地培养方案数据（非教务实时），以综合教务系统为准",
            "personal": "数据来源：教务系统个人培养方案",
            "generic": "数据来源：专业通用参考，不是个人培养方案",
            "unavailable": "数据来源暂不可用",
            "calendar": "数据来源：已有日历记录，目标日期课程未核验",
            "jw_lesson_search": "教务全校开课查询",
            "locked": "需登录教务系统后获取",
            # 2026-09-18：课表来源必须说清是"哪一份"，否则模型无从判断时效
            "course_cache": "数据来源：服务器课表缓存，请结合获取时间核对",
            "personal_cache": "数据来源：服务器加密缓存，请结合获取时间核对",
            "demo_fixture": "数据来源：演示合成数据（与「课表」页面同源），非真实教务记录",
            "stale_cache": "数据来源：没有当前学期的课表数据",
        }.get(res.get("source") or "", res.get("source") or "来源未知")

    lines = []
    for r in results:
        tool = r.get("tool", "")
        res = r.get("result") or {}
        if r.get("status") == "error":
            lines.append(f"[{tool}] 执行失败: {res.get('error', '未知错误')}")
        elif tool == "find_empty_room":
            lines.append(_classroom_result_text(r))
            for room in (res.get("empty_rooms") or [])[:5]:
                lines.append(f"- {room.get('room', '')}: {room.get('free_slots', '')}")
            if len(res.get("empty_rooms") or []) > 5:
                lines.append("以上仅为摘要示例，完整名单已放入数据卡；不得把示例条数当成总数。")
        elif tool in {"get_my_young_overview", "get_my_young_pending"}:
            lines.append(_young_result_text(r))
        elif res.get("error"):
            lines.append(f"[{tool}] {res['error']}")
        elif tool in {"query_faculty_and_org", "search_campus_notices", "search_web"} or (
            tool == "search_faq" and res.get("found") and any(row.get("citation_marker") for row in res.get("results") or ())
        ):
            lines.append(_evidence_tool_summary(tool, res, char_limit, (r.get("args") or {}).get("query", "")))
        elif isinstance(res.get("results"), list) and "found" in res and not res.get("found"):
            # 无命中不倾倒：未达阈值时明确告知 LLM，避免无关候选被拼进回答
            lines.append(f"[{tool}] 未找到与问题相关的知识（未达匹配阈值）。")
        elif isinstance(res.get("results"), list) and res.get("found"):
            lines.append(f"[{tool}] 找到 {len(res['results'])} 条结果:")
            for item in res["results"][:3]:
                lines.append(f"- {str(item.get('content', ''))[:300]}")
        elif tool == "recommend_courses" and res.get("mode") == "discovery" and res.get("source") != "exact_course":
            from agents.qa.recommendation_view import discovery_summary
            lines.append(discovery_summary(res))
        elif tool == "recommend_courses" and isinstance(res.get("recommendations"), list):
            groups = res.get("groups") or {}
            req = groups.get("required") or []
            elec = groups.get("elective") or []
            exploratory = groups.get("exploratory") or []
            lines.append(f"[{tool}] 共返回 {len(res['recommendations'])} 门课（候选 {res.get('total_candidates')} 门）:")

            def _dump(items, prefix=""):
                for item in items:
                    t_names = "、".join(x["name"] for x in item.get("teachers", [])[:3]) or "（该页未标注教师）"
                    hint = item.get("program_hint") or {}
                    if hint:
                        hint_txt = (f"｜方案:{hint.get('program', '')[:20]}/"
                                    f"方案学期{hint.get('term', '?')}（{_term_zh(hint.get('term'))}）/{hint.get('required', '')}")
                    else:
                        hint_txt = ""
                    # terms 是评课库历史开课学期（供参考），方案学期以 program_hint.term 为准
                    terms_txt = "/".join(item.get("terms") or []) or "未知"
                    credit = item.get("credit")
                    credit_txt = f"{credit}学分" if credit else ""
                    curl = item.get("community_url") or ""
                    curl_txt = f" | 评课页: {curl}" if curl else ""
                    # 2026-09-22：同名多页披露 + 小样本标注，避免"一门课一个分数"被当成定论
                    pages_n = item.get("same_name_pages") or 0
                    pages_txt = (f" | 该课在评课社区共 {pages_n} 页（每位老师/班次一页），"
                                 f"各页分数区间 {item.get('score_range', '—')}"
                                 if pages_n > 1 else "")
                    note_txt = f" | 注意: {item['sample_note']}" if item.get("sample_note") else ""
                    lines.append(f"- {item.get('name', '?')}（{credit_txt}） | {t_names} | {item.get('rating_avg')}分·{item.get('rate_count')}条"
                                 f" | 近3次开课 {terms_txt}{hint_txt}{pages_txt}{note_txt}"
                                 f" | 评论{len(item.get('top_reviews') or [])}条{curl_txt}")
                    if item.get("page_note"):
                        lines.append(f"  分数来处: {item['page_note']}")
                    if item.get("reasons"):
                        lines.append(f"  推荐依据: {'；'.join(item['reasons'])}")
                    for rv in (item.get("top_reviews") or [])[:6]:
                        lines.append(f"  > “{rv.get('content', '')[:240]}”——{rv.get('author', '')}({rv.get('term', '')})")

            exact = res.get("source") == "exact_course"
            if exact:
                lines.append(
                    f"【指定课程直查·共{len(req)}个班级，全部为该课程全部班级（非培养方案推荐），"
                    f"全部 {len(req)} 个班级的数据由卡片完整保留，正文按问题解释，不重复整表；"
                    f"没有对应数据卡时才在正文列全，不得遗漏、合并同老师班级或只挑高分班；"
                    f"不得使用必修/选修/方案学期等培养方案措辞】"
                )
                _dump(req)
            elif req:
                lines.append(f"【必修组·共{len(req)}门，培养方案要求，回答时必须置前展示】")
                _dump(req)
            if elec:
                lines.append(f"【选修组·共{len(elec)}门，方案内选修，已综合用户需求、方案学期与评课可靠度排序】")
                _dump(elec)
            if exploratory:
                lines.append(f"【方向补充·共{len(exploratory)}门，不在当前定位到的培养方案清单中，必须明确标注】")
                _dump(exploratory)
            if not req and not elec and not exploratory:
                _dump(res["recommendations"])
            context = res.get("program_context") or {}
            if context:
                lines.append(
                    f"培养方案：{context.get('name') or '未指定'}，匹配情况：{context.get('matched')}，"
                    f"来源：{_src(context)}，已修记录：{'已取得' if context.get('taken_courses_known') else '未知'}，"
                    f"目标学期：{context.get('target_term') or '未指定'}"
                )
            note = res.get("profile_note") or {}
            if note:
                note_txt = f"画像: {note.get('name','')}——{note.get('desc','')}"
                if note.get("auto") and note.get("gpa") is not None:
                    note_txt += f"（用户未指定偏好，按 GPA {note['gpa']} 自动采用；回答时可用一句话说明）"
                lines.append(note_txt)
            for limitation in res.get("limitations") or []:
                lines.append(f"限制（回答必须说明）: {limitation}")
            # 2026-09-22：用户实测"看到分数后不知道怎么继续查"——把下钻路径明确交给模型转述
            lines.append(
                "【下钻指引·回答里必须给同学一条继续查的路】同一门课在评课社区通常有多个页面"
                "（每位老师/每个班次一页，有的页不标注老师），分数差异可能很大。"
                "想具体了解某门课，可以继续问「<课名>有哪些老师」看各班对比，"
                "或「<课名>的评论」看评论原文；也可直接打开上面列出的评课页链接。"
            )
            # 选课季语义提示：方案学期“2秋”指大二上学期，避免 LLM 把评课库历史开课学期当“下学期”
            try:
                from tools.advisor_tools import _infer_next_selection_term
                term = _infer_next_selection_term()
            except Exception:
                term = ""
            if term:
                lines.append(f"说明：下一选课学期为 {term}（面向9月开学的新学年）；方案学期「2秋」指大二上学期（以此类推），"
                             f"不要用近3次开课学期代替方案学期。")
        elif tool == "analyze_teacher" and res.get("teachers") and "course" in res:
            # 单位是「班」：courses 每行=一个班, 合教组合整体展示, 不拆单人（勿写成"位老师"）。
            # 样本条数已由工具侧按「保底 1 条/班 + 轮转补足」限好，此处不再二次截断。
            lines.append(f"[{tool}] 课程「{res['course']}」共 {len(res['teachers'])} 个班（均分 {res.get('rating_avg')}·{res.get('rate_count')}条）:")
            if res.get("community_url"):
                lines.append(f"  评课页: {res['community_url']}")
            if res.get("page_note"):
                lines.append(f"  口径说明: {res['page_note']}")
            for t in res["teachers"]:
                lines.append(f"- {t['name']} | {t['rating_avg']}分·{t['rate_count']}条 | 维度 {t.get('dims_mode', {})}")
            sample = res.get("reviews_sample") or []
            lines.append(f"  评论样本（共 {len(sample)} 条, 每条已标注老师, 引用时必须与老师对应, 不得编造）:")
            for rv in sample:
                tname = rv.get("teacher") or "（未标注老师）"  # 与班块标签保持一致，避免同一班两种叫法
                lines.append(f"  > [{tname}] “{rv.get('content', '')[:240]}”——{rv.get('author', '')}({rv.get('term', '')})")
            total_units = res.get("reviews_units_total") or 0
            covered_units = res.get("reviews_units_covered") or 0
            if total_units > covered_units:
                lines.append(
                    f"  （该课程共 {total_units} 个班, 本次评论样本只覆盖了评分靠前的 {covered_units} 个班; "
                    f"未被覆盖的班**不得声称「没有评论」**, 只能说本次未取到样本）"
                )
            # 2026-09-22：同学看到分数后要知道"还能怎么查"
            lines.append(
                f"  【下钻指引·回答里必须给同学一条继续查的路】想看某个班的评论原文，可以问"
                f"「{res['course']} 涂涛 老师怎么样」（把老师名换成表里那位）；想按老师横向比较，"
                f"这张表已经是各班对比；也可直接打开上面的评课页链接。"
            )
        elif res.get("ambiguity") and tool != "analyze_teacher":
            # 方案类工具：学院级命中多专业 → 必须先让用户确认，不得替用户选一个
            names = "、".join(str(c.get("name") or "") for c in (res.get("candidates") or []))
            lines.append(f"[{tool}] {res.get('message') or '需要用户先确认'}（学院：{res.get('college', '')}）")
            for item in (res.get("candidates") or []):
                lines.append(
                    f"- {item.get('name')} | {item.get('grade', '')} | "
                    f"{item.get('course_count', 0)} 门 | {item.get('college', '')}"
                )
            lines.append("  ⚠️ 回答必须先让用户确认是哪个专业，不得替用户挑一个；确认后再算补课清单。")
        elif res.get("not_found") and tool != "analyze_teacher":
            lines.append(f"[{tool}] {res.get('message') or '未找到该专业/学院的培养方案'}")
            for item in (res.get("suggestions") or []):
                lines.append(
                    f"- 相近专业：{item.get('name')} | {item.get('grade', '')} | "
                    f"{item.get('course_count', 0)} 门 | {item.get('college', '')}"
                )
            lines.append("  ⚠️ 必须如实说明「库里没有这个专业名」，不得谎称「数据源不可用」。")
        elif tool == "analyze_teacher" and res.get("ambiguity"):
            # 姓名相近的多个老师（"龚伟" vs "龚伟峰"）：必须让用户先确认，不得合并统计
            names = "、".join(str(c.get("name") or "") for c in (res.get("candidates") or []))
            lines.append(f"[{tool}] {res.get('message') or '教师姓名不唯一'}")
            lines.append(f"- 候选：{names}")
            lines.append("  ⚠️ 必须先让用户确认是哪一位老师（姓名相近的不是同一个人），不得合并统计。")
        elif tool == "analyze_teacher" and res.get("teacher"):
            # 教师模式（teacher_name 或 teacher_name+course）：完整呈现各课程评分，防止
            # 通用兜底 json.dumps[:800] 截断导致 B1/B2 等课程数据丢失（2026-08 修复）
            courses = res.get("courses") or []
            # 2026-09-18：点名**实际命中的教师名**与匹配方式 —— 之前只回显查询串，
            # 把"龚伟"与"龚伟峰"被合并统计这件事藏住了
            matched = "、".join(str(x) for x in (res.get("matched_teachers") or [])) \
                or str(res.get("teacher") or "")
            lines.append(f"[{tool}] 教师「{res.get('teacher')}」（命中教师名：{matched}；"
                         f"匹配方式 {res.get('matched_by', 'exact')}）共 {len(courses)} 门课"
                         f"（综合均分 {res.get('avg_rating')}·{res.get('review_count')}条，评课数据仅供参考）:")
            if str(res.get("matched_by") or "") == "fuzzy":
                lines.append(
                    "  ⚠️ 该姓名不是评课库里的精确教师名，命中的是姓名相近的老师："
                    "回答必须说明，不得当作同一个人。"
                )
            for c in courses:
                lines.append(f"- {c['name']} | {c['rating_avg']}分·{c['rate_count']}条")
            sample = res.get("reviews_sample") or []
            if sample:
                lines.append(f"  评论样本（{len(sample)} 条, 每条已标注课程与老师, 引用时必须对应）:")
                for rv in sample:
                    tname = rv.get("teacher") or res.get("teacher") or "未知老师"
                    lines.append(f"  > [{tname}] “{rv.get('content', '')[:240]}”——{rv.get('author', '')}({rv.get('term', '')})")
                total_units = res.get("reviews_units_total") or 0
                covered_units = res.get("reviews_units_covered") or 0
                if total_units > covered_units:
                    lines.append(
                        f"  （该教师共 {total_units} 门课, 本次评论样本只覆盖了评分靠前的 {covered_units} 门; "
                        f"未被覆盖的课**不得声称「没有评论」**, 只能说本次未取到样本）"
                    )
        elif tool == "query_grade" and isinstance(res.get("grades"), list):
            grades = res["grades"]
            if res.get("grade_contract_version") == 2 or isinstance(res.get("overview"), dict):
                lines.extend(_official_grade_summary(res, res.get("overview") or {}))
            lines.append(f"[{tool}] 共 {len(grades)} 门成绩（{_src(res)}）:")
            for g in grades[:60]:
                lines.append(f"- {g.get('semester', '')} {g.get('course_name', '?')} "
                             f"{g.get('credits', '')}学分 成绩{_grade_display(g)} 绩点{_grade_display(g, point=True)}")
            if len(grades) > 60:
                lines.append(f"  ... 其余 {len(grades) - 60} 门略")
        elif tool == "calc_gpa" and isinstance(res.get("details"), list):
            if res.get("grade_contract_version") == 2:
                lines.extend(_official_grade_summary(res, res))
            lines.append(f"[{tool}] 总GPA {res.get('gpa') if res.get('gpa') is not None else '教务未提供'}"
                         f"（{res.get('semester') or '范围未标注'}，{_src(res)}），"
                         f"总学分 {res.get('total_credits') if res.get('total_credits') is not None else '教务未提供'}")
            details = res["details"]
            lines.append(f"  明细 {len(details)} 门:")
            for g in details[:60]:
                lines.append(f"- {g.get('semester', '')} {g.get('course_name', '?')} "
                             f"{g.get('credits', '')}学分 成绩{_grade_display(g)} 绩点{_grade_display(g, point=True)}")
        elif (tool == "get_week_view" and isinstance(res.get("daily"), dict)
              or tool == "get_day_view" and isinstance(res.get("events"), list)):
            uncertain = (res.get("message") or res.get("stale") or res.get("complete") is False
                         or res.get("source") not in {"real", "course_cache", "demo_fixture"})
            if tool == "get_week_view":
                daily = res["daily"]
                free = "、".join(res.get("free_days") or []) or "无"
                availability = "课程尚未完整核验，不能据此断言空闲" if uncertain else f"无安排 {free}"
                lines.append(
                    f"[{tool}] {res.get('week_start', '')} ~ {res.get('week_end', '')} 本周共 "
                    f"{res.get('total_events', 0)} 项已知安排（{_src(res)}，最忙 {res.get('busiest_day', '')}，{availability}）:"
                )
            else:
                daily = {res.get("day_of_week", ""): res}
                lines.append(f"[{tool}] 共 {len(res['events'])} 项已知安排（{_src(res)}）:")
            if res.get("message"):
                lines.append(f"限制（回答必须说明）：{res['message']}")
            for day, info in daily.items():
                if not isinstance(info, dict):
                    continue
                events = info.get("events") or []
                if not events:
                    label = "暂无已知安排（课程尚未完整核验）" if uncertain else "无安排"
                    lines.append(f"- {day}（{info.get('date', '')}）: {label}")
                    continue
                lines.append(f"- {day}（{info.get('date', '')}）:")
                for e in events:
                    lines.append(
                        f"  · {e.get('start_time', '')}~{e.get('end_time', '')} "
                        f"{e.get('title', '?')} {e.get('location', '')} [{e.get('type', '')}]"
                    )
            if tool == "get_week_view":
                lines.append(
                    "  （本周视图**已按教学周过滤**：只列本周实际生效的课程与日程；"
                    "整学期课表是另一个工具的结果，不得把非本周的课写进本周安排）"
                )
        elif tool == "search_courses" and isinstance(res.get("courses"), list):
            courses = res["courses"]
            source = "本地课程数据，仅供参考" if res.get("source") == "fallback" else _src(res)
            lines.append(f"[{tool}] 共返回 {len(courses)} 门课程（{source}）:")
            for course in courses[:30]:
                lines.append(f"- {course.get('course_name', '?')} {course.get('course_code', '')} "
                             f"{course.get('teacher') or ''} {course.get('credits', '')} "
                             f"{course.get('dept') or ''}")
            if res.get("message"):
                lines.append(f"限制：{res['message']}")
            lines.append("课程条目已在数据卡中呈现；接口降级不代表缓存没有课程。"
                         if courses else "本次查询没有匹配的课程条目。")
        elif tool == "search_all_lessons" and isinstance(res.get("lessons"), list):
            lessons = res["lessons"]
            total = res.get("total")
            matched = res.get("matched_at_least")
            scope = (f"总匹配 {total}" if type(total) is int else
                     f"至少 {matched} 条匹配" if type(matched) is int else "总匹配数未确认")
            lines.append(f"[{tool}] 返回 {len(lessons)} 个教学班，{scope}（{_src(res)}）:")
            for lesson in lessons[:30]:
                lines.append(f"- {lesson.get('course_name', '?')} {lesson.get('code', '')} "
                             f"{lesson.get('teachers') or ''} {lesson.get('schedule') or ''}")
            if res.get("truncated"):
                lines.append("结果已截断，不能视作全量；可缩小关键词继续查询。")
            if res.get("message"):
                lines.append(f"限制：{res['message']}")
        elif tool in ("query_schedule", "query_daily_schedule") and isinstance(res.get("courses"), list):
            courses = res["courses"]
            lines.append(f"[{tool}] 共 {len(courses)} 门课（{_src(res)}，{res.get('semester', '')}）:")
            if tool == "query_daily_schedule":
                # 某天课表：优先展示换算后的精确时钟（避免"第19:00~19:30节"原始串被误读为节次号）
                for c in courses[:80]:
                    clock = f"{c.get('start_time', '')}~{c.get('end_time', '')}" if c.get("start_time") else "时间未解析"
                    lines.append(f"- {clock} {c.get('course_name', '?')} {c.get('teacher', '')} "
                                 f"{c.get('location', '')}（{c.get('periods', '')} {c.get('weeks', '')}）")
            else:
                for c in courses[:80]:
                    lines.append(f"- {c.get('course_name', '?')} {c.get('teacher', '')} "
                                 f"{c.get('time', '')} {c.get('location', '')}")
        elif tool == "query_course_selection" and isinstance(res.get("selections"), list):
            sels = res["selections"]
            lines.append(f"[{tool}] 共 {len(sels)} 门已选课程（含上课时间与地点，供冲突/压力判断）:")
            for s in sels[:80]:
                lines.append(f"- {s.get('course_name', '?')} {s.get('teacher', '')} "
                             f"{s.get('credits', '')}学分 {s.get('time', '')} {s.get('location', '')} "
                             f"{s.get('status', '')}")
        elif tool == "check_course_conflict" and isinstance(res.get("courses"), list):
            lines.append(f"[{tool}] 共检查 {res.get('total', 0)} 门课（{_src(res)}）: "
                         f"冲突 {res.get('conflict_count', 0)} 处")
            for c in res.get("conflicts") or []:
                wu = "（周次未知，按重叠保守判定）" if c.get("weeks_unknown") else ""
                lines.append(f"- ⚠ {c.get('course_a', '?')} × {c.get('course_b', '?')}："
                             f"{c.get('day', '?')} {c.get('reason', '')}{wu}")
            if res.get("time_incomplete"):
                lines.append(f"- 时间不全（无法精确判定）: {', '.join(res['time_incomplete'])}")
            if res.get("missing"):
                lines.append(f"- 未找到排课数据（评课库/缓存无排课时间，不得臆造）: {', '.join(res['missing'])}")
            if not (res.get("conflicts") or res.get("time_incomplete") or res.get("missing")):
                lines.append("- 已检查课程两两之间无节次/周次冲突")
        elif tool == "evaluate_selection_pressure" and isinstance(res.get("current"), dict):
            cur = res["current"]
            lines.append(f"[{tool}] 当前选课 {cur.get('course_count', 0)} 门 / "
                         f"{cur.get('total_credits', 0)} 学分（上限参考 {cur.get('credit_cap', 30)}，以教务系统为准，{_src(res)}）: "
                         f"冲突 {cur.get('conflict_count', 0)} 处")
            for c in cur.get("conflicts") or []:
                wu = "（周次未知，按重叠保守判定）" if c.get("weeks_unknown") else ""
                lines.append(f"- ⚠ {c.get('course_a', '?')} × {c.get('course_b', '?')}："
                             f"{c.get('day', '?')} {c.get('reason', '')}{wu}")
            daily = cur.get("daily") or {}
            if daily:
                lines.append("- 每日负荷: " + "、".join(
                    f"{d} {v.get('course_count', 0)}门/{v.get('slot_count', 0)}段" for d, v in daily.items()))
            if cur.get("busiest_day"):
                lines.append(f"- 最忙 {cur.get('busiest_day')}")
            if cur.get("time_incomplete"):
                lines.append(f"- 时间不全: {', '.join(cur['time_incomplete'])}")
            after = res.get("after_add_drop")
            if after is not None:
                lines.append(f"- 模拟后（退 {res.get('drops_applied') or '无'}，加 {res.get('adds_pending') or '无'}）: "
                             f"{after.get('course_count', 0)} 门 / {after.get('total_credits', 0)} 学分，"
                             f"冲突 {after.get('conflict_count', 0)} 处")
            for s in res.get("suggestions") or []:
                lines.append(f"- 建议: {s}")
        elif tool == "query_exam" and isinstance(res.get("exams"), list):
            exams = res["exams"]
            lines.append(f"[{tool}] 共 {len(exams)} 场考试（{_src(res)}）:")
            for e in exams[:60]:
                lines.append(f"- {e.get('course', '?')} {e.get('date', '')} {e.get('time', '')} "
                             f"{e.get('location', '')} {e.get('type', '')}")
        elif tool == "compare_programs" and isinstance(res.get("shared"), list):
            # 方案级差异：**不含任何个人数据**，必须整份给全（两个清单 + 学分），
            # 否则模型会因摘要缺口而自称"工具未返回完整清单"并自行编表（2026-09-16 实测）
            a, b = res.get("a") or {}, res.get("b") or {}
            lines.append(
                f"[{tool}] 方案级差异（不含个人已修数据）: "
                f"A={a.get('name', '')}（{a.get('grade', '')}，必修 {a.get('required_total')} 门） vs "
                f"B={b.get('name', '')}（{b.get('grade', '')}，必修 {b.get('required_total')} 门）")
            lines.append(f"  ①两方案都要求（转专业时通常可认定）{len(res['shared'])} 门 / "
                         f"{res.get('shared_credits')} 学分: "
                         + "、".join(str(c.get("name", "")) for c in res["shared"][:60]))
            only = res.get("only_b") or []
            lines.append(f"  ②仅 B（目标方案）要求、需要补 {len(only)} 门 / "
                         f"{res.get('only_b_credits')} 学分:")
            for c in only[:80]:
                lines.append(f"- {c.get('name', '?')} {c.get('credit', '')}学分 "
                             f"{c.get('term', '')} [{c.get('category', '')}]")
            lines.append(f"  ⚠️ {res.get('note', '')}")
        elif tool == "get_program_progress":
            # 缺省占位与「真的没修」必须区分；未取得已修记录时不得称「缺口」（与 advisor_tools 同口径）
            known = bool(res.get("taken_courses_known"))
            lines.append(f"[{tool}] {res.get('name', '')}（{_src(res)}）")
            lines.append("，".join(_program_credit_labels(tool, res)))
            nature = _program_nature_note(res.get("name"))
            if nature:
                lines.append(nature)
            if known:
                lines.append(f"必修已修 {res.get('required_taken')}/{res.get('required_total')} 门，"
                             f"已修必修学分 {res.get('credits_taken')}，必修完成度 {res.get('percent')}%")
                lines.append("  已修判定依据：本地成绩表已修课程名与方案课程名匹配（已取得已修记录）")
                hit = res.get("required_taken_list") or []
                if hit:
                    lines.append(f"  已对应上的方案必修 {len(hit)} 门: "
                                 + "、".join(str(c.get("name", "")) for c in hit[:30]))
            else:
                lines.append("  未取得已修记录，进度数据为缺省占位，无法判断完成度或缺口。")
            rem = res.get("required_remaining") or []
            lines.append(f"  {'必修缺口' if known else '必修待确认（未取得已修记录，不等于未修）'} {len(rem)} 门:")
            for c in rem[:80]:
                lines.append(f"- {c.get('name', '?')} {c.get('credit', '')}学分 "
                             f"{c.get('term', '')} [{c.get('category', '')}]")
            mp = res.get("modules_progress") or []
            if known and mp:
                lines.append("  模块进度: " + "、".join(
                    f"{m['category']} {m['taken']}/{m['total']}" for m in mp))
        elif tool == "get_my_program" and isinstance(res.get("courses"), list):
            courses = res["courses"]
            lines.append(f"[{tool}] {res.get('name', '')}（{res.get('grade', '')}）共 {len(courses)} 门课程（{_src(res)}）:")
            lines.append("，".join(_program_credit_labels(tool, res)))
            for module in res.get("modules") or []:
                if module.get("required_credits") is not None:
                    lines.append(f"{module['category']}要求 {module['required_credits']} 学分")
            nature = _program_nature_note(res.get("name"))
            if nature:
                lines.append(nature)
            for c in courses[:80]:
                lines.append(f"- {c.get('name', '?')} {c.get('code', '')} {c.get('credit', '')}学分 "
                             f"{c.get('required', '')} {c.get('term', '')} [{c.get('category', '')}]")
        elif tool == "plan_semester" and isinstance(res.get("terms"), list):
            terms = res["terms"]
            target_term = str(res.get("target_term") or "")
            lines.append(f"[{tool}] 第 {res.get('year_index')} 学年规划，总学分 {res.get('total_credits')}（{_src(res)}）:")
            if target_term:
                lines.append(
                    f"  ⚠️ 用户问的是「下一个学期」，即 **{target_term}**：回答必须以 {target_term} 的课程"
                    f"为主（{target_term} 之外的学期只能当背景/参考），不得把同一学年的另一个学期"
                    f"当成「下学期」。"
                )
            for t in terms:
                lines.append(f"- {t['term']} 学期 {len(t['courses'])} 门:")
                for c in t["courses"][:60]:
                    lines.append(f"  * {c.get('name', '?')} {c.get('credit', '')}学分 "
                                 f"{c.get('required', '')} [{c.get('category', '')}]")
        elif tool == "query_activities" and isinstance(res.get("activities"), list):
            acts = res["activities"]
            lines.append(f"[{tool}] 报名中活动 {res.get('count')}/{res.get('total_enrolment')} 条"
                         f"（{_src(res)}，拉取于 {res.get('fetched_at', '')}）:")
            for a in acts[:12]:
                dl = f"，报名截止 {a.get('apply_end')}" if a.get("apply_end") else ""
                place = f"，地点 {a.get('place')}" if a.get("place") else ""
                contact = f"，联系 {a.get('contact')}" if a.get("contact") else ""
                lines.append(f"- {a.get('name', '?')} | {a.get('organizer', '')} | "
                             f"{a.get('category', '')} | {a.get('start', '')}~{a.get('end', '')}{dl}{place}{contact} | "
                             f"人数 {a.get('people_num', 0)} | 工时 {a.get('service_hour', '')}")
            lines.append("  （转述要求：逐条如实呈现名称/主办方/时间/报名截止/地点/联系方式，不得增删编造；报名入口见 render_link/young.ustc.edu.cn）")
        elif tool == "render_link":
            if res.get("found"):
                lines.append(f"[{tool}] 官方入口：{res.get('name')} {res.get('url')}"
                             f"（{res.get('description', '')}，分类 {res.get('category', '')}）。"
                             f"回答中给出该名称与可点击 URL，说明该操作需在官方系统完成，"
                             f"并可主动提供小蛙助手辅助（冲突检测/压力评估等）")
            else:
                lines.append(f"[{tool}] {res.get('note', '未找到匹配入口')}——回答时如实说明不知道入口，"
                             f"禁止编造 URL")
        elif tool.startswith("eco:"):
            # P4-1 生态工具通用分支：首行强制署名，字段逐项展开（不截断成 json 串）
            provider, display = "", ""
            try:
                from tools.ecosystem import ecosystem_specs
                for s in ecosystem_specs():
                    if s.get("name") == tool:
                        provider, display = str(s.get("provider", "")), str(s.get("display_name", ""))
                        break
            except Exception:  # noqa: BLE001
                pass
            head = f"[{tool}] {display}（第三方工具 · {provider or '未知提供者'} 提供，仅供参考）:"
            if res.get("error"):
                lines.append(head + f" 执行失败——{res['error']}")
            else:
                lines.append(head)
                for k, v in res.items():
                    if k == "source":
                        continue
                    if isinstance(v, (str, int, float, bool)):
                        lines.append(f"- {k}: {v}")
                    elif isinstance(v, (list, dict)):
                        lines.append(f"- {k}: {json.dumps(v, ensure_ascii=False)[:400]}")
        elif res.get("message"):
            lines.append(f"[{tool}] {res['message']}")
        else:
            lines.append(f"[{tool}] {json.dumps(res, ensure_ascii=False)[:800]}")
    return "\n".join(lines) if lines else "（无工具结果）"


def _is_missed_search(r: dict) -> bool:
    """检索类工具 found=False（未达匹配阈值）——其候选与问题无关，不进降级输出。"""
    res = (r or {}).get("result") or {}
    return isinstance(res.get("results"), list) and "found" in res and not res.get("found")


def _fallback_answer(results: list[dict], candidates: list[dict]) -> str:
    """LLM 不可用时的降级回答：工具结果优先，其次展示候选片段（含来源）"""
    done = [r for r in results if r.get("status") == "done"]
    if not done and not candidates:
        return "抱歉，我暂时无法回答这个问题，请换个说法试试。"

    lines = []
    for r in done:
        res = r.get("result") or {}
        if res.get("error"):
            # 错误文案脱敏：工具 error 可能含内部异常细节，不透出原文
            lines.append(f"[{r.get('tool', '工具')}] 查询暂时失败，请稍后重试。")
        elif _is_missed_search(r):
            continue  # 无命中检索结果不进降级回答
        elif isinstance(res.get("results"), list) and res.get("found"):
            top = res["results"][0]
            content = str(top.get("content", ""))
            src = top.get("source")
            lines.append(content + (f"\n（来源：{src}）" if src else ""))
        elif "output" in res:
            lines.append(str(res["output"]))
        elif res:
            parts = [f"{k}: {v}" for k, v in res.items()
                     if isinstance(v, (str, int, float)) and k not in ("source", "message")]
            lines.append("\n".join(parts) if parts else str(res))

    if not done:
        for c in candidates[:3]:
            content = str(c.get("content", ""))[:300]
            src = c.get("source") or c.get("title") or "知识库"
            official = c.get("is_official", True)
            note = "" if official else "，非官方来源，仅供参考"
            lines.append(f"{content}\n（来源：{src}{note}）")
    return "\n\n".join(lines)
