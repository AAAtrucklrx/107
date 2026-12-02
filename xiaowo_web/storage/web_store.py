"""Thread-safe SQLite storage for Web sessions, runs, events, and history."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from xiaowo_web.auth.models import Principal
from xiaowo_web.settings import WebSettings
from xiaowo_web.storage.cipher import FieldCipher


TERMINAL_RUN_STATES = frozenset({"completed", "cancelled", "failed"})
RUN_STATES = frozenset({"queued", "running", *TERMINAL_RUN_STATES})
HISTORY_RETENTION_SECONDS = 90 * 24 * 60 * 60
RUN_TOMBSTONE_RETENTION_SECONDS = 24 * 60 * 60


def _secret_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _utc_iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class RunRecord:
    run_id: str
    owner_key: str
    mode: str
    status: str
    created_at: float
    updated_at: float
    expires_at: float
    cancel_requested: bool
    error_code: str | None


class WebStore:
    """Small single-node store with serialized writes and per-call connections."""

    def __init__(self, settings: WebSettings) -> None:
        self.settings = settings
        self.db_path = Path(settings.app_db_path)
        self.schema_path = Path(settings.schema_web_path)
        self._write_lock = threading.RLock()
        self._event_condition = threading.Condition()
        self._event_sequences: dict[str, int] = {}
        self._cipher = FieldCipher(settings.data_key)

    def initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        schema = self.schema_path.read_text(encoding="utf-8")
        with self._connect() as conn:
            conn.executescript(schema)
            feedback_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(answer_feedback)").fetchall()
            }
            if "namespace" not in feedback_columns:
                conn.execute(
                    "ALTER TABLE answer_feedback ADD COLUMN namespace TEXT NOT NULL DEFAULT 'anonymous'"
                )
            for column, ddl in (
                ("handled_by", "ALTER TABLE answer_feedback ADD COLUMN handled_by TEXT"),
                ("handled_at", "ALTER TABLE answer_feedback ADD COLUMN handled_at REAL"),
                ("resolution", "ALTER TABLE answer_feedback ADD COLUMN resolution TEXT"),
                ("sources_json", "ALTER TABLE answer_feedback ADD COLUMN sources_json TEXT"),
            ):
                if column not in feedback_columns:
                    conn.execute(ddl)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_answer_feedback_namespace ON answer_feedback(namespace, created_at DESC, id DESC)"
            )
            # 意图埋点列（2026-09-29）：老库就地补列，新库由 schema 建好
            run_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(web_chat_runs)").fetchall()
            }
            for column, ddl in (
                ("intent", "ALTER TABLE web_chat_runs ADD COLUMN intent TEXT"),
                ("intent_score", "ALTER TABLE web_chat_runs ADD COLUMN intent_score REAL"),
                ("intent_top3", "ALTER TABLE web_chat_runs ADD COLUMN intent_top3 TEXT"),
                ("question", "ALTER TABLE web_chat_runs ADD COLUMN question TEXT"),
                ("rewritten_query", "ALTER TABLE web_chat_runs ADD COLUMN rewritten_query TEXT"),
                ("rewrite_ms", "ALTER TABLE web_chat_runs ADD COLUMN rewrite_ms REAL"),
                ("rewrite_fallback", "ALTER TABLE web_chat_runs ADD COLUMN rewrite_fallback INTEGER"),
                ("history_owner", "ALTER TABLE web_chat_runs ADD COLUMN history_owner TEXT"),
                ("conversation_id", "ALTER TABLE web_chat_runs ADD COLUMN conversation_id TEXT"),
                ("history_generation", "ALTER TABLE web_chat_runs ADD COLUMN history_generation INTEGER NOT NULL DEFAULT 0"),
            ):
                if column not in run_columns:
                    conn.execute(ddl)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_web_chat_runs_intent ON web_chat_runs(intent, created_at DESC)"
            )
            conn.commit()
        self.prune_expired()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    def _open_text(self, value: str) -> str:
        """Read old rows until the reviewed, explicit migration seals them."""
        return self._cipher.open(value) if value.startswith(("gcm:", "plain:")) else value

    def _open_json(self, value: str) -> Any:
        return json.loads(self._open_text(value or "{}"))

    def healthcheck(self) -> bool:
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT 1 AS ok").fetchone()
            return bool(row and row["ok"] == 1)
        except sqlite3.Error:
            return False

    # Sessions -----------------------------------------------------------------

    def create_session(
        self,
        *,
        principal_id: str,
        auth_mode: str,
        profile: dict[str, Any],
        is_admin: bool,
        now: float | None = None,
    ) -> tuple[str, Principal]:
        timestamp = time.time() if now is None else now
        raw_token = secrets.token_urlsafe(32)
        raw_csrf = secrets.token_urlsafe(24)
        token_hash = _secret_hash(raw_token)
        if auth_mode == "anonymous":
            idle_expires_at = timestamp + self.settings.anonymous_session_seconds
            absolute_expires_at = idle_expires_at
        else:
            idle_expires_at = timestamp + self.settings.session_idle_seconds
            absolute_expires_at = timestamp + self.settings.session_absolute_seconds
        with self._write_lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO web_sessions(
                    token_hash, principal_id, auth_mode, profile_json, is_admin,
                    csrf_hash, created_at, last_seen_at, idle_expires_at, absolute_expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    token_hash,
                    principal_id,
                    auth_mode,
                    self._cipher.seal(json.dumps(profile, ensure_ascii=False, separators=(",", ":"))),
                    int(is_admin),
                    _secret_hash(raw_csrf),
                    timestamp,
                    timestamp,
                    idle_expires_at,
                    absolute_expires_at,
                ),
            )
            conn.commit()
        return raw_token, Principal(
            principal_id=principal_id,
            auth_mode=auth_mode,
            profile=dict(profile),
            is_admin=is_admin,
            session_key=token_hash,
            csrf_token=raw_csrf,
        )

    def resolve_session(
        self,
        raw_token: str,
        *,
        now: float | None = None,
        touch: bool = True,
    ) -> Principal | None:
        if not raw_token:
            return None
        timestamp = time.time() if now is None else now
        token_hash = _secret_hash(raw_token)
        with self._write_lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM web_sessions WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            if timestamp >= row["idle_expires_at"] or timestamp >= row["absolute_expires_at"]:
                conn.execute("DELETE FROM web_sessions WHERE token_hash = ?", (token_hash,))
                conn.commit()
                return None
            if touch:
                idle_expires_at = (
                    row["absolute_expires_at"]
                    if row["auth_mode"] == "anonymous"
                    else min(timestamp + self.settings.session_idle_seconds, row["absolute_expires_at"])
                )
                conn.execute(
                    "UPDATE web_sessions SET last_seen_at = ?, idle_expires_at = ? WHERE token_hash = ?",
                    (timestamp, idle_expires_at, token_hash),
                )
                conn.commit()
        return Principal(
            principal_id=row["principal_id"],
            auth_mode=row["auth_mode"],
            profile=self._open_json(row["profile_json"]),
            is_admin=bool(row["is_admin"]),
            session_key=token_hash,
        )

    def rotate_csrf(self, session_key: str) -> str:
        raw_csrf = secrets.token_urlsafe(24)
        with self._write_lock, self._connect() as conn:
            changed = conn.execute(
                "UPDATE web_sessions SET csrf_hash = ? WHERE token_hash = ?",
                (_secret_hash(raw_csrf), session_key),
            ).rowcount
            conn.commit()
        if changed != 1:
            raise KeyError("session not found")
        return raw_csrf

    def validate_csrf(self, session_key: str, raw_csrf: str) -> bool:
        if not raw_csrf:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT csrf_hash FROM web_sessions WHERE token_hash = ?",
                (session_key,),
            ).fetchone()
        return bool(row and hmac.compare_digest(row["csrf_hash"], _secret_hash(raw_csrf)))

    def delete_session(self, session_key: str) -> None:
        with self._write_lock, self._connect() as conn:
            conn.execute("DELETE FROM web_sessions WHERE token_hash = ?", (session_key,))
            conn.commit()

    # Runs and events -----------------------------------------------------------

    def cancel_owner_runs(self, owner_key: str) -> None:
        timestamp = time.time()
        with self._write_lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE web_chat_runs
                SET cancel_requested = 1, updated_at = ?
                WHERE owner_key = ?
                  AND status NOT IN ('completed', 'cancelled', 'failed')
                """,
                (timestamp, owner_key),
            )
            conn.commit()

    def create_run(self, owner_key: str, mode: str, *, now: float | None = None,
                   history_owner: str | None = None, conversation_id: str | None = None) -> RunRecord:
        timestamp = time.time() if now is None else now
        run = RunRecord(
            run_id=secrets.token_urlsafe(18),
            owner_key=owner_key,
            mode=mode,
            status="queued",
            created_at=timestamp,
            updated_at=timestamp,
            expires_at=timestamp + min(self.settings.run_event_retention_seconds, 3600),
            cancel_requested=False,
            error_code=None,
        )
        with self._write_lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO web_chat_runs(
                    run_id, owner_key, mode, status, created_at, updated_at,
                    expires_at, cancel_requested, error_code, history_owner, conversation_id,
                    history_generation
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?,
                    COALESCE((SELECT generation FROM web_history_epochs WHERE owner_key=?),0))
                """,
                (
                    run.run_id,
                    run.owner_key,
                    run.mode,
                    run.status,
                    run.created_at,
                    run.updated_at,
                    run.expires_at,
                    history_owner,
                    conversation_id,
                    history_owner,
                ),
            )
            conn.commit()
        return run

    def get_run(self, run_id: str, owner_key: str | None = None) -> RunRecord | None:
        sql = "SELECT * FROM web_chat_runs WHERE run_id = ?"
        params: tuple[Any, ...] = (run_id,)
        if owner_key is not None:
            sql += " AND owner_key = ?"
            params = (run_id, owner_key)
        with self._connect() as conn:
            row = conn.execute(sql, params).fetchone()
        return self._run_from_row(row) if row is not None else None

    def previous_guest_answer(self, run_id: str, session_key: str) -> tuple[str, dict] | None:
        """Read just the final event of an unexpired run owned by this guest."""
        with self._connect() as conn:
            row = conn.execute(
                """SELECT r.question, e.payload_json FROM web_chat_runs r
                   JOIN web_chat_events e ON e.run_id = r.run_id
                   WHERE r.run_id = ? AND r.owner_key = ? AND r.history_owner IS NULL
                     AND r.status = 'completed' AND r.expires_at > ? AND e.event_type = 'answer.completed'
                   LIMIT 1""",
                (run_id, session_key, time.time()),
            ).fetchone()
        if row and row["question"]:
            return self._open_text(row["question"]), self._open_json(row["payload_json"])
        return None

    @staticmethod
    def _run_from_row(row: sqlite3.Row) -> RunRecord:
        return RunRecord(
            run_id=row["run_id"],
            owner_key=row["owner_key"],
            mode=row["mode"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            expires_at=row["expires_at"],
            cancel_requested=bool(row["cancel_requested"]),
            error_code=row["error_code"],
        )

    def is_expired_run(self, run_id: str, owner_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM web_run_tombstones WHERE run_id = ? AND owner_key = ?",
                (run_id, owner_key),
            ).fetchone()
        return row is not None

    def transition_run(
        self,
        run_id: str,
        status: str,
        *,
        error_code: str | None = None,
        now: float | None = None,
    ) -> bool:
        if status not in RUN_STATES:
            raise ValueError(f"invalid run status: {status}")
        timestamp = time.time() if now is None else now
        with self._write_lock, self._connect() as conn:
            current = conn.execute(
                "SELECT status FROM web_chat_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if current is None or current["status"] in TERMINAL_RUN_STATES:
                return False
            conn.execute(
                "UPDATE web_chat_runs SET status = ?, error_code = ?, updated_at = ? WHERE run_id = ?",
                (status, error_code, timestamp, run_id),
            )
            conn.commit()
        return True

    def request_cancel(self, run_id: str, owner_key: str) -> bool:
        with self._write_lock, self._connect() as conn:
            changed = conn.execute(
                """
                UPDATE web_chat_runs
                SET cancel_requested = 1, updated_at = ?
                WHERE run_id = ? AND owner_key = ?
                  AND status NOT IN ('completed', 'cancelled', 'failed')
                """,
                (time.time(), run_id, owner_key),
            ).rowcount
            conn.commit()
        return changed == 1

    def append_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        timestamp = time.time()
        with self._write_lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = conn.execute(
                "SELECT status FROM web_chat_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if run is None or run["status"] in TERMINAL_RUN_STATES:
                conn.rollback()
                raise KeyError("run is missing or terminal")
            sequence = self._next_sequence(conn, run_id)
            self._insert_event(conn, run_id, sequence, event_type, payload, timestamp)
            conn.commit()
        self._notify_event(run_id, sequence)
        return self._event_envelope(run_id, sequence, event_type, payload, timestamp)

    def set_run_intent(
        self,
        run_id: str,
        intent: str,
        score: float | None = None,
        top3: list[dict[str, Any]] | None = None,
        question: str = "",
        rewritten_query: str = "",
        rewrite_ms: float | None = None,
        rewrite_fallback: bool | None = None,
    ) -> None:
        """记录本轮意图分类结果（2026-09-29）。

        意图此前完全不落库 → 线上既统计不了分布，也挑不出错例做回归。
        纯本地写列，不触发任何 LLM 调用；埋点失败必须不影响答题（调用方 try/except）。
        """
        with self._write_lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE web_chat_runs
                SET intent = ?, intent_score = ?, intent_top3 = ?,
                    question = COALESCE(?, question),
                    rewritten_query = COALESCE(?, rewritten_query),
                    rewrite_ms = COALESCE(?, rewrite_ms),
                    rewrite_fallback = COALESCE(?, rewrite_fallback)
                WHERE run_id = ?
                """,
                (
                    (intent or None),
                    score,
                    json.dumps(top3, ensure_ascii=False) if top3 else None,
                    self._cipher.seal(question) if question else None,
                    self._cipher.seal(rewritten_query) if rewritten_query else None,
                    rewrite_ms,
                    None if rewrite_fallback is None else int(bool(rewrite_fallback)),
                    run_id,
                ),
            )
            conn.commit()

    def finish_run(
        self,
        run_id: str,
        status: str,
        event_type: str,
        payload: dict[str, Any],
        *,
        error_code: str | None = None,
    ) -> dict[str, Any] | None:
        if status not in TERMINAL_RUN_STATES:
            raise ValueError("finish_run requires a terminal status")
        timestamp = time.time()
        with self._write_lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = conn.execute(
                "SELECT status FROM web_chat_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if run is None or run["status"] in TERMINAL_RUN_STATES:
                conn.rollback()
                return None
            sequence = self._next_sequence(conn, run_id)
            self._insert_event(conn, run_id, sequence, event_type, payload, timestamp)
            conn.execute(
                """
                UPDATE web_chat_runs
                SET status = ?, error_code = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (status, error_code, timestamp, run_id),
            )
            conn.commit()
        self._notify_event(run_id, sequence)
        return self._event_envelope(run_id, sequence, event_type, payload, timestamp)

    def _notify_event(self, run_id: str, sequence: int) -> None:
        with self._event_condition:
            self._event_sequences[run_id] = max(
                sequence,
                self._event_sequences.get(run_id, 0),
            )
            self._event_condition.notify_all()

    def wait_for_event(
        self,
        run_id: str,
        after_sequence: int,
        timeout: float | None = None,
    ) -> bool:
        """Wait for an in-process event; timeout provides the SQLite fallback."""
        wait_seconds = (
            self.settings.event_wait_timeout_seconds
            if timeout is None
            else max(0.0, timeout)
        )
        with self._event_condition:
            return self._event_condition.wait_for(
                lambda: self._event_sequences.get(run_id, 0) > after_sequence,
                timeout=wait_seconds,
            )

    @staticmethod
    def _next_sequence(conn: sqlite3.Connection, run_id: str) -> int:
        row = conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence FROM web_chat_events WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return int(row["next_sequence"])

    def _insert_event(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        sequence: int,
        event_type: str,
        payload: dict[str, Any],
        timestamp: float,
    ) -> None:
        conn.execute(
            """
            INSERT INTO web_chat_events(run_id, sequence, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                run_id,
                sequence,
                event_type,
                self._cipher.seal(json.dumps(payload, ensure_ascii=False, separators=(",", ":"))),
                timestamp,
            ),
        )

    @staticmethod
    def _event_envelope(
        run_id: str,
        sequence: int,
        event_type: str,
        payload: dict[str, Any],
        timestamp: float,
    ) -> dict[str, Any]:
        return {
            "id": sequence,
            "run_id": run_id,
            "type": event_type,
            "at": _utc_iso(timestamp),
            "data": payload,
        }

    def poll_run(
        self, run_id: str, after_sequence: int = 0
    ) -> tuple[list[dict[str, Any]], RunRecord | None]:
        """SSE 流单次快照：同一连接/事务内读事件 + run 状态。

        _event_stream 每秒轮询一次；合并后每个 tick 只开一条 SQLite 连接，
        替代原先在线程上分开的 list_events + get_run 两次连接开销。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT sequence, event_type, payload_json, created_at
                FROM web_chat_events
                WHERE run_id = ? AND sequence > ?
                ORDER BY sequence ASC
                """,
                (run_id, after_sequence),
            ).fetchall()
            row = conn.execute(
                "SELECT * FROM web_chat_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        events = [
            self._event_envelope(
                run_id,
                int(item["sequence"]),
                item["event_type"],
                self._open_json(item["payload_json"]),
                float(item["created_at"]),
            )
            for item in rows
        ]
        return events, self._run_from_row(row) if row is not None else None

    def list_events(self, run_id: str, after_sequence: int = 0) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT sequence, event_type, payload_json, created_at
                FROM web_chat_events
                WHERE run_id = ? AND sequence > ?
                ORDER BY sequence ASC
                """,
                (run_id, after_sequence),
            ).fetchall()
        return [
            self._event_envelope(
                run_id,
                int(row["sequence"]),
                row["event_type"],
                self._open_json(row["payload_json"]),
                float(row["created_at"]),
            )
            for row in rows
        ]

    def recover_interrupted_runs(self) -> int:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT run_id FROM web_chat_runs WHERE status IN ('queued', 'running')",
            ).fetchall()
        recovered = 0
        for row in rows:
            event = self.finish_run(
                row["run_id"],
                "failed",
                "run.failed",
                {"code": "INTERNAL_ERROR", "message": "服务重启，请重新提问。"},
                error_code="INTERNAL_ERROR",
            )
            recovered += int(event is not None)
        return recovered

    # Authenticated conversation history ---------------------------------------

    def create_conversation(
        self,
        owner_key: str,
        title: str,
        *,
        now: float | None = None,
    ) -> dict[str, Any]:
        timestamp = time.time() if now is None else now
        conversation_id = secrets.token_urlsafe(18)
        normalized_title = " ".join(title.split()).strip()[:80] or "新对话"
        with self._write_lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO web_conversations(
                    conversation_id, owner_key, title, created_at, updated_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    owner_key,
                    self._cipher.seal(normalized_title),
                    timestamp,
                    timestamp,
                    timestamp + HISTORY_RETENTION_SECONDS,
                ),
            )
            conn.commit()
        return {
            "conversation_id": conversation_id,
            "title": normalized_title,
            "created_at": _utc_iso(timestamp),
            "updated_at": _utc_iso(timestamp),
        }

    def conversation_belongs_to(self, conversation_id: str, owner_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM web_conversations WHERE conversation_id = ? AND owner_key = ?",
                (conversation_id, owner_key),
            ).fetchone()
        return row is not None

    def append_exchange(
        self,
        *,
        conversation_id: str,
        owner_key: str,
        run_id: str,
        question: str,
        answer: str,
        metadata: dict[str, Any],
    ) -> None:
        timestamp = time.time()
        with self._write_lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conversation = conn.execute(
                "SELECT 1 FROM web_conversations WHERE conversation_id = ? AND owner_key = ?",
                (conversation_id, owner_key),
            ).fetchone()
            if conversation is None:
                conn.rollback()
                raise KeyError("conversation not found")
            for offset, (role, content) in enumerate((("user", question), ("assistant", answer))):
                conn.execute(
                    """
                    INSERT INTO web_messages(
                        message_id, conversation_id, run_id, role, content_value,
                        metadata_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        secrets.token_urlsafe(18),
                        conversation_id,
                        run_id,
                        role,
                        self._cipher.seal(content),
                        self._cipher.seal(json.dumps(metadata if role == "assistant" else {}, ensure_ascii=False)),
                        timestamp + offset * 0.000001,
                    ),
                )
            conn.execute(
                """
                UPDATE web_conversations
                SET updated_at = ?, expires_at = ?
                WHERE conversation_id = ?
                """,
                (timestamp, timestamp + HISTORY_RETENTION_SECONDS, conversation_id),
            )
            conn.commit()

    def list_conversations_page(
        self,
        owner_key: str,
        *,
        limit: int = 30,
        cursor: tuple[float, str] | None = None,
    ) -> tuple[list[dict[str, Any]], tuple[float, str] | None]:
        page_size = min(max(limit, 1), 100)
        sql = """
            SELECT conversation_id, title, created_at, updated_at
            FROM web_conversations
            WHERE owner_key = ?
        """
        params: list[Any] = [owner_key]
        if cursor is not None:
            sql += " AND (updated_at < ? OR (updated_at = ? AND conversation_id < ?))"
            params.extend((cursor[0], cursor[0], cursor[1]))
        sql += " ORDER BY updated_at DESC, conversation_id DESC LIMIT ?"
        params.append(page_size + 1)
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        has_more = len(rows) > page_size
        page = rows[:page_size]
        items = [
            {
                "conversation_id": row["conversation_id"],
                "title": self._open_text(row["title"]),
                "created_at": _utc_iso(row["created_at"]),
                "updated_at": _utc_iso(row["updated_at"]),
            }
            for row in page
        ]
        next_cursor = (
            (float(page[-1]["updated_at"]), str(page[-1]["conversation_id"]))
            if has_more and page else None
        )
        return items, next_cursor

    def list_conversations(self, owner_key: str, *, limit: int = 30) -> list[dict[str, Any]]:
        return self.list_conversations_page(owner_key, limit=limit)[0]

    def get_conversation(self, conversation_id: str, owner_key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            conversation = conn.execute(
                """
                SELECT conversation_id, title, created_at, updated_at
                FROM web_conversations
                WHERE conversation_id = ? AND owner_key = ?
                """,
                (conversation_id, owner_key),
            ).fetchone()
            if conversation is None:
                return None
            messages = conn.execute(
                """
                SELECT message_id, run_id, role, content_value, metadata_json, created_at
                FROM web_messages
                WHERE conversation_id = ?
                ORDER BY created_at ASC, message_id ASC
                """,
                (conversation_id,),
            ).fetchall()
        return {
            "conversation_id": conversation["conversation_id"],
            "title": self._open_text(conversation["title"]),
            "created_at": _utc_iso(conversation["created_at"]),
            "updated_at": _utc_iso(conversation["updated_at"]),
            "messages": [
                {
                    "message_id": row["message_id"],
                    "run_id": row["run_id"],
                    "role": row["role"],
                    "content": self._cipher.open(row["content_value"]),
                    "metadata": self._open_json(row["metadata_json"]),
                    "created_at": _utc_iso(row["created_at"]),
                }
                for row in messages
            ],
        }

    def delete_conversation(self, conversation_id: str, owner_key: str) -> bool:
        with self._write_lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM web_conversations WHERE conversation_id=? AND owner_key=?", (conversation_id, owner_key)).fetchone() is None:
                return False
            self._delete_history_runs(conn, owner_key, conversation_id)
            changed = conn.execute(
                "DELETE FROM web_conversations WHERE conversation_id = ? AND owner_key = ?",
                (conversation_id, owner_key),
            ).rowcount
            conn.commit()
        return changed == 1

    def delete_all_conversations(self, owner_key: str) -> int:
        with self._write_lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO web_history_epochs VALUES (?,1) ON CONFLICT(owner_key) DO UPDATE SET generation=generation+1", (owner_key,))
            self._delete_history_runs(conn, owner_key)
            changed = conn.execute(
                "DELETE FROM web_conversations WHERE owner_key = ?",
                (owner_key,),
            ).rowcount
            conn.commit()
        return int(changed)

    def history_run_ids(self, owner_key: str, conversation_id: str | None = None) -> list[str]:
        with self._connect() as conn:
            return self._history_run_ids(conn, owner_key, conversation_id)

    @staticmethod
    def _history_run_ids(conn, owner_key: str, conversation_id: str | None = None) -> list[str]:
        if conversation_id:
            rows = conn.execute("""SELECT run_id FROM web_chat_runs WHERE history_owner=? AND conversation_id=?
                UNION SELECT m.run_id FROM web_messages m JOIN web_conversations c USING(conversation_id)
                WHERE c.owner_key=? AND c.conversation_id=? AND m.run_id IS NOT NULL""",
                (owner_key, conversation_id, owner_key, conversation_id)).fetchall()
        else:
            rows = conn.execute("""SELECT run_id FROM web_chat_runs WHERE history_owner=?
                UNION SELECT m.run_id FROM web_messages m JOIN web_conversations c USING(conversation_id)
                WHERE c.owner_key=? AND m.run_id IS NOT NULL
                UNION SELECT r.run_id FROM web_chat_runs r JOIN web_sessions s ON r.owner_key=s.token_hash
                WHERE ?='cas:' || s.principal_id AND s.auth_mode='cas'""", (owner_key, owner_key, owner_key)).fetchall()
        return [str(row[0]) for row in rows]

    def _delete_history_runs(self, conn, owner_key: str, conversation_id: str | None = None) -> None:
        for run_id in self._history_run_ids(conn, owner_key, conversation_id):
            conn.execute("DELETE FROM answer_feedback WHERE run_id=?", (run_id,))
            conn.execute("DELETE FROM web_chat_runs WHERE run_id=?", (run_id,))
            conn.execute("DELETE FROM web_run_tombstones WHERE run_id=?", (run_id,))
            self._event_sequences.pop(run_id, None)

    def reset_demo_owner(self, principal: Principal) -> dict[str, int]:
        """Clear mutable data owned by one demo session, never another namespace."""
        if principal.auth_mode != "demo":
            raise ValueError("demo reset requires a demo principal")
        owner_key = principal.history_owner_key
        if owner_key is None:
            raise ValueError("demo principal does not have a history owner")
        with self._write_lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run_rows = conn.execute(
                "SELECT run_id FROM web_chat_runs WHERE owner_key = ?",
                (principal.session_key,),
            ).fetchall()
            run_ids = [str(row["run_id"]) for row in run_rows]
            feedback_deleted = 0
            if run_ids:
                placeholders = ",".join("?" for _ in run_ids)
                feedback_deleted = conn.execute(
                    f"DELETE FROM answer_feedback WHERE run_id IN ({placeholders})",
                    tuple(run_ids),
                ).rowcount
            conversations_deleted = conn.execute(
                "DELETE FROM web_conversations WHERE owner_key = ?",
                (owner_key,),
            ).rowcount
            runs_deleted = conn.execute(
                "DELETE FROM web_chat_runs WHERE owner_key = ?",
                (principal.session_key,),
            ).rowcount
            conn.commit()
        return {
            "conversations": int(conversations_deleted),
            "runs": int(runs_deleted),
            "feedback": int(feedback_deleted),
        }

    # Answer feedback -----------------------------------------------------------

    def answer_belongs_to(self, answer_id: str, run_id: str, owner_key: str) -> bool:
        with self._connect() as conn:
            run = conn.execute(
                "SELECT 1 FROM web_chat_runs WHERE run_id = ? AND owner_key = ? AND status = 'completed'",
                (run_id, owner_key),
            ).fetchone()
            if run is None:
                return False
            rows = conn.execute(
                "SELECT payload_json FROM web_chat_events WHERE run_id = ? AND event_type = 'answer.completed'",
                (run_id,),
            ).fetchall()
        return any(
            str(self._open_json(row["payload_json"]).get("answer_id") or "") == answer_id
            for row in rows
        )

    # 反馈状态机（2026-09-17）：open（待处理）→ in_progress（已转动作/需人工核对）
    # → handled（办结）/ ignored（忽略）。原来的 status 永远停在 'open'、无人能改。
    FEEDBACK_STATUSES = ("open", "in_progress", "handled", "ignored")

    def answer_sources(self, run_id: str, answer_id: str) -> list[dict[str, Any]]:
        """取该次回答**实际用到的来源清单**（反馈闭环的依据）。

        `answer.completed` 事件里存了 sources（含 display_url/domain/level）。
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM web_chat_events "
                "WHERE run_id = ? AND event_type = 'answer.completed'",
                (run_id,),
            ).fetchall()
        for row in rows:
            try:
                payload = self._open_json(row["payload_json"])
            except (TypeError, ValueError):
                continue
            if str(payload.get("answer_id") or "") != answer_id:
                continue
            return [s for s in (payload.get("sources") or []) if isinstance(s, dict)]
        return []

    def run_transcript(self, run_id: str, answer_id: str = "") -> dict[str, Any] | None:
        """按 run_id 取该次问答的**提问与回答原文**（审核人处理反馈时看，2026-09-17）。

        数据来自 `web_messages`（由 `append_exchange` 写入，正文加密存储）：
        `role='user'` 是提问、`role='assistant'` 是回答（metadata 带 answer_id/sources/limitations）。
        只凭 feedback 里的 run_id/answer_id 就能复原"用户在问什么、小蜗答了什么"——
        这是判断反馈是否成立最需要的信息（以前后台只有分类 + 用户的一句说明 + 来源清单）。

        原文超出保留期 / 解密不可用时返回 None，调用方如实告知，不编造。
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT message_id, role, content_value, metadata_json, created_at "
                "FROM web_messages WHERE run_id = ? "
                "ORDER BY created_at ASC, message_id ASC",
                (str(run_id or ""),),
            ).fetchall()
        if not rows:
            return None
        question = ""
        answer = ""
        first_answer = ""
        metadata: dict[str, Any] = {}
        created_at: float | None = None
        for row in rows:
            try:
                content = self._cipher.open(row["content_value"]) if row["content_value"] else ""
            except Exception:  # noqa: BLE001 —— 解密失败（例如换过数据密钥）不该让详情整体打不开
                content = ""
            if row["role"] == "user" and not question:
                question = str(content or "")
                created_at = float(row["created_at"] or 0) or None
                continue
            if row["role"] != "assistant":
                continue
            try:
                meta = self._open_json(row["metadata_json"])
            except (TypeError, ValueError):
                meta = {}
            if not first_answer:
                # 兜底：answer_id 对不上（历史数据/多次重答）时至少给最后一条回答
                first_answer = str(content or "")
            if answer_id and str(meta.get("answer_id") or "") == str(answer_id):
                answer = str(content or "")
                metadata = meta
                break
        if not answer:
            answer = first_answer
        if not question and not answer:
            return None
        return {
            "run_id": str(run_id or ""),
            "question": question,
            "answer": answer,
            "mode": str(metadata.get("mode") or ""),
            "sources": [s for s in (metadata.get("sources") or []) if isinstance(s, dict)],
            "limitations": [str(x) for x in (metadata.get("limitations") or [])],
            "created_at": _utc_iso(created_at) if created_at else None,
        }

    def get_feedback(self, feedback_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM answer_feedback WHERE id = ?", (int(feedback_id),)
            ).fetchone()
        return None if row is None else self._feedback_row(row)

    def _feedback_row(self, row: sqlite3.Row) -> dict[str, Any]:
        keys = set(row.keys())
        raw_sources = row["sources_json"] if "sources_json" in keys else None
        try:
            sources = self._open_json(raw_sources) if raw_sources else []
        except (TypeError, ValueError):
            sources = []
        return {
            "id": row["id"],
            "answer_id": row["answer_id"],
            "run_id": row["run_id"],
            # P1-1：带上命名空间，前端据此标注"未登录用户"
            "namespace": (row["namespace"] if "namespace" in keys else None),
            "category": row["category"],
            "status": row["status"],
            "created_at": _utc_iso(row["created_at"]),
            "handled_by": (row["handled_by"] if "handled_by" in keys else None),
            "handled_at": (_utc_iso(row["handled_at"]) if "handled_at" in keys and row["handled_at"] else None),
            "resolution": (row["resolution"] if "resolution" in keys else None) or "",
            "sources": sources if isinstance(sources, list) else [],
        }

    def update_feedback_status(
        self,
        feedback_id: int,
        *,
        status: str,
        handled_by: str,
        resolution: str = "",
        now: float | None = None,
    ) -> dict[str, Any]:
        """更新反馈处理状态（人工在管理页操作）。"""
        if status not in self.FEEDBACK_STATUSES:
            raise ValueError("invalid feedback status")
        timestamp = time.time() if now is None else now
        with self._write_lock, self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE answer_feedback
                SET status = ?, handled_by = ?, handled_at = ?,
                    resolution = COALESCE(NULLIF(?, ''), resolution)
                WHERE id = ?
                """,
                (status, handled_by, timestamp, resolution.strip()[:500], int(feedback_id)),
            )
            conn.commit()
            if cursor.rowcount == 0:
                raise KeyError("feedback not found")
        row = self.get_feedback(feedback_id)
        assert row is not None
        return row

    def set_feedback_triage(
        self,
        feedback_id: int,
        *,
        status: str,
        resolution: str,
        handled_by: str = "system:triage",
        now: float | None = None,
    ) -> None:
        """预分诊写入（用户提交后自动转动作时调用），不覆盖人工已填的 resolution。"""
        if status not in self.FEEDBACK_STATUSES:
            raise ValueError("invalid feedback status")
        timestamp = time.time() if now is None else now
        with self._write_lock, self._connect() as conn:
            conn.execute(
                "UPDATE answer_feedback SET status = ?, resolution = ?, handled_by = ?, handled_at = ? "
                "WHERE id = ? AND status = 'open'",
                (status, resolution[:500], handled_by, timestamp, int(feedback_id)),
            )
            conn.commit()

    def feedback_stats(self, namespace: str, *, window_days: int = 30) -> dict[str, Any]:
        """反馈质量信号（2026-09-17）：按状态/分类计数 + 近 N 天量。

        用途：日报卡片上显示"用户反馈了多少、哪类问题最多"——这是唯一一处**用户主动
        告诉我们哪里不对**的信号，之前完全没被统计。
        """
        if namespace not in {"demo", "production"}:
            raise ValueError("invalid reviewer feedback namespace")
        cutoff = time.time() - window_days * 24 * 60 * 60
        # P1-1：统计也把匿名反馈算进来（审核人要看到"有多少条来自未登录用户"）
        scoped = "(namespace = ? OR namespace = 'anonymous')"
        with self._connect() as conn:
            by_status = {
                str(row["status"]): int(row["n"])
                for row in conn.execute(
                    f"SELECT status, COUNT(*) AS n FROM answer_feedback WHERE {scoped} GROUP BY status",
                    (namespace,),
                )
            }
            by_category = {
                str(row["category"]): int(row["n"])
                for row in conn.execute(
                    f"SELECT category, COUNT(*) AS n FROM answer_feedback WHERE {scoped} GROUP BY category",
                    (namespace,),
                )
            }
            recent = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM answer_feedback WHERE {scoped} AND created_at >= ?",
                    (namespace, cutoff),
                ).fetchone()[0]
            )
        return {
            "namespace": namespace,
            "total": sum(by_status.values()),
            "by_status": by_status,
            "by_category": by_category,
            "open": by_status.get("open", 0),
            "in_progress": by_status.get("in_progress", 0),
            "handled": by_status.get("handled", 0),
            "ignored": by_status.get("ignored", 0),
            "window_days": window_days,
            "recent": recent,
            # P1-1：匿名（未登录）反馈单独给一个数，方便审核人判断来源结构
            "anonymous": int(
                conn.execute(
                    "SELECT COUNT(*) FROM answer_feedback WHERE namespace = 'anonymous'"
                ).fetchone()[0]
            ),
        }

    def create_feedback(
        self,
        *,
        answer_id: str,
        run_id: str,
        category: str,
        detail: str,
        namespace: str = "anonymous",
        sources: list[dict[str, Any]] | None = None,
        now: float | None = None,
    ) -> int:
        timestamp = time.time() if now is None else now
        if namespace not in {"anonymous", "demo", "production"}:
            raise ValueError("invalid feedback namespace")
        if detail and not self._cipher.enabled:
            raise ValueError("feedback detail encryption is unavailable")
        sealed_detail = self._cipher.seal(detail) if detail else ""
        with self._write_lock, self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO answer_feedback(
                    answer_id, run_id, namespace, category, detail, status, created_at, expires_at,
                    sources_json
                ) VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?)
                """,
                (
                    answer_id,
                    run_id,
                    namespace,
                    category,
                    sealed_detail,
                    timestamp,
                    timestamp + 30 * 24 * 60 * 60,
                    self._cipher.seal(json.dumps(sources or [], ensure_ascii=False)[:20000]),
                ),
            )
            conn.commit()
        return int(cursor.lastrowid)

    def list_feedback_page(
        self,
        namespace: str,
        *,
        limit: int = 100,
        cursor: tuple[float, str] | None = None,
        include_anonymous: bool = True,
    ) -> tuple[list[dict[str, Any]], tuple[float, str] | None]:
        if namespace not in {"demo", "production"}:
            raise ValueError("invalid reviewer feedback namespace")
        page_size = min(max(limit, 1), 200)
        # 2026-09-17 修 P1-1：未登录用户的反馈落 `anonymous` 命名空间，而这里原来只查审核人
        # 自己的命名空间 → 匿名反馈写进库后再也看不到（"只写不读"）。现在默认一并列出，
        # 并在返回里带上 `namespace` 供前端标注"未登录用户"。
        namespaces = [namespace, "anonymous"] if include_anonymous else [namespace]
        placeholders = ", ".join("?" for _ in namespaces)
        sql = f"""
            SELECT id, answer_id, run_id, namespace, category, detail, status, created_at,
                   handled_by, handled_at, resolution, sources_json
            FROM answer_feedback
            WHERE namespace IN ({placeholders})
        """
        params: list[Any] = list(namespaces)
        if cursor is not None:
            try:
                cursor_id = int(cursor[1])
            except ValueError as exc:
                raise ValueError("invalid feedback cursor") from exc
            sql += " AND (created_at < ? OR (created_at = ? AND id < ?))"
            params.extend((cursor[0], cursor[0], cursor_id))
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(page_size + 1)
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        has_more = len(rows) > page_size
        page = rows[:page_size]
        items = [
            {
                **self._feedback_row(row),
                "detail": self._cipher.open(row["detail"]) if row["detail"] else "",
            }
            for row in page
        ]
        next_cursor = (
            (float(page[-1]["created_at"]), str(page[-1]["id"]))
            if has_more and page else None
        )
        return items, next_cursor

    def list_feedback(self, *, limit: int = 100, namespace: str = "production") -> list[dict[str, Any]]:
        return self.list_feedback_page(namespace, limit=limit)[0]

    # Retention ----------------------------------------------------------------

    def prune_expired(self, *, now: float | None = None) -> None:
        timestamp = time.time() if now is None else now
        expired_run_ids: list[str] = []
        with self._write_lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "DELETE FROM web_sessions WHERE idle_expires_at <= ? OR absolute_expires_at <= ?",
                (timestamp, timestamp),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO web_run_tombstones(run_id, owner_key, expired_at, purge_at)
                SELECT run_id, owner_key, ?, ?
                FROM web_chat_runs
                WHERE expires_at <= ?
                """,
                (timestamp, timestamp + RUN_TOMBSTONE_RETENTION_SECONDS, timestamp),
            )
            expired_run_ids = [
                str(row["run_id"])
                for row in conn.execute(
                    "SELECT run_id FROM web_chat_runs WHERE expires_at <= ?",
                    (timestamp,),
                ).fetchall()
            ]
            conn.execute("DELETE FROM web_chat_runs WHERE expires_at <= ?", (timestamp,))
            conn.execute("DELETE FROM web_run_tombstones WHERE purge_at <= ?", (timestamp,))
            conn.execute("DELETE FROM web_conversations WHERE expires_at <= ?", (timestamp,))
            conn.execute("DELETE FROM answer_feedback WHERE expires_at <= ?", (timestamp,))
            conn.commit()
        if expired_run_ids:
            with self._event_condition:
                for run_id in expired_run_ids:
                    self._event_sequences.pop(run_id, None)
