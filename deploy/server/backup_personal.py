"""Restricted encrypted SQLite backups with daily7/weekly4 retention.

This helper does not install a scheduler or inspect existing server tasks.
Operators must retire/align any older plaintext or external backup pipelines.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.migrate_personal_data import encrypted_backup, verify_backup


def prune(directory: Path, *, now: float | None = None) -> dict:
    removed = {"daily": 0, "weekly": 0}
    stamp = time.time() if now is None else now
    for prefix, keep in (("daily", 7), ("weekly", 4)):
        paths = sorted(directory.glob(f"{prefix}-*.sqlite.gcm"), reverse=True)
        for index, path in enumerate(paths):
            try:
                if prefix == 'daily':
                    date = datetime.strptime(path.name[len('daily-'):len('daily-')+8], '%Y%m%d').replace(tzinfo=timezone.utc)
                else:
                    year, week = path.name[len('weekly-'):].split('.sqlite.gcm')[0].split('-W')
                    date = datetime.fromisocalendar(int(year), int(week), 1).replace(tzinfo=timezone.utc)
            except ValueError:
                raise ValueError('invalid backup filename') from None
            if index >= keep or stamp - date.timestamp() >= (7 if prefix == 'daily' else 28) * 86400:
                path.unlink()
                removed[prefix] += 1
    return removed


def backup(path: Path, directory: Path, key: str, *, now: float | None = None) -> dict:
    stamp = time.time() if now is None else now
    current = datetime.fromtimestamp(stamp, timezone.utc)
    # One daily backup per date, not seven invocations on the same day.
    existing = list(directory.glob("daily-" + current.strftime("%Y%m%d") + "*.sqlite.gcm")) if directory.exists() else []
    target = existing[0] if existing else encrypted_backup(path, directory, key, now=stamp, prefix="daily")
    verify_backup(target, key)
    week = current.strftime("%G-W%V")
    weekly = directory / f"weekly-{week}.sqlite.gcm"
    if not weekly.exists():
        temporary = weekly.with_suffix('.gcm.' + secrets.token_hex(8) + '.partial')
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as stream, target.open("rb") as source:
                shutil.copyfileobj(source, stream)
                stream.flush()
                os.fsync(stream.fileno())
            verify_backup(temporary, key)
            os.replace(temporary, weekly)
        finally:
            temporary.unlink(missing_ok=True)
    verify_backup(weekly, key)
    removed = prune(directory, now=stamp)
    return {"daily": len(list(directory.glob("daily-*.sqlite.gcm"))),
            "weekly": len(list(directory.glob("weekly-*.sqlite.gcm"))), "removed": removed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    import json
    try:
        result = backup(args.database, args.directory, os.environ.get("XIAOWO_BACKUP_KEY", ""))
    except Exception as exc:
        print(json.dumps({"status": "backup_failed", "error": type(exc).__name__}), file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
