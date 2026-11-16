"""Provider limits and atomic intent initialization; all data is synthetic."""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from knowledge import intent_classifier as ic
from knowledge import vector_store as vs


class LimitedProvider:
    def __init__(self):
        self.sizes = []

    def __call__(self, texts):
        self.sizes.append(len(texts))
        if len(texts) > 10:
            raise ValueError("provider batch limit exceeded")
        return [[float(text), 1.0, 2.0] for text in texts]


def test_encode_116_inputs_respects_limit_and_preserves_order():
    provider = LimitedProvider()
    vectors = vs._APIEmbedder(provider).encode([str(i) for i in range(116)])
    assert vectors.shape == (116, 3)
    np.testing.assert_array_equal(vectors[:, 0], np.arange(116))
    assert provider.sizes == [10] * 11 + [6]


def test_empty_encode_never_sends_request_and_keeps_known_dimension():
    provider = LimitedProvider()
    embedder = vs._APIEmbedder(provider)
    assert embedder.encode([]).shape == (0, 0)
    assert provider.sizes == []
    assert embedder.encode("5").shape == (1, 3)
    assert embedder.encode([]).shape == (0, 3)
    assert provider.sizes == [1]


@pytest.mark.parametrize("bad", [[], [[1, 2]], [[1, 2], [3]], [[1, float('nan')], [2, 3]],
    [[1, float('inf')], [2, 3]], [[1, 1e100], [2, 3]], [[0, 0], [1, 2]],
    [["1", "2"], ["3", "4"]], [[True, False], [False, True]]])
def test_invalid_provider_output_is_rejected(bad):
    with pytest.raises(ValueError):
        vs._APIEmbedder(lambda texts: bad).encode(["a", "b"])


def test_dimension_change_between_batches_or_calls_is_rejected():
    provider = lambda texts: [[1.0] * (2 if len(texts) > 1 else 3) for _ in texts]
    embedder = vs._APIEmbedder(provider)
    with pytest.raises(ValueError):
        embedder.encode(["a"] * 11)
    assert embedder.encode(["a", "b"]).shape == (2, 2)
    with pytest.raises(ValueError):
        embedder.encode("c")


def test_document_insert_receives_all_vectors_only_after_every_batch_succeeds():
    provider = LimitedProvider()
    store = vs.FAQVectorStore.__new__(vs.FAQVectorStore)
    store._embedding_model = vs._APIEmbedder(provider)
    saved = []
    store.collection = SimpleNamespace(get=lambda **kw: {"embeddings": []},
                                       add=lambda **kw: saved.append(kw))
    documents = [{"id": str(i), "content": str(i), "metadata": {"source": "synthetic"}}
                 for i in range(23)]
    store.add_documents(documents)
    assert len(saved) == 1
    assert [row[0] for row in saved[0]["embeddings"]] == list(range(23))
    assert provider.sizes == [10, 10, 3]
    calls = []
    def fails_second(texts):
        calls.append(len(texts))
        if len(calls) == 2:
            raise RuntimeError("synthetic upstream failure")
        return [[1.0, 2.0] for _ in texts]
    store._embedding_model = vs._APIEmbedder(fails_second)
    with pytest.raises(RuntimeError):
        store.add_documents(documents)
    assert len(saved) == 1  # no partial insertion


def test_document_ingestion_and_search_share_batched_vector_space(tmp_path, monkeypatch):
    from knowledge import reranker
    monkeypatch.setattr(reranker, "rerank_available", lambda: False)
    provider = LimitedProvider()
    store = vs.FAQVectorStore(persist_dir=str(tmp_path / "chroma"))
    store._embedding_model = vs._APIEmbedder(provider)
    store._embed_method = "api"
    store.add_documents([{"id": str(i), "content": str(i), "metadata": {"source": "synthetic"}}
                         for i in range(23)])
    result = store.search("17", top_k=1)
    assert result["found"] is True
    assert result["results"][0]["id"] == "17"
    assert provider.sizes == [10, 10, 3, 1]


def _sdk_embedder(monkeypatch, handler):
    import openai
    original = openai.OpenAI
    constructed = []
    def create(**kwargs):
        constructed.append(kwargs)
        return original(**kwargs, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(openai, "OpenAI", create)
    monkeypatch.setattr(vs, "_EMBEDDER_CACHE", {})
    monkeypatch.setenv("XIAOWO_EMBEDDING_MODE", "api")
    monkeypatch.setattr(vs, "EMBEDDING_CONFIG", {
        "api_key": "synthetic-key", "api_base": "https://synthetic.invalid/v1", "api_model": "text-embedding-v4"})
    return vs.shared_embedder()[0], constructed


def test_openai_response_indices_restore_input_order(monkeypatch):
    def handler(request):
        texts = json.loads(request.content)["input"]
        return httpx.Response(200, json={"data": [
            {"index": i, "embedding": [float(texts[i]), 1.0], "object": "embedding"}
            for i in reversed(range(len(texts)))], "model": "text-embedding-v4", "object": "list"})
    embedder, options = _sdk_embedder(monkeypatch, handler)
    assert embedder.encode(["1", "2", "3"])[:, 0].tolist() == [1.0, 2.0, 3.0]
    assert 0 < options[0]["timeout"] <= 30
    assert options[0]["max_retries"] <= 1


@pytest.mark.parametrize("indices", [[0, 0], [0, 2]])
def test_duplicate_or_missing_provider_indices_are_rejected(monkeypatch, indices):
    def handler(request):
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [1, 2]}
                                                  for i in indices], "model": "text-embedding-v4"})
    embedder, _ = _sdk_embedder(monkeypatch, handler)
    with pytest.raises(ValueError):
        embedder.encode(["a", "b"])


def test_provider_400_is_not_retried_or_logged_with_response_body(monkeypatch, caplog):
    attempts = []
    def handler(request):
        attempts.append(1)
        return httpx.Response(400, json={"error": {"message": "synthetic-secret-text", "code": "invalid_parameter"}})
    embedder, _ = _sdk_embedder(monkeypatch, handler)
    with pytest.raises(RuntimeError) as caught:
        embedder.encode(["synthetic-secret-text"])
    assert attempts == [1]
    assert "synthetic-secret-text" not in str(caught.value) + caplog.text
    assert "400" in str(caught.value)
    assert getattr(caught.value, "status_code", None) == 400
    assert "status=400" in caplog.text


@pytest.mark.parametrize("recovers", [True, False])
def test_transient_provider_failure_has_at_most_one_retry(monkeypatch, recovers):
    attempts = []
    def handler(request):
        attempts.append(1)
        if len(attempts) == 2 and recovers:
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 2]}]})
        return httpx.Response(429, json={"error": {"message": "synthetic quota"}},
                              headers={"retry-after-ms": "1"})
    embedder, _ = _sdk_embedder(monkeypatch, handler)
    if recovers:
        assert embedder.encode(["a"]).tolist() == [[1.0, 2.0]]
    else:
        with pytest.raises(RuntimeError):
            embedder.encode(["a"])
    assert len(attempts) == 2


def test_keyword_embedder_is_reported_as_fallback_without_embedding_claim(monkeypatch):
    monkeypatch.setattr(ic, "INTENTS", {"查成绩": ["成绩"], "闲聊": ["你好"]})
    result = ic.IntentClassifier(vs._KeywordEmbedder()).classify("成绩")
    assert result["method"] == "keyword"


def test_classifier_never_publishes_malformed_examples_and_can_retry(monkeypatch):
    monkeypatch.setattr(ic, "INTENTS", {"查成绩": ["合成成绩", "合成分数"], "闲聊": ["合成你好"]})
    class Embedder:
        failed = False
        def encode(self, texts):
            if len(texts) > 1 and not self.failed:
                self.failed = True
                return np.array([[float("nan"), 1]] * len(texts))
            return np.array([[1.0, 2.0]] * len(texts))
    classifier = ic.IntentClassifier(Embedder())
    assert classifier.diagnostics() == {"initialized": False, "example_count": 0,
        "dimensions": None, "last_failure_type": None, "last_failure_status": None}
    first = classifier.classify("合成成绩")
    assert first["method"].startswith("keyword")
    assert classifier._example_vectors is None
    assert classifier.diagnostics()["last_failure_type"] == "ValueError"
    assert classifier.classify("合成成绩")["method"] == "embedding"
    assert classifier.diagnostics() == {"initialized": True, "example_count": 3,
        "dimensions": 2, "last_failure_type": "ValueError", "last_failure_status": None}


def test_diagnostics_do_not_trigger_default_classifier_initialization(monkeypatch):
    monkeypatch.setattr(ic, "_default_classifier", None)
    assert ic.classifier_diagnostics()["initialized"] is False
    assert ic._default_classifier is None


def test_concurrent_classifier_initialization_publishes_one_normalized_matrix(monkeypatch):
    monkeypatch.setattr(ic, "INTENTS", {"查成绩": ["甲", "乙"], "闲聊": ["丙"]})
    calls = []
    class Embedder:
        def encode(self, texts):
            calls.append(1)
            time.sleep(0.05)
            return np.array([[3.0, 4.0]] * len(texts))
    classifier = ic.IntentClassifier(Embedder())
    barrier = threading.Barrier(6)
    def load(_):
        barrier.wait()
        return classifier._cached_example_vectors()
    with ThreadPoolExecutor(max_workers=6) as pool:
        vectors = list(pool.map(load, range(6)))
    assert len(calls) == 1
    for vector in vectors:
        np.testing.assert_allclose(vector, [[0.6, 0.8]] * 3)


def test_keyword_fallback_out_of_scope_does_not_claim_embedding(monkeypatch):
    monkeypatch.setattr(ic, "INTENTS", {"查成绩": ["成绩"], "闲聊": ["你好"]})
    class Broken:
        def encode(self, texts):
            raise RuntimeError("synthetic failure")
    assert ic.IntentClassifier(Broken()).classify("astronomy")["method"] == "keyword+out_of_scope"


def test_shared_embedder_initialization_runs_once_under_concurrency(monkeypatch):
    from chromadb.utils import embedding_functions
    import openai
    calls = []
    def create(**kwargs):
        calls.append(1)
        time.sleep(0.05)
        return SimpleNamespace()
    monkeypatch.setattr(embedding_functions, "OpenAIEmbeddingFunction", create)
    monkeypatch.setattr(openai, "OpenAI", create)
    monkeypatch.setattr(vs, "_EMBEDDER_CACHE", {})
    monkeypatch.setenv("XIAOWO_EMBEDDING_MODE", "api")
    barrier = threading.Barrier(6)
    def load(_):
        barrier.wait()
        return vs.shared_embedder()[0]
    with ThreadPoolExecutor(max_workers=6) as pool:
        models = list(pool.map(load, range(6)))
    assert len(calls) == 1
    assert all(model is models[0] for model in models)
