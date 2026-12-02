"""Read-only access to the official campus data and QA candidate fusion."""
from collections import Counter
from contextlib import ExitStack, closing, contextmanager, nullcontext
from datetime import date, datetime, timedelta
import errno
import fcntl
from heapq import nlargest
import json
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from threading import Lock
import unicodedata
from urllib.parse import unquote, urlsplit
from weakref import WeakValueDictionary, finalize
from zoneinfo import ZoneInfo

from campus_kb.entities import PLATFORM_TOPIC_ALIASES, teacher_name_key
from campus_kb.guards import redact_policy
from campus_kb.reconciler import body_hash, edition_year, policy_topic, title_key
from campus_kb.store import ROOT

COLLECTION = "campus_official_chunks"
OFFICIAL_SOURCE = "campus_kb_official"
_MAX_DOCUMENT_CHUNKS = 3
_EXPLICIT_EDITION = re.compile(r"(?<!\d)(20\d{2})\s*(?:学年度|学年|年度|年)?\s*(?:修订|修正)?版")
_SQLITE_IO_ERRORS = {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_IOERR,
                     sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CANTOPEN,
                     sqlite3.SQLITE_READONLY, sqlite3.SQLITE_FULL, sqlite3.SQLITE_PERM}
_NOTICE_CATEGORIES = {
    "教务": "教务通知", "科研": "科研通知", "图书馆": "图书馆通知",
    "公示": "答辩公示", "答辩": "答辩公示", "通知公告": "公告",
}
_NOTICE_ALIASES = {"大研": "大学生研究计划", "毕业照": "图像采集", "毕业拍照": "图像采集"}
_NOTICE_LABEL = re.compile(r"公告|通知|通告|公示|通报")
_SERVICE_TOPICS = (
    ("食堂", "餐厅", "餐饮", "就餐", "供餐"),
    ("校车", "班车", "交通车", "接驳车", "摆渡车"),
    ("校医院", "医务室", "门诊", "就诊", "挂号"),
    ("报修", "保修", "报障", "维修服务", "维修电话", "维修工单"),
)
_SERVICE_DISRUPTION = re.compile(r"停电|停水|停运|封闭|停诊|停业")
_CAMPUS_LOCATION = re.compile(r"(?:[东西南北中]|高新|太湖路)(?:校区|园区|区)|国金院")
_SERVICE_QUERY_FILLER = re.compile(r"在哪[里儿]?|怎么样|哪几[家个]|什么时候")
_NOTICE_CONTEXT = re.compile(
    r"(?:20\d{2}\s*年\s*)?\d{1,2}\s*月\s*\d{1,2}\s*日|\d{1,2}[:：]\d{2}|"
    r"截止|地点|教学楼|校区|学院.{0,8}(?:确定|安排)"
)
_UNIT_ALIASES = {"网安院": "网络空间安全学院", "网安学院": "网络空间安全学院",
                 "计算机学院": "计算机科学与技术学院"}
_HONORIFIC = r"(?:特任|讲席|长聘|预聘|兼职|助理|副)*(?:教授|研究员)|老师|博导|硕导|博士"
_QUERY_FILLER = re.compile(
    r"中国科学技术大学|中国科大|中科大|科大|是否有|有没有|有哪些|哪些人|哪些|或者|以及|名单|推荐|相关|请问|帮我"
)
_FACULTY_FILLER = re.compile(
    rf"{_HONORIFIC}|教师|导师|师资|成员|研究方向|研究领域|方向|领域|实验室|科研平台|研究中心|学院|院系"
)
_PLATFORM_LABEL = re.compile(
    r"(?:全国重点|国家级重点|国家重点|国家级|国家|重点)?实验室|(?:国家级|国家|全国|重点)?(?:研究中心|科研平台|研究院)"
)
_PLATFORM_NAME = re.compile(r"实验室|研究中心|研究院")
_PLATFORM_TYPES = {"laboratory", "research_center", "institute", "platform"}
_NATIONAL_PLATFORM_NAME = re.compile(
    r"国家.*(?:实验室|研究中心|计算中心|研究站)|全国重点实验室|量子信息与量子科技创新研究院|"
    r"未来网络试验设施|大尺度火灾国际联合研究中心"
)
_RESEARCH_SEPARATOR = re.compile(r"[、,;|/。\n]+")
_SCHOLAR_FIELDS = """
    SELECT s.id, s.name_zh, s.name_en, s.title, o.canonical_name AS org_unit, s.org_unit_id,
           s.research_areas, s.faculty_url, s.email_prefix, s.office_phone,
           s.course_db_teacher_name, s.source_url, s.source_tier
    FROM scholars s LEFT JOIN org_units o ON o.id=s.org_unit_id
"""


def _today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def is_sqlite_io_error(error: sqlite3.Error) -> bool:
    # Extended SQLite codes retain the primary error in the low byte.
    return getattr(error, "sqlite_errorcode", 0) & 0xff in _SQLITE_IO_ERRORS


def _read_db(path, *, immutable=False):
    uri = path.as_uri() + ("?mode=ro&immutable=1" if immutable else "?mode=ro")
    connection = sqlite3.connect(uri, uri=True, timeout=1)
    connection.row_factory = sqlite3.Row
    return closing(connection)


def current_release() -> Path | None:
    current = ROOT / "data/campus_kb_current"
    try:
        target = current.readlink()
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.EINVAL):
            return None
        raise
    return (current.parent / target).resolve()


@contextmanager
def _collection_copy(chroma):
    # PersistentClient can write during a query, even on an immutable release.
    import chromadb
    from chromadb.config import Settings

    with TemporaryDirectory(prefix="xiaowo-campus-") as copy:
        lock_path = chroma / ".sync.lock"
        with (lock_path.open("rb") if lock_path.is_file() else nullcontext()) as lock:
            if lock:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            shutil.copytree(chroma, copy, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".sync.lock"))
        with chromadb.PersistentClient(path=copy, settings=Settings(anonymized_telemetry=False)) as client:
            yield client.get_collection(COLLECTION, embedding_function=None)


class _VectorSnapshot:
    def __init__(self, path):
        self.path = path
        self.lock = Lock()
        self.cleanup = None
        self.signature = None
        self.collection = None

    @contextmanager
    def open(self):
        with self.lock:
            directory, index = self.path.stat(), (self.path / "chroma.sqlite3").stat()
            signature = (directory.st_dev, directory.st_ino, directory.st_mtime_ns,
                         index.st_ino, index.st_size, index.st_mtime_ns)
            if signature != self.signature:
                if self.cleanup is not None:
                    self.cleanup()
                self.signature = None
                resources = ExitStack()
                self.collection = resources.enter_context(_collection_copy(self.path))
                # Register last so process shutdown also closes Chroma before removing the directory.
                self.cleanup = finalize(self, resources.close)
                self.signature = signature
            yield self.collection


_snapshot_lock = Lock()
_snapshots = WeakValueDictionary()
_active_snapshot = None


def _snapshot_for(path):
    # Callers hold _snapshot_lock. Fixed-path retrievers and in-flight requests own their snapshots.
    path = path.resolve()
    snapshot = _snapshots.get(path)
    if snapshot is None:
        snapshot = _snapshots[path] = _VectorSnapshot(path)
    return snapshot


def _active_vectors():
    global _active_snapshot
    with _snapshot_lock:
        release = current_release()
        _active_snapshot = _snapshot_for(release / "chroma_campus") if release else None
        return release, _active_snapshot


def _tier(row):
    return int(row.get("source_tier") or (
        2 if row.get("is_official") or row.get("source_level") == "official_primary" else 4
    ))


def _published(row):
    value = row.get("published_at") or row.get("last_updated") or ""
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return date.min


def _weighted_score(row, today):
    age = max(0, (today - _published(row)).days)
    relevance = min(1.0, max(0.0, float(row.get("score") or 0)))
    if rank := row.get("lexical_recovery_rank"):
        # Strong BM25 matches can compete with vector hits after passing the
        # document coverage check. Keep the raw similarity in the response.
        relevance = max(relevance, 0.74 - 0.02 * rank)
    return relevance + 0.008 * (4 - _tier(row)) + 0.015 / (1 + age / 365)


def _lexical_form(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\bcet[- ]?(4|6)(?![0-9a-z])", lambda m: "四级" if m[1] == "4" else "六级", text)


def _query_grams(query):
    query = _lexical_form(query)
    query = re.sub(r"大([一二三四])(?=年级|学生|还能|能|可|是否|转|想|在|时|$|\s)", r"\1年级", query)
    query = re.sub(r"([一二三四])年级年级", r"\1年级", query)
    query = query.replace("换专业", "转专业")
    query = re.sub(r"能不报|直接报|先报(?!名)", " 报名 ", query)
    query = re.split(r"中国科学技术大学|科大|本科学习指南|还能|能否|多少|什么|"
                     r"(?<!\d)20\d{2}(?!\d)|[^\w]+", query)
    grams = {}
    for part in query:
        for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", part):
            if word.isascii():
                if len(word) >= 2:
                    grams[word] = 2
                continue
            for size, weight in ((2, 1), (3, 2)):
                for i in range(len(word) - size + 1):
                    gram = word[i:i + size]
                    grams[gram] = max(grams.get(gram, 0), weight)
            if 2 <= len(word) <= 7:
                # Delimited words carry more information than a partial match.
                grams[word] = len(word)
    return grams


def _body_relevance(row, grams):
    if not grams:
        return 0.0
    body = _lexical_form(row.get("content") or "").strip()
    title = _lexical_form(row.get("title") or "").strip()
    # Campus vectors prepend the title to every block. Count title hits much less than body hits.
    body = body.removeprefix(title)
    sentences = [re.sub(r"\s+", "", part) for part in re.split(r"[\n。！？；?!;]+", body) if part.strip()]
    matches = [{gram for gram in grams if gram in part} for part in sentences]
    all_matches = set().union(*matches)
    coverage = sum(grams[gram] for gram in all_matches)
    proximity = max((sum(grams[gram] for gram in hit) for hit in matches), default=0)
    title_matches = sum(weight for gram, weight in grams.items() if gram in title)
    scale = max(8, sum(grams.values()) / 3)
    return (0.12 * min(1, (coverage + .2 * title_matches) / scale)
            + 0.40 * min(1, proximity / scale))


def _candidate(identifier, title, content, score, url, department, published_at, tier, mode):
    return {
        "id": identifier, "title": title, "content": content, "score": round(score, 4),
        "source": url, "source_url": url, "display_url": url,
        "institution": department or "中国科学技术大学", "published_at": published_at or None,
        "source_level": "official_primary" if tier <= 2 else "official_secondary",
        "source_tier": tier, "is_official": tier <= 2, "retrieval_mode": mode,
    }


def _policy_chunks(row, tokens, minimum):
    from campus_kb.vector_index import chunks

    title = title_key(row["title"] + (row["version_label"] or ""))
    title_hits = sum(term in title for term in tokens)
    for offset, body in enumerate(chunks(row["content_text"])):
        content = title_key(body)
        body_hits = sum(term in content and term not in title for term in tokens)
        if title_hits + body_hits >= minimum:
            score = 0.45 + (0.35 * title_hits + 0.20 * body_hits) / len(tokens)
            candidate = _candidate(f"policy:{row['id']}:{offset}", row["title"], body, score,
                                   row["source_url"], row["department"], row["published_at"], row["source_tier"],
                                   "campus_sqlite")
            if row["version_label"]:
                candidate["version_label"] = row["version_label"]
            yield candidate


def _notice_terms(query):
    query = unicodedata.normalize("NFKC", query).casefold()
    for alias, label in _NOTICE_ALIASES.items():
        query = query.replace(alias, f" {label} ")
    pieces = re.split(
        r"[^\w]+|_|中国科学技术大学|科大|今年|之前|那场|啥时候|什么时候|最晚|"
        r"申请交上去|在哪儿|来着|哪天|几号|几点|谁定|通知|那边",
        query,
    )
    terms = []
    for piece in pieces:
        for term in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", piece):
            if len(term) > 8 and not term.isascii():
                terms.extend(term[i:i + 3] for i in range(len(term) - 2))
            else:
                terms.append(term)
    return list(dict.fromkeys(terms))[:32]


def _keyword_service_query(query):
    # Hash-based keyword vectors cannot connect e.g. 保修 with the campus service 报修.
    topics = [topic for topic, *aliases in _SERVICE_TOPICS
              if topic not in query and any(alias in query for alias in aliases)]
    if not topics:
        return query
    words = _SERVICE_QUERY_FILLER.sub(" ", _QUERY_FILLER.sub(" ", query)).split()
    return " ".join([*words, *topics])


def _notice_query(conn, terms, category, start, limit):
    filters = ["n.is_active=1"]
    params, hits = [], []
    source = "campus_notices n"
    columns = ("title", "department", "category", "summary", "content_text")
    order = "n.published_at DESC, n.id DESC"
    for term in terms:
        # Each term contributes at most once, even if it appears in several FTS columns.
        if len(term) >= 3:
            condition = "campus_notices_fts MATCH ?"
            values = [f'"{term}"']
        else:
            condition = " OR ".join(f"instr(lower({column}), ?) > 0" for column in columns)
            values = [term] * len(columns)
        hits.append(
            "SELECT rowid, instr(lower(title), ?) > 0 AS title_hit, ? AS term_length "
            f"FROM campus_notices_fts WHERE {condition}"
        )
        params.extend((term, len(term), *values))
    cte = ""
    if hits:
        cte = (f"WITH term_hits AS ({' UNION ALL '.join(hits)}), "
               "overlap AS (SELECT rowid, count(*) AS coverage, sum(title_hit) AS title_hits "
               "FROM term_hits GROUP BY rowid HAVING count(*) >= ? OR (? AND max(term_length) >= 3) "
               "OR (count(*) >= 2 AND max(CASE WHEN title_hit THEN term_length ELSE 0 END) >= 5)) ")
        params.extend((max(1 if len(terms) == 1 else 2, (len(terms) + 1) // 2), len(terms) == 2))
        source += " JOIN overlap ON overlap.rowid=n.id"
        order = "overlap.coverage DESC, overlap.title_hits DESC, " + order
    if category:
        filters.append("n.category=?")
        params.append(category)
    if start:
        filters.append("n.published_at>=? AND n.published_at<?")
        params.extend((start.isoformat(), (_today() + timedelta(days=1)).isoformat()))
    return conn.execute(
        f"{cte}SELECT n.* FROM {source} WHERE {' AND '.join(filters)} ORDER BY {order} LIMIT ?",
        (*params, limit),
    ).fetchall()


def _notice_summary(row, terms):
    body = row["content_text"] or row["summary"] or ""
    limit = 700
    if not terms:
        return (row["summary"] or body)[:limit]
    if len(body) <= limit:
        return body

    folded = body.casefold()
    anchors = {m.start() for term in terms for m in re.finditer(re.escape(term), folded)}
    if not anchors:
        return body[:limit]
    starts = {min(max(0, offset - 200), len(body) - limit) for offset in anchors}

    def score(start):
        text = folded[start:start + limit]
        coverage = sum(len(term) for term in terms if term in text)
        return (coverage, len(_NOTICE_CONTEXT.findall(text)), -start)

    start = max(starts, key=score)
    end = min(start + limit, len(body))
    prefix = "…" if start else ""
    suffix = "…" if end < len(body) else ""
    return prefix + body[start + len(prefix):end - len(suffix)] + suffix


class CampusKBRetriever:
    """Search the current campus release or the standalone Phase 1–2 files."""

    MIN_VECTOR_SIMILARITY = 0.45

    def __init__(self, db_path: Path | None = None, chroma_path: Path | None = None, *, immutable=False):
        self._db_path = Path(db_path).absolute() if db_path is not None else None
        self._chroma_path = Path(chroma_path).absolute() if chroma_path is not None else None
        self._immutable = immutable
        self._fixed_snapshot = None

    def _paths(self, release):
        if release is None:
            db, chroma = ROOT / "data/campus_kb.db", ROOT / "knowledge/chroma_campus"
        else:
            db, chroma = release / "campus_kb.db", release / "chroma_campus"
        return self._db_path or db, self._chroma_path or chroma

    def _database(self):
        release = current_release()
        db, _ = self._paths(release)
        return _read_db(db, immutable=self._immutable or (release is not None and self._db_path is None))

    def search_chunks(self, query: str, limit: int = 5) -> list[dict]:
        """Rank active vectors together with matching SQLite documents."""
        query = query.strip()
        limit = min(limit, 50)
        if not query or limit < 1:
            return []
        matches = []
        try:
            # Pin both indexes to the same release through embedding and lexical retrieval.
            release, snapshot = _active_vectors() if self._chroma_path is None else (current_release(), None)
            db, chroma = self._paths(release)
            if not db.is_file():
                return []
            matches = self._vectors(query, chroma, limit, immutable=self._immutable or snapshot is not None,
                                    snapshot=snapshot)
            covered = {row["source_url"] for row in matches}
            with _read_db(db, immutable=self._immutable or (release is not None and self._db_path is None)) as conn:
                matches.extend(self._lexical(query, conn, min(limit, 5) if covered else limit, covered))
        except OSError:
            return _rank_candidates(matches, query)[:limit]
        except sqlite3.DatabaseError as error:
            # A busy or damaged optional index still leaves usable vector hits.
            if not is_sqlite_io_error(error):
                raise
        return _rank_candidates(matches, query)[:limit]

    def _vectors(self, query, chroma, limit, *, immutable, snapshot=None):
        from chromadb.errors import InternalError, NotFoundError, VersionMismatchError
        from knowledge.vector_store import EmbeddingAPIError, encode_query_cached, shared_embedder

        try:
            collection_db = chroma / "chroma.sqlite3"
            if not collection_db.is_file():
                return []
            with _read_db(collection_db, immutable=immutable) as conn:
                stored = conn.execute("SELECT dimension FROM collections WHERE name=?",
                                      (COLLECTION,)).fetchone()
            if not stored or not stored["dimension"]:
                return []
            embedder, mode = shared_embedder()
            vector_query = _keyword_service_query(query) if mode == "fallback" else query
            vector = encode_query_cached(vector_query, embedder=(embedder, mode))
            if len(vector) != stored["dimension"]:
                return []

            if immutable and snapshot is None:
                with _snapshot_lock:
                    self._fixed_snapshot = snapshot = _snapshot_for(chroma)
            source = snapshot.open() if snapshot is not None else _collection_copy(chroma)
            with source as collection:
                pool = min(limit * 8, collection.count())
                if not pool:
                    return []
                raw = collection.query(query_embeddings=[vector], n_results=pool,
                                       where={"$or": [{"is_active": True}, {"is_active": 1}]},
                                       include=["documents", "metadatas", "distances"])
        except (OSError, InternalError, NotFoundError, VersionMismatchError, EmbeddingAPIError):
            return []
        except sqlite3.DatabaseError as error:
            if not is_sqlite_io_error(error):
                raise
            return []
        threshold = self.MIN_VECTOR_SIMILARITY
        candidates = [
            _candidate(identifier, meta["doc_title"], body, 1 - distance, meta["source_url"],
                       meta.get("department"), meta.get("published_at"), meta["source_tier"], "campus_vector")
            for identifier, body, meta, distance in zip(
                raw["ids"][0], raw["documents"][0], raw["metadatas"][0], raw["distances"][0])
            if 1 - distance >= threshold
        ]
        if mode != "api":
            return candidates
        grams = _query_grams(query)
        # Borderline API hits need lexical support. Keyword embeddings already measure lexical overlap.
        return [row for row in candidates if len(grams) < 2 or row["score"] >= threshold + .06
                or _body_relevance(row, grams) >= .075]

    @staticmethod
    def _lexical(query, conn, limit, covered=()):
        normalized = unicodedata.normalize("NFKC", query).casefold()
        normalized = _EXPLICIT_EDITION.sub(r" \1 ", normalized)
        tokens = list(dict.fromkeys(re.findall(r"[a-z0-9]+|[^\W_a-z0-9]+", normalized)))[:32]
        if not tokens:
            return []
        matches = []
        minimum = min(2, len(tokens))
        sql = """
            SELECT p.*, COALESCE(o.canonical_name, s.department) AS department
            FROM policy_docs p JOIN source_registry s ON s.id=p.source_id
            LEFT JOIN org_units o ON o.id=p.issuing_unit_id AND o.is_active=1
            WHERE p.is_active=1 AND p.content_text IS NOT NULL
        """
        params = []
        if covered:
            # Keep passage splitting bounded to a few additional documents. Prefer exact
            # titles/editions while allowing a rare term that appears only in the body.
            heading = "lower(p.title || coalesce(p.version_label, ''))"
            sql += f"""
                AND p.source_url NOT IN ({','.join('?' for _ in covered)})
                AND EXISTS (SELECT 1 FROM json_each(?) WHERE instr({heading}, value)
                                                        OR instr(lower(p.content_text), value))
                ORDER BY (SELECT count(*) FROM json_each(?) WHERE instr({heading}, value)) DESC,
                         p.published_at DESC, p.id LIMIT ?
            """
            terms = json.dumps(tokens, ensure_ascii=False)
            params = [*covered, terms, terms, limit * 2]
        for row in conn.execute(sql, params):
            passages = _policy_chunks(row, tokens, minimum)
            matches.extend(nlargest(_MAX_DOCUMENT_CHUNKS, passages, key=lambda p: p["score"]) if covered else passages)
        for row in _notice_query(conn, tokens, "", None, limit * 4):
            if row["source_url"] in covered:
                continue
            body = row["content_text"] or row["summary"] or row["title"]
            title = title_key(row["title"])
            text = title_key(body)
            title_hits = sum(term in title for term in tokens)
            body_hits = sum(term in text and term not in title for term in tokens)
            if title_hits + body_hits >= minimum or query in (row["department"], row["category"]):
                score = 0.45 + (0.35 * title_hits + 0.20 * body_hits) / len(tokens)
                matches.append(_candidate(
                    f"notice:{row['id']}", row["title"], body[:700], score, row["source_url"],
                    row["department"], row["published_at"], row["source_tier"], "campus_sqlite",
                ))
        acronyms = {term: re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])")
                    for term in tokens if term.isascii() and len(term) >= 2 and not term.isdigit()}
        if acronyms:
            for lab in _matching_labs(conn, query, acronyms, (), limit):
                url = lab["lab_url"] or lab["source_url"]
                if url in covered:
                    continue
                body = redact_policy(" ".join(filter(None, (lab["name"], lab["research_areas"], lab["summary"]))))
                matches.append(_candidate(f"lab:{url}", lab["name"], body[:700], 0.75, url,
                                          lab["org_unit"], "", lab["source_tier"], "campus_sqlite"))
        return matches

    def search_notices(self, query: str = "", category: str = "", days: int = 30, limit: int = 8) -> list[dict]:
        """Rank active notices by keyword coverage, then title match and recency."""
        if days < 0 or limit < 1:
            return []
        terms = _notice_terms(query)
        if not terms and query.strip():
            return []
        category = category.strip()
        category = _NOTICE_CATEGORIES.get(category, category)
        days, limit = min(days, 36500), min(limit, 50)
        windows = (days, 90) if days == 30 else (days,)
        categories = (category, "") if category else ("",)
        today = _today()
        try:
            with self._database() as conn:
                rows = []
                for window in windows:
                    for selected_category in categories:
                        rows = _notice_query(conn, terms, selected_category, today - timedelta(days=window), limit)
                        if rows:
                            break
                    if rows:
                        break
            return [{
                "title": row["title"], "category": row["category"], "department": row["department"],
                "summary": _notice_summary(row, terms), "deadline_at": row["deadline_at"],
                "published_at": row["published_at"], "source_url": row["source_url"],
                "source": OFFICIAL_SOURCE, "source_tier": row["source_tier"],
            } for row in rows]
        except (OSError, RuntimeError, sqlite3.Error):
            return []

    def query_faculty_and_org(self, query: str, org_unit: str = "", limit: int = 8) -> dict:
        """Resolve active official units and search their public faculty records."""
        empty = {"org_units": [], "scholars": [], "labs": []}
        query, org_unit = query.strip(), org_unit.strip()
        if limit < 1 or not (query or org_unit):
            return empty
        limit = min(limit, 50)
        try:
            with self._database() as conn:
                units = [dict(row) for row in conn.execute("""
                    SELECT o.*, p.canonical_name AS parent
                    FROM org_units o LEFT JOIN org_units p ON p.id=o.parent_id AND p.is_active=1
                    WHERE o.is_active=1 ORDER BY o.source_tier, o.canonical_name
                """)]
                for row in units:
                    row["aliases"] = json.loads(row["aliases_json"])
                    labels = [row["canonical_name"], *row["aliases"], row["admissions_code"] or ""]
                    labels.extend(alias for alias, label in _UNIT_ALIASES.items() if label == row["canonical_name"])
                    row["keys"] = {_unit_key(label) for label in labels}
                    # Topic synonyms recall the platform without restricting the faculty search to it.
                    row["identity_keys"] = row["keys"] - {
                        _unit_key(alias) for alias in PLATFORM_TOPIC_ALIASES.get(row["canonical_name"], ())
                    }
                unit_query = re.split(r"官网|全称", query, maxsplit=1)[0]
                queried_units = (_matching_units(units, _unit_key(unit_query))
                                 or _matching_units(units, _unit_key(_QUERY_FILLER.sub("", unit_query))))
                selected = _matching_units(units, _unit_key(org_unit), partial=True) if org_unit else queried_units
                if org_unit and not selected:
                    return empty
                fields = ("canonical_name", "aliases", "unit_type", "parent", "admissions_code",
                          "source_url", "source_tier")
                platform_query = _unit_key(_QUERY_FILLER.sub("", query).removeprefix("全校"))
                if (not selected and _PLATFORM_LABEL.search(platform_query)
                        and re.fullmatch(r"[和与或的]*", _PLATFORM_LABEL.sub("", platform_query))):
                    platforms = [unit for unit in units if unit["unit_type"] in _PLATFORM_TYPES
                                 or _PLATFORM_NAME.search(unit["canonical_name"])]
                    national = [unit for unit in platforms if _NATIONAL_PLATFORM_NAME.search(unit["canonical_name"])]
                    if limit == 8:
                        limit = 50
                        if national and re.search(r"国家|全国", platform_query) and "科研平台" not in platform_query:
                            platforms = national
                    platforms.sort(key=lambda unit: not _NATIONAL_PLATFORM_NAME.search(unit["canonical_name"]))
                    return {**empty, "org_units": [{**{key: unit[key] for key in fields}, "source": OFFICIAL_SOURCE}
                                                   for unit in platforms[:limit]]}
                filters, params = ["s.is_active=1", "(s.org_unit_id IS NULL OR o.is_active=1)"], []
                if selected:
                    filters.append("s.org_unit_id IN (" + ",".join("?" for _ in selected) + ")")
                    params.extend(row["id"] for row in selected)
                selected_ids = {row["id"] for row in selected}
                person_query = "" if any(row["id"] in selected_ids for row in queried_units) else query
                text = _faculty_query_text(person_query, selected)
                name = teacher_name_key(text).casefold()
                terms = list(dict.fromkeys(term for term in re.findall(r"[^\W_]+", text) if len(term) >= 2))[:12]
                if not name and not selected:
                    return empty
                patterns = {
                    term: re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])")
                    if term.isascii() else re.compile(re.escape(term))
                    for term in terms
                }
                where = " AND ".join(filters)
                available = [dict(row) for row in conn.execute(f"""
                    {_SCHOLAR_FIELDS}
                    WHERE {where}
                    ORDER BY s.source_tier, s.published_at DESC, s.id
                """, params)]
                scholars = []
                exact_ids = set()
                if name:
                    ranked = [(_faculty_score(row, name, patterns), row) for row in available]
                    ranked.sort(key=lambda match: match[0], reverse=True)
                    exact_people = [row for score, row in ranked if score[0]][:limit]
                    exact_ids = {row["id"] for row in exact_people}
                    scholars = exact_people or [row for score, row in ranked if any(score)][:limit]
                topic_platforms = _matching_platform_topics(units, patterns) if patterns and not selected and not exact_ids else []
                labs = _matching_labs(conn, query, patterns, selected_ids, limit, exact_ids=exact_ids)
                known_ids = {row["id"] for row in scholars}
                for lab in labs:
                    scholar_id = lab["scholar_id"]
                    if scholar_id is None or scholar_id in known_ids:
                        continue
                    row = conn.execute(f"""
                        {_SCHOLAR_FIELDS}
                        WHERE s.is_active=1 AND (s.org_unit_id IS NULL OR o.is_active=1) AND s.id=?
                    """, (scholar_id,)).fetchone()
                    if row:
                        if title_key(lab["name"]) in title_key(query):
                            scholars.insert(0, dict(row))
                        else:
                            scholars.append(dict(row))
                        known_ids.add(scholar_id)
                org_fallback = bool(org_unit and not scholars and available)
                if org_fallback or not name:
                    ordered = {row["id"]: row for row in (*scholars, *available)}
                    scholars = list(ordered.values())
                scholars = scholars[:limit]
            associated = {row.pop("org_unit_id") for row in scholars}
            associated.update(row.pop("org_unit_id") for row in labs)
            for row in scholars:
                row.pop("name_en")
                row.pop("id")
            linked_units = topic_platforms + [unit for unit in units if unit["id"] in associated]
            matched_units = selected or list({unit["id"]: unit for unit in linked_units}.values())
            return {
                "org_units": [{**{key: row[key] for key in fields}, "source": OFFICIAL_SOURCE}
                              for row in matched_units[:limit]],
                "scholars": [{**row, "source": OFFICIAL_SOURCE} for row in scholars],
                "labs": [{**row, "source": OFFICIAL_SOURCE} for row in labs],
                **({"match_mode": "org_fallback"} if org_fallback else {}),
            }
        except (OSError, RuntimeError, sqlite3.Error, ValueError):
            return empty


def _matching_platform_topics(units, patterns):
    matches = []
    for unit in units:
        if unit["unit_type"] not in _PLATFORM_TYPES:
            continue
        labels = [_lexical_form(label) for label in (unit["canonical_name"], *unit["aliases"])]
        hits = sum(any(pattern.search(label) for label in labels) for pattern in patterns.values())
        if hits:
            matches.append((hits, unit))
    matches.sort(key=lambda match: match[0], reverse=True)
    return [unit for _, unit in matches]


def _matching_labs(conn, query, patterns, selected_ids, limit, *, exact_ids=()):
    # The read-only service can still be pointed at a release created before lab ingestion.
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_labs'").fetchone():
        return []
    normalized = title_key(query)
    ranked = []
    for row in conn.execute("""
        SELECT l.name, l.leader_name, s.id AS scholar_id, l.org_unit_id,
               o.canonical_name AS org_unit, s.org_unit_id AS leader_org_id,
               l.research_areas, l.summary, l.lab_url, l.source_url, l.source_tier
        FROM research_labs l
        LEFT JOIN scholars s ON s.id=l.scholar_id AND s.is_active=1
        LEFT JOIN org_units o ON o.id=l.org_unit_id AND o.is_active=1
        WHERE l.is_active=1 ORDER BY l.source_tier, l.id
    """):
        if selected_ids and (row["org_unit_id"] or row["leader_org_id"]) not in selected_ids:
            continue
        title = title_key(row["name"])
        named = bool(title and (title == normalized or (len(title) >= 4 and title in normalized)))
        title_hits = sum(term in title for term in patterns)
        areas = _lexical_form(row["research_areas"] or "")
        summary = _lexical_form(row["summary"] or "")
        area_hits = sum(bool(pattern.search(areas)) for pattern in patterns.values())
        body_hits = sum(bool(pattern.search(summary)) for pattern in patterns.values())
        leader_hit = bool(row["leader_name"] and title_key(row["leader_name"]) in patterns)
        if exact_ids:
            # A lab can be linked by scholar ID even when its page omits the leader label.
            if row["scholar_id"] is not None:
                leader_hit = row["scholar_id"] in exact_ids
            if not leader_hit:
                continue
        if not any((named, title_hits, area_hits, body_hits, leader_hit)) and (patterns or not selected_ids):
            continue
        item = dict(row)
        item.pop("leader_org_id")
        ranked.append(((named, title_hits, area_hits, leader_hit, body_hits, bool(row["scholar_id"]),
                        bool(row["leader_name"]), bool(row["research_areas"])), title, item))
    ranked.sort(key=lambda hit: hit[0], reverse=True)
    results, seen = [], {}
    for _, title, row in ranked:
        leaders = seen.setdefault(title, set())
        if leaders and (not row["leader_name"] or None in leaders or row["leader_name"] in leaders):
            continue
        leaders.add(row["leader_name"])
        results.append(row)
        if len(results) == limit:
            break
    return results


def _unit_key(value):
    return title_key(re.sub(r"^(?:中国科学技术大学|中国科大|科大)(?=.)", "", value).removesuffix("的"))


def _matching_units(units, key, *, partial=False):
    if not key:
        return []
    keys = "keys" if partial else "identity_keys"
    exact = [row for row in units if key in row[keys]]
    if exact or not partial or len(key) < 3 or key.isdecimal():
        return exact
    matches = [row for row in units if key in _unit_key(row["canonical_name"])]
    return matches if len(matches) == 1 else []


def _faculty_query_text(query, units):
    text = _lexical_form(query)
    labels = {label for unit in units for label in (unit["canonical_name"], *unit["aliases"]) if label}
    for label in sorted(labels, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(_lexical_form(label))}(?=$|\W|的|{_FACULTY_FILLER.pattern})", " ", text)
    text = re.sub(r"(?:老师|教授)做|研究方向\s*[是为:]|找做|那班", " ", text)
    text = re.sub(r"或者|或", " ", text)
    text = _FACULTY_FILLER.sub(" ", _QUERY_FILLER.sub(" ", text))
    text = re.sub(r"^\s*(?:几[位名个]\s*)?做(?=\S)", "", text)
    return re.sub(r"(?:^[的\s]+|[的啊呀呢吗\s。？！?!]+$)", "", text)


def _faculty_score(row, name, patterns):
    names = [teacher_name_key(value).casefold() for value in (row["name_zh"], row["name_en"]) if value]
    areas = _lexical_form(row["research_areas"] or "")
    exact_areas = {area.strip() for area in _RESEARCH_SEPARATOR.split(areas)}
    matched = sum(bool(pattern.search(areas)) for pattern in patterns.values())
    exact = sum(term in exact_areas for term in patterns)
    return name in names, any(value in patterns for value in names), matched, exact, any(name in value for value in names)


def _url_key(row):
    url = row.get("source_url") or row.get("display_url") or row.get("source") or ""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return parsed.netloc.casefold() + unquote(parsed.path).rstrip("/") + ("?" + parsed.query if parsed.query else "")
    return ""


def _title_identity(row):
    title = row.get("title") or ""
    year = edition_year(title) or edition_year(row.get("version_label"))
    return (policy_topic(title), year) if year else (title_key(title), None)


def _distinct(rows):
    ids, urls, titles, results = set(), set(), set(), []
    fingerprints = {}
    for row in rows:
        identifier = row.get("id") or row.get("chunk_id")
        url, title = _url_key(row), _title_identity(row)
        body = row.get("content") or ""
        heading = row.get("title") or ""
        fingerprint = body_hash(body.removeprefix(heading).strip() if heading else body)
        editions = fingerprints.get(fingerprint, ())
        # Identical wording can be a valid citation in each explicitly dated edition of a policy.
        repeated = any(not (topic == title[0] and year and title[1] and year != title[1])
                       for topic, year in editions)
        if ((identifier and identifier in ids) or repeated
                or (not fingerprint and ((url and url in urls) or (title[0] and title in titles)))):
            continue
        if identifier:
            ids.add(identifier)
        if fingerprint:
            fingerprints.setdefault(fingerprint, []).append(title)
        if url:
            urls.add(url)
        if title[0]:
            titles.add(title)
        results.append(row)
    return results


def _document_key(row):
    url, title = _url_key(row), _title_identity(row)
    identifier = str(row.get("id") or row.get("chunk_id") or "")
    if url and "/" in url.split("?", 1)[0]:
        return (url, title[1])
    if parent := re.fullmatch(r"(.+)_chunk\d+", identifier):
        # Multiple legacy FAQs can cite the same department home page.
        return ("faq", parent[1])
    return (url, title[1]) if url else title if title[0] else (identifier,)


def _notice_matches_service(row, terms):
    title = row.get("title") or ""
    is_notice = (str(row.get("id") or "").startswith("notice:")
                 or row.get("category") == "announcement" or _NOTICE_LABEL.search(title))
    if not is_notice:
        return True
    text = title + "\n" + (row.get("content") or "")
    return any(term in text for term in terms)


def _service_notice_terms(query):
    if _NOTICE_LABEL.search(query):
        return set()
    terms = set()
    for aliases in _SERVICE_TOPICS:
        if any(alias in query for alias in aliases):
            terms.update(aliases)
    if terms:
        # Other specific subjects (e.g. 九价疫苗) can support a notice even if it
        # doesn't name the service. Ignore campus names and question words.
        detail = _CAMPUS_LOCATION.sub(" ", _QUERY_FILLER.sub(" ", query))
        detail = _SERVICE_QUERY_FILLER.sub(" ", detail)
        terms.update(gram for gram in _query_grams(detail) if len(gram) >= 3)
        terms.update(_SERVICE_DISRUPTION.findall(query))
    return terms


def _rank_candidates(candidates, query=""):
    today = _today()
    grams = _query_grams(query)
    if service_terms := _service_notice_terms(query):
        candidates = [row for row in candidates if _notice_matches_service(row, service_terms)]
    requested_editions = {int(year) for year in _EXPLICIT_EDITION.findall(unicodedata.normalize("NFKC", query))}
    scores = {}
    for row in candidates:
        lexical = _body_relevance(row, grams)
        # BM25 recovery already incorporates lexical evidence at the document level.
        if row.get("lexical_recovery_rank"):
            lexical *= 0.45
        scores[id(row)] = _weighted_score(row, today) + lexical
    # For copies of the same document, retain the most authoritative, freshest copy.
    candidates = _distinct(sorted(candidates, key=lambda row: (
        _tier(row), -_published(row).toordinal(), -scores[id(row)],
    )))
    editions, weights = {}, {}
    for row in candidates:
        topic, year = _title_identity(row)
        if topic and year:
            editions.setdefault(topic, set()).add(year)
            weights[topic] = max(weights.get(topic, 0), scores[id(row)])

    def key(row):
        topic, year = _title_identity(row)
        score = scores[id(row)]
        if year and len(editions.get(topic, ())) > 1:
            return (-weights[topic], -(year in requested_editions), -year, -score, _tier(row), -_published(row).toordinal())
        return (-score, 0, 0, -score, _tier(row), -_published(row).toordinal())

    counts = Counter()
    results = []
    for row in sorted(candidates, key=key):
        document = _document_key(row)
        if counts[document] < _MAX_DOCUMENT_CHUNKS:
            results.append(row)
            counts[document] += 1
    return results


def fused_knowledge_search(query, faq_search, approved_search=None, *, check_cancelled=None,
                          approved_limitations=None):
    """Share the search_faq fusion between the web adapter and the default QA graph."""
    check = check_cancelled or (lambda: None)
    check()
    try:
        result = dict(faq_search(query))
    except Exception:
        result = {"found": False, "results": [], "error": "本地知识索引暂不可用。"}
    candidates = list(result.get("results") or []) if result.get("found") else []
    check()
    candidates.extend(CampusKBRetriever().search_chunks(query))
    if approved_search is not None:
        check()
        try:
            approved = approved_search(query)
            if approved.get("found"):
                candidates.extend(approved.get("results") or [])
        except Exception:
            if approved_limitations is not None:
                approved_limitations.append("已批准知识索引暂不可用。")
    candidates = _rank_candidates(candidates, query)
    if candidates:
        result.pop("error", None)
    return {**result, "found": bool(candidates), "results": candidates,
            "top_score": max((float(row.get("score") or 0) for row in candidates),
                             default=result.get("top_score", 0.0))}
