"""
小蜗 — Catalog API 客户端
封装 catalog.ustc.edu.cn 的教学查询 API；校外访问遵循学校 SSO 认证。
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Callable
from datetime import date
import json
from pathlib import Path

import requests

from utils.logger import get_logger
from utils.semester_time import semester_today
from services.catalog_session import APPLICATION_USER_AGENT, CatalogAuthError

log = get_logger("xiaowo.api.catalog")
CLASSROOM_SOURCE_URL = "https://catalog.ustc.edu.cn/query/classroom"

# ── 教学楼代码映射 ──────────────────────────────────

BUILDING_CODE_MAP: dict[int, str] = {
    1: "第一教学楼",
    2: "第二教学楼",
    3: "第三教学楼",
    5: "第五教学楼",
    8: "中校区综合体育馆",
    9: "中校区艺术教学中心",
    11: "高新校区图书教育中心A楼",
    12: "高新校区图书教育中心B楼",
    13: "高新校区图书教育中心C楼",
    14: "高新校区师生活动中心",
    15: "高新校区2号学科楼",
    16: "高新校区3号学科楼",
    22: "高新校区信智楼",
    41: "太湖路园区教学楼A楼",
    42: "太湖路园区教学楼B楼",
    43: "太湖路园区教学楼C楼（报告厅）",
}

# 常用简称映射（用户输入 → buildingCode）
BUILDING_ALIAS: dict[str, int] = {
    "一教": 1, "第一教学楼": 1, "1教": 1,
    "二教": 2, "第二教学楼": 2, "2教": 2,
    "三教": 3, "第三教学楼": 3, "3教": 3,
    "五教": 5, "第五教学楼": 5, "5教": 5,
    "高新A": 11, "高新A楼": 11, "图教A": 11, "GT-A": 11,
    "高新B": 12, "高新B楼": 12, "图教B": 12, "GT-B": 12,
    "高新C": 13, "高新C楼": 13, "图教C": 13, "GT-C": 13,
    "高新活动中心": 14, "高新师生活动中心": 14,
    "高新2号学科楼": 15, "2号学科楼": 15,
    "高新3号学科楼": 16, "3号学科楼": 16,
    "信智楼": 22,
    "太湖路A": 41, "太湖路B": 42, "太湖路C": 43,
    "太湖路校区教学楼1": 41, "太湖路校区教学楼2": 42, "太湖路校区教学楼3": 43,
}

_CAMPUS_BUILDINGS = {
    name: codes
    for names, codes in (
        (("东区", "东校区"), (1, 2, 5)),
        (("西区", "西校区"), (3,)),
        (("中区", "中校区"), (9, 8)),
        (("高新", "高新校区", "高新区"), (11, 12, 13, 22, 15, 16, 14)),
        (("太湖路", "太湖路园区", "太湖路校区"), (41, 42, 43)),
    )
    for name in names
}


def normalize_classroom_name(name: str) -> str:
    return re.sub(r"[\s\-‐‑‒–—−]+", "", unicodedata.normalize("NFKC", name)).casefold()


_BUILDING_NAMES = {
    normalize_classroom_name(name): code
    for name, code in {**BUILDING_ALIAS, **{name: code for code, name in BUILDING_CODE_MAP.items()}}.items()
}


def resolve_building(name: str, *, exact: bool = False) -> int | None:
    """
    将用户输入的教学楼名称转换为 buildingCode。
    支持 "三教"、"第三教学楼"、"3"、3 等多种输入。
    """
    # 直接数字，未知编号也不能当作有效教学楼。
    if type(name) is int:
        return name if name in BUILDING_CODE_MAP else None
    if not isinstance(name, str):
        return None
    raw = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name)).lstrip("0")
    if raw.isdecimal():
        code = int(raw) if len(raw) <= 2 else None
        if code in BUILDING_CODE_MAP:
            return code
    name = normalize_classroom_name(name)
    if exact or name in _BUILDING_NAMES:
        return _BUILDING_NAMES.get(name)
    # Official names and aliases share normalization. Ambiguous multiple
    # buildings require a choice rather than silently taking the first alias.
    matches = {code for alias, code in _BUILDING_NAMES.items() if alias in name}
    return next(iter(matches)) if len(matches) == 1 else None


def resolve_campus_buildings(name: str) -> list[int]:
    """Return the official directory's buildings for a named campus."""
    return list(_CAMPUS_BUILDINGS.get(normalize_classroom_name(name), ()))


class ClassroomTargetError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def resolve_room_target(text: str, inventory: dict,
                        building_codes: list[int] | None = None) -> tuple[int, str] | None:
    """Match a complete room identifier, optionally prefixed by its building."""
    target = normalize_classroom_name(text).removesuffix("教室")
    direct, prefixed, mismatched = set(), set(), set()
    for item in inventory["rooms"]:
        name = item.get("cn")
        raw_code = str(item.get("buildingCode"))
        if not isinstance(name, str) or not name.strip() or not raw_code.isdecimal():
            continue
        code = int(raw_code)
        if code not in BUILDING_CODE_MAP:
            continue
        for key in ("cn", "code"):
            value = item.get(key)
            if not isinstance(value, str):
                continue
            identifier = normalize_classroom_name(value)
            if not identifier or not target.endswith(identifier):
                continue
            match = (code, name.strip())
            if target == identifier:
                direct.add(match)
                continue
            prefix = target[:-len(identifier)]
            if prefix not in _BUILDING_NAMES:
                continue
            if _BUILDING_NAMES[prefix] == code:
                prefixed.add(match)
            else:
                mismatched.add(match)
    candidates = direct or prefixed or mismatched
    if not candidates:
        return None
    matches = sorted(match for match in (direct or prefixed) if not building_codes or match[0] in building_codes)
    if not matches:
        locations = "、".join(dict.fromkeys(building_short_name(code) + name for code, name in sorted(candidates)))
        raise ClassroomTargetError("ROOM_BUILDING_MISMATCH", f"官方目录将该教室列为{locations}，与指定的教学楼或校区不一致。")
    if len(matches) > 1:
        locations = "、".join(building_short_name(code) + name for code, name in matches)
        raise ClassroomTargetError("AMBIGUOUS_ROOM", f"目录中有重名教室（{locations}），请指明教学楼。")
    return matches[0]


def building_name(code: int) -> str:
    """buildingCode → 中文名称"""
    return BUILDING_CODE_MAP.get(code, f"教学楼{code}")


def building_short_name(code: int) -> str:
    """buildingCode → 简称"""
    short = {1: "一教", 2: "二教", 3: "三教", 5: "五教",
             11: "高新A", 12: "高新B", 13: "高新C", 22: "信智楼"}
    return short.get(code, building_name(code))


# ── CatalogAPI 客户端 ───────────────────────────────

class CatalogAPI:
    """
    catalog.ustc.edu.cn 公开 API 封装。

    特性：
    - 5 分钟内存缓存（避免重复请求）
    - 网络错误返回 {"error": "..."} 不抛异常
    - 自动日志记录
    """

    BASE_URL = "https://catalog.ustc.edu.cn"
    TIMEOUT = 15  # 秒
    CACHE_TTL = 300  # 5 分钟

    def __init__(self, session: requests.Session = None, *, authorize: Callable[[], None] | None = None) -> None:
        """
        Args:
            session: 可选的外部已认证 session（来自 CASClient）。
                     不提供则创建独立匿名 session。
            authorize: 仅当前已验证用户的正常学校 SSO；匿名实例不提供。
        """
        self._session = session or requests.Session()
        # Per-request headers: never change the JW session's shared defaults.
        self._headers = {"User-Agent": APPLICATION_USER_AGENT, "Accept": "application/json"}
        self._authorize = authorize
        self._cache: dict[str, tuple[float, object]] = {}
        self._external_session = session is not None

    def set_session(self, session: requests.Session) -> None:
        """设置外部已认证的 session（CAS 登录后调用）"""
        self._session = session
        self._external_session = True
        self._authorize = None
        self._cache.clear()
        log.debug("CatalogAPI 已切换到外部认证 session")

    def _check_access(self) -> None:
        guard = getattr(self._session, "_xiaowo_access_guard", None)
        if guard is not None:
            guard()

    @staticmethod
    def _login_required() -> dict:
        return {"code": "CATALOG_AUTH_REQUIRED", "error": "学校课程目录的校外访问需要学校登录，请先登录学校账号。"}

    def _request_json(self, method: str, path: str, payload: dict | None) -> dict | list:
        # Check before cache lookup, including retained clients after logout.
        self._check_access()
        cache_key = f"{method}:{path}:{payload}"
        now = time.time()

        # 检查缓存
        if cache_key in self._cache:
            cached_time, cached_data = self._cache[cache_key]
            if now - cached_time < self.CACHE_TTL:
                log.debug(f"缓存命中: {path}")
                return cached_data

        url = f"{self.BASE_URL}{path}"
        try:
            kwargs = {"params": payload} if method == "GET" else {"json": payload}
            def request():
                return self._session.request(method, url, headers=self._headers,
                                             timeout=self.TIMEOUT, allow_redirects=False, **kwargs)
            resp = request()
            if resp.status_code == 401:
                if self._authorize is None:
                    return self._login_required()
                self._authorize()
                resp = request()  # One retry of the same read-only query, never a loop.
            if resp.status_code == 401:
                return self._login_required()
            if resp.status_code != 200:
                return {"code": "CATALOG_UNAVAILABLE", "error": f"学校课程目录暂不可用（HTTP {resp.status_code}）。"}
            data = resp.json()
            if not isinstance(data, (dict, list)):
                return {"code": "CATALOG_INVALID_RESPONSE", "error": "学校课程目录返回的数据格式异常。"}
            self._check_access()
            if not (isinstance(data, dict) and "error" in data):
                self._cache[cache_key] = (now, data)
            return data
        except CatalogAuthError as exc:
            return {"code": exc.code, "error": exc.message}
        except requests.exceptions.Timeout:
            return {"code": "CATALOG_UNAVAILABLE", "error": f"学校课程目录请求超时 ({self.TIMEOUT}s)。"}
        except requests.RequestException:
            return {"code": "CATALOG_UNAVAILABLE", "error": "学校课程目录网络连接失败。"}
        except ValueError:
            return {"code": "CATALOG_INVALID_RESPONSE", "error": "学校课程目录返回的数据格式异常。"}

    def _get(self, path: str, params: dict = None) -> dict | list:
        return self._request_json("GET", path, params)

    def _post(self, path: str, json_data: dict = None) -> dict | list:
        """Catalog 的只读课程详情 POST 查询。"""
        return self._request_json("POST", path, json_data)

    # ── 公开 API 方法 ─────────────────────────────

    def get_classrooms(self) -> dict:
        """Public room directory bundled from the official classroom page.

        Timetable rows are occupancy, not a room inventory. The official SPA
        independently lists enabled rooms; keep its source/version with the
        snapshot so an empty day does not make real rooms disappear.
        """
        path = Path(__file__).resolve().parents[1] / "config" / "catalog_classrooms.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("rooms"), list):
                raise ValueError("Invalid directory")
            return data
        except (OSError, ValueError):
            return {"code": "CLASSROOM_INVENTORY_UNAVAILABLE", "error": "暂时无法读取官方教室目录。"}

    def get_timetable(self, date_str: str) -> dict:
        """
        获取某天全校教室占用。

        Args:
            date_str: 日期字符串，格式 "YYYY-MM-DD" 或 "YYYYMMDD"

        Returns:
            {timetable: {period: [{buildingCode, classroomName, courseName, teachers, start, end}]}}
            或 {"error": "..."}
        """
        # 规范化日期格式
        date_str = date_str.replace("-", "")
        if len(date_str) == 8:
            date_str = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}"

        return self._get(f"/api/teach/timetable-public-all/{date_str}")

    def get_semesters(self) -> list[dict]:
        """
        获取学期列表。

        Returns:
            [{"id": 461, "name": "2026-2027学年第一学期", "start": "2026-09-01", ...}, ...]
            按 start 降序排列
        """
        result = self._get("/api/teach/semester/list")
        if isinstance(result, dict) and "error" in result:
            return [result]
        return result if isinstance(result, list) else []

    def get_exams(self, semester_id: int) -> list[dict]:
        """
        获取专业课考试安排。

        Args:
            semester_id: 学期 ID（如 461）

        Returns:
            考试列表
        """
        result = self._get(f"/api/teach/exam/list/{semester_id}")
        if isinstance(result, dict) and "error" in result:
            return [result]
        return result if isinstance(result, list) else []

    def get_general_exams(self, semester_id: int) -> list[dict]:
        """
        获取通修课考试安排（马原、英语等全校课）。

        Args:
            semester_id: 学期 ID

        Returns:
            考试列表
        """
        result = self._get(f"/api/teach/general-exam/list/{semester_id}")
        if isinstance(result, dict) and "error" in result:
            return [result]
        return result if isinstance(result, list) else []

    def search_courses(self, keyword: str) -> list[dict]:
        """
        课程搜索。

        Args:
            keyword: 搜索关键词

        Returns:
            [{"id": ..., "name": {"cn": "...", "en": "..."}, "dept": "...", ...}, ...]
        """
        result = self._get("/api/teach/course/search", params={"keyword": keyword})
        if isinstance(result, dict) and "error" in result:
            return [result]
        return result if isinstance(result, list) else []

    def get_lessons(self, semester_id: int) -> list[dict]:
        """
        获取某学期全部开课信息。

        Args:
            semester_id: 学期 ID

        Returns:
            开课列表
        """
        result = self._get(f"/api/teach/lesson/list-for-teach/{semester_id}")
        if isinstance(result, dict) and "error" in result:
            return [result]
        return result if isinstance(result, list) else []

    def get_lesson_infos(self, codes: list[str], semester: int) -> dict:
        """
        批量查询课程详情。

        Args:
            codes: 课程代码列表
            semester: 学期 ID

        Returns:
            课程详情
        """
        return self._post("/api/teach/lesson/infos", json_data={
            "codes": codes,
            "semester": semester,
        })

    # ── 工具方法 ──────────────────────────────────

    def get_current_semester(self) -> dict | None:
        """
        获取当前学期信息（基于当前日期推断）。

        Returns:
            当前学期 dict 或 None
        """
        semesters = self.get_semesters()
        if not semesters or (isinstance(semesters[0], dict) and "error" in semesters[0]):
            return None

        today = semester_today().isoformat()
        # ⚠️ catalog API 返回的学期列表是**按时间升序**的（第 1 条是 2002 年夏季学期）。
        # 旧实现取「第一个 start <= today」→ 永远命中 2002 年夏季学期，于是
        # query_schedule/query_exam/query_course_selection 的教务分支全查错学期
        # （2026-09-18 实测：id=1 / 2002年夏季学期，正确值是 id=461 / 2026年秋季学期）。
        items = [
            sem for sem in semesters
            if isinstance(sem, dict) and "error" not in sem and str(sem.get("start") or "")
        ]
        if not items:
            return semesters[0] if semesters else None
        started = [sem for sem in items if str(sem["start"]) <= today]
        if not started:
            # 今天早于所有学期（新库/跨年）→ 返回最早的那个，语义是"即将开始"
            return min(items, key=lambda sem: str(sem["start"]))
        # 教务可能显式标注当前学期（isLast）；否则取已开始学期里 start 最大的那个
        marked = [sem for sem in started if sem.get("isLast")]
        return marked[0] if marked else max(started, key=lambda sem: str(sem["start"]))

    def clear_cache(self) -> None:
        """清除缓存"""
        self._cache.clear()
        log.debug("CatalogAPI 缓存已清除")
