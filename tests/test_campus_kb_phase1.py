import hashlib
from pathlib import Path

import httpx
import pytest

from campus_kb.collectors import parse_rss
from campus_kb.guards import CollectionError, PublicFetcher, check_url, redact, validate_rows
from campus_kb.reconciler import Reconciler
from campus_kb.store import Notice, open_db, save_snapshot, search_notices


@pytest.fixture
def db(tmp_path):
    connection = open_db(tmp_path / "campus_kb.db")
    yield connection
    connection.close()


@pytest.mark.parametrize("url", [
    "https://passport.ustc.edu.cn./login",
    "https://wvpn.ustc.edu.cn/",
    "https://jw.ustc.edu.cn/",
    "https://mis.teach.ustc.edu.cn/",
    "https://yjs1.ustc.edu.cn/",
    "https://bbs.ustc.edu.cn/",
    "https://www.ustcforum.com/",
    "https://blog.ustc.edu.cn/",
    "https://ustc.edu.cn.example.com/",
    "https://user@www.ustc.edu.cn/",
    "https://www.ustc.edu.cn:8443/",
])
def test_rejects_non_public_urls_even_if_allowlisted(url):
    host = httpx.URL(url).host.rstrip(".")
    allowed = {host} if host not in {"ustc.edu.cn.example.com", "www.ustc.edu.cn"} else {
        "www.ustc.edu.cn"
    }
    with pytest.raises(CollectionError):
        check_url(url, allowed)


@pytest.mark.parametrize("target", ["//passport.ustc.edu.cn/login", "https://example.org/"])
def test_redirect_is_blocked_before_request(target):
    visited = []

    def respond(request):
        visited.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        return httpx.Response(302, headers={"location": target})

    with httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=True) as client:
        fetcher = PublicFetcher(client, {"www.ustc.edu.cn"}, interval=0)
        with pytest.raises(CollectionError, match="禁止|白名单"):
            fetcher.get("https://www.ustc.edu.cn/index.htm")
        with pytest.raises(CollectionError, match="robots.txt 拒绝"):
            fetcher.get("https://www.ustc.edu.cn/private")
    assert visited == ["https://www.ustc.edu.cn/robots.txt", "https://www.ustc.edu.cn/index.htm"]


def test_redaction_preserves_office_phone_and_email():
    text = "手机13800138000，身份证34010419900101001X，办公室0551-63601234，邮箱lab@ustc.edu.cn"
    cleaned = redact(text)
    assert "13800138000" not in cleaned
    assert "34010419900101001X" not in cleaned
    assert "0551-63601234" in cleaned
    assert "lab@ustc.edu.cn" in cleaned
    assert "13800138000@ustc.edu.cn" in redact("13800138000@ustc.edu.cn")


@pytest.mark.parametrize("rows", [[], [("有效", "/a"), ("", "/b"), ("无链接", "")]])
def test_dom_breaker(rows):
    with pytest.raises(CollectionError, match="DOM"):
        validate_rows(rows)


def test_dom_half_missing_is_allowed():
    validate_rows([("有效", "/a"), ("", "/b")])


def test_snapshot_hash_is_idempotent(db, tmp_path):
    data = b"<html>public</html>"
    url = "https://www.ustc.edu.cn/index.htm"
    for _ in range(2):
        save_snapshot(db, tmp_path / "campus_snapshots", "ustc-news", url, data, "html")
    records = db.execute("SELECT content_hash, storage_path FROM raw_snapshots").fetchall()
    assert len(records) == 1
    assert records[0]["content_hash"] == hashlib.sha256(data).hexdigest()
    assert Path(records[0]["storage_path"]).read_bytes() == data


def test_reconciles_markdown_and_notice_versions(db, tmp_path):
    md = tmp_path / "rule.md"
    md.write_text(
        "# 学籍管理办法\n\n## 正文\n现行规定。\n\n## 最后更新\n| 最后更新 | 2025-06-01 |\n",
        encoding="utf-8",
    )
    reconciler = Reconciler(db, tmp_path)
    url = "https://www.ustc.edu.cn/info/1002/42.htm"

    def policy(date, content, tier=1):
        return Notice("ustc-notices", url, tier, "学籍管理办法",
                      published_at=date, content_text=content)

    assert reconciler.apply(policy("2024-06-01", "过期规定。"))[0] == "SKIP_STALE"
    assert db.execute("SELECT count(*) FROM campus_notices").fetchone()[0] == 0
    assert reconciler.apply(policy("2025-06-01", "现行规定。"))[0] == "SKIP_STALE"
    assert reconciler.apply(policy("2026-06-01", "修订规定。", 2))[0] == "UPGRADE"
    assert reconciler.apply(policy("2025-07-01", "较旧规定。", 1))[0] == "SKIP_STALE"

    other_url = "https://www.ustc.edu.cn/info/1002/43.htm"
    notice = Notice("ustc-notices", other_url, 2, "选课通知", published_at="2026-06-01")
    assert reconciler.apply(notice)[0] == "NEW"
    enriched = Notice("ustc-notices", other_url, 2, "选课通知",
                      published_at="2026-06-01", content_text="正选阶段安排")
    assert reconciler.apply(enriched)[0] == "ENRICH"
    assert reconciler.apply(enriched)[0] == "SKIP_STALE"
    higher_tier = Notice("ustc-notices", other_url, 1, "选课通知",
                         published_at="2026-06-01", content_text="补选阶段安排")
    assert reconciler.apply(higher_tier)[0] == "UPGRADE"
    assert reconciler.apply(enriched)[0] == "SKIP_STALE"

    old, middle, current = db.execute(
        "SELECT * FROM campus_notices WHERE source_url=? ORDER BY id", (other_url,)
    ).fetchall()
    assert (old["is_active"], old["superseded_by"]) == (0, middle["id"])
    assert (middle["is_active"], middle["superseded_by"]) == (0, current["id"])
    assert (current["is_active"], current["superseded_by"]) == (1, None)
    assert [row["title"] for row in search_notices(db, "课通")] == ["选课通知"]
    assert [row["title"] for row in search_notices(db, "补选")] == ["选课通知"]
    assert search_notices(db, "正选") == []


def test_rss_accepts_declared_chinese_encoding_and_preserves_dates(db):
    source = db.execute("SELECT * FROM source_registry WHERE id='ustc-notices'").fetchone()
    xml = """<?xml version="1.0" encoding="gb2312"?>
    <rss><channel><item><title>教学通知</title><link>/info/1002/1.htm</link>
    <pubDate>Mon, 30 Nov 2026 08:00:00 +0800</pubDate>
    <description><![CDATA[<p>公开摘要</p>]]></description></item></channel></rss>"""
    rows = parse_rss(xml.encode("gb2312"), "https://www.ustc.edu.cn/feed", source,
                     {"www.ustc.edu.cn"}, 15)
    assert len(rows) == 1
    assert (rows[0].title, rows[0].published_at, rows[0].summary) == (
        "教学通知", "2026-11-30", "公开摘要",
    )


def test_defense_entries_share_a_listing_without_overwriting_each_other(db, tmp_path):
    from campus_kb.collectors import parse_html

    source = db.execute("SELECT * FROM source_registry WHERE id='defense'").fetchone()
    base = source["source_url"]
    page = """
    <table>
      <tr><td>论文题目</td><td>答辩人</td><td>学科专业</td><td>答辩时间</td><td>答辩地点</td><td>院系</td></tr>
      <tr><td>测试论文甲</td><td>测试姓名甲</td><td>测试专业</td><td>2026-11-30</td><td>测试楼</td><td>测试院系</td></tr>
      <tr><td>测试论文乙</td><td>测试姓名乙</td><td>测试专业</td><td>2026-11-30</td><td>测试楼</td><td>测试院系</td></tr>
    </table>
    """
    notices = parse_html(page.encode(), base, source, {"pyxt.ustc.edu.cn"}, 15)
    reconciler = Reconciler(db, tmp_path)
    assert [reconciler.apply(notice)[0] for notice in notices] == ["NEW", "NEW"]
    rows = search_notices(db, "测试论文")
    assert len(rows) == 2
    assert all(row["source_url"] == base and row["published_at"] is None for row in rows)
    assert "答辩时间：2026-11-30" in rows[0]["content_text"]
    assert "测试姓名" not in rows[0]["content_text"]


def test_blocked_detail_is_skipped_and_other_sources_continue(db, tmp_path, monkeypatch):
    from campus_kb.collectors import collect_notices

    db.execute("DELETE FROM org_units")
    db.execute("DELETE FROM source_registry WHERE id NOT IN ('news', 'teach')")
    db.commit()
    original_client = httpx.Client

    def respond(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.host == "www.teach.ustc.edu.cn":
            return httpx.Response(500)
        if request.url.path == "/blocked":
            return httpx.Response(302, headers={"location": "https://passport.ustc.edu.cn/login"})
        return httpx.Response(200, text="""
        <div class="news-index">
          <div class="news-item"><a href="/blocked">受限详情</a></div>
        </div>
        """)

    monkeypatch.setattr("campus_kb.collectors.httpx.Client",
                        lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs))
    monkeypatch.setattr("campus_kb.guards.time.sleep", lambda seconds: None)
    runs = collect_notices(db, Reconciler(db, tmp_path), snapshots=tmp_path / "snapshots")
    assert [run.status for run in runs] == ["失败", "失败"]
    assert "HTTP 500" in runs[0].notes[0]
    assert "跳过条目" in runs[1].notes[0]
    assert db.execute("SELECT count(*) FROM campus_notices").fetchone()[0] == 0


@pytest.mark.parametrize(("scene", "url"), [
    ("研究生招生在线", "https://yz.ustc.edu.cn"),
    ("硕士招生", "https://yz.ustc.edu.cn"),
    ("本科招生", "https://zsb.ustc.edu.cn"),
    ("研究生答辩公示", "https://pyxt.ustc.edu.cn/?menu=public_replay"),
])
def test_official_link_scenes(scene, url):
    from tools.link_tools import render_link

    assert render_link.invoke({"scene": scene})["url"] == url
