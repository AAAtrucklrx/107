"""Synthetic review pages for rating-only and full-comment lookups."""
import sqlite3
from pathlib import Path

import pytest

from tools import advisor_tools


@pytest.fixture
def catalog(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema = Path(__file__).resolve().parents[1] / "database" / "schema_course.sql"
    conn.executescript(schema.read_text(encoding="utf-8"))
    conn.executemany("INSERT INTO courses(id, name, icourse_ids) VALUES (?, '图论', ?)",
                     [(1, "[]"), (2, "[102]")])
    conn.executemany("INSERT INTO course_rates(course_id, rating_avg, rating_count) VALUES (?, ?, ?)",
                     [(1, 8.3, 32), (2, 9.0, 12)])
    conn.executemany("INSERT INTO reviews(course_id, icourse_id, review_iid, teacher, content) "
                     "VALUES (1, 101, ?, '甲老师', ?)",
                     [(i, "这是评课社区里一条较长的原始评论。" * 80) for i in range(25)])
    conn.execute("INSERT INTO teachers(id, name) VALUES (1, '甲老师, 乙老师')")
    conn.execute("INSERT INTO course_teachers(course_id, teacher_id) VALUES (2, 1)")
    monkeypatch.setattr(advisor_tools, "_cdb", lambda: conn)
    return advisor_tools.get_course_reviews.invoke


@pytest.mark.parametrize("teacher, page, score, count", [
    ("甲老师", 101, 8.3, 32),
    ("甲老师、乙老师", 102, 9.0, 12),
    ("甲老师、丙老师", 101, 8.3, 32),
])
def test_stats_skip_comment_fetch_and_keep_section_evidence(catalog, monkeypatch, teacher, page, score, count):
    monkeypatch.setattr(advisor_tools, "_top_reviews", lambda *a, **kw: pytest.fail("fetched full comments"))
    result = catalog({"course_name": "图论", "teacher": teacher, "limit": 0})
    assert (result["rating_avg"], result["rate_count"]) == (score, count)
    assert result["reviews"] == [] and result["count"] == 0
    assert result["community_url"] == f"https://icourse.club/course/{page}"
    assert "统计" in result["message"] and "未请求评论" in result["message"]
    if page == 101:
        assert result["teacher"] == "甲老师"
        assert result["other_matching_classes"][0]["url"] == "https://icourse.club/course/102"
    if "丙老师" in teacher:
        assert "仅匹配到部分" in result["message"]


def test_stats_do_not_borrow_another_teachers_score(catalog):
    result = catalog({"course_name": "图论", "teacher": "丙老师", "limit": 0})
    assert "未找到" in result["message"] and result["rate_count"] == 0
    assert set(result["available_teachers"]) == {"甲老师", "乙老师"}


@pytest.mark.parametrize("args, expected", [({}, 6), ({"limit": 2}, 2), ({"limit": 30}, 20), ({"limit": -1}, 1)])
def test_default_and_nonzero_limits_keep_comments(catalog, args, expected):
    result = catalog({"course_name": "图论", **args})
    assert len(result["reviews"]) == result["count"] == expected
    assert result["reviews"][0]["content"].startswith("这是评课社区")
    assert result["community_url"] == "https://icourse.club/course/101"
