"""Reviewed offline migration; defaults to count-only, read-only inspection.

Run only after stopping writers and reviewing the restricted encrypted backup.
No record, account identifier, question, credential or key is printed.
"""
from __future__ import annotations

import argparse
import base64
from collections import defaultdict
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from zoneinfo import ZoneInfo

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.personal_resource_cache import HARD_TTL_SECONDS, PersonalResourceCache
from xiaowo_web.storage.cipher import FieldCipher

VERSION = 1
TABLES = ("student_courses", "student_grades", "activity_preferences", "activity_interactions",
          "web_conversations", "web_messages", "web_chat_runs", "web_chat_events", "web_sessions", "answer_feedback")


def dry_run(path: Path) -> dict:
    with sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True) as conn:
        present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts = {table: conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in TABLES if table in present}
        version = conn.execute("SELECT COALESCE(MAX(version),0) FROM personal_data_migrations").fetchone()[0] if "personal_data_migrations" in present else 0
    return {"version": version, "target_version": VERSION, "tables": counts}


def encrypted_backup(path: Path, directory: Path, secret: str, *, now: float | None = None, prefix: str = "migration") -> Path:
    if not secret:
        raise ValueError("backup encryption key is required")
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    timestamp = time.time() if now is None else now
    name = datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = directory / f"{prefix}-{name}.sqlite.gcm"
    temporary = target.with_suffix('.gcm.partial')
    # SQLite's backup API includes committed WAL contents; serialize only to
    # memory, so a plaintext intermediate backup is never created on disk.
    with sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True) as source, sqlite3.connect(":memory:") as snapshot:
        source.backup(snapshot)
        image = bytearray(snapshot.serialize())
        # backup() has folded all committed WAL pages into this image. SQLite's
        # deserialize API needs rollback-mode header flags for an in-memory DB:
        # https://www.sqlite.org/c3ref/deserialize.html
        image[18:20] = b'\x01\x01'
        compressed = gzip.compress(image)
    sealed = FieldCipher(secret).seal(base64.b64encode(compressed).decode("ascii")).encode("ascii")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(sealed)
        stream.flush()
        os.fsync(stream.fileno())
    # Validate that the completed encrypted snapshot opens before any mutation.
    try:
        verify_backup(temporary, secret)
        os.replace(temporary, target)
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def verify_backup(path: Path, secret: str) -> None:
    restored = gzip.decompress(base64.b64decode(FieldCipher(secret).open(path.read_text())))
    with sqlite3.connect(":memory:") as verify:
        verify.deserialize(restored)
        if verify.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("backup verification failed")


def _timestamp(value, default: float) -> float:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        return stamp.timestamp()
    except (ValueError, TypeError, OverflowError):
        return default


def migrate(path: Path, *, data_key: str, backup_key: str, backup_dir: Path,
            legacy_fetched_at: float | None = None, expire_legacy: bool = False, now: float | None = None) -> dict:
    timestamp = time.time() if now is None else now
    before = dry_run(path)
    if before["version"] >= VERSION:
        return {**before, "already_applied": True}
    if not data_key or not backup_key or data_key == backup_key:
        raise ValueError("separate data and backup encryption keys are required")
    legacy_count = sum(before["tables"].get(table, 0) for table in ("student_courses", "student_grades"))
    if legacy_count and legacy_fetched_at is None and not expire_legacy:
        raise ValueError("legacy academic timestamp must be explicitly supplied")
    if legacy_fetched_at is not None and legacy_fetched_at > timestamp:
        raise ValueError("legacy timestamp cannot be in the future")
    encrypted_backup(path, backup_dir, backup_key, now=timestamp)
    cache = PersonalResourceCache(path, data_key, clock=lambda: timestamp)
    cipher = FieldCipher(data_key)
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        tables = set(before["tables"])
        for table, resource in (("student_courses", "schedule"), ("student_grades", "grades")):
            if table not in tables:
                continue
            grouped = defaultdict(list)
            for item in conn.execute(f'SELECT * FROM "{table}"'):
                record = dict(item)
                owner = str(record.pop("student_id"))
                record.pop("id", None)
                semester = str(record.get("semester") or "") if resource == "schedule" else "all"
                grouped[(owner, semester)].append(record)
            for (owner, semester), records in grouped.items():
                fetched = float(legacy_fetched_at or 0)
                if not expire_legacy and fetched + HARD_TTL_SECONDS > timestamp:
                    cache.put(owner, "legacy-migration", resource, semester, records,
                              source="legacy_unverified", fetched_at=fetched)
        # Only explicit historical interactions remain eligible, with their
        # original timestamp and the new hard bound. asked/shown are removed.
        for table, resource in (("activity_preferences", "activity_preferences"), ("activity_interactions", "activity_interactions")):
            if table not in tables:
                continue
            for item in conn.execute(f'SELECT * FROM "{table}"'):
                record = dict(item)
                if table == "activity_interactions" and record.get("action") not in {"clicked", "favorited"}:
                    continue
                owner = str(record.pop("student_id"))
                fetched = _timestamp(record.get("snapshot_at") or record.get("ts"), 0)
                if fetched + HARD_TTL_SECONDS > timestamp:
                    cache.put(owner, "legacy-migration", resource, "all", record,
                              source="legacy_explicit_preference", fetched_at=fetched)
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("BEGIN IMMEDIATE")
        # Public course catalog and all user-created events are deliberately
        # outside this list. No schema/table is dropped in this migration.
        for table in ("student_courses", "student_grades", "activity_preferences", "activity_interactions"):
            if table in tables:
                conn.execute(f'DELETE FROM "{table}"')
        fields = {"web_conversations": ("title",), "web_messages": ("content_value", "metadata_json"),
                  "web_chat_events": ("payload_json",), "web_sessions": ("profile_json",),
                  "web_chat_runs": ("question", "rewritten_query"), "answer_feedback": ("detail", "sources_json")}
        for table, names in fields.items():
            if table not in tables:
                continue
            present = {row["name"] for row in conn.execute(f'PRAGMA table_info("{table}")')}
            for name in names:
                if name not in present:
                    continue
                for row in conn.execute(f'SELECT rowid AS _migration_rowid,"{name}" FROM "{table}"').fetchall():
                    value = row[name]
                    if value is None or str(value).startswith("gcm:"):
                        continue
                    raw = cipher.open(value) if str(value).startswith("plain:") else str(value)
                    conn.execute(f'UPDATE "{table}" SET "{name}"=? WHERE rowid=?', (cipher.seal(raw), row["_migration_rowid"]))
        conn.execute("CREATE TABLE IF NOT EXISTS personal_data_migrations(version INTEGER PRIMARY KEY, completed_at REAL NOT NULL)")
        conn.commit()
        # Writers must be stopped: truncate old WAL and rebuild free pages so
        # cleared plaintext does not survive in the active DB/WAL copies.
        if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
            raise ValueError('database is busy; stop all readers/writers before completing migration')
        conn.execute("VACUUM")
        if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
            raise ValueError('database checkpoint did not complete')
        # Record completion only after old free pages/WAL have been removed.
        # A busy or interrupted cleanup leaves version 0 and is safe to retry.
        conn.execute("INSERT OR IGNORE INTO personal_data_migrations VALUES (?,?)", (VERSION, timestamp))
        conn.commit()
        if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
            raise ValueError('migration metadata checkpoint did not complete')
    return {**dry_run(path), "already_applied": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-dir", type=Path)
    parser.add_argument("--legacy-fetched-at", type=float)
    parser.add_argument("--expire-legacy", action="store_true", help="Explicitly expire unknown-age academic snapshots after the encrypted backup; fetch anew on next authorized request")
    arguments = parser.parse_args()
    if not arguments.apply:
        print(json.dumps(dry_run(arguments.database), sort_keys=True))
        return
    if arguments.backup_dir is None:
        parser.error("--backup-dir is required for --apply")
    try:
        result = migrate(arguments.database, data_key=os.environ.get("XIAOWO_DATA_KEY", ""),
                         backup_key=os.environ.get("XIAOWO_BACKUP_KEY", ""), backup_dir=arguments.backup_dir,
                         legacy_fetched_at=arguments.legacy_fetched_at, expire_legacy=arguments.expire_legacy)
    except Exception as exc:
        # Never echo an exception containing record/credential material.
        print(json.dumps({"error": type(exc).__name__, "status": "migration_failed"}), file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
