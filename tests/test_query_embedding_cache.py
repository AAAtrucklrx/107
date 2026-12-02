from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import numpy as np

from knowledge import vector_store as vs


class CountingEmbedder:
    def __init__(self, coordinate):
        self.coordinate = coordinate
        self.calls = Counter()

    def encode(self, texts):
        self.calls.update(texts)
        return np.array([[self.coordinate, self.calls[text]] for text in texts])


def test_faq_search_and_default_query_share_only_the_active_embedder(tmp_path, monkeypatch):
    model = CountingEmbedder(7)
    monkeypatch.setattr(vs, "shared_embedder", lambda: (model, "api"))
    store = vs.FAQVectorStore(str(tmp_path / "faq"))
    store._embedding_model, store._embed_method = model, "api"
    store.add_documents([{"id": "guide", "content": "学生指南", "metadata": {"title": "指南"}}])
    assert vs.encode_query_cached("学生") == [7, 1]
    assert store.search("学生")["results"][0]["id"] == "guide"
    assert model.calls["学生"] == 1

    store._embed_method = "fallback"
    store.search("学生")
    assert model.calls["学生"] == 2

    replacement = CountingEmbedder(9)
    monkeypatch.setattr(vs, "shared_embedder", lambda: (replacement, "api"))
    assert vs.encode_query_cached("学生") == [9, 1]


def test_expiry_lru_and_mutating_a_result(monkeypatch):
    model = CountingEmbedder(1)
    now = 0
    monkeypatch.setattr(vs, "shared_embedder", lambda: (model, "local"))
    monkeypatch.setattr(vs, "monotonic", lambda: now)
    vs.encode_query_cached("甲")[0] = 99
    for i in range(vs._QUERY_CACHE_SIZE - 1):
        vs.encode_query_cached(f"乙{i}")
    now = 20
    assert vs.encode_query_cached("甲") == [1, 1]
    vs.encode_query_cached("丙")
    assert vs.encode_query_cached("乙0") == [1, 2]
    now = 51
    assert vs.encode_query_cached("丙") == [1, 2]


def test_concurrent_queries_share_work_only_for_identical_inputs(monkeypatch):
    # Both independent provider calls must run together, even while a duplicate
    # of each is waiting for the result.
    provider = Barrier(2, timeout=5)
    workers = Barrier(4, timeout=5)
    model = CountingEmbedder(2)
    original = model.encode

    def encode(texts):
        provider.wait()
        return original(texts)

    model.encode = encode
    monkeypatch.setattr(vs, "shared_embedder", lambda: (model, "api"))

    def lookup(text):
        workers.wait()
        return vs.encode_query_cached(text)

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lookup, ["甲", "甲", "乙", "乙"])) == [[2, 1]] * 4
    assert model.calls == {"甲": 1, "乙": 1}
