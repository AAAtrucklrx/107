"""语义缓存：命中/写入/命名空间隔离/TTL/哈希定向失效 + runner 接入。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import sqlite3

import pytest

from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.models import QaRunRequest
from xiaowo_web.knowledge.semantic_cache import SemanticCache


def _fake_embedder(dim: int = 8):
    """确定性伪 embedder：按关键词映射到固定方向，便于构造相似/无关向量。"""

    def embed(text: str) -> list[float]:
        vec = [0.0] * dim
        for keyword, idx in {
            "学生证": 0, "补办": 1, "证件": 0,
            "选课": 2, "退课": 3,
            "校车": 4, "班车": 4,
        }.items():
            if keyword in text:
                vec[idx] = 1.0
        if not any(v > 0 for v in vec):
            vec[dim - 1] = 1.0  # 无关文本落到独立方向
        return vec

    return embed


def _digest(content: str) -> str:
    return hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def test_store_and_semantic_hit(tmp_path) -> None:
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder(), threshold=0.5)
    assert cache.store("学生证丢了怎么补办", "补办流程：……", "production",
                       source_hashes=[_digest("chunk-a")]) is True
    hit = cache.lookup("学生证怎么补办？", "production")
    assert hit is not None
    assert "补办流程" in hit["answer"]
    assert hit["score"] >= 0.5


def test_unrelated_query_misses(tmp_path) -> None:
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder(), threshold=0.5)
    cache.store("学生证丢了怎么补办", "补办流程：……", "production")
    assert cache.lookup("校车班车路线有哪些", "production") is None


def test_namespace_isolation(tmp_path) -> None:
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder(), threshold=0.5)
    cache.store("学生证补办", "production 答案", "production")
    cache.store("学生证补办", "demo 答案", "demo")
    assert "production 答案" in cache.lookup("学生证补办", "production")["answer"]
    assert "demo 答案" in cache.lookup("学生证补办", "demo")["answer"]


def test_ttl_expiry(tmp_path) -> None:
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder(), threshold=0.5, ttl_seconds=100)
    cache.store("学生证补办", "旧答案", "production", now=1000.0)
    assert cache.lookup("学生证补办", "production", now=1050.0) is not None
    assert cache.lookup("学生证补办", "production", now=2000.0) is None  # 过期


def test_invalidate_missing_is_targeted(tmp_path) -> None:
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder(), threshold=0.5)
    h_a, h_b = _digest("chunk-a"), _digest("chunk-b")
    cache.store("学生证补办", "答案A（依据 chunk-a）", "production", source_hashes=[h_a])
    cache.store("选课时间安排", "答案B（依据 chunk-b）", "production", source_hashes=[h_b])

    # 新发布只包含 chunk-b：答案A 依据缺失 → 失效；答案B 保留
    removed = cache.invalidate_missing({h_b}, namespace="production")
    assert removed == 1
    assert cache.lookup("选课时间安排", "production") is not None
    assert cache.lookup("学生证补办", "production") is None


def test_invalidate_ignores_entries_without_hashes(tmp_path) -> None:
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder(), threshold=0.5)
    cache.store("学生证补办", "无来源答案", "production")  # source_hashes 为空 → 不参与失效
    assert cache.invalidate_missing({"unrelated-hash"}, namespace="production") == 0
    assert cache.lookup("学生证补办", "production") is not None


def test_runner_writes_and_hits_cache(tmp_path) -> None:
    """集成：QA 成功回答写入缓存，同义追问命中缓存直接返回。"""
    from xiaowo_web.chat.runner import LegacyQaRunner
    from xiaowo_web.knowledge.semantic_cache import SemanticCache

    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder(), threshold=0.6)
    calls = {"n": 0}

    def fake_run_qa(question, **kwargs):
        calls["n"] += 1
        return {
            "answer": "学生证补办流程：先到教务处网站填写申请，再到现场办理。",
            "intent": "知识问答",
            "candidates": [{"content": "学生证补办：教务处网站申请 → 现场办理", "source": "教务处"}],
            "candidates_found": True,
            "tool_results": [
                {"tool": "search_faq", "status": "done",
                 "result": {"found": True, "results": [{"content": "学生证补办流程", "source": "教务处"}]}},
            ],
        }

    request = QaRunRequest(
        run_id="r1", question="学生证丢了怎么补办", requested_mode="auto", effective_mode="auto",
        principal=Principal("", "anonymous", {}, False, "s1"), conversation_id=None,
    )
    runner = LegacyQaRunner(
        run_qa_func=fake_run_qa, approved_retriever=None, semantic_cache=cache,
    )
    first = asyncio.run(runner.run(request))
    assert calls["n"] == 1
    assert "补办" in first.markdown
    second = asyncio.run(runner.run(request))
    assert calls["n"] == 1  # 未再跑全链路
    assert "补办" in second.markdown
    assert second.terminal_reason == "cache_hit"


def test_runner_skips_cache_for_personal_tools(tmp_path) -> None:
    """个人数据工具参与的回答不写缓存——下一问不会被污染。"""
    from xiaowo_web.chat.runner import LegacyQaRunner
    from xiaowo_web.knowledge.semantic_cache import SemanticCache

    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder(), threshold=0.6)

    def fake_run_qa(question, **kwargs):
        return {
            "answer": "你本学期的课表如下……",
            "intent": "课表查询",
            "candidates": [{"content": "个人课表内容", "source": "教务"}],
            "candidates_found": True,
            "tool_results": [
                {"tool": "query_schedule", "status": "done",
                 "result": {"found": True, "courses": [{"course_name": "数学分析"}]}},
            ],
        }

    request = QaRunRequest(
        run_id="r2", question="我的课表", requested_mode="auto", effective_mode="auto",
        principal=Principal("", "anonymous", {}, False, "s2"), conversation_id=None,
    )
    runner = LegacyQaRunner(
        run_qa_func=fake_run_qa, approved_retriever=None, semantic_cache=cache,
    )
    result = asyncio.run(runner.run(request))
    assert "课表" in result.markdown
    assert cache.stats()["entries"] == 0  # 个人化回答未入缓存


def calls_personal(result) -> bool:
    return "课表" in result.markdown


def test_cache_round_trips_sources_for_verifiability(tmp_path) -> None:
    """P1-3 回归：缓存必须存/还原**原始来源**。

    否则缓存命中的回答只剩一条「语义缓存回答」占位来源：用户无从核对（与"可核验"
    定位相悖），反馈分诊也因为拿不到 URL 而永远无法自动转动作。
    """
    from xiaowo_web.knowledge.semantic_cache import SemanticCache

    cache = SemanticCache(tmp_path / "sc.db", embedder=lambda _text: [1.0, 0.0])
    sources = [
        {"source_id": "s1", "title": "教务处公告",
         "display_url": "https://www.teach.ustc.edu.cn/a", "level": "official_primary"},
        {"source_id": "s2", "title": "图书馆通知",
         "display_url": "https://lib.ustc.edu.cn/b", "level": "official_primary"},
    ]
    assert cache.store("图书馆开放时间", "每天 8:00-22:00。", "demo", sources=sources) is True

    hit = cache.lookup("图书馆开放时间", "demo")
    assert hit is not None
    assert hit["sources"] == sources, "命中时要把原始来源原样还回来"


@pytest.fixture
def release_paths(tmp_path, monkeypatch):
    import config
    from campus_kb import retrieval

    monkeypatch.setattr(retrieval, "ROOT", tmp_path)
    monkeypatch.setattr(config, "CHROMA_PERSIST_DIR", tmp_path / "faq")
    review = tmp_path / "custom review.db"
    monkeypatch.setenv("XIAOWO_REVIEW_DB_PATH", str(review))
    current = tmp_path / "data" / "campus_kb_current"
    return current, tmp_path / "faq" / "chroma.sqlite3", review


def test_release_switch_invalidates_hashless_answers_and_rejects_late_writer(tmp_path, release_paths):
    current, _, _ = release_paths
    releases = current.parent / "campus_kb_releases"
    for name in ("edition_a", "edition_b"):
        (releases / name).mkdir(parents=True)
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder())
    assert cache.store("图书馆校区", "尚未发布的答案", "demo")
    current.symlink_to("campus_kb_releases/edition_a")
    assert cache.lookup("图书馆校区", "demo") is None
    sources = [{"tool": "query_faculty_and_org", "kb_release_id": "edition_a"}]
    assert cache.store("学院地址", "旧校区", "demo", sources=sources)
    assert cache.lookup("学院地址", "demo")["answer"] == "旧校区"
    next_pointer = current.with_suffix(".next")
    next_pointer.symlink_to("campus_kb_releases/edition_b")
    next_pointer.replace(current)
    assert cache.lookup("学院地址", "demo") is None
    assert not cache.store("学院地址", "旧请求迟到的答案", "demo", sources=sources)
    assert cache.store("学院地址", "新校区", "demo")
    assert cache.lookup("学院地址", "demo")["answer"] == "新校区"
    with sqlite3.connect(cache.db_path) as conn:
        assert conn.execute("SELECT kb_release_id FROM semantic_cache ORDER BY id").fetchall() == [
            ("",), ("edition_a",), ("edition_b",),
        ]


def test_faq_rebuild_invalidates_cache_with_campus_and_review_active(tmp_path, release_paths):
    from xiaowo_web.knowledge.semantic_cache import current_kb_release_id

    current, faq, review = release_paths
    edition = current.parent / "edition_a"
    edition.mkdir(parents=True)
    current.symlink_to(edition)
    with sqlite3.connect(review) as conn:
        conn.execute("CREATE TABLE active_index_state(namespace TEXT PRIMARY KEY, generation_id TEXT)")
        conn.execute("INSERT INTO active_index_state VALUES ('production', 'first')")
    faq.parent.mkdir()
    faq.write_bytes(b"first")
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder())
    sources = [{"tool": "query_faculty_and_org", "kb_release_id": "edition_a"}]
    release = current_kb_release_id()
    assert cache.store("学院地址", "第一版", "production", sources=sources, kb_release_id=release)
    assert cache.lookup("学院地址", "production")["answer"] == "第一版"

    # Even an atomic replacement with the same size and timestamp is a new FAQ index.
    replacement = faq.with_suffix(".new")
    replacement.write_bytes(b"other")
    os.utime(replacement, ns=(faq.stat().st_atime_ns, faq.stat().st_mtime_ns))
    replacement.replace(faq)
    assert cache.lookup("学院地址", "production") is None
    assert not cache.store("学院地址", "迟到的旧答案", "production", kb_release_id=release)
    assert cache.store("学院地址", "新地址", "production", sources=sources)
    assert cache.lookup("学院地址", "production")["answer"] == "新地址"
    faq.write_bytes(b"expanded index")
    assert cache.lookup("学院地址", "production") is None


@pytest.mark.parametrize("error", [PermissionError, NotADirectoryError])
def test_unavailable_faq_path_keeps_other_layers_usable(tmp_path, release_paths, monkeypatch, error):
    _, faq, review = release_paths
    stat = Path.stat

    def unavailable_faq(path, **kwargs):
        if path == faq:
            raise error()
        return stat(path, **kwargs)

    monkeypatch.setattr(Path, "stat", unavailable_faq)
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder())
    assert cache.store("学生证", "旧答案", "production")
    assert cache.lookup("学生证", "production")["answer"] == "旧答案"
    with sqlite3.connect(review) as conn:
        conn.execute("CREATE TABLE active_index_state(namespace TEXT PRIMARY KEY, generation_id TEXT)")
        conn.execute("INSERT INTO active_index_state VALUES ('production', 'first')")
    assert cache.lookup("学生证", "production") is None


def test_only_activated_production_generation_invalidates_cache(tmp_path, release_paths):
    from xiaowo_web.knowledge.semantic_cache import current_kb_release_id

    _, faq, review = release_paths
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder())
    assert cache.store("学生证", "基础答案", "production")
    assert not review.exists() and not faq.parent.exists()
    with sqlite3.connect(review) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE active_index_state(namespace TEXT PRIMARY KEY, generation_id TEXT)")
        conn.execute("INSERT INTO active_index_state VALUES ('demo', 'demo_1')")
        conn.commit()
        assert cache.lookup("学生证", "production")["answer"] == "基础答案"
        conn.execute("INSERT INTO active_index_state VALUES ('production', 'gen_1')")
        assert cache.lookup("学生证", "production")["answer"] == "基础答案"
        conn.commit()
        assert cache.lookup("学生证", "production") is None
        release = current_kb_release_id()
        assert cache.store("学生证", "已审核答案", "production", kb_release_id=release)
        conn.execute("UPDATE active_index_state SET generation_id = 'demo_2' WHERE namespace = 'demo'")
        conn.commit()
        assert cache.lookup("学生证", "production")["answer"] == "已审核答案"
        conn.execute("UPDATE active_index_state SET generation_id = 'gen_2' WHERE namespace = 'production'")
        conn.commit()
        assert cache.lookup("学生证", "production") is None
        assert not cache.store("学生证", "旧发布答案", "production", kb_release_id=release)


def test_migration_keeps_existing_rows_out_of_active_release(tmp_path, release_paths):
    current, _, _ = release_paths
    edition = current.parent / "campus_kb_releases" / "edition_a"
    edition.mkdir(parents=True)
    current.symlink_to(edition)
    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as conn:
        conn.executescript("""
            CREATE TABLE semantic_cache (
                id INTEGER PRIMARY KEY, created_at REAL, namespace TEXT, question TEXT, answer TEXT,
                embedding TEXT, source_hashes TEXT, hit_count INTEGER DEFAULT 0
            );
            INSERT INTO semantic_cache (created_at, namespace, question, answer, embedding, source_hashes)
            VALUES (10, 'demo', '学院地址', '旧校区', '[1.0]', '[]');
        """)
    cache = SemanticCache(db, embedder=lambda _: [1.0])
    assert cache.lookup("学院地址", "demo", now=11) is None
    assert cache.store("学院地址", "新校区", "demo", now=12, claim_status="generated")
    assert cache.lookup("学院地址", "demo", now=13)["claim_status"] == "generated"
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT answer, kb_release_id, claim_status FROM semantic_cache ORDER BY id").fetchall() == [
            ("旧校区", "", "confirmed"), ("新校区", "edition_a", "generated"),
        ]


def test_lookup_reuses_decoded_vectors_and_refreshes_replaced_rows(tmp_path, monkeypatch):
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder())
    assert cache.store("学生证", "补办须知", "demo", now=10)
    assert cache.store("校车", "班车线路", "demo", now=11)
    with sqlite3.connect(cache.db_path) as conn:
        vectors = {row[0] for row in conn.execute("SELECT embedding FROM semantic_cache")}
    loads = json.loads
    decoded = []

    def record_load(raw):
        if raw in vectors:
            decoded.append(raw)
        return loads(raw)

    monkeypatch.setattr(json, "loads", record_load)
    for _ in range(2):
        assert cache.lookup("学生证", "demo", now=12)["answer"] == "补办须知"
        assert cache.lookup("校车", "demo", now=12)["answer"] == "班车线路"
    assert len(decoded) == len(vectors) == 2

    with sqlite3.connect(cache.db_path) as conn:
        conn.execute("UPDATE semantic_cache SET created_at = 13, embedding = ? WHERE question = '校车'",
                     (json.dumps(_fake_embedder()("选课")),))
    assert cache.lookup("校车", "demo", now=14) is None
    assert cache.lookup("选课", "demo", now=14)["answer"] == "班车线路"


def test_only_default_embedder_reuses_shared_query_encoding(tmp_path, monkeypatch):
    from knowledge import vector_store

    default_calls, injected_calls = [], []

    def default_embed(text):
        default_calls.append(text)
        return [1.0]

    def injected_embed(text):
        injected_calls.append(text)
        return [1.0]

    monkeypatch.setattr(vector_store, "encode_query_cached", default_embed)
    for cache in (SemanticCache(tmp_path / "default.db"),
                  SemanticCache(tmp_path / "injected.db", embedder=injected_embed)):
        assert cache.store("校园机构", "机构介绍", "demo")
        assert cache.lookup("校园机构", "demo")["answer"] == "机构介绍"
    assert default_calls == ["校园机构"] * 2
    assert injected_calls == ["校园机构"] * 2


@pytest.mark.parametrize("column", ["structured", "sources", "limitations"])
@pytest.mark.parametrize("corrupt", ["[", "{}"])
def test_corrupt_cached_metadata_is_a_miss(tmp_path, column, corrupt):
    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder())
    assert cache.store("图书馆", "开放时间", "demo")
    with sqlite3.connect(cache.db_path) as conn:
        conn.execute(f"UPDATE semantic_cache SET {column} = ?", (corrupt,))
    assert cache.lookup("图书馆", "demo") is None
    assert cache.stats()["total_hits"] == 0


def test_injected_embedding_contract_errors_propagate(tmp_path):
    def invalid(_question):
        raise ValueError("invalid query encoder")

    cache = SemanticCache(tmp_path / "cache.db", embedder=invalid)
    with pytest.raises(ValueError, match="invalid query encoder"):
        cache.store("图书馆", "开放时间", "demo")
    with pytest.raises(ValueError, match="invalid query encoder"):
        cache.lookup("图书馆", "demo")


def test_versioned_cache_rejects_limitations_with_personal_identity(tmp_path):
    from xiaowo_web.chat.cache_policy import CACHE_POLICY_VERSION

    cache = SemanticCache(tmp_path / "cache.db", embedder=_fake_embedder())
    assert not cache.store("图书馆", "开放时间", "demo", policy_version=CACHE_POLICY_VERSION,
                           limitations=["查询来自合成学号 PB99999999"])
    assert cache.stats()["entries"] == 0

