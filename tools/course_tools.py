"""
小蜗 — 课业助手 Agent 工具
提供课表查询、空教室查找、成绩查询、GPA计算、考试查询、课程搜索

v3.0: 课表和成绩对接 jw 内部 API（需 CAS 登录），catalog API 对接空教室/考试/课程搜索
"""

import json
import sqlite3
from datetime import date as Date
from pathlib import Path

from langchain_core.tools import tool

from services.service_container import ServiceContainer
from utils.semester_time import semester_today
from utils import course_name as _norm
from utils.course_periods import parse_periods, periods_to_range
from utils.logger import get_logger

log = get_logger("xiaowo.tools.course")

# 评课库课程表路径（与 advisor_tools 的 COURSE_DB 相同）: 完整 2351 门课程。
# 本地种子课程表仅少量样例，课程搜索时合并两份数据避免「数学分析B1」搜不到。
_REVIEW_DB = Path(__file__).resolve().parents[1] / "data" / "course_data.db"

# 测试版离线模式开关（P1-2 治理：替代旧 monkey-patch——app_test 直接替换函数对象）
_OFFLINE = False


def set_offline_mode(on: bool) -> None:
    """测试版用：强制个人数据实时拉取走 SQLite 降级（避免真发请求到 jw 造成超时）。"""
    global _OFFLINE
    _OFFLINE = bool(on)


def _db():
    """获取数据库实例"""
    return ServiceContainer().db


def _catalog():
    """获取 CatalogAPI 实例"""
    return ServiceContainer().catalog_api


def _cas():
    """获取 CASClient 实例（未登录返回 None）。

    2026-10-23（方案 B）：**优先取当前请求的会话**（来自用户浏览器 cookie 解包），
    没有则回退到进程级单例（兼容旧的"服务端自己登录一次"模式）。
    """
    try:
        from services.jw_session import current_client

        client = current_client()
        if client is not None:
            return client
    except Exception:  # noqa: BLE001
        pass
    sc = ServiceContainer()
    return sc.cas_client if sc.has_cas() else None


# ── 未登录锁定提示 ──
_LOGIN_MSG = "🔒 此功能需要登录教务系统。请在左侧通过科大统一身份认证登录。"

# 演示学生学号（与 config.py 共享；demo 身份放行走本地同步数据）
try:
    from config import DEMO_STUDENT_ID as _DEMO_STUDENT_ID
except ImportError:  # 独立脚本场景
    _DEMO_STUDENT_ID = "PB25111691"


def _is_locked(student_id: str) -> bool:
    """仅允许当前认证会话读取其自身的个人数据。

    演示学生仅可读经过 synthetic 标记校验的演示 fixture。
    """
    cas = _cas()
    if cas is not None:
        guard = getattr(cas.session, "_xiaowo_access_guard", None)
        if guard is not None:
            try:
                guard()
            except Exception:
                return True
        return not (cas.is_logged_in and student_id and cas.student_id == student_id)
    from services.jw_session import request_context_active

    if request_context_active():
        return True
    if student_id and student_id == _DEMO_STUDENT_ID:
        return not bool(_demo_fixture_courses(student_id))
    return True


# ── 当前学期课表来源（2026-09-18 统一） ────────────────
#
# 病根：课表界面（/api/v1/academic/schedule，演示身份）读 fixtures/demo/<学号>.json，
# 而聊天工具曾只读旧业务表里那份 2026 **春季**缓存 → 同一句"本周课表"，
# 界面是对的、回答是错的（2026-09-18 用户实测）。这里把"本地当前学期课表"收敛成
# **一个**入口，来源按优先级：
#   1. 当前账号/学校连接加密短缓存里属于**当前学期**的记录
#   2. 演示学生的合成 fixture（与课表界面同源）
#   3. 都没有 → 如实说"只有别的学期的缓存"，**绝不**用旧学期数据冒充本学期


def _current_semester_labels() -> set[str]:
    """当前学期的可接受写法：`2026-2027-1` / `2026年秋季学期` / `20261`。

    同一学期在不同来源里三种写法都有（config、jw nameZh、jw code），过滤时必须
    都能认出来，否则会把正确数据也滤掉。
    """
    from config import SEMESTER
    from utils.schedule_normalize import semester_labels
    return semester_labels(str(SEMESTER.get("name") or "").strip())


def _current_semester_zh() -> str:
    """当前学期的中文标签（与 jw nameZh 同形）。"""
    for label in sorted(_current_semester_labels()):
        if "年" in label and "学期" in label:
            return label
    return ""


def _demo_fixture_courses(student_id: str) -> list[dict] | None:
    """演示学生的合成学业快照（`fixtures/demo/<学号>.json` 的 courses）。"""
    sid = str(student_id or "").strip().upper()
    if not sid or sid != _DEMO_STUDENT_ID.upper():
        return None
    path = Path(__file__).resolve().parents[1] / "fixtures" / "demo" / f"{sid}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not payload.get("synthetic"):
        return None
    courses = payload.get("courses")
    if not isinstance(courses, list):
        return None
    return [dict(item) for item in courses if isinstance(item, dict)]


def _local_courses_current_semester(student_id: str) -> dict:
    """本地（无 CAS 登录态）取**当前学期**课表，返回 courses 与来源说明。"""
    labels = _current_semester_labels()
    from services.personal_resource_cache import current_cache, connection_generation
    cache = current_cache()
    connection = connection_generation(_cas())
    # A semester is an index, never a user-specific identifier. Only decrypt
    # records owned by this verified account and current school connection.
    rows = []
    metadata = []
    if cache:
        for item in cache.describe(student_id):
            if item["resource"] not in {"schedule", "schedule_v2"}:
                continue
            if item["resource"] == "schedule" and cache.get(student_id, connection, "schedule_v2", item["semester"]):
                continue
            value = cache.get(student_id, connection, item["resource"], item["semester"])
            if value:
                rows.extend(dict(row) for row in value["data"])
                metadata.append(value)
    cached = sorted({str(r.get("semester") or "").strip() for r in rows if r.get("semester")})
    fresh = [r for r in rows if str(r.get("semester") or "").strip() in labels] if labels else []
    if fresh:
        from datetime import datetime, timezone
        relevant = [value for value in metadata if any(str(row.get("semester") or "").strip() in labels for row in value["data"])]
        provenance = {}
        if relevant:
            provenance = {key: datetime.fromtimestamp(min(value[key] for value in relevant), timezone.utc).isoformat().replace("+00:00", "Z")
                          for key in ("fetched_at", "expires_at")}
            provenance["stale"] = any(value.get("stale") for value in relevant)
        return {"courses": fresh, "semester": _current_semester_zh(),
                "source": "fallback" if provenance.get("stale") else "course_cache", "message": "", "cached_semesters": cached,
                "calendar": next((row["schedule_calendar"] for row in fresh if row.get("schedule_calendar")), None),
                **provenance}
    from services.jw_session import request_context_active

    fixture = (_demo_fixture_courses(student_id)
               if _cas() is None and not request_context_active() else None)
    if fixture:
        return {"courses": fixture, "semester": _current_semester_zh(),
                "source": "demo_fixture", "cached_semesters": cached,
                "message": "⚠️ 演示课表为合成数据，不用于真实到课判断（与「课表」页面同源）。"}
    have = "、".join(cached) if cached else "空"
    want = _current_semester_zh() or "、".join(sorted(labels)) or "未配置学期"
    return {"courses": [], "semester": "", "source": "stale_cache", "cached_semesters": cached,
            "message": (f"⚠️ 本地只有 {have} 的课表缓存，没有当前学期（{want}）的课表；"
                        "请登录统一身份认证后重试。")}


# ── 内部查询函数（非 tool 装饰器，供 tool 复用） ──────

def _norm_course_name(name: str) -> str:
    """规范化课程名称（共享实现 utils/course_name）：去括号/引号/空白并 ASCII 大写，
    例：计算机 (B1) -> 计算机B1"""
    return _norm.norm_course_name(name)


def _query_grades(student_id: str, course_name: str = None, semester: str = None) -> list[dict]:
    """Read the same verified, expiring records used by grade tools."""
    if _is_locked(student_id):
        return []
    from services.grade_sheet import read_cached_sheet
    sheet = read_cached_sheet(student_id, semester, client=_cas())
    rows = [dict(row) for row in sheet["grades"]] if sheet else []
    if not rows and student_id == _DEMO_STUDENT_ID and _cas() is None:
        from services.jw_session import request_context_active
        if not request_context_active():
            try:
                path = Path(__file__).resolve().parents[1] / "fixtures" / "demo" / f"{student_id}.json"
                fixture = json.loads(path.read_text(encoding="utf-8"))
                if fixture.get("synthetic"):
                    rows = [dict(row) for row in fixture.get("grades") or []]
            except (OSError, ValueError):
                pass
    if semester and not sheet:
        rows = [row for row in rows if semester in str(row.get("semester") or "")]
    if course_name:
        rows = [row for row in rows if _norm_course_name(course_name) in _norm_course_name(str(row.get("course_name") or ""))]
    # 展示口径：等级制（score 哨兵 -1 且有原文）用原文
    for r in rows:
        if "score_display" not in r:
            r["score_display"] = r.get("score_text") if r.get("score") == -1 and r.get("score_text") else r.get("score")
    return rows


_DAY_MAP = {"1": "周一", "2": "周二", "3": "周三", "4": "周四", "5": "周五", "6": "周六", "7": "周日"}


def _parse_schedule_groups(s: str) -> list[dict]:
    """
    解析 jw 课表的一个或多个 scheduleGroupStr 分段，如：
    '2~11周 西区电三楼406 :5(6,7,8,9) 徐伟'
    返回 [{weeks, week_numbers, location, day_str, day_num, periods, teacher_hint, raw}, ...]
    """
    import re as _re

    from utils.schedule_parse import parse_course_time

    if not s:
        return []
    parts = [part.strip() for part in _re.split(r"(?:\r?\n|[;；])+", s) if part.strip()]
    results: list[dict] = []
    for part in parts:
        result = {
            "weeks": "",
            "week_numbers": [],
            "location": "",
            "day_str": "",
            "day_num": None,
            "periods": "",
            "teacher_hint": "",
            "raw": part,
        }
        week_slot = next(
            (slot for slot in parse_course_time(part) if slot.get("week_numbers") is not None),
            None,
        )
        if week_slot:
            result["weeks"] = week_slot["weeks_raw"]
            result["week_numbers"] = list(week_slot.get("week_numbers") or [])

        dm = _re.search(r":([1-7])\(([^)]+)\)", part)
        if dm:
            result["day_num"] = int(dm.group(1))
            result["day_str"] = _DAY_MAP.get(dm.group(1), f"周{dm.group(1)}")
            result["periods"] = dm.group(2).strip()
            # Some experimental classes use explicit clocks rather than unit numbers.
            clock_slot = next((slot for slot in parse_course_time(dm.group(2)) if slot.get("clock")), None)
            if clock_slot:
                start, end = clock_slot["clock"]
                result["start_time"] = f"{start // 60:02d}:{start % 60:02d}"
                result["end_time"] = f"{end // 60:02d}:{end % 60:02d}"

        loc_part = part[:dm.start()] if dm else part
        if result["weeks"]:
            loc_part = loc_part.replace(result["weeks"], "", 1)
        result["location"] = loc_part.strip()

        if dm:
            result["teacher_hint"] = part[dm.end():].strip()
        results.append(result)
    return results


def _parse_schedule_group_str(s: str) -> dict:
    """Compatibility projection for legacy scripts that only consume one meeting."""
    parsed = _parse_schedule_groups(s)
    if parsed:
        return parsed[0]
    return {
        "weeks": "",
        "week_numbers": [],
        "location": "",
        "day_str": "",
        "day_num": None,
        "periods": "",
        "teacher_hint": "",
        "raw": str(s or ""),
    }


def _fetch_real_schedule_uncached(cas_client, semester_id: int) -> list[dict] | None:
    """
    从 jw 内部 API 获取个人课表，解析为标准格式。
    返回 None 表示失败。
    """
    if _OFFLINE:
        return None
    data = cas_client.get_course_table(semester_id)
    if not isinstance(data, dict) or "error" in data:
        return None

    lessons = data.get("lessons")
    if not isinstance(lessons, list):
        return None

    courses = []
    for lesson in lessons:
        if not isinstance(lesson, dict):
            continue
        course_obj = lesson.get("course") or {}
        if not isinstance(course_obj, dict):
            log.warning("课表单条记录缺少 course 字段，已跳过")
            continue
        course_code = course_obj.get("code") or lesson.get("code") or ""
        course_name = course_obj.get("nameZh") or lesson.get("nameZh") or ""
        if not any(isinstance(value, str) and value.strip() for value in (course_code, course_name)):
            log.warning("课表单条记录缺少课程名与课号，已跳过")
            continue
        credits = lesson.get("credits") if lesson.get("credits") is not None else course_obj.get("credits")

        # 解析教师
        teachers = lesson.get("teacherAssignmentList")
        teacher_names = []
        for assignment in teachers if isinstance(teachers, list) else []:
            if not isinstance(assignment, dict):
                continue
            person = assignment.get("person")
            name = person.get("nameZh") if isinstance(person, dict) else None
            if not isinstance(name, str) or not name.strip():
                name = assignment.get("nameZh")
            if isinstance(name, str) and name.strip():
                teacher_names.append(name.strip())
        teacher_str = ",".join(teacher_names) if teacher_names else ""

        # 解析时间地点
        schedule_str = str(lesson.get("scheduleGroupStr") or "")
        parsed_groups = _parse_schedule_groups(schedule_str)
        meetings = []
        teacher_hints: list[str] = []
        for parsed in parsed_groups:
            periods_list = parse_periods(parsed["periods"])
            time_range = periods_to_range(periods_list)
            if parsed["teacher_hint"] and parsed["teacher_hint"] not in teacher_hints:
                teacher_hints.append(parsed["teacher_hint"])
            meetings.append({
                "day": parsed["day_str"],
                "weekday": parsed["day_num"],
                "weeks": parsed["weeks"],
                "week_numbers": parsed["week_numbers"],
                "periods": periods_list,
                "period_label": time_range["periods_text"] if time_range else "",
                "start_time": parsed.get("start_time") or (time_range["start"] if time_range else ""),
                "end_time": parsed.get("end_time") or (time_range["end"] if time_range else ""),
                "location": parsed["location"],
                "teachers": [parsed["teacher_hint"]] if parsed["teacher_hint"] else teacher_names,
                "raw": parsed["raw"],
            })

        if not teacher_str and teacher_hints:
            teacher_str = ",".join(teacher_hints)

        rendered_times = []
        for meeting in meetings:
            rendered_times.append(" ".join(value for value in (
                str(meeting.get("day") or ""),
                str(meeting.get("weeks") or ""),
                str(meeting.get("period_label") or ""),
                (
                    f"{meeting['start_time']}-{meeting['end_time']}"
                    if meeting.get("start_time") and meeting.get("end_time") else ""
                ),
            ) if value))
        time_str = "; ".join(rendered_times) or schedule_str
        locations = list(dict.fromkeys(
            str(meeting.get("location") or "") for meeting in meetings if meeting.get("location")
        ))
        location = " / ".join(locations)
        first_meeting = meetings[0] if len(meetings) == 1 else {}

        courses.append({
            "lesson_id": str(lesson.get("id") or ""),
            "lesson_code": str(lesson.get("code") or ""),
            "course_code": course_code,
            "course_name": course_name,
            "teacher": teacher_str,
            "credits": credits,
            "time": time_str,
            "location": location,
            "day": first_meeting.get("day", ""),
            "weeks": first_meeting.get("weeks", ""),
            "periods": ",".join(str(value) for value in first_meeting.get("periods", [])),
            "start_time": first_meeting.get("start_time", ""),
            "end_time": first_meeting.get("end_time", ""),
            "meetings": meetings,
            "compulsory": lesson.get("compulsory", True),
        })

    from utils.schedule_normalize import normalize_courses, courses_from_activities, calendar_with_school_dates
    calendar = calendar_with_school_dates(_get_schedule_calendar(cas_client, semester_id), data)
    if hasattr(cas_client, "get_course_table_details"):
        try:
            structured = courses_from_activities(cas_client.get_course_table_details(semester_id), courses)
            if structured is not None and (structured or not lessons):
                for row in structured:
                    row["schedule_calendar"] = calendar
                return structured
        except Exception as exc:
            from services.personal_resource_cache import CacheInvalidated
            if isinstance(exc, CacheInvalidated):
                raise
            log.warning("精确课表暂不可用 (%s)", type(exc).__name__)
    if lessons and not courses:
        return None
    for row in courses:
        row["summary_incomplete"] = len(courses) < len(lessons)
        row["schedule_precision"] = "summary"
        row["schedule_calendar"] = calendar
    return normalize_courses(courses)


def _sync_courses_to_db(student_id: str, courses: list[dict], semester: str) -> None:
    """Compatibility hook; persistence is performed by the guarded fetch cache."""
    return None


def _fetch_real_grades_uncached(cas_client) -> list[dict] | None:
    """Compatibility projection of the official transcript, without persistence."""
    if _OFFLINE:
        return None
    from services.grade_sheet import get_grade_sheet
    return _grade_rows(get_grade_sheet(cas_client, use_cache=False))


def _grade_rows(sheet: dict):
    rows = _SchoolRows(dict(row) for row in sheet["grades"])
    rows.grade_sheet = sheet
    rows.source = sheet["source"]
    return rows


def _sync_grades_to_db(student_id: str, grades: list[dict]) -> None:
    """Compatibility hook; personal records never return to legacy plaintext."""
    return None


def _cached_school_fetch(client, resource: str, semester: str, loader):
    from services.personal_resource_cache import current_cache, connection_generation
    cache = current_cache()
    if cache is None:
        return loader()
    owner = str(client.student_id or "")
    if not owner:
        return None
    loaded = False
    def load():
        nonlocal loaded
        loaded = True
        return loader()
    value = cache.fetch(owner, connection_generation(client), resource, semester, load)
    if value is None:
        return None
    rows = _SchoolRows(dict(row) for row in value["data"])
    rows.cache_metadata = {key: value[key] for key in ("fetched_at", "expires_at", "stale")}
    rows.source = "fallback" if value["stale"] else ("real" if loaded else ("course_cache" if resource in {"schedule", "schedule_v2"} else "personal_cache"))
    return rows


class _SchoolRows(list):
    """Internal list projection that retains the cache's actual timestamps."""


def _cache_provenance(rows):
    from datetime import datetime, timezone
    values = dict(getattr(rows, "cache_metadata", {}))
    for key in ("fetched_at", "expires_at"):
        if key in values:
            values[key] = datetime.fromtimestamp(values[key], timezone.utc).isoformat().replace("+00:00", "Z")
    return values


def _fetch_real_schedule(cas_client, semester_id: int, semester_name: str | None = None) -> list[dict] | None:
    def load():
        rows = _fetch_real_schedule_uncached(cas_client, semester_id)
        if rows is not None:
            # Persist an explicit semester label for all downstream consumers.
            label = semester_name
            if not label:
                current = _get_current_semester()
                label = str(current.get("nameZh") or semester_id) if current and current.get("id") == semester_id else str(semester_id)
            for row in rows:
                row.setdefault("semester", label)
        return rows
    return _cached_school_fetch(cas_client, "schedule_v2", str(semester_id), load)


def _fetch_real_grades(cas_client, semester: str | None = None) -> list[dict] | None:
    if _OFFLINE:
        return None
    from services.grade_sheet import get_grade_sheet
    return _grade_rows(get_grade_sheet(cas_client, semester))


def _request_jw_semesters():
    """Use only this request's school session, never another user's client."""
    from services.jw_session import current_client

    cas = current_client()
    if cas is None or _OFFLINE:
        return None, None
    if not cas.is_logged_in:
        return cas, None
    try:
        values = cas.get_grade_semesters()
        return cas, values if isinstance(values, list) else None
    except Exception as exc:
        log.warning("教务学期查询失败 (%s)", type(exc).__name__)
        return cas, None


def _unique_jw_current(semesters) -> dict | None:
    if not isinstance(semesters, list):
        return None
    current = [item for item in semesters if isinstance(item, dict) and item.get("current") is True]
    if len(current) != 1:
        return None
    item = current[0]
    semester_id = item.get("id")
    if isinstance(semester_id, str) and semester_id.isascii() and semester_id.isdecimal():
        semester_id = int(semester_id)
    if type(semester_id) is not int or semester_id <= 0:
        return None
    return {**item, "id": semester_id}


def _get_current_semester() -> dict | None:
    """Prefer an identified JW semester. Use the catalog for visitors and confirmed new-student empty lists."""
    cas, semesters = _request_jw_semesters()
    if cas is not None:
        unique = _unique_jw_current(semesters)
        if unique is not None:
            return unique
        # 若成绩学期列表无唯一 current（如新生尚无成绩学期），先用官方教学周名匹配，再回退公开目录
        if isinstance(semesters, list) and any(isinstance(item, dict) and item.get("nameZh") for item in semesters) and hasattr(cas, "get_current_teach_week"):
            try:
                tw = cas.get_current_teach_week()
                tw_name = str((tw or {}).get("currentSemester") or "").strip() if isinstance(tw, dict) else ""
                if tw_name:
                    matches = [item for item in semesters if isinstance(item, dict)
                               and str(item.get("nameZh") or "").strip() == tw_name]
                    if len(matches) == 1:
                        return _unique_jw_current([{**matches[0], "current": True}])
            except Exception:
                pass
        # An explicitly empty school list occurs before a new student has grade terms.
        # A failed read or a contradictory nonempty list cannot establish that case.
        if semesters != []:
            return None
    try:
        api = _catalog()
        current = api.get_current_semester()
        if current and isinstance(current, dict) and "error" not in current:
            return {**current, "semester_source": "public_catalog"}
    except Exception:
        pass
    return None


def _get_current_semester_id() -> int | None:
    current = _get_current_semester()
    return current.get("id") if current else None


def _get_schedule_calendar(cas_client, semester_id: int) -> dict:
    from utils.schedule_normalize import calendar_from_school, configured_calendar
    from services.personal_resource_cache import current_cache, connection_generation
    if not hasattr(cas_client, "get_semester_calendar"):
        return configured_calendar()
    def load():
        return calendar_from_school(cas_client.get_semester_calendar(semester_id))
    try:
        cache = current_cache()
        owner = str(getattr(cas_client, "student_id", "") or "")
        if cache and owner:
            value = cache.fetch(owner, connection_generation(cas_client), "semester_calendar", str(semester_id), load, freshness=1800)
            if value:
                return value["data"]
        else:
            value = load()
            if value:
                return value
    except Exception as exc:
        from services.personal_resource_cache import CacheInvalidated
        if isinstance(exc, CacheInvalidated):
            raise
        log.warning("教务学期日历暂不可用 (%s)", type(exc).__name__)
    return configured_calendar()


def _schedule_precision_message(courses: list[dict]) -> str:
    if any(row.get("summary_incomplete") for row in courses):
        return "部分课程记录缺少有效课程信息；当前仅展示可确认的课程，请刷新或核对教务课表。"
    if any(row.get("schedule_precision") != "structured" for row in courses):
        return "精确排课暂不可用，当前显示课程摘要；临时安排请核对教务系统或点击刷新。"
    return ""


def _time_str_to_minutes(t: str) -> int:
    """将 '8:40' 或 '14:00' 转换为分钟数 520 或 840"""
    try:
        parts = t.strip().split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except (ValueError, IndexError):
        return 0


def _int_time_to_str(t: int) -> str:
    """将整数时间（如 1930、840）转换为 '19:30' 或 '08:40'"""
    h, m = divmod(t, 100)
    return f"{h:02d}:{m:02d}"


# ── Tool 定义 ──────────────────────────────────────────

@tool
def query_schedule(student_id: str = None, week: int = None, day: str = None) -> dict:
    """
    查询指定学生的课程表。
    优先从 jw 内部 API 获取真实课表，失败时回退到 SQLite。

    Args:
        student_id: 学号（登录用户；未登录时此查询锁定）
        week: 已废弃——数据源（本地缓存/全学期课表）无周次维度，传参会被忽略；
            单日查询请用 query_daily_schedule
        day: 星期几（可选），如 "周一"、"周二"

    Returns:
        {"student_id": "...", "courses": [...], "count": N,
         "source": "real"|"fallback"}
    """
    sid = student_id

    if _is_locked(sid):
        return {"student_id": sid, "courses": [], "count": 0,
                "source": "locked", "message": _LOGIN_MSG}

    # 尝试真实 jw API
    cas = _cas()
    if cas:
        try:
            current = _get_current_semester()
            sem_id = current.get("id") if current else None
            if sem_id:
                real_courses = _fetch_real_schedule(cas, sem_id, str(current.get("nameZh") or ""))
                if real_courses is not None:
                    sem_name = str(current.get("nameZh") or "")

                    # 同步到数据库
                    _sync_courses_to_db(sid, real_courses, sem_name)

                    # 按 day 过滤
                    courses = real_courses
                    if day:
                        courses = [c for c in courses if day in c.get("time", "")]

                    return {"student_id": sid, "courses": courses, "count": len(courses),
                            "source": getattr(real_courses, "source", "real"), "semester": sem_name,
                            "calendar": next((row["schedule_calendar"] for row in real_courses if row.get("schedule_calendar")), None) or _get_schedule_calendar(cas, sem_id),
                            "message": _schedule_precision_message(courses),
                            **_cache_provenance(real_courses)}
        except Exception as e:
            from services.personal_resource_cache import CacheInvalidated
            if isinstance(e, CacheInvalidated):
                raise
            log.warning("课表 API 失败，降级到本地缓存 (%s)", type(e).__name__)

    # ── Fallback: 本地**当前学期**数据或 锁定提示 ──
    if _is_locked(sid):
        return {"student_id": sid, "courses": [], "count": 0,
                "source": "locked", "message": _LOGIN_MSG}

    local = _local_courses_current_semester(sid)
    courses = local["courses"]
    if day:
        courses = [c for c in courses if day in str(c.get("time") or "")]
    from utils.schedule_normalize import normalize_courses
    courses = normalize_courses(courses)

    result = {"student_id": sid, "courses": courses, "count": len(courses),
              "source": local["source"], "semester": local["semester"],
              "calendar": local.get("calendar"),
              **{key: local[key] for key in ("fetched_at", "expires_at", "stale") if key in local}}
    if local["message"]:
        result["message"] = local["message"]
    elif courses:
        result["message"] = _schedule_precision_message(courses)
    return result


@tool
def query_daily_schedule(date: str = None, student_id: str = None) -> dict:
    """
    查询指定学生某一天的课程安排，精确到分钟。
    支持 "今天"、"明天"、"下周三"、"2026-09-14" 等日期描述。

    Args:
        date: 日期描述（默认今天）
        student_id: 学号（默认当前登录学生）

    Returns:
         {"student_id": "...", "date": "2026-09-14", "weekday": "周一",
          "teaching_week": 3,
          "courses": [{"course_name": "...", "teacher": "...", "location": "...",
                      "start_time": "08:00", "end_time": "09:35",
                      "periods": "1-2节", "weeks": "2~11周"}, ...],
         "count": N, "source": "real"|"fallback"|"locked"}
    """
    from config import SEMESTER
    from utils.schedule_parse import (
        normalize_time_str,
        parse_course_time,
        slot_clock_range,
        slot_is_active_in_week,
        teaching_week,
    )
    from utils.time_parser import parse_natural_time
    sid = student_id

    if date:
        parsed = parse_natural_time(date)
    else:
        parsed = {"date": semester_today(), "day_of_week": ""}
    target_date = parsed["date"]
    weekday = _DAY_MAP.get(str(target_date.isoweekday()), "")

    if _is_locked(sid):
        return {
            "student_id": sid,
            "date": target_date.isoformat(),
            "weekday": weekday,
            "teaching_week": None,
            "courses": [],
            "count": 0,
            "source": "locked",
            "message": _LOGIN_MSG,
        }

    try:
        semester_start = Date.fromisoformat(str(SEMESTER.get("start_date", "")))
        total_weeks = int(SEMESTER.get("total_weeks", 18))
    except (TypeError, ValueError):
        return {
            "student_id": sid,
            "date": target_date.isoformat(),
            "weekday": weekday,
            "teaching_week": None,
            "courses": [],
            "count": 0,
            "source": "config_error",
            "message": "学期配置无效，无法判断目标日期对应的教学周",
        }
    current_week = teaching_week(target_date, semester_start, total_weeks)
    # 优先真实 jw API（登录后）
    cas = _cas()
    if cas:
        try:
            sem_id = _get_current_semester_id()
            if sem_id:
                real_courses = _fetch_real_schedule(cas, sem_id)
                if real_courses is not None:
                    from utils.schedule_normalize import project_day, week_for_date
                    calendar = next((row["schedule_calendar"] for row in real_courses if row.get("schedule_calendar", {}).get("calendar_source") == "jw"), None) or _get_schedule_calendar(cas, sem_id)
                    from utils.schedule_normalize import calendar_matches_semester
                    semester = next((str(row["semester"]) for row in real_courses if row.get("semester")), "")
                    if not calendar_matches_semester(calendar, semester):
                        return {"student_id": sid, "date": target_date.isoformat(), "weekday": weekday, "teaching_week": None,
                                "courses": [], "count": 0, "source": "calendar", "message": "当前学期校历待确认，无法确定该日安排。"}
                    current_week = week_for_date(target_date, calendar)
                    day_courses = project_day(real_courses, target_date, calendar)
                    return {"student_id": sid, "date": target_date.isoformat(), "weekday": weekday,
                            "teaching_week": current_week, "courses": day_courses,
                            "count": len(day_courses), "source": getattr(real_courses, "source", "real") if current_week else "calendar",
                            "calendar": calendar, "message": _schedule_precision_message(real_courses) if current_week else "目标日期不在当前学期范围内",
                            **_cache_provenance(real_courses)}
        except Exception as e:
            from services.personal_resource_cache import CacheInvalidated
            if isinstance(e, CacheInvalidated):
                raise
            log.warning("日课表 API 失败，降级到本地缓存 (%s)", type(e).__name__)

    # Fallback: 本地**当前学期**数据（旧学期缓存不再冒充本学期）
    local = _local_courses_current_semester(sid)
    from utils.schedule_normalize import project_day, week_for_date
    current_week = week_for_date(target_date, local.get("calendar"))
    courses = project_day(local["courses"], target_date, local.get("calendar"))

    result = {"student_id": sid, "date": target_date.isoformat(), "weekday": weekday,
              "teaching_week": current_week, "courses": courses,
              "count": len(courses), "source": local["source"] if current_week else "calendar",
              "semester": local["semester"], "calendar": local.get("calendar"),
              **{key: local[key] for key in ("fetched_at", "expires_at", "stale") if key in local}}
    if local["message"]:
        result["message"] = local["message"]
    return result


def _classroom_occupancy_minutes(value: object) -> int | None:
    import re
    if not isinstance(value, str):
        return None
    value = value.strip()
    # Official catalog's ag(':0') -> Number('0') -> 0; hs(0) -> '00:00'.
    # Accept only this observed sentinel, not arbitrary malformed clocks.
    if value == ":0":
        return 0
    match = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})", value)
    if match is None:
        return None
    hour, minute = map(int, match.groups())
    if minute > 59 or hour > 24 or (hour == 24 and minute != 0):
        return None
    return hour * 60 + minute


def _classroom_free_intervals(start: int, end: int, occupied: list[tuple[int, int]]) -> list[dict]:
    """Complement of the union of half-open intervals, clipped to the query."""
    free = []
    cursor = start
    for left, right in sorted(occupied):
        left, right = max(start, left), min(end, right)
        if right <= left:
            continue
        if left > cursor:
            free.append((cursor, left))
        cursor = max(cursor, right)
    if cursor < end:
        free.append((cursor, end))
    return [{"start": _classroom_clock(left), "end": _classroom_clock(right)} for left, right in free]


def _catalog_administrative_notice(kind: str, item: dict) -> bool:
    """The official page ignores these notices in three specific rooms only."""
    import re
    return (kind == "tmpLessons"
            and item.get("classroomName") in {"5101", "3B103", "2721"}
            and isinstance(item.get("courseName"), str)
            and re.search(r"shaomy|63606483|登记|申请|确认", item["courseName"]) is not None)


_OCCUPANCY_KINDS = {
    "lessons": "课程", "tmpLessons": "临时排课", "roomOccupies": "借用",
    "exams": "考试", "makeupExams": "补考", "tmpExams": "临时考试",
}
_CLASSROOM_INVALID = "学校教室接口返回的数据不完整，无法判断空闲情况，请稍后重试。"
_CLASSROOM_UPSTREAM = ("当前未能连接学校教室查询服务（catalog.ustc.edu.cn），未能取得实时占用数据；"
                       "请稍后重试，当前不能判断哪些教室空闲。")


def _classroom_timetable(api, date_str: str) -> tuple[dict | None, tuple[str, str] | None]:
    payload = api.get_timetable(date_str)
    if isinstance(payload, dict) and "error" in payload:
        if payload.get("code") == "CATALOG_AUTH_REQUIRED":
            return None, ("CATALOG_AUTH_REQUIRED", "学校公开查询接口限制了当前服务器的校外访问。"
                          "可在校园网络打开官方页面，或使用学校提供的登录方式访问。")
        return None, ("CLASSROOM_UPSTREAM_UNAVAILABLE", _CLASSROOM_UPSTREAM)
    timetable = payload.get("timetable") if isinstance(payload, dict) else None
    if (not isinstance(timetable, dict)
            or any(not isinstance(timetable.get(kind), list) for kind in _OCCUPANCY_KINDS)
            or any(not isinstance(item, dict) or not str(item.get("buildingCode")).isdecimal()
                   for kind in _OCCUPANCY_KINDS for item in timetable[kind])):
        return None, ("CLASSROOM_INVALID_RESPONSE", _CLASSROOM_INVALID)
    return timetable, None


def _classroom_clock(minutes: int) -> str:
    return f"{minutes // 60:02}:{minutes % 60:02}"


def _classroom_slots(intervals: list[dict]) -> str:
    return "、".join(f"{item['start']}-{item['end']}" for item in intervals)


def _classroom_longest_gap(room: dict) -> int:
    return max((_time_str_to_minutes(item["end"]) - _time_str_to_minutes(item["start"])
                for item in room["free_intervals"]), default=0)


def _classroom_room_row(item: dict, building_code: int) -> dict:
    from tools.api_client import building_short_name

    return {"room": item["cn"].strip(), "building": building_short_name(building_code),
            "building_code": building_code, "seats": item.get("seats"), "floor": item.get("floor"),
            "room_type_code": item.get("roomTypeCode")}


def _classroom_occupancy_detail(kind: str, item: dict, start: int, end: int) -> dict:
    title = next((item[key].strip() for key in ("courseName", "examName", "occupyName", "roomOccupyName",
                                               "activityName", "eventName", "title", "name", "reason")
                  if isinstance(item.get(key), str) and item[key].strip()), "")
    teachers = item.get("teachers") or item.get("teacherNames") or item.get("teacherName") or []
    if isinstance(teachers, (str, dict)):
        teachers = [teachers]
    names = []
    for teacher in teachers if isinstance(teachers, list) else []:
        if isinstance(teacher, dict):
            teacher = teacher.get("name") or teacher.get("teacherName") or teacher.get("cn")
        if isinstance(teacher, str) and teacher.strip():
            names.append(teacher.strip())
    return {"kind": _OCCUPANCY_KINDS[kind], "title": title, "teachers": names,
            "start": _classroom_clock(start), "end": _classroom_clock(end)}


def _classroom_building_rooms(rooms: dict, records: list, building_code: int,
                              start: int, end: int, target_key: str = "") -> dict:
    from tools.api_client import normalize_classroom_name

    occupied = {key: [] for key in rooms}
    unknown, unlisted = set(), set()
    details = []
    ignored = 0
    for kind, item in records:
        name = item.get("classroomName")
        if not isinstance(name, str) or not name.strip():
            # A record without a room could affect any room in this building.
            return {"error_code": "CLASSROOM_INVALID_RESPONSE"}
        key = normalize_classroom_name(name)
        if key not in rooms:
            unlisted.add(name.strip())
            continue
        if _catalog_administrative_notice(kind, item):
            ignored += 1
            continue
        left = _classroom_occupancy_minutes(item.get("start"))
        right = _classroom_occupancy_minutes(item.get("end"))
        if left is None or right is None or left >= right:
            unknown.add(key)
            continue
        if left < end and right > start:
            occupied[key].append((left, right))
            if key == target_key:
                details.append(_classroom_occupancy_detail(kind, item, left, right))

    rows = {}
    for key, item in sorted(rooms.items(), key=lambda pair: pair[1]["cn"].strip()):
        if key in unknown:
            continue
        intervals = _classroom_free_intervals(start, end, occupied[key])
        rows[key] = {**_classroom_room_row(item, building_code), "free_intervals": intervals,
                     "free_slots": _classroom_slots(intervals), "fully_free": not occupied[key]}
    fully_free = [row for row in rows.values() if row["fully_free"]]
    return {"rows": rows, "fully_free": fully_free, "total_rooms": len(rooms),
            "occupied_rooms": len(rows) - len(fully_free), "fully_free_count": len(fully_free),
            "unknown_count": len(unknown), "unknown_rooms": sorted(rooms[key]["cn"].strip() for key in unknown),
            "unlisted_rooms": sorted(unlisted), "ignored_notice_count": ignored,
            "occupancies": sorted(details, key=lambda item: (item["start"], item["end"]))}


@tool
def find_empty_room(building: str, time_desc: str = "今天", room: str = "") -> dict:
    """从官方教室目录和当天排课查询教室安排、空档或校区整段空闲教室。

    Args:
        building: 教学楼、教室号或校区，如“三教”“2502”“二教2502”“东区”。
        time_desc: 同一天的日期、节次或时段，如“今天”“现在到晚上10点”“下午到晚上”。
        room: 可选教室号，填写时查看该教室的占用明细和自身空档。
    """
    import re

    from tools.api_client import (
        CLASSROOM_SOURCE_URL, ClassroomTargetError, building_short_name, normalize_classroom_name,
        resolve_building, resolve_campus_buildings, resolve_room_target,
    )
    from utils.time_parser import (
        CLASSROOM_DAY_END, CLASSROOM_DAY_START, ClassroomTeachingWindowError, parse_classroom_time_range,
    )

    label = building or room
    mode = "room_schedule" if room else "range"
    base = {"date": "", "time": time_desc, "source_url": CLASSROOM_SOURCE_URL, "warnings": []}

    def unavailable(code: str, message: str, **extra) -> dict:
        unsupported = code in {"INVALID_TIME_RANGE", "UNKNOWN_BUILDING", "UNKNOWN_ROOM", "AMBIGUOUS_ROOM",
                               "ROOM_BUILDING_MISMATCH", "ROOM_TARGET_CONFLICT"}
        room_fields = ({"fully_free": None, "occupancies": [], "room_free_intervals": [], "room_free_slots": ""}
                       if mode == "room_schedule" else {})
        return {**base, "building": label, "mode": mode, **room_fields, "empty_rooms": [],
                "count": 0, "displayed_count": 0, "source": "fallback",
                "outcome": "unsupported" if unsupported else "unavailable",
                "error_code": code, "error": message, "message": message, **extra}

    try:
        window = parse_classroom_time_range(time_desc)
    except ClassroomTeachingWindowError as exc:
        return unavailable("INVALID_TIME_RANGE", str(exc))
    except (ValueError, OverflowError):
        message = "请提供同一天的日期、完整起止时间、节次或上午/下午/晚上；跨天请分两天查询。"
        return unavailable("INVALID_TIME_RANGE", message)

    period, window_mode = window["period"], window["mode"]
    period_start, period_end = window["period_start"], window["period_end"]
    if window_mode == "day_overview":
        period_start, period_end = CLASSROOM_DAY_START, CLASSROOM_DAY_END
    date_str = window["date"].isoformat()
    base.update(date=date_str, period_start=period_start, period_end=period_end,
                time=f"{'全天空档' if window_mode == 'day_overview' else period}({period_start}-{period_end})")
    if window.get("resolved_from_now"):
        base["resolved_from_now"] = True
    req_start, req_end = _time_str_to_minutes(period_start), _time_str_to_minutes(period_end)

    building_code = resolve_building(building, exact=True)
    campus_codes = resolve_campus_buildings(building)
    embedded_room = bool(not (building_code or campus_codes)
                         and re.search(r"[0-9][a-z0-9]*(?:教室)?$", normalize_classroom_name(building)))
    if not (building_code or campus_codes or embedded_room):
        building_code = resolve_building(building)
    if building and not (building_code or campus_codes or embedded_room):
        return unavailable("UNKNOWN_BUILDING", "暂未识别该教学楼或校区。请提供楼名、校区名或具体教室号。")
    if not building and not room:
        return unavailable("UNKNOWN_BUILDING", "请提供楼名、校区名或具体教室号。")

    mode = ("room_schedule" if room or embedded_room else "campus_overview" if campus_codes else window_mode)
    directory_error = "官方教室目录缺失或格式异常，无法核实教室。"
    target_fields = {}
    try:
        api = _catalog()
        if mode != "room_schedule":
            timetable, failure = _classroom_timetable(api, date_str)
            if failure:
                return unavailable(*failure)
        inventory = api.get_classrooms()
        if (not isinstance(inventory, dict) or "error" in inventory or not isinstance(inventory.get("rooms"), list)
                or not inventory["rooms"] or any(not isinstance(item, dict) for item in inventory["rooms"])):
            return unavailable("CLASSROOM_INVENTORY_UNAVAILABLE", directory_error)
        base.update(inventory_version=inventory.get("version"), inventory_source_url=inventory.get("source_url"),
                    inventory_retrieved_on=inventory.get("retrieved_on"))

        target_key = ""
        if mode == "room_schedule":
            scope = [building_code] if building_code else campus_codes
            target = resolve_room_target(building, inventory) if embedded_room else None
            if embedded_room and not target:
                return unavailable("UNKNOWN_ROOM", f"官方目录未找到教室 {building}，请核对教室号。")
            if room:
                explicit_target = resolve_room_target(room, inventory, [target[0]] if target else scope)
                if not explicit_target:
                    return unavailable("UNKNOWN_ROOM", f"官方目录未找到教室 {room}，请核对教室号。")
                if target and target != explicit_target:
                    return unavailable("ROOM_TARGET_CONFLICT", "提供了两个不同的教室号，请确认要查哪一间。")
                target = explicit_target
            building_code, target_name = target
            target_key = normalize_classroom_name(target_name)

        codes = campus_codes if mode == "campus_overview" else [building_code]
        if building_code and mode != "campus_overview":
            label = building_short_name(building_code)
        rooms_by_building = {code: {} for code in codes}
        broken_directories = set()
        for item in inventory["rooms"]:
            raw_code = str(item.get("buildingCode"))
            if not raw_code.isdecimal():
                return unavailable("CLASSROOM_INVENTORY_UNAVAILABLE", directory_error)
            code = int(raw_code)
            if code not in rooms_by_building:
                continue
            name = item.get("cn")
            key = normalize_classroom_name(name) if isinstance(name, str) else ""
            if not key or key in rooms_by_building[code]:
                broken_directories.add(code)
                continue
            rooms_by_building[code][key] = item
        if all(code in broken_directories or not rooms_by_building[code] for code in codes):
            return unavailable("CLASSROOM_INVENTORY_UNAVAILABLE", directory_error)
        if target_key:
            target_fields["target_room"] = _classroom_room_row(rooms_by_building[building_code][target_key], building_code)

        if mode == "room_schedule":
            timetable, failure = _classroom_timetable(api, date_str)
            if failure:
                return unavailable(*failure, **target_fields)
        records_by_building = {code: [] for code in codes}
        for kind in _OCCUPANCY_KINDS:
            for item in timetable[kind]:
                code = int(item["buildingCode"])
                if code in records_by_building:
                    records_by_building[code].append((kind, item))

        def result_for(code: int) -> dict:
            rooms = rooms_by_building[code]
            if code in broken_directories or not rooms:
                return {"error_code": "CLASSROOM_INVENTORY_UNAVAILABLE"}
            result = _classroom_building_rooms(rooms, records_by_building[code], code, req_start, req_end, target_key)
            if result.get("unknown_count") == len(rooms):
                result["error_code"] = "CLASSROOM_INVALID_RESPONSE"
            return result

        by_building = {code: result_for(code) for code in codes}
        if mode == "campus_overview":
            summaries = []
            for code, result in by_building.items():
                failed = "error_code" in result
                examples = result.get("fully_free", [])[:5]
                summaries.append({"building": building_short_name(code), "building_code": code,
                                  "total_rooms": result.get("total_rooms", len(rooms_by_building[code])) or None,
                                  "fully_free_count": None if failed else result["fully_free_count"],
                                  "empty_rooms": examples,
                                  "outcome": ("unavailable" if failed else
                                              "partial" if result["unknown_rooms"] or result["unlisted_rooms"] else
                                              "ok" if examples else "empty")})
            if all(summary["outcome"] == "unavailable" for summary in summaries):
                return unavailable("CLASSROOM_INVALID_RESPONSE", _CLASSROOM_INVALID, building_summaries=summaries)
            empty_rooms = [row for summary in summaries for row in summary["empty_rooms"]]
            fully_free_count = sum(summary["fully_free_count"] or 0 for summary in summaries)
            extra = {"building_summaries": summaries}
        else:
            result = by_building[building_code]
            if result.get("error_code"):
                return unavailable(result["error_code"], _CLASSROOM_INVALID, **target_fields, **{
                    key: result[key] for key in ("total_rooms", "occupied_rooms", "fully_free_count",
                                                 "unknown_count", "unknown_rooms", "unlisted_rooms",
                                                 "ignored_notice_count") if key in result
                })
            rows = result["rows"]
            empty_rooms = result["fully_free"]
            fully_free_count = result["fully_free_count"]
            extra = {}
            if mode == "room_schedule":
                target_row = rows.get(target_key)
                extra.update(target_fields, occupancies=result["occupancies"],
                             fully_free=target_row["fully_free"] if target_row is not None else None,
                             room_free_intervals=target_row["free_intervals"] if target_row else [],
                             room_free_slots=target_row["free_slots"] if target_row else "")
                if extra["fully_free"]:
                    empty_rooms = []
            elif mode == "day_overview":
                empty_rooms = sorted((row for row in rows.values() if row["free_intervals"]),
                                     key=lambda row: (not row["fully_free"], -_classroom_longest_gap(row), row["room"]))
            elif len(empty_rooms) < 3:
                partial_rooms = []
                for row in rows.values():
                    if not row["fully_free"] and (longest := _classroom_longest_gap(row)) >= 60:
                        partial_rooms.append({**row, "longest_free_minutes": longest})
                partial_rooms.sort(key=lambda row: (-row["longest_free_minutes"], row["room"]))
                extra["partial_rooms"] = partial_rooms[:8]

        warnings = []
        if mode == "campus_overview":
            unconfirmed = [summary["building"] for summary in summaries if summary["outcome"] == "unavailable"]
            if unconfirmed:
                warnings.append(f"{'、'.join(unconfirmed)}的数据无法确认，未计入整段无占用的数量。")
        unknown_rooms = sorted(name for value in by_building.values() for name in value.get("unknown_rooms", []))
        unlisted_rooms = sorted(name for value in by_building.values() for name in value.get("unlisted_rooms", []))
        if unknown_rooms:
            warnings.append(f"{len(unknown_rooms)}间教室的占用时间异常，已排除，未计为空闲。")
        if unlisted_rooms:
            warnings.append(f"占用数据含{len(unlisted_rooms)}间目录外教室，未计入可用教室；目录可能需要更新。")
        count = fully_free_count if mode == "campus_overview" else len(empty_rooms)
        found = count or mode == "room_schedule"
        return {**base, **extra, "building": label, "mode": mode, "empty_rooms": empty_rooms,
                "count": count, "displayed_count": len(empty_rooms), "source": "real",
                "outcome": "partial" if warnings else "ok" if found else "empty",
                "total_rooms": sum(len(rooms) for rooms in rooms_by_building.values()),
                "occupied_rooms": sum(value.get("occupied_rooms", 0) for value in by_building.values()),
                "fully_free_count": fully_free_count, "unknown_count": len(unknown_rooms),
                "unknown_rooms": unknown_rooms, "unlisted_rooms": unlisted_rooms, "warnings": warnings,
                "ignored_notice_count": sum(value.get("ignored_notice_count", 0) for value in by_building.values()),
                "message": "结果表示官方时间表中的占用与空档。排课无占用不等于教室已开放或允许自习。"}
    except ClassroomTargetError as exc:
        return unavailable(exc.code, str(exc))
    except Exception as exc:
        log.warning("空教室 API 请求失败，暂不返回空闲结论: %s", type(exc).__name__)
        return unavailable("CLASSROOM_UPSTREAM_UNAVAILABLE", _CLASSROOM_UPSTREAM, **target_fields)


def _official_grade_result(sid: str, semester: str | None = None) -> dict:
    from services.grade_sheet import GradeSheetError, read_cached_sheet
    empty = {"student_id": sid, "grade_contract_version": 2, "grades": [], "count": 0,
             "overview": {}, "transcript": None}
    if _is_locked(sid):
        return {**empty, "source": "locked", "message": _LOGIN_MSG}
    cas = _cas()
    error_code = "GRADE_SHEET_UNAVAILABLE"
    message = "暂时无法读取教务正式成绩单，请稍后刷新。"
    if cas:
        try:
            rows = _fetch_real_grades(cas, semester)
            if rows is not None:
                sheet = rows.grade_sheet
                return {**sheet, "student_id": sid, "count": len(rows)}
        except GradeSheetError as exc:
            error_code, message = exc.code, str(exc)
        except Exception as exc:
            from services.personal_resource_cache import CacheInvalidated
            if isinstance(exc, CacheInvalidated):
                raise
            log.warning("教务正式成绩单读取失败 (%s)", type(exc).__name__)
    # A historical flattened list lacks both official statistics and transcript
    # selection, so it can never serve as a fallback for this contract.
    cached = read_cached_sheet(sid, semester, client=cas)
    if cached and error_code != "GRADE_SEMESTER_UNKNOWN":
        return {**cached, "student_id": sid, "count": len(cached["grades"]),
                "source": "fallback", "message": "教务暂时未更新，显示上次成功读取的正式成绩单。"}
    return {**empty, "source": "unavailable", "error_code": error_code, "message": message}


@tool
def query_grade(student_id: str = None, course_name: str = None, semester: str = None) -> dict:
    """查询本人教务正式成绩单，保留学校显示成绩、绩点与可见性。

    semester 可为教务学期名、ID 或 2025-2026-1；未指定则查询全部学期。
    course_name 按课程名筛选明细。官方统计仍对应所选学期的完整成绩单。
    """
    result = _official_grade_result(student_id, semester)
    result["semester"] = semester or "全部学期"
    result["detail_filter"] = {"course_name": course_name} if course_name else {}
    if course_name:
        result["grades"] = [row for row in result["grades"]
                            if _norm_course_name(course_name) in _norm_course_name(row["course_name"])]
        result["count"] = len(result["grades"])
    return result


@tool
def calc_gpa(student_id: str = None, semester: str = None) -> dict:
    """读取教务已计算的 GPA、已获学分与平均分，不自行重算学校统计。

    semester 未指定时为全部学期；指定后读取学校对该学期的统计。
    官方未提供的统计返回 None，不能按现有明细猜测。
    """
    result = _official_grade_result(student_id, semester)
    summary = result.get("overview") or {}
    return {**{key: value for key, value in result.items() if key not in {"grades", "overview", "count"}},
            "semester": semester or "全部学期", "details": result["grades"],
            **{key: summary.get(key) for key in ("gpa", "completed_credits", "failed_credits",
                                                "total_credits", "weighted_score", "arithmetic_score")}}


@tool
def query_exam(student_id: str = None, course_name: str = None) -> dict:
    """
    查询考试安排。
    优先从真实 API 获取（专业课 + 通修课合并），失败时回退到模拟数据。

    Args:
        student_id: 学号（登录用户；未登录时此查询锁定）
        course_name: 课程名（可选），不指定则返回所有考试

    Returns:
        {"exams": [{"course": "...", "date": "...", "time": "...",
                    "location": "...", "type": "期末考试"}, ...],
         "source": "real"|"fallback"}
    """
    sid = student_id

    if _is_locked(sid):
        return {"student_id": sid, "exams": [], "count": 0,
                "source": "locked", "message": _LOGIN_MSG}

    # 优先：教务个人考试安排（精确到本人 + 考场/校区/说明；学期初可能无数据）
    try:
        cas = _cas()
        if cas and cas.is_logged_in:
            personal = cas.get_exam_arrange()
            rows = personal.get("exams") if isinstance(personal, dict) else None
            if (isinstance(rows, list) and "error" not in personal and not personal.get("note")
                    and all(isinstance(row, dict) for row in rows)):
                exams = []
                for r in rows:
                    datetime_text = str(r.get("datetime") or "")
                    date_part, _, time_part = datetime_text.partition(" ")
                    location = " ".join(x for x in (r.get("room"), r.get("building")) if x) or "待定"
                    exams.append({
                        "course": r.get("course_name") or "未知",
                        "course_code": r.get("lesson_code") or "",
                        "date": date_part,
                        "time": time_part,
                        "location": location,
                        "type": r.get("exam_type") or "考试",
                        "campus": r.get("campus") or "",
                        "note": r.get("note") or "",
                        "source": "教务个人",
                    })
                if course_name:
                    exams = [e for e in exams if course_name in e.get("course", "")]
                exams.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
                return {
                    "student_id": sid, "exams": exams, "count": len(exams),
                    "source": "jw_personal",
                }
    except Exception as e:
        log.warning("教务个人考试安排不可用，回退 catalog (%s)", type(e).__name__)

    # 尝试真实 API
    try:
        api = _catalog()
        # 获取当前学期
        current_sem = api.get_current_semester()
        if current_sem and "error" not in current_sem:
            sem_id = current_sem.get("id")
            if sem_id:
                # 同时获取专业课 + 通修课考试
                prof_exams = api.get_exams(sem_id)
                gen_exams = api.get_general_exams(sem_id)

                exams = []

                # 解析专业课考试
                if isinstance(prof_exams, list):
                    for e in prof_exams:
                        if not isinstance(e, dict) or "error" in e:
                            continue
                        lesson = e.get("lesson", {})
                        course = lesson.get("course", {})
                        course_name_cn = course.get("cn", lesson.get("code", "未知"))
                        teachers = lesson.get("teacherAssignmentList", [])
                        teacher_names = [t.get("cn", "") for t in teachers if isinstance(t, dict)]

                        rooms = e.get("examRooms", [])
                        location = rooms[0].get("room", "待定") if rooms else "待定"

                        start_time = _int_time_to_str(e.get("startTime", 0))
                        end_time = _int_time_to_str(e.get("endTime", 0))

                        exam_batch = e.get("examBatch", {})
                        exam_type = exam_batch.get("name", "期末考试") if exam_batch else "期末考试"

                        exams.append({
                            "course": course_name_cn,
                            "course_code": course.get("code", ""),
                            "date": e.get("examDate", ""),
                            "time": f"{start_time}-{end_time}",
                            "location": location,
                            "type": exam_type,
                            "mode": e.get("examMode", ""),
                            "teachers": teacher_names,
                            "source": "专业课",
                        })

                # 解析通修课考试
                if isinstance(gen_exams, list):
                    for e in gen_exams:
                        if not isinstance(e, dict) or "error" in e:
                            continue
                        # 通修课 examDate 可能是 ISO 格式 "2026-09-02T00:00:00+08:00"
                        raw_date = e.get("examDate", "")
                        exam_date = raw_date[:10] if "T" in raw_date else raw_date

                        start_time = _int_time_to_str(e.get("startTime", 0))
                        end_time = _int_time_to_str(e.get("endTime", 0))

                        exams.append({
                            "course": e.get("courseName", "未知"),
                            "course_code": e.get("courseCode", ""),
                            "date": exam_date,
                            "time": f"{start_time}-{end_time}",
                            "location": e.get("room", "待定"),
                            "type": e.get("batch", "通修考试"),
                            "dept": e.get("dept", ""),
                            "source": "通修课",
                        })

                if exams:
                    # Catalog 端点返回全校考试。只保留当前学生课表中的课程，
                    # 无法确认个人课表时宁可返回空，也不能把其他课程误作个人考试。
                    cas = _cas()
                    selected = _fetch_real_schedule(cas, sem_id) if cas else None
                    if selected is None:
                        selected = _local_courses_current_semester(sid)["courses"]
                    selected_codes = {
                        str(c.get("course_code") or "").strip().upper()
                        for c in selected if c.get("course_code")
                    }
                    selected_names = {
                        _norm_course_name(c.get("course_name") or "")
                        for c in selected if c.get("course_name")
                    }
                    if not selected_codes and not selected_names:
                        return {
                            "student_id": sid, "exams": [], "count": 0,
                            "source": "fallback",
                            "message": "无法确认当前学生的选课范围，未返回全校考试数据",
                        }
                    exams = [
                        e for e in exams
                        if str(e.get("course_code") or "").strip().upper() in selected_codes
                        or _norm_course_name(e.get("course") or "") in selected_names
                    ]
                    # 按课程名过滤
                    if course_name:
                        exams = [e for e in exams if course_name in e.get("course", "")]
                    # 按日期排序
                    exams.sort(key=lambda x: x.get("date", ""))
                    return {"student_id": sid, "exams": exams, "count": len(exams), "source": "real",
                            "semester": current_sem.get("nameZh", "")}
    except Exception as e:
        log.warning("考试 API 失败，如实提示无数据 (%s)", type(e).__name__)

    # ── Fallback: 如实提示无数据（不再生成模拟考试日期，避免误导）──
    return {"exams": [], "source": "fallback",
            "message": "⚠️ 教务接口暂时不可用，暂无考试安排数据，请稍后重试"}


@tool
def search_courses(keyword: str, limit: int = 10) -> dict:
    """
    在全校课程库中按关键词搜索课程。
    支持课程名称、课程代码搜索。

    Args:
        keyword: 搜索关键词，如 "机器学习"、"英语"、"CS"
        limit: 返回数量上限，默认 10

    Returns:
        {"keyword": "...", "courses": [...], "count": N, "source": "real"|"fallback"}
    """
    # 尝试真实 API
    try:
        api = _catalog()
        results = api.search_courses(keyword)
        if isinstance(results, list) and results and "error" not in results[0]:
            courses = []
            for item in results[:limit]:
                if not isinstance(item, dict):
                    continue
                name = item.get("name", {})
                courses.append({
                    "course_code": item.get("id", ""),
                    "course_name": name.get("cn", "") if isinstance(name, dict) else str(name),
                    "course_name_en": name.get("en", "") if isinstance(name, dict) else "",
                    "dept": item.get("dept", ""),
                })
            if courses:
                return {"keyword": keyword, "courses": courses, "count": len(courses),
                        "source": "real"}
    except Exception as e:
        log.warning("课程搜索 API 失败 (%s)", type(e).__name__)

    # Fallback: 本地数据库
    rows = _db().query(
        "SELECT code, name, teacher, credits FROM courses "
        "WHERE REPLACE(REPLACE(REPLACE(REPLACE(name,'(',''),')',''),' ',''),'　','') LIKE ? OR code LIKE ? LIMIT ?",
        (f"%{_norm_course_name(keyword)}%", f"%{keyword}%", limit),
    )
    courses = [{"course_code": r.get("code", ""), "course_name": r.get("name", ""),
                "teacher": r.get("teacher", ""), "credits": r.get("credits", 0)}
               for r in rows]
    # 本地种子课程表仅少量样例（如只有数学分析(B2)）: 再合并评课库完整课程表,
    # 保证「数学分析B1」这类课程名也能被检索到（按归一化课程名去重）
    seen = {_norm_course_name(c["course_name"]) for c in courses}
    try:
        with sqlite3.connect(str(_REVIEW_DB), timeout=10) as conn:
            conn.row_factory = sqlite3.Row
            extra = conn.execute(
                "SELECT code, name, credit FROM courses WHERE "
                "REPLACE(REPLACE(REPLACE(REPLACE(name,'(',''),')',''),' ',''),'　','') LIKE ? "
                "LIMIT ?",
                (f"%{_norm_course_name(keyword)}%", limit),
            ).fetchall()
        for r in extra:
            key = _norm_course_name(r["name"])
            if key in seen:
                continue
            seen.add(key)
            courses.append({"course_code": r["code"] or "", "course_name": r["name"],
                            "teacher": "", "credits": r["credit"] or 0})
    except Exception as e:
        log.warning("评课库课程检索合并失败 (%s)", type(e).__name__)
    courses = courses[:limit]
    return {"keyword": keyword, "courses": courses, "count": len(courses),
            "source": "fallback", "message": "⚠️ 教务接口暂时不可用，以下为本地课程数据，仅供参考"}


@tool
def get_semester_list() -> dict:
    """
    获取可用的学期列表。
    标注当前学期（is_current=True）。

    Returns:
        {"semesters": [...], "current_semester": "...", "source": "real"|"fallback"}
        接口不可用时两项学期结果留空；configured_semester 仅为本地配置参考。
    """
    cas, school_semesters = _request_jw_semesters()
    if isinstance(school_semesters, list):
        current = _unique_jw_current(school_semesters)
        result = [{
            "id": item.get("id"), "code": item.get("code", ""),
            "name": item.get("nameZh", ""), "start": item.get("start", ""),
            "end": item.get("end", ""),
            "is_current": current is not None and str(item.get("id")) == str(current["id"]),
        } for item in school_semesters if isinstance(item, dict) and "error" not in item]
        return {"semesters": result,
                "current_semester": str(current.get("nameZh") or "") if current else "",
                "source": "real"}
    try:
        if cas is not None:
            raise ValueError("school semesters unavailable")
        api = _catalog()
        semesters = api.get_semesters()
        if isinstance(semesters, list) and semesters and "error" not in semesters[0]:
            today = semester_today().isoformat()
            result = []
            current = None
            for s in semesters[-10:]:  # 最近 10 个学期
                if not isinstance(s, dict):
                    continue
                is_current = s.get("isLast", False)
                # 手动判断：start <= today <= end
                if s.get("start", "") <= today <= s.get("end", ""):
                    is_current = True
                entry = {
                    "id": s.get("id"),
                    "code": s.get("code", ""),
                    "name": s.get("nameZh", ""),
                    "start": s.get("start", ""),
                    "end": s.get("end", ""),
                    "is_current": is_current,
                }
                result.append(entry)
                if is_current:
                    current = entry["name"]

            return {"semesters": result, "current_semester": current or "",
                    "source": "real"}
    except Exception as e:
        log.warning("学期列表 API 失败 (%s)", type(e).__name__)

    return {
        "semesters": [],
        "current_semester": "",
        "configured_semester": _current_semester_zh(),
        "source": "fallback",
        "message": "⚠️ 教务接口暂时不可用，无法确认当前学期；本地学期配置仅供参考，未经学校实时确认",
    }


@tool
def query_course_selection(student_id: str = None, semester: str = None) -> dict:
    """
    查询选课结果。
    仅默认查询本学期时可回退到本地当前课表。

    Args:
        student_id: 学号（登录用户；未登录时此查询锁定）
        semester: 教务学期名、ID 或 2025-2026-2，省略时查本学期

    Returns:
        返回学期、选课列表、条数及来源。教务查询成功时还包含 semester_id。
    """
    sid = student_id

    if _is_locked(sid):
        return {"student_id": sid, "selections": [], "count": 0,
                "source": "locked", "message": _LOGIN_MSG}

    requested = (semester or "").strip()
    if requested in {"本学期", "当前学期", "这学期"}:
        requested = ""
    from services.grade_sheet import match_semester, normalize_semesters

    label, sem_id = requested, None
    cas = _cas()
    if cas:
        try:
            if requested:
                _, terms = _request_jw_semesters()
                rows = normalize_semesters(terms or [])
                term = match_semester(rows, requested)
                if rows and not term:
                    return {"source": "unavailable", "outcome": "needs_input", "selections": [], "count": 0,
                            "semesters": rows, "message": "请从教务学期列表中确定一个学期，按编号查询。"}
            else:
                term = _get_current_semester()
            sem_id = term.get("id") if term else None
            if sem_id:
                label = str(term.get("nameZh") or term.get("name") or sem_id)
                data = cas.get_course_selection(sem_id)
                if isinstance(data, (dict, list)) and not (isinstance(data, dict) and "error" in data):
                    # 解析选课结果
                    selections = []
                    items = data if isinstance(data, list) else data.get("data", data.get("datas", data.get("results")))
                    if isinstance(items, list) and all(isinstance(item, dict) for item in items):
                        for item in items:
                            course = item.get("course") or {}
                            if not isinstance(course, dict):
                                raise ValueError("invalid selection course")
                            course_code = item.get("courseCode") or course.get("code", item.get("code", ""))
                            course_name = item.get("courseName") or course.get("nameZh", item.get("courseNameCh", item.get("nameZh", "")))
                            if not any(isinstance(value, str) and value.strip() for value in (course_code, course_name)):
                                raise ValueError("selection has no course identity")
                            teachers = []
                            for assignment in item.get("teacherAssignmentList") or []:
                                if isinstance(assignment, dict):
                                    person = assignment.get("person") or {}
                                    name = (assignment.get("name") or assignment.get("nameZh")
                                            or (person.get("nameZh") if isinstance(person, dict) else ""))
                                    if name:
                                        teachers.append(str(name))
                            status = item.get("courseTakeStatus", item.get("status", item.get("selectStatus", "已选")))
                            if isinstance(status, dict):
                                status = status.get("nameZh") or status.get("name") or ""
                            selections.append({
                                "course_code": course_code,
                                "course_name": course_name,
                                "teacher": ",".join(teachers) or item.get("teacherName", ""),
                                "credits": course.get("credits", item.get("credits", 0)),
                                "status": status,
                                "time": item.get("dateTimePlacePersonText", item.get("scheduleText", "")),
                            })
                        return {"student_id": sid, "semester": label, "semester_id": sem_id, "selections": selections,
                                "count": len(selections), "source": "real"}
        except Exception as e:
            log.warning("选课结果 API 失败 (%s)", type(e).__name__)

    # ── Fallback: 本地数据或 锁定提示 ──
    if _is_locked(sid):
        return {"student_id": sid, "selections": [], "count": 0,
                "source": "locked", "message": _LOGIN_MSG}

    if requested:
        return {"student_id": sid, "semester": label, "semester_id": sem_id, "selections": [], "count": 0,
                "source": "unavailable", "message": (f"暂时无法读取{label}的选课结果。" if sem_id else
                    "无法确认指定学期，请使用教务学期列表中的名称或编号。")}

    local = _local_courses_current_semester(sid)
    courses = local["courses"]
    selections = [{
        "course_code": c.get("course_code", ""),
        "course_name": c.get("course_name", ""),
        "teacher": c.get("teacher", ""),
        "credits": c.get("credits", 0),
        "time": c.get("time", ""),          # 组 B 修复：上课时间（冲突判断关键字段）
        "location": c.get("location", ""),
        "semester": c.get("semester", ""),
        "status": "已选",
    } for c in courses]
    result = {"student_id": sid, "selections": selections, "count": len(selections),
              "source": local["source"], "semester": local["semester"]}
    if local["message"]:
        result["message"] = local["message"]
    return result


@tool
def query_program(student_id: str = None, module_id: int = None) -> dict:
    """
    查询培养方案。
    优先从 jw 内部 API 获取，失败时返回提示信息。

    Args:
        student_id: 学号（登录用户；未登录时此查询锁定）
        module_id: 本人培养方案内的模块ID（可选），不指定则获取本人方案

    Returns:
        {"student_id": "...", "modules": [...], "source": "real"|"unavailable"|"locked"}
    """
    sid = student_id
    if _is_locked(sid):
        return {"student_id": sid, "modules": [], "count": 0,
                "source": "locked", "message": _LOGIN_MSG}

    cas = _cas()
    if cas:
        try:
            from tools.program_tools import _parse_tree, _public_plan_course, school_credit_requirement

            data = cas.get_my_program_tree()
            if isinstance(data, (dict, list)) and not (isinstance(data, dict) and "error" in data):
                # The root belongs to this verified student. An optional module
                # must be found inside that tree, never fetched by an arbitrary ID.
                def nodes(tree):
                    if isinstance(tree, list):
                        for item in tree:
                            yield from nodes(item)
                    elif isinstance(tree, dict):
                        yield tree
                        yield from nodes(tree.get("children") or tree.get("subModules") or [])

                if module_id is not None:
                    roots = [node for node in nodes(data) if type(module_id) is int
                             and module_id > 0 and node.get("id") == module_id]
                elif isinstance(data, list):
                    roots = data
                else:
                    roots = ([data] if data.get("planCourses") else
                             data.get("children") or data.get("subModules") or [data])
                modules = []
                for node in roots:
                    if not isinstance(node, dict):
                        continue
                    courses = [course for course in _parse_tree(node) if course.get("name") or course.get("code")]
                    if not courses:
                        continue
                    kind = node.get("type") or {}
                    name = (kind.get("nameZh") if isinstance(kind, dict) else "") or node.get("nameZh") or node.get("name") or "培养方案"
                    modules.append({
                        "name": name, "code": node.get("code", ""),
                        "credits_required": school_credit_requirement(node),
                        "type": name,
                        "courses": [_public_plan_course(course) for course in courses],
                    })
                if modules:
                    return {"student_id": sid, "modules": modules, "count": len(modules), "source": "real"}
        except Exception as exc:
            log.warning("个人培养方案读取失败 (%s)", type(exc).__name__)

    return {"student_id": sid, "modules": [], "count": 0, "source": "unavailable",
            "error_code": "PERSONAL_PROGRAM_UNAVAILABLE",
            "message": "暂时无法读取个人培养方案，请确认教务登录有效后重试。"}


@tool
def search_all_lessons(student_id: str = None, keyword: str = None) -> dict:
    """
    全校开课查询：查询本学期教学班，返回有界结果及总数或已确认数量。

    Args:
        student_id: 学号（登录用户；未登录时此查询锁定）
        keyword: 关键词（可选），查询课程名/课程编号/教师/课堂号

    Returns:
        {"lessons": [{"code", "course_name", "teachers", "schedule",
                      "open_department", "credits", "course_type"}, ...],
         "count", "total"（总量未确认时为 None）, "truncated", "matched_at_least",
         "source": "jw_lesson_search"}
    """
    sid = student_id

    if _is_locked(sid):
        return {"student_id": sid, "lessons": [], "count": 0,
                "source": "locked", "message": _LOGIN_MSG}

    cas = _cas()
    if not (cas and cas.is_logged_in):
        # 2026-09-29：未登录不再返回空 —— 用本地评课库给出"谁开过/哪些学期/哪个院系"
        # 本地版走独立模块（本文件模块级名字会被包装成 StructuredTool，不能当函数调）
        from tools.lesson_local import search_lessons_local

        return search_lessons_local(sid, keyword)
    try:
        sem_id = _get_current_semester_id()
        if not sem_id:
            return {"student_id": sid, "lessons": [], "count": 0,
                    "source": "fallback", "message": "无法确认当前学期，未查询开课数据"}

        keyword = (keyword or "").strip()
        response = cas.search_all_lessons(sem_id, keyword=keyword) if keyword else cas.search_all_lessons(sem_id)
        if isinstance(response, dict) and "error" not in response:
            lessons = response.get("data")
            total = response.get("total")
            truncated = response.get("truncated")
            matched_at_least = response.get("matched_at_least")
            valid = (isinstance(lessons, list)
                     and type(truncated) is bool
                     and type(matched_at_least) is int and matched_at_least >= len(lessons)
                     and (total is None or (type(total) is int and total >= len(lessons))))
        elif isinstance(response, list):
            # Compatibility with older complete-list clients. New paged clients
            # already apply the school's filters; never filter their page again.
            lessons = response
            if keyword:
                lessons = [item for item in lessons if keyword.lower() in json.dumps(item, ensure_ascii=False).lower()]
            total = matched_at_least = len(lessons)
            truncated = False
            valid = True
        else:
            valid = False
        if not valid or any(not isinstance(item, dict) for item in lessons):
            return {"student_id": sid, "lessons": [], "count": 0,
                    "source": "fallback", "message": "教务开课查询返回异常，未获取教学班数据"}

        lessons_out = []
        for l in lessons[:30]:
            course_obj = l.get("course") or {}
            teachers = [
                t.get("name") or t.get("nameZh") or
                ((t.get("person") or {}).get("nameZh") if isinstance(t.get("person"), dict) else "")
                for t in (l.get("teacherAssignmentList") or [])
                if isinstance(t, dict)
            ]
            open_dept = l.get("openDepartment")
            course_type = l.get("courseType")
            lessons_out.append({
                "code": l.get("code") or course_obj.get("code", ""),
                "course_name": l.get("courseName") or course_obj.get("nameZh", ""),
                "credits": course_obj.get("credits", ""),
                "course_type": l.get("courseTypeName") or (course_type.get("nameZh", "") if isinstance(course_type, dict) else ""),
                "teachers": [t for t in teachers if t],
                "schedule": l.get("scheduleText") or "",
                "open_department": open_dept.get("nameZh") if isinstance(open_dept, dict) else (open_dept or ""),
            })
        result = {
            "student_id": sid,
            "keyword": keyword or "",
            "lessons": lessons_out,
            "count": len(lessons_out),
            "total": total,
            "truncated": truncated or len(lessons) > len(lessons_out),
            "matched_at_least": matched_at_least,
            "source": "jw_lesson_search",
        }
        if result["truncated"]:
            result["message"] = (f"当前展示 {len(lessons_out)} 条教学班；学校匹配总数为 {total}。"
                                 if total is not None else
                                 f"当前展示 {len(lessons_out)} 条教学班，已确认至少匹配 {matched_at_least} 条；完整总数尚未确认，请缩小关键词。")
        return result
    except Exception as e:
        log.warning("全校开课查询失败 (%s)", type(e).__name__)
        return {"student_id": sid, "lessons": [], "count": 0,
                "source": "fallback", "message": "全校开课查询暂不可用，请稍后重试"}
