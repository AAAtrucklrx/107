"""Read the school's formal transcript without reconstructing its grading policy.

Only the minimal display DTO is cached. Transcript type and semester selection
are part of the encrypted resource key; old flattened grade caches are ignored.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math
import re
from typing import Any

VERSION = 2
RESOURCE = "grade_sheet_v2"
SETTINGS_RESOURCE = "grade_sheet_settings_v2"


class GradeSheetError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def eligible_passed_rows(rows: list[dict]) -> list[dict]:
    """Only school-confirmed visible passes count towards completed coursework."""
    return [row for row in rows if row.get("passed") is True and row.get("can_see") is not False]


def _authorized(client, owner: str) -> bool:
    if (client is None or not client.is_logged_in
            or not owner or str(client.student_id or "") != owner):
        return False
    guard = getattr(getattr(client, "session", None), "_xiaowo_access_guard", None)
    if guard is not None:
        try:
            guard()
        except Exception:
            return False
    return True


def _identifier(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and int(value) > 0:
        return int(value)
    return None


def _settings(client) -> dict:
    semesters = client.get_grade_semesters()
    types = client.get_grade_sheet_types()
    if not isinstance(semesters, list) or not isinstance(types, list) or not types:
        raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "暂时无法读取教务成绩单设置，请稍后刷新。")
    first = types[0]
    type_id = _identifier(first.get("id")) if isinstance(first, dict) else None
    if type_id is None:
        raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "教务未返回有效的默认成绩单类型。")
    return {"grade_contract_version": VERSION,
            "transcript": {"id": type_id, "name": str(first.get("nameZh") or "教务成绩单")},
            "semesters": normalize_semesters(semesters)}


def normalize_semesters(semesters: list[dict]) -> list[dict]:
    normalized = []
    for item in semesters:
        sid = _identifier(item.get("id")) if isinstance(item, dict) else None
        if sid is None:
            raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "教务成绩学期列表格式异常。")
        normalized.append({"id": sid, "name": str(item.get("nameZh") or sid),
                           "school_year": str(item.get("schoolYear") or "")})
    return normalized


def match_semester(rows: list[dict], semester: str) -> dict | None:
    """Resolve a single official semester by label, ID or academic term code."""
    text = str(semester).strip()
    matched = [row for row in rows if text in {str(row["id"]), row["name"]}]
    academic = re.fullmatch(r"(\d{4})-(\d{4})-([123])", text)
    if not matched and academic and int(academic[2]) == int(academic[1]) + 1:
        season = {"1": "秋", "2": "春", "3": "夏"}[academic[3]]
        year = academic[1] if season == "秋" else academic[2]
        name = f"{year}年{season}季学期"
        matched = [row for row in rows if row["name"] == name]
    return matched[0] if len({row["id"] for row in matched}) == 1 else None


def _selection(settings: dict, semester: str | None) -> list[int]:
    rows = settings["semesters"]
    if not semester or semester in {"全部", "全部学期", "所有学期"}:
        return sorted({row["id"] for row in rows})
    match = match_semester(rows, semester)
    if match is None:
        raise GradeSheetError("GRADE_SEMESTER_UNKNOWN", "无法确认所选成绩学期，请使用教务学期名称或编号。")
    return [match["id"]]


def _key(settings: dict, ids: list[int]) -> str:
    return f"type:{settings['transcript']['id']}|sem:{','.join(map(str, sorted(ids)))}"


def _normalize(payload: Any, settings: dict, ids: list[int]) -> dict:
    if (not isinstance(payload, dict) or "error" in payload
            or not isinstance(payload.get("semesters"), list)):
        raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "教务成绩单暂不可用，请稍后刷新。")
    raw_summary = payload.get("overview")
    raw_summary = raw_summary if isinstance(raw_summary, dict) else {}
    overview = {key: number(raw_summary.get(raw)) for key, raw in {
        "gpa": "gpa", "completed_credits": "passedCredits", "failed_credits": "notPassedCredits",
        "weighted_score": "weightedScore", "arithmetic_score": "arithmeticScore",
    }.items()}
    passed, failed = overview["completed_credits"], overview["failed_credits"]
    # The official page defines total credits with this exact sum, not row credits.
    overview["total_credits"] = passed + failed if passed is not None and failed is not None else None
    names = {row["id"]: row["name"] for row in settings["semesters"]}
    grades = []
    for term in payload["semesters"]:
        sid = _identifier(term.get("id")) if isinstance(term, dict) else None
        if sid not in ids or not isinstance(term.get("scores"), list):
            raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "教务成绩单学期或明细格式异常。")
        for row in term["scores"]:
            if not isinstance(row, dict):
                raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "教务成绩明细格式异常。")
            can_see = row.get("canSee") if type(row.get("canSee")) is bool else None
            display = row.get("scoreCh") if "scoreCh" in row else row.get("score")
            display = display if isinstance(display, (str, int, float)) and not isinstance(display, bool) else None
            if isinstance(display, str) and not display.strip():
                display = None
            if isinstance(display, float) and not math.isfinite(display):
                display = None
            grades.append({
                "semester_id": sid, "semester": names[sid],
                "train_type_id": settings["transcript"]["id"],
                "course_name": str(row.get("courseNameCh") or ""),
                "course_code": str(row.get("courseCode") or ""),
                "lesson_code": str(row.get("lessonCode") or ""),
                "credits": number(row.get("credits")),
                "score": None if can_see is False else number(row.get("score")),
                "score_display": None if can_see is False else display,
                "score_text": None if can_see is False else (display if isinstance(display, str) else None),
                "grade_point": None if can_see is False else number(row.get("gp")),
                "can_see": can_see,
                "passed": row.get("passed") if type(row.get("passed")) is bool else None,
            })
    return {"grade_contract_version": VERSION, "transcript": settings["transcript"],
            "semester_ids": ids, "overview": overview, "grades": grades}


def _decorate(value: dict, source: str, *, settings_stale: bool = False) -> dict:
    stale = bool(value.get("stale") or settings_stale)
    result = {**value["data"], "source": "fallback" if stale else source, "stale": stale}
    for key in ("fetched_at", "expires_at"):
        if key in value:
            result[key] = datetime.fromtimestamp(value[key], timezone.utc).isoformat().replace("+00:00", "Z")
    if stale:
        result["message"] = ("教务成绩单设置暂未更新，按上次确认的成绩单类型显示。" if settings_stale else
                             "教务暂时未更新，显示上次成功读取的正式成绩单。")
    return result


def get_grade_sheet(client, semester: str | None = None, *, use_cache: bool = True) -> dict:
    from services.personal_resource_cache import current_cache, connection_generation
    cache = current_cache() if use_cache else None
    owner = str(client.student_id or "")
    if not _authorized(client, owner):
        raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "无法确认当前成绩单所属账号。")
    connection = connection_generation(client)
    setting_value = None
    if cache:
        setting_value = cache.fetch(owner, connection, SETTINGS_RESOURCE, "default",
                                    lambda: _settings(client), freshness=1800)
        settings = setting_value["data"] if setting_value else None
    else:
        settings = _settings(client)
    if not settings or settings.get("grade_contract_version") != VERSION:
        raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "教务成绩单设置暂不可用。")
    ids = _selection(settings, semester)
    loaded = False

    def load():
        nonlocal loaded
        loaded = True
        payload = client.get_grades(ids, train_type_id=settings["transcript"]["id"])
        return _normalize(payload, settings, ids)

    if not cache:
        result = {**load(), "source": "real"}
        if not _authorized(client, owner):
            raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "当前教务会话已失效。")
        return result
    value = cache.fetch(owner, connection, RESOURCE, _key(settings, ids), load, freshness=86400)
    if not value or value["data"].get("grade_contract_version") != VERSION:
        raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "教务成绩单暂不可用。")
    if not _authorized(client, owner):
        raise GradeSheetError("GRADE_SHEET_UNAVAILABLE", "当前教务会话已失效。")
    return _decorate(value, "real" if loaded else "personal_cache",
                     settings_stale=bool(setting_value and setting_value.get("stale")))


def read_cached_sheet(owner: str, semester: str | None = None, *, client=None) -> dict | None:
    """Read only a versioned formal transcript; never fall back to old row lists."""
    from services.personal_resource_cache import current_cache, connection_generation
    from services.jw_session import current_client
    client = client if client is not None else current_client()
    if not _authorized(client, owner):
        return None
    cache = current_cache()
    if cache is None:
        return None
    connection = connection_generation(client)
    value = cache.get(owner, connection, SETTINGS_RESOURCE, "default", freshness=1800)
    settings = value["data"] if value else None
    settings_stale = bool(value and value.get("stale"))
    if not isinstance(settings, dict) or settings.get("grade_contract_version") != VERSION:
        return None
    try:
        ids = _selection(settings, semester)
    except GradeSheetError:
        return None
    value = cache.get(owner, connection, RESOURCE, _key(settings, ids), freshness=86400)
    if not value or value["data"].get("grade_contract_version") != VERSION:
        return None
    if not _authorized(client, owner):
        return None
    return _decorate(value, "personal_cache", settings_stale=settings_stale)


def read_cached_rows(owner: str) -> list[dict]:
    sheet = read_cached_sheet(owner)
    return [dict(row) for row in sheet["grades"]] if sheet else []
