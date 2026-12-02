import json
import sqlite3
from types import SimpleNamespace

import pytest

from scripts import build_course_db as builder
from scripts import crawl_icourse as crawler


def page(number, total, ids):
    cards = "".join(
        f'<div class="col-md-12 col-xs-12"><a class="px16" href="/course/{cid}/">课</a>'
        '<span class="text-muted px12">(1 人评价)</span></div>' for cid in ids)
    return SimpleNamespace(status_code=200, text=f"共 {total} 门课（当前第 {number} 页）{cards}")


@pytest.fixture
def cache(tmp_path, monkeypatch):
    listing = tmp_path / "icourse_list.json"
    monkeypatch.setattr(crawler, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crawler, "LIST_FILE", listing)
    monkeypatch.setattr(crawler, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(crawler.time, "sleep", lambda _: None)
    monkeypatch.setattr(builder, "DATA_DIR", tmp_path)
    monkeypatch.setattr(builder, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(builder, "PROG_DIR", tmp_path / "programs_jw")
    return listing


@pytest.mark.parametrize("bad_page", [
    SimpleNamespace(status_code=503, text=""),
    SimpleNamespace(status_code=200, text="请稍后"),
    page(2, 11, [1]),  # repeated listing
])
def test_list_failure_preserves_completed_snapshot(cache, monkeypatch, bad_page):
    cache.write_text("[]")
    pages = iter([page(1, 11, range(1, 11)), bad_page])
    monkeypatch.setattr(crawler, "http_get", lambda _: next(pages))
    with pytest.raises(RuntimeError):
        crawler.cmd_list(force=True)
    assert cache.read_text() == "[]"


def test_resume_only_missing_detail_and_build_current_list(cache, monkeypatch, tmp_path):
    monkeypatch.setattr(crawler, "http_get", lambda _: page(1, 2, [10, 20]))
    crawler.cmd_list(force=True)
    detail = SimpleNamespace(status_code=200, text="""
        <title>数学（教师） - USTC评课社区</title>
        <span class="small grey align-bottom">2026秋 课程号：MATH</span>
        <div class="review" id="review-1"><span class="left-pd-md">2026春</span></div>
        """)
    responses = iter([detail, SimpleNamespace(status_code=200, text="invalid")])
    monkeypatch.setattr(crawler, "http_get", lambda _: next(responses))
    with pytest.raises(RuntimeError):
        crawler.cmd_detail(current_list=True)
    assert not (crawler.RAW_DIR / "20.json").exists()
    with pytest.raises(FileNotFoundError):
        builder.load_raw(current_list=True)
    stale = dict(json.loads((crawler.RAW_DIR / "10.json").read_bytes()), id=20, list_mtime_ns=0)
    crawler.write_json(crawler.RAW_DIR / "20.json", stale)
    with pytest.raises(ValueError, match="20"):
        builder.load_raw(current_list=True)
    urls = []
    def get_detail(url):
        urls.append(url)
        return detail
    monkeypatch.setattr(crawler, "http_get", get_detail)
    crawler.cmd_detail(current_list=True)
    assert urls == [f"{crawler.BASE}/course/20/"]
    crawler.write_json(crawler.RAW_DIR / "30.json", dict(stale, id=30))
    db = tmp_path / "course.db.staging"
    builder.build(db, current_list=True)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM courses").fetchone() == (2,)
        assert conn.execute("SELECT DISTINCT term FROM course_terms ORDER BY term").fetchall() == [
            (20261,), (20262,)]
    content = db.read_bytes()
    with pytest.raises(FileExistsError):
        builder.build(db)
    assert db.read_bytes() == content


def test_builder_refuses_even_absent_live_path(monkeypatch, tmp_path):
    monkeypatch.setattr(builder, "PROJECT_ROOT", tmp_path)
    target = tmp_path / "data" / "course_data.db"
    with pytest.raises(ValueError, match="refresh_course_db"):
        builder.build(target)
    assert not target.exists()


def test_check_only_accepts_complete_legacy_snapshot_and_rejects_mixed_cache(cache):
    rows = [{"id": cid, "review_count": 1} for cid in (1, 2)]
    cache.write_text(json.dumps(rows))
    crawler.RAW_DIR.mkdir()
    for cid in (1, 2):
        crawler.write_json(crawler.RAW_DIR / f"{cid}.json", {"id": cid, "course_name": "课", "reviews": []})
    assert len(builder.load_raw(cached_list=True)) == 2
    entry = {"id": 1, "list_mtime_ns": cache.stat().st_mtime_ns, "course_name": "课", "reviews": []}
    crawler.write_json(crawler.RAW_DIR / "1.json", entry)
    with pytest.raises(ValueError):
        builder.load_raw(cached_list=True)
    for row in rows:
        row["snapshot_version"] = 2
    crawler.write_json(cache, rows)
    with pytest.raises(ValueError):
        builder.load_raw(cached_list=True)
