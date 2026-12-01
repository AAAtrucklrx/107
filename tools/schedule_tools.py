"""
小蜗 — 日程管理 Agent 工具
提供添加日程、查看日程、冲突检测、导入课表
"""

from datetime import date, datetime, timedelta

from langchain_core.tools import tool

from services.service_container import ServiceContainer
from utils.logger import get_logger
from utils.semester_time import semester_today

log = get_logger("xiaowo.tools.schedule")


def _db():
    """获取数据库实例"""
    return ServiceContainer().db


# ── 内部函数 ───────────────────────────────────────────

def _check_conflicts(student_id: str, start_time: str, end_time: str) -> dict:
    """Check current courses and manual events; unavailable classes stay unknown."""
    schedule = _agenda_schedule(student_id)
    source = schedule.get("source", "unavailable")
    if source == "locked":
        return {"has_conflict": None, "conflicts": [], "source": source,
                "error": schedule.get("message") or "需登录教务系统后查看个人日程"}
    try:
        start, end = datetime.fromisoformat(start_time), datetime.fromisoformat(end_time)
        if start >= end or start.tzinfo is not None or end.tzinfo is not None:
            raise ValueError
    except (TypeError, ValueError):
        return {"has_conflict": None, "conflicts": [], "source": "invalid_request",
                "error": "请提供有效的本地开始和结束时间，结束时间需晚于开始时间"}

    rows = _db().query("""SELECT * FROM events WHERE student_id = ?
        AND (NOT (end_time <= ? OR start_time >= ?) OR is_recurring = 1)""",
        (student_id, start_time, end_time))
    conflicts, seen = [], set()

    def append(event_id, title, kind, first, last):
        key = (event_id, title, first, last)
        if first < end and last > start and key not in seen:
            seen.add(key)
            conflicts.append({"event_id": event_id, "title": title,
                              "time": f"{first.isoformat()} - {last.isoformat()}", "type": kind})

    for row in rows:
        first = datetime.fromisoformat(row["start_time"])
        last = datetime.fromisoformat(row["end_time"])
        if row.get("source") == "schedule_import":
            # Old imported courses do not establish current attendance, even
            # when today's school query is unavailable. Keep historical dates.
            if row.get("is_recurring") or _configured_teaching_week(first.date(), schedule) is not None:
                continue
        elif row.get("is_recurring"):
            duration = last - first
            day = max(start.date(), first.date())
            day += timedelta(days=(first.weekday() - day.weekday()) % 7)
            first = datetime.combine(day, first.time())
            last = first + duration
            if last <= start:
                first, last = first + timedelta(days=7), last + timedelta(days=7)
        append(row["id"], row["title"], row["event_type"], first, last)

    complete = source in {"real", "course_cache", "demo_fixture"}
    if complete:
        from utils.schedule_normalize import calendar_context
        try:
            calendar = calendar_context(schedule.get("calendar"))
            term_start = date.fromisoformat(calendar["semester_start"])
            term_end = date.fromisoformat(calendar["semester_end"]) + timedelta(days=1) if calendar.get("semester_end") else term_start + timedelta(weeks=calendar["total_weeks"])
            # Only this term's class timetable is known; do not infer other terms.
            complete = start.date() >= term_start and (end - timedelta(microseconds=1)).date() < term_end
            day = max(start.date(), term_start)
            stop = min(end.date(), term_end - timedelta(days=1))
            weeks = {}
            while day <= stop:
                monday = day - timedelta(days=day.weekday())
                if monday not in weeks:
                    weeks[monday] = _project_week(student_id, monday, schedule)
                for row in weeks[monday].get(day.isoweekday(), []):
                    append(None, row["title"], "course",
                           datetime.fromisoformat(f"{day.isoformat()}T{row['start_time']}:00"),
                           datetime.fromisoformat(f"{day.isoformat()}T{row['end_time']}:00"))
                day += timedelta(days=1)
            if schedule.get("source") == "unavailable" or schedule.get("course_time_incomplete"):
                complete = False
        except (TypeError, ValueError):
            complete = False
    from tools.course_tools import _is_locked
    if _is_locked(student_id):
        return {"has_conflict": None, "conflicts": [], "source": "locked", "error": "学校会话已失效，请重新登录"}
    _mark_calendar_only(schedule, start.date(), (end - timedelta(microseconds=1)).date())
    return {"has_conflict": bool(conflicts) if conflicts or complete else None,
            "conflicts": conflicts, "source": schedule.get("source", source),
            "course_check_complete": complete,
            "message": schedule.get("message", "") if complete else
                "已检查已知课程和手动日程；课程时间可能缺失或不在当前学期，尚未完整核验，请以教务课表为准。"}


def _query_day_events(student_id: str, date_str: str, *, replace_imported: bool = False) -> list[dict]:
    """直接查询某天的日程（供 get_day_view/get_week_view 批量调用）。

    is_recurring=1 语义为"每周 start_time 的星期重复"（课表导入），
    按星期过滤，避免任意日期混入全部循环事件。
    """
    events = _db().query(
        """SELECT * FROM events
           WHERE student_id = ?
           AND (date(start_time) = date(?) OR
                (is_recurring = 1 AND strftime('%w', start_time) = strftime('%w', ?)))
           ORDER BY start_time""",
        (student_id, date_str, date_str),
    )
    # Imported course rows are a projection of a past timetable, not manual
    # appointments. A verified current timetable replaces that projection only
    # in the returned view; no stored events or reminders are deleted.
    events = [e for e in events if not (
        e.get("source") == "schedule_import" and (
            replace_imported or
            (e.get("is_recurring") and str(e.get("start_time") or "")[:10] != date_str)
        )
    )]
    return [
        {
            "id": e["id"],
            "title": e["title"],
            "type": e["event_type"],
            "start_time": e["start_time"][11:16] if "T" in e["start_time"] else e["start_time"],
            "end_time": e["end_time"][11:16] if "T" in e["end_time"] else e["end_time"],
            "location": e.get("location", ""),
        }
        for e in events
    ]


def _agenda_schedule(student_id: str) -> dict:
    from tools.course_tools import query_schedule
    return query_schedule.invoke({"student_id": student_id})


def _configured_teaching_week(target: date, schedule: dict | None = None) -> int | None:
    from utils.schedule_normalize import week_for_date
    return week_for_date(target, (schedule or {}).get("calendar"))


def _replace_imported_courses(schedule: dict, target: date) -> bool:
    return (schedule.get("source") in {"real", "course_cache", "demo_fixture"}
            and _configured_teaching_week(target, schedule) is not None)


def _mark_calendar_only(schedule: dict, first: date, last: date) -> None:
    """Outside the known term, returned events come only from the calendar."""
    from utils.schedule_normalize import calendar_context
    try:
        calendar = calendar_context(schedule.get("calendar"))
        term_start = date.fromisoformat(calendar["semester_start"])
        term_end = date.fromisoformat(calendar["semester_end"]) + timedelta(days=1) if calendar.get("semester_end") else term_start + timedelta(weeks=calendar["total_weeks"])
    except (TypeError, ValueError):
        return
    if last < term_start or first >= term_end:
        schedule.update(source="calendar", message="目标日期不在当前配置学期内，仅显示已有日历记录，未核验该日期课程。")


def _project_week(student_id: str, week_start: date, schedule: dict) -> dict:
    try:
        courses = _week_courses_by_day(student_id, week_start, schedule=schedule)
        if schedule.get("course_time_incomplete"):
            schedule["message"] = "部分课程缺少可识别的排课时间，仅展示已知课程和手动日程，未完成课程时间核验。"
        return courses
    except Exception as exc:
        log.warning("日程课程解析失败 (%s)", type(exc).__name__)
        schedule.update(source="unavailable", message="无法完整解析当前课程安排，未完成课程时间核验。")
        return {}


def _merge_day_courses(events: list[dict], courses: list[dict]) -> list[dict]:
    seen = {(str(e.get("title") or ""), str(e.get("start_time") or ""),
             str(e.get("end_time") or "")) for e in events}
    for extra in courses:
        key = (extra["title"], extra["start_time"], extra["end_time"])
        if key not in seen:
            seen.add(key)
            events.append(extra)
    return sorted(events, key=lambda e: str(e.get("start_time") or ""))


# ── Tool 定义 ──────────────────────────────────────────

@tool
def add_event(
    student_id: str,
    title: str,
    start_time: str,
    end_time: str,
    location: str = None,
    description: str = None,
) -> dict:
    """
    添加一个日程事件。自动检测时间冲突。

    Args:
        student_id: 学号
        title: 日程标题
        start_time: 开始时间（ISO格式 "2026-07-29T15:00:00"）
        end_time: 结束时间（ISO格式）
        location: 地点（可选）
        description: 备注（可选）

    Returns:
        {"success": True, "event_id": 123, "conflicts": [...], "has_conflict": True}
    """
    if not title.strip():
        return {"success": False, "error": "日程标题不能为空"}

    try:
        st = datetime.fromisoformat(start_time)
        et = datetime.fromisoformat(end_time)
        if st >= et:
            return {"success": False, "error": "开始时间不能晚于结束时间"}
    except ValueError:
        return {"success": False, "error": "时间格式无效，请使用 ISO 格式"}

    checked = _check_conflicts(student_id, start_time, end_time)
    if checked.get("error"):
        return {"success": False, **checked}
    # Recheck immediately before the write, including revocation during HTTP.
    from tools.course_tools import _is_locked
    if _is_locked(student_id):
        return {"success": False, "source": "locked", "error": "学校会话已失效，请重新登录"}

    from services.session_ctx import check_qa_cancelled
    check_qa_cancelled()
    event_id = _db().execute(
        """INSERT INTO events (student_id, title, event_type, start_time, end_time,
           location, description, source)
           VALUES (?, ?, 'custom', ?, ?, ?, ?, 'manual')""",
        (student_id, title, start_time, end_time, location or "", description or ""),
    )

    return {
        "success": True,
        "event_id": event_id,
        **checked,
    }


@tool
def get_day_view(student_id: str, date_str: str = None) -> dict:
    """
    获取指定日期的日程视图。

    Args:
        student_id: 学号
        date_str: 日期（ISO格式 "2026-07-24"），不指定则默认今天

    Returns:
        {"date": "...", "day_of_week": "...", "events": [...], "count": N}
    """
    target_date = date_str or semester_today().isoformat()
    weekday = date.fromisoformat(target_date).weekday()
    day_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    schedule = _agenda_schedule(student_id)
    if schedule.get("source") == "locked":
        return {"date": target_date, "day_of_week": day_names[weekday],
                "events": [], "count": 0, "source": "locked", "message": schedule.get("message", "")}
    target = date.fromisoformat(target_date)
    week_start = target - timedelta(days=weekday)
    courses = _project_week(student_id, week_start, schedule)
    events = _query_day_events(student_id, target_date,
                               replace_imported=_replace_imported_courses(schedule, target))
    events = _merge_day_courses(events, courses.get(weekday + 1, []))
    _mark_calendar_only(schedule, target, target)

    return {
        "date": target_date,
        "day_of_week": day_names[weekday] if 0 <= weekday <= 6 else "未知",
        "events": events,
        "count": len(events),
        "source": schedule.get("source", "unavailable"),
        "message": schedule.get("message", ""),
    }


def _week_courses_by_day(student_id: str, week_start: date, *, schedule: dict | None = None) -> dict[int, list[dict]]:
    """本周**实际生效**的课程（按教学周过滤），按 weekday(1=周一) 分桶。

    为什么在这里算：`get_week_view` 是"本周"问题的**唯一权威**来源。此前它只读 events，
    而答案里同时塞了整份学期课表（`query_schedule`）→ 模型自己合并，把 5~14 周的课
    铺到第 3 周、把只有第 2 周的课铺到本周（2026-09-18 实测）。
    """
    from utils.schedule_normalize import normalize_courses, project_day
    buckets: dict[int, list[dict]] = {}
    try:
        local = schedule if schedule is not None else _agenda_schedule(student_id)
    except Exception as exc:
        log.warning("周视图课程注入失败 (%s)", type(exc).__name__)
        return buckets
    courses = normalize_courses(local.get("courses") or [])
    for course in courses:
        if not course["meetings"] or any(not m.get("weekday") or not m.get("start_time") or not m.get("end_time") for m in course["meetings"]):
            local["course_time_incomplete"] = True
    # A Monday-to-Sunday agenda can span two official Sunday-based weeks.
    # Project each actual date independently instead of assigning one week to all seven days.
    for offset in range(7):
        target = week_start + timedelta(days=offset)
        for course in project_day(courses, target, local.get("calendar")):
            if not course.get("start_time") or not course.get("end_time"):
                local["course_time_incomplete"] = True
                continue
            buckets.setdefault(target.isoweekday(), []).append({
                "title": str(course.get("course_name") or "未命名课程"), "type": "course",
                "start_time": course["start_time"], "end_time": course["end_time"],
                "location": course["location"], "source": "course_table",
            })
    return buckets


@tool
def get_week_view(student_id: str, start_date: str = None) -> dict:
    """
    获取本周日程概览。

    Args:
        student_id: 学号
        start_date: 周起始日期（ISO格式），默认本周一

    Returns:
        {"week_start": "...", "week_end": "...", "daily": {...},
         "total_events": N, "busiest_day": "...", "free_days": [...]}
    """
    today = semester_today()
    if start_date:
        week_start = date.fromisoformat(start_date)
    else:
        week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)

    day_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    daily = {}
    total_events = 0
    schedule = _agenda_schedule(student_id)
    if schedule.get("source") == "locked":
        return {"week_start": week_start.isoformat(), "week_end": week_end.isoformat(),
                "daily": {}, "total_events": 0, "busiest_day": "", "free_days": [],
                "source": "locked", "message": schedule.get("message", "")}
    week_courses = _project_week(student_id, week_start, schedule)

    for i in range(7):
        d = week_start + timedelta(days=i)
        events = _query_day_events(student_id, d.isoformat(),
                                   replace_imported=_replace_imported_courses(schedule, d))
        events = _merge_day_courses(events, week_courses.get(d.isoweekday(), []))
        count = len(events)
        total_events += count

        daily[day_names[i]] = {
            "date": d.isoformat(),
            "event_count": count,
            "busy_hours": count * 1.5,
            # 2026-09-18：原来只给"有几件事"，模型拿不到标题/时间就没法"按日期排序汇总"
            "events": events,
        }

    busy_day = max(daily, key=lambda k: daily[k]["busy_hours"])
    free_days = ([k for k, v in daily.items() if v["event_count"] == 0]
                 if _replace_imported_courses(schedule, week_start)
                 and _replace_imported_courses(schedule, week_end)
                 and not schedule.get("course_time_incomplete") else [])
    _mark_calendar_only(schedule, week_start, week_end)

    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "daily": daily,
        "total_events": total_events,
        "busiest_day": busy_day,
        "free_days": free_days,
        "source": schedule.get("source", "unavailable"),
        "message": schedule.get("message", ""),
    }


@tool
def check_conflict(student_id: str, start_time: str, end_time: str) -> dict:
    """
    检查指定时间段是否有冲突。

    Args:
        student_id: 学号
        start_time: 开始时间（ISO格式）
        end_time: 结束时间（ISO格式）

    Returns:
        {"has_conflict": True, "conflicts": [...]}
    """
    return _check_conflicts(student_id, start_time, end_time)


@tool
def import_schedule(student_id: str) -> dict:
    """
    从课业助手导入课表数据为有限的具体日程。

    开学日期与学期周数读 config.SEMESTER（每学期只更新一处）；
    节次→时钟换算复用 utils/course_periods.PERIOD_TIMES（含晚课 11-13 节）；
    按课程实际周次生成事件，不连续周与单双周不会被错误补齐。周次缺失时才
    按全学期处理并在 week_assumed 中披露；无法解析时间的课程不猜时间、不导入。

    Args:
        student_id: 学号

    Returns:
        {"imported_count": N, "event_count": M, "courses": [...],
         "week_assumed": [...], "time_unparsed": [...], "note": "..."}
    """
    from config import SEMESTER
    from tools.course_tools import query_schedule
    from utils.schedule_normalize import calendar_context, normalize_courses, date_for_weekday, week_for_date
    from utils.schedule_parse import (
        normalize_time_str,
        parse_course_time,
        slot_clock_range,
        slot_week_numbers,
    )

    schedule = query_schedule.invoke({"student_id": student_id})
    calendar = calendar_context(schedule.get("calendar"))
    try:
        base_date = date.fromisoformat(calendar["semester_start"])
    except ValueError:
        return {
            "imported_count": 0,
            "courses": [],
            "time_unparsed": [],
            "error": f"学期配置无效（SEMESTER={SEMESTER}），请检查 config.py",
        }
    try:
        total_weeks = int(calendar["total_weeks"])
    except (TypeError, ValueError):
        total_weeks = 0
    if total_weeks < 1:
        return {
            "imported_count": 0,
            "event_count": 0,
            "courses": [],
            "week_assumed": [],
            "time_unparsed": [],
            "error": f"学期周数无效（SEMESTER={SEMESTER}），请检查 config.py",
        }

    courses = normalize_courses(schedule.get("courses") or [])
    if not courses:
        message = schedule.get("message") or "当前课表为空，没有可导入的课程"
        return {
            "imported_count": 0,
            "event_count": 0,
            "courses": [],
            "week_assumed": [],
            "time_unparsed": [],
            "note": message,
        }

    imported: list[str] = []
    week_assumed: list[str] = []
    time_unparsed: list[str] = []
    event_rows: list[tuple] = []
    seen_occurrences: set[tuple] = set()
    for c in courses:
        course_name = str(c.get("course_name") or "").strip()
        time_str = (c.get("time") or "").strip()
        if not course_name:
            continue

        slots = c["meetings"]
        placed = False
        for slot in slots:
            if not slot.get("weekday"):
                continue
            if not slot.get("start_time") or not slot.get("end_time"):
                continue
            start_hhmm, end_hhmm = slot["start_time"], slot["end_time"]
            if slot.get("week_numbers") is None and course_name not in week_assumed:
                week_assumed.append(course_name)
            for week in slot_week_numbers(slot, total_weeks):
                event_date = date_for_weekday(week, slot["weekday"], calendar)
                if week_for_date(event_date, calendar) is None:
                    continue
                occurrence = (
                    course_name,
                    event_date.isoformat(),
                    start_hhmm,
                    end_hhmm,
                    str(slot.get("location") or ""),
                )
                if occurrence in seen_occurrences:
                    continue
                seen_occurrences.add(occurrence)
                event_rows.append((
                    student_id,
                    course_name,
                    f"{event_date.isoformat()}T{start_hhmm}:00",
                    f"{event_date.isoformat()}T{end_hhmm}:00",
                    slot.get("location", ""),
                    f"课表导入 · 第{week}周",
                ))
                placed = True
        if placed:
            imported.append(course_name)
        else:
            time_unparsed.append(f"{course_name}({time_str or '无时间'})")

    if not event_rows:
        note = "没有可解析的课程时间，已保留原有课表日程"
        if time_unparsed:
            note += "；未导入：" + "、".join(time_unparsed)
        return {
            "imported_count": 0,
            "event_count": 0,
            "courses": [],
            "week_assumed": week_assumed,
            "time_unparsed": time_unparsed,
            "note": note,
        }

    db = _db()
    with db.transaction() as conn:
        from services.session_ctx import check_qa_cancelled
        check_qa_cancelled()
        conn.execute(
            """DELETE FROM reminders
               WHERE event_id IN (
                   SELECT id FROM events
                   WHERE student_id=? AND source='schedule_import'
               )""",
            (student_id,),
        )
        conn.execute(
            "DELETE FROM events WHERE student_id=? AND source='schedule_import'",
            (student_id,),
        )
        conn.executemany(
            """INSERT INTO events
               (student_id, title, event_type, start_time, end_time,
                location, description, is_recurring, source)
               VALUES (?, ?, 'course', ?, ?, ?, ?, 0, 'schedule_import')""",
            event_rows,
        )
        check_qa_cancelled()  # Raising here rolls back the entire import transaction.

    note = (
        f"已按实际周次导入 {len(imported)} 门课程、{len(event_rows)} 个上课时段，"
        f"范围为第1-{total_weeks}周"
    )
    if week_assumed:
        note += "；周次缺失、按全学期处理：" + "、".join(week_assumed)
    if time_unparsed:
        note += "；以下课程时间无法解析，未导入：" + "、".join(time_unparsed)

    return {
        "imported_count": len(imported),
        "event_count": len(event_rows),
        "courses": imported,
        "week_assumed": week_assumed,
        "time_unparsed": time_unparsed,
        "note": note,
    }
