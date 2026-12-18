"""Shared answer caches must never preempt live tools or reuse private context."""
from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.cache_policy import CACHE_POLICY_VERSION
from xiaowo_web.chat.models import AnswerBundle, QaRunRequest
from xiaowo_web.chat.runner import LegacyQaRunner
from xiaowo_web.evidence.runner import EvidenceAwareRunner
from xiaowo_web.knowledge.semantic_cache import SemanticCache


QUESTION = "学生证遗失后补办流程是什么？"
SAFE_SOURCES = [{"level": "official_primary", "title": "学生证补办说明"}]


@pytest.mark.parametrize("first_module", ["xiaowo_web.evidence.clients", "xiaowo_web.evidence.privacy"])
def test_cache_identity_policy_supports_evidence_first_import_in_fresh_process(first_module):
    code = f"""
import importlib
importlib.import_module({first_module!r})
from xiaowo_web.chat.cache_policy import answer_allows_cache
assert not answer_allows_cache('合成学号PB99999999', [{{'level': 'official_primary'}}])
assert answer_allows_cache('合成公开流程说明', [{{'level': 'official_primary'}}])
"""
    result = subprocess.run([sys.executable, "-c", code],
                            cwd=Path(__file__).resolve().parents[2],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


class Cache:
    def __init__(self, payload=None):
        self.payload = payload
        self.lookups, self.writes = [], []

    def lookup(self, question, namespace):
        self.lookups.append((question, namespace))
        return self.payload

    def store(self, question, answer, namespace, **kwargs):
        self.writes.append((question, answer, namespace, kwargs))
        return True


def request(question=QUESTION, *, history=(), mode="local", student=None):
    return QaRunRequest(
        run_id="synthetic-cache-check", question=question, requested_mode=mode, effective_mode=mode,
        principal=Principal(student or "", "cas" if student else "anonymous", {}, False, "synthetic-session"),
        conversation_id=None, chat_history=list(history),
    )


def answer(*, tools=()):
    return {"answer": "合成的最新流程：提交补办申请。", "intent": "知识问答", "candidates_found": True,
            "candidates": [{"content": "合成的补办说明", "source": "教务处"}], "tool_results": list(tools)}


def hit(**overrides):
    # A cache hit now requires explicit provenance from the safe writer.
    return {"answer": "SYNTHETIC_OLD_ANSWER", "score": 1.0, "kind": "local", "sources": SAFE_SOURCES, "policy_version": CACHE_POLICY_VERSION,
            **overrides}


@pytest.fixture(autouse=True)
def no_external_prewarms(monkeypatch):
    monkeypatch.setattr("knowledge.reranker.prewarm", lambda: None)
    monkeypatch.setattr("knowledge.vector_store.prewarm_embedder", lambda: None)
    monkeypatch.setattr("xiaowo_web.evidence.runner._llm_judge_answered", lambda *_a: True)
    monkeypatch.setattr("xiaowo_web.evidence.runner._is_world_query", lambda *_a: False)


@pytest.mark.parametrize("question", [
    "三教有哪些空教室？", "明天下午可以去哪里自习？", "有什么活动可以报名？",
    "学校邮箱入口网址", "2025级计算机科学与技术通用培养方案", "我的培养方案",
    "查看课表", "查询考试安排", "选课会不会冲突？", "数学分析开课教师有哪些？",
    "今天学生证补办窗口开放吗？", "本学期选了几门课？",
])
@pytest.mark.parametrize("outer", [False, True])
def test_live_personal_and_explicit_tool_queries_bypass_lookup_and_write(question, outer):
    cache, calls = Cache(hit()), []
    def qa(_question, **_kwargs):
        calls.append(True)
        return answer()
    local = LegacyQaRunner(qa, semantic_cache=cache, defer_cache_write=outer)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache) if outer else local
    try:
        result = asyncio.run(runner.run(request(question)))
    finally:
        local.close()
    assert calls == [True]
    assert result.terminal_reason == "local_answer"
    assert cache.lookups == []
    assert cache.writes == []


def test_contextual_followup_does_not_reuse_another_users_shared_answer():
    cache, calls = Cache(hit()), []
    def qa(_question, **kwargs):
        calls.append(kwargs["student_id"])
        return answer()
    local = LegacyQaRunner(qa, semantic_cache=cache)
    try:
        for sid in ("SYNTHETIC_A", "SYNTHETIC_B"):
            asyncio.run(local.run(request("那应该怎么处理？", student=sid,
                                          history=[{"role": "user", "content": "合成的私人上下文"}])))
    finally:
        local.close()
    assert calls == ["SYNTHETIC_A", "SYNTHETIC_B"]
    assert cache.lookups == cache.writes == []


@pytest.mark.parametrize("outer", [False, True])
def test_public_faq_with_authenticated_prompt_context_never_uses_shared_cache(outer):
    cache = Cache()
    calls = []
    def qa(_question, **kwargs):
        calls.append(kwargs["student_id"])
        result = answer()
        result["answer"] = f"{kwargs['student_id']}，合成的补办建议。"
        return result
    local = LegacyQaRunner(qa, semantic_cache=cache, defer_cache_write=outer)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache) if outer else local
    try:
        for sid in ("SYNTHETIC_A", "SYNTHETIC_B"):
            asyncio.run(runner.run(request(student=sid)))
    finally:
        local.close()
    assert calls == ["SYNTHETIC_A", "SYNTHETIC_B"]
    assert cache.lookups == cache.writes == []


@pytest.mark.parametrize("question", [
    "学号为合成编号的学生证遗失了，补办流程是什么？",
    "姓名为合成姓名的学生证遗失了，补办流程是什么？",
    "手机号尚未更新，学生证补办流程是什么？",
    "身份证遗失时学生证补办流程是什么？",
    "家庭住址已变更，学生证补办流程是什么？",
    "邮箱地址已变更，学生证补办流程是什么？",
    "合成学生PB99999999需要补办学生证，流程是什么？",
    "合成学生sb99999999需要补办学生证，流程是什么？",
    "student@example.invalid需要补办学生证，流程是什么？",
    "13800000000需要补办学生证，流程是什么？",
])
@pytest.mark.parametrize("outer", [False, True])
def test_anonymous_identity_in_question_bypasses_shared_lookup_and_write(question, outer):
    cache, calls = Cache(hit()), []
    def qa(_question, **_kwargs):
        calls.append(True)
        return answer()
    local = LegacyQaRunner(qa, semantic_cache=cache, defer_cache_write=outer)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache) if outer else local
    try:
        result = asyncio.run(runner.run(request(question)))
    finally:
        local.close()
    assert calls == [True] and result.terminal_reason == "local_answer"
    assert cache.lookups == cache.writes == []


@pytest.mark.parametrize("identifier", [
    "PB99999999", "sb99999999", "student@example.invalid", "13800000000", "11010119000101000X",
])
@pytest.mark.parametrize("outer", [False, True])
def test_answer_echoing_identity_is_not_shared_even_with_public_sources(identifier, outer):
    cache = Cache()
    def qa(_question, **_kwargs):
        result = answer()
        # Scan the entire answer, not just the short refusal-message prefix.
        result["answer"] = "合成公开流程说明。" * 50 + identifier
        return result
    local = LegacyQaRunner(qa, semantic_cache=cache, defer_cache_write=outer)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache) if outer else local
    try:
        result = asyncio.run(runner.run(request()))
    finally:
        local.close()
    assert identifier in result.markdown, "This boundary controls sharing, not the caller's own answer."
    assert cache.writes == []


@pytest.mark.parametrize("payload", [
    hit(sources=[]),
    hit(sources=[{"level": "tool_result", "tool": "query_program"}]),
    hit(sources=[{"level": "tool_cache", "tool": "find_empty_room"}]),
    hit(sources=[{"level": "tool_result", "tool": "query_activities"}]),
    hit(structured=[{"type": "schedule", "data": [{"course": "SYNTHETIC_PRIVATE"}]}]),
    hit(answer="暂时无法连接学校教室查询服务。"),
    hit(question="我的个人课表", sources=SAFE_SOURCES),
    hit(sources=[{"level": "official_primary", "tags": 7}]),
    hit(policy_version=0), hit(policy_version=1), hit(policy_version=CACHE_POLICY_VERSION + 1), hit(policy_version=True),
    hit(question="合成学生PB99999999的学生证补办办法"),
    hit(question="姓名为合成姓名的学生证补办办法"),
    hit(answer="合成的补办建议，发送至student@example.invalid。"),
])
def test_unsafe_legacy_cache_entries_are_ignored_without_deleting_them(payload):
    cache, calls = Cache(payload), []
    def qa(_q, **_kwargs):
        calls.append(True)
        return answer()
    local = LegacyQaRunner(qa, semantic_cache=cache)
    try:
        result = asyncio.run(local.run(request()))
    finally:
        local.close()
    assert calls == [True]
    assert result.terminal_reason == "local_answer"
    assert cache.payload is payload


@pytest.mark.parametrize("tool", ["query_program", "check_course_conflict", "evaluate_selection_pressure",
                                  "collect_preferences", "query_activities", "find_empty_room", "render_link"])
@pytest.mark.parametrize("outer", [False, True])
def test_non_faq_tools_cannot_write_shared_answers_even_when_query_looks_public(tool, outer):
    cache = Cache()
    local = LegacyQaRunner(lambda *_a, **_k: answer(tools=[{
        "tool": tool, "status": "done", "result": {"source": "real", "synthetic_detail": "PRIVATE"},
    }]), semantic_cache=cache, defer_cache_write=outer)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache) if outer else local
    try:
        asyncio.run(runner.run(request()))
    finally:
        local.close()
    assert cache.writes == []


def test_failed_private_tool_cannot_hide_behind_confirmed_knowledge_sources():
    cache = Cache()
    local = LegacyQaRunner(lambda *_a, **_k: answer(tools=[{
        "tool": "query_program", "status": "error", "result": {"error": "synthetic failure"},
    }]), semantic_cache=cache, defer_cache_write=True)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache)
    try:
        asyncio.run(runner.run(request()))
    finally:
        local.close()
    assert cache.writes == []


@pytest.mark.parametrize("outer", [False, True])
def test_stable_standalone_faq_keeps_shared_cache(outer):
    cache = Cache()
    local = LegacyQaRunner(lambda *_a, **_k: answer(tools=[{
        "tool": "search_faq", "status": "done", "result": {"found": True, "results": [{"content": "合成说明"}]},
    }]), semantic_cache=cache, defer_cache_write=outer)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache) if outer else local
    try:
        result = asyncio.run(runner.run(request()))
        assert len(cache.writes) == 1
        assert cache.writes[0][3]["policy_version"] == CACHE_POLICY_VERSION
        cache.payload = hit(answer=result.markdown, sources=result.sources)
        again = asyncio.run(runner.run(request()))
    finally:
        local.close()
    assert again.terminal_reason == "cache_hit"
    assert len(cache.writes) == 1


def test_outer_web_answer_for_live_question_does_not_write_shared_cache():
    cache = Cache()
    class Web:
        async def answer(self, *_a, **_k):
            return AnswerBundle(markdown="合成活动查询", sources=SAFE_SOURCES,
                                claims=[{"status": "generated"}], terminal_reason="AI_GENERATED")
    runner = EvidenceAwareRunner(None, Web(), semantic_cache=cache)
    asyncio.run(runner.run(request("有什么活动可以报名？", mode="web")))
    assert cache.writes == []


@pytest.mark.parametrize('tool,public_fallback', [('query_program', False), ('find_empty_room', True)])
def test_outer_web_fallback_keeps_failed_tool_scope_and_no_cache_decision(monkeypatch, tool, public_fallback):
    cache = Cache()
    calls = []
    class Web:
        async def answer(self, *_a, **_k):
            calls.append(True)
            return AnswerBundle(markdown="合成的公开流程说明", sources=SAFE_SOURCES,
                                claims=[{"status": "generated"}], terminal_reason="AI_GENERATED")
    monkeypatch.setattr("xiaowo_web.evidence.runner._llm_judge_answered", lambda *_a: False)
    local = LegacyQaRunner(lambda *_a, **_k: answer(tools=[{
        "tool": tool, "status": "error", "result": {"error": "synthetic failure"},
    }]), semantic_cache=cache, defer_cache_write=True)
    runner = EvidenceAwareRunner(local, Web(), semantic_cache=cache)
    try:
        result = asyncio.run(runner.run(request(mode="auto")))
    finally:
        local.close()
    assert result.terminal_reason == ("AI_GENERATED" if public_fallback else "local_answer")
    assert calls == ([True] if public_fallback else [])
    assert cache.writes == []


@pytest.mark.parametrize("student", [None, "SYNTHETIC_B"])
def test_unversioned_old_context_answer_is_not_reused_by_a_new_user(tmp_path, student):
    """Legacy rows cannot prove whether the original request carried private history."""
    cache = SemanticCache(tmp_path / "synthetic-history.db", embedder=lambda _text: [1.0, 0.0])
    question = "那应该怎么处理？"
    # Model the old writer, which stored no context or policy provenance.
    assert cache.store(question, "SYNTHETIC_OLD_CONTEXT_ANSWER", "production", sources=SAFE_SOURCES)
    calls = []
    def qa(_question, **_kwargs):
        calls.append(True)
        return answer()
    runner = LegacyQaRunner(qa, semantic_cache=cache)
    try:
        result = asyncio.run(runner.run(request(question, student=student)))
    finally:
        runner.close()
    assert calls == [True]
    assert "SYNTHETIC_OLD_CONTEXT_ANSWER" not in result.markdown
    assert cache.stats()["entries"] == (1 if student else 2), "Keep the old row; only anonymous public answers can be shared."
    assert cache.lookup(question, "production")["policy_version"] == (0 if student else CACHE_POLICY_VERSION)


def test_only_policy_approved_runner_writes_are_versioned(tmp_path):
    cache = SemanticCache(tmp_path / "synthetic-version.db", embedder=lambda _text: [1.0, 0.0])
    assert cache.store(QUESTION, "SYNTHETIC_UNCHECKED", "production", sources=SAFE_SOURCES)
    assert cache.lookup(QUESTION, "production")["policy_version"] == 0
    runner = LegacyQaRunner(lambda *_a, **_k: answer(), semantic_cache=cache)
    try:
        asyncio.run(runner.run(request()))
    finally:
        runner.close()
    assert cache.lookup(QUESTION, "production")["policy_version"] == CACHE_POLICY_VERSION


def test_policy_version_keeps_publish_hash_invalidation_and_namespaces(tmp_path):
    cache = SemanticCache(tmp_path / "synthetic-invalidation.db", embedder=lambda _text: [1.0, 0.0])
    for namespace in ("production", "demo"):
        assert cache.store(QUESTION, "SYNTHETIC_PUBLIC", namespace, sources=SAFE_SOURCES,
                           source_hashes=["old-document-hash"], policy_version=CACHE_POLICY_VERSION)
    assert cache.invalidate_missing({"new-document-hash"}, namespace="production") == 1
    assert cache.lookup(QUESTION, "production") is None
    assert cache.lookup(QUESTION, "demo")["policy_version"] == CACHE_POLICY_VERSION


NOTICE_TOOL = "search_campus_notices"
NOTICE_SOURCE = {"level": "tool_result", "tool": NOTICE_TOOL, "scope": "public"}
NOTICE_CARD = {"source_tool": NOTICE_TOOL, "title": "办理通知", "columns": ["标题"],
               "rows": [["学生证补办指南"]], "row_questions": ["在哪里办理？"]}


def notice_answer():
    return {"answer": "请参阅学生证补办指南。", "structured": [NOTICE_CARD],
            "tool_results": [{"tool": NOTICE_TOOL, "status": "done", "result": {
                "outcome": "ok", "scope": "public",
                "results": [{"title": "学生证补办指南", "source_url": "https://jw.ustc.edu.cn/guide"}],
            }}]}


@pytest.mark.parametrize("outer", [False, True])
def test_public_tool_card_round_trips_through_shared_cache(tmp_path, outer):
    cache = SemanticCache(tmp_path / "cards.db", embedder=lambda _: [1.0])
    calls = []

    def qa(*_args, **_kwargs):
        calls.append(True)
        return {**notice_answer(), "unified": True}

    local = LegacyQaRunner(qa, semantic_cache=cache, defer_cache_write=outer)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache) if outer else local
    try:
        first = asyncio.run(runner.run(request()))
        hit = asyncio.run(runner.run(request()))
    finally:
        local.close()
    assert calls == [True]
    assert hit.terminal_reason == "cache_hit"
    assert hit.structured == first.structured == [NOTICE_CARD]
    assert hit.claims[0]["status"] == first.claims[0]["status"] == "generated"
    assert hit.sources[1:] == first.sources


def test_two_public_cards_with_one_official_url_share_a_versioned_cache_entry(tmp_path, monkeypatch):
    from agents.qa.nodes import _tool_to_structured

    release = "first"
    monkeypatch.setattr("xiaowo_web.knowledge.semantic_cache.current_kb_release_id", lambda: release)
    cache = SemanticCache(tmp_path / "shared-source.db", embedder=lambda _: [1.0])
    url = "https://physics.ustc.edu.cn/lab"
    results = [
        {"tool": NOTICE_TOOL, "status": "done", "result": {
            "results": [{"title": "实验室开放公告", "source_url": url}]}},
        {"tool": "query_faculty_and_org", "status": "done", "result": {
            "labs": [{"name": "合成实验室", "lab_url": url}]}},
    ]
    cards = _tool_to_structured(results)
    calls = []

    def qa(*_args, **_kwargs):
        calls.append(release)
        return {"answer": "实验室开放公告附有合成实验室的官方资料。", "unified": True,
                "tool_results": results, "structured": cards}

    runner = LegacyQaRunner(qa, semantic_cache=cache)
    try:
        first = asyncio.run(runner.run(request()))
        hit = asyncio.run(runner.run(request()))
        release = "second"
        fresh = asyncio.run(runner.run(request()))
    finally:
        runner.close()
    assert calls == ["first", "second"]
    assert first.terminal_reason == fresh.terminal_reason == "local_answer"
    assert hit.terminal_reason == "cache_hit"
    assert [s["display_url"] for s in first.sources] == [url]
    assert hit.sources[1:] == first.sources
    assert {card["source_tool"] for card in cards} == {entry["tool"] for entry in results}
    assert hit.structured == first.structured == cards


@pytest.mark.parametrize(("card", "sources"), [
    ({**NOTICE_CARD, "scope": "account"}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "source_tool": "query_grade"}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "tool": "query_grade"}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "source_tool": "search_faq"}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "rows": [{"scope": "account", "name": "合成姓名"}]}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "rows": [[{"name": "并非文本单元格"}]]}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "columns": None}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "row_questions": ["第一条", "第二条"]}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "actions": [{"question": {"scope": "public"}, "label": "问"}]}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "rows": [["PB99999999"]]}, [NOTICE_SOURCE]),
    ({**NOTICE_CARD, "row_questions": ["请联系 student@example.invalid"]}, [NOTICE_SOURCE]),
    (NOTICE_CARD, [NOTICE_SOURCE, {"level": "official_primary"}]),
    (NOTICE_CARD, [{**NOTICE_SOURCE, "display_url": "https://ustc.edu.cn/",
                    "tools": [NOTICE_TOOL, "query_grade"]}]),
    ({**NOTICE_CARD, "source_tool": "search_faq"},
     [{**NOTICE_SOURCE, "display_url": "https://ustc.edu.cn/", "tools": [NOTICE_TOOL, "search_faq"]}]),
    (NOTICE_CARD, [{**NOTICE_SOURCE, "scope": "account"}]),
    (NOTICE_CARD, [{**NOTICE_SOURCE, "title": "PB99999999"}]),
])
def test_structured_cache_write_and_read_apply_same_privacy_rules(card, sources):
    from xiaowo_web.chat.cache_policy import answer_allows_cache, cached_answer_is_safe
    payload = hit(sources=sources, structured=[card])
    assert not answer_allows_cache(payload["answer"], sources, [card])
    assert not cached_answer_is_safe(payload)


def test_account_row_cannot_be_flattened_into_a_public_cache_entry():
    cache = Cache()
    result = notice_answer()
    result["tool_results"][0]["result"]["results"][0]["scope"] = "account"
    runner = LegacyQaRunner(lambda *_a, **_k: result, semantic_cache=cache)
    try:
        asyncio.run(runner.run(request()))
    finally:
        runner.close()
    assert cache.writes == []


@pytest.mark.parametrize(("truncated", "notes"), [(True, []), (False, ["学号 PB99999999"])])
def test_incomplete_or_private_public_card_response_bypasses_cache(truncated, notes):
    cache = Cache()
    result = {**notice_answer(), "unified": True, "truncated": truncated}
    result["tool_results"][0]["result"]["limitations"] = notes
    runner = LegacyQaRunner(lambda *_a, **_k: result, semantic_cache=cache)
    try:
        asyncio.run(runner.run(request()))
    finally:
        runner.close()
    assert cache.writes == []


def test_local_cached_card_cannot_preempt_explicit_web_verification():
    cache = Cache(hit(sources=[NOTICE_SOURCE], structured=[NOTICE_CARD]))
    runner = LegacyQaRunner(lambda *_a, **_k: notice_answer(), semantic_cache=cache)
    try:
        result = asyncio.run(runner.run(request(mode="web")))
    finally:
        runner.close()
    assert result.terminal_reason != "cache_hit"


def test_optional_cache_io_keeps_programming_errors_visible(tmp_path):
    class InvalidQuery(Cache):
        def lookup(self, question, namespace):
            with sqlite3.connect(":memory:") as db:
                db.execute("SELECT no_such_column")

    local = LegacyQaRunner(lambda *_a, **_k: notice_answer(), semantic_cache=InvalidQuery())
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such column"):
            asyncio.run(local.run(request()))
        path = tmp_path / "damaged.db"
        path.write_bytes(b"not a sqlite database")
        local._semantic_cache = SemanticCache(path, embedder=lambda _: [1.0])
        assert asyncio.run(local.run(request())).structured == [NOTICE_CARD]
    finally:
        local.close()


@pytest.mark.parametrize("outer", [False, True])
def test_release_switch_during_answer_does_not_publish_old_card(tmp_path, monkeypatch, outer):
    release = "first"
    monkeypatch.setattr("xiaowo_web.knowledge.semantic_cache.current_kb_release_id", lambda: release)
    cache = SemanticCache(tmp_path / "cards.db", embedder=lambda _: [1.0])

    def qa(*_args, **_kwargs):
        nonlocal release
        release = "second"
        return notice_answer()

    local = LegacyQaRunner(qa, semantic_cache=cache, defer_cache_write=outer)
    runner = EvidenceAwareRunner(local, None, semantic_cache=cache) if outer else local
    try:
        result = asyncio.run(runner.run(request()))
    finally:
        local.close()
    assert result.structured == [NOTICE_CARD]
    assert cache.lookup(QUESTION, "production") is None


@pytest.mark.parametrize("switch_release", [False, True])
def test_deferred_web_merge_uses_local_generation_even_when_sources_are_replaced(
    tmp_path, monkeypatch, switch_release,
):
    release = "first"
    monkeypatch.setattr("xiaowo_web.knowledge.semantic_cache.current_kb_release_id", lambda: release)
    monkeypatch.setattr("xiaowo_web.evidence.runner._llm_judge_answered", lambda *_a: False)
    cache = SemanticCache(tmp_path / "web.db", embedder=lambda _: [1.0])

    class Web:
        async def answer(self, _question, *, local_hint, **_kwargs):
            nonlocal release
            assert local_hint
            if switch_release:
                release = "second"
            return AnswerBundle(markdown="公开的合成答案", sources=SAFE_SOURCES,
                                claims=[{"status": "generated"}], terminal_reason="AI_GENERATED")

    local = LegacyQaRunner(lambda *_a, **_k: answer(), semantic_cache=cache, defer_cache_write=True)
    runner = EvidenceAwareRunner(local, Web(), semantic_cache=cache)
    try:
        result = asyncio.run(runner.run(request(mode="auto")))
    finally:
        local.close()
    assert result.sources == SAFE_SOURCES
    hit = cache.lookup(QUESTION, "production")
    if switch_release:
        assert hit is None
    else:
        assert hit["answer"] == result.markdown


def test_explicit_web_verification_cannot_write_to_a_replaced_release(tmp_path, monkeypatch):
    release = "first"
    monkeypatch.setattr("xiaowo_web.knowledge.semantic_cache.current_kb_release_id", lambda: release)
    cache = SemanticCache(tmp_path / "web.db", embedder=lambda _: [1.0])

    class Web:
        async def answer(self, *_args, **_kwargs):
            nonlocal release
            release = "second"
            return AnswerBundle(markdown="公开的合成答案", sources=SAFE_SOURCES,
                                claims=[{"status": "generated"}], terminal_reason="AI_GENERATED")

    runner = EvidenceAwareRunner(None, Web(), semantic_cache=cache)
    result = asyncio.run(runner.run(request(mode="web")))
    assert result.markdown == "公开的合成答案"
    assert cache.lookup(QUESTION, "production") is None


def test_explicit_web_failure_with_local_context_does_not_reuse_or_seed_cache():
    cache = Cache(hit())
    result = {**answer(), "unified": True, "web_verification": "insufficient",
              "answer": "本次未取得可用于联网核实的公开来源。"}
    runner = LegacyQaRunner(lambda *_args, **_kwargs: result, semantic_cache=cache)
    try:
        bundle = asyncio.run(runner.run(request(mode="web")))
        assert bundle.terminal_reason == "EVIDENCE_INSUFFICIENT"
        assert bundle.claims[0]["status"] == "insufficient"
        assert bundle.retrieval["cache_eligible"] is False
        assert cache.lookups == cache.writes == []
    finally:
        runner.close()
