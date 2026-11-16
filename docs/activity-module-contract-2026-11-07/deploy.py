"""Apply only the two reviewed activity-module projections. Run as root on the new host."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import tarfile
import tempfile
import time
import urllib.request

ROOT = Path("/opt/xiaowo")
SERVICE = "xiaowo-web"
MACHINE_SHA256 = "9ccd9142c26ad4329ab80ad509680cbfdeea5bafacd30e87693d353e4f0eeb62"
HASHES = {
    "tools/activity_tools.py": (
        "3050e4de878badbd0066cb3cae393705c7a97729d70557e36bbc4e97d6011365",
        "6793fdcfd106f3715cd633fc15e6b4fdbe072afbe374ef866139d08c35231331",
    ),
    "xiaowo_web/campus/service.py": (
        "f7c0c786695a24d40cec66526c08995babd56b1b5358c45268aef1903fcc5863",
        "9de0b12e06fef17030374661226886e2e9f5bdbc6fe459b24506b2163ed0b504",
    ),
}
PATCH_SHA256 = "3e129722b3cb6ef8d4a59e0bb59c975b39c15d1edb761a793fe0239ad84f15de"


def require(condition: bool, code: str) -> None:
    if not condition:
        raise RuntimeError(code)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run(*command: str, cwd: Path | None = None) -> None:
    subprocess.run(command, cwd=cwd, check=True, timeout=45, capture_output=True)


def no_active_chats(database: Path) -> None:
    # The operator supplies the verified app database path; no .env or app import.
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=3) as db:
        db.execute("PRAGMA query_only = ON")
        count = db.execute("SELECT count(*) FROM web_chat_runs WHERE status IN ('queued','running')").fetchone()[0]
    require(count == 0, "DEFERRED_ACTIVE_CHAT")


def put_source(name: str, data: bytes, previous_stat: os.stat_result) -> None:
    target = ROOT / name
    fd, temporary = tempfile.mkstemp(prefix=".activity-module-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, stat.S_IMODE(previous_stat.st_mode))
        os.chown(temporary, previous_stat.st_uid, previous_stat.st_gid)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def healthy() -> bool:
    # Never inherit desktop/proxy environment for a loopback health request.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(25):
        try:
            with opener.open("http://127.0.0.1:8000/api/v1/health/live", timeout=1) as response:
                if response.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path, help="Directory containing reviewed patch and manifest")
    parser.add_argument("--database", type=Path, required=True, help="Verified active app DB path, read-only access")
    args = parser.parse_args()
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    require(digest(Path("/etc/machine-id").read_bytes()) == MACHINE_SHA256, "WRONG_SERVER")
    require(ROOT.resolve(strict=True) == ROOT, "ROOT_SYMLINK_REJECTED")
    stage = args.stage.absolute()
    require(stage.resolve(strict=True) == stage, "STAGE_SYMLINK_REJECTED")
    database = args.database.absolute()
    require(database.is_file() and not database.is_symlink(), "DATABASE_PATH_REJECTED")
    require(database.resolve(strict=True).is_relative_to(ROOT), "DATABASE_OUTSIDE_APP")
    for leaf in ("manifest.json", "activity-module.patch"):
        require((stage / leaf).is_file() and not (stage / leaf).is_symlink(), "STAGED_PATH_REJECTED")
    manifest = json.loads((stage / "manifest.json").read_text())
    require(manifest["target_root"] == str(ROOT) and manifest["service"] == SERVICE, "MANIFEST_TARGET_MISMATCH")
    require(set(manifest["files"]) == set(HASHES), "SOURCE_ALLOWLIST_MISMATCH")
    for name, (before, after) in HASHES.items():
        require(manifest["files"][name] == {"before_sha256": before, "after_sha256": after}, "MANIFEST_HASH_MISMATCH")
    patch = stage / "activity-module.patch"
    require(digest(patch.read_bytes()) == PATCH_SHA256 == manifest["patch_sha256"], "PATCH_HASH_MISMATCH")
    previous, attributes = {}, {}
    for name, (before, _) in HASHES.items():
        target = ROOT / name
        require(target.is_file() and not target.is_symlink() and target.resolve() == target, "SOURCE_PATH_REJECTED")
        previous[name] = target.read_bytes()
        require(digest(previous[name]) == before, "BASELINE_CHANGED: " + name)
        attributes[name] = target.stat()
    no_active_chats(database)
    run("systemctl", "is-active", "--quiet", SERVICE)
    with tempfile.TemporaryDirectory(prefix="xiaowa-activity-candidate-") as directory:
        candidate = Path(directory)
        for name, source in previous.items():
            target = candidate / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source)
        run("git", "apply", "--check", str(patch), cwd=candidate)
        run("git", "apply", str(patch), cwd=candidate)
        require({str(path.relative_to(candidate)) for path in candidate.rglob("*") if path.is_file()} == set(HASHES), "PATCH_SCOPE_CHANGED")
        replacements = {}
        for name, (_, after) in HASHES.items():
            replacements[name] = (candidate / name).read_bytes()
            require(digest(replacements[name]) == after, "CANDIDATE_HASH_MISMATCH")
            compile(replacements[name], name, "exec")
    # Only these reviewed non-secret source bytes are backed up, no config or user data.
    backup_dir = Path("/var/backups/xiaowa-source")
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(backup_dir.resolve() == backup_dir, "BACKUP_SYMLINK_REJECTED")
    backup = backup_dir / ("activity-module-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".tar.gz")
    with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
        with tarfile.open(fileobj=output, mode="w:gz") as archive:
            import io
            for name, source in previous.items():
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(source), 0o600
                archive.addfile(info, io.BytesIO(source))
        output.flush()
        os.fsync(output.fileno())
    with tarfile.open(backup, "r:gz") as archive:
        require(set(archive.getnames()) == set(HASHES), "BACKUP_SCOPE_MISMATCH")
        for name, (before, _) in HASHES.items():
            require(digest(archive.extractfile(name).read()) == before, "BACKUP_VERIFICATION_FAILED")
    # Recheck immediately before stopping; a changed baseline is never overwritten.
    no_active_chats(database)
    for name, (before, _) in HASHES.items():
        require(digest((ROOT / name).read_bytes()) == before, "BASELINE_CHANGED_BEFORE_STOP")
    try:
        run("systemctl", "stop", SERVICE)
        no_active_chats(database)
        for name in HASHES:
            put_source(name, replacements[name], attributes[name])
        for name, (_, after) in HASHES.items():
            require(digest((ROOT / name).read_bytes()) == after, "DEPLOYED_HASH_MISMATCH")
        run("systemctl", "restart", SERVICE)
        require(healthy(), "HEALTH_FAILED")
        run("systemctl", "is-active", "--quiet", SERVICE)
    except BaseException as exc:
        failures = []
        for name in HASHES:
            try:
                put_source(name, previous[name], attributes[name])
            except Exception:
                failures.append("restore:" + name)
        try:
            run("systemctl", "restart", SERVICE)
        except Exception:
            failures.append("restart")
        restored = all(digest((ROOT / name).read_bytes()) == hashes[0] for name, hashes in HASHES.items())
        print(json.dumps({"status": "rolled_back" if restored and not failures else "rollback_incomplete", "error": type(exc).__name__, "backup": str(backup), "hashes_restored": restored, "healthy": healthy(), "failures": failures}))
        raise SystemExit(1) from None
    print(json.dumps({"status": "deployed", "files": sorted(HASHES), "hashes_verified": True, "live": 200, "backup": str(backup)}))


if __name__ == "__main__":
    main()
