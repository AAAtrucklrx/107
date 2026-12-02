# -*- coding: utf-8 -*-
"""构建选课推荐数据库 data/course_data.db。

输入: scripts/data/icourse_list.json + scripts/data/raw/*.json + scripts/data/programs_jw/*.json
输出: data/course_data.db（8 表, schema 见 database/schema_course.sql）

用法: python scripts/build_course_db.py --db <新的临时文件>（正式库使用 refresh_course_db.py 发布）
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_FILE = PROJECT_ROOT / "database" / "schema_course.sql"
DATA_DIR = PROJECT_ROOT / "scripts" / "data"
RAW_DIR = DATA_DIR / "raw"
PROG_DIR = DATA_DIR / "programs_jw"

# 维度文字 → 映射分（1-10, 分数越高越好, 仅作参考展示）
DIFF_MAP = {"简单": 10, "中等": 6.5, "困难": 3.0}
HW_MAP = {"很少": 10, "少": 8.0, "中等": 6.5, "多": 4.0, "很多": 2.0}
SCORE_MAP = {"很差": 2.0, "差": 4.0, "一般": 6.0, "好": 8.0, "超好": 10.0}
GAIN_MAP = {"没有": 2.0, "少": 4.0, "一般": 6.0, "多": 8.0, "很多": 10.0}

TERM_RE = re.compile(r"20(\d{2})([春秋夏])")
TERM_CN = {"秋": 1, "春": 2, "夏": 3}

# 入学年级下限（闭区间）: 只入库 2022 级及以后方案，旧方案（2015~2021 级）过滤掉。
MIN_PROGRAM_GRADE = 2022


def term_to_yyyyn(term_text: str) -> int | None:
    m = TERM_RE.search(term_text or "")
    if not m:
        return None
    # YYYYN: 2026秋 → 20261; 注意 (2000+年号) 需整体乘 10 再加学期
    return (2000 + int(m.group(1))) * 10 + TERM_CN[m.group(2)]


def load_raw(current_list: bool = False, cached_list: bool = False) -> list[dict]:
    """发布时以本轮已完成的课程列表为准，排除陈旧的 raw 文件。"""
    if not (current_list or cached_list):
        return [json.loads(path.read_text(encoding="utf-8"))
                for path in sorted(RAW_DIR.glob("*.json"))]
    listing = DATA_DIR / "icourse_list.json"
    generation = listing.stat().st_mtime_ns
    rows = json.loads(listing.read_text(encoding="utf-8"))
    require_generation = current_list or any("snapshot_version" in row for row in rows)
    targets = {row["id"] for row in rows if row["review_count"] > 0}
    if not targets:
        raise ValueError("本轮列表没有可构建的课程")
    out = []
    stamped = 0
    for cid in sorted(targets, key=str):  # 沿用历史文件名排序，尽量保持本地课程 ID 顺序。
        data = json.loads((RAW_DIR / f"{cid}.json").read_text(encoding="utf-8"))
        if "list_mtime_ns" in data:
            stamped += 1
        if data.get("id") != cid or ((require_generation or "list_mtime_ns" in data)
                                     and data.get("list_mtime_ns") != generation):
            raise ValueError(f"课程 {cid} 缺少本轮缓存，请 --from-stage detail 续跑")
        if not data.get("course_name") or not isinstance(data.get("reviews"), list):
            raise ValueError(f"课程 {cid} 缓存损坏")
        out.append(data)
    if 0 < stamped < len(out):
        raise ValueError("缓存同时包含新旧批次，请 --from-stage detail 续跑")
    return out


_SAME_MAJOR_MARK = "同主修"
# 方案名里的通用词/性质词：去掉后剩下的才是学科核心词，用于同院内配对主修方案
_NAME_NOISE = (
    "专业培养方案", "培养方案", "科技培养方案", "科技英才班", "英才班",
    "（同主修，单独设置以下课程要求）", "（同主修，增设课程如下）",
    "（同主修）（单独开班课程如下）", "（同主修）以下单独开班课程",
    "（同主修，增设以下课程）", "-同主修", "（同主修）", "（强基计划）",
)


def _name_core(name: str) -> str:
    """方案名去掉通用/性质词后的学科核心词。"""
    s = str(name or "")
    for bit in _NAME_NOISE:
        s = s.replace(bit, "")
    return s.strip()


def _lcs_len(a: str, b: str) -> int:
    """最长公共子串长度（方案名很短，O(n*m) 足够）。"""
    best = 0
    prev = [0] * (len(b) + 1)
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def fill_same_major_programs(programs: list[dict]) -> int:
    """给课表为空的「同主修」方案派生主修课程，返回补齐数。

    jw 学校级树对「（同主修）」类英才班方案不单列课程（语义即"沿用主修专业方案"），
    所以 王绶琯天文科技英才班 等方案 courses 为空——用户查它会得到"没有方案数据"。
    此处按「同院 + 同年级 + 学科核心词最相似的主修方案」派生一份，并在 category 标注来源。
    只补**课表为空**的：有课程的同主修方案列的是"增设课程"，不能覆盖。
    """
    by_key: dict[tuple, list[dict]] = {}
    for p in programs:
        by_key.setdefault((str(p.get("college") or ""), str(p.get("grade") or "")), []).append(p)
    filled = 0
    for p in programs:
        if p.get("courses") or _SAME_MAJOR_MARK not in str(p.get("name") or ""):
            continue
        core = _name_core(str(p.get("name") or ""))
        peers = by_key.get((str(p.get("college") or ""), str(p.get("grade") or "")), [])
        scored = [
            (_lcs_len(core, _name_core(str(q.get("name") or ""))), q)
            for q in peers
            if q is not p and q.get("courses") and _SAME_MAJOR_MARK not in str(q.get("name") or "")
        ]
        scored = [(n, q) for n, q in scored if n >= 2]  # 至少共享 2 字才算同一个学科
        if not scored:
            print(f"  [同主修] 跳过（同院同年级无足够相似的主修方案）: {p.get('name')}")
            continue
        _, src = max(scored, key=lambda t: (t[0], -len(str(t[1].get("name") or ""))))
        p["courses"] = [
            {**c, "category": f"{c.get('category', '')}（同主修·沿用{src.get('name', '')}）"}
            for c in src["courses"]
        ]
        filled += 1
        print(f"  [同主修] {p.get('name')} ← {src.get('name')}（{len(p['courses'])} 门）")
    return filled


def load_programs() -> list[dict]:
    """加载 jw 培养方案 JSON（scripts/data/programs_jw/*.json）。

    字段对齐: jw 原始字段 department -> college，其余 name/grade/courses 与
    下游逻辑一致（grade 已是 "2015级" 格式，courses 中 term 为 "2秋" 等）。

    只入库 MIN_PROGRAM_GRADE 及以后（如 "2022级"）的方案，旧方案过滤掉。
    """
    out = []
    for f in sorted(PROG_DIR.glob("*.json")):
        p = json.loads(f.read_text(encoding="utf-8"))
        # jw 权威字段映射: college <- department
        p.setdefault("college", p.get("department", ""))
        out.append(p)
    before = len(out)
    out = [p for p in out
           if int(str(p.get("grade", "")).rstrip("级")[:4]) >= MIN_PROGRAM_GRADE]
    print(f"过滤掉 {before - len(out)} 个旧方案（{MIN_PROGRAM_GRADE} 级以下），保留 {len(out)} 个")
    fill_same_major_programs(out)
    return out


def build(db_path: Path, *, current_list: bool = False, cached_list: bool = False) -> None:
    if db_path.resolve() == (PROJECT_ROOT / "data" / "course_data.db").resolve():
        raise ValueError("请用 refresh_course_db.py 发布正式库，build 只接受新的临时文件")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.touch(exist_ok=False)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    cur = conn.cursor()

    raw = load_raw(current_list, cached_list)
    print(f"加载课程详情: {len(raw)} 门")

    # ── 1. courses: 每 icourse 课程页一行（不合并同课多师，完整镜像）──
    course_id_map: dict[int, int] = {}   # icourse_id → course_id（本页自身行）
    n_courses = 0
    for d in raw:
        name = d.get("course_name", "").strip()
        if not name:
            continue
        credit = None
        if d.get("credit"):
            try:
                credit = float(d["credit"])
            except ValueError:
                pass
        cur.execute(
            "INSERT INTO courses(name, dept, code, credit, course_type, course_level, icourse_ids) "
            "VALUES(?,?,?,?,?,?,?)",
            (name, d.get("dept", "").strip(), d.get("code", ""), credit,
             d.get("course_type", ""), d.get("course_level", ""),
             json.dumps([d["id"]], ensure_ascii=False)),
        )
        course_id_map[d["id"]] = cur.lastrowid
        n_courses += 1
    print(f"courses: {n_courses}")

    # ── 2. reviews ──
    review_rows = 0
    seen_rid: set[tuple[int, int]] = set()  # (icourse_id, review_iid): 同课多师合并后不同页评论 id 可能重复
    for d in raw:
        cid = course_id_map.get(d["id"])
        if cid is None:
            continue
        teacher = d.get("teacher", "").strip()
        for r in d.get("reviews", []):
            rid = r.get("id", 0)
            if (d["id"], rid) in seen_rid:
                continue
            seen_rid.add((d["id"], rid))
            dims = r.get("dims", {})
            cur.execute(
                "INSERT OR IGNORE INTO reviews(course_id, icourse_id, review_iid, teacher, author, "
                "stars, term, difficulty, homework, give_score, harvest, content) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, d["id"], rid, teacher, r.get("author", ""), r.get("stars", 0),
                 r.get("term", ""), dims.get("课程难度", ""), dims.get("作业多少", ""),
                 dims.get("给分好坏", ""), dims.get("收获大小", ""), r.get("content", "")),
            )
            review_rows += 1
    print(f"reviews: {review_rows}")

    # ── 3. course_rates: 从 reviews 单条 GROUP BY 全量重建 ──
    # COALESCE: 某维度全空时 SUM/AVG 返回 NULL, 违反 NOT NULL 约束
    # 星级仅统计已评分评论 (stars > 0), 未评分评论不拉低真实均分
    dims_agg = (
        "SELECT course_id,"
        "  COALESCE(SUM(stars*2.0),0), SUM(CASE WHEN stars>0 THEN 1 ELSE 0 END),"
        "  COALESCE(AVG(CASE WHEN stars>0 THEN stars*2.0 END),0),"
        "  COALESCE(SUM(CASE difficulty WHEN '简单' THEN 10 WHEN '中等' THEN 6.5 WHEN '困难' THEN 3 END),0),"
        "  SUM(CASE WHEN difficulty != '' THEN 1 ELSE 0 END),"
        "  COALESCE(AVG(CASE difficulty WHEN '简单' THEN 10 WHEN '中等' THEN 6.5 WHEN '困难' THEN 3 END),0),"
        "  COALESCE(SUM(CASE homework WHEN '很少' THEN 10 WHEN '少' THEN 8 WHEN '中等' THEN 6.5 WHEN '多' THEN 4 WHEN '很多' THEN 2 END),0),"
        "  SUM(CASE WHEN homework != '' THEN 1 ELSE 0 END),"
        "  COALESCE(AVG(CASE homework WHEN '很少' THEN 10 WHEN '少' THEN 8 WHEN '中等' THEN 6.5 WHEN '多' THEN 4 WHEN '很多' THEN 2 END),0),"
        "  COALESCE(SUM(CASE give_score WHEN '很差' THEN 2 WHEN '差' THEN 4 WHEN '一般' THEN 6 WHEN '好' THEN 8 WHEN '超好' THEN 10 END),0),"
        "  SUM(CASE WHEN give_score != '' THEN 1 ELSE 0 END),"
        "  COALESCE(AVG(CASE give_score WHEN '很差' THEN 2 WHEN '差' THEN 4 WHEN '一般' THEN 6 WHEN '好' THEN 8 WHEN '超好' THEN 10 END),0),"
        "  COALESCE(SUM(CASE harvest WHEN '没有' THEN 2 WHEN '少' THEN 4 WHEN '一般' THEN 6 WHEN '多' THEN 8 WHEN '很多' THEN 10 END),0),"
        "  SUM(CASE WHEN harvest != '' THEN 1 ELSE 0 END),"
        "  COALESCE(AVG(CASE harvest WHEN '没有' THEN 2 WHEN '少' THEN 4 WHEN '一般' THEN 6 WHEN '多' THEN 8 WHEN '很多' THEN 10 END),0)"
        " FROM reviews GROUP BY course_id"
    )
    rates = cur.execute(dims_agg).fetchall()
    cur.executemany(
        "INSERT INTO course_rates(course_id, rating_sum, rating_count, rating_avg,"
        " diff_sum, diff_count, diff_avg, hw_sum, hw_count, hw_avg,"
        " score_sum, score_count, score_avg, gain_sum, gain_count, gain_avg) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        rates,
    )
    # 维度文本分布（用于展示）
    dist_rows: dict[int, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    for row in cur.execute("SELECT course_id, difficulty, homework, give_score, harvest FROM reviews").fetchall():
        cid, diff, hw, gs, gain = row
        if diff:
            dist_rows[cid]["难度"][diff] += 1
        if hw:
            dist_rows[cid]["作业"][hw] += 1
        if gs:
            dist_rows[cid]["给分"][gs] += 1
        if gain:
            dist_rows[cid]["收获"][gain] += 1
    for cid, dist in dist_rows.items():
        cur.execute("UPDATE course_rates SET dims_dist=? WHERE course_id=?",
                    (json.dumps({k: dict(v) for k, v in dist.items()}, ensure_ascii=False), cid))
    print(f"course_rates: {len(rates)}")

    # ── 4. course_terms: YYYYN 编码 ──
    term_rows: set[tuple[int, int]] = set()
    for d in raw:
        if d["id"] not in course_id_map:
            continue
        for term in d.get("terms", []):
            y = term_to_yyyyn(term)
            if y:
                term_rows.add((course_id_map[d["id"]], y))
    for row in cur.execute("SELECT DISTINCT course_id, term FROM reviews WHERE term != ''").fetchall():
        y = term_to_yyyyn(row[1])
        if y:
            term_rows.add((row[0], y))
    cur.executemany("INSERT OR IGNORE INTO course_terms(course_id, term) VALUES(?,?)", sorted(term_rows))
    print(f"course_terms: {len(term_rows)}")

    # ── 5. teachers + course_teachers ──
    teacher_map: dict[str, int] = {}
    teacher_agg: dict[tuple[int, str], dict] = defaultdict(lambda: {"sum": 0.0, "n": 0, "dist": defaultdict(lambda: defaultdict(int))})
    for row in cur.execute("SELECT course_id, teacher, stars, difficulty, homework, give_score, harvest FROM reviews").fetchall():
        cid, tname, stars, diff, hw, gs, gain = row
        if not tname or not stars:
            continue
        if tname not in teacher_map:
            cur.execute("INSERT INTO teachers(name) VALUES(?)", (tname,))
            teacher_map[tname] = cur.lastrowid
        agg = teacher_agg[(cid, tname)]
        agg["sum"] += stars * 2.0
        agg["n"] += 1
        if diff:
            agg["dist"]["难度"][diff] += 1
        if hw:
            agg["dist"]["作业"][hw] += 1
        if gs:
            agg["dist"]["给分"][gs] += 1
        if gain:
            agg["dist"]["收获"][gain] += 1
    for (cid, tname), agg in sorted(teacher_agg.items()):
        cur.execute(
            "INSERT OR IGNORE INTO course_teachers(course_id, teacher_id, rating_sum, rating_count, rating_avg, dims_dist) "
            "VALUES(?,?,?,?,?,?)",
            (cid, teacher_map[tname], agg["sum"], agg["n"], agg["sum"] / agg["n"],
             json.dumps({k: dict(v) for k, v in agg["dist"].items()}, ensure_ascii=False)),
        )
    print(f"teachers: {len(teacher_map)}, course_teachers: {len(teacher_agg)}")

    # ── 6. programs + program_courses（course_id 尽力匹配） ──
    programs = load_programs()
    # courses 索引: code 精确（去前导0）/ name 相等 / name 包含
    courses_by_code: dict[str, int] = {}
    courses_by_name: dict[str, int] = {}
    for row in cur.execute("SELECT id, code, name FROM courses").fetchall():
        cid, code, name = row
        if code:
            courses_by_code.setdefault(code, cid)
            courses_by_code.setdefault(code.lstrip("0"), cid)
        if name:
            courses_by_name.setdefault(name, cid)
    matched = 0
    total_rows = 0
    for p in programs:
        cur.execute("INSERT OR IGNORE INTO programs(id, name, college, grade) VALUES(?,?,?,?)",
                    (p["pid"], p.get("name", ""), p.get("college", ""), p.get("grade", "")))
        for c in p.get("courses", []):
            total_rows += 1
            cid = None
            code = c.get("code", "").strip()
            cname = c.get("name", "").strip()
            if code:
                cid = courses_by_code.get(code) or courses_by_code.get(code.lstrip("0"))
            if cid is None and cname:
                cid = courses_by_name.get(cname)
            if cid is None and cname:
                # 名称包含匹配: 方案名是课程名的子串（如 "数学分析(A1)" vs "数学分析(A1)（某老师）"）
                for row in cur.execute(
                    "SELECT id FROM courses WHERE name LIKE ? LIMIT 5", (cname + "%",)
                ).fetchall():
                    cid = row[0]
                    break
            if cid:
                matched += 1
            cur.execute(
                "INSERT INTO program_courses(program_id, course_id, code, name, required, exam, credit, category, term) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (p["pid"], cid, code, cname, c.get("required", ""), c.get("exam", ""),
                 c.get("credit", ""), c.get("category", ""), c.get("term", "")),
            )
    print(f"programs: {len(programs)}, program_courses: {total_rows}, 匹配到课程: {matched} ({matched / max(total_rows, 1) * 100:.1f}%)")

    # ── 7. courses 汇总评分回填 ──
    # COALESCE: 详情页无评论的课程（reviews 为空数组）在 course_rates 无行, 保持 0
    cur.execute(
        "UPDATE courses SET rating_avg = COALESCE((SELECT rating_avg FROM course_rates r WHERE r.course_id = courses.id), 0),"
        " rate_count = COALESCE((SELECT rating_count FROM course_rates r WHERE r.course_id = courses.id), 0)"
    )

    conn.commit()
    conn.close()
    print(f"完成: {db_path}")


def main() -> None:
    ap = argparse.ArgumentParser(description="构建选课推荐数据库")
    ap.add_argument("--db", required=True, help="必须为尚不存在的新文件")
    ap.add_argument("--current-list", action="store_true", help="严格验证完整列表及本轮缓存")
    ap.add_argument("--cached-list", action="store_true", help="校验完整缓存并兼容旧版列表")
    args = ap.parse_args()
    build(Path(args.db), current_list=args.current_list, cached_list=args.cached_list)


if __name__ == "__main__":
    main()
