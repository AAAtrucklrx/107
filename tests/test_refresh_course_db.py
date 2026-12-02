"""Exercise the refresh CLI with real SQLite files under a temporary project root."""
from contextlib import closing, nullcontext, suppress
import fcntl
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
import requests


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "database/schema_course.sql"
TARGET = Path("data/course_data.db")

# The builder leaves a committed change in the WAL. Its validator is the real
# check_course_db.py, so publishing only the main file would lose that change.
BUILDER = """\
import argparse
import os
from pathlib import Path
import shutil
import sqlite3

parser = argparse.ArgumentParser()
parser.add_argument("--db", type=Path, required=True)
generation = parser.add_mutually_exclusive_group(required=True)
generation.add_argument("--current-list", action="store_true")
generation.add_argument("--cached-list", action="store_true")
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
assert args.db != root / "data/course_data.db"
assert args.db.parent == root / "data"
(root / "build.started").touch()
shutil.copyfile(root / "candidate.db", args.db)
db = sqlite3.connect(args.db)
assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
db.execute("UPDATE courses SET name='published' WHERE id=1")
db.commit()
os._exit(0)
"""


def write_snapshot(path, *, courses=10, reviews=10, programs=10, stars=0):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        db.execute("PRAGMA journal_mode=DELETE")
        db.executemany("INSERT INTO courses(name, icourse_ids) VALUES ('original','[1]')",
                       [()] * courses)
        db.executemany(
            "INSERT INTO reviews(course_id, icourse_id, review_iid, stars) VALUES (1, 1, ?, ?)",
            ((i, stars) for i in range(reviews)),
        )
        db.executemany("INSERT INTO programs(id) VALUES (?)", ((i,) for i in range(programs)))
        db.commit()


@pytest.fixture
def refresh(tmp_path):
    scripts = tmp_path / "scripts"
    raw = scripts / "data/raw"
    raw.mkdir(parents=True)
    (raw / "cached.json").write_text("[]")
    (scripts / "data/programs_jw").mkdir()
    (scripts / "data/icourse_list.json").write_text("[]")
    (tmp_path / "data").mkdir()
    backups = tmp_path / "backups"
    backups.mkdir()
    for name in ("refresh_course_db.py", "check_course_db.py"):
        shutil.copyfile(ROOT / "scripts" / name, scripts / name)
    (scripts / "build_course_db.py").write_text(BUILDER)
    (scripts / "crawl_icourse.py").write_text('raise AssertionError("unexpected crawl")')
    write_snapshot(tmp_path / TARGET)
    main = runpy.run_path(str(scripts / "refresh_course_db.py"))["main"]

    def invoke(*extra, from_stage="build"):
        options = ["--from-stage", from_stage] if from_stage else []
        return main([*options, "--backup-dir", str(backups), *extra])

    return invoke


def assert_preserved(root, original):
    assert (root / TARGET).read_bytes() == original
    assert not list((root / "data").glob("*.staging*"))
    assert (root / "scripts/data/raw/cached.json").read_text() == "[]"


def test_publish_replaces_inode_and_backs_up_old_snapshot(refresh, tmp_path, capfd):
    target = tmp_path / TARGET
    # The deployed snapshot has a WAL-mode header, even at a clean checkpoint.
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    original = target.read_bytes()
    write_snapshot(tmp_path / "candidate.db", reviews=11)

    with target.open("rb") as old_reader:
        assert refresh() == 0
        assert "9/9 通过" in capfd.readouterr().out
        assert old_reader.read() == original
        assert target.stat().st_ino != os.fstat(old_reader.fileno()).st_ino

    with closing(sqlite3.connect(target)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        assert db.execute("SELECT count(*) FROM reviews").fetchone() == (11,)
        assert db.execute("SELECT name FROM courses WHERE id=1").fetchone() == ("published",)
    assert not Path(f"{target}-wal").exists()
    assert not Path(f"{target}-shm").exists()
    assert not list(target.parent.glob("*.staging*"))
    manifest, = (tmp_path / "backups").glob("*.sha256")
    digest, filename = manifest.read_text().strip().split(maxsplit=1)
    backup = manifest.parent / filename.lstrip("*")
    assert backup.read_bytes() == original
    assert digest == hashlib.sha256(original).hexdigest()


def test_failed_check_keeps_original_and_cache(refresh, tmp_path, capfd):
    original = (tmp_path / TARGET).read_bytes()
    write_snapshot(tmp_path / "candidate.db", stars=9)
    assert refresh() != 0
    assert "8/9 通过" in capfd.readouterr().out
    assert_preserved(tmp_path, original)
    assert not list((tmp_path / "backups").iterdir())


@pytest.mark.parametrize("table", ["courses", "reviews", "programs"])
def test_shrink_in_any_protected_table_aborts(refresh, tmp_path, table):
    original = (tmp_path / TARGET).read_bytes()
    write_snapshot(tmp_path / "candidate.db", **{table: 8})
    assert refresh() != 0
    assert_preserved(tmp_path, original)
    assert not list((tmp_path / "backups").iterdir())


@pytest.mark.parametrize(("reviews", "options"), [(9, []), (8, ["--allow-shrink"])])
def test_ninety_percent_and_explicit_override(refresh, tmp_path, reviews, options):
    write_snapshot(tmp_path / "candidate.db", reviews=reviews)
    assert refresh(*options) == 0
    with closing(sqlite3.connect(tmp_path / TARGET)) as db:
        assert db.execute("SELECT count(*) FROM reviews").fetchone() == (reviews,)


def test_concurrent_lock_prevents_build(refresh, tmp_path):
    original = (tmp_path / TARGET).read_bytes()
    write_snapshot(tmp_path / "candidate.db")
    with (tmp_path / "data/.course_db_refresh.lock").open("a") as other:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert refresh() != 0
    assert not (tmp_path / "build.started").exists()
    assert_preserved(tmp_path, original)


def test_insufficient_disk_space_prevents_build(refresh, tmp_path, monkeypatch):
    original = (tmp_path / TARGET).read_bytes()
    write_snapshot(tmp_path / "candidate.db")
    disk = shutil.disk_usage(tmp_path)._replace(free=3 * 1024**3 - 1)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: disk)
    assert refresh() != 0
    assert not (tmp_path / "build.started").exists()
    assert_preserved(tmp_path, original)


def test_failed_atomic_replace_keeps_original(refresh, tmp_path, monkeypatch):
    target = tmp_path / TARGET
    original = target.read_bytes()
    replace = os.replace

    def fail_publication(source, destination, *args, **kwargs):
        if Path(destination) == target:
            raise OSError("simulated rename failure")
        return replace(source, destination, *args, **kwargs)

    write_snapshot(tmp_path / "candidate.db", reviews=11)
    monkeypatch.setattr(os, "replace", fail_publication)
    assert refresh() != 0
    assert_preserved(tmp_path, original)


def test_keeps_three_recent_backups(refresh, tmp_path):
    backups = tmp_path / "backups"
    unrelated = backups / "manual-backup.db"
    unrelated.write_bytes(b"manual")
    old_digests = []
    for reviews in range(11, 15):
        old_digests.append(hashlib.sha256((tmp_path / TARGET).read_bytes()).hexdigest())
        candidate = tmp_path / "candidate.db"
        candidate.unlink(missing_ok=True)
        write_snapshot(candidate, reviews=reviews)
        assert refresh() == 0

    manifests = list(backups.glob("*.sha256"))
    assert len(manifests) == 3
    assert {m.read_text().split()[0] for m in manifests} == set(old_digests[-3:])
    assert unrelated.read_bytes() == b"manual"
    assert len(list(backups.iterdir())) == 7


def test_nonempty_live_wal_preserves_committed_data(refresh, tmp_path):
    target = tmp_path / TARGET
    write_snapshot(tmp_path / "candidate.db")
    with closing(sqlite3.connect(target)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("UPDATE courses SET name='pending checkpoint' WHERE id=1")
        writer.commit()
        wal = Path(f"{target}-wal")
        original = target.read_bytes()
        committed_wal = wal.read_bytes()
        assert committed_wal
        assert refresh() != 0
        assert_preserved(tmp_path, original)
        assert wal.read_bytes() == committed_wal
    with closing(sqlite3.connect(target)) as reader:
        assert reader.execute("SELECT name FROM courses WHERE id=1").fetchone() == (
            "pending checkpoint",
        )


@pytest.mark.parametrize(
    ("options", "stage"), [(["--check-only"], "preflight"), ([], "check")]
)
def test_resuming_without_crawl_still_rebuilds_and_validates(refresh, tmp_path, options, stage, capfd):
    write_snapshot(tmp_path / "candidate.db", reviews=11)
    assert refresh(*options, from_stage=stage) == 0
    assert "9/9 通过" in capfd.readouterr().out
    with closing(sqlite3.connect(tmp_path / TARGET)) as db:
        assert db.execute("SELECT count(*) FROM reviews").fetchone() == (11,)


@pytest.mark.parametrize(("from_stage", "partial", "expected"), [
    ("list", False, ["list", "--force"]),
    ("list", True, ["list"]),
    (None, True, ["list", "--force"]),
])
def test_list_checkpoint_only_applies_to_explicit_resume(
    refresh, tmp_path, monkeypatch, from_stage, partial, expected
):
    scripts = tmp_path / "scripts"
    if partial:
        (scripts / "data/icourse_list.partial").write_text("[]")
    monkeypatch.setattr(requests, "get", lambda *a, **kw: nullcontext(SimpleNamespace(status_code=200)))
    # Record the actual child arguments and stop before reaching detail.
    (scripts / "crawl_icourse.py").write_text(
        "from pathlib import Path\n"
        "import sys\n"
        "Path('list-arguments').write_text(' '.join(sys.argv[1:]))\n"
        "sys.exit(17)\n"
    )
    assert refresh(from_stage=from_stage) != 0
    assert (tmp_path / "list-arguments").read_text().split() == expected


def test_stage_keeps_lock_after_parent_sigkill(refresh, tmp_path):
    scripts = tmp_path / "scripts"
    (scripts / "crawl_icourse.py").write_text(
        "from pathlib import Path\n"
        "import signal\n"
        "Path('child-running').touch()\n"
        "signal.pause()\n"
    )
    write_snapshot(tmp_path / "candidate.db", reviews=11)
    original = (tmp_path / TARGET).read_bytes()
    parent = subprocess.Popen(
        [sys.executable, str(scripts / "refresh_course_db.py"), "--from-stage", "list"],
        cwd=tmp_path, start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not (tmp_path / "child-running").exists():
            assert parent.poll() is None, "refresh exited before starting the crawler"
            assert time.monotonic() < deadline, "crawler failed to start"
            time.sleep(0.02)
        parent.kill()
        assert parent.wait(timeout=5) == -signal.SIGKILL
        assert refresh() != 0
        assert not (tmp_path / "build.started").exists()
        assert_preserved(tmp_path, original)
    finally:
        # The crawler is deliberately orphaned above. Kill its isolated process group.
        with suppress(ProcessLookupError):
            os.killpg(parent.pid, signal.SIGKILL)
        parent.wait(timeout=5)
