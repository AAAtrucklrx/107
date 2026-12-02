# -*- coding: utf-8 -*-
"""全量刷新评课快照，校验并备份后原子发布。

--from-stage list 可从上次的列表分页检查点续爬；默认全量运行从第一页开始。
--from-stage detail 复用本次列表和成功的详情分片。
--from-stage build / --check-only 从完整缓存重建，仍执行所有发布门禁。
--dry-run 检查路径、写权限、磁盘及锁，并打印命令。
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import logging
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
STAGES = ("preflight", "list", "detail", "build", "check")
TABLES = ("courses", "reviews", "programs")
MIN_FREE = 3 * 1024**3
STAGING_FILE = re.compile(r"course_data\.db\.staging\.[0-9]{8}T[0-9]{6}\.[0-9]{6}Z(?:-wal|-shm|-journal)?")
STAGE_LOG = logging.Logger("icourse-refresh", logging.INFO)
_committed = False


class RefreshError(Exception):
    pass


def log(message: str) -> None:
    print(message, flush=True)
    STAGE_LOG.info(message)


@contextmanager
def stage_log(path: Path):
    handler = logging.FileHandler(path, encoding="utf-8")
    STAGE_LOG.addHandler(handler)
    try:
        yield
    finally:
        STAGE_LOG.removeHandler(handler)
        handler.close()


@contextmanager
def refresh_lock(directory: Path):
    # 始终保留锁文件，避免并发进程分别锁住新旧 inode。
    with (directory / ".course_db_refresh.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RefreshError("已有评课刷新任务持锁") from exc
        yield lock.fileno()


def preflight() -> None:
    import requests

    with requests.get("https://icourse.club/", timeout=15,
                      headers={"User-Agent": "Mozilla/5.0"}) as response:
        if response.status_code != 200:
            raise RefreshError(f"icourse.club 返回 HTTP {response.status_code}")
    log("[preflight] icourse.club HTTP 200")


def stage_commands(shards: int, staging: Path, *, cached: bool, resume_list: bool) -> dict[str, list[list[str]]]:
    crawl = [sys.executable, str(SCRIPTS / "crawl_icourse.py")]
    return {
        "list": [crawl + ["list"] + ([] if resume_list else ["--force"])],
        "detail": [crawl + ["detail", "--current-list", "--shard", str(i),
                            "--shards", str(shards)] for i in range(1, shards + 1)],
        "build": [[sys.executable, str(SCRIPTS / "build_course_db.py"), "--db", str(staging),
                   "--cached-list" if cached else "--current-list"]],
        "check": [[sys.executable, str(SCRIPTS / "check_course_db.py"), "--db", str(staging)]],
    }


def run_stage(stage: str, commands: list[list[str]], lock_fd: int) -> None:
    # 所有分片共享同一轮列表；等待其他分片完成，重试只补失败的详情。
    processes = []
    try:
        for cmd in commands:
            log(f"[{stage}] $ {shlex.join(cmd)}")
            # 手动 SIGKILL 父进程时，仍在写缓存/构建的子进程必须继续持锁。
            processes.append(subprocess.Popen(cmd, cwd=SCRIPTS.parent, pass_fds=(lock_fd,),
                                               env={**os.environ, "PYTHONUNBUFFERED": "1"}))
        codes = [p.wait() for p in processes]
        if any(codes):
            raise RefreshError(f"{stage} 子进程退出码 {codes}，可用 --from-stage {stage} 续跑")
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.terminate()
        for proc in processes:
            proc.wait()


def sidecar(db: Path, suffix: str) -> Path:
    return db.with_name(db.name + suffix)


def seal_staging(db: Path) -> None:
    with closing(sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)) as conn:
        busy, _, _ = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if busy or conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
            raise RefreshError("staging 无法完成 checkpoint 或切换到 DELETE 模式")
    if any(sidecar(db, suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise RefreshError("staging 关闭后仍存在 SQLite 附属文件")


def require_standalone(db: Path) -> None:
    # 线上评课库只服务读取。非空 WAL 或恢复日志可能持有独有的已提交数据，
    # 不能通过复制主文件备份，也不能在发布时直接删除。
    for suffix in ("-wal", "-journal"):
        path = sidecar(db, suffix)
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            continue
        if size:
            raise RefreshError(f"{path} 含 {size} 字节，需先确认写者并完成 SQLite checkpoint/恢复")


def row_counts(db: Path) -> dict[str, int]:
    # 此处仅打开已经确认无待合并日志的快照，避免旧 WAL 库读操作创建 -shm。
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        return {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in TABLES}


def check_counts(target: Path, staging: Path, allow_shrink: bool) -> None:
    old, new = row_counts(target), row_counts(staging)
    for table in TABLES:
        log(f"[check] {table} {old[table]} -> {new[table]}")
    dropped = [table for table in TABLES if new[table] * 10 < old[table] * 9]
    if dropped:
        detail = f"{', '.join(dropped)} 低于旧库的 90%"
        if not allow_shrink:
            raise RefreshError(detail)
        log(f"[check] --allow-shrink 放行 {detail}")


def sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def backup(source, directory: Path, stamp: str) -> None:
    name = f"course_data-{stamp}.db"
    dest = directory / name
    manifest = sidecar(dest, ".sha256")
    # 临时文件与最终备份在同一盘。两者都落盘后才能替换在线主库。
    with tempfile.TemporaryDirectory(dir=directory, prefix=".course-backup-") as tmp:
        db_copy = Path(tmp) / name
        with db_copy.open("xb") as out:
            shutil.copyfileobj(source, out)
            out.flush()
            os.fsync(out.fileno())
        with db_copy.open("rb") as saved:
            saved_digest = file_digest(saved)
        source.seek(0)
        if file_digest(source) != saved_digest:
            raise RefreshError("备份 SHA-256 与旧库不符")
        checksum = Path(tmp) / manifest.name
        with checksum.open("x", encoding="ascii") as f:
            f.write(f"{saved_digest}  {name}\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(db_copy, dest)
        try:
            os.replace(checksum, manifest)
        except OSError:
            dest.unlink()
            raise
    sync_dir(directory)
    log(f"[backup] {dest} SHA-256 {saved_digest}")
    for expired in sorted(directory.glob("course_data-????????T??????.??????Z.db"), reverse=True)[3:]:
        expired.unlink()
        sidecar(expired, ".sha256").unlink(missing_ok=True)


def file_digest(file) -> str:
    h = hashlib.sha256()
    for block in iter(lambda: file.read(1024**2), b""):
        h.update(block)
    return h.hexdigest()


def lock_sqlite(source) -> None:
    # SQLite Unix VFS 在这个 512 字节区间内协调读写锁。等待已有连接退出，
    # 避免旧 WAL 读者与新 inode 共用同名附属文件。持锁时不能另行打开/关闭旧 inode。
    deadline = time.monotonic() + 10
    while True:
        try:
            fcntl.lockf(source, fcntl.LOCK_EX | fcntl.LOCK_NB, 512, 0x40000000)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise RefreshError("评课库仍有活跃 SQLite 连接，可用 --from-stage build 重试")
            time.sleep(0.05)


def install_snapshot(staging: Path, target: Path) -> None:
    # SIGTERM/SIGINT 在 rename 与提交标记之间不能报告一次假失败。
    # CLI 信号处理器会检查提交标记；进程强杀后的 staging 在下次持锁运行时清理。
    global _committed
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
    try:
        os.replace(staging, target)
        _committed = True
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def publish(target: Path, staging: Path, directory: Path, stamp: str, allow_shrink: bool) -> None:
    with staging.open("rb") as f:
        os.fsync(f.fileno())
    if target.exists():
        require_standalone(target)
        check_counts(target, staging, allow_shrink)
        with target.open("r+b") as source:
            lock_sqlite(source)
            require_standalone(target)
            backup(source, directory, stamp)
            # 无数据的 sidecar 在持有旧库独占锁期间清理；发生异常时旧主库仍在。
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar(target, suffix).unlink(missing_ok=True)
            install_snapshot(staging, target)
    else:
        if any(sidecar(target, suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise RefreshError("缺少主库但存在 SQLite 附属文件，无法发布")
        install_snapshot(staging, target)
    try:
        sync_dir(target.parent)
    except OSError as exc:
        log(f"[WARN] 原子替换已完成，目标目录 fsync 失败: {exc}")
    log(f"[atomic swap] 已发布 {target}")


def refresh(args) -> None:
    target = SCRIPTS.parent / "data" / "course_data.db"
    cache = SCRIPTS / "data"
    backup_dir = (args.backup_dir or target.parent / "backups").resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with refresh_lock(target.parent) as lock_fd:
        free = shutil.disk_usage(target.parent).free
        if free < MIN_FREE:
            raise RefreshError(f"磁盘可用 {free} 字节，至少需要 3 GiB")
        cache.mkdir(parents=True, exist_ok=True)
        backup_dir.mkdir(parents=True, exist_ok=True)
        for path in (target.parent, cache, backup_dir):
            if not os.access(path, os.W_OK | os.X_OK):
                raise RefreshError(f"目录不可写: {path}")
        if target.is_symlink():
            raise RefreshError(f"评课库目标为符号链接: {target}")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        staging = target.with_name(f"{target.name}.staging.{stamp}")
        resume_list = args.from_stage == "list" and (cache / "icourse_list.partial").is_file()
        commands = stage_commands(args.shards, staging, cached=args.check_only, resume_list=resume_list)
        # 上一次失败时 staging 已清理，直接从 check 恢复也必须先重建。
        start = "build" if args.check_only or args.from_stage == "check" else args.from_stage
        stages = STAGES[STAGES.index(start):]
        if args.dry_run:
            log(f"[dry-run] 目标盘可用 {free / 1024**3:.1f} GiB")
            if not any((cache / "programs_jw").glob("*.json")):
                raise RefreshError(f"未找到培养方案: {cache / 'programs_jw'}")
            for stage in stages:
                if stage == "preflight":
                    log("[dry-run] preflight GET https://icourse.club/")
                for cmd in commands.get(stage, []):
                    if not os.access(cmd[1], os.R_OK):
                        raise RefreshError(f"脚本不可读: {cmd[1]}")
                    log(f"[dry-run] {stage} {shlex.join(cmd)}")
            log(f"[dry-run] checkpoint + DELETE；9/9 + 90% 门禁；备份 {backup_dir}；原子替换 {target}")
            return
        # 仅清理本发布器生成的 staging 和其 SQLite 附属文件。dry-run 没有清理副作用。
        for previous in target.parent.glob(target.name + ".staging.*"):
            if STAGING_FILE.fullmatch(previous.name):
                previous.unlink()
        try:
            with stage_log(cache / f"refresh_{stamp}.log"):
                for stage in stages:
                    if stage == "preflight":
                        preflight()
                    else:
                        run_stage(stage, commands[stage], lock_fd)
                        if stage == "build":
                            seal_staging(staging)
                publish(target, staging, backup_dir, stamp, args.allow_shrink)
        finally:
            for path in (staging, *(sidecar(staging, s) for s in ("-wal", "-shm", "-journal"))):
                path.unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", type=int, default=4)
    parser.add_argument("--from-stage", choices=STAGES, default="preflight")
    parser.add_argument("--check-only", action="store_true", help="从本轮完整缓存构建并校验发布")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-shrink", action="store_true", help="显式放行 90%% 行数门禁")
    parser.add_argument("--backup-dir", type=Path, help="备份目录（默认 data/backups）")
    args = parser.parse_args(argv)
    if args.shards < 1:
        parser.error("--shards 必须大于零")
    try:
        refresh(args)
    except (RefreshError, OSError, sqlite3.Error) as exc:
        log(f"[ABORT] {exc}")
        return 1
    return 0


if __name__ == "__main__":
    def terminate(signum, frame):
        if not _committed:
            raise SystemExit(128 + signum)

    signal.signal(signal.SIGINT, terminate)
    signal.signal(signal.SIGTERM, terminate)
    sys.exit(main())
