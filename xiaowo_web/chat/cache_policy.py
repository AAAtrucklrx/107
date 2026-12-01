"""Conservative shared-answer cache policy; no classifier or graph imports.

The cache is shared across production users. Live tools, personal requests and
contextual follow-ups must reach the current request's normal tool/auth path.
"""
from __future__ import annotations

import re

CACHE_POLICY_VERSION = 3
SAFE_CACHE_TOOLS = frozenset({
    "search_faq", "get_faq_categories", "search_campus_notices", "query_faculty_and_org",
})
PERSONAL_TOOLS = frozenset({
    "query_schedule", "query_daily_schedule", "query_grade", "calc_gpa", "query_exam",
    "query_course_selection", "query_program", "get_my_program", "get_program_progress",
    "plan_semester", "import_schedule", "get_week_view", "get_day_view", "add_event",
    "check_conflict", "check_course_conflict", "evaluate_selection_pressure",
    "collect_preferences", "recommend_courses", "get_my_young_overview", "get_my_young_pending",
})
PUBLIC_TOOLS = frozenset({
    "search_web",
    "render_link", "query_activities", *SAFE_CACHE_TOOLS,
    "search_courses", "search_all_lessons", "analyze_teacher", "get_course_reviews",
    "compare_courses", "find_empty_room",
})


def tool_data_scope(tool: str, result: dict | None = None) -> str:
    """One scope contract for sources/cards; unknown tools stay account-bound."""
    if tool in PERSONAL_TOOLS or (result or {}).get("scope") == "account":
        return "account"
    return "public" if tool in PUBLIC_TOOLS else "account"

_NON_SHAREABLE_QUERY = re.compile(
    r"我|本人|个人|自己|咱们|\b(?:my|mine|me)\b|"
    r"学号|姓名|手机号|身份证|家庭住址|邮箱地址|"
    r"课表|课程|开课|选课|退课|补选|已修|成绩|绩点|\bGPA\b|考试|培养|学分|学期|"
    r"日程|提醒|冲突|教室|自习|[一二三四五12345]教|高新[ABC]|"
    r"活动|讲座|志愿|第二课堂|报名|邮箱|邮件|webmail|教师|老师|评课|点评|"
    r"通用.{0,12}方案|最新|最近|近期|近日|今天|明天|后天|昨天|现在|当前|截至|刚刚|"
    r"本周|这周|下周|上周|周末|星期[一二三四五六日天]|周[一二三四五六日天]|"
    r"本月|下月|今年|明年|目前|现行|还有效吗|\d{1,2}月\d{1,2}[日号]",
    re.IGNORECASE,
)
_FAILURE_ANSWER = re.compile(
    r"请(?:先|重新)?登录|需要(?:学校)?登录|未登录|暂(?:时)?(?:无法|不可用)|"
    r"未能(?:连接|查询|读取|找到|查到)|未检索到|没有找到|查不到|"
    r"(?:暂未|尚未|没有|未)收录|接口.{0,12}(?:失败|不可用)",
)


def _contains_personal_identity(value: str) -> bool:
    # evidence.privacy imports chat.privacy; defer until package initialization
    # has finished so importing evidence clients first cannot create a cycle.
    from xiaowo_web.evidence.privacy import contains_personal_identity
    return contains_personal_identity(value)


def request_allows_cache(request) -> bool:
    # Even a public question reaches compose with the authenticated user's
    # profile. Its answer can contain a name/student ID without a personal tool.
    # Shared entries must therefore originate from anonymous, context-free runs.
    if getattr(getattr(request, "principal", None), "is_authenticated", False):
        return False
    question = str(getattr(request, "question", "") or "").strip()
    return (bool(question) and not getattr(request, "chat_history", None)
            and not _NON_SHAREABLE_QUERY.search(question) and not _contains_personal_identity(question))


def tools_allow_cache(tool_results) -> bool:
    """Unknown/failed tools are not safe merely because they produced no source."""
    for entry in tool_results or []:
        if (not isinstance(entry, dict) or not isinstance(entry.get("tool"), str)
                or entry["tool"] not in SAFE_CACHE_TOOLS or entry.get("status") != "done"):
            return False
        result = entry.get("result")
        if not isinstance(result, dict) or result.get("scope") == "account" or result.get("outcome") in {"partial", "auth_required", "unavailable", "unsupported"} or result.get("error") or result.get("success") is False or result.get("found") is False:
            return False
    return True


def sources_allow_cache(sources) -> bool:
    # Old entries without evidence cannot prove that they contain public data.
    if not isinstance(sources, list) or not sources:
        return False
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get("level"), str) or not source["level"]:
            return False
        tags = source.get("tags") or []
        if not isinstance(tags, list) or "personal" in tags:
            return False
        tool = source.get("tool")
        if tool is not None and (not isinstance(tool, str) or tool not in SAFE_CACHE_TOOLS):
            return False
        if source.get("level") in {"tool_result", "tool_cache"} and tool not in SAFE_CACHE_TOOLS:
            return False
    return True


def answer_allows_cache(answer, sources, structured=None) -> bool:
    # Structured cards may carry personal rows even when source metadata is old.
    # Reuse the existing deterministic identity/credential rules for the entire
    # answer. This is conservative screening, not complete PII recognition.
    return (isinstance(answer, str) and bool(answer.strip()) and not structured
            and not _contains_personal_identity(answer)
            and not _FAILURE_ANSWER.search(answer[:300]) and sources_allow_cache(sources))


def cached_answer_is_safe(cached) -> bool:
    if not isinstance(cached, dict):
        return False
    # Legacy rows do not record whether their writer saw private history. Public
    # sources alone cannot establish that provenance; keep but never reuse them.
    version = cached.get("policy_version")
    if type(version) is not int or version != CACHE_POLICY_VERSION:
        return False
    original_question = cached.get("question")
    if original_question and (_NON_SHAREABLE_QUERY.search(str(original_question))
                              or _contains_personal_identity(str(original_question))):
        return False
    return answer_allows_cache(cached.get("answer"), cached.get("sources"), cached.get("structured"))
