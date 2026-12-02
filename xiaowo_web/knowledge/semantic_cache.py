"""语义缓存：公共知识问答的「问题→答案」加速层（v1）。

- 命中：query embedding 与缓存条目余弦相似度 ≥ 阈值（默认 0.92，宁缺勿滥）且未过期
- 失效：校园 KB、FAQ 向量库或 production 审核代次变更后，旧答案不再命中
- 存储：独立 SQLite（与 review.db 同目录），条目量小（数百级），逐条余弦足矣
- 来源：**连同原始 sources 一起存**（2026-09-17 修 P1-3），命中时还原 —— 否则缓存回答
  只剩一条「语义缓存回答」占位来源，用户无从核对、反馈分诊也拿不到 URL
- 隔离：demo / production 命名空间分开；个人数据工具参与的回答一律不写缓存
"""

from __future__ import annotations

from array import array
from collections import OrderedDict
from contextlib import closing, contextmanager
import json
import logging
import math
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_THRESHOLD = 0.92
DEFAULT_TTL_SECONDS = 86400.0  # 24h：校园知识时效性强，宁可短
# 联网条目单独一套短 TTL（2026-09-18）：联网内容没有 chunk hash 可做定向失效，
# 来源里还常有未核实公众号/自媒体，不能用本地那套 24h 来管。
DEFAULT_WEB_TTL_SECONDS = 1800.0  # 30 分钟
_MAX_DECODED_VECTORS = 512

_SCHEMA = """
CREATE TABLE IF NOT EXISTS semantic_cache(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    namespace TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    structured TEXT NOT NULL DEFAULT '[]',
    embedding TEXT NOT NULL,
    source_hashes TEXT NOT NULL,
    sources TEXT NOT NULL DEFAULT '[]',
    kind TEXT NOT NULL DEFAULT 'local',
    claim_status TEXT NOT NULL DEFAULT 'confirmed',
    limitations TEXT NOT NULL DEFAULT '[]',
    policy_version INTEGER NOT NULL DEFAULT 0,
    kb_release_id TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS semantic_cache_structured(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cache_id INTEGER NOT NULL,
    structured TEXT NOT NULL
);
"""


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Add missing columns while the initializer holds the database write lock."""
    cols = [row[1] for row in conn.execute("PRAGMA table_info(semantic_cache)").fetchall()]
    if "structured" not in cols:
        conn.execute("ALTER TABLE semantic_cache ADD COLUMN structured TEXT NOT NULL DEFAULT '[]'")
    if "sources" not in cols:
        # 2026-09-17 修 P1-3：缓存回答的**原始来源**（命中时还原给用户/反馈分诊）
        conn.execute("ALTER TABLE semantic_cache ADD COLUMN sources TEXT NOT NULL DEFAULT '[]'")
    if "kind" not in cols:
        # 2026-09-18：来源类型（local=本地知识库，web=联网检索/合并）——决定 TTL 与
        # 命中时能否声称"已确认"
        conn.execute("ALTER TABLE semantic_cache ADD COLUMN kind TEXT NOT NULL DEFAULT 'local'")
    if "limitations" not in cols:
        # 2026-09-18：限制说明必须跟着答案一起存，否则联网答案的"未核实来源""未命中
        # 官方来源"等警示会在命中时丢掉
        conn.execute("ALTER TABLE semantic_cache ADD COLUMN limitations TEXT NOT NULL DEFAULT '[]'")
    if "policy_version" not in cols:
        # 0 means unknown legacy provenance, not a safely shareable answer.
        conn.execute("ALTER TABLE semantic_cache ADD COLUMN policy_version INTEGER NOT NULL DEFAULT 0")
    if "kb_release_id" not in cols:
        conn.execute("ALTER TABLE semantic_cache ADD COLUMN kb_release_id TEXT NOT NULL DEFAULT ''")
    if "claim_status" not in cols:
        conn.execute("ALTER TABLE semantic_cache ADD COLUMN claim_status TEXT NOT NULL DEFAULT 'confirmed'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_cache_release "
                 "ON semantic_cache(namespace, kb_release_id, created_at, kind)")


def _active_production_generation(review_db: Path) -> str | None:
    if not os.path.isfile(review_db):
        return None
    # Read committed activations, including ones still in the review DB's WAL.
    uri = review_db.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as conn:
        try:
            row = conn.execute(
                "SELECT generation_id FROM active_index_state WHERE namespace = 'production'"
            ).fetchone()
        except sqlite3.OperationalError as exc:
            if str(exc) == "no such table: active_index_state":
                return None
            raise
    return row[0] if row else None


def current_kb_release_id() -> str:
    from campus_kb.retrieval import current_release
    from config import CHROMA_PERSIST_DIR
    from xiaowo_web.settings import PROJECT_ROOT

    release = current_release()
    campus_id = release.name if release is not None else ""
    try:
        stat = (Path(CHROMA_PERSIST_DIR) / "chroma.sqlite3").stat()
        faq = (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        faq = None
    review_db = Path(os.environ.get("XIAOWO_REVIEW_DB_PATH", PROJECT_ROOT / "data" / "review.db"))
    generation = _active_production_generation(review_db)
    if faq is None and generation is None:
        return campus_id
    # A campus release basename cannot contain '/'. Keep it available for source-level checks.
    return campus_id + "/" + json.dumps([faq, generation], separators=(",", ":"))


@contextmanager
def optional_cache_io():
    try:
        yield
    except (OSError, sqlite3.DatabaseError) as exc:
        from campus_kb.retrieval import is_sqlite_io_error

        if isinstance(exc, sqlite3.DatabaseError) and not is_sqlite_io_error(exc):
            raise
        logging.getLogger(__name__).warning("语义缓存暂不可用：%s", type(exc).__name__)


class SemanticCache:
    def __init__(
        self,
        db_path: Path | str,
        *,
        embedder=None,
        threshold: float = DEFAULT_THRESHOLD,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        web_ttl_seconds: float = DEFAULT_WEB_TTL_SECONDS,
    ) -> None:
        self.db_path = Path(db_path)
        self._embedder = embedder  # 注入（测试）；默认延迟复用知识库共享 embedder
        self.threshold = threshold
        self.ttl = ttl_seconds
        self.web_ttl = web_ttl_seconds
        self._lock = threading.RLock()
        self._ready = False
        self._decoded_vectors: OrderedDict[tuple[int, float], tuple[array, float]] = OrderedDict()

    # ── 基础 ──

    @contextmanager
    def _connect(self):
        if not self._ready:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as conn, conn:
            conn.row_factory = sqlite3.Row
            if not self._ready:
                # Multiple app instances can open the same legacy database.
                conn.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
                _ensure_columns(conn)
                conn.commit()
                self._ready = True
            yield conn

    def _embed(self, text: str) -> list[float] | None:
        if self._embedder is not None:
            return self._embedder(text)
        from knowledge.vector_store import EmbeddingAPIError, encode_query_cached

        try:
            return encode_query_cached(text)
        except EmbeddingAPIError:
            return None  # Provider unavailable; continue without shared answer caching.

    def _decoded_vector(
        self, conn: sqlite3.Connection, row: sqlite3.Row, *, retain: bool,
    ) -> tuple[array, float] | None:
        key = (row["id"], row["created_at"])
        if key in self._decoded_vectors:
            self._decoded_vectors.move_to_end(key)
            return self._decoded_vectors[key]
        encoded = conn.execute("SELECT embedding FROM semantic_cache WHERE id = ? AND created_at = ?", key).fetchone()
        if encoded is None:
            return None
        try:
            vector = array("d", json.loads(encoded["embedding"]))
        except (ValueError, TypeError, OverflowError):
            return None  # Ignore a malformed embedding in the optional cache database.
        decoded = vector, math.hypot(*vector)
        if retain:
            self._decoded_vectors[key] = decoded
            if len(self._decoded_vectors) > _MAX_DECODED_VECTORS:
                self._decoded_vectors.popitem(last=False)
        return decoded

    # ── 查询 / 写入 ──

    def lookup(self, question: str, namespace: str, *, now: float | None = None) -> dict[str, Any] | None:
        """语义命中则返回 {answer, score, created_at, cache_id}；否则 None。"""
        if not (question or "").strip():
            return None
        timestamp = time.time() if now is None else now
        query_vec = self._embed(question)
        if query_vec is None or not (query_norm := math.hypot(*query_vec)):
            return None
        release_id = current_kb_release_id()
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at FROM semantic_cache WHERE namespace = ? AND kb_release_id = ? "
                "AND created_at > ? "
                "AND created_at > CASE kind WHEN 'web' THEN ? ELSE ? END ORDER BY created_at DESC",
                (namespace, release_id, timestamp - max(self.web_ttl, self.ttl),
                 timestamp - self.web_ttl, timestamp - self.ttl),
            )
            best, best_score = None, 0.0
            for index, row in enumerate(rows):
                # A large cold scan must not evict the newest vectors as it reaches older rows.
                decoded = self._decoded_vector(conn, row, retain=index < _MAX_DECODED_VECTORS)
                if decoded is None:
                    continue
                vec, norm = decoded
                if not norm or len(query_vec) != len(vec):
                    continue
                score = math.sumprod(query_vec, vec) / (query_norm * norm)
                if score >= self.threshold and score > best_score:
                    best, best_score = row, score
            if best is None:
                return None
            best = conn.execute(
                "SELECT id, created_at, question, answer, structured, sources, kind, claim_status, "
                "limitations, policy_version FROM semantic_cache WHERE id = ? AND created_at = ?",
                (best["id"], best["created_at"]),
            ).fetchone()
            if best is None:
                return None
            try:
                metadata = {key: json.loads(best[key]) for key in ("structured", "sources", "limitations")}
            except (TypeError, ValueError, RecursionError):
                return None
            if not all(isinstance(value, list) for value in metadata.values()):
                return None
            if current_kb_release_id() != release_id:
                return None
            updated = conn.execute(
                "UPDATE semantic_cache SET hit_count = hit_count + 1 WHERE id = ? AND created_at = ?",
                (best["id"], best["created_at"]),
            )
            if not updated.rowcount:
                return None
            return {
                **metadata,
                "question": best["question"],
                "policy_version": best["policy_version"],
                "answer": best["answer"],
                "kind": best["kind"],
                "claim_status": best["claim_status"],
                "score": round(best_score, 4),
                "created_at": best["created_at"],
                "cache_id": best["id"],
            }

    def store(
        self,
        question: str,
        answer: str,
        namespace: str,
        *,
        source_hashes: list[str] | None = None,
        structured: list[dict] | None = None,
        sources: list[dict] | None = None,
        kind: str = "local",
        claim_status: str = "confirmed",
        limitations: list[str] | None = None,
        policy_version: int = 0,
        kb_release_id: str | None = None,
        now: float | None = None,
    ) -> bool:
        if not (question or "").strip() or not (answer or "").strip():
            return False
        from xiaowo_web.chat import cache_policy

        if limitations is None:
            limitations = []
        release_id = current_kb_release_id()
        if kb_release_id is not None and kb_release_id != release_id:
            return False
        if policy_version == cache_policy.CACHE_POLICY_VERSION and not cache_policy.limitations_allow_cache(limitations):
            return False
        # Campus source records can carry just the producing campus release.
        campus_id = release_id.partition("/")[0]
        if any(s.get("kb_release_id", release_id) not in (release_id, campus_id) for s in sources or []):
            return False
        timestamp = time.time() if now is None else now
        vec = self._embed(question)
        if vec is None:
            return False
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO semantic_cache(namespace, question, answer, structured, embedding, "
                "source_hashes, sources, kind, claim_status, limitations, created_at, policy_version, kb_release_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    namespace,
                    question.strip(),
                    answer.strip(),
                    json.dumps(structured or [], ensure_ascii=False),
                    json.dumps(vec),
                    json.dumps(sorted(set(source_hashes or []))),
                    json.dumps(list(sources or []), ensure_ascii=False),
                    "web" if str(kind) == "web" else "local",
                    claim_status,
                    json.dumps(limitations, ensure_ascii=False),
                    timestamp,
                    policy_version if type(policy_version) is int else 0,
                    release_id,
                ),
            )
        return True

    # ── 失效 / 管理 ──

    def invalidate_missing(self, new_hashes: set[str] | list[str], namespace: str | None = None) -> int:
        """定向失效：答案引用的 chunk hash 不在新发布集合中（依据已变化）则删除。"""
        new_set = {h for h in (new_hashes or []) if h}
        if not new_set:
            return 0
        removed = 0
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at, source_hashes FROM semantic_cache"
                + (" WHERE namespace = ?" if namespace else ""),
                (namespace,) if namespace else (),
            ).fetchall()
            for row in rows:
                try:
                    hashes = set(json.loads(row["source_hashes"] or "[]"))
                except (ValueError, TypeError):
                    continue
                if hashes and not hashes.issubset(new_set):
                    conn.execute("DELETE FROM semantic_cache WHERE id = ?", (row["id"],))
                    self._decoded_vectors.pop((row["id"], row["created_at"]), None)
                    removed += 1
        return removed

    def clear(self, namespace: str | None = None) -> int:
        with self._lock, self._connect() as conn:
            if namespace:
                cur = conn.execute("DELETE FROM semantic_cache WHERE namespace = ?", (namespace,))
            else:
                cur = conn.execute("DELETE FROM semantic_cache")
            self._decoded_vectors.clear()
            return cur.rowcount

    def stats(self, namespace: str | None = None) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            if namespace:
                row = conn.execute(
                    "SELECT COUNT(*) n, COALESCE(SUM(hit_count),0) hits FROM semantic_cache WHERE namespace = ?",
                    (namespace,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) n, COALESCE(SUM(hit_count),0) hits FROM semantic_cache"
                ).fetchone()
            return {"entries": row["n"], "total_hits": row["hits"], "threshold": self.threshold, "ttl_seconds": self.ttl}
