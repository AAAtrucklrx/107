"""Account/connection/resource scoped encrypted short-lived school data.

Only synthetic tests and the explicit migration script read legacy personal tables.
The cache never falls back to unencrypted persistence when its key is absent.
"""
from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Callable

from xiaowo_web.storage.cipher import FieldCipher

HARD_TTL_SECONDS = 86400
FRESHNESS = {"schedule": 1800, "schedule_v2": 1800, "semester_calendar": 1800, "grades": 86400, "program": 86400,
             "young": 900, "teach_week": 1800, "semesters": 1800,
             "activity_preferences": 86400, "activity_interactions": 86400}
PREFERENCE_RESOURCES = {"activity_preferences", "activity_interactions"}


@dataclass
class _RefreshScope:
    started_at: float = field(default_factory=time.time)
    results: dict = field(default_factory=dict)
    generations: dict = field(default_factory=dict)


_REFRESH_SCOPE: ContextVar[_RefreshScope | None] = ContextVar("personal_refresh_scope", default=None)


@contextmanager
def refresh_resources(enabled: bool = False):
    """Force an academic request's reads while sharing concurrent successful loads.

    The context follows asyncio.to_thread, never other requests. Remember fallback
    results too, so two consumers in one response cannot retry the same failure.
    """
    token = _REFRESH_SCOPE.set(_RefreshScope() if enabled else None)
    try:
        yield
    finally:
        _REFRESH_SCOPE.reset(token)


class CacheInvalidated(RuntimeError):
    """An explicit deletion superseded this in-flight synchronization."""


class PersonalResourceCache:
    def __init__(self, path: str | Path, secret: str, *, clock: Callable[[], float] = time.time):
        if not secret:
            raise ValueError("personal cache encryption key is required")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._secret = hashlib.sha256(("personal-resource-index:" + secret).encode()).digest()
        self._cipher = FieldCipher(secret)
        self._clock = clock
        self._lock = threading.RLock()
        self._flights: dict[tuple, Future] = {}
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS assistant_memory (
                    owner_hash TEXT NOT NULL, slot TEXT NOT NULL, sealed TEXT NOT NULL,
                    PRIMARY KEY(owner_hash, slot));
                CREATE TABLE IF NOT EXISTS personal_resource_epochs (
                    owner_hash TEXT PRIMARY KEY, generation INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS personal_resource_cache (
                    owner_hash TEXT NOT NULL, connection_hash TEXT NOT NULL,
                    resource TEXT NOT NULL, semester TEXT NOT NULL,
                    sealed TEXT NOT NULL, fetched_at REAL NOT NULL, expires_at REAL NOT NULL,
                    PRIMARY KEY(owner_hash, connection_hash, resource, semester));
                CREATE INDEX IF NOT EXISTS idx_personal_cache_expiry
                    ON personal_resource_cache(expires_at);
            """)

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA secure_delete=ON")
        return conn

    def _hash(self, value: str) -> str:
        return hmac.new(self._secret, value.encode(), hashlib.sha256).hexdigest()

    def generation(self, owner: str) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT generation FROM personal_resource_epochs WHERE owner_hash=?", (self._hash(owner),)).fetchone()
        return int(row[0]) if row else 0

    def get(self, owner: str, connection: str, resource: str, semester: str = "", *, freshness: float | None = None) -> dict | None:
        now = self._clock()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM personal_resource_cache WHERE owner_hash=? AND connection_hash=? AND resource=? AND semester=? AND expires_at>?",
                               (self._hash(owner), self._hash(connection), resource, str(semester), now)).fetchone()
        if row is None:
            return None
        try:
            value = json.loads(self._cipher.open(row["sealed"]))
        except (ValueError, TypeError):
            return None
        if value.get("owner") != owner or value.get("connection") != connection:
            return None
        now = self._clock()
        if value.get('expires_at', 0) <= now:
            return None
        age_limit = FRESHNESS.get(resource, 900) if freshness is None else max(0, freshness)
        value["stale"] = now >= value["fetched_at"] + age_limit
        return value

    def put(self, owner: str, connection: str, resource: str, semester: str, data: Any, *, source: str = "jw", expected_generation: int | None = None, fetched_at: float | None = None, expires_at: float | None = None) -> dict:
        now = self._clock()
        fetched = now if fetched_at is None else min(float(fetched_at), now)
        expires = min(fetched + HARD_TTL_SECONDS, float(expires_at)) if expires_at is not None else fetched + HARD_TTL_SECONDS
        value = {"owner": owner, "connection": connection, "resource": resource,
                 "semester": str(semester), "source": source, "fetched_at": fetched,
                 "expires_at": expires, "data": data}
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT generation FROM personal_resource_epochs WHERE owner_hash=?", (self._hash(owner),)).fetchone()
            generation = int(row[0]) if row else 0
            if expected_generation is not None and generation != expected_generation:
                raise CacheInvalidated("personal data was deleted during synchronization")
            conn.execute("INSERT OR REPLACE INTO personal_resource_cache VALUES (?,?,?,?,?,?,?)",
                         (self._hash(owner), self._hash(connection), resource, str(semester),
                          self._cipher.seal(json.dumps(value, ensure_ascii=False, separators=(",", ":"))), fetched, expires))
        return {**value, "stale": False}

    def fetch(self, owner: str, connection: str, resource: str, semester: str, loader: Callable[[], Any], *, freshness: float | None = None, source: str = "jw", fallback_on_error: Callable[[Exception], bool] | None = None) -> dict | None:
        # Epoch is part of the flight key: a new request after deletion must never
        # join the old fetch, even while the underlying HTTP request is finishing.
        with self._lock:
            epoch = self.generation(owner)
            key = (self._hash(owner), self._hash(connection), resource, str(semester), epoch)
            scope = _REFRESH_SCOPE.get()
            if scope is not None:
                owner_key = (id(self), self._hash(owner))
                if scope.generations.setdefault(owner_key, epoch) != epoch:
                    raise CacheInvalidated("personal data was deleted during synchronization")
            memo_key = (id(self), *key)
            if scope is not None and memo_key in scope.results:
                result = scope.results[memo_key]
                return result if result is None or result['expires_at'] > self._clock() else None
            hit = self.get(owner, connection, resource, semester, freshness=freshness)
            if hit is not None and not hit["stale"] and (scope is None or hit['fetched_at'] >= scope.started_at):
                if scope is not None:
                    scope.results[memo_key] = hit
                return hit
            future = self._flights.get(key)
            leader = future is None
            if leader:
                future = self._flights[key] = Future()
        if not leader:
            result = future.result()
            if self.generation(owner) != epoch:
                raise CacheInvalidated("personal data was deleted during synchronization")
            if scope is not None:
                scope.results[memo_key] = result
            return result if result is None or result['expires_at'] > self._clock() else None
        try:
            try:
                data = loader()
            except Exception as exc:
                if self.generation(owner) != epoch:
                    raise CacheInvalidated("personal data was deleted during synchronization")
                if hit is None or hit['expires_at'] <= self._clock() or (fallback_on_error is not None and not fallback_on_error(exc)):
                    raise
                data = None
            if self.generation(owner) != epoch:
                raise CacheInvalidated("personal data was deleted during synchronization")
            result = self.put(owner, connection, resource, semester, data, source=source, expected_generation=epoch) if data is not None else ({**hit, 'stale': True, 'refresh_failed': True} if hit else None)
            if result is not None and result['expires_at'] <= self._clock():
                result = None
            with self._lock:
                if self.generation(owner) != epoch or future.done():
                    raise CacheInvalidated("personal data was deleted during synchronization")
                future.set_result(result)
                if scope is not None:
                    scope.results[memo_key] = result
            return result
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
            raise
        finally:
            with self._lock:
                self._flights.pop(key, None)

    # Explicit preferences survive the school cache TTL and are individually revocable.
    def read_memory(self, owner: str) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT slot, sealed FROM assistant_memory WHERE owner_hash=? ORDER BY slot",
                                (self._hash(owner),)).fetchall()
        return {row["slot"]: self._cipher.open(row["sealed"]) for row in rows}

    def save_memory(self, owner: str, slot: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO assistant_memory VALUES (?,?,?)",
                         (self._hash(owner), slot, self._cipher.seal(value)))

    def forget_memory(self, owner: str, slot: str = "") -> int:
        with self._connect() as conn:
            return conn.execute("DELETE FROM assistant_memory WHERE owner_hash=? AND (?='' OR slot=?)",
                                (self._hash(owner), slot, slot)).rowcount

    def delete_owner(self, owner: str, *, preferences_only: bool = False) -> dict:
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            owner_hash = self._hash(owner)
            conn.execute("INSERT INTO personal_resource_epochs VALUES (?,1) ON CONFLICT(owner_hash) DO UPDATE SET generation=generation+1", (owner_hash,))
            clause = "IN" if preferences_only else "NOT IN"
            count = conn.execute(f"DELETE FROM personal_resource_cache WHERE owner_hash=? AND resource {clause} ('activity_preferences','activity_interactions')", (owner_hash,)).rowcount
            epoch = conn.execute("SELECT generation FROM personal_resource_epochs WHERE owner_hash=?", (owner_hash,)).fetchone()[0]
            for key, future in tuple(self._flights.items()):
                if key[0] == owner_hash and not future.done():
                    future.set_exception(CacheInvalidated("personal data was deleted during synchronization"))
        return {"deleted": int(count), "generation": int(epoch)}

    def describe(self, owner: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT sealed FROM personal_resource_cache WHERE owner_hash=? AND expires_at>?", (self._hash(owner), self._clock())).fetchall()
        results = []
        for row in rows:
            try:
                item = json.loads(self._cipher.open(row[0]))
            except (ValueError, TypeError):
                continue
            results.append({k: item[k] for k in ("resource", "semester", "source", "fetched_at", "expires_at")})
        return results

    def prune(self, *, now: float | None = None) -> int:
        with self._lock, self._connect() as conn:
            return conn.execute("DELETE FROM personal_resource_cache WHERE expires_at<=?", (self._clock() if now is None else now,)).rowcount


_CACHE: PersonalResourceCache | None = None


def configure_personal_cache(cache: PersonalResourceCache | None) -> None:
    global _CACHE
    _CACHE = cache


def current_cache() -> PersonalResourceCache | None:
    return _CACHE


def connection_generation(client: Any = None) -> str:
    if client is None:
        from services.jw_session import current_client
        client = current_client()
    return str(getattr(client, "_xiaowo_connection_generation", "legacy"))


def read_grades(owner: str) -> list[dict]:
    from services.grade_sheet import read_cached_rows
    return read_cached_rows(owner)
