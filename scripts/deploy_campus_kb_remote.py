#!/usr/bin/env python3
"""Validate and publish the two standalone campus KB artifacts as one release."""
import argparse
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import sqlite3
import subprocess
import tarfile
from tempfile import TemporaryFile
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
BACKUPS = "/var/backups/xiaowo-campus-kb"
COLLECTION = "campus_official_chunks"
VECTOR_FILES = {"data_level0.bin", "header.bin", "length.bin", "link_lists.bin", "index_metadata.pickle"}

# Shared by the remote installer and the standalone rollback command it writes.
POINTER_CODE = """
def open_lock(data):
    fd = os.open(data / "campus_kb_deploy.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o644)
    return os.fdopen(fd, "a")

def switch(current, target, scratch):
    if target is None:
        current.unlink()
    else:
        link = scratch / "next"
        link.symlink_to(target, target_is_directory=True)
        os.replace(link, current)
"""

ROLLBACK_CODE = """
with open_lock(current.parent) as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    if not current.is_symlink() or os.readlink(current) != deployed:
        raise SystemExit("This release is not active")
    if previous is not None and not (current.parent / previous).is_dir():
        raise SystemExit("Previous campus KB release is missing")
    with TemporaryDirectory(dir=current.parent, prefix=".campus-kb-pointer-") as tmp:
        switch(current, previous, Path(tmp))
print("Campus KB pointer rolled back")
"""

INSTALL_CODE = """
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tarfile
from tempfile import TemporaryDirectory

root, stamp, backup_base = sys.argv[1:]
data = Path(root).resolve(strict=True) / "data"
backups = Path(backup_base)
for path in (data, data / "campus_kb_releases", backups):
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise SystemExit(f"Unexpected symlink: {path}")
    path.mkdir(exist_ok=True)

current = data / "campus_kb_current"
releases = data / "campus_kb_releases"
release = releases / stamp
backup = backups / stamp
deployed = f"campus_kb_releases/{stamp}"
with open_lock(data) as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    previous = None
    if current.is_symlink():
        previous = os.readlink(current)
        previous_release = current.resolve(strict=True)
        if previous_release.parent != releases or not previous_release.is_dir():
            raise SystemExit("Current pointer is outside campus KB releases")
    elif current.exists():
        raise SystemExit("Campus KB current must be a symlink")
    if release.exists() or backup.exists():
        raise SystemExit("Campus KB release already exists")
    with (TemporaryDirectory(dir=releases, prefix=".upload-") as upload,
          TemporaryDirectory(dir=backups, prefix=".backup-") as backup_tmp,
          tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive):
        staging = Path(upload)
        entries = iter(archive)
        first = next(entries, None)
        if first is None or first.name != "manifest.json" or not first.isfile() or first.size > 65536:
            raise SystemExit("Missing campus KB manifest")
        manifest = json.load(archive.extractfile(first))
        allowed = re.compile(
            r"campus_kb\\.db|chroma_campus/(?:chroma\\.sqlite3|"
            r"[0-9a-f-]{36}/(?:data_level0\\.bin|header\\.bin|length\\.bin|link_lists\\.bin|index_metadata\\.pickle))"
        )
        if not {"campus_kb.db", "chroma_campus/chroma.sqlite3"} <= set(manifest):
            raise SystemExit("Incomplete campus KB manifest")
        seen = set()
        for entry in entries:
            name = entry.name
            if not entry.isfile() or not allowed.fullmatch(name) or name not in manifest or name in seen:
                raise SystemExit(f"Unexpected campus KB archive member: {name}")
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(entry) as src, target.open("xb") as output:
                shutil.copyfileobj(src, output)
                output.flush()
                os.fsync(output.fileno())
            with target.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != manifest[name]:
                    raise SystemExit(f"Remote SHA-256 mismatch: {name}")
            target.chmod(0o644)
            seen.add(name)
        if seen != set(manifest):
            raise SystemExit("Campus KB archive is incomplete")
        staging.chmod(0o755)
        for directory in staging.rglob("*"):
            if directory.is_dir():
                directory.chmod(0o755)
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\\n", encoding="utf-8")
        rollback = Path(backup_tmp) / "rollback.py"
        rollback.write_text(
            "#!/usr/bin/env python3\\n"
            "import fcntl, os\\nfrom pathlib import Path\\nfrom tempfile import TemporaryDirectory\\n"
            f"current = Path({str(current)!r})\\nprevious = {previous!r}\\ndeployed = {deployed!r}\\n"
            + POINTER_SOURCE + ROLLBACK_SOURCE,
            encoding="utf-8",
        )
        rollback.chmod(0o755)
        os.rename(staging, release)
        os.rename(backup_tmp, backup)
        with TemporaryDirectory(dir=data, prefix=".campus-kb-pointer-") as tmp:
            switch(current, deployed, Path(tmp))
print(f"Remote SHA-256 verified for {len(manifest)} files. Active: {release}")
print(f"Rollback: sudo python3 {backup / 'rollback.py'}")
"""


def _readonly(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"需要常规文件 {path}")
    wal = path.with_name(path.name + "-wal")
    if wal.is_symlink() or (wal.exists() and wal.stat().st_size):
        raise ValueError(f"{path.name} 存在尚未 checkpoint 的 WAL")
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True))


def _sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _validate():
    database = ROOT / "data/campus_kb.db"
    chroma = ROOT / "knowledge/chroma_campus"
    chroma_db = chroma / "chroma.sqlite3"
    for directory in (database.parent, chroma.parent, chroma):
        if directory.is_symlink():
            raise ValueError(f"需要常规目录 {directory}")
    with _readonly(database) as conn:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("校园 SQLite integrity_check 失败")
    with _readonly(chroma_db) as conn:
        collections = conn.execute("""
            SELECT c.name, c.dimension, m.int_value FROM collections c
            LEFT JOIN collection_metadata m ON m.collection_id=c.id AND m.key='embedding_dimension'
            ORDER BY c.name
        """).fetchall()
    dimensions = {name: dimension for name, dimension, _ in collections}
    if (COLLECTION not in dimensions or any(
        not dimension or dimension < 1 or (declared is not None and declared != dimension)
        for _, dimension, declared in collections
    )):
        raise ValueError("校园 Chroma 集合缺失或向量维度无效")

    paths = {"campus_kb.db": database, "chroma_campus/chroma.sqlite3": chroma_db}
    for segment in sorted(chroma.iterdir()):
        if not re.fullmatch(r"[0-9a-f-]{36}", segment.name):
            continue
        if segment.is_symlink() or not segment.is_dir():
            raise ValueError(f"需要常规向量段目录 {segment}")
        for path in sorted(segment.iterdir()):
            if path.name in VECTOR_FILES:
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"需要常规向量文件 {path}")
                paths[f"chroma_campus/{segment.name}/{path.name}"] = path
    return paths, {name: _sha256(path) for name, path in paths.items()}, dimensions


def _package(archive_file, paths, manifest):
    with tarfile.open(fileobj=archive_file, mode="w") as archive:
        payload = json.dumps(manifest).encode()
        manifest_entry = tarfile.TarInfo("manifest.json")
        manifest_entry.size = len(payload)
        archive.addfile(manifest_entry, io.BytesIO(payload))
        for name, path in paths.items():
            archive.add(path, arcname=name, recursive=False)
    archive_file.seek(0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="仅本地校验（默认）")
    mode.add_argument("--apply", action="store_true", help="上传并切换校园知识库发布指针")
    parser.add_argument("--host", default="xiaowo-cloud")
    parser.add_argument("--remote-root", default="/opt/xiaowo")
    parser.add_argument("--restart-service", action="store_true", help="提示如何显式重启 xiaowo-web")
    args = parser.parse_args(argv)
    root = PurePosixPath(args.remote_root)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.@-]*", args.host):
        parser.error("--host 需要 SSH 主机名或 user@host")
    if not root.is_absolute() or len(root.parts) < 2 or ".." in root.parts or root.anchor != "/":
        parser.error("--remote-root 需要明确的远端绝对路径")

    try:
        with (TemporaryFile() if args.apply else nullcontext()) as package:
            chroma = ROOT / "knowledge/chroma_campus"
            lock_path = chroma / ".sync.lock"
            with (lock_path.open("rb") if lock_path.is_file() else nullcontext()) as lock:
                if lock:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                paths, manifest, dimensions = _validate()
                if args.apply:
                    _package(package, paths, manifest)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
            print("SQLite integrity_check: ok")
            print(f"SQLite SHA-256: {manifest['campus_kb.db']}")
            print(f"Chroma: {len(dimensions)} collection(s); " + ", ".join(
                f"{name}={dimension}D" for name, dimension in dimensions.items()))
            print(f"{len(manifest)} file(s) with SHA-256 · {args.host}:{root}/data/campus_kb_current", flush=True)
            if args.apply:
                code = ("POINTER_SOURCE = " + repr(POINTER_CODE) + "\nROLLBACK_SOURCE = "
                        + repr(ROLLBACK_CODE) + "\n" + POINTER_CODE + INSTALL_CODE)
                command = shlex.join(("sudo", "-n", "python3", "-c", code, str(root), stamp, BACKUPS))
                subprocess.run(["ssh", "-o", "BatchMode=yes", args.host, command], stdin=package, check=True)
            else:
                print("Dry-run: local validation only")
            if args.restart_service:
                print(f"Restart on request: ssh {args.host} sudo systemctl restart xiaowo-web")
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        # CalledProcessError renders its full command, including the inline installer.
        print(f"Campus KB deploy failed: {exc if not isinstance(exc, subprocess.CalledProcessError) else 'remote install failed'}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
