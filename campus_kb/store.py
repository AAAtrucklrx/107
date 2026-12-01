import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from campus_kb.guards import redact


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data/campus_kb.db"
SNAPSHOT_DIR = ROOT / "data/campus_snapshots"
VSB_RSS = "https://www.ustc.edu.cn/system/resource/code/rss/rssfeedg.jsp?"
VSB_OPTIONS = "&viewid=249541&mode=10&dbname=vsb&owner=1585251974&ownername=zz"
SOURCES = (
    ("ustc-news", "主站 RSS·要闻", VSB_RSS + "type=list&treeid=1175" + VSB_OPTIONS + "&contentid=236926&number=20&httproot=", "要闻", "学校", "RSS"),
    ("ustc-notices", "主站 RSS·公告", VSB_RSS + "type=list&treeid=1002" + VSB_OPTIONS + "&contentid=221571,221572,221573,221574&number=100&httproot=", "公告", "学校", "RSS"),
    ("ustc-meetings", "主站 RSS·每周会议", VSB_RSS + "treeid=1176", "会议", "学校", "RSS"),
    ("teach", "教务处 RSS", "https://www.teach.ustc.edu.cn/category/notice/feed", "教务通知", "教务处", "RSS"),
    ("library", "图书馆 RSS", "https://lib.ustc.edu.cn/feed/", "图书馆通知", "图书馆", "RSS"),
    ("news", "新闻网", "https://news.ustc.edu.cn/", "新闻", "新闻网", "HTML"),
    ("research", "科研部", "https://kyb.ustc.edu.cn/", "科研通知", "科研部", "HTML"),
    ("defense", "研究生答辩公示", "https://pyxt.ustc.edu.cn/?menu=public_replay", "答辩公示", "研究生院", "HTML"),
)
PHASE2_SOURCES = (
    ("teach-pdf", "教务处政策 PDF", "https://www.teach.ustc.edu.cn/category/service/svc-student", "政策", "教务处", "PDF"),
    ("finance-pdf", "财务处政策 PDF", "https://finance.ustc.edu.cn/cwzd/list.htm", "政策", "财务处", "PDF"),
    ("gradschool-pdf", "研究生院政策 PDF", "https://gradschool.ustc.edu.cn/column/37", "政策", "研究生院", "PDF"),
    ("yz-pdf", "研招在线政策 PDF", "https://yz.ustc.edu.cn/column/179", "政策", "研究生院", "PDF"),
    ("faculty", "官方教师个人主页", "https://faculty.ustc.edu.cn/", "师资", "学校", "HTML"),
    ("hr", "人力资源部师资力量", "https://hr.ustc.edu.cn/cn/shizi.aspx", "师资", "人力资源部", "HTML"),
    ("org-directory", "学校院系列表", "https://ustc.edu.cn/yxjs.htm", "院系", "学校", "HTML"),
    ("institution", "官方实验室主页", "https://institution.ustc.edu.cn/", "实验室", "学校", "HTML"),
    ("team", "官方科研团队主页", "https://team.ustc.edu.cn/", "实验室", "学校", "HTML"),
    ("research-platforms", "学校科研机构目录",
     "https://www.ustc.edu.cn/jianj.jsp?urltype=tree.TreeTempUrl&wbtreeid=1021", "科研平台", "学校", "HTML"),
)

ORG_UNITS = (
    ("中国科学技术大学", ("中科大", "中国科大", "USTC"), "university", None),
    ("少年班学院", ("少院", "少班"), "school", None),
    ("国家同步辐射实验室", ("同步辐射实验室", "国同", "NSRL"), "laboratory", "231"),
    ("火灾安全全国重点实验室", ("火灾科学国家重点实验室", "火灾实验室", "SKLFS"), "laboratory", "232"),
    ("合肥微尺度物质科学国家研究中心", ("微尺度", "微尺度国家研究中心", "HFNL"), "laboratory", "234"),
    ("数学科学学院", ("数院", "数学学院"), "school", None),
    ("物理学院", ("物院",), "school", None),
    ("化学与材料科学学院", ("化院", "化材学院"), "school", None),
    ("生命科学与医学部", ("生医部",), "division", None),
    ("信息科学技术学院", ("信息学院", "信院"), "school", None),
    ("计算机科学与技术学院", ("计算机学院", "计院"), "school", None),
    ("管理学院", ("管院",), "school", None),
    ("教务处", ("本科生教务处",), "department", None),
    ("研究生院", ("研院",), "department", None),
    ("科研部", ("科学技术研究部",), "department", None),
    ("图书馆", ("校图书馆",), "department", None),
)
ENRICHABLE_FIELDS = ("summary", "content_text", "deadline_at", "attachments")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Notice:
    source_id: str
    source_url: str
    source_tier: int
    title: str
    department: str = ""
    category: str = ""
    summary: str = ""
    content_text: str = ""
    published_at: str | None = None
    deadline_at: str | None = None
    attachments: tuple[str, ...] = ()

    def cleaned(self):
        return replace(
            self,
            title=redact(self.title).strip(),
            department=redact(self.department).strip(),
            category=redact(self.category).strip(),
            summary=redact(self.summary).strip(),
            content_text=redact(self.content_text).strip(),
            attachments=tuple(dict.fromkeys(url for url in self.attachments if redact(url) == url)),
        )

    @property
    def content_hash(self):
        fields = [self.title, *(getattr(self, field) for field in ENRICHABLE_FIELDS)]
        return sha256(json.dumps(fields, ensure_ascii=False).encode())


def open_db(path=DB_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript((ROOT / "database/schema_campus_kb.sql").read_text(encoding="utf-8"))
        with connection:
            connection.executemany(
                """
                INSERT INTO source_registry
                    (id, name, domain, source_url, category, department, protocol, default_tier, min_interval)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1.2) ON CONFLICT(id) DO NOTHING
                """,
                [(sid, name, url.split("/")[2], url, category, unit, protocol)
                 for sid, name, url, category, unit, protocol in SOURCES + PHASE2_SOURCES],
            )
            parent_id = None
            for name, aliases, unit_type, code in ORG_UNITS:
                payload = json.dumps([name, aliases, unit_type, code], ensure_ascii=False)
                connection.execute(
                    """
                    INSERT INTO org_units
                        (canonical_name, aliases_json, unit_type, parent_id, admissions_code,
                         source_id, source_url, source_tier, fetched_at, content_hash)
                    VALUES (?, ?, ?, ?, ?, 'ustc-news', ?, 1, ?, ?)
                    ON CONFLICT DO NOTHING
                    """,
                    (name, json.dumps(aliases, ensure_ascii=False), unit_type, parent_id, code,
                     ("https://yz.ustc.edu.cn/article/2203/176?num=-1" if code
                      else "https://ustc.edu.cn/info/1029/15919.htm"),
                     utc_now(), sha256(payload.encode())),
                )
                if parent_id is None:
                    parent_id = connection.execute(
                        "SELECT id FROM org_units WHERE canonical_name=?", (name,)
                    ).fetchone()["id"]
    except Exception:
        connection.close()
        raise
    return connection


@contextmanager
def write_transaction(connection):
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        yield


def save_snapshot(connection, directory, source_id, url, data, extension, published_at=None):
    digest = sha256(data)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = directory / f"{digest}.{extension}"
    if not path.exists():
        with NamedTemporaryFile(dir=directory, delete=False) as temporary:
            temporary.write(data)
            temp_path = Path(temporary.name)
        try:
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)
    with write_transaction(connection):
        existing = connection.execute(
            "SELECT id FROM raw_snapshots WHERE source_url=? AND content_hash=?", (url, digest)
        ).fetchone()
        if existing:
            return existing["id"]
        previous = connection.execute(
            "SELECT id FROM raw_snapshots WHERE source_url=? AND is_active=1", (url,)
        ).fetchone()
        if previous:
            connection.execute("UPDATE raw_snapshots SET is_active=0 WHERE id=?", (previous["id"],))
        current = connection.execute(
            """
            INSERT INTO raw_snapshots (source_id, source_url, source_tier, published_at,
                                       fetched_at, content_hash, storage_path)
            SELECT id, ?, default_tier, ?, ?, ?, ? FROM source_registry WHERE id=?
            """,
            (url, published_at, utc_now(), digest, str(path), source_id),
        )
        if not current.rowcount:
            raise ValueError("快照信源未注册")
        if previous:
            connection.execute(
                "UPDATE raw_snapshots SET superseded_by=? WHERE id=?",
                (current.lastrowid, previous["id"]),
            )
        return current.lastrowid


def save_notice(connection, notice, entity_key, previous):
    if previous:
        connection.execute("UPDATE campus_notices SET is_active=0 WHERE id=?", (previous["id"],))
    cursor = connection.execute(
        """
        INSERT INTO campus_notices
            (entity_key, title, department, category, summary, content_text, deadline_at,
             attachments_json, source_id, source_url, source_tier, published_at, fetched_at, content_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (entity_key, notice.title, notice.department, notice.category, notice.summary, notice.content_text,
         notice.deadline_at, json.dumps(notice.attachments, ensure_ascii=False), notice.source_id,
         notice.source_url, notice.source_tier, notice.published_at, utc_now(), notice.content_hash),
    )
    if previous:
        connection.execute(
            "UPDATE campus_notices SET superseded_by=? WHERE id=?", (cursor.lastrowid, previous["id"])
        )


def record_source_run(connection, source, run, fetcher):
    host = source["domain"]
    if host in fetcher.warnings:
        run.notes.append(fetcher.warnings[host])
    with connection:
        connection.execute(
            """
            UPDATE source_registry SET status=?, robots_checked_at=?,
                consecutive_failures=CASE WHEN ? THEN consecutive_failures+1 ELSE 0 END
            WHERE id=?
            """,
            ("active" if run.status == "成功" else "degraded",
             fetcher.robots_checked_at.get(host), run.status == "失败", source["id"]),
        )


def search_notices(connection, query, limit=20):
    query = query.strip()
    if not query:
        return []
    if len(query) < 3:
        # FTS5's trigram tokenizer needs at least three characters for MATCH.
        return connection.execute(
            """
            SELECT * FROM campus_notices WHERE is_active=1
              AND instr(lower(title || ' ' || department || ' ' || category || ' ' ||
                              summary || ' ' || content_text), lower(?)) > 0
            ORDER BY published_at DESC, id DESC LIMIT ?
            """,
            (query, limit),
        ).fetchall()
    phrase = '"' + re.sub('"', '""', query) + '"'
    return connection.execute(
        """
        SELECT n.* FROM campus_notices_fts
        JOIN campus_notices AS n ON n.id=campus_notices_fts.rowid
        WHERE campus_notices_fts MATCH ? AND n.is_active=1
        ORDER BY rank, n.published_at DESC LIMIT ?
        """,
        (phrase, limit),
    ).fetchall()
