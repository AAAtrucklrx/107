"""
小蜗 — 培养方案工具
数据源: data/course_data.db（programs / program_courses 表，见 database/schema_course.sql）

供培养方案三合一页面（我的方案 / 学期规划 / 进度概览）与 QA 流程调用：
- get_my_program       → 按专业定位方案，返回模块分组的课程清单
- get_program_progress → 已修/必修学分明细 + 必修缺口清单
- plan_semester        → 按方案 term（"2秋"）排出第 N 学年该修课程

登录态个人方案适配：传入 personal_tree（jw root-module-json 模块树）时优先用
个人方案，解析为与全量库相同的 courses 结构后走同一套逻辑；未传入用全量库。
解析函数 _parse_tree 放本文件内。
"""

from __future__ import annotations

import re
import math
import sqlite3
from pathlib import Path
from typing import Optional

from langchain_core.tools import tool

from tools import _program_resolve as _pr
from utils import course_name as _norm

PROJECT_ROOT = Path(__file__).resolve().parents[1]
COURSE_DB = PROJECT_ROOT / "data" / "course_data.db"


def _cdb() -> sqlite3.Connection:
    """每次新建连接（本地 sqlite 开销小, 避免缓存坏连接）。"""
    conn = sqlite3.connect(str(COURSE_DB), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _norm_course_name(name: str) -> str:
    """归一化课程名（共享实现 utils/course_name）：去括号/引号/空白并 ASCII 大写，
    用于已修课程与方案课程名的模糊比对。"""
    return _norm.norm_course_name(name)


def _norm_taken_set(names: list[str]) -> set[str]:
    """已修课程名归一化集合；兼容 (L) 班型后缀（成绩 '计算机程序设计(L)' 视同已修同名课）。"""
    s: set[str] = set()
    for n in (names or []):
        k = _norm_course_name(n)
        s.add(k)
        if k.endswith("L") and len(k) > 1:
            s.add(k[:-1])
    return s


def _parse_grade_key(grade: str) -> int:
    """年级 → 可排序整数（"2024级"→2024，"大二"→无法解析返回 0）。"""
    return _pr.parse_grade_key(grade)


def _resolve_program(conn: sqlite3.Connection, major: str, grade: str = None) -> dict | None:
    """全量库定位方案（共享实现 tools/_program_resolve，与选课推荐口径一致）。

    Returns:
        {"id", "name", "college", "grade"} 或 None
    """
    return _pr.resolve_program(conn, major, grade)


# ── 全量库 courses 结构（与 program_courses 行一致） ─────────────────

def _load_full_program_courses(conn: sqlite3.Connection, program_id: int) -> list[dict]:
    """读取全量库方案课程行 → 统一 courses 结构。"""
    out = []
    for r in conn.execute(
        "SELECT code, name, required, credit, category, term FROM program_courses "
        "WHERE program_id=? ORDER BY id",
        (program_id,),
    ):
        out.append(_make_course(r["code"], r["name"], r["required"], r["credit"],
                                r["category"], r["term"], course_id=None))
    return out


def program_course_nature(value) -> str:
    """教务返回布尔值或其字符串形式，方案库保存中文枚举。"""
    flag = str(value).strip().lower()
    if flag in {"true", "必修"}:
        return "必修"
    if flag in {"false", "选修"}:
        return "选修"
    return "待核实"


def _make_course(code, name, required, credit, category, term, course_id=None) -> dict:
    """构造统一 courses 条目（全量库与个人树共用同一结构）。"""
    return {
        "code": code or "",
        "name": name or "",
        "required": program_course_nature(required),
        "credit": _to_float(credit),
        "category": category or "",
        "term": term or "",
        "_course_id": course_id,
    }


def _to_float(v) -> float | None:
    """credit 宽容转 float（库内为字符串/数字），失败返 None。"""
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _public_plan_course(c: dict) -> dict:
    """统一 courses 条目 → 对外展示字段（剔除内部 _course_id）。"""
    return {"code": c["code"], "name": c["name"], "required": c["required"],
            "credit": c["credit"], "term": c["term"], "category": c["category"]}


# ── 个人方案模块树解析（jw root-module-json） ───────────────────────
#
# 结构与全量库 root-module-json 一致：节点含 type.nameZh / planCourses[].course /
# readableTerms / compulsory；subModules 递归嵌套。这里把树扁平化为与全量库
# 相同的 courses 结构（code/name/required/credit/category/term）。

def _parse_tree(tree: dict | list) -> list[dict]:
    """解析个人方案模块树 → 统一 courses 结构 list[dict]。

    兼容 dict（含 subModules 字段）与 list（子模块列表）两种形态及浅层容错。
    """
    courses: list[dict] = []
    _walk_tree(tree, courses)
    return courses


def _walk_tree(node, courses: list[dict], parent_category: str = "") -> None:
    """递归遍历模块树节点，planCourses[].course 收集为课程行。

    jw 个人方案树实测结构（2026-08-13）：节点用 children 递归、模块名在
    type.nameZh、学分在 course.credits、学期在 planCourses.readableTerms(list)。
    这里兼容 children/subModules 两种子节点字段名。
    """
    if isinstance(node, dict):
        t = node.get("type") or {}
        name = (t.get("nameZh") if isinstance(t, dict) else None) \
            or node.get("nameZh") or node.get("name") or ""
        category = _join_category(parent_category, name)
        for pc in node.get("planCourses") or []:
            if not isinstance(pc, dict):
                continue
            c = pc.get("course") or pc
            if not isinstance(c, dict):
                continue
            terms = pc.get("readableTerms") or []
            if isinstance(terms, list):
                terms = ",".join(str(x).strip() for x in terms if str(x).strip())
            courses.append(_make_course(
                c.get("code", ""),
                c.get("nameZh") or c.get("name", ""),
                pc.get("compulsory") if pc.get("compulsory") is not None else c.get("required"),
                c.get("credits") if c.get("credits") is not None else c.get("credit"),
                category,
                terms or c.get("term", ""),
                course_id=None,
            ))
        kids = node.get("children") or node.get("subModules") or []
        for sub in kids:
            _walk_tree(sub, courses, category)
    elif isinstance(node, list):
        for item in node:
            _walk_tree(item, courses, parent_category)


def school_credit_requirement(node: dict) -> float | None:
    """Only an explicit school requirement can be labelled as required credits."""
    info = node.get("requireInfo")
    value = info.get("requiredCredits", node.get("requiredCredits")) if isinstance(info, dict) else node.get("requiredCredits")
    number = _to_float(value) if not isinstance(value, bool) else None
    return number if number is not None and math.isfinite(number) and number >= 0 else None


def _plan_parts(tree):
    """区分整份方案与单模块或模块列表。根上直属课程单列，不吞并子模块。"""
    modules = (tree.get("children") or tree.get("subModules")) if isinstance(tree, dict) else None
    if not isinstance(modules, list) or not modules:
        return tree, None
    if tree.get("planCourses"):
        modules = [{"planCourses": tree["planCourses"]}, *modules]
    return modules, school_credit_requirement(tree)


def plan_credit_summary(courses: list[dict], tree=None) -> dict:
    modules, graduation = _plan_parts(tree)
    requirements = _module_requirements(modules)
    grouped = {name: [] for name, quota in requirements.items() if quota is not None}
    for course in courses:
        category = str(course.get("category") or "").split("/")[0].strip() or "未分类"
        grouped.setdefault(category, []).append(course)
    def listed(rows):
        values = [_to_float(row.get("credit")) for row in rows]
        known = [v for v in values if v is not None and math.isfinite(v) and v >= 0]
        return round(sum(known), 1) if known or not rows else None
    return {
        "totalCredits": graduation,
        "listed_credits": listed(courses),
        "modules": [{"category": name, "required_credits": requirements.get(name),
                     "listed_credits": listed(rows), "course_count": len(rows)}
                    for name, rows in sorted(grouped.items())],
    }


def _module_requirements(tree) -> dict:
    requirements = {}
    def visit(node):
        if isinstance(node, list):
            for child in node:
                visit(child)
        elif isinstance(node, dict):
            kind = node.get("type") or {}
            name = ((kind.get("nameZh") if isinstance(kind, dict) else None)
                    or node.get("nameZh") or node.get("name") or "").strip()
            if name:
                # Two modules with the same display name cannot share a quota.
                requirements[name] = None if name in requirements else school_credit_requirement(node)
            else:
                visit(node.get("children") or node.get("subModules") or [])
    visit(tree)
    return requirements


def _join_category(parent: str, name: str) -> str:
    """模块层级拼为 category（"通修课程/数学通修" 风格）。"""
    name = (name or "").strip()
    if not name:
        return parent
    return f"{parent}/{name}" if parent else name


# ── 统一入口：个人树优先，否则全量库 ──────────────────────

def _resolve_courses(major: str, grade: str, personal_tree: dict | list | None):
    """返回 (program_meta, courses)，并显式区分个人、通用和不可用来源。"""
    if personal_tree is not None:
        modules, _ = _plan_parts(personal_tree)
        courses = _parse_tree(modules)
        if courses:
            return {"id": None, "name": "个人培养方案", "college": "", "grade": grade or "",
                    "personal": True, "source": "personal",
                    "fallback_from_personal": False}, courses

    try:
        conn = _cdb()
    except sqlite3.Error:
        return {"id": None, "name": "", "college": "", "grade": grade or "",
                "personal": False, "source": "unavailable",
                "fallback_from_personal": personal_tree is not None}, []
    try:
        prog = _resolve_program(conn, major, grade)
        if not prog:
            return {"id": None, "name": "", "college": "", "grade": grade or "",
                    "personal": False, "source": "unavailable",
                    "fallback_from_personal": personal_tree is not None}, []
        prog = dict(prog)
        prog["personal"] = False
        prog["source"] = "generic"
        prog["fallback_from_personal"] = personal_tree is not None
        return prog, _load_full_program_courses(conn, prog["id"])
    finally:
        conn.close()


# ── 工具 ─────────────────────────────────────────────

def _lookup_issue(major: str, grade: Optional[str] = None,
                  personal_tree: Optional[dict | list] = None) -> dict | None:
    """学院级多专业 → 候选确认；名字不存在 → not_found + 相近建议（其余返回 None）。

    2026-09-18：原来这两种情况都笼统回 `source: unavailable` + 0 门，用户以为
    "生医部没有培养方案"——其实库里有 9 个，只是"生医部"是简称、且"生物医学工程"
    这个专业在生医部并不存在。
    """
    if personal_tree is not None or not str(major or "").strip():
        return None
    try:
        conn = _cdb()
    except sqlite3.Error:
        return None
    try:
        return _pr.lookup_issue(conn, major, grade)
    finally:
        conn.close()


@tool
def get_my_program(major: str, grade: Optional[str] = None,
                   personal_tree: Optional[dict | list] = None) -> dict:
    """
    获取专业培养方案，按模块（category）分组的课程清单。

    Args:
        major: 专业名（如 "计算机科学与技术"）
        grade: 年级（可选，如 "2024级"、"大二"；缺省选最近方案）
        personal_tree: 登录后个人方案模块树（可选，jw root-module-json）；
            传入时优先用个人方案

    Returns:
        {"program_id", "name", "college", "grade", "totalCredits", "listed_credits",
         "modules": [{"category", "required_credits", "listed_credits", "course_count"}],
         "courses": [{"code","name","required","credit","term","category"}]}
        totalCredits 为学校给出的整份方案要求，缺失时为 None。
        required_credits 为模块要求，listed_credits 仅合计所列课程的已知学分。
    """
    issue = _lookup_issue(major, grade, personal_tree)
    if issue is not None:
        return issue
    prog, courses = _resolve_courses(major, grade, personal_tree)

    tree = personal_tree if prog.get("personal") else None
    credits = plan_credit_summary(courses, tree)

    courses_public = sorted((_public_plan_course(c) for c in courses),
                            key=lambda c: (c["category"], c["term"]))
    return {
        "program_id": prog["id"],
        "name": prog["name"],
        "college": prog["college"],
        "grade": prog["grade"],
        "personal": prog.get("personal", False),
        "source": prog.get("source", "unavailable"),
        "fallback_from_personal": prog.get("fallback_from_personal", False),
        **credits,
        "courses": [dict(c) for c in courses_public],
    }


@tool
def get_program_progress(major: str, grade: Optional[str] = None,
                         taken_courses: Optional[list[str]] = None,
                         taken_credits: Optional[list[float]] = None,
                         personal_tree: Optional[dict | list] = None) -> dict:
    """
    培养进度：已修必修 / 必修总数、学分明细、必修缺口清单。

    Args:
        major: 专业名
        grade: 年级（可选）
        taken_courses: 已修课程名列表（登录后由上层从成绩单读取，None 视为未修）
        taken_credits: 已修课程学分列表（可与 taken_courses 一一对应；缺省按方案行 credit 估算）
        personal_tree: 登录后个人方案模块树（可选）

    Returns:
        {"program_id", "name", "required_total", "required_taken",
         "required_remaining": [{"code","name","credit","term","category"}],
         "required_taken_list": [同结构，已对应上的必修],
         "credits_taken", "credits_required", "percent", "graduation_required_credits",
         "taken_courses_known", "modules_progress": [{"category", "taken", "total"}]}

    credits_required 与 percent 只统计必修，graduation_required_credits 单列学校毕业学分要求。
    taken_courses_known=False 时 taken/credits/percent 的 0 只是缺省占位，
    不代表学生实际未修；调用方不得据此断言完成度，也不得称 remaining 为「缺口」。
    """
    issue = _lookup_issue(major, grade, personal_tree)
    if issue is not None:
        return issue
    prog, courses = _resolve_courses(major, grade, personal_tree)

    _, graduation = _plan_parts(personal_tree if prog.get("personal") else None)
    required = [c for c in courses if c["required"] == "必修"]

    # 已修判定：taken_courses 归一化匹配方案课程名（兼容 (L) 班型后缀）
    taken_names = _norm_taken_set(taken_courses)
    credits_by_index: dict = {}
    if taken_courses and taken_credits:
        for idx, tc in enumerate(taken_courses):
            if idx < len(taken_credits):
                credits_by_index[_norm_course_name(tc)] = _to_float(taken_credits[idx])

    taken = []
    remaining = []
    for c in required:
        norm = _norm_course_name(c["name"])
        if norm in taken_names:
            taken.append(c)
        else:
            remaining.append(c)

    # 缺省按方案行 credit 估算已修学分；显式 given 时优先
    def credit_of(c: dict) -> float:
        v = credits_by_index.get(_norm_course_name(c["name"]))
        return v if v is not None else (c["credit"] or 0.0)

    credits_taken = round(sum(credit_of(c) for c in taken), 1)
    credits_required = round(sum(c["credit"] or 0 for c in required), 1)
    percent = round(credits_taken / credits_required * 100, 1) if credits_required else 0.0

    # modules_progress: 按一级模块名聚合
    module_agg: dict[str, dict] = {}
    for c in required:
        key = (c["category"].split("/")[0] if c["category"] else "").strip() or "未分类"
        m = module_agg.setdefault(key, {"category": key, "taken": 0, "total": 0})
        m["total"] += 1
        if _norm_course_name(c["name"]) in taken_names:
            m["taken"] += 1
    modules_progress = sorted(
        [{"category": m["category"], "taken": m["taken"], "total": m["total"]}
         for m in module_agg.values()],
        key=lambda x: x["category"],
    )

    return {
        "program_id": prog["id"],
        "name": prog["name"],
        "required_total": len(required),
        "required_taken": len(taken),
        # 缺省占位与「真的没修」必须可区分：上层据此决定能否称「缺口」
        "taken_courses_known": bool(taken_courses),
        "required_remaining": [{
            "code": c["code"], "name": c["name"], "credit": c["credit"],
            "term": c["term"], "category": c["category"],
        } for c in remaining],
        # 已修匹配清单：跨专业对比时用来回答「我的哪些课能对应上目标专业」
        "required_taken_list": [{
            "code": c["code"], "name": c["name"], "credit": c["credit"],
            "term": c["term"], "category": c["category"],
        } for c in taken],
        "credits_taken": credits_taken,
        "credits_required": credits_required,
        "graduation_required_credits": graduation,
        "percent": percent,
        "modules_progress": modules_progress,
        "personal": prog.get("personal", False),
        "source": prog.get("source", "unavailable"),
        "fallback_from_personal": prog.get("fallback_from_personal", False),
    }


def _parse_term_year(term: str) -> int | None:
    """从 term 首字符解析学年号（"2秋"→2，"3秋"→3）；无前缀/无法解析返 None。"""
    m = re.match(r"\s*(\d)", term or "")
    return int(m.group(1)) if m else None


def _next_term_label(year_index: int) -> str:
    """调用方按"下一个学期"的学年序号调用时，方案里对应的学期标签。

    当前学期是秋季（`2026-2027-1`）→ 下学期是同属该学年的春季（"2春"）；
    当前是春季 → 下学期进入下一学年的秋季（"3秋"）。口径与
    `agents.qa.nodes._next_term_year_index` 一致（那边决定传哪个 year_index）。
    """
    try:
        from config import SEMESTER

        name = str(SEMESTER.get("name") or "")
    except Exception:  # noqa: BLE001
        return ""
    digit = name.rsplit("-", 1)[-1] if "-" in name else ""
    if digit not in {"1", "2"}:
        return ""
    return f"{int(year_index)}春" if digit == "1" else f"{int(year_index)}秋"


@tool
def plan_semester(major: str, grade: Optional[str] = None, year_index: int = 1,
                  personal_tree: Optional[dict | list] = None) -> dict:
    """
    学期规划：按方案 term（"2秋"）排出第 N 学年该修课程。

    Args:
        major: 专业名
        grade: 年级（可选）
        year_index: 学年序号（1=大一，2=大二…）
        personal_tree: 登录后个人方案模块树（可选）

    Returns:
        {"year_index", "terms": [{"term": "2秋", "courses": [...]}], "total_credits",
         "target_term": "2春"}
        term 无学年前缀的（如 "" 或 "空"）归入「未标注」分组。
        `target_term` = 按当前学期推定的**下一个学期**标签：一年里两组学期（秋/春）都在
        `terms` 里，`target_term` 指明哪一组才是"下学期"（2026-09-18 加：此前模型会把
        2秋 当成"下学期"）。
    """
    issue = _lookup_issue(major, grade, personal_tree)
    if issue is not None:
        return issue
    prog, courses = _resolve_courses(major, grade, personal_tree)

    terms: dict[str, list[dict]] = {}
    total = 0.0
    for c in courses:
        # 该课程若跨多学期（"1秋,1春"）任一段落在目标学年则纳入
        segments = [s.strip() for s in (c["term"] or "").split(",")
                    if s.strip() and s.strip() not in ("空",)]
        if not segments:
            # term 无学年前缀（空/无法解析）→ 归入「未标注」分组
            bucket = "未标注"
            terms.setdefault(bucket, []).append(_public_plan_course(c))
            if c["credit"] is not None:
                total += c["credit"]
            continue
        for seg in segments:
            if _parse_term_year(seg) == int(year_index):
                terms.setdefault(seg, []).append(_public_plan_course(c))
                if c["credit"] is not None:
                    total += c["credit"]
                break

    # 分组内排序稳定即可；terms 列表按学期标签排序（"未标注"置末）
    ordered = sorted(
        [{"term": t, "courses": terms[t]} for t in terms],
        key=lambda x: (x["term"] == "未标注", x["term"]),
    )
    return {
        "year_index": year_index,
        "target_term": _next_term_label(year_index),
        "terms": ordered,
        "total_credits": round(total, 1),
        "personal": prog.get("personal", False),
        "source": prog.get("source", "unavailable"),
        "fallback_from_personal": prog.get("fallback_from_personal", False),
    }



def _resolve_major_loose(conn: sqlite3.Connection, major: str, grade: str = None) -> dict | None:
    """专业定位的宽容版：先走共享解析，失败再按学院名**前缀**匹配简称。

    用户口语常写简称（"计算机系""物理系"），共享解析器只认"计算机科学与技术"这类
    完整词干，直接传简称会返回 None。这里补一层前缀匹配（≥2 字），
    命中后仍交给共享解析器定位方案，保持口径一致。
    """
    prog = _resolve_program(conn, major, grade)
    if prog:
        return prog
    stem = re.sub(r"(学院|学部|系|专业)$", "", str(major or "")).strip()
    if len(stem) < 2:
        return None
    best: tuple[int, str] | None = None
    for (col,) in conn.execute("SELECT DISTINCT college FROM programs WHERE college != ''"):
        name = re.sub(r"^\d+", "", str(col or "")).strip()
        cstem = re.sub(r"(学院|学部|系)$", "", name) or name
        n = 0
        for x, y in zip(stem, cstem):
            if x != y:
                break
            n += 1
        if n >= 2 and (best is None or n > best[0]):
            best = (n, name)
    if not best:
        return None
    return _resolve_program(conn, best[1], grade)

@tool
def compare_programs(major_a: str, major_b: str, grade: Optional[str] = None) -> dict:
    """两个专业培养方案的**方案级**差异（不使用任何个人已修数据）。

    未登录用户问「转去 X 学院，我差哪些课」时用它：把 B（目标）方案**要求**的课
    拆成「A、B 都要求」（转专业时通常可认定）与「仅 B 要求」（需要补）。
    回答**必须**说明这是两个通用方案的差异、不是用户的个人已修情况。

    Args:
        major_a: 用户当前专业/学院（如 "计算机系" 或 "计算机科学与技术"）
        major_b: 目标专业/学院（如 "物理学院"）
        grade: 年级（可选；留空取库内该专业最新年级）

    Returns:
        {"a","b","shared","only_b","shared_credits","only_b_credits",
         "personal_data_used": False, "note"}
    """
    try:
        conn = _cdb()
    except sqlite3.Error as e:
        return {"error": f"方案库不可用: {e}", "personal_data_used": False}
    try:
        pa = _resolve_major_loose(conn, major_a, grade)
        pb = _resolve_major_loose(conn, major_b, grade)
        if not pa or not pb:
            return {"error": "未找到匹配的培养方案", "a": pa, "b": pb,
                    "personal_data_used": False}
        ca = _load_full_program_courses(conn, pa["id"])
        cb = _load_full_program_courses(conn, pb["id"])
    finally:
        conn.close()

    def _fp(c: dict) -> str:
        """课程指纹：优先课程号；无号则用去修饰的课程名（同课程号不同班次不会误判）。"""
        code = str(c.get("code") or "").strip()
        if code:
            return code.upper()
        return re.sub(r"[\s()（）【】\[\]“”\"'·,，、\-—]+", "", str(c.get("name") or "")).upper()

    req_a = {_fp(c) for c in ca if c.get("required") == "必修"}
    req_b = [c for c in cb if c.get("required") == "必修"]
    shared = [c for c in req_b if _fp(c) in req_a]
    only_b = [c for c in req_b if _fp(c) not in req_a]

    def _sum(cs: list[dict]) -> float:
        return round(sum(c["credit"] or 0 for c in cs), 1)

    return {
        "a": {"name": pa["name"], "college": pa["college"], "grade": pa["grade"],
              "required_total": len(req_a)},
        "b": {"name": pb["name"], "college": pb["college"], "grade": pb["grade"],
              "required_total": len(req_b)},
        "shared": [_public_plan_course(c) for c in shared],
        "only_b": [_public_plan_course(c) for c in only_b],
        "shared_credits": _sum(shared),
        "only_b_credits": _sum(only_b),
        "personal_data_used": False,
        "note": "这是两个专业**通用培养方案**的方案级差异："
                "「shared」= 两方案都要求的课（转专业时通常可认定），"
                "「only_b」= 仅目标方案要求、需要补的课。"
                "已修课程未参与计算，登录统一身份认证后才能按你的实际已修算出真实缺口。",
    }
