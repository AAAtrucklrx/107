"""Refetch, generation rollback, and source-trust proposal governance."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
import sqlite3

import pytest
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from tests.web.helpers import ImmediateRunner, bootstrap, make_settings, mutation_headers
from tests.web.test_approved_retrieval import _approve_and_publish, _principal
from xiaowo_web.evidence.models import CrawledPage, ValidatedUrl
from xiaowo_web.knowledge.approved import ApprovedKnowledgeRetriever
from xiaowo_web.main import create_app
from xiaowo_web.review import ReviewStore
from xiaowo_web.review.publisher import ChromaGenerationWriter
from xiaowo_web.settings import PROJECT_ROOT
from xiaowo_web.worker import IngestionWorker, RefetchWorker


def _candidate(suffix: str, text: str) -> dict:
    return {
        "source_id": f"source-{suffix}",
        "normalized_url": f"https://new.ustc.edu.cn/column/{suffix}",
        "final_url": f"https://new.ustc.edu.cn/column/{suffix}",
        "title": f"公开资料 {suffix}",
        "institution": "科大域名来源（未审核栏目）",
        "level": "general",
        "fetched_at": "2026-08-27T00:00:00Z",
        "content_type": "text/html",
        "snapshot_text": text,
        "evidence_span_hash": f"span-{suffix}",
    }


def _draft(store: ReviewStore, suffix: str, text: str) -> str:
    store.enqueue_candidate("demo", _candidate(suffix, text))
    assert IngestionWorker(store, worker_id=f"cleaner-{suffix}").run_once() == "done"
    item = next(value for value in store.list_items("demo") if value["title"].endswith(suffix))
    return str(item["item_id"])


def test_refetch_restores_missing_snapshot(tmp_path) -> None:
    """refetch 内容未变但快照文件丢失时，必须**补写回去**（原来只标 unchanged → 永不愈合）。

    补写之所以安全：unchanged 分支已确认 sha256(重抓内容) == 原 snapshot_hash，
    所以写出的文件与原文件逐字节一致。
    """
    settings = make_settings(tmp_path)
    store = ReviewStore(settings)
    store.initialize()
    original = "公开通知正文，用于验证快照补写链路。"
    item_id = _draft(store, "restore", original)
    evidence_dir = store.data_dir          # 权威来源，别自己拼目录名
    with sqlite3.connect(settings.review_db_path) as conn:
        relative = conn.execute(
            "SELECT ws.content_path FROM review_items ri "
            "JOIN web_snapshots ws ON ws.snapshot_id = ri.snapshot_id WHERE ri.item_id = ?",
            (item_id,),
        ).fetchone()[0]
        conn.execute(
            "UPDATE web_snapshots SET content_path = '' WHERE snapshot_id = "
            "(SELECT snapshot_id FROM review_items WHERE item_id = ?)",
            (item_id,),
        )
    (evidence_dir / relative).unlink()          # 文件也没了 → 模拟"快照丢失"
    assert store.get_item("demo", item_id)["snapshot_available"] is False

    store.queue_refetch("demo", item_id, "tester", "req-restore")
    worker = RefetchWorker(
        store, _Crawler(original), url_guard=_AllowPublicGuard(),
        worker_id="refetch-restore",
    )
    assert asyncio.run(worker.run_once()) == "snapshot_restored"
    detail = store.get_item("demo", item_id)
    assert detail["snapshot_available"] is True
    assert detail["raw_snapshot"] == original


def test_refetch_does_not_fake_snapshot_on_hash_mismatch(tmp_path) -> None:
    """内容对不上原哈希时**绝不**补写冒充原文（宁可继续降级）。"""
    settings = make_settings(tmp_path)
    store = ReviewStore(settings)
    store.initialize()
    item_id = _draft(store, "mismatch", "原始正文。")
    with sqlite3.connect(settings.review_db_path) as conn:
        conn.execute(
            "UPDATE web_snapshots SET content_path = '' WHERE snapshot_id = "
            "(SELECT snapshot_id FROM review_items WHERE item_id = ?)",
            (item_id,),
        )
    assert store.restore_snapshot_if_missing("demo", item_id, "完全不同的内容") is False
    assert store.get_item("demo", item_id)["snapshot_available"] is False


def test_web_snapshots_drops_dead_removed_at_column(tmp_path) -> None:
    """removed_at 是死列（无人读写、无过滤）→ 迁移要把它删掉。"""
    settings = make_settings(tmp_path)
    store = ReviewStore(settings)
    store.initialize()

    def columns() -> set[str]:
        with sqlite3.connect(settings.review_db_path) as conn:
            return {str(row[1]) for row in conn.execute("PRAGMA table_info(web_snapshots)")}

    assert "removed_at" not in columns(), "新库就不该有这一列"
    with sqlite3.connect(settings.review_db_path) as conn:   # 模拟老库
        conn.execute("ALTER TABLE web_snapshots ADD COLUMN removed_at REAL")
    assert "removed_at" in columns()
    ReviewStore(settings).initialize()                        # 再跑一次迁移
    assert "removed_at" not in columns()


def test_read_snapshot_rejects_blank_and_directory(tmp_path) -> None:
    """空路径/非文件必须抛 FileNotFoundError，不能是 IsADirectoryError。

    空路径会被解析成 data_dir **目录本身**——这正是管理页 500 的根因。
    """
    store = ReviewStore(make_settings(tmp_path))
    store.initialize()
    for bad in ("", "   ", ".", "raw"):
        with pytest.raises(FileNotFoundError):
            store.read_snapshot(bad)
    with pytest.raises(ValueError):
        store.read_snapshot("../../etc/passwd")


def test_get_item_survives_missing_snapshot(tmp_path) -> None:
    """历史快照（content_path 为空）不能让管理页 500，要降级并如实标记。"""
    settings = make_settings(tmp_path)
    store = ReviewStore(settings)
    store.initialize()
    legacy = _draft(store, "legacy", "公开通知正文，用于复现历史快照缺失。")
    with sqlite3.connect(settings.review_db_path) as conn:
        conn.execute(
            "UPDATE web_snapshots SET content_path = '' WHERE snapshot_id = "
            "(SELECT snapshot_id FROM review_items WHERE item_id = ?)",
            (legacy,),
        )
    detail = store.get_item("demo", legacy)
    assert detail is not None
    assert detail["raw_snapshot"] == ""
    assert detail["snapshot_available"] is False
    # 其余治理字段必须照常返回（不能因为快照缺失整条不可用）
    assert detail["versions"] and detail["chunks"]
    assert detail["normalized_url"].startswith("https://")
    # 正常条目仍是可用态
    fresh = _draft(store, "fresh", "正常正文。")
    assert store.get_item("demo", fresh)["snapshot_available"] is True


def _login(client: TestClient) -> str:
    csrf, _ = bootstrap(client)
    login = client.post("/api/v1/auth/demo", headers=mutation_headers(csrf))
    assert login.status_code == 200
    return str(login.json()["csrf_token"])


class _AllowPublicGuard:
    def validate(self, value: str) -> ValidatedUrl:
        parts = urlsplit(value)
        return ValidatedUrl(
            normalized_url=value,
            scheme=parts.scheme,
            host=parts.hostname or "",
            port=parts.port or 443,
            path=parts.path or "/",
            approved_ips=("202.38.64.1",),
            ustc_domain=True,
        )


class _Crawler:
    def __init__(self, markdown: str) -> None:
        self.markdown = markdown

    async def health(self) -> bool:
        return True

    async def crawl(self, url: str) -> CrawledPage:
        return CrawledPage(
            requested_url=url,
            final_url=url,
            title="重新抓取的公开资料",
            markdown=self.markdown,
            status_code=200,
            content_type="text/html",
            fetched_at=datetime.now(UTC).isoformat(),
            published_at=None,
            content_hash=hashlib.sha256(self.markdown.encode("utf-8")).hexdigest(),
            robots_allowed=True,
            peer_ip_verified=True,
        )


def test_refetch_api_is_idempotent_and_worker_only_queues_changed_content(tmp_path) -> None:
    original = "原始公开通知正文足够长，用于验证复抓不会覆盖不可变快照。"
    changed = "更新后的公开通知正文足够长，变化后只能重新进入人工审核队列。"
    settings = make_settings(tmp_path, mode="demo", admin_ids="PB25111691")
    store = ReviewStore(settings)
    store.initialize()
    item_id = _draft(store, "refetch", original)
    app = create_app(settings, runner=ImmediateRunner(), review_store=store)
    with TestClient(app) as client:
        csrf = _login(client)
        first = client.post(
            f"/api/v1/admin/review-items/{item_id}/refetch",
            headers=mutation_headers(csrf),
        )
        second = client.post(
            f"/api/v1/admin/review-items/{item_id}/refetch",
            headers=mutation_headers(csrf),
        )
        assert first.status_code == second.status_code == 202
        assert first.json()["job_id"] == second.json()["job_id"]
        assert first.json()["created"] is True
        assert second.json()["created"] is False

        worker = RefetchWorker(
            store,
            _Crawler(changed),
            url_guard=_AllowPublicGuard(),
            worker_id="refetch-changed",
        )
        assert asyncio.run(worker.run_once()) == "ingestion_queued"
        assert store.get_item("demo", item_id)["raw_snapshot"] == original

        queued_again = client.post(
            f"/api/v1/admin/review-items/{item_id}/refetch",
            headers=mutation_headers(csrf),
        )
        assert queued_again.status_code == 202
        unchanged_worker = RefetchWorker(
            store,
            _Crawler(original),
            url_guard=_AllowPublicGuard(),
            worker_id="refetch-unchanged",
        )
        assert asyncio.run(unchanged_worker.run_once()) == "unchanged"

    with sqlite3.connect(settings.review_db_path) as conn:
        outcomes = [
            row[0]
            for row in conn.execute("SELECT outcome FROM refetch_jobs ORDER BY created_at, job_id")
        ]
        queued_ingestion = conn.execute(
            "SELECT COUNT(*) FROM ingestion_jobs WHERE status = 'queued'"
        ).fetchone()[0]
    assert sorted(outcomes) == ["ingestion_queued", "unchanged"]
    assert queued_ingestion == 1


def test_verified_previous_generation_can_be_rolled_back_through_api(tmp_path) -> None:
    settings = make_settings(tmp_path, mode="demo", admin_ids="PB25111691")
    store = ReviewStore(settings)
    store.initialize()
    first_item = _approve_and_publish(
        store,
        settings,
        namespace="demo",
        suffix="rollback-first",
        text="第一版公开知识说明图书馆服务时间，以本条审核资料为准。",
        real_vector=True,
    )
    first_generation = store.get_active_generation("demo")["generation_id"]
    second_item = _approve_and_publish(
        store,
        settings,
        namespace="demo",
        suffix="rollback-second",
        text="第二版新增公开知识说明校园班车安排，以本条审核资料为准。",
        real_vector=True,
    )
    second_generation = store.get_active_generation("demo")["generation_id"]
    assert first_generation != second_generation

    app = create_app(settings, runner=ImmediateRunner(), review_store=store)
    with TestClient(app) as client:
        csrf = _login(client)
        state = client.get("/api/v1/admin/generations")
        assert state.status_code == 200
        assert state.json()["can_rollback"] is True
        assert state.json()["previous_generation_id"] == first_generation
        response = client.post(
            "/api/v1/admin/generations/rollback",
            headers=mutation_headers(csrf),
        )
        assert response.status_code == 200
        assert response.json()["generation_id"] == first_generation

    assert store.get_active_generation("demo")["generation_id"] == first_generation
    assert store.get_item("demo", first_item)["status"] == "active"
    assert store.get_item("demo", second_item)["status"] == "expired"
    retriever = ApprovedKnowledgeRetriever(store, settings)
    assert retriever.search("图书馆服务时间", _principal("demo"))["found"] is True
    assert retriever.search("校园班车安排", _principal("demo"))["found"] is False


def test_rollback_rejects_a_previous_generation_with_missing_chroma(tmp_path) -> None:
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    settings = make_settings(tmp_path, mode="demo", admin_ids="PB25111691")
    store = ReviewStore(settings)
    store.initialize()
    _approve_and_publish(
        store,
        settings,
        namespace="demo",
        suffix="rollback-corrupt-first",
        text="第一版公开资料用于验证损坏的向量 generation 不得被重新激活。",
        real_vector=True,
    )
    previous_generation = store.get_active_generation("demo")["generation_id"]
    _approve_and_publish(
        store,
        settings,
        namespace="demo",
        suffix="rollback-corrupt-second",
        text="第二版公开资料保持当前 active 指针，回滚失败时不得改变。",
        real_vector=True,
    )
    current_generation = store.get_active_generation("demo")["generation_id"]

    chroma = chromadb.PersistentClient(
        path=str(settings.published_chroma_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    chroma.delete_collection(
        ChromaGenerationWriter.collection_name("demo", previous_generation),
    )

    app = create_app(settings, runner=ImmediateRunner(), review_store=store)
    with TestClient(app) as client:
        csrf = _login(client)
        response = client.post(
            "/api/v1/admin/generations/rollback",
            headers=mutation_headers(csrf),
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "GENERATION_INTEGRITY_INVALID"
    assert store.get_active_generation("demo")["generation_id"] == current_generation


def test_source_trust_proposal_exports_diff_without_mutating_config(tmp_path) -> None:
    settings = make_settings(tmp_path, mode="demo", admin_ids="PB25111691")
    store = ReviewStore(settings)
    store.initialize()
    item_id = _draft(
        store,
        "proposal",
        "科大新栏目公开正文足够长，用于验证白名单建议只能导出而不能即时生效。",
    )
    config_path = PROJECT_ROOT / "config" / "source_trust.yaml"
    original = config_path.read_bytes()
    app = create_app(settings, runner=ImmediateRunner(), review_store=store)
    with TestClient(app) as client:
        csrf = _login(client)
        mismatched = client.post(
            f"/api/v1/admin/review-items/{item_id}/source-trust-proposals",
            json={
                "host": "other.ustc.edu.cn",
                "path_prefix": "/",
                "level": "official_primary",
                "institution": "测试机构",
                "effective_from": "2026-08-27",
                "rationale": "该建议仅用于验证来源绑定约束。",
            },
            headers=mutation_headers(csrf),
        )
        assert mismatched.status_code == 422
        assert mismatched.json()["error"]["code"] == "SOURCE_PROPOSAL_MISMATCH"

        created = client.post(
            f"/api/v1/admin/review-items/{item_id}/source-trust-proposals",
            json={
                "host": "new.ustc.edu.cn",
                "path_prefix": "/column",
                "level": "official_primary",
                "institution": "中国科学技术大学测试栏目",
                "effective_from": "2026-08-27",
                "rationale": "栏目归属需由人工核验后通过 Git 审查生效。",
            },
            headers=mutation_headers(csrf),
        )
        assert created.status_code == 201
        assert config_path.read_bytes() == original

        exported = client.post(
            "/api/v1/admin/source-trust-proposals/export",
            headers=mutation_headers(csrf),
        )
        assert exported.status_code == 200
        payload = exported.json()
        assert payload["namespace"] == "demo"
        assert "source-trust-demo" in payload["filename"]
        assert "+  host: new.ustc.edu.cn" in payload["diff"]
        assert "+  path_prefix: /column" in payload["diff"]
        assert config_path.read_bytes() == original

        empty = client.post(
            "/api/v1/admin/source-trust-proposals/export",
            headers=mutation_headers(csrf),
        )
        assert empty.status_code == 409
        assert empty.json()["error"]["code"] == "SOURCE_PROPOSAL_EMPTY"

@pytest.mark.parametrize("same_hash", [False, True])
def test_partial_refetch_cannot_replace_or_restore_snapshot(tmp_path, same_hash):
    settings = make_settings(tmp_path)
    store = ReviewStore(settings)
    store.initialize()
    original = "原始公开通知，完整快照。"
    item = _draft(store, "partial", original)
    with sqlite3.connect(settings.review_db_path) as db:
        db.execute("UPDATE web_snapshots SET content_path = ''")
    store.queue_refetch("demo", item, "tester", "partial")

    class PartialCrawler(_Crawler):
        async def crawl(self, url):
            return replace(await super().crawl(url), truncated=True)

    worker = RefetchWorker(store, PartialCrawler(original if same_hash else original[:5]),
                           url_guard=_AllowPublicGuard())
    assert asyncio.run(worker.run_once()) == "retry"
    assert not store.get_item("demo", item)["snapshot_available"]
    with sqlite3.connect(settings.review_db_path) as db:
        assert db.execute("SELECT count(*) FROM ingestion_jobs WHERE status='queued'").fetchone()[0] == 0
        assert db.execute("SELECT last_error_code FROM refetch_jobs").fetchone()[0] == "REFETCH_TRUNCATED"
