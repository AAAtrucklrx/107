"""
小蜗 — 选课顾问 Agent 工具
数据源: data/course_data.db（icourse.club 真实评课, 8 表结构见 database/schema_course.sql）

推荐原则:
- 公开课程发现从全校评课池筛选；只有方案规划才以培养方案约束候选
- 用户明确需求参与排序：兴趣、课程范围、工作量、给分、挑战性、教师和目标学期
- 公开发现不自动使用 GPA 或专业画像；旧参数调用保留兼容行为
- 评分采用小样本收缩，避免少量满分评论压过稳定课程
- 无个人成绩、个人方案或实时排课时明确降级，不伪造匹配结论
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date
from utils.semester_time import semester_today
from pathlib import Path

from langchain_core.tools import tool

from utils import course_name as _norm

PROJECT_ROOT = Path(__file__).resolve().parents[1]
COURSE_DB = PROJECT_ROOT / "data" / "course_data.db"

DIM_KEYS = {"难度": "diff", "作业": "hw", "给分": "score", "收获": "gain"}

# 画像定义（软过滤规则 + 理由模板）
PROFILES = {
    "easy_grade": {"name": "冲分保绩", "desc": "给分好、难度低优先"},
    "learn_hard": {"name": "硬核学习", "desc": "收获大、有挑战优先"},
    "balanced": {"name": "均衡兼顾", "desc": "评分与难度均衡考虑"},
}

# 中文偏好描述 → preference_type（宽容参数映射）
_PREF_CN = {
    "给分好": "easy_grade", "好拿分": "easy_grade", "轻松": "easy_grade",
    "水课": "easy_grade", "不点名": "easy_grade", "任务少": "easy_grade",
    "作业少": "easy_grade", "低负担": "easy_grade", "摸鱼": "easy_grade",
    "省时": "easy_grade", "冲分": "easy_grade", "保绩": "easy_grade",
    "硬核": "learn_hard", "学东西": "learn_hard", "学到东西": "learn_hard",
    "挑战": "learn_hard", "收获": "learn_hard",
}

_VALID_PREFERENCES = frozenset(PROFILES)

# 兴趣词扩展只用于课程文本匹配，不改写用户原始需求，也不把扩展词展示成用户偏好。
_INTEREST_ALIASES = {
    "AI": ("人工智能", "机器学习", "深度学习", "模式识别", "计算机视觉", "自然语言处理", "智能"),
    "人工智能": ("人工智能", "机器学习", "深度学习", "模式识别", "计算机视觉", "自然语言处理", "智能"),
    "机器学习": ("机器学习", "深度学习", "模式识别", "数据挖掘", "神经网络", "人工智能"),
    "编程": ("编程", "程序设计", "程序设计实践", "软件"),
    "算法": ("算法", "组合数学", "离散数学", "运筹", "优化"),
    "数据": ("数据", "数据库", "统计", "信息"),
    "金融": ("金融", "经济", "投资", "计量"),
    "设计": ("设计", "艺术", "视觉", "交互"),
}

# 已修课程名 → 兴趣关键词（个性化 v1：仅作理由信号，不参与候选池过滤）
_TAKEN_INTEREST_KW = [
    "人工智能", "机器学习", "深度学习", "数据挖掘", "大数据", "数据科学",
    "计算机", "程序设计", "算法", "数学分析", "线性代数", "概率论",
    "物理", "化学", "生物", "金融", "经济", "管理", "文学", "历史", "哲学", "艺术",
]


def _infer_preference(profile: dict) -> str:
    """个性化 v1：未显式指定偏好时按 GPA 自动推断画像。

    4.3 制 GPA ≥3.7 → 硬核学习；≤2.7 → 冲分保绩；其余/无 GPA → 均衡。
    显式 preference_type（用户明说或 LLM 判断）永远优先。"""
    pref = profile.get("preference_type")
    if pref:
        return pref
    try:
        g = float(profile.get("gpa"))
    except (TypeError, ValueError):
        return "balanced"
    if g >= 3.7:
        return "learn_hard"
    if g <= 2.7:
        return "easy_grade"
    return "balanced"


def _as_list(value) -> list[str]:
    """将工具的宽容列表参数归一为去空、保序、去重的字符串列表。"""
    if value is None:
        return []
    values = value if isinstance(value, (list, tuple, set)) else [value]
    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _normalize_preference(value: str | None) -> str | None:
    """兼容英文枚举和自然语言偏好；无法识别时返回 None，避免静默套错画像。"""
    text = str(value or "").strip()
    if not text:
        return None
    if text in _VALID_PREFERENCES:
        return text
    for phrase, pref in _PREF_CN.items():
        if phrase in text:
            return pref
    return None


def _cdb() -> sqlite3.Connection:
    """每次新建连接（本地 sqlite 开销小, 避免缓存坏连接）。"""
    conn = sqlite3.connect(str(COURSE_DB), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _norm_course_name(name: str) -> str:
    """归一化课程名（共享实现 utils/course_name.norm_course_name）。

    去全角/半角括号、引号、空格与全角空格，ASCII 大写，使 '数学分析 (B1)'、
    '数学分析（B1）'、'数学分析 B1' 等变体收敛成同一 '数学分析B1'。"""
    return _norm.norm_course_name(name)


# SQL 端课程名归一化表达式, 与 _norm_course_name 保持一致（去括号/空格/大写）,
# 使搜索词与库里名称能以同一形式模糊匹配。
_SQL_NORM_NAME = (
    "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(UPPER(c.name),'(',''),')',''),"
    "'（',''),'）',''),' ',''),'　','')"
)


def _match_courses(conn: sqlite3.Connection, name: str) -> list[dict]:
    """归一化后先列精确同名的页面，再列包含查询词的页面；同组按样本量和评分降序。"""
    key = _norm_course_name(name)
    if not key:
        return []
    conn.create_function("norm_course_name", 1, _norm_course_name, deterministic=True)
    rows = conn.execute(
        "SELECT c.id, c.name, c.code, c.credit, c.dept, c.icourse_ids, r.rating_avg, "
        "r.rating_count, norm_course_name(c.name) = :key AS exact_name "
        "FROM courses c JOIN course_rates r ON r.course_id = c.id "
        "WHERE instr(norm_course_name(c.name), :key) > 0 "
        "ORDER BY exact_name DESC, r.rating_count DESC, r.rating_avg DESC, c.id",
        {"key": key},
    ).fetchall()
    return [dict(r) for r in rows]


def course_name_exists(term: str, conn: sqlite3.Connection | None = None) -> bool:
    """term 是否像一个真实课程名：评课库归一化后精确命中，或以它开头。

    2026-09-22：用于把"下学期给我""一些""帮我"这类**解析噪声**挡在课程范围硬过滤之外——
    它们的共同特征是在整个评课库里找不到任何同名/同前缀课程。真实课程名/方向词都能命中
    （"图论" 精确、"数学分析" 前缀 84 门、"量子信息" 前缀 19 门）。
    库不可用时不作判定（返回 True），避免在无法核验时改变既有语义。
    """
    key = _norm_course_name(term or "")
    if len(key) < 2:
        return False
    owned = conn is None
    if owned:
        try:
            conn = _cdb()
        except sqlite3.Error:
            return True
    try:
        row = conn.execute(
            f"SELECT 1 FROM courses c WHERE {_SQL_NORM_NAME} = ? OR {_SQL_NORM_NAME} LIKE ? LIMIT 1",
            (key, key + "%"),
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return True
    finally:
        if owned:
            conn.close()


# 问句功能词/量词/时间词（2026-09-22）：形态上不是课程名的"检索词"是解析噪声。
# 只用**词首/词尾锚定**匹配，避免误伤真课程名（"思想道德与法治" 不以"想"开头）。
_KEYWORD_LEADING_NOISE = (
    "我", "你", "请", "帮", "给", "根据", "按照", "如何", "怎么", "哪些", "什么",
    "一些", "几门", "几个", "下学期", "这学期", "本学期", "上学期", "推荐", "选课",
    "想", "要", "有没有", "有什么", "顺便", "麻烦",
)
_KEYWORD_TRAILING_NOISE = (
    "我", "你", "一些", "几门", "几个", "门", "学期", "方案", "推荐",
    "的", "和", "与", "及", "哪些", "什么", "怎么", "如何", "吗", "呢", "时候", "方向",
)


def is_keyword_noise(term: str) -> bool:
    """检索词是否只是问句的功能词/量词（而非课程名）。

    2026-09-22：「下学期给我推荐一些课程」被旧抽取器切成 ["下学期给我","一些"]，
    这些词进了课程范围硬过滤 → 候选清零。这里只判"形态"（词首/词尾锚定），
    **不看库里有没有**——用户真报了一个库里没有的课名时仍按硬条件处理、如实回 0 门，
    绝不偷偷换成别的推荐（scripts/verify_tools.py「过窄课程范围不放宽」）。
    """
    key = _norm_course_name(term or "")
    if len(key) < 2:
        return True
    if any(key.startswith(token) for token in _KEYWORD_LEADING_NOISE):
        return True
    return any(key.endswith(token) for token in _KEYWORD_TRAILING_NOISE)


def _in_term(term: str | None, target_term: str | None) -> bool:
    """课程所属学期段是否包含目标学期（与 `_term_urgency`/硬过滤同口径：逗号分隔精确匹配）。"""
    if not target_term:
        return False
    segments = [s.strip() for s in re.split(r"[,，、/]", term or "") if s.strip()]
    return bool(segments) and target_term in segments


def _program_term_courses(program_rows: list[dict], unmatched: list, target_term: str | None,
                          taken: set[str]) -> dict:
    """目标学期内、尚未修读的方案课程清单（**不做评分排序**，供空池兜底展示）。

    2026-09-22：硬关键词把候选清空时，只回"0 门"对用户没用。这里把"你方案里这个学期
    到底该上什么课"如实列出，含**没有评课映射**的课（rated=false），学分合计照算。
    """
    required: list[dict] = []
    elective_rated: list[dict] = []
    elective_unrated: list[dict] = []

    def _add(row: dict, is_required: bool, rated: bool) -> None:
        item = {
            "name": row.get("name"),
            "code": row.get("code") or "",
            "credit": row.get("credit"),
            "term": row.get("program_term") or row.get("term") or "",
            "category": row.get("program_category") or row.get("category") or "",
            "required": "必修" if is_required else "选修",
            "rated": rated,
        }
        if is_required:
            required.append(item)
        elif rated:
            elective_rated.append(item)   # 有评课映射的排前面，便于模型优先讲重点
        else:
            elective_unrated.append(item)

    for row in program_rows:
        if _norm_course_name(row.get("name") or "") in taken:
            continue
        if _in_term(row.get("program_term"), target_term):
            _add(row, row.get("program_required") == "必修", True)
    for row in unmatched or []:
        if not isinstance(row, dict):
            continue
        if _norm_course_name(row.get("name") or "") in taken:
            continue
        if _in_term(row.get("term"), target_term):
            _add(row, row.get("required") == "必修", False)
    elective = elective_rated + elective_unrated
    items = required + elective
    return {
        "target_term": target_term,
        "required": required,
        "elective": elective,
        "count": len(items),
        "credits": round(sum(float(i.get("credit") or 0) for i in items), 1),
        "note": "方案课程清单（未做评分排序；rated=false 表示该课暂无评课映射）",
    }


# 偏好状态（Phase 2a：按"当前学生"分桶，多用户会话隔离；脚本/测试未设置时用默认桶）
_profiles: dict[str, dict] = {}


def _profile_key() -> str:
    from services.session_ctx import current_student
    return current_student() or "_anon"


def get_profile() -> dict:
    return _profiles.setdefault(_profile_key(), {})


def update_profile(**kwargs):
    _profiles.setdefault(_profile_key(), {}).update(kwargs)


def reset_profile():
    _profiles[_profile_key()] = {}


# ───────────────────────── 展示辅助 ─────────────────────────

def _term_text(y: int) -> str:
    """20231 → 2023秋"""
    return f"{y // 10}{['', '秋', '春', '夏'][y % 10]}"


def _recent_terms(conn: sqlite3.Connection, course_id: int, n: int = 3) -> list[str]:
    rows = conn.execute(
        "SELECT term FROM course_terms WHERE course_id=? ORDER BY term DESC LIMIT ?",
        (course_id, n),
    ).fetchall()
    return [_term_text(r["term"]) for r in rows]


def _dims_info(conn: sqlite3.Connection, course_id: int) -> dict:
    """课程维度: 映射均分 + 文本分布众数。"""
    r = conn.execute(
        "SELECT diff_avg, hw_avg, score_avg, gain_avg, dims_dist FROM course_rates WHERE course_id=?",
        (course_id,),
    ).fetchone()
    if not r:
        return {"avg": {}, "mode": {}}
    dist = json.loads(r["dims_dist"] or "{}")
    mode = {}
    for k, v in dist.items():
        if v:
            mode[k] = max(v, key=v.get)
    return {
        "avg": {"难度": round(r["diff_avg"] or 0, 1), "作业": round(r["hw_avg"] or 0, 1),
                "给分": round(r["score_avg"] or 0, 1), "收获": round(r["gain_avg"] or 0, 1)},
        "mode": mode,
    }


def _norm_teacher(name: str) -> list[str]:
    """合教名拆分 + 括号碎片清洗（2026-09-29）:
    '计永胜, 石攀' → ['计永胜','石攀']；'I）（刘国柱' → ['刘国柱']。"""
    from utils.teacher_name import clean_names

    parts = clean_names(name)
    return parts or [name]


def _dims_mode(dims_dist: str | None) -> dict[str, str]:
    """维度分布 JSON → 每维众数，如 {'难度': '困难', '作业': '很多'}。

    与 `_teacher_cells` 的 dims_mode **同算法**（各维取出现次数最多的取值）。
    供 analyze_teacher 摘要展示班级的难度/作业/给分/收获画像——
    此前摘要读 `dims_mode` 但工具不返回该键，导致恒为 `维度 {}`。
    """
    try:
        dist = json.loads(dims_dist or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(dist, dict):
        return {}
    return {k: max(v, key=v.get) for k, v in dist.items() if isinstance(v, dict) and v}


def _teacher_cells(conn: sqlite3.Connection, course_id: int) -> list[dict]:
    """同课多师: 各老师均分/样本量/维度分布（合教名拆分为单人后按名聚合）。"""
    agg: dict[str, dict] = {}
    for r in conn.execute(
        "SELECT t.name, ct.rating_avg, ct.rating_count, ct.dims_dist "
        "FROM course_teachers ct JOIN teachers t ON t.id = ct.teacher_id "
        "WHERE ct.course_id=?",
        (course_id,),
    ).fetchall():
        dist = json.loads(r["dims_dist"] or "{}")
        for tname in _norm_teacher(r["name"]):
            a = agg.setdefault(tname, {"sum": 0.0, "n": 0, "dist": {}})
            a["sum"] += (r["rating_avg"] or 0) * (r["rating_count"] or 0)
            a["n"] += r["rating_count"] or 0
            for k, v in dist.items():
                d = a["dist"].setdefault(k, {})
                for kval, cnt in v.items():
                    d[kval] = d.get(kval, 0) + cnt
    out = []
    for name, a in agg.items():
        mode = {k: max(v, key=v.get) for k, v in a["dist"].items() if v}
        out.append({
            "name": name,
            "rating_avg": round(a["sum"] / max(a["n"], 1), 1),
            "rate_count": a["n"],
            "dims_mode": mode,
        })
    out.sort(key=lambda x: (-x["rating_avg"], -x["rate_count"]))
    return out


def _top_reviews(conn: sqlite3.Connection, course_id: int, teacher: str | None = None,
                 limit: int = 6, content_limit: int = 400) -> list[dict]:
    """代表性评论: icourse 服务端按点赞最多排序（DOM 顺序即点赞序）, 作者去重（匿名不去重）。
    teacher 为单人姓名时模糊匹配合教名（如 '计永胜' 也匹配 '计永胜, 石攀, 周永刚'）。
    content_limit 控制单条评论正文截断（评课库为全文入库，长评常见 400~1000 字）；
    追问详情场景（get_course_reviews）应传更大值。"""
    if teacher:
        # LIKE 只当**粗筛超集**（保留合教组合命中），随后按姓名分量精确过滤——
        # 否则"龚伟"会把"龚伟峰"的评论一起捞进来（2026-09-18 实测）
        rows = conn.execute(
            "SELECT author, teacher, stars, term, difficulty, homework, give_score, harvest, content, icourse_id "
            "FROM reviews WHERE course_id=? AND teacher LIKE ? ORDER BY id LIMIT 200",
            (course_id, f"%{teacher}%"),
        ).fetchall()
        wanted = set(_split_teacher_names(teacher))
        if wanted:
            rows = [
                row for row in rows
                if wanted & set(_split_teacher_names(row["teacher"]))
            ]
    else:
        rows = conn.execute(
            "SELECT author, teacher, stars, term, difficulty, homework, give_score, harvest, content, icourse_id "
            "FROM reviews WHERE course_id=? ORDER BY id LIMIT 200",
            (course_id,),
        ).fetchall()
    seen: set[str] = set()
    out = []
    for r in rows:
        author = r["author"] or ""
        if author and author != "匿名用户" and author in seen:
            continue
        if author:
            seen.add(author)
        content = (r["content"] or "").strip()
        if len(content) < 10:
            continue
        dims = []
        for k, v in (("难度", r["difficulty"]), ("作业", r["homework"]),
                     ("给分", r["give_score"]), ("收获", r["harvest"])):
            if v:
                dims.append(f"{k}:{v}")
        out.append({
            "author": author or "匿名",
            "teacher": r["teacher"] or "",
            "stars": r["stars"],
            "term": r["term"],
            "dims": dims,
            "content": content[:content_limit],
            "url": _icourse_url(r["icourse_id"]),
        })
        if len(out) >= limit:
            break
    return out


def _program_hint(conn: sqlite3.Connection, major: str | None, course_id: int,
                  grade: str | None = None) -> dict | None:
    """培养方案弱标注: 该课程是否出现在用户专业相关的方案中（必修/选修 + 学期标注）。

    优先展示「同年级 + 普通专业方案」，与 _resolve_program 的实际定位一致，
    避免给 2025 级用户标注 2026 级方案造成误导；其次才是普通方案 / 最新方案。"""
    if not major:
        return None
    g = _parse_grade_key(grade)
    # name 匹配优先：与 _resolve_program 一致，避免 college 模糊误伤（如 "人工智能" 命中数据科学方案）
    rows = conn.execute(
        "SELECT id FROM programs WHERE name LIKE ? ORDER BY grade DESC",
        (f"%{major}%",),
    ).fetchall()
    if not rows:
        rows = conn.execute(
            "SELECT id FROM programs WHERE college LIKE ? ORDER BY grade DESC",
            (f"%{major}%",),
        ).fetchall()
    if not rows:
        return None
    prog_ids = [r["id"] for r in rows[:50]]
    placeholders = ",".join("?" * len(prog_ids))
    params = [course_id] + prog_ids
    grade_clause = ""
    if g:
        grade_clause = "CASE WHEN p.grade LIKE ? THEN 0 ELSE 1 END, "
        params.append(f"%{g}级%")
    sql = (
        "SELECT pc.required, pc.term, pc.category, p.name, p.grade "
        "FROM program_courses pc JOIN programs p ON p.id = pc.program_id "
        f"WHERE pc.course_id=? AND p.id IN ({placeholders}) "
        f"ORDER BY {grade_clause}"
        "CASE WHEN p.name LIKE '%专业培养方案%' AND p.name NOT LIKE '%英才班%' "
        " AND p.name NOT LIKE '%辅修%' THEN 0 ELSE 1 END, p.grade DESC LIMIT 3"
    )
    hits = conn.execute(sql, params).fetchall()
    if not hits:
        return None
    h = hits[0]
    return {"required": h["required"], "term": h["term"], "program": h["name"], "grade": h["grade"]}


def _generate_reason(conn: sqlite3.Connection, course: dict, profile: dict,
                     rank: dict | None = None, program_hint: dict | None = None) -> list[str]:
    """只依据实际方案与评课信号生成解释；未知信息不包装成命中理由。"""
    reasons: list[str] = []
    rank = rank or {}
    hint = program_hint or {}
    status = rank.get("program_status")
    term = hint.get("term") or "未标注学期"
    if status == "required":
        if profile.get("_taken_known"):
            reasons.append(f"培养方案必修缺口（{term}），应优先安排")
        else:
            reasons.append(f"培养方案必修课（{term}）；尚未取得完整已修记录，请先确认是否已修")
    elif status == "elective":
        reasons.append(f"当前培养方案内选修课（{term}）")
    elif status == "outside":
        reasons.append("方向补充课，不在当前定位到的培养方案清单中")

    matched = rank.get("matched_interests") or []
    if matched:
        if profile.get("_auto_interests"):
            reasons.append(f"根据已修课程推测可能相关的方向「{'、'.join(matched[:3])}」")
        else:
            reasons.append(f"匹配本轮需求「{'、'.join(matched[:3])}」")
    matched_teachers = rank.get("matched_teachers") or []
    if matched_teachers:
        reasons.append(f"包含偏好的教师「{'、'.join(matched_teachers[:3])}」")

    pref = profile.get("preference_type", "balanced")
    dims = course["dims"]["avg"]
    if profile.get("workload_preference") == "low":
        if dims.get("作业", 0) >= 7.5:
            reasons.append("作业负担评价较低，符合省时需求")
        elif dims.get("作业", 0):
            reasons.append("作业负担评价不低，与省时需求并非完全匹配")
    elif pref == "easy_grade":
        if dims.get("给分", 0) >= 7.5:
            reasons.append("给分评价较好，适合冲分保绩")
        if dims.get("难度", 0) and dims["难度"] <= 4.5:
            reasons.append("难度评价偏高，冲分需谨慎")
    elif pref == "learn_hard":
        if dims.get("收获", 0) >= 7.5:
            reasons.append("收获评价较高，适合深入学习")
        if dims.get("难度", 0) and dims["难度"] <= 4.5:
            reasons.append("课程有挑战性")
    if profile.get("_auto_pref") and profile.get("gpa") is not None:
        reasons.append(f"未指定偏好时按 GPA {profile['gpa']} 使用「{PROFILES.get(pref, {}).get('name', pref)}」缺省排序")
    if course["rate_count"] < 10:
        reasons.append("评价样本较少，排序已做小样本收缩")
    return reasons


# ───────────────────────── 方案分组辅助 ─────────────────────────
#
# 必修组 + 选修组两段式推荐（任务 2）。方案定位统一收敛到 tools/_program_resolve.py
# （Phase 2b：与 tools/program_tools.py 共用同一实现，口径一致）。

from tools import _program_resolve as _pr


def _parse_grade_key(grade: str) -> int:
    """年级 → 可排序整数（"2024级"→2024，"大二"→无法解析返回 0）。"""
    return _pr.parse_grade_key(grade)


def _prog_priority(r) -> int:
    """方案类型优先级：普通专业方案 0；英才班/带括号特殊方案 1；辅修 2（见 _pr.prog_priority）。"""
    return _pr.prog_priority(r)


def _resolve_program(conn: sqlite3.Connection, major: str | None,
                     grade: str | None = None) -> tuple[int | None, str | None]:
    """全量库方案定位（共享实现）：同年级 → 最近低年级 → 最新；同年级内普通专业方案优先。

    Returns:
        (program_id, program_name)；无 major 或未命中时 (None, None)。
    """
    row = _pr.resolve_program(conn, major, grade)
    if row is None:
        return None, None
    return row["id"], row["name"]


def _parse_term_year(term: str) -> int | None:
    """从 term 首字符解析学年号（"2秋"→2）；无前缀/无法解析返 None。"""
    m = re.match(r"\s*(\d)", term or "")
    return int(m.group(1)) if m else None


def _term_urgency(term: str, current_yi: int | None,
                  target_term: str | None = None) -> int:
    """学期紧迫度档位（必修组内排序）：
    0=已过期应修未修（学年号 < current_year_index）置顶；
    1=当前学年且为下学期（1-8 月面向秋季、9-12 月面向春季）该修；
    2=当前学年但非下学期（可稍后修）；3=未来学年或无法解析（最后）。
    春/秋区分避免「2春」与「2秋」同档按评分乱排（如 8 月选课应 2秋 优先于 2春）。"""
    segments = [s.strip() for s in re.split(r"[,，、/]", term or "") if s.strip()]
    if not segments:
        return 3

    target = _canonical_target_term(target_term, current_yi)
    if target:
        if any(target == s for s in segments):
            return 0
        target_year = _parse_term_year(target)
        years = [y for y in (_parse_term_year(s) for s in segments) if y is not None]
        if target_year is not None and years:
            return 1 if min(years) < target_year else 3
        return 3

    def _one(segment: str) -> int:
        y = _parse_term_year(segment)
        if y is None or current_yi is None:
            return 3
        if y < current_yi:
            return 0
        if y > current_yi:
            return 3
        # 当前学年：区分春秋——「下学期」优先（8 月前面向秋季选课, 9 月起面向春季选课）
        next_is_autumn = semester_today().month <= 8
        season = "秋" if "秋" in segment else "春"
        return 1 if (season == "秋") == next_is_autumn else 2

    return min(_one(segment) for segment in segments)


def _infer_current_year_index(grade: str | None, selection: bool = True) -> int | None:
    """由年级推算当前学年号："大二"→2；"2024级"→面向今年 9 月开学学年 - 入学年 + 1。

    selection=True 为选课场景：以 9 月开学为新学年基准（暑假选课即面向下学期开学后的新学年），
    ay=today.year，2025 级在 2026 年 8 月/9 月 → 2（大二）；
    selection=False 为学籍学年（身份展示"我大几"）：1-8 月仍按上一学年（ay=today.year-1），
    避免每年 1-8 月身份年级高一档。
    无法推算时返 None（必修组全体按当前学年档处理）。"""
    gs = str(grade or "")
    for idx, zh in enumerate(["一", "二", "三", "四"], start=1):
        if f"大{zh}" in gs:
            return idx
    g = _parse_grade_key(grade)
    if not g:
        return None
    today = semester_today()
    if selection:
        ay = today.year  # 选课永远面向今年 9 月开学的新学年（1-8 月为下学期选课, 9-12 月已在新学年）
    else:
        ay = today.year - 1 if today.month < 9 else today.year  # 学籍学年：1-8 月仍属上一学年
    return max(ay - g + 1, 1)


def _infer_current_term() -> str:
    """由当前日期推断当前学期："2026秋"（9 月起）/"2025春"（2-8 月）。"""
    today = semester_today()
    return f"{today.year}秋" if today.month >= 9 else f"{today.year - 1}春"


def _infer_next_selection_term() -> str:
    """下一选课学期：1-8 月面向当年秋、9-12 月面向次年春（与 _term_urgency 口径一致）。"""
    today = semester_today()
    return f"{today.year}秋" if today.month <= 8 else f"{today.year + 1}春"


def _canonical_target_term(value: str | None, current_yi: int | None) -> str | None:
    """把用户目标学期归一为培养方案标签（如“大二上/下学期”→“2秋/2春”）。"""
    text = str(value or "").strip()
    if not text:
        return None
    if text in {"next", "下学期", "下个学期"} and current_yi is not None:
        return f"{current_yi}{'秋' if semester_today().month <= 8 else '春'}"
    m = re.search(r"([1-6])\s*(秋|春|夏)", text)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    zh = "一二三四五六"
    m = re.search(r"大([一二三四五六])\s*(?:年级)?\s*(上|下|秋|春)", text)
    if m:
        year = zh.index(m.group(1)) + 1
        season = "秋" if m.group(2) in {"上", "秋"} else "春"
        return f"{year}{season}"
    return None


def _urgency_label(urgency: int, target_term: str | None = None) -> str:
    if target_term:
        return {0: "target", 1: "earlier", 3: "future"}.get(urgency, "unknown")
    return {0: "overdue", 1: "next", 2: "same_year", 3: "future"}.get(urgency, "unknown")


def _row_dict(row) -> dict:
    return dict(row) if not isinstance(row, dict) else dict(row)


def _metric(row: dict, key: str, default: float = 6.0) -> float:
    try:
        value = float(row.get(key))
    except (TypeError, ValueError):
        return default
    return min(max(value, 0.0), 10.0) if value > 0 else default


def _adjusted_rating(row: dict) -> float:
    """对真实均分做轻量贝叶斯收缩，降低 1-2 条满分评论的排序优势。"""
    try:
        rating = float(row.get("rating_avg") or 0)
        count = max(int(row.get("rating_count") or 0), 0)
    except (TypeError, ValueError):
        return 7.0
    prior_count, prior_mean = 8, 7.0
    return (rating * count + prior_mean * prior_count) / (count + prior_count)


def _candidate_text(row: dict) -> str:
    return " ".join(str(row.get(k) or "") for k in (
        "name", "dept", "course_type", "course_level", "program_category",
    ))


def _expanded_interest_terms(term: str) -> tuple[str, ...]:
    direct = _INTEREST_ALIASES.get(term)
    if direct:
        return direct
    upper = term.upper()
    return _INTEREST_ALIASES.get(upper, (term,))


def _match_need_terms(row: dict, terms: list[str]) -> tuple[list[str], float]:
    """返回强命中的原始需求词及加权覆盖率；院系弱命中不会冒充课程内容命中。"""
    if not terms:
        return [], 0.0
    primary = _norm_course_name(" ".join(str(row.get(k) or "") for k in (
        "name", "course_level", "program_category",
    )))
    secondary = _norm_course_name(" ".join(str(row.get(k) or "") for k in (
        "dept", "course_type",
    )))
    matched = []
    scores = []
    for term in terms:
        aliases = _expanded_interest_terms(term)
        direct = _norm_course_name(term)
        alias_norms = [_norm_course_name(alias) for alias in aliases if alias]
        if direct and direct in primary:
            score = 1.0
        elif any(alias in primary for alias in alias_norms):
            score = 0.85
        elif direct and direct in secondary:
            score = 0.45
        elif any(alias in secondary for alias in alias_norms):
            score = 0.25
        else:
            score = 0.0
        scores.append(score)
        if score >= 0.5:
            matched.append(term)
    return matched, sum(scores) / len(terms)


def _matches_scope(row: dict, scope: str | None) -> bool:
    if scope != "general":
        return True
    text = _candidate_text(row)
    return any(k in text for k in ("通识", "通修", "人文", "社科", "文化素质"))


def _preference_score(row: dict, profile: dict) -> float:
    """把评课四维映射为 0-1 需求适配分；缺维度时使用中性值而非猜测。"""
    rating = _adjusted_rating(row) / 10.0
    ease = _metric(row, "diff_avg") / 10.0       # 高分 = 评价更简单
    workload = _metric(row, "hw_avg") / 10.0     # 高分 = 作业更少
    grading = _metric(row, "score_avg") / 10.0
    gain = _metric(row, "gain_avg") / 10.0
    if profile.get("workload_preference") == "low":
        return 0.55 * workload + 0.15 * ease + 0.15 * grading + 0.15 * rating
    pref = profile.get("preference_type") or "balanced"
    if pref == "easy_grade":
        return 0.35 * grading + 0.25 * workload + 0.20 * ease + 0.20 * rating
    if pref == "learn_hard":
        challenge = 1.0 - ease
        return 0.45 * gain + 0.25 * challenge + 0.25 * rating + 0.05 * (1.0 - workload)
    return 0.55 * rating + 0.20 * gain + 0.15 * grading + 0.10 * workload


def _teacher_map(conn: sqlite3.Connection, rows: list[dict]) -> dict[int, set[str]]:
    ids = sorted({int(r["id"]) for r in rows if r.get("id") is not None})
    if not ids:
        return {}
    placeholders = ",".join("?" * len(ids))
    out: dict[int, set[str]] = {}
    sql = (
        "SELECT ct.course_id AS course_id, t.name AS teacher FROM course_teachers ct "
        "JOIN teachers t ON t.id=ct.teacher_id WHERE ct.course_id IN (" + placeholders + ") "
        "UNION ALL SELECT course_id, teacher FROM reviews WHERE course_id IN (" + placeholders + ")"
    )
    for hit in conn.execute(sql, ids + ids):
        if hit["teacher"]:
            out.setdefault(int(hit["course_id"]), set()).update(_norm_teacher(hit["teacher"]))
    return out


def _rank_rows(conn: sqlite3.Connection, rows: list, profile: dict,
               current_yi: int | None, program_status: str) -> list[dict]:
    candidates = [_row_dict(row) for row in rows]
    preferred_teachers = _as_list(profile.get("preferred_teachers"))
    teachers_by_course = _teacher_map(conn, candidates) if preferred_teachers else {}
    need_terms = _as_list(profile.get("keywords")) + [
        x for x in _as_list(profile.get("interests"))
        if x not in _as_list(profile.get("keywords"))
    ]
    target_term = _canonical_target_term(profile.get("target_term"), current_yi)
    explicit_pref = bool(profile.get("_explicit_preference") or profile.get("workload_preference"))
    explicit_needs = bool(profile.get("_explicit_needs"))
    hard_preferences = set(_as_list(profile.get("_hard_preferences")))
    ranked_candidates = []

    for row in candidates:
        matched_interests, interest_score = _match_need_terms(row, need_terms)
        hard_interest_matches, _ = _match_need_terms(
            row, _as_list(profile.get("interests")),
        )
        course_teachers = teachers_by_course.get(int(row["id"]), set()) if row.get("id") else set()
        matched_teachers = [wanted for wanted in preferred_teachers
                            if any(wanted in actual or actual in wanted for actual in course_teachers)]
        teacher_score = len(matched_teachers) / len(preferred_teachers) if preferred_teachers else 0.0
        pref_score = _preference_score(row, profile)

        # “只要/必须”才把偏好升级为硬条件。无法从现有数据核验时不放宽条件。
        if "interests" in hard_preferences and not hard_interest_matches:
            continue
        if "workload_preference" in hard_preferences and _metric(row, "hw_avg") < 7.5:
            continue
        if "preferred_teachers" in hard_preferences and not matched_teachers:
            continue
        if "target_term" in hard_preferences:
            segments = [s.strip() for s in re.split(",|，|、|/", row.get("program_term") or "") if s.strip()]
            if not target_term or target_term not in segments:
                continue

        weighted: list[tuple[float, float]] = []
        if need_terms:
            weighted.append((interest_score, 0.55))
        if explicit_pref:
            weighted.append((pref_score, 0.30))
        if preferred_teachers:
            weighted.append((teacher_score, 0.15))
        if weighted:
            need_score = sum(v * w for v, w in weighted) / sum(w for _, w in weighted)
        else:
            # GPA 自动画像或均衡缺省只作为弱排序信号。
            need_score = pref_score

        urgency = _term_urgency(row.get("program_term") or "", current_yi, target_term)
        program_fit = {0: 1.0, 1: 0.9, 2: 0.65, 3: 0.25}.get(urgency, 0.25)
        quality = _adjusted_rating(row) / 10.0
        auto_needs = bool(profile.get("_auto_interests"))
        if program_status == "required":
            score = (0.45 * program_fit + 0.35 * need_score + 0.20 * quality
                     if explicit_needs else (
                         0.60 * program_fit + 0.10 * need_score + 0.30 * quality
                         if auto_needs else 0.65 * program_fit + 0.35 * quality
                     ))
        elif program_status == "elective":
            score = (0.30 * program_fit + 0.45 * need_score + 0.25 * quality
                     if explicit_needs else (
                         0.35 * program_fit + 0.20 * need_score + 0.45 * quality
                         if auto_needs else 0.45 * program_fit + 0.55 * quality
                     ))
        else:
            score = 0.65 * need_score + 0.35 * quality if explicit_needs else quality

        row["_rank"] = {
            "score": round(score, 4),
            "program_status": program_status,
            "urgency": _urgency_label(urgency, target_term),
            "urgency_rank": urgency,
            "matched_interests": matched_interests,
            "matched_teachers": matched_teachers,
            "interest_score": round(interest_score, 3),
            "preference_score": round(pref_score, 3),
            "adjusted_rating": round(_adjusted_rating(row), 2),
        }
        ranked_candidates.append(row)

    candidates = ranked_candidates

    if program_status == "required":
        candidates.sort(key=lambda r: (
            r["_rank"]["urgency_rank"], -r["_rank"]["interest_score"],
            -r["_rank"]["score"], -int(r.get("rating_count") or 0),
        ))
    elif program_status == "elective":
        candidates.sort(key=lambda r: (
            -r["_rank"]["score"], r["_rank"]["urgency_rank"],
            -int(r.get("rating_count") or 0),
        ))
    else:
        candidates.sort(key=lambda r: (-r["_rank"]["score"], -int(r.get("rating_count") or 0)))
    return candidates


def _pool_rows(conn: sqlite3.Connection, keywords: list[str], limit: int = 200) -> list:
    """全量评分候选池（真实均分降序），keywords 可选过滤课程名/院系/类型。

    不合并数据适配：同名多页（每师一页）按归一课名去重，保留均分最高页；
    同课多师的完整对比由 analyze_teacher 课程模式跨页聚合提供。"""
    where, params = "r.rating_count > 0", []
    if keywords:
        like = " OR ".join(
            f"({_SQL_NORM_NAME} LIKE ? OR c.dept LIKE ? OR c.course_type LIKE ? "
            f"OR c.course_level LIKE ?)"
            for _ in keywords
        )
        where += f" AND ({like})"
        for k in keywords:
            params += [f"%{_norm_course_name(k)}%", f"%{k}%", f"%{k}%", f"%{k}%"]
    rows = conn.execute(
        f"SELECT c.id, c.name, c.code, c.credit, c.dept, c.course_type, c.course_level, c.icourse_ids, "
        f"r.rating_avg, r.rating_count, r.diff_avg, r.hw_avg, r.score_avg, r.gain_avg "
        f"FROM courses c JOIN course_rates r ON r.course_id = c.id "
        f"WHERE {where} ORDER BY r.rating_avg DESC, r.rating_count DESC LIMIT ?",
        params + [limit],
    ).fetchall()
    seen_names: set[str] = set()
    out = []
    for r in rows:
        nk = _norm_course_name(r["name"])
        if nk in seen_names:
            continue
        seen_names.add(nk)
        out.append(r)
    return out


def _merge_candidate_rows(*pools: list) -> list[dict]:
    """合并聚焦池与宽池，同名课程只保留先出现的高优先候选。"""
    out: list[dict] = []
    seen: set[str] = set()
    for pool in pools:
        for raw in pool:
            row = _row_dict(raw)
            key = _norm_course_name(row.get("name") or "")
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(row)
    return out


def _candidate_pool(conn: sqlite3.Connection, profile: dict,
                    hard_keywords: list[str]) -> tuple[list[dict], bool]:
    """构造候选池：keywords 保持硬限定，其余兴趣只负责聚焦和排序。"""
    if profile.get("_request") is not None:
        from tools.recommendation_catalog import load_discovery_candidates
        rows = load_discovery_candidates(conn, profile["_request"])
        allowed = profile.get("_request_allowed_ids")
        return [r for r in rows if (allowed is None or r["id"] in allowed) and
                (not hard_keywords or bool(_match_need_terms(r, hard_keywords)[0]))], False
    if hard_keywords:
        return [_row_dict(r) for r in _pool_rows(conn, hard_keywords, limit=400)], False
    interests = _as_list(profile.get("interests"))
    focused = _pool_rows(conn, interests, limit=250) if interests else []
    broad = _pool_rows(conn, None, limit=400)
    return _merge_candidate_rows(focused, broad), bool(interests and not focused)


def _rating_label(score: float | None) -> str:
    """评分口径（用户定稿 2026-09-03）：≥8 好评，6~8 中评，5~6 中下，<5 差评（10 分制）。"""
    try:
        s = float(score or 0)
    except (TypeError, ValueError):
        return ""
    if s >= 8:
        return "好评"
    if s >= 6:
        return "中评"
    if s >= 5:
        return "中下"
    return "差评"


_ICOURSE_BASE = "https://icourse.club/course/"
_ICOURSE_HOME = "https://icourse.club/"


def _icourse_url(icourse_id) -> str:
    """评课社区课程页链接（非官方学生社区）；无效 id 返回空。"""
    try:
        return f"{_ICOURSE_BASE}{int(icourse_id)}"
    except (TypeError, ValueError):
        return ""


def _parse_first_icourse_id(icourse_ids) -> int | None:
    """courses.icourse_ids 存储形如 '[1001]' 的 JSON 数组文本，取第一个。"""
    if not icourse_ids:
        return None
    try:
        value = icourse_ids
        if isinstance(value, str):
            value = json.loads(value)
        if isinstance(value, (list, tuple)) and value:
            return int(value[0])
    except (ValueError, TypeError):
        return None
    return None


def _same_name_pages(conn: sqlite3.Connection, name: str) -> dict:
    """同名评课页概况（2026-09-22）。

    评课社区一门课通常有**多个页面**（每位老师/每个班次一页；有的页不标注老师），
    分数差异可能很大（实测「量子物理」30 页 / 区间 1.5~10.0）。工具返回的头号分数取自
    其中一页，用户看到单一数字会以为"这门课就是这个分"，所以这里如实给出：
    页数、参与统计的页数、分数区间、以及"本分数取自哪一页"。
    """
    key = _norm_course_name(name or "")
    if not key:
        return {}
    try:
        rows = conn.execute(
            "SELECT c.code, r.rating_avg, r.rating_count FROM courses c "
            "JOIN course_rates r ON r.course_id = c.id "
            f"WHERE {_SQL_NORM_NAME} = ? AND r.rating_count > 0",
            (key,),
        ).fetchall()
    except sqlite3.Error:
        return {}
    # 兼容未设 row_factory=Row 的连接（脚本/测试可能直接 sqlite3.connect）
    rows = [
        dict(r) if hasattr(r, "keys")
        else {"code": r[0], "rating_avg": r[1], "rating_count": r[2]}
        for r in rows
    ]
    if len(rows) < 2:
        return {"same_name_pages": len(rows)} if rows else {}
    scored = [r for r in rows if (r["rating_count"] or 0) >= _MIN_CODE_SAMPLE]
    basis = scored or rows
    return {
        "same_name_pages": len(rows),
        "same_name_scored_pages": len(scored),
        "score_range": f"{min(r['rating_avg'] for r in basis):.1f}~{max(r['rating_avg'] for r in basis):.1f}",
    }


def _build_item(conn: sqlite3.Connection, row, profile: dict) -> dict:
    """由课程行构建完整推荐条目（字段与旧实现一致）。
    row 需含 id/name/code/credit/dept/course_type/rating_avg/rating_count。
    评论数：单师 6 条；多师时每师最多 3 条、跨师封顶 6；追问详情用 get_course_reviews。"""
    row = _row_dict(row)
    cid = row["id"]
    dims = _dims_info(conn, cid)
    teachers = _teacher_cells(conn, cid)
    multi = len(teachers) > 1
    if multi:  # 同课多师: 每师最多 3 条, 总量封顶 6（评课详情追问走 get_course_reviews）
        reviews = []
        for t in teachers:
            reviews.extend(_top_reviews(conn, cid, t["name"], limit=3, content_limit=700))
        reviews = reviews[:6]
    else:
        reviews = _top_reviews(conn, cid, limit=6, content_limit=700)
    if row.get("program_name"):
        program_hint = {
            "required": row.get("program_required") or "",
            "term": row.get("program_term") or "",
            "category": row.get("program_category") or "",
            "program": row.get("program_name") or "",
            "grade": row.get("program_grade") or "",
            "source": row.get("program_source") or "local",
        }
    else:
        program_hint = _program_hint(conn, profile.get("major"), cid, profile.get("grade"))
    rank = dict(row.get("_rank") or {})
    community_url = _icourse_url(_parse_first_icourse_id(row.get("icourse_ids")))
    if not community_url:
        # program 聚合查询不带 icourse_ids 时从评论行回填（reviews 必带 icourse_id）
        for rv in reviews:
            if rv.get("url"):
                community_url = rv["url"]
                break
    item = {
        "id": cid,
        "name": row["name"],
        "code": row["code"],
        "credit": row["credit"],
        "dept": row["dept"],
        "course_type": row["course_type"],
        "rating_avg": round(row["rating_avg"], 1),
        "rating_label": _rating_label(row["rating_avg"]),
        "community_url": community_url,
        "rate_count": row["rating_count"],
        "dims": dims,
        "teachers": teachers,
        "multi_teacher": multi,
        "terms": _recent_terms(conn, cid),
        "top_reviews": reviews,
        "program_hint": program_hint,
        "recommendation_score": rank.get("score"),
        "match": {k: v for k, v in rank.items() if k != "urgency_rank"},
    }
    # 同名多页披露（2026-09-22）：让"这门课多少分"有个来处，并给同学下钻的方向
    pages = _same_name_pages(conn, row["name"])
    item.update(pages)
    if pages.get("same_name_pages", 0) > 1:
        who = "、".join(t["name"] for t in teachers[:3]) or "该页未标注教师"
        item["page_note"] = (
            f"本分数只代表「{row['name']}」在评课社区的一个页面（{who}，{row['rating_count']} 条），"
            f"该课同名共 {pages['same_name_pages']} 页、各页分数区间 {pages.get('score_range', '—')}，"
            f"差异主要来自任课老师/班次"
        )
    item["reasons"] = _generate_reason(conn, item, profile, rank, program_hint)
    return item


_RATED_SELECT = (
    "c.id, c.name, c.code, c.credit, c.dept, c.course_type, c.course_level, c.icourse_ids, "
    "r.rating_avg, r.rating_count, r.diff_avg, r.hw_avg, r.score_avg, r.gain_avg"
)


def _dedupe_rows(rows: list[dict]) -> list[dict]:
    """同名多个评课页只保留样本量较大的一个；必修身份优先于选修身份。"""
    best: dict[str, dict] = {}
    for raw in rows:
        row = _row_dict(raw)
        key = _norm_course_name(row.get("name") or "")
        old = best.get(key)
        if old is None:
            best[key] = row
            continue
        old_required = old.get("program_required") == "必修"
        new_required = row.get("program_required") == "必修"
        if new_required and not old_required:
            best[key] = row
        elif new_required == old_required and int(row.get("rating_count") or 0) > int(old.get("rating_count") or 0):
            best[key] = row
    return list(best.values())


def _load_local_program_rows(conn: sqlite3.Connection, prog_id: int,
                             prog_name: str) -> tuple[list[dict], int, list[str]]:
    meta = conn.execute("SELECT grade FROM programs WHERE id=?", (prog_id,)).fetchone()
    grade = meta["grade"] if meta else ""
    rows = conn.execute(
        f"SELECT {_RATED_SELECT}, pc.required AS program_required, pc.term AS program_term, "
        "pc.category AS program_category FROM program_courses pc "
        "JOIN courses c ON c.id=pc.course_id JOIN course_rates r ON r.course_id=c.id "
        "WHERE pc.program_id=? AND pc.course_id IS NOT NULL",
        (prog_id,),
    ).fetchall()
    out = []
    for raw in rows:
        row = _row_dict(raw)
        row.update({"program_name": prog_name, "program_grade": grade, "program_source": "generic"})
        out.append(row)
    all_rows = conn.execute(
        "SELECT code, name, required, credit, category, term FROM program_courses WHERE program_id=?",
        (prog_id,),
    ).fetchall()
    rated = {_norm_course_name(r.get("name") or "") for r in out}
    # 2026-09-22：unmatched 由"课程名列表"升级为"课程行 dict 列表"（带学分/学期/类别），
    # 供空池兜底按学期列出方案课程；调用方只用 len()/真值，语义不变。
    unmatched = [
        {
            "code": r["code"], "name": r["name"], "credit": r["credit"],
            "term": r["term"], "category": r["category"], "required": r["required"],
        }
        for r in all_rows if _norm_course_name(r["name"] or "") not in rated
    ]
    return _dedupe_rows(out), len(all_rows), unmatched


# 方案课程号是**教务前缀码**（"011145"），评课库里却可能存在同名残缺行（"011145", n=1）
# 或完整码行（"01114501" / "01114502"）。单条样本的残缺行不足以代表整门课：
# 2026-09-22 实测「计算机组成原理」被判成 1.0 分（n=1），真实页是 8.0/52 与 9.4/31。
_MIN_CODE_SAMPLE = 3


def _find_rated_course(conn: sqlite3.Connection, course: dict) -> dict | None:
    """把方案课程行映射到评课库行（样本量优先，2026-09-22 修"前缀码命中残缺行"）。

    顺序：
      ① 课程号精确命中且样本量 ≥ `_MIN_CODE_SAMPLE`；
      ② 方案课程号作**前缀** + 同名，取样本量最大者（教务 6 位码 ↔ 评课 9 位码）；
      ③ 同名取样本量最大者（原逻辑兜底；足以避开 n=1 的残缺行）。
    """
    row = None
    code = str(course.get("code") or "").strip()
    name_key = _norm_course_name(course.get("name") or "")
    if code:
        row = conn.execute(
            f"SELECT {_RATED_SELECT} FROM courses c JOIN course_rates r ON r.course_id=c.id "
            "WHERE UPPER(c.code)=UPPER(?) AND r.rating_count >= ? "
            "ORDER BY r.rating_count DESC LIMIT 1",
            (code, _MIN_CODE_SAMPLE),
        ).fetchone()
        if row is None and name_key and len(code) >= 4:
            row = conn.execute(
                f"SELECT {_RATED_SELECT} FROM courses c JOIN course_rates r ON r.course_id=c.id "
                f"WHERE UPPER(c.code) LIKE UPPER(?) AND {_SQL_NORM_NAME}=? "
                "AND r.rating_count >= ? ORDER BY r.rating_count DESC LIMIT 1",
                (code + "%", name_key, _MIN_CODE_SAMPLE),
            ).fetchone()
    if row is None and name_key:
        row = conn.execute(
            f"SELECT {_RATED_SELECT} FROM courses c JOIN course_rates r ON r.course_id=c.id "
            f"WHERE {_SQL_NORM_NAME}=? ORDER BY r.rating_count DESC LIMIT 1",
            (name_key,),
        ).fetchone()
    return _row_dict(row) if row is not None else None


def _load_personal_program_rows(conn: sqlite3.Connection, personal_tree) \
        -> tuple[list[dict], int, list[str]]:
    from tools.program_tools import _parse_tree

    courses = _parse_tree(personal_tree) if personal_tree else []
    out = []
    unmatched = []
    for course in courses:
        row = _find_rated_course(conn, course)
        if row is None:
            # 同 _load_local_program_rows：保留学分/学期/类别，供空池兜底按学期展示
            unmatched.append({
                "code": course.get("code") or "",
                "name": course.get("name") or course.get("code") or "未命名课程",
                "credit": course.get("credit"),
                "term": course.get("term") or "",
                "category": course.get("category") or "",
                "required": course.get("required") or "",
            })
            continue
        row.update({
            "program_required": course.get("required") or "",
            "program_term": course.get("term") or "",
            "program_category": course.get("category") or "",
            "program_name": "个人培养方案",
            "program_grade": "",
            "program_source": "personal",
        })
        out.append(row)
    return _dedupe_rows(out), len(courses), unmatched


def _split_targets(max_results: int, profile: dict) -> tuple[int, int]:
    """根据用户明确课程范围分配必修/非必修名额；明确需求时给选修更多空间。"""
    scope = profile.get("course_scope") or "all"
    if scope in {"elective", "general"}:
        return 0, max_results
    if scope == "required":
        return max_results, 0
    if max_results <= 1:
        return max_results, 0
    ratio = 0.4 if profile.get("_explicit_needs") else 0.6
    req = max(1, int(round(max_results * ratio)))
    return req, max_results - req


# 课程简称 → 全称(指定课程直查用; 与 analyze_teacher 双参数别名一致)
_COURSE_ALIAS = {
    "数分": "数学分析", "线代": "线性代数", "概统": "概率论与数理统计",
    "高数": "高等数学", "大物": "大学物理", "大英": "大学英语",
}

# 课程名尾部的系列后缀: 括号段((B1)/(H)/(2))、罗马数字(I/II/III)、阿拉伯数字(1/2)
_SERIES_TAIL_RE = re.compile(r"(?:[（(][^（()）]*[）)]|[IVXⅠⅡⅢⅣⅤ]+|\d+)$")


def _strip_series_tail(name: str) -> str:
    """去掉课程名尾部的系列后缀(循环剥离, 支持组合):
    '数学分析(B1)'→'数学分析'、'图论(H)'→'图论'、'散打II'→'散打'、'数学分析(2)'→'数学分析';
    无系列后缀的课('代数图论'/'图论与组合'/'大学英语')原样返回。"""
    cur = name.strip()
    while True:
        nxt = _SERIES_TAIL_RE.sub("", cur)
        if nxt == cur:
            return cur
        cur = nxt


_SELECT_EXACT_COLS = (
    "SELECT c.name, c.id, c.code, c.credit, c.dept, c.rating_avg, c.rate_count, "
    "GROUP_CONCAT(t.name, ', ') AS teacher_names "
    "FROM courses c LEFT JOIN course_teachers ct ON ct.course_id = c.id "
    "LEFT JOIN teachers t ON t.id = ct.teacher_id "
)


def _exact_course_rows(conn: sqlite3.Connection, c_key: str) -> list[sqlite3.Row]:
    """指定课程直查行集: 完全同名全部班级 + 同系列班型合并。

    完全同名命中后不能短路——会丢掉系列班型('散打'命中后散打I/II 不返回);
    因此再查 LIKE, 只并入「去掉尾部系列后缀后与课程名相同」的班
    ('散打I'→散打,'图论(H)'→图论), 前缀不同的近似课('代数图论'/'数理逻辑与图论')不混入。
    按样本量降序, 完全同名班在前。"""
    rows = conn.execute(
        _SELECT_EXACT_COLS + f"WHERE {_SQL_NORM_NAME} = ? GROUP BY c.id ORDER BY c.rate_count DESC",
        (c_key,),
    ).fetchall()
    seen = {row["id"] for row in rows}
    merged = list(rows)
    fuzzy = conn.execute(
        _SELECT_EXACT_COLS + f"WHERE {_SQL_NORM_NAME} LIKE ? GROUP BY c.id ORDER BY c.rate_count DESC",
        (f"%{c_key}%",),
    ).fetchall()
    for row in fuzzy:
        if row["id"] in seen:
            continue
        if _norm_course_name(_strip_series_tail(row["name"])) == c_key:
            merged.append(row)
            seen.add(row["id"])
    return merged


def _prefix_course_names(conn: sqlite3.Connection, key: str) -> list[str]:
    """库内以 key 为前缀的**不同课程名**（归一化后比较，最多返回 8 个）。

    2026-09-22：用户实测「计算系统概论」在评课库里叫「计算系统概论A」——指定课程直查按精确名匹配
    找不到就退化成"单门课一行"，只显示一个老师。这里用来判断"是不是只有一个库内名字对得上"：
    只有 1 个才敢按它列全部班；≥2 个（如「电磁学」对应 电磁学A/B/C/(H)/电磁学）视为有歧义，不猜。
    """
    if len(key) < 3:
        return []
    try:
        rows = conn.execute(
            f"SELECT DISTINCT c.name FROM courses c WHERE {_SQL_NORM_NAME} LIKE ? LIMIT 20",
            (key + "%",),
        ).fetchall()
    except sqlite3.Error:
        return []
    names: list[str] = []
    for row in rows:
        name = row["name"] if hasattr(row, "keys") else row[0]
        norm = _norm_course_name(name or "")
        if norm and norm != key and norm.startswith(key) and name not in names:
            names.append(name)
    return names


def _recommend_exact_course(conn: sqlite3.Connection, keywords: list[str],
                            max_results: int) -> dict | None:
    """指定课程直查: 返回该课程全部班级(合教组合整体展示), 不套培养方案。

    任一关键词命中课程 → 直查结果(source="exact_course");
    全部未命中 → None(调用方回退培养方案推荐)。
    简称先展开("数分"→"数学分析"), 优先完全同名, 再模糊匹配。
    """
    for kw in keywords:
        c_key = _norm_course_name(kw)
        for alias, full in _COURSE_ALIAS.items():
            c_key = c_key.replace(alias, full)
        matched_name = ""
        rows = _exact_course_rows(conn, c_key)
        if not rows:
            # 2026-09-22：教务/口头的课名常是评课库名字的前缀（「计算系统概论」↔「计算系统概论A」）。
            # 恰好只有一个库内名字以它开头时，按那个名字列全部班；多于一个则视为有歧义，不猜。
            candidates = _prefix_course_names(conn, c_key)
            if len(candidates) == 1:
                matched_name = candidates[0]
                rows = _exact_course_rows(conn, _norm_course_name(matched_name))
        if not rows:
            continue  # 该关键词未命中课程, 试下一个
        # 2026-09-22 修「未知老师 + 评分极低」（用户 09-21 实测「线性代数课程推荐」）：
        # ① 0 条样本的行不进评分表 —— 此前被渲染成「未知 | 0.0分·0条」，读起来像是"这课 0 分"，
        #    其实是"没有任何评课数据"；改为单独计数并在 limitations 里说明。
        # ② 样本量 < `_MIN_CODE_SAMPLE` 的行排到最后并标注 —— 避免「1 条 10.0 分」被当成强信号，
        #    也避免两条 1 条样本的裸「线性代数」排在 92 条样本的班级前面。
        # ③ 评课页连教师都没标注、样本又极少（< _MIN_CODE_SAMPLE）的行同样是噪声页：
        #    用户看到的就是「未知 | 10.0分·1条」，既不认识也无可参考性 —— 单独计数、不入表。
        def _teacher_text(row) -> str:
            return (row["teacher_names"] or "").strip()

        unrated_count = sum(1 for row in rows if not (row["rate_count"] or 0))
        unlabeled_count = sum(
            1 for row in rows
            if (row["rate_count"] or 0) > 0
            and (row["rate_count"] or 0) < _MIN_CODE_SAMPLE
            and not _teacher_text(row)
        )
        rated_rows = [
            row for row in rows
            if (row["rate_count"] or 0)
            and not ((row["rate_count"] or 0) < _MIN_CODE_SAMPLE and not _teacher_text(row))
        ]
        ordered_rows = ([row for row in rated_rows if (row["rate_count"] or 0) >= _MIN_CODE_SAMPLE]
                        + [row for row in rated_rows if (row["rate_count"] or 0) < _MIN_CODE_SAMPLE])
        items = []
        for row in ordered_rows:  # 指定课程直查必须列全所有班级, 不受 max_results 截断
            # 班级多时每班仅带 1 条评论, 保证 LLM 输出预算内能列全所有班级
            reviews = _top_reviews(conn, row["id"], limit=1, content_limit=700)
            teachers = row["teacher_names"] or ""
            community_url = ""
            for rv in reviews:
                if rv.get("url"):
                    community_url = rv["url"]
                    break
            count = row["rate_count"] or 0
            item = {
                "name": row["name"],
                "code": row["code"] or "",
                "credit": row["credit"],
                "dept": row["dept"] or "",
                "rating_avg": round(row["rating_avg"], 1) if row["rating_avg"] is not None else None,
                "rating_label": _rating_label(row["rating_avg"]),
                "community_url": community_url,
                "rate_count": count,
                "teachers": [{"name": t.strip()} for t in teachers.split(",") if t.strip()],
                "top_reviews": reviews,
                "reasons": ["指定课程直查: 该课程全部班级(第三方评课数据, 仅供参考)"],
            }
            if count < _MIN_CODE_SAMPLE:
                # 明确标注小样本，别让上层按"给分好/差"下结论
                item["sample_note"] = f"样本量少（仅 {count} 条），参考价值有限"
                item["reasons"].append("该班级评课样本量少、评分波动大，不建议据此判断给分或难度")
            items.append(item)
        result = {
            "recommendations": items,
            "groups": {"required": items},
            "progress": None,
            "total_candidates": len(rows),
            "filtered_count": len(items),
            "keyword_fallback": False,
            "program_context": None,
            "source": "exact_course",
            "limitations": [],
        }
        if matched_name:
            # 名字映射要如实告知，避免同学以为"只有这一个老师/这一门课"
            result["matched_course_name"] = matched_name
            result["limitations"].append(
                f"评课库里这门课的名字是「{matched_name}」（你说的「{kw}」是简称），以上是该课程的全部班级。"
            )
        if unrated_count:
            result["unrated_class_count"] = unrated_count
            result["limitations"].append(
                f"另有 {unrated_count} 个班级在评课社区没有任何评课数据，未列入评分表"
                "（班级本身存在，是否开课请在教务系统核对）。"
            )
        if unlabeled_count:
            result["unlabeled_class_count"] = unlabeled_count
            result["limitations"].append(
                f"另有 {unlabeled_count} 个评课页既没有标注教师、样本又不足 {_MIN_CODE_SAMPLE} 条，"
                "未列入评分表（无法归属到具体老师，参考价值有限）。"
            )
        if any((row["rate_count"] or 0) < _MIN_CODE_SAMPLE for row in rated_rows):
            result["limitations"].append(
                "样本量少于 3 条的班级已排在最后并标注；它们评分波动大，不建议据此比较给分。"
            )
        return result
    return None


def _recommend_flat(conn: sqlite3.Connection, profile: dict, keywords: list[str],
                    max_results: int, taken: set[str]) -> dict:
    """无方案命中：按用户需求 + 可靠度排序，并明确标记为无方案降级。"""
    scope = profile.get("course_scope") or "all"
    if scope in {"required", "elective"} or (profile.get("_request") or {}).get("program_only"):
        return {
            "recommendations": [], "groups": None, "progress": None,
            "total_candidates": 0, "filtered_count": 0, "keyword_fallback": False,
            "need_fallback": False, "scope_unavailable": "program_only" if (profile.get("_request") or {}).get("program_only") else scope,
            "program_context": {
                "matched": False, "source": "unavailable", "name": None,
                "taken_courses_known": bool(profile.get("_taken_known")),
            },
        }
    rows, need_fallback = _candidate_pool(conn, profile, keywords)
    filtered = [_row_dict(r) for r in rows
                if _norm_course_name(r["name"]) not in taken and _matches_scope(_row_dict(r), scope)]
    ranked = _rank_rows(conn, filtered, profile, profile.get("current_year_index"), "unscoped")
    if profile.get("_explicit_interests") and not any(
        row.get("_rank", {}).get("matched_interests") for row in ranked
    ):
        need_fallback = True
    items = [_build_item(conn, row, profile) for row in ranked[:max_results]]
    return {
        "recommendations": items,
        "groups": None,
        "progress": None,
        "total_candidates": len(ranked),
        "filtered_count": len(items),
        "keyword_fallback": False,
        "need_fallback": need_fallback,
        "program_context": {
            "matched": False,
            "source": "unavailable",
            "name": None,
            "taken_courses_known": bool(profile.get("_taken_known")),
        },
    }


def _recommend_grouped(conn: sqlite3.Connection, profile: dict, keywords: list[str],
                       max_results: int, taken: set[str], current_yi: int | None,
                       program_rows: list[dict], program_name: str,
                       program_source: str, program_total: int,
                       unmatched: list[str]) -> dict:
    """培养方案内必修/选修先分层，再用本轮明确需求和可靠评分排序。"""
    scope = profile.get("course_scope") or "all"

    def _hard_match(row: dict) -> bool:
        allowed = profile.get("_request_allowed_ids")
        return (allowed is None or row["id"] in allowed) and (not keywords or bool(_match_need_terms(row, keywords)[0]))

    available = [row for row in program_rows
                 if _norm_course_name(row.get("name") or "") not in taken and _hard_match(row)]
    req_rows = [row for row in available if row.get("program_required") == "必修"] \
        if scope in {"all", "required"} else []
    elec_rows = [row for row in available if row.get("program_required") != "必修"
                 and _matches_scope(row, scope)] if scope in {"all", "elective", "general"} else []
    ranked_required = _rank_rows(conn, req_rows, profile, current_yi, "required")
    ranked_elective = _rank_rows(conn, elec_rows, profile, current_yi, "elective")

    program_names = {_norm_course_name(row.get("name") or "") for row in program_rows}
    allow_exploratory = bool(profile.get("_explicit_interests")) and scope in {"all", "general"} and not (profile.get("_request") or {}).get("program_only")
    pool, need_fallback = _candidate_pool(conn, profile, keywords) if allow_exploratory else ([], False)
    outside_rows = []
    for raw in pool:
        row = _row_dict(raw)
        name = _norm_course_name(row.get("name") or "")
        if name in taken or name in program_names or not _matches_scope(row, scope):
            continue
        outside_rows.append(row)
    ranked_outside = _rank_rows(conn, outside_rows, profile, current_yi, "outside")
    # 方向补充必须真的命中本轮明确方向；不匹配的课不能仅凭高分进入该组。
    ranked_outside = [row for row in ranked_outside
                      if row.get("_rank", {}).get("matched_interests")]
    if profile.get("_explicit_interests"):
        need_fallback = not any(
            row.get("_rank", {}).get("matched_interests")
            for row in (ranked_required + ranked_elective + ranked_outside)
        )

    req_target, nonreq_target = _split_targets(max_results, profile)
    req_sel_rows = ranked_required[:req_target]
    nonreq_target += max(req_target - len(req_sel_rows), 0)

    need_terms = keywords or _as_list(profile.get("interests"))
    outside_target = 0
    if ranked_outside and nonreq_target:
        if need_terms:
            outside_target = min(max(1, round(nonreq_target * 0.35)), nonreq_target)
        elif len(ranked_elective) < nonreq_target:
            outside_target = min(nonreq_target - len(ranked_elective), len(ranked_outside))
    elec_target = max(nonreq_target - outside_target, 0)
    elec_sel_rows = ranked_elective[:elec_target]
    outside_target += max(elec_target - len(elec_sel_rows), 0)
    outside_sel_rows = ranked_outside[:outside_target]
    if len(outside_sel_rows) < outside_target:
        extra = outside_target - len(outside_sel_rows)
        elec_sel_rows.extend(ranked_elective[len(elec_sel_rows):len(elec_sel_rows) + extra])

    # 若非必修候选不足，通用/必修请求可继续补充必修；明确只要选修时不越过用户范围。
    selected_count = len(req_sel_rows) + len(elec_sel_rows) + len(outside_sel_rows)
    if selected_count < max_results and scope not in {"elective", "general"}:
        need = max_results - selected_count
        req_sel_rows.extend(ranked_required[len(req_sel_rows):len(req_sel_rows) + need])

    required = [_build_item(conn, row, profile) for row in req_sel_rows]
    elective = [_build_item(conn, row, profile) for row in elec_sel_rows]
    exploratory = [_build_item(conn, row, profile) for row in outside_sel_rows]

    progress = None
    if profile.get("_taken_known"):
        required_all = [row for row in program_rows if row.get("program_required") == "必修"]
        taken_required = [row for row in required_all
                          if _norm_course_name(row.get("name") or "") in taken]
        progress = {
            "required_taken": len(taken_required),
            "required_total": len(required_all),
            "required_remaining": len(required_all) - len(taken_required),
            "credits_taken": round(sum(float(row.get("credit") or 0) for row in taken_required), 1),
        }

    recommendations = required + elective + exploratory
    return {
        "recommendations": recommendations,
        "groups": {"required": required, "elective": elective, "exploratory": exploratory},
        "progress": progress,
        "total_candidates": len(ranked_required) + len(ranked_elective) + len(ranked_outside),
        "filtered_count": len(recommendations),
        "keyword_fallback": False,
        "need_fallback": need_fallback,
        "program_context": {
            "matched": True,
            "source": program_source,
            "name": program_name,
            "course_count": program_total,
            "rated_course_count": len(program_rows),
            "unrated_course_count": len(unmatched),
            "taken_courses_known": bool(profile.get("_taken_known")),
            "target_term": _canonical_target_term(profile.get("target_term"), current_yi),
        },
    }


# ───────────────────────── 工具 ─────────────────────────

@tool
def collect_preferences() -> dict:
    """
    启动偏好收集对话。返回当前已收集的偏好。
    实际的多轮对话由Agent通过自然语言完成，此Tool仅用于标记状态。

    Returns:
        {"status": "collecting", "collected_fields": [...], "remaining_fields": [...], "current_profile": {...}}
    """
    profile = get_profile()
    all_fields = ["major", "grade", "interests", "preference_type", "target_gpa"]
    collected = list(profile.keys())
    remaining = [f for f in all_fields if f not in profile]
    return {
        "status": "collecting" if remaining else "ready",
        "collected_fields": collected,
        "remaining_fields": remaining,
        "current_profile": profile,
    }


def _recommend_discovery_request(request: dict, profile: dict, max_results: int,
                                 personal_tree=None) -> dict:
    from tools.recommendation_catalog import load_discovery_candidates, rank_discovery_candidates, _matches_domain
    from tools.recommendation_evidence import get_evidence_index
    conn = _cdb()
    try:
        names = _as_list(request.get("course_names"))
        if names:
            exact = _recommend_exact_course(conn, names, max_results)
            if exact is not None:
                exact.update(mode="discovery", source_label="评课社区历史评价")
                return exact
            return {"mode": "discovery", "recommendations": [], "groups": None,
                    "total_candidates": 0, "limitations": ["指定课程未命中，未放宽课程范围。"]}
        rows = load_discovery_candidates(conn, request)
        total = len(rows)
        taken = {_norm_course_name(x) for x in profile.get("taken_courses") or []}
        rows = [r for r in rows if _norm_course_name(r["name"]) not in taken]
        program_rows = []
        known_program = False
        if personal_tree is not None:
            program_rows, count, _ = _load_personal_program_rows(conn, personal_tree)
            known_program = bool(count)
        elif request.get("program_only") or request.get("required_status") == "required":
            pid, pname = _resolve_program(conn, profile.get("major"), profile.get("grade"))
            if pid is not None:
                program_rows, count, _ = _load_local_program_rows(conn, pid, pname)
                known_program = bool(count)
        program = {_norm_course_name(r["name"]): r for r in program_rows}
        filtered = []
        for row in rows:
            pr = program.get(_norm_course_name(row['name']))
            status = request.get('required_status')
            if (request.get('program_only') or status == 'required') and not pr:
                continue
            if status == 'elective' and not pr and not request.get('program_only'):
                categories = row['classification']['categories']
                if not any(x in categories for x in ('general', 'extension', 'arts', 'culture', 'humanities', 'social_science')) or 'foundation' in categories or 'professional' in categories:
                    continue
            if status in ('required', 'elective') and pr:
                required = str((pr or {}).get('program_required') or (pr or {}).get('required') or '')
                if ('必修' in required) != (status == 'required'):
                    continue
            row['program_relation'] = 'in_program' if pr else ('outside_program' if known_program else 'unknown')
            filtered.append(row)
        evidence = get_evidence_index(conn)
        for row in filtered:
            row['evidence_summary'] = evidence.get(row['id'], {})
        ranked = rank_discovery_candidates(filtered, request, profile)
        items = []
        for row in ranked[:max_results]:
            item = _build_item(conn, row, {'preference_type': 'balanced'})
            item.update({k: row[k] for k in ('selected_page_id', 'alternative_pages', 'evidence_summary', 'availability_status', 'program_relation', 'classification')})
            reasons = []
            preferences = request.get('preferences') or {}
            for field, label in (('workload', '作业负担'), ('difficulty', '难度'), ('grading', '给分')):
                e = row['evidence_summary'].get(field) or {}
                if preferences.get(field) not in (None, '', 'any') and e.get('mean') is not None:
                    reasons.append(f"该教师页历史{label}维度 {e['mean']:.1f}/10（{e.get('sample_count', 0)} 条；高分分别表示作业较少、较易或给分较好）。")
            matched_domains = [x for x in request.get('domains', []) if _matches_domain(row, x)]
            if matched_domains:
                reasons.append('课程名或开课单位的领域线索：' + '、'.join(matched_domains) + '；不等同官方通识学分认定。')
            if not reasons:
                reasons.append(f"该页历史评分 {row['rating_avg']:.1f}/10（{row['rating_count']} 条），按样本可靠度调整后排序。")
            reasons.extend(row['_rank'].get('uncertainty_notes') or [])
            item['reasons'] = reasons
            item['source_label'] = '评课社区历史评价'
            item['eligibility_status'] = 'unknown'
            if row['classification']['eligibility'] == 'graduate_only_historical':
                item['eligibility_note'] = '来源元数据标为研究生课程，不能确认本科生可选。'
                item['reasons'].append(item['eligibility_note'])
            items.append(item)
        limitations = ['历史评课不能确认本学期开课、选课资格或个人毕业学分认定。']
        if len(ranked) < len(filtered) and request.get('hard_fields'):
            limitations.append('部分页面缺少硬条件的可核验证据或不符合条件，未放宽这些条件。')
        if request.get('program_only') and not known_program:
            limitations.append('未取得可用培养方案，无法核验方案内范围；本次未扩大到全校候选。')
        return {'mode': 'discovery', 'recommendations': items, 'groups': None,
                'progress': None, 'total_candidates': total, 'filtered_count': len(filtered),
                'scope_unavailable': 'program_only' if request.get('program_only') and not known_program else None,
                'source_label': '评课社区历史评价', 'range_label': '全校公开评课范围',
                'program_context': {'matched': known_program}, 'limitations': limitations,
                'profile_note': {'source': 'explicit', 'auto': False, 'needs': request},
                'keyword_fallback': False}
    finally:
        conn.close()


@tool
def recommend_courses(profile: dict | None = None, major: str | None = None,
                      grade: str | None = None, interests: list[str] | str | None = None,
                      preference_type: str | None = None, preference: str | None = None,
                      keywords: list[str] | str | None = None, max_results: int = 10,
                      taken_courses: list[str] | None = None,
                      current_year_index: int | None = None,
                      current_term: str | None = None,
                      gpa: float | None = None,
                      workload_preference: str | None = None,
                      course_scope: str | None = None,
                      preferred_teachers: list[str] | str | None = None,
                      target_term: str | None = None,
                      personal_tree: dict | list | None = None,
                      request: dict | None = None) -> dict:
    """
    按 request 区分公开课程发现与培养方案规划。discovery 从全部公开有评分教师页
    按本轮偏好和证据排序，再聚合同课；专业身份不会自动缩小公开候选范围，默认5门。
    program_plan 保留培养方案必修/选修规划；明确 program_only 且方案不可用时返回空结果。
    具体 course_names 仍进入完整班级对比。历史评价不能证明当前开课、资格或学分认定。
    未传 request 的旧调用保留原 profile、范围参数与方案分组兼容行为。

    评分口径（rating_label 随每门课返回）：≥8 好评，6~8 中评，5~6 中下，<5 差评；
    每门课附 3 条代表性评论；用户追问更多评论时调用 get_course_reviews（可取 6~20 条）。

    Args:
        request: 可选结构化需求：mode=discovery|program_plan|unspecified、program_only、
            categories/excluded_categories、domains/excluded_domains、required_status、course_names、
            preferences、hard_fields、explicit_fields。硬偏好路径可为 preferences.teachers 等；
            未知硬证据不视为满足，软偏好未知保留并标注。无任务偏好时由调用层先澄清。
        profile: 用户画像, 格式: {"major": "计算机科学", "grade": "大二",
            "interests": ["人工智能", "数学"], "preference_type": "easy_grade|learn_hard|balanced",
            "max_results": 10, "taken_courses": [...], "current_year_index": 3}；
            也可省略 profile 直接用下面的顶层参数
        major: 专业名（可选，如 "计算机科学"）
        grade: 年级（可选，如 "大二"、"2024级"）
        interests: 兴趣方向（可选，列表或单个字符串，如 ["人工智能", "数学"]）
        preference_type: 偏好类型（可选，easy_grade=冲分保绩/learn_hard=硬核学习/balanced=均衡）
        preference: 中文偏好描述（可选，如 "给分好""不点名""任务少"→冲分保绩，"硬核""学东西"→硬核学习）
        keywords: 限定候选范围的关键词（可选，如 ["数学分析"]，匹配课程名/院系/类型；
            不要用“给分好”“不点名”这类偏好词）
        max_results: 返回条数（默认 10；明确用户需求时约 4 必修 + 6 非必修）
        taken_courses: 已修课程名列表（可选，登录后由上层从成绩单读取传入；
            None 表示未知，不会声称课程是“未修缺口”）
        current_year_index: 当前学年（可选，1=大一，2=大二…）；None 时按 profile.grade
            推算（"大二"→2；"2024级"→当前日期所在学年）
        current_term: 当前学期标识（可选，如 "2026秋"）；None 时由当前日期推断
        gpa: 4.3 制 GPA（可选，登录用户由上层从成绩单计算注入）；未显式指定
            preference_type 时按 GPA 自动推断画像（≥3.7 硬核 / ≤2.7 冲分 / 其余均衡）
        workload_preference: 工作量偏好（low=低负担）
        course_scope: all|required|elective|general（全部/必修/选修/通识）
        preferred_teachers: 偏好的教师姓名列表
        target_term: 目标方案学期，如 2秋、大二上、下学期
        personal_tree: 登录用户的个人培养方案树；有数据时优先于本地通用方案

    Returns:
        {"recommendations": [...], "groups": {"required": [...], "elective": [...],
          "exploratory": [...]},
         "progress": {"required_taken", "required_total", "credits_taken"},
         "total_candidates": N, "filtered_count": N, "profile_note": {...}, "keyword_fallback": bool}
        每门课: {name, code, credit, dept, rating_avg, rate_count, dims, teachers,
                 terms, top_reviews, program_hint, reasons}
        recommendations = 必修 + 方案内选修 + 方向补充拼接；无方案时 groups 为 None。
    """
    if request is not None:
        request = dict(request)
        request_profile = dict(profile or {})
        for key, value in (("major", major), ("grade", grade), ("taken_courses", taken_courses)):
            if value is not None:
                request_profile[key] = value
        if request.get("mode") != "program_plan":
            if not request.get("domains") and not request.get("excluded_domains"):
                terms = _as_list(interests)
                if not terms and not request_profile.get("_auto_interests"):
                    terms = _as_list(request_profile.get("interests"))
                if terms:
                    request["domains"] = terms
                    # A request without hard_fields historically treats domains as a filter.
                    request.setdefault("hard_fields", [])
            return _recommend_discovery_request(request, request_profile,
                min(max(int(request_profile.get("max_results") or (5 if max_results == 10 else max_results)), 1), 20), personal_tree)
        if max_results == 10:
            max_results = 5
        status = request.get("required_status")
        if status in ("required", "elective"):
            course_scope = status
        preferences = request.get("preferences") or {}
        workload_preference = preferences.get("workload", workload_preference)
        preferred_teachers = preferences.get("teachers", preferred_teachers)
        target_term = preferences.get("target_term", target_term)
        if request.get("course_names"):
            keywords = request["course_names"]
    # 宽容参数：顶层显式参数覆盖 profile 中的缺省值，避免旧画像盖过用户本轮表达。
    p = dict(profile or {})
    if major is not None:
        p["major"] = major
    if grade is not None:
        p["grade"] = grade
    if interests is not None:
        p["interests"] = _as_list(interests)
    if keywords is not None:
        p["keywords"] = _as_list(keywords)
    if taken_courses is not None:
        p["taken_courses"] = _as_list(taken_courses)
    if current_year_index is not None:
        p["current_year_index"] = current_year_index
    if current_term is not None:
        p["current_term"] = current_term
    if gpa is not None:
        p["gpa"] = gpa
    if workload_preference is not None:
        p["workload_preference"] = workload_preference
    if course_scope is not None:
        p["course_scope"] = course_scope
    if preferred_teachers is not None:
        p["preferred_teachers"] = _as_list(preferred_teachers)
    if target_term is not None:
        p["target_term"] = target_term

    raw_pref = preference_type if preference_type is not None else (
        preference if preference is not None else p.get("preference_type") or p.get("preference")
    )
    normalized_pref = _normalize_preference(raw_pref)
    if normalized_pref:
        p["preference_type"] = normalized_pref
        p["_explicit_preference"] = True
    else:
        p.pop("preference_type", None)

    if raw_pref and any(term in str(raw_pref) for term in ("任务少", "作业少", "低负担", "省时", "轻松", "水课")):
        p.setdefault("workload_preference", "low")

    workload = str(p.get("workload_preference") or "").lower()
    if workload and any(k in workload for k in ("low", "少", "低", "轻", "省时")):
        p["workload_preference"] = "low"
        if not p.get("_explicit_preference"):
            p["preference_type"] = "easy_grade"
        p["_explicit_preference"] = True
    elif workload:
        p.pop("workload_preference", None)

    scope_text = str(p.get("course_scope") or "all").lower()
    scope = next((value for value, aliases in {
        "required": ("required", "必修", "补修", "缺口"),
        "elective": ("elective", "选修", "任选"),
        "general": ("general", "通识", "通修"),
    }.items() if any(alias in scope_text for alias in aliases)), "all")
    p["course_scope"] = scope
    p["interests"] = _as_list(p.get("interests"))
    p["keywords"] = _as_list(p.get("keywords"))
    p["preferred_teachers"] = _as_list(p.get("preferred_teachers"))
    if "_explicit_interests" not in p:
        p["_explicit_interests"] = bool(p["interests"] and not p.get("_auto_interests"))
    hard_preferences = set(_as_list(p.get("_hard_preferences")))
    p["_hard_preferences"] = [key for key in (
        "interests", "workload_preference", "preferred_teachers", "target_term",
    ) if key in hard_preferences]
    p["_taken_known"] = "taken_courses" in p and p.get("taken_courses") is not None

    explicit_fields = (
        p["interests"], p["keywords"], p.get("_explicit_preference"),
        p["preferred_teachers"], scope != "all", p.get("target_term"),
        p["_hard_preferences"],
    )
    p["_explicit_needs"] = bool(p.get("_explicit_needs") or any(explicit_fields))
    p.setdefault("max_results", max_results)
    try:
        p["max_results"] = min(max(int(p.get("max_results") or 10), 1), 20)
    except (TypeError, ValueError):
        p["max_results"] = 10
    profile = p

    # 用户明确需求永远优先；只有缺少明确偏好时才按 GPA 选择缺省画像。
    if not profile.get("preference_type"):
        profile["preference_type"] = _infer_preference(profile)
        if profile.get("gpa") is not None:
            profile["_auto_pref"] = True

    try:
        conn = _cdb()
    except sqlite3.Error:
        return {"recommendations": [], "groups": None, "progress": None,
                "total_candidates": 0, "filtered_count": 0, "error": "课程数据库不可用"}

    if request is not None:
        from tools.recommendation_catalog import load_discovery_candidates, rank_discovery_candidates
        from tools.recommendation_evidence import get_evidence_index
        profile["_request"] = request
        public_rows = load_discovery_candidates(conn, request)
        index = get_evidence_index(conn)
        for row in public_rows:
            row["evidence_summary"] = index.get(row["id"], {})
        allowed_rows = rank_discovery_candidates(public_rows, request, profile)
        profile["_request_allowed_ids"] = {r["id"] for r in allowed_rows}
        for row in allowed_rows:
            profile["_request_allowed_ids"].update(p["id"] for p in row["alternative_pages"])
    hard_keywords = profile.get("keywords") or []
    max_results = profile["max_results"]

    # 当前学年：显式传入优先，否则按年级推算
    current_yi = profile.get("current_year_index")
    if current_yi is None:
        current_yi = _infer_current_year_index(profile.get("grade"))
    profile["current_year_index"] = current_yi
    # 已修课程（归一化集合）; 未提供视为全部未修。
    # (L) 实验/语言班型后缀兼容：成绩里 "计算机程序设计(L)" 视同 "计算机程序设计" 已修。
    taken: set[str] = set()
    for tc in (profile.get("taken_courses") or []):
        n = _norm_course_name(tc)
        taken.add(n)
        if n.endswith("L") and len(n) > 1:
            taken.add(n[:-1])
    # 无明确兴趣时才由已修课程推测方向；该信号权重低于用户本轮表达。
    if not profile.get("interests") and taken:
        auto_ints = [kw for kw in _TAKEN_INTEREST_KW
                     if any(kw in n for n in (profile.get("taken_courses") or []))]
        if auto_ints:
            profile["interests"] = auto_ints[:5]
            profile["_auto_interests"] = True

    program_rows: list[dict] = []
    program_total = 0
    unmatched: list[str] = []
    program_name = ""
    program_source = ""
    personal_requested = bool(personal_tree is not None or profile.get("_personal_program_expected"))
    if personal_tree is not None:
        try:
            program_rows, program_total, unmatched = _load_personal_program_rows(conn, personal_tree)
        except Exception:
            program_rows, program_total, unmatched = [], 0, []
        if program_total:
            program_name, program_source = "个人培养方案", "personal"

    # 个人方案为空/不可用时，按专业和年级定位本地通用方案。
    try:
        prog_id, prog_name = _resolve_program(conn, profile.get("major"), profile.get("grade"))
    except sqlite3.Error:
        prog_id, prog_name = None, None
    if not program_total and prog_id is not None:
        program_rows, program_total, unmatched = _load_local_program_rows(conn, prog_id, prog_name)
        program_name, program_source = prog_name, "generic"

    # 伪关键词护栏（2026-09-22）：只丢弃**形态上不是课程名**的检索词（问句功能词/量词/
    # 时间词，如「下学期给我推荐一些课程」被旧抽取器切出的 ["下学期给我","一些"]）。
    # 这类词进了课程范围硬过滤（永不放宽）→ 候选清零 → 用户收到"0 门"的空答。
    # 注意：**不按"库里有没有"来丢**——用户真报了一个库里没有的课名时，仍保持硬条件并
    # 如实回 0 门（scripts/verify_tools.py「过窄课程范围不放宽」），绝不偷偷换成别的推荐。
    if hard_keywords:
        kept: list[str] = []
        dropped: list[str] = []
        for keyword in hard_keywords:
            (dropped if is_keyword_noise(keyword) else kept).append(keyword)
        if dropped:
            profile["_dropped_keywords"] = dropped
        profile["keywords"] = kept
        hard_keywords = kept

    # 指定课程直查模式: 有明确课程名关键词时绕过培养方案, 直接返回该课程全部班级
    # (合教组合整体展示), 不带方案上下文; 关键词全部未命中课程时回退培养方案流程。
    if hard_keywords:
        exact_result = _recommend_exact_course(conn, hard_keywords, max_results)
        if exact_result is not None:
            conn.close()
            note = dict(PROFILES.get(profile.get("preference_type", "balanced"), PROFILES["balanced"]))
            note["auto"] = False
            note["source"] = "default"
            note["needs"] = {
                "interests": profile.get("interests") or [],
                "course_scope": profile.get("course_scope") or "all",
                "workload_preference": profile.get("workload_preference"),
                "preferred_teachers": profile.get("preferred_teachers") or [],
                "target_term": _canonical_target_term(profile.get("target_term"), current_yi),
            }
            exact_result["profile_note"] = note
            exact_result.setdefault("limitations", [])
            if not profile.get("_taken_known"):
                exact_result["limitations"].append("未取得完整已修课程记录，无法确认是否已修读部分班级。")
            if not exact_result.get("recommendations"):
                exact_result["limitations"].append("指定课程范围没有命中可核验候选，本次未放宽该硬条件。")
            return exact_result

    if not program_total:
        result = _recommend_flat(conn, profile, hard_keywords, max_results, taken)
    else:
        result = _recommend_grouped(
            conn, profile, hard_keywords, max_results, taken, current_yi,
            program_rows, program_name, program_source, program_total, unmatched,
        )

    conn.close()
    pref = profile.get("preference_type", "balanced")
    note = dict(PROFILES.get(pref, PROFILES["balanced"]))
    if profile.get("_auto_pref") and profile.get("gpa") is not None:
        note["auto"] = True
        note["gpa"] = profile["gpa"]
        note["source"] = "gpa_default"
    elif profile.get("_explicit_preference"):
        note["auto"] = False
        note["source"] = "explicit"
    else:
        note["auto"] = False
        note["source"] = "default"
    note["needs"] = {
        "interests": profile.get("interests") or [],
        "course_scope": profile.get("course_scope") or "all",
        "workload_preference": profile.get("workload_preference"),
        "preferred_teachers": profile.get("preferred_teachers") or [],
        "target_term": _canonical_target_term(profile.get("target_term"), current_yi),
    }
    result.setdefault("profile_note", note)
    limitations = []
    if not result.get("program_context", {}).get("matched"):
        limitations.append(
            "未提供专业或未定位到对应培养方案，本次仅按用户需求与评课数据排序。"
        )
        if result.get("scope_unavailable") == "program_only":
            limitations.append("未取得可用培养方案，无法核验方案内范围；本次未扩大到全校候选。")
        elif result.get("scope_unavailable") == "required":
            limitations.append("没有培养方案时无法判断哪些课程属于你的必修要求，因此未生成必修推荐。")
        elif result.get("scope_unavailable") == "elective":
            limitations.append("没有培养方案时无法确认哪些课程属于你的方案内选修，因此未放宽课程范围。")
    elif personal_requested and program_source != "personal":
        limitations.append("个人培养方案数据不可用，已降级为本地同专业同年级方案。")
    if not profile.get("_taken_known"):
        limitations.append("未取得完整已修课程记录，无法确认所有必修缺口或排除全部已修课。")
    if unmatched:
        limitations.append(f"培养方案中有 {len(unmatched)} 门课程缺少评课映射，未参与评分排序。")
    if profile.get("_dropped_keywords"):
        limitations.append(
            "已忽略不是课程名的检索词："
            + "、".join(str(k) for k in profile["_dropped_keywords"])
            + "（问句功能词/量词，不构成课程范围限制）。"
        )
    if profile.get("_conflict_not_checked"):
        limitations.append(
            "本次只完成课程推荐，候选课尚未与个人课表做冲突检查；确定候选后请使用独立冲突检查。"
        )
    if hard_keywords and not result.get("recommendations"):
        limitations.append("指定课程范围没有命中可核验候选，本次未放宽该硬条件。")
    if profile.get("_hard_preferences") and not result.get("recommendations"):
        limitations.append("“只要/必须”条件没有命中可核验候选，本次未放宽这些硬条件。")
    if (result.get("keyword_fallback") or result.get("need_fallback")) \
            and not profile.get("_hard_preferences"):
        limitations.append("指定方向未命中足够候选，已回退到更宽的评课候选池。")

    # 空池兜底（2026-09-22）：真·硬关键词把候选清空时不再只回"0 门"，另开字段给出
    # 目标学期的方案课程清单（推荐列表仍为空、硬条件未被放宽，只是多一段透明清单）。
    if hard_keywords and not result.get("recommendations") and program_total:
        fallback = _program_term_courses(
            program_rows, unmatched,
            _canonical_target_term(profile.get("target_term"), current_yi),
            taken,
        )
        if fallback["count"]:
            result["program_term_courses"] = fallback
            limitations.append(
                f"指定方向未命中可核验候选；已改为列出你方案内 {fallback['target_term']} 的"
                f"课程清单（{fallback['count']} 门，未做评分排序）。"
            )

    result["limitations"] = limitations
    if request is not None:
        result["mode"] = "program_plan"
        for item in result.get("recommendations", []):
            item.setdefault("availability_status", "historical")
            item.setdefault("program_relation", "in_program" if item.get("program_hint") else "unknown")
    return result


@tool
def compare_courses(course_a: str, course_b: str) -> dict:
    """
    对比两门课程（评分/难度/给分/收获 + 同课多师 + 代表评论）。

    Args:
        course_a: 课程 A 名称（支持模糊）
        course_b: 课程 B 名称（支持模糊）

    Returns:
        {"course_a": {...}, "course_b": {...}, "comparison": {...}}
    """
    try:
        conn = _cdb()
    except sqlite3.Error:
        return {"error": "课程数据库不可用"}

    def find(name: str) -> dict | None:
        rows = _match_courses(conn, name)
        if not rows:
            return None
        r = rows[0]  # 优先精确同名页，再取样本量最大者
        cid = r["id"]
        return {
            "id": cid, "name": r["name"], "code": r["code"], "credit": r["credit"],
            "dept": r["dept"], "rating_avg": round(r["rating_avg"], 1),
            "rate_count": r["rating_count"],
            "dims": _dims_info(conn, cid),
            "teachers": _teacher_cells(conn, cid),
            "terms": _recent_terms(conn, cid),
            "top_reviews": _top_reviews(conn, cid, limit=4),
        }

    a = find(course_a)
    if not a:
        conn.close()
        return {"error": f"未找到课程：{course_a}"}
    b = find(course_b)
    if not b:
        conn.close()
        return {"error": f"未找到课程：{course_b}"}
    conn.close()

    def dim(key):
        return a["dims"]["avg"].get(key, 0), b["dims"]["avg"].get(key, 0)

    ra, rb = a["rating_avg"], b["rating_avg"]
    da, db_ = dim("难度")
    sa, sb = dim("给分")
    ga, gb = dim("收获")
    return {
        "course_a": a,
        "course_b": b,
        "comparison": {
            "rating_winner": a["name"] if ra >= rb else b["name"],
            "rating_diff": round(abs(ra - rb), 1),
            "easier": a["name"] if da >= db_ else b["name"],
            "score_winner": a["name"] if sa >= sb else b["name"],
            "gain_winner": a["name"] if ga >= gb else b["name"],
            "suggestion": (
                f"评分：{a['name']} {ra} vs {b['name']} {rb}；"
                f"若以分数为重选评分高者, 若在意难度与体验请结合评论判断。"
            ),
        },
    }


_NO_TEACHER_LABEL = "（未标注老师）"
_SAMPLE_UNITS_CAP = 12   # 最多覆盖多少个单元（课程模式=班, 教师模式=课）
_SAMPLE_TOTAL_CAP = 12   # 评论样本总条数上限
_SAMPLE_PER_UNIT = 6     # 单个单元最多取几条（供轮转补足）


def _sample_reviews(units: list[dict], fetch) -> tuple[list[dict], int, int]:
    """评论取样：**每单元先保底 1 条**，再轮转补足到总上限。

    设计约束（2026-09-15）：
    - 单元 = 课程模式的「班」（courses 每行=一个班, 合教组合整体展示, 不拆单人）；
      教师模式 = 该教师的一门课。单元顺序即展示顺序（调用方已按评分降序排好）。
    - 旧实现按样本量降序遍历、每单元 2 条、全局封顶 6，导致**样本量小的班一条都拿不到**，
      摘要层再截一次 6，LLM 只能如实回「暂无评论样本」——实为喂给它的数据不全。
    - 单元数超过 _SAMPLE_UNITS_CAP 时只覆盖评分靠前的单元，并由调用方披露覆盖范围。

    返回 (样本列表, 单元总数, 实际有样本的单元数)。
    """
    covered = units[:_SAMPLE_UNITS_CAP]
    pools = [(u, fetch(u) or []) for u in covered]
    reviews: list[dict] = [revs[0] for _, revs in pools if revs]
    idx = 1
    while len(reviews) < _SAMPLE_TOTAL_CAP and any(len(revs) > idx for _, revs in pools):
        for _, revs in pools:
            if len(reviews) >= _SAMPLE_TOTAL_CAP:
                break
            if len(revs) > idx:
                reviews.append(revs[idx])
        idx += 1
    return reviews[:_SAMPLE_TOTAL_CAP], len(units), sum(1 for _, revs in pools if revs)


def _split_teacher_names(raw: str | None) -> list[str]:
    """把 `teachers.name` / `reviews.teacher` 的**连写合教组合**拆成单个姓名。

    评课库把合教组合逗号连写存一行（实测："马建辉, 龚伟"、"张曼君, 龚伟峰"），
    所以**不能**用 `LIKE '%龚伟%'` 找人 —— 那会把"龚伟峰"一起匹配进来
    （2026-09-18 实测：龚伟峰的四门英语课被算到龚伟头上）。
    """
    # 中文姓名之间的空白也可分隔合教教师，外籍教师名（如 David Garcia）保留空格。
    parts = re.split(r"[,，、/／;；|]+|(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", raw or "")
    return [part.strip() for part in parts if part.strip()]


def _normalize_teacher_query(name: str | None) -> str:
    """去掉"老师/教授/教师"后缀（工具也可能被直接调用）。"""
    text = str(name or "").strip()
    for suffix in ("老师", "教授", "教师"):
        if text.endswith(suffix) and len(text) > len(suffix):
            text = text[: -len(suffix)]
    return text.strip()


def _match_teacher_rows(conn: sqlite3.Connection, teacher_name: str | None):
    """找教师行：先按**姓名分量精确相等**，没有精确命中才退回模糊。

    返回 `(rows, matched_by, matched_names)`；`matched_by` ∈ exact/fuzzy/none，
    `matched_names` 是命中的**具体姓名**（拆分后的分量、去重）。
    """
    query = _normalize_teacher_query(teacher_name)
    if not query:
        return [], "none", []
    exact_rows: list = []
    fuzzy_rows: list = []
    fuzzy_names: set[str] = set()
    for row in conn.execute("SELECT id, name FROM teachers").fetchall():
        parts = _split_teacher_names(row["name"])
        if query in parts:
            exact_rows.append(row)
            continue
        for part in parts:
            if query in part:
                fuzzy_rows.append(row)
                fuzzy_names.add(part)
                break
    if exact_rows:
        return exact_rows, "exact", [query]
    if fuzzy_rows:
        return fuzzy_rows, "fuzzy", sorted(fuzzy_names)
    return [], "none", []


@tool
def analyze_teacher(teacher_name: str | None = None, course: str | None = None) -> dict:
    """
    分析指定教师的评价，或对比某课程下的所有老师。

    Args:
        teacher_name: 教师姓名（支持模糊），与 course 二选一或同时提供
        course: 课程名称（支持模糊）；提供时返回该课程下各老师的评分对比

    Returns:
        教师模式: {"teacher", "courses", "avg_rating", "review_count", "reviews_sample"}
        课程模式: {"course", "teachers", "rating_avg", "rate_count", "reviews_sample"}
    """
    try:
        conn = _cdb()
    except sqlite3.Error:
        return {"error": "课程数据库不可用"}

    if not teacher_name and not course:
        conn.close()
        return {"error": "请提供教师姓名（teacher_name）或课程名称（course）"}

    # 课程模式: 按课程查老师对比（支持 "XX课哪个老师好"）
    if not teacher_name:
        matches = _match_courses(conn, course)
        if not matches:
            conn.close()
            return {"error": f"未找到课程：{course}"}
        # 同名课程可能有多条记录（不同 course_id）: 按 name 去重取样本量最大者
        best_by_name: dict[str, dict] = {}
        for m in matches:
            if m["name"] not in best_by_name or m["rating_count"] > best_by_name[m["name"]]["rating_count"]:
                best_by_name[m["name"]] = m
        uniq = list(best_by_name.values())
        # 完全同名课程(如"图论"精确命中"图论"): 直接聚合该课程全部班级/老师, 不因
        # 近似名课程(代数图论/数理逻辑与图论)触发 ambiguity —— "只说课程时返回所有老师的课"
        exact = [
            m for m in uniq
            if _norm_course_name(m["name"]) == _norm_course_name(course or "")
        ]
        if exact:
            c = exact[0]
        elif len(uniq) > 1:
            # 近似名课程多门（如 B1/B2 分班）, 交给用户确认, 避免误选
            conn.close()
            return {
                "ambiguity": True,
                "candidates": [
                    {"name": m["name"], "code": m["code"], "dept": m["dept"],
                     "rating_avg": m["rating_avg"], "rating_count": m["rating_count"]}
                    for m in uniq
                ],
                "message": f"找到多门与「{course}」相关的课程, 请指定确切课程名（如区分 B1/B2 分班）",
            }
        else:
            c = exact[0] if exact else uniq[0]
        # 班级聚合: courses 表每行=一个班级(不合并同课多师), 合教老师组合整体展示
        # (如"许胤龙, 吕敏, 李永坤"为一组, 不拆成单个老师)
        class_rows = conn.execute(
            "SELECT c.id, c.code, c.credit, c.dept, c.rating_avg, c.rate_count, "
            "cr.dims_dist, "
            "GROUP_CONCAT(t.name, ', ') AS teacher_names "
            "FROM courses c LEFT JOIN course_teachers ct ON ct.course_id = c.id "
            "LEFT JOIN teachers t ON t.id = ct.teacher_id "
            "LEFT JOIN course_rates cr ON cr.course_id = c.id "
            "WHERE c.name = ? GROUP BY c.id ORDER BY c.rate_count DESC",
            (c["name"],),
        ).fetchall()
        # 单位是「班」：courses 每行=一个班, 合教组合整体展示（不拆单人）。
        # 取样与展示同序（评分降序），且每班保底 1 条 —— 见 _sample_reviews 的设计约束。
        entries: list[dict] = []
        for row in class_rows:
            entries.append({
                "name": row["teacher_names"] or _NO_TEACHER_LABEL,
                "code": row["code"] or "",
                "dept": row["dept"] or "",
                "credit": row["credit"],
                "rating_avg": round(row["rating_avg"], 1) if row["rating_avg"] is not None else None,
                "rate_count": row["rate_count"] or 0,
                "dims_mode": _dims_mode(row["dims_dist"]),
                "_cid": row["id"],
            })
        entries.sort(key=lambda t: (-(t["rating_avg"] or 0), -(t["rate_count"] or 0)))
        teachers = [{k: v for k, v in e.items() if k != "_cid"} for e in entries]
        reviews, units_total, units_covered = _sample_reviews(
            entries,
            lambda e: _top_reviews(conn, e["_cid"], limit=_SAMPLE_PER_UNIT, content_limit=700),
        )
        agg = conn.execute(
            "SELECT COALESCE(SUM(rate_count),0), COALESCE(SUM(rating_avg*rate_count),0) "
            "FROM courses WHERE name = ?",
            (c["name"],),
        ).fetchone()
        rate_count = agg[0] or 0
        rating_avg = round(agg[1] / rate_count, 1) if rate_count else 0.0
        # 2026-09-22：给"这门课到底怎么查"补上评课页链接与同名多页披露
        try:
            icourse_raw = conn.execute(
                "SELECT icourse_ids FROM courses WHERE id=?", (c["id"],)).fetchone()
            course_community = _icourse_url(
                _parse_first_icourse_id(icourse_raw[0] if icourse_raw else None))
        except sqlite3.Error:
            course_community = ""
        pages = _same_name_pages(conn, c["name"])
        conn.close()
        result = {
            "course": c["name"],
            "code": c["code"],
            "credit": c["credit"],
            "dept": c["dept"],
            "teachers": teachers,
            "rating_avg": rating_avg,
            "rate_count": rate_count,
            "reviews_sample": reviews,
            "reviews_units_total": units_total,
            "reviews_units_covered": units_covered,
            "community_url": course_community,
        }
        result.update(pages)
        if pages.get("same_name_pages", 0) > 1:
            result["page_note"] = (
                f"「{c['name']}」在评课社区共 {pages['same_name_pages']} 个班级页面，"
                f"上面这个均分是各班按评论数加权的整课口径，各班分数区间 "
                f"{pages.get('score_range', '—')}（差异来自任课老师/班次）"
            )
        return result

    # 老师模式: **姓名分量精确相等**（合教组合逗号连写，如"魏海明, 计永胜"）；
    # 只有精确匹配不到才退回模糊 —— 否则"龚伟"会把"龚伟峰"一起并进来（2026-09-18 实测）。
    teacher_rows, matched_by, matched_names = _match_teacher_rows(conn, teacher_name)
    if matched_by == "none":
        conn.close()
        return {"error": f"未找到教师：{teacher_name}"}
    if matched_by == "fuzzy" and len(matched_names) > 1:
        # 姓名相近的多个老师（"龚伟" vs "龚伟峰"）：**不能合并统计**，交用户确认
        counts: dict[str, int] = {}
        for teacher_row in teacher_rows:
            n = conn.execute(
                "SELECT COUNT(*) AS n FROM course_teachers WHERE teacher_id = ?",
                (teacher_row["id"],),
            ).fetchone()["n"]
            for part in _split_teacher_names(teacher_row["name"]):
                # 评课库里混着爬虫脏行（"中级）（龚伟峰"、"II）（龚明"），候选列表里滤掉
                if any(ch in part for ch in "（）()［］[]"):
                    continue
                if any(name in part for name in matched_names):
                    counts[part] = counts.get(part, 0) + int(n or 0)
        conn.close()
        return {
            "ambiguity": True,
            "query": teacher_name,
            "candidates": [
                {"name": name, "course_count": counts.get(name, 0)}
                for name in sorted(counts, key=lambda key: -counts.get(key, 0))
            ],
            "message": (
                f"评课库里没有叫「{teacher_name}」的老师，但有姓名相近的"
                f"{'、'.join(sorted(counts))}——他们不是同一个人，请确认要问哪一位"
            ),
        }
    matched_label = matched_names[0] if matched_names else _normalize_teacher_query(teacher_name)
    ids = [teacher_row["id"] for teacher_row in teacher_rows]
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT c.id, c.name, c.dept, ct.rating_avg, ct.rating_count, ct.dims_dist "
        "FROM course_teachers ct JOIN courses c ON c.id = ct.course_id "
        f"WHERE ct.teacher_id IN ({placeholders}) "
        "ORDER BY ct.rating_count DESC",
        tuple(ids),
    ).fetchall()
    if not rows:
        conn.close()
        return {"error": f"未找到教师：{teacher_name}"}
    # 双参数模式：同时提供 course 时，仅保留该课程下的记录（"某老师在XX课怎么样"）
    # 简称映射 + 归一化后互相包含匹配（"数分B2"→"数学分析(B2)"，不依赖 LLM 规范化）
    if course:
        _alias = {
            "数分": "数学分析", "线代": "线性代数", "概统": "概率论与数理统计",
            "高数": "高等数学", "大物": "大学物理", "大英": "大学英语",
        }
        c_key = _norm_course_name(course)
        for k, v in _alias.items():
            c_key = c_key.replace(k, v)
        exact = []
        related = []
        for r in rows:
            n_key = _norm_course_name(r["name"] or "")
            if n_key == c_key:
                exact.append(r)
            elif c_key and (c_key in n_key or n_key in c_key):
                related.append(r)
        rows = exact or related
        if not rows:
            conn.close()
            return {"error": f"未找到教师 {teacher_name} 在课程「{course}」的评价记录"}
    seen: dict[int, dict] = {}
    for r in rows:
        if r["id"] not in seen or r["rating_count"] > seen[r["id"]]["rate_count"]:
            seen[r["id"]] = {
                "name": r["name"],
                "dept": r["dept"] or "",
                "rating_avg": round(r["rating_avg"], 1),
                "rate_count": r["rating_count"],
                "dims_mode": _dims_mode(r["dims_dist"]),
                "top_reviews": _top_reviews(conn, r["id"], matched_label, limit=_SAMPLE_PER_UNIT),
            }
    courses = list(seen.values())
    courses.sort(key=lambda x: (-x["rating_avg"], -x["rate_count"]))

    n_reviews = sum(c["rate_count"] for c in courses)
    avg = round(sum(c["rating_avg"] * c["rate_count"] for c in courses) / max(n_reviews, 1), 1)
    # 单元=该教师的一门课；保底 1 条/课再轮转补足（旧实现只取前 3 门课, 其余课无样本）
    sample, units_total, units_covered = _sample_reviews(
        courses, lambda c: c.get("top_reviews") or []
    )
    conn.close()
    payload = {
        # 用**实际命中的姓名**回填，而不是原样回显查询串 —— 回显会把"把两个人合并"
        # 这件事藏起来（2026-09-18 实测）
        "teacher": matched_label,
        "matched_by": matched_by,
        "matched_teachers": matched_names or [matched_label],
        "courses": courses,
        "avg_rating": avg,
        "review_count": n_reviews,
        "reviews_sample": sample,
        "reviews_units_total": units_total,
        "reviews_units_covered": units_covered,
    }
    if matched_by == "fuzzy":
        payload["note"] = (
            f"⚠️「{teacher_name}」不是评课库里的精确教师名，命中的是姓名相近的"
            f"{'、'.join(matched_names)}；回答时必须说明这一点，不要当成同一个人。"
        )
    return payload


def _review_page_teachers(conn: sqlite3.Connection, pages: list[dict]) -> dict[int, list[str]]:
    """课程页的教师以关联表为准；早期缺少关联的页面从本页评论补齐。"""
    ids = [page["id"] for page in pages]
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT c.id, COALESCE("
        " (SELECT GROUP_CONCAT(NULLIF(TRIM(t.name), ''), ', ') FROM course_teachers ct "
        "  JOIN teachers t ON t.id = ct.teacher_id WHERE ct.course_id = c.id),"
        " (SELECT GROUP_CONCAT(DISTINCT r.teacher) FROM reviews r WHERE r.course_id = c.id)"
        f") AS names FROM courses c WHERE c.id IN ({placeholders})",
        ids,
    )
    return {r["id"]: list(dict.fromkeys(_split_teacher_names(r["names"]))) for r in rows}


@tool
def get_course_reviews(course_name: str, teacher: str | None = None, limit: int = 6) -> dict:
    """
    查询某门课程、指定教师或合教班的评课社区评分与学生评论，也适用于追问更多评论。
    查询合教班时请传入全部教师姓名。返回实际命中班次的教师、评分、评分人数和评论正文；
    仅部分教师匹配时会说明实际班次，无教师匹配时返回空评论与可查教师。

    Args:
        course_name: 课程名（如 "数学分析(B1)"、"英语交流进阶I"）
        teacher: 教师姓名（可选）；可用顿号、逗号、空格或斜杠分隔合教教师
        limit: 评论条数（默认 6，最大 20），只查评分和人数时填 0

    Returns:
        {"course_name", "teacher", "rating_avg", "rating_label", "rate_count",
         "reviews": [{author, teacher, stars, term, dims, content}, ...], "count"}
    """
    conn = _cdb()
    try:
        matches = _match_courses(conn, course_name)
        teacher_query = (teacher or "").strip()
        wanted = set(_split_teacher_names(teacher_query))
        candidates = matches if teacher_query else matches[:1]
        teachers = _review_page_teachers(conn, candidates) if candidates else {}
        if teacher_query:
            candidates = [p for p in candidates if wanted.intersection(teachers[p["id"]])]

            def page_priority(page: dict) -> tuple:
                actual = set(teachers[page["id"]])
                # _match_courses 已按样本量、评分排序，同优先级保留原顺序。
                return (not page["exact_name"], actual != wanted, not wanted.issubset(actual))

            candidates.sort(key=page_priority)
        if not candidates:
            exact_pages = [p for p in matches if p["exact_name"]]
            available = sorted({name for p in (exact_pages or matches) for name in teachers[p["id"]]})
            message = f"未在评课库中找到课程「{course_name}」"
            if teacher_query:
                message = f"未找到「{course_name}」中教师「{teacher_query}」的评课页。"
                message += "可查教师：" + ("、".join(available) or "暂无") + "。"
            return {"course_name": course_name, "teacher": "", "rating_avg": 0, "rating_label": "",
                    "rate_count": 0, "community_url": "", "reviews": [], "count": 0,
                    "available_teachers": available, "message": message}

        row = candidates[0]
        cid = row["id"]
        community_url = _icourse_url(_parse_first_icourse_id(row["icourse_ids"]))
        if limit == 0:
            reviews = []
            if not community_url:
                # 旧页面的来源可能只存在评论记录中，只读页号。
                origin = conn.execute("SELECT icourse_id FROM reviews WHERE course_id=? ORDER BY id LIMIT 1",
                                      (cid,)).fetchone()
                if origin:
                    community_url = _icourse_url(origin["icourse_id"])
        else:
            safe_limit = max(1, min(int(limit or 6), 20))
            # 一行 courses 就是一个评课页，页内评论可能没有重复标注任课教师。
            reviews = _top_reviews(conn, cid, limit=safe_limit, content_limit=1200)
        result = {
            "course_id": cid,
            "course_name": row["name"],
            "teacher": ", ".join(teachers[cid]),
            "rating_avg": round(row.get("rating_avg") or 0, 1),
            "rating_label": _rating_label(row.get("rating_avg")),
            "rate_count": row.get("rating_count") or 0,
            "community_url": community_url or next((r["url"] for r in reviews if r["url"]), ""),
            "reviews": reviews,
            "count": len(reviews),
        }
        if wanted - set(teachers[cid]):
            result["message"] = f"仅匹配到部分目标教师，本页实际任课教师为「{result['teacher']}」。"
        if limit == 0:
            result["message"] = result.get("message", "") + "本次仅查评分和人数统计，未请求评论正文。"
        other_classes = [
            {"teacher": ", ".join(teachers[p["id"]]), "rating_avg": round(p["rating_avg"] or 0, 1),
             "rate_count": p["rating_count"], "url": _icourse_url(_parse_first_icourse_id(p["icourse_ids"]))}
            for p in candidates[1:] if _norm_course_name(p["name"]) == _norm_course_name(row["name"])
        ]
        if other_classes:
            result["other_matching_classes"] = other_classes
        return result
    finally:
        conn.close()
