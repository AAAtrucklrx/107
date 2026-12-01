from types import SimpleNamespace

import numpy as np
import pytest

from knowledge import reranker, vector_store


@pytest.fixture
def faq(monkeypatch):
    documents = {
        "faq_1_chunk0": "校医院门诊安排与就诊时间",
        "faq_1_chunk1": "挂号方式为现场挂号，需携带校园卡。",
        "faq_2_chunk0": "校医院的急诊安排和志愿者活动",
        "faq_3_chunk0": "食堂和宿舍的日常开放时间",
    }
    store = vector_store.FAQVectorStore.__new__(vector_store.FAQVectorStore)
    ids = list(documents)

    def get(ids=None):
        ids = list(documents) if ids is None else ids
        return {"ids": ids, "documents": [documents[key] for key in ids],
                "metadatas": [{"title": ""}] * len(ids)}

    store.collection = SimpleNamespace(
        count=lambda: len(documents), get=get,
        query=lambda **_: {"ids": [ids], "distances": [[.68, .67, .60, .78]]},
    )
    store._embedding_model = SimpleNamespace(encode=lambda _: np.array([[1., 0.]]))
    store._embed_method = "api"
    store._bm25_index = None
    monkeypatch.setattr(store, "_collection_dim", lambda: 2)
    monkeypatch.setattr(reranker, "rerank_available", lambda: False)
    return store


def test_faq_recovers_subthreshold_candidate_with_strong_terms(faq):
    result = faq.search("到科大校医院看门诊咋挂号，得带啥呀？")
    assert result["found"]
    assert result["top_score"] < .42
    assert "faq_1_chunk1" in {row["id"] for row in result["results"]}
    assert all(row["id"].startswith("faq_1_") for row in result["results"])


@pytest.mark.parametrize("query", [
    "外星文明怎样用量子烤箱给蓝鲸烤蛋糕？",
    "没有校园卡的企鹅能去南极医院挂号吗？",
    "银河宇宙飞船变成了奶酪，去哪儿修理？",
])
def test_faq_rejects_unrelated_questions_with_subthreshold_vectors(faq, query):
    assert faq.search(query)["found"] is False


def test_faq_recovery_requires_minimum_vector_support(faq):
    faq.collection.query = lambda **_: {
        "ids": [list(faq.collection.get()["ids"])], "distances": [[.81, .75, .77, .80]],
    }
    assert faq.search("校医院 门诊 挂号")["found"] is False
