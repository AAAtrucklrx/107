import asyncio
from contextlib import closing

import httpx
import pytest

from campus_kb import retrieval, wechat_import, vector_index
from campus_kb.reconciler import Reconciler
from campus_kb.store import open_db
from scripts import sync_campus_kb
from xiaowo_web.evidence.wechat import WechatClient, WechatUnavailable


@pytest.fixture
def db(tmp_path):
    with closing(open_db(tmp_path / "campus_kb.db")) as connection:
        yield connection


def test_url_list_import_uses_exact_whitelist_and_redacts(db, tmp_path, monkeypatch):
    requested, waits = [], []

    def respond(request):
        requested.append(str(request.url))
        official = request.url.path == "/s/official"
        author = "科大基建" if official else "中国科大社区读者"
        return httpx.Response(200, text=f"""
            <meta property="og:title" content="{author}的服务通知">
            <meta property="og:article:author" content="{author}">
            <div id="js_content">请通过校内服务平台提交信息，个人电话13812345678，
                私人邮件 author@example.test，公开值班电话0551-63601444。</div>
            <script>var createTime = '2026-11-17 09:00';</script>
        """)

    async def throttle(self, key, interval):
        waits.append((key, interval))

    monkeypatch.setattr("xiaowo_web.evidence.wechat._TokenBucket.wait", throttle)
    urls = tmp_path / "urls.txt"
    urls.write_text(
        "https://mp.weixin.qq.com/s/official?scene=1\n"
        "https://mp.weixin.qq.com/s/community\n"
        "https://mp.weixin.qq.com/s/official#repeat\n"
        "https://mp.weixin.qq.com.example.test/s/official\n",
        encoding="utf-8",
    )

    async def run(allow_community=False):
        client = WechatClient(client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
        try:
            return await wechat_import.import_urls(
                urls, Reconciler(db, tmp_path), client=client, allow_community=allow_community,
            )
        finally:
            await client.close()

    asyncio.run(run())
    rows = db.execute("SELECT * FROM campus_notices").fetchall()
    assert [(r["department"], r["source_tier"], r["published_at"]) for r in rows] == [
        ("科大基建", 2, "2026-11-17"),
    ]
    assert rows[0]["source_url"] == "https://mp.weixin.qq.com/s/official"
    assert "[已脱敏]" in rows[0]["content_text"]
    assert "13812345678" not in rows[0]["content_text"]
    assert "author@example.test" not in rows[0]["content_text"]
    assert "0551-63601444" in rows[0]["content_text"]
    assert requested == ["https://mp.weixin.qq.com/s/official", "https://mp.weixin.qq.com/s/community"]
    assert len(waits) == 2 and all(interval >= 2 for _, interval in waits)

    asyncio.run(run(allow_community=True))
    rows = db.execute("SELECT department, source_tier FROM campus_notices ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("科大基建", 2), ("中国科大社区读者", 3)]
    assert {meta["source_tier"] for _, meta in vector_index.desired_chunks(db).values()} == {2, 3}


def test_direct_fetch_rejects_redirect_to_search_domain():
    requested = []

    def respond(request):
        requested.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://weixin.sogou.com/s/not-an-article"})

    async def run():
        client = WechatClient(client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
        try:
            with pytest.raises(WechatUnavailable):
                await client.fetch_article_url("https://mp.weixin.qq.com.example.test/s/article")
            assert await client.fetch_article_url("https://mp.weixin.qq.com/s/article") is None
        finally:
            await client.close()

    asyncio.run(run())
    assert requested == ["mp.weixin.qq.com"]


def test_export_directory_is_offline_and_reconciles_article_copies(db, tmp_path):
    directory = tmp_path / "articles"
    directory.mkdir()
    (directory / "first.md").write_text("""---
title: 图书馆生活服务
account: 中国科大图书馆
author: 编辑
source_url: https://mp.weixin.qq.com/s/reading?from=group
publish_time: 2026-11-17 09:00
---

借阅服务说明。联系 reader@example.test 或 13912345678。请前往官方服务台办理。
""", encoding="utf-8")
    (directory / "copy.md").write_text("""# 图书馆生活服务的另一份导出

> 公众号：中国科大图书馆
> 原文链接：[阅读原文](https://mp.weixin.qq.com/s/reading)

借阅服务说明。联系 reader@example.test 或 13912345678。请前往官方服务台办理。
""", encoding="utf-8")
    (directory / "unofficial.md").write_text("""# 其他读者消息
作者：中科大读者
链接：https://mp.weixin.qq.com/s/no

读者个人经验。
""", encoding="utf-8")
    reconciler = Reconciler(db, tmp_path / "no-markdown")
    for _ in range(2):
        wechat_import.import_directory(tmp_path, reconciler)
    rows = db.execute("SELECT * FROM campus_notices").fetchall()
    assert len(rows) == 1
    assert rows[0]["source_tier"] == 2
    assert rows[0]["department"] == "中国科大图书馆"
    assert rows[0]["source_url"] == "https://mp.weixin.qq.com/s/reading"
    assert rows[0]["content_text"].startswith("借阅服务说明。")
    assert "reader@example.test" not in rows[0]["content_text"]
    assert "13912345678" not in rows[0]["content_text"]


def test_repair_guide_is_fused_into_search_faq(tmp_path, monkeypatch):
    from knowledge.vector_store import _KeywordEmbedder

    monkeypatch.setattr(retrieval, "ROOT", tmp_path)
    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (_KeywordEmbedder(), "fallback"))
    with closing(open_db(tmp_path / "data/campus_kb.db")) as db:
        sync_campus_kb.sync_repair_guide(db)
        sync_campus_kb.sync_repair_guide(db)
        assert db.execute("SELECT count(*) FROM campus_notices WHERE title='校园报修指南'").fetchone()[0] == 1
        vectors = vector_index.build_vectors(db, tmp_path / "knowledge/chroma_campus")
        assert vectors.written >= 1

    for question in ("科大保修在哪里保修", "宿舍报修电话"):
        result = retrieval.fused_knowledge_search(question, lambda _: {"found": False})
        guide = next(row for row in result["results"] if row["title"] == "校园报修指南")
        assert guide["retrieval_mode"] == "campus_vector"
        assert guide["source_tier"] == 1
        assert all(term in guide["content"] for term in (
            "科大基建", "https://xsfw.ustc.edu.cn/repair-v2/pc-app/home",
            "0551-63601444", "0551-63492109", "0551-63600860", "0551-63600800",
        ))
