"""Lossless school meeting normalization shared by views and personal tools."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
import re

from utils.course_periods import parse_periods, periods_to_range
from utils.schedule_parse import normalize_time_str, parse_course_time, slot_clock_range, teaching_week


def _names(value) -> list[str]:
    values = value if isinstance(value, list) else re.split(r"[,，、]", str(value or ""))
    return list(dict.fromkeys(str(item).strip() for item in values if str(item).strip()))


def clock_text(value) -> str:
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or ""))
    if match and int(match[1]) < 24 and int(match[2]) < 60:
        return f"{int(match[1]):02d}:{int(match[2]):02d}"
    return ""


def semester_labels(name: str) -> set[str]:
    labels = {name, name.replace("-", "")} if name else set()
    match = re.fullmatch(r"(\d{4})-(\d{4})-([123])", name)
    if match:
        start, end, term = match.groups()
        season = {"1": "秋季", "2": "春季", "3": "夏季"}[term]
        labels.update({f"{start}{term}", f"{start if term == '1' else end}年{season}学期"})
    return labels


def calendar_matches_semester(calendar: dict, semester: str) -> bool:
    return calendar.get("calendar_source") == "jw" or not semester or semester in semester_labels(str(calendar.get("semester_code") or ""))


def configured_calendar() -> dict:
    from config import SEMESTER
    start = str(SEMESTER.get("start_date") or "")
    try:
        weekday = date.fromisoformat(start).isoweekday() % 7
    except ValueError:
        weekday = 1
    return {"semester_start": start, "semester_code": str(SEMESTER.get("name") or ""),
            "total_weeks": int(SEMESTER.get("total_weeks") or 0), "week_start_day": weekday,
            "week_dates": {}, "calendar_source": "configured"}


def calendar_context(value: dict | None = None) -> dict:
    result = configured_calendar()
    if not isinstance(value, dict):
        return result
    try:
        start = date.fromisoformat(str(value.get("semester_start") or ""))
        weeks = int(value["total_weeks"])
        first = int(value["week_start_day"])
        if not 1 <= weeks <= 60 or not 0 <= first <= 6 or start.isoweekday() % 7 != first:
            return result
    except (ValueError, TypeError, KeyError):
        return result
    dates = {}
    raw_dates = value.get("week_dates")
    for week, days in (raw_dates if isinstance(raw_dates, dict) else {}).items():
        if not str(week).isdecimal() or not 1 <= int(week) <= weeks or not isinstance(days, dict):
            continue
        valid = {}
        for weekday, text in days.items():
            try:
                day = date.fromisoformat(str(text))
                if 1 <= int(weekday) <= 7 and day.isoweekday() == int(weekday):
                    valid[str(int(weekday))] = day.isoformat()
            except (ValueError, TypeError):
                continue
        if valid:
            dates[str(int(week))] = valid
    end = {}
    try:
        final_day = date.fromisoformat(str(value.get("semester_end") or ""))
        if start <= final_day < start + timedelta(weeks=weeks):
            end["semester_end"] = final_day.isoformat()
    except ValueError:
        pass
    return {**result, **end, "semester_start": start.isoformat(), "total_weeks": weeks,
            "week_start_day": first, "week_dates": dates,
            "calendar_source": value.get("calendar_source", "jw"),
            **({"semester_code": str(value["semester_code"])} if value.get("semester_code") else {})}


def calendar_from_school(value: dict) -> dict | None:
    """Verified `/ws/semester/get/{id}` contract; do not guess missing fields."""
    if not isinstance(value, dict) or type(value.get("weekStartOnSunday")) is not bool:
        return None
    try:
        start = date.fromisoformat(value["startDate"])
        end = date.fromisoformat(value["endDate"])
    except (KeyError, ValueError, TypeError):
        return None
    first = 0 if value["weekStartOnSunday"] else 1
    if start.isoweekday() % 7 != first or not 0 <= (end - start).days < 420:
        return None
    return {"semester_start": start.isoformat(), "semester_end": end.isoformat(),
            "total_weeks": (end - start).days // 7 + 1, "week_start_day": first,
            "week_dates": {}, "calendar_source": "jw"}


def calendar_with_school_dates(calendar: dict, table: dict) -> dict:
    """Retain the official get-data date map; it contains no personal records."""
    if calendar.get("calendar_source") != "jw":
        return calendar_context(calendar)
    indices = table.get("weekIndices")
    if (isinstance(indices, list) and indices and all(type(week) is int and 1 <= week <= 60 for week in indices)
            and sorted(set(indices)) == list(range(1, max(indices) + 1))):
        calendar = {**calendar, "total_weeks": max(indices)}
    raw = table.get("oddWeekIndex2dayOfWeek2Date")
    return calendar_context({**calendar, "week_dates": raw if isinstance(raw, dict) else {}})


def week_for_date(target: date, calendar: dict | None = None) -> int | None:
    context = calendar_context(calendar)
    if context.get("semester_end") and target > date.fromisoformat(context["semester_end"]):
        return None
    for week, days in context["week_dates"].items():
        if target.isoformat() in days.values():
            return int(week)
    try:
        return teaching_week(target, date.fromisoformat(context["semester_start"]), context["total_weeks"])
    except ValueError:
        return None


def date_for_weekday(week: int, weekday: int, calendar: dict | None = None) -> date:
    context = calendar_context(calendar)
    explicit = context["week_dates"].get(str(week), {}).get(str(weekday))
    if explicit:
        return date.fromisoformat(explicit)
    offset = (weekday % 7 - context["week_start_day"]) % 7
    return date.fromisoformat(context["semester_start"]) + timedelta(weeks=week - 1, days=offset)


def _raw_meetings(course: dict) -> list[dict]:
    meetings = course.get("meetings")
    if not isinstance(meetings, list) or not meetings:
        try:
            meetings = json.loads(course.get("schedule_json") or "[]")
        except (ValueError, TypeError):
            meetings = []
    if isinstance(meetings, list) and meetings:
        return [deepcopy(item) for item in meetings if isinstance(item, dict)]
    result = []
    for slot in parse_course_time(normalize_time_str(str(course.get("time") or "").replace("\n", ";"))):
        clock = slot_clock_range(slot)
        result.append({"weekday": slot.get("day_num"), "day": slot.get("day"),
                       "weeks": slot.get("weeks_raw"), "week_numbers": slot.get("week_numbers"),
                       "periods": slot.get("periods"), "location": course.get("location", ""),
                       "start_time": f"{clock[0] // 60:02d}:{clock[0] % 60:02d}" if clock else "",
                       "end_time": f"{clock[1] // 60:02d}:{clock[1] % 60:02d}" if clock else "",
                       "raw": slot["raw"]})
    return result


def normalize_courses(courses: list[dict]) -> list[dict]:
    """Merge exact co-teaching repeats only within an identifiable teaching class.

    Different weeks, rooms, clocks or periods remain independent. Legacy rows
    without teaching-class identity are never merged across course objects.
    """
    output = []
    known = {}
    for index, original in enumerate(courses):
        if not isinstance(original, dict):
            continue
        row = deepcopy(original)
        lesson_id, lesson_code = str(row.get("lesson_id") or ""), str(row.get("lesson_code") or "")
        identity = ("id", lesson_id) if lesson_id else (("code", lesson_code) if lesson_code else ("legacy", str(index), str(row.get("course_code") or "")))
        names = _names(row.get("teacher"))
        if identity in known:
            previous = known[identity]
            names = list(dict.fromkeys(_names(previous.get("teacher")) + names))
            raw = previous["meetings"] + _raw_meetings(row)
            row = previous
        else:
            raw = _raw_meetings(row)
            known[identity] = row
            output.append(row)
        meetings = []
        seen = {}
        for item in raw:
            try:
                weekday = int(item.get("weekday") or item.get("day_num") or 0)
            except (TypeError, ValueError):
                weekday = 0
            value = item.get("periods") or []
            periods = parse_periods(",".join(map(str, value)) if isinstance(value, list) else str(value))
            period_range = periods_to_range(periods) or {}
            start = clock_text(item.get("start_time") or period_range.get("start"))
            end = clock_text(item.get("end_time") or period_range.get("end"))
            weeks = item.get("week_numbers")
            if not isinstance(weeks, list):
                slots = parse_course_time(f"周一 {item.get('weeks') or ''}")
                weeks = slots[0].get("week_numbers") if slots else None
            if isinstance(weeks, list):
                weeks = sorted({int(w) for w in weeks if str(w).isdecimal() and 1 <= int(w) <= 60})
            location = str((item.get("location") if "location" in item else row.get("location")) or "").strip()
            teachers = _names(item.get("teachers") or item.get("teacher_hint") or names)
            key = (weekday, tuple(weeks) if weeks is not None else None, tuple(periods), start, end, location)
            # Never collapse two unknown/unparseable source statements.
            if not weekday or not start or not end:
                key += (str(item.get("raw") or ""),)
            if key in seen:
                seen[key]["teachers"] = list(dict.fromkeys(seen[key]["teachers"] + teachers))
                continue
            item.update(weekday=weekday, week_numbers=weeks, periods=periods, start_time=start,
                        end_time=end, location=location, teachers=teachers,
                        period_label=item.get("period_label") or period_range.get("periods_text", ""))
            item["meeting_id"] = "meeting-" + hashlib.sha256(json.dumps([identity, key], ensure_ascii=False).encode()).hexdigest()[:24]
            meetings.append(item)
            seen[key] = item
        row.update(lesson_id=lesson_id, lesson_code=lesson_code, teacher=",".join(names), meetings=meetings)
    return output


def courses_from_activities(payload: dict, summaries: list[dict]) -> list[dict] | None:
    """Use school print-data facts; invalid structures fail as a whole.

    The school's `startDate`/`endDate` names denote HH:MM clocks, not dates.
    Keep per-activity exact weeks and clock/room association instead of the
    school's display-only union of weeks and maximum end time.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("studentTableVm"), dict):
        return None
    activities = payload["studentTableVm"].get("activities")
    if not isinstance(activities, list):
        return None
    known = {str(row.get("lesson_id")): row for row in summaries if row.get("lesson_id")}
    rows = {}
    for activity in activities:
        if not isinstance(activity, dict):
            return None
        lesson_id, weekday = activity.get("lessonId"), activity.get("weekday")
        units = (activity.get("startUnit"), activity.get("endUnit"))
        weeks = activity.get("weeksArray")
        teachers = activity.get("teachers")
        start, end = clock_text(activity.get("startDate")), clock_text(activity.get("endDate"))
        if (type(lesson_id) is not int or lesson_id <= 0 or type(weekday) is not int or not 1 <= weekday <= 7
                or any(type(unit) is not int for unit in units) or not 1 <= units[0] <= units[1] <= 13
                or not isinstance(weeks, list) or not weeks or any(type(week) is not int or not 1 <= week <= 60 for week in weeks)
                or not start or not end or start >= end
                or not isinstance(teachers, list) or any(not isinstance(teacher, str) for teacher in teachers)
                or not isinstance(activity.get("courseName"), str) or not activity["courseName"].strip()
                or (activity.get("room") is not None and not isinstance(activity["room"], str))
                or (activity.get("customPlace") is not None and not isinstance(activity["customPlace"], str))):
            return None
        key = str(lesson_id)
        if key not in rows:
            summary = known.get(key, {})
            rows[key] = {**deepcopy(known.get(key, {})), "lesson_id": key,
                         "lesson_code": str(activity.get("lessonCode") or summary.get("lesson_code") or ""), "course_code": str(activity.get("courseCode") or summary.get("course_code") or ""),
                         "course_name": activity["courseName"], "teacher": "", "credits": activity.get("credits") if activity.get("credits") is not None else summary.get("credits"),
                         "time": "", "location": "", "meetings": [], "schedule_precision": "structured"}
        row = rows[key]
        row["teacher"] = ",".join(dict.fromkeys(_names(row["teacher"]) + _names(teachers)))
        periods = list(range(units[0], units[1] + 1))
        location = activity.get("customPlace") or activity.get("room") or ""
        week_numbers = sorted(set(weeks))
        day = "周" + "一二三四五六日"[weekday - 1]
        week_text = str(activity.get("weeksStr") or ",".join(map(str, week_numbers)) + "周")
        row["meetings"].append({"weekday": weekday, "day": day, "week_numbers": week_numbers, "weeks": week_text,
                                 "periods": periods, "period_label": periods_to_range(periods)["periods_text"],
                                 "start_time": start, "end_time": end, "location": location,
                                 "teachers": _names(teachers), "raw": f"{day} {week_text} {start}-{end} {location}"})
    # A valid response may contain courses without any confirmed arrangement.
    for key, summary in known.items():
        if key not in rows:
            rows[key] = {**deepcopy(summary), "meetings": [], "time": "", "schedule_json": "[]",
                         "schedule_precision": "structured"}
    result = normalize_courses(list(rows.values()))
    for row in result:
        row["time"] = "; ".join(item["raw"] for item in row["meetings"])
        row["location"] = " / ".join(dict.fromkeys(item["location"] for item in row["meetings"] if item["location"]))
    return result


def project_day(courses: list[dict], target: date, calendar: dict | None = None) -> list[dict]:
    week = week_for_date(target, calendar)
    if week is None:
        return []
    result = []
    for course in normalize_courses(courses):
        for meeting in course["meetings"]:
            weeks = meeting.get("week_numbers")
            if meeting.get("weekday") != target.isoweekday() or (weeks is not None and week not in weeks):
                continue
            result.append({**course, "meetings": [meeting], "location": meeting["location"],
                           "start_time": meeting["start_time"], "end_time": meeting["end_time"],
                           "periods": meeting["period_label"], "weeks": meeting.get("weeks") or "",
                           "time": " ".join(str(v) for v in (meeting.get("day") or "", meeting.get("weeks") or "", meeting["period_label"],
                                                              f"{meeting['start_time']}-{meeting['end_time']}") if v)})
    return sorted(result, key=lambda item: (item["start_time"], item.get("course_name", "")))
