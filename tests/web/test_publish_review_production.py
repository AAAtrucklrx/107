import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings

from campus_kb.store import open_db
from scripts.publish_review_production import main
from tests.web.helpers import make_settings
from xiaowo_web.api.routers.system import _approved_index_ok
from xiaowo_web.auth.models import Principal
from xiaowo_web.knowledge.approved import ApprovedKnowledgeRetriever
from xiaowo_web.review import ReviewStore
from xiaowo_web.worker.pre_review import PreReviewVerdict
from xiaowo_web.review.publisher import Bm25GenerationWriter, ChromaGenerationWriter, PublicationWorker

TEXT = ("档案借阅申请由图书馆办理。申请人先在校园服务系统填写借阅用途，"
        "再携带学生证和申请回执前往馆内服务台。材料核实后，服务台登记归还日期。")


def _draft(store, key, *, title=None, text=None, category="policy", namespace="demo",
           suffix=None, approve=True, extra_chunks=(), rejected_chunk=None, content_type="text/html"):
    body = text if text is not None else f"{TEXT} 来源编号 {key}。"
    url = "https://lib.ustc.edu.cn/" + (suffix or key)
    chunks = [body, *extra_chunks] + ([rejected_chunk] if rejected_chunk else [])
    job_id = store.enqueue_candidate(namespace, {
        "normalized_url": url, "title": title or key, "evidence_span_hash": key,
        "snapshot_text": "\n\n".join(chunks), "content_type": content_type,
    })["job_id"]
    job = store.claim_job("review-fixture")
    assert job.job_id == job_id
    item = store.create_draft(job, title=title or key, category=category, scope="campus",
                              chunks=chunks, model_text="\n\n".join(chunks), actor_key="fixture")
    if approve:
        for chunk in store.get_item(namespace, item)["chunks"]:
            approved = chunk["content_text"] != rejected_chunk
            store.set_chunk_approval(namespace, item, chunk["chunk_id"], approved, "reviewer", key,
                                     approval_status="approved" if approved else "rejected")
        store.approve_item(namespace, item, category=category, ttl_days=1, actor_key="reviewer",
                           request_id=key)
    return item


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    class Embedding:
        def encode(self, texts):
            return [[float(len(t)), 1.0, 0.25] for t in texts]

    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (Embedding(), "fixture"))
    settings = make_settings(tmp_path / "source")
    store = ReviewStore(settings)
    store.initialize()
    campus = tmp_path / "campus.sqlite"
    with closing(open_db(campus)) as conn, conn:
        conn.execute("""INSERT INTO scholars(name_zh,source_url,source_id,source_tier,fetched_at,
                            content_hash) VALUES ('龚伟','https://cs.ustc.edu.cn/person','faculty',1,'now','a')""")
        conn.execute("""INSERT INTO campus_notices(entity_key,title,source_url,source_id,source_tier,
                            fetched_at,content_hash) VALUES ('b','材料归档办法','https://lib.ustc.edu.cn/known',
                            'library',1,'now','b')""")
    return settings, store, campus


def _invoke(source_settings, target_settings, campus, *flags):
    return main(["--source-db", str(source_settings.review_db_path), "--target-db",
                 str(target_settings.review_db_path), "--campus-db", str(campus),
                 "--evidence-dir", str(target_settings.web_evidence_dir), "--chroma-dir",
                 str(target_settings.published_chroma_dir), "--bm25-dir",
                 str(target_settings.published_bm25_dir), *flags])


def _request(store, settings):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(review_store=store, settings=settings)))


def test_preview_then_publish_filters_and_reuses_generation(fixture, tmp_path, capsys):
    src, source, campus = fixture
    qualifier = "借阅仅限本人办理。"
    item = _draft(source, "eligible", title="档案借阅办法", extra_chunks=[qualifier],
                  rejected_chunk="没有通过审核的分块")
    _draft(source, "title-snippet", title="档案（仅搜索摘要 120 字）")
    _draft(source, "snippet", content_type="text/search-snippet")
    _draft(source, "short", text="跳转首页")
    misclassified = _draft(source, "volatile", title="校园服务时段调整", category="stable_general")
    source.record_pre_review("demo", misclassified,
                             detail=PreReviewVerdict("volatile", "clean", "unique", "on_topic").as_detail(
                                 level="official_primary", category="stable_general"),
                             request_id="volatile-verdict")
    _draft(source, "old-notice", category="announcement")
    _draft(source, "expired")
    _draft(source, "prof", title="龚 伟")
    _draft(source, "known", title="档案借阅通知单")
    _draft(source, "copy", title="材料归档办法")
    _draft(source, "draft", approve=False)
    assert PublicationWorker(source, src).run_once() == "active"
    with sqlite3.connect(src.review_db_path) as conn:
        conn.execute("""UPDATE review_chunks SET expires_at=? WHERE item_id IN
                        (SELECT item_id FROM review_items WHERE title='expired')""", (time.time()-1,))
    dst = make_settings(tmp_path / "target")
    assert _invoke(src, dst, campus, "--dry-run") == 0
    preview = json.loads(capsys.readouterr().out)
    assert [row["item_id"] for row in preview["selected"]] == [item]
    assert preview["skipped"] == {
        "snippet_or_low_quality": 2, "short_or_navigation_only": 1, "covered_by_campus_kb": 3,
        "time_sensitive_category": 1, "no_unexpired_approved_chunks": 1, "pre_review_ineligible": 1,
    }
    assert not Path(dst.review_db_path).parent.exists()
    target = ReviewStore(dst)
    target.initialize()
    assert not _approved_index_ok(_request(target, dst))
    assert _invoke(src, dst, campus, "--commit") == 0
    generation = json.loads(capsys.readouterr().out)["generation_id"]
    assert generation and _approved_index_ok(_request(target, dst))
    retriever = ApprovedKnowledgeRetriever(target, dst)
    assert retriever.validate_generation("production", generation)
    result = retriever.search("档案借阅", Principal("", "anonymous", {}, False, "test"))
    assert result["found"] and result["results"][0]["title"] == "档案借阅办法"
    src_expiry = next(c["expires_at"] for c in source.get_item("demo", item)["chunks"] if c["approved"])
    assert result["results"][0]["expires_at"] == src_expiry
    client = chromadb.PersistentClient(path=str(dst.published_chroma_dir),
                                       settings=ChromaSettings(anonymized_telemetry=False))
    coll = client.get_collection(ChromaGenerationWriter.collection_name("production", generation))
    assert coll.count() == 2
    assert set(coll.query(query_embeddings=[[1.0, 1.0, 0.25]], n_results=2)["documents"][0]) == {
        f"{TEXT} 来源编号 eligible。", qualifier,
    }
    assert _invoke(src, dst, campus, "--commit") == 0
    rerun = json.loads(capsys.readouterr().out)
    assert rerun["selected"] == [] and rerun["generation_id"] == generation
    with sqlite3.connect(dst.review_db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM publish_generations").fetchone()[0] == 1
    assert not source.get_active_generation("production")


def test_recovers_failed_build_without_processing_demo_or_existing_production(fixture, monkeypatch, capsys):
    settings, store, campus = fixture
    _draft(store, "keep", title="借阅细则")
    _draft(store, "manual", title="已有生产审核草稿")
    assert PublicationWorker(store, settings).run_once() == "active"
    manual = _draft(store, "other", namespace="production", suffix="manual", approve=False)
    _draft(store, "demo-job")
    demo_gen = store.get_active_generation("demo")["generation_id"]
    with monkeypatch.context() as patch:
        def fail(*_args, **_kwargs):
            raise OSError("fixture write failure")
        patch.setattr(Bm25GenerationWriter, "write", fail)
        with pytest.raises(RuntimeError, match="retry"):
            _invoke(settings, settings, campus, "--commit")
    assert not _approved_index_ok(_request(store, settings))
    assert _invoke(settings, settings, campus, "--commit") == 0
    result = json.loads(capsys.readouterr().out)
    assert len(result["resume"]) == 1 and result["selected"] == []
    assert result["generation_id"] and store.item_status("production", manual) == "draft"
    assert store.get_active_generation("demo")["generation_id"] == demo_gen
    assert _approved_index_ok(_request(store, settings))
