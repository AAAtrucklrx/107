"""Translate campus tool contracts into model evidence without changing card data."""
from __future__ import annotations

import json

from agents.qa import nodes


def _outcome(entry: dict, data: dict) -> str:
    name, source = entry["tool"], data.get("source")
    if data.get("error_code") == "GRADE_SEMESTER_UNKNOWN":
        return "needs_input"
    if source == "locked":
        return "auth_required"
    # A saved event and the accompanying check of the timetable are independent facts.
    if name == "add_event" and data.get("success"):
        return "ok"
    if entry.get("status") == "error" or data.get("error_code") or data.get("error") or data.get("success") is False:
        return "unavailable"
    if source in {"calendar", "unavailable", "config_error", "stale_cache"}:
        if name in {"get_day_view", "get_week_view"} and (data.get("events") or data.get("total_events")):
            return "partial"
        return "unavailable"
    # These lookups return no usable records on fallback. A cached transcript, in
    # contrast, is still a real transcript with its own date and scope.
    if source == "fallback" and name in {"query_exam", "get_semester_list", "search_all_lessons"}:
        return "unavailable"
    if data.get("complete") is False or data.get("truncated") or data.get("course_check_complete") is False:
        return "partial"
    if name == "get_program_progress" and data.get("taken_courses_known") is False:
        return "partial"
    if name == "check_course_conflict" and (data.get("missing") or data.get("time_incomplete")):
        return "partial"
    if name == "get_course_reviews":
        return "ok" if data.get("rate_count") or data.get("reviews") or data.get("count") else "empty"
    if data.get("found") is False:
        return "empty"
    fields = ("results", "courses", "grades", "items", "exams", "activities", "selections",
              "lessons", "recommendations", "semesters", "terms", "sources", "events")
    collections = [data[k] for k in fields if k in data]
    return "empty" if collections and not any(collections) else "ok"


def normalize_result(entry: dict) -> dict:
    result = entry.get("result") or {}
    if result.get("outcome"):
        return entry
    return {**entry, "result": {**result, "outcome": _outcome(entry, result), "retryable": False}}


_PROGRESS_FIELDS = {
    "required_total": "必修门数", "required_taken": "已修必修门数", "taken_courses_known": "已取得已修记录",
    "required_taken_list": "已修必修课", "required_remaining": "剩余必修课", "modules_progress": "各模块门数",
    "credits_required": "必修要求（学分）", "credits_taken": "已修必修学分",
    "graduation_required_credits": "毕业总要求（学分）", "percent": "必修完成度（%）",
}
_REVIEW_FIELDS = {
    "teacher": "本页任课教师", "rating_avg": "本页平均评分", "rate_count": "本页评价人数",
    "rating_label": "评分说明", "community_url": "评课页链接", "other_matching_classes": "其他匹配班次",
    "available_teachers": "可查教师",
}
_COLUMNS = {
    "semester_id": "学期编号", "semester": "学期", "train_type_id": "培养类型编号",
    "course_name": "课程", "course_code": "课程号", "lesson_code": "教学班号", "credits": "学分",
    "score": "分数", "score_display": "教务显示成绩", "score_text": "成绩文本",
    "grade_point": "绩点", "can_see": "是否可见", "passed": "是否通过",
    "code": "编号", "teachers": "任课教师", "course_type": "类别", "schedule": "时间地点",
    "open_department": "开课院系",
}


def _table(rows: list) -> list | dict:
    """Share a header only for uniform records. Keep unknown outcomes distinct from failures."""
    if len(rows) < 3 or not all(isinstance(row, dict) for row in rows):
        return rows
    keys = rows[0].keys()
    if not all(row.keys() == keys for row in rows):
        return rows

    def cell(row, key):
        value = row[key]
        return "未知" if key == "passed" and value is None else value

    return {"列": [_COLUMNS.get(k, k) for k in keys], "行": [[cell(row, k) for k in keys] for row in rows]}


def _scope(name: str, data: dict) -> None:
    """Use the same scope in full observations and bounded excerpts."""
    if name == "query_exam" and data.get("source") in nodes._EXAM_SOURCES:
        data["source"] = nodes._EXAM_SOURCES[data["source"]]
    if name == "query_faculty_and_org" and data.get("match_mode") == "org_fallback":
        del data["match_mode"]
        data["匹配范围"] = nodes._FACULTY_SCOPE
    if name in {"get_day_view", "get_week_view"} and data.get("outcome") == "partial":
        data["可确认范围"] = "仅能确认已列日程。课表未核实时，不能断言其他时段空闲或可以参加活动。"
    if name == "search_all_lessons":
        if data.get("source") == "jw_lesson_search":
            data["source"] = "教务全校开课查询"
        total, lower = data.pop("total", None), data.pop("matched_at_least", None)
        scope = f"总数 {total} 条" if total is not None else "总数未知"
        if total is None and lower is not None:
            scope += f"，至少 {lower} 条"
        data["匹配范围"] = scope + ("，仅展示部分" if data.pop("truncated", False) else "")


def model_data(name: str, result: dict, args: dict | None = None) -> dict:
    """Keep the original rows available for structured display and follow-ups."""
    data = dict(result)
    data.pop("student_id", None)
    data.pop("retryable", None)
    _scope(name, data)
    if name == "get_program_progress":
        if data.get("taken_courses_known") is False:
            for key in ("credits_taken", "required_taken", "percent", "required_taken_list", "modules_progress"):
                data.pop(key, None)
            if "required_remaining" in data:
                data["方案必修课程（修读情况未知）"] = data.pop("required_remaining")
            data["已修学分及必修缺口"] = "未知，未取得已修记录"
        data = {_PROGRESS_FIELDS.get(key, key): value for key, value in data.items()}
    elif name == "query_grade" and data.get("grades"):
        data["grades"] = _table(data["grades"])
    elif name == "search_all_lessons" and data.get("lessons"):
        data["lessons"] = _table(data["lessons"])
    elif name == "get_course_reviews":
        if args and args.get("limit") == 0 and "rate_count" in data:
            # No comments were requested. An empty list would suggest none exist.
            data.pop("reviews", None)
            data.pop("count", None)
            data["查询范围"] = "评分和评价人数，未查询文字评论"
        data = {_REVIEW_FIELDS.get(key, key): value for key, value in data.items()}
    elif (name == "get_my_young_pending" and "pending_activities" in data
          and data["pending_activities"] == data.get("activities")):
        del data["pending_activities"]
    elif name == "recommend_courses" and data.get("groups"):
        grouped = [row for rows in data["groups"].values() for row in rows]
        if grouped == data.get("recommendations"):
            del data["recommendations"]
    elif name == "query_schedule" and data.get("calendar") and data.get("courses"):
        data["courses"] = [
            {k: v for k, v in row.items() if k != "schedule_calendar" or v != data["calendar"]}
            for row in data["courses"]
        ]
    return data


def compact_tool_message(entry: dict, limit: int) -> str:
    """Keep scope and reliability alongside the summary, including on later turns."""
    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":"))

    result = dict(entry["result"])
    _scope(entry["tool"], result)
    payload = {"仅提供摘要": True, "outcome": result.get("outcome"), "summary": ""}
    # Reserve room for actual observations even if a long error/notice is present.
    for key in ("匹配范围", "可确认范围", "source", "complete", "stale", "fetched_at", "date", "semester", "truncated",
                "total", "matched_at_least", "limitations", "message"):
        if key in result and len(encode({**payload, key: result[key]})) <= limit * 0.7:
            payload[key] = result[key]
    allowance = min(nodes._TOOL_SUMMARY_CHAR_LIMIT, max(0, limit - len(encode(payload))))
    while allowance > 0:
        payload["summary"] = nodes._build_tool_summary([entry], char_limit=allowance)[:allowance]
        content = encode(payload)
        if len(content) <= limit:
            return content
        # Rebalance excerpts if JSON escaping used part of their allowance.
        allowance -= len(content) - limit
    payload["summary"] = ""
    content = encode(payload)
    return content if len(content) <= limit else "{}"
