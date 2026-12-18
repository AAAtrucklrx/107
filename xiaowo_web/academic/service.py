"""Principal-bound facade over demo fixtures and existing academic tools."""

from __future__ import annotations

import json
import threading
import time
from datetime import date as Date
from pathlib import Path
from typing import Any

from xiaowo_web.auth.models import Principal
from xiaowo_web.errors import ApiError
from xiaowo_web.settings import DEMO_STUDENT_ID, PROJECT_ROOT

from utils.semester_time import semester_today


DEMO_FIXTURE = PROJECT_ROOT / "fixtures" / "demo" / f"{DEMO_STUDENT_ID}.json"

_BUSINESS_DB_LOCK = threading.Lock()


def _ensure_business_database() -> None:
    """Allow academic prefetch before QA; publish only a complete schema."""
    from config import DATABASE_PATH, SCHEMA_PATH
    from database.db_manager import DatabaseManager
    from services.service_container import ServiceContainer

    with _BUSINESS_DB_LOCK:
        container = ServiceContainer()
        if container._db is not None:
            return
        database = DatabaseManager(DATABASE_PATH)
        try:
            database.init_schema(SCHEMA_PATH)
        except Exception:
            database.close()
            raise
        # Another application initializer may have supplied a database meanwhile.
        # Reuse it rather than replacing its connections or its configured path.
        if container._db is None:
            container._db = database
        else:
            database.close()


class AcademicService:
    def _identity(self, principal: Principal, *, require_program_fields: bool = False) -> dict[str, Any]:
        if not principal.is_authenticated:
            raise ApiError(401, "AUTH_REQUIRED", "个人学业功能需要登录。")
        profile = dict(principal.profile)
        student_id = str(profile.get("id") or principal.principal_id).strip().upper()
        if student_id != principal.principal_id.strip().upper():
            raise ApiError(403, "PROFILE_ID_MISMATCH", "认证身份与学业档案不一致。")
        if require_program_fields and (not profile.get("major") or not profile.get("grade")):
            raise ApiError(409, "PROFILE_INCOMPLETE", "当前认证档案缺少专业或年级，无法加载培养方案。")
        return profile

    @staticmethod
    def _load_demo() -> dict[str, Any]:
        try:
            payload = json.loads(DEMO_FIXTURE.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ApiError(503, "DEMO_FIXTURE_UNAVAILABLE", "演示学业数据暂不可用。") from exc
        user = payload.get("user") or {}
        if not payload.get("synthetic") or str(user.get("id", "")).upper() != DEMO_STUDENT_ID:
            raise ApiError(503, "DEMO_FIXTURE_INVALID", "演示学业数据校验失败。")
        return payload

    def overview(self, principal: Principal) -> dict[str, Any]:
        profile = self._identity(principal)
        if principal.auth_mode == "demo":
            fixture = self._load_demo()
            grades = fixture.get("grades") or []
            acad = fixture.get("academic_overview") or {}
            if acad.get("gpa") is not None:
                # 教务口径优先(与成绩单一致);无则按成绩加权计算
                metrics = {
                    "gpa": float(acad["gpa"]),
                    "completed_credits": float(acad.get("passed_credits") or 0),
                    "current_credits": round(sum(float(row.get("credits") or 0) for row in fixture.get("courses") or []), 1),
                    "grade_count": len(grades),
                }
            else:
                weighted = sum(float(row.get("grade_point") or 0) * float(row.get("credits") or 0) for row in grades)
                total_credits = sum(float(row.get("credits") or 0) for row in grades)
                metrics = {
                    "gpa": round(weighted / total_credits, 2) if total_credits else None,
                    "completed_credits": round(total_credits, 1),
                    "current_credits": round(sum(float(row.get("credits") or 0) for row in fixture.get("courses") or []), 1),
                    "grade_count": len(grades),
                }
            return {
                "grade_contract_version": 2,
                "identity": profile,
                "metrics": metrics,
                "recent_grades": grades[-5:][::-1],
                "grades": grades[::-1],
                "source": self._demo_source(),
                "limitations": ["所有个人数据均为合成演示数据，不代表真实教务记录。"],
            }
        _ensure_business_database()
        return self._cas_overview(principal, profile)

    def courses(self, principal: Principal) -> dict[str, Any]:
        self._identity(principal)
        if principal.auth_mode == "demo":
            fixture = self._load_demo()
            return {
                "grade_contract_version": 2,
                "courses": fixture.get("courses") or [],
                "grades": fixture.get("grades") or [],
                "source": self._demo_source(),
                "limitations": ["演示课程与成绩为合成数据。"],
            }
        _ensure_business_database()
        from tools.course_tools import query_grade, query_schedule

        with self._student_context(principal.principal_id):
            schedule = query_schedule.invoke({"student_id": principal.principal_id})
            grades = query_grade.invoke({"student_id": principal.principal_id})
        return {
            "grade_contract_version": 2,
            "transcript": grades.get("transcript"),
            "courses": schedule.get("courses") or [],
            "grades": grades.get("grades") or [],
            "source": self._tool_source(grades) if grades.get("source") == "unavailable" else self._combined_source(schedule, grades),
            "limitations": [value for value in (schedule.get("message"), grades.get("message")) if value],
        }

    def schedule(self, principal: Principal) -> dict[str, Any]:
        self._identity(principal)
        if principal.auth_mode == "demo":
            fixture = self._load_demo()
            result = self._structured_schedule(fixture.get("courses") or [])
            return {
                **result,
                "source": self._demo_source(),
                "limitations": ["演示课表为合成数据，不用于真实到课判断。"],
            }
        _ensure_business_database()
        from tools.course_tools import query_schedule

        with self._student_context(principal.principal_id):
            result = query_schedule.invoke({"student_id": principal.principal_id})
        structured = self._structured_schedule(
            result.get("courses") or [],
            semester=str(result.get("semester") or ""),
            calendar=result.get("calendar"),
        )
        teach_week = self._official_teach_week(principal)
        structured["teach_week"] = teach_week
        # 官方教学周校准：覆盖本地推算的 current_week（前端课表默认按教学周显示）
        if (teach_week and teach_week.get("isInSemester")
                and (not result.get("semester") or teach_week.get("currentSemester") == result.get("semester"))):
            try:
                week = int(teach_week["weekIndex"])
                if 1 <= week <= structured["total_weeks"]:
                    structured["current_week"] = week
            except (TypeError, ValueError):
                pass
        return {
            **structured,
            "source": self._tool_source(result),
            "limitations": [result["message"]] if result.get("message") else [],
        }

    def _official_teach_week(self, principal: Principal) -> dict[str, Any] | None:
        """教务官方当前教学周（登录用户）；失败/未登录返回 None，不阻塞课表。"""
        if principal.auth_mode != "cas":
            return None
        sid = principal.principal_id
        try:
            from services.service_container import ServiceContainer
            from services.personal_resource_cache import current_cache, connection_generation
            def load():
                with self._student_context(sid):
                    container = ServiceContainer()
                    if not container.has_cas():
                        return None
                    data = container.cas_client.get_current_teach_week()
                if isinstance(data, dict) and data.get("weekIndex") is not None and "error" not in data:
                    return {**data, "source": "jw"}
                return None
            cache = current_cache()
            if cache:
                value = cache.fetch(sid, connection_generation(), "teach_week", "current", load, freshness=1800)
                if value and not value.get("stale"):
                    from datetime import datetime, timezone, timedelta
                    observed = datetime.fromtimestamp(value["fetched_at"], timezone(timedelta(hours=8))).date()
                    if observed == semester_today():
                        return value["data"]
                return None
            return load()
        except Exception as exc:
            from services.personal_resource_cache import CacheInvalidated
            if isinstance(exc, CacheInvalidated):
                raise
            return None
        return None

    @staticmethod
    def _structured_schedule(
        courses: list[dict[str, Any]],
        *,
        semester: str = "",
        calendar: dict | None = None,
    ) -> dict[str, Any]:
        from config import SEMESTER
        from utils.course_periods import parse_periods, periods_to_range
        from utils.schedule_parse import (
            normalize_time_str,
            parse_course_time,
            slot_clock_range,
            teaching_week,
        )

        from utils.schedule_normalize import calendar_context, normalize_courses, week_for_date
        context = calendar_context(calendar)
        semester_code = str(context.get("semester_code") or semester or "")
        if context.get("calendar_source") == "jw" and semester:
            semester_code = semester
        start_text = context["semester_start"]
        total_weeks = context["total_weeks"]
        try:
            semester_start = Date.fromisoformat(start_text)
        except ValueError:
            semester_start = None
        # 「今天」一律取**学期时区**（Asia/Shanghai）而非服务器本机时钟：服务器 TZ=UTC 时，
        # 北京 00:00–08:00 会被算成昨天，而周一 00:00 正是教学周切换点 → 周次落后一周。
        # 见 utils/semester_time.py。
        server_today = semester_today()
        current_week = week_for_date(server_today, context)
        day_names = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}
        structured_courses: list[dict[str, Any]] = []
        unparsed_courses: list[dict[str, Any]] = []

        for course_index, course in enumerate(normalize_courses(courses)):
            base = {
                "lesson_id": str(course.get("lesson_id") or ""),
                "lesson_code": str(course.get("lesson_code") or ""),
                "course_code": str(course.get("course_code") or ""),
                "course_name": str(course.get("course_name") or "未命名课程"),
                "teacher": str(course.get("teacher") or ""),
                "credits": float(course.get("credits") or 0),
                "semester": str(course.get("semester") or semester or semester_code),
                "time": str(course.get("time") or ""),
                "location": str(course.get("location") or ""),
            }
            raw_meetings: list[dict[str, Any]] = []
            if isinstance(course.get("meetings"), list):
                raw_meetings = [dict(item) for item in course["meetings"] if isinstance(item, dict)]
            if not raw_meetings and course.get("schedule_json"):
                try:
                    decoded = json.loads(str(course["schedule_json"]))
                    if isinstance(decoded, list):
                        raw_meetings = [dict(item) for item in decoded if isinstance(item, dict)]
                except (TypeError, ValueError):
                    raw_meetings = []
            if not raw_meetings and base["time"]:
                slots = parse_course_time(normalize_time_str(base["time"].replace("\n", ";")))
                for slot in slots:
                    clock = slot_clock_range(slot)
                    raw_meetings.append({
                        "day": slot.get("day"),
                        "weekday": slot.get("day_num"),
                        "weeks": slot.get("weeks_raw") or "",
                        "week_numbers": slot.get("week_numbers"),
                        "periods": slot.get("periods") or [],
                        "start_time": f"{clock[0] // 60:02d}:{clock[0] % 60:02d}" if clock else "",
                        "end_time": f"{clock[1] // 60:02d}:{clock[1] % 60:02d}" if clock else "",
                        "location": base["location"],
                        "raw": slot.get("raw") or base["time"],
                    })

            meetings: list[dict[str, Any]] = []
            incomplete_raw: list[str] = []
            for meeting_index, raw in enumerate(raw_meetings):
                try:
                    weekday = int(raw.get("weekday") or raw.get("day_num") or 0)
                except (TypeError, ValueError):
                    weekday = 0
                periods_value = raw.get("periods") or []
                periods = (
                    parse_periods(",".join(str(value) for value in periods_value))
                    if isinstance(periods_value, list)
                    else parse_periods(str(periods_value))
                )
                period_range = periods_to_range(periods)
                start_time = str(raw.get("start_time") or (period_range or {}).get("start") or "")
                end_time = str(raw.get("end_time") or (period_range or {}).get("end") or "")
                raw_weeks = raw.get("week_numbers")
                week_numbers: list[int] = []
                if isinstance(raw_weeks, list):
                    for value in raw_weeks:
                        try:
                            week = int(value)
                        except (TypeError, ValueError):
                            continue
                        if 1 <= week <= total_weeks:
                            week_numbers.append(week)
                if not week_numbers and raw.get("weeks"):
                    week_slots = parse_course_time(f"周一 {raw['weeks']}")
                    if week_slots:
                        week_numbers = list(week_slots[0].get("week_numbers") or [])
                week_numbers = sorted(set(week_numbers))
                if weekday not in day_names or not start_time or not end_time or not week_numbers:
                    incomplete_raw.append(str(raw.get("raw") or base["time"] or "排课信息不完整"))
                    continue
                period_label = str(raw.get("period_label") or (period_range or {}).get("periods_text") or "")
                meetings.append({
                    "meeting_id": raw["meeting_id"],
                    "weekday": weekday,
                    "day": day_names[weekday],
                    "week_numbers": week_numbers,
                    "weeks": str(raw.get("weeks") or ""),
                    "periods": periods,
                    "period_label": period_label,
                    "start_time": start_time,
                    "end_time": end_time,
                    "location": str((raw.get("location") if "location" in raw else base["location"]) or ""),
                    "teachers": list(raw.get("teachers") or []),
                    "raw": str(raw.get("raw") or base["time"] or ""),
                })
            if meetings:
                structured_courses.append({**base, "meetings": meetings})
            if not meetings or incomplete_raw:
                unparsed_courses.append({
                    **base,
                    "reason": "排课缺少可确认的星期、周次或起止时间。",
                    "raw_schedule": "；".join(dict.fromkeys(incomplete_raw)) or base["time"],
                })

        return {
            **context,
            "semester": semester or semester_code,
            "semester_code": semester_code,
            "semester_start": start_text,
            "total_weeks": total_weeks,
            "current_week": current_week,
            # 服务端权威「今天」——前端据此判断星期，不必再依赖浏览器时钟
            # （浏览器时区/时钟偏离北京时间会让「今日课程」整列错一天）。
            "server_date": server_today.isoformat(),
            "server_weekday": server_today.isoweekday(),  # 1=周一 … 7=周日
            "courses": structured_courses,
            "unparsed_courses": unparsed_courses,
        }

    def program(self, principal: Principal) -> dict[str, Any]:
        self._identity(principal)
        if principal.auth_mode == "demo":
            return self._program_uncached(principal)
        from services.personal_resource_cache import current_cache, connection_generation
        cache = current_cache()
        if cache:
            value = cache.fetch(principal.principal_id, connection_generation(), "program", "grades-v2-requirements-v1",
                                lambda: self._program_uncached(principal), freshness=86400)
            if value is not None:
                from datetime import datetime, timezone
                result = {**value["data"], "fetched_at": datetime.fromtimestamp(value["fetched_at"], timezone.utc).isoformat().replace("+00:00", "Z")}
                if value.get("stale") or value.get("refresh_failed"):
                    result["source"] = {**(result.get("source") or {}), "stale": True,
                                        "label": "上次成功的培养方案 · 待更新"}
                    result["limitations"] = [*(result.get("limitations") or []),
                                             "本次未能刷新培养方案，显示上次成功结果。"]
                return result
        return self._program_uncached(principal)

    def _program_uncached(self, principal: Principal) -> dict[str, Any]:
        profile = self._identity(principal)
        if principal.auth_mode == "demo":
            from tools.program_tools import plan_credit_summary
            plan = dict(self._load_demo().get("program") or {})
            # The demo export has course rows but no retained school quota fields.
            plan.pop("total_credits", None)
            return {
                "grade_contract_version": 2,
                "program_contract_version": 1,
                "program": {**plan, **plan_credit_summary(plan.get("courses") or [])},
                "progress": None,
                "source": self._demo_source(),
                "banner": "演示数据：合成个人培养方案",
                "limitations": ["该方案仅用于验证页面与身份隔离。"],
            }

        _ensure_business_database()
        from services.service_container import ServiceContainer
        from tools.program_tools import get_my_program, get_program_progress

        personal_tree = None
        with self._student_context(principal.principal_id):
            container = ServiceContainer()
            if container.has_cas():
                try:
                    personal_tree = container.cas_client.get_my_program_tree()
                except Exception:
                    personal_tree = None
            if not personal_tree and (not profile.get("major") or not profile.get("grade")):
                raise ApiError(409, "PROFILE_INCOMPLETE", "当前认证档案缺少专业或年级，无法加载培养方案。")
            arguments = {
                "major": str(profile.get("major") or ""),
                "grade": str(profile.get("grade") or ""),
                "personal_tree": personal_tree,
            }
            program = get_my_program.invoke(arguments)
            from services.grade_sheet import eligible_passed_rows
            grade_rows = eligible_passed_rows(self.courses(principal).get("grades") or [])
            progress = get_program_progress.invoke({
                **arguments,
                "taken_courses": [str(row.get("course_name") or "") for row in grade_rows],
                "taken_credits": [float(row.get("credits") or 0) for row in grade_rows],
            })
        source = str(program.get("source") or "unavailable")
        banner = None
        limitations: list[str] = []
        if source == "generic":
            banner = "专业通用参考，不是个人培养方案"
            limitations.append("个人培养方案暂不可用，当前按已验证专业和年级显示通用方案。")
        elif source == "unavailable":
            limitations.append("暂未找到与当前已验证专业和年级匹配的培养方案。")
        return {
            "grade_contract_version": 2,
            "program_contract_version": 1,
            "program": program,
            "progress": progress,
            "source": {
                "kind": source,
                "label": "个人培养方案" if source == "personal" else (banner or "暂无方案"),
                "demo": False,
            },
            "banner": banner,
            "limitations": limitations,
        }

    def _cas_overview(self, principal: Principal, profile: dict[str, Any]) -> dict[str, Any]:
        from tools.course_tools import query_grade, query_schedule

        with self._student_context(principal.principal_id):
            grades = query_grade.invoke({"student_id": principal.principal_id})
            schedule = query_schedule.invoke({"student_id": principal.principal_id})
        grade_rows = grades.get("grades") or []
        summary = grades.get("overview") or {}
        return {
            "grade_contract_version": 2,
            "transcript": grades.get("transcript"),
            "identity": profile,
            "metrics": {
                **{key: summary.get(key) for key in ("gpa", "completed_credits", "total_credits",
                                                    "failed_credits", "weighted_score", "arithmetic_score")},
                "current_credits": round(sum(float(row.get("credits") or 0) for row in schedule.get("courses") or []), 1),
                "grade_count": len(grade_rows),
            },
            "recent_grades": grade_rows[-5:][::-1],
            "grades": grade_rows[::-1],
            "source": self._tool_source(grades) if grades.get("source") == "unavailable" else self._combined_source(grades, schedule),
            "limitations": [
                value for value in (grades.get("message"), schedule.get("message")) if value
            ],
        }

    @staticmethod
    def _student_context(student_id: str):
        from contextlib import contextmanager
        from services.session_ctx import reset_student, set_student

        @contextmanager
        def context():
            token = set_student(student_id)
            try:
                yield
            finally:
                reset_student(token)

        return context()

    @staticmethod
    def _demo_source() -> dict[str, Any]:
        return {"kind": "demo_fixture", "label": "合成演示数据", "demo": True, "stale": False}

    @staticmethod
    def _tool_source(result: dict[str, Any]) -> dict[str, Any]:
        kind = str(result.get("source") or "unavailable")
        labels = {
            "real": "教务实时数据",
            "fallback": "本地缓存",
            "locked": "暂无数据",
            # 2026-09-18：本地课表来源拆细，避免"旧学期缓存"和"当前学期缓存"都显示成同一个灰标
            "course_cache": "本地当前学期课表",
            "personal_cache": "服务器加密缓存",
            "demo_fixture": "合成演示数据",
            "stale_cache": "无当前学期课表",
        }
        return {
            "kind": kind,
            "label": labels.get(kind, kind),
            "demo": kind == "demo_fixture",
            "stale": bool(result.get("stale")) or kind in {"fallback", "stale_cache"},
            **{key: result[key] for key in ("fetched_at", "expires_at") if key in result},
        }

    def _combined_source(self, *results: dict[str, Any]) -> dict[str, Any]:
        stamps = [result["fetched_at"] for result in results if result.get("fetched_at")]
        metadata = {"fetched_at": min(stamps)} if stamps else {}
        kinds = {str(result.get("source") or "unavailable") for result in results}
        if "real" in kinds:
            return {"kind": "mixed" if len(kinds) > 1 else "real", "label": "实时数据与服务器加密缓存" if len(kinds) > 1 else "教务实时数据", "demo": False, "stale": "fallback" in kinds, **metadata}
        return {"kind": "personal_cache" if kinds <= {"course_cache", "personal_cache"} else "fallback", "label": "服务器加密缓存", "demo": False, "stale": "fallback" in kinds or "stale_cache" in kinds, **metadata}
