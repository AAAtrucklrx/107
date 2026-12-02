from contextlib import closing
from math import sqrt
from types import SimpleNamespace

import chromadb
import numpy as np
import pytest

from campus_kb import retrieval
from campus_kb.store import open_db
from knowledge import document_loader, reranker, vector_store


def test_bom_multiline_metadata_and_context_on_body_and_notes(tmp_path):
    category = tmp_path / "生活"
    category.mkdir()
    (category / "用餐.md").write_text(
        "# 东区用餐指南\n\n## 分类\n生活 > 食\n\n## 关键词\n晚餐, 饭卡\n\n"
        "## 正文\n东苑提供午餐。\n\n可在窗口充值。\n\n"
        "## 注意事项\n窗口时间随学期调整。\n\n## 最后更新\n2026-07-01\n",
        encoding="utf-8-sig",
    )

    docs = document_loader.load_faq_documents(tmp_path)
    assert len(docs) == 3
    for i, (doc, body) in enumerate(zip(docs, ["东苑提供午餐。", "可在窗口充值。", "窗口时间随学期调整。"])):
        meta = doc["metadata"]
        assert (meta["title"], meta["subcategory"], meta["keywords"], meta["last_updated"]) == (
            "东区用餐指南", "生活 > 食", "晚餐, 饭卡", "2026-07-01",
        )
        assert (meta["chunk_index"], meta["chunk_count"]) == (i, 3)
        content = doc["content"]
        assert content.endswith(body)
        header = content.removesuffix(body)
        assert all(word in header for word in ("生活", "东区用餐指南", "晚餐", "饭卡"))


@pytest.mark.parametrize("updated", ["## 最后更新 2026-07-01", "| 最后更新 | 2026-07-01 |"])
def test_inline_and_table_metadata_and_existing_title(updated):
    parsed = document_loader._parse_faq_doc(
        f"# 乘车指南\n## 分类 生活 > 行\n## 关键词 校车, 班次\n{updated}\n"
        "## 正文\n乘车指南列出了各站点。", "生活",
    )
    meta = parsed["metadata"]
    assert (meta["subcategory"], meta["keywords"], meta["last_updated"]) == (
        "生活 > 行", "校车, 班次", "2026-07-01",
    )
    assert parsed["body_chunks"] == ["乘车指南列出了各站点。"]


def test_context_leaves_room_for_unbroken_body_without_losing_text():
    limit = document_loader.MAX_CHUNK_LEN
    body = "甲" * (2 * limit)
    parsed = document_loader._parse_faq_doc(f"# 乘车指南\n## 关键词 班次\n## 正文\n{body}", "生活")
    chunks = parsed["body_chunks"]
    assert all(len(chunk) <= limit and "乘车指南" in chunk.partition("甲")[0] for chunk in chunks)
    assert sum(chunk.count("甲") for chunk in chunks) == len(body)


def test_context_preserves_sentence_grouping():
    sentence = "甲" * 30 + "。"
    parsed = document_loader._parse_faq_doc(f"# 乘车指南\n## 正文\n{sentence * 8}", "生活")
    chunks = parsed["body_chunks"]
    assert len(chunks) == 4
    assert all(chunk.endswith(f"{sentence}\n{sentence}") for chunk in chunks)


def test_location_and_canteen_are_recovered_below_the_api_threshold(tmp_path, monkeypatch):
    titles = ["东区食堂", "西区食堂", "实验安全", "宿舍维修", "运动场地", "学生证补办"]
    store = vector_store.FAQVectorStore(str(tmp_path / "faq"))
    monkeypatch.setattr(reranker, "rerank_available", lambda: False)
    store._embedding_model = SimpleNamespace(encode=lambda _: np.array([[1.0, 0.0]]))
    store._embed_method = "api"
    with closing(store.client):
        store.collection.add(
            ids=[f"faq_{i}_chunk0" for i in range(len(titles))],
            documents=titles, metadatas=[{"title": title} for title in titles],
            embeddings=[[.4, sqrt(1 - .4 ** 2)]] * len(titles),
        )
        assert vector_store.THRESHOLD_MAP["api"] == .42
        for area in ("东区", "西区"):
            query = f"{area}有哪些食堂"
            assert vector_store._recovery_terms(query) == {area, "食堂"}
            result = store.search(query)
            assert result["found"] and result["top_score"] == pytest.approx(.4)
            hit, = result["results"]
            assert (hit["title"], hit["lexical_recovery_rank"]) == (f"{area}食堂", 1)


def test_recovery_excludes_question_words_but_keeps_unmatched_topics():
    for filler in ("哪几个", "哪几家", "有啥", "在哪", "在哪里", "是什么", "多少个", "怎么样"):
        assert vector_store._recovery_terms(f"东区{filler}食堂") == {"东区", "食堂"}
    assert "企鹅" in vector_store._recovery_terms("东区有哪些企鹅食堂")


@pytest.mark.parametrize("mode", ["api", "local", "fallback"])
def test_campus_vector_gate_is_independent_of_faq(tmp_path, monkeypatch, mode):
    db = tmp_path / "campus.db"
    open_db(db).close()
    chroma = tmp_path / "vectors"
    with chromadb.PersistentClient(path=str(chroma)) as client:
        collection = client.create_collection(retrieval.COLLECTION, embedding_function=None,
                                              metadata={"hnsw:space": "cosine"})
        scores = [.44, .8]
        collection.add(
            ids=["low", "high"], documents=["项目申请条件\n关键词：项目申请", "项目申请材料"],
            embeddings=[[s, sqrt(1 - s ** 2)] for s in scores],
            metadatas=[{"doc_title": "申请办法", "doc_type": "notice", "source_tier": 1, "is_active": True,
                        "source_url": f"https://ustc.edu.cn/{i}"} for i in range(len(scores))],
        )
    embedder = SimpleNamespace(encode=lambda _: np.array([[1., 0.]]))
    monkeypatch.setattr(vector_store, "shared_embedder", lambda: (embedder, mode))
    search = retrieval.CampusKBRetriever(db, chroma).search_chunks
    for faq_threshold in (.01, .99):
        monkeypatch.setitem(vector_store.THRESHOLD_MAP, mode, faq_threshold)
        assert [row["id"] for row in search("项目申请")] == ["high"]


def test_life_service_question_requires_topic_support_from_a_lone_notice(tmp_path, monkeypatch):
    monkeypatch.setattr(retrieval, "ROOT", tmp_path)
    open_db(tmp_path / "data/campus_kb.db").close()
    notice = retrieval._candidate(
        "notice:1:hash:0", "东区停电通知", "东区配电设施例行检修，期间中断供电。" * 30, .85,
        "https://ustc.edu.cn/outage", "后勤", "", 1, "campus_vector",
    )
    monkeypatch.setattr(retrieval.CampusKBRetriever, "_vectors", lambda *args, **kwargs: [notice])

    def search(query):
        return retrieval.fused_knowledge_search(query, lambda _: {"found": False, "results": []})

    for service in ("食堂", "校车", "校医院", "报修"):
        result = search(f"东区的{service}在哪里")
        assert not result["found"] and result["results"] == []
    assert search("东区停电通知涉及哪些食堂")["results"] == [notice]

    notice["content"] = "因检修中断供电，东区餐厅晚餐改在二楼供应。"
    assert search("东区有哪些食堂")["results"] == [notice]

    notice["title"] = "高新校区预约通知"
    notice["content"] = "本学期九价疫苗预约将于周五开放。"
    assert not search("高新校区有哪些食堂")["found"]
    assert search("高新校区的校医院能预约九价疫苗吗")["results"] == [notice]
