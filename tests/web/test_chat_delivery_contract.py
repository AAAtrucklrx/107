"""Final-answer, bounded table context and encrypted history regressions."""
import asyncio
import json
import sqlite3

import pytest

from tests.web.helpers import make_settings
from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.manager import ChatManager
from xiaowo_web.chat.models import AnswerBundle
from xiaowo_web.storage import WebStore


TABLE = {"title": "合成课程列表", "source_tool": "get_my_program", "tool": "get_my_program", "scope": "account",
         "columns": ["课程码", "课程", "学分"],
         "rows": [[f"SYN{i:03}", f"合成课程{i}", "2"] for i in range(1, 61)],
         "range_label": "本次查询的培养方案", "source_label": "教务系统"}
PRINCIPAL = Principal("synthetic-owner", "cas", {}, False, "synthetic-session")


class RecordingRunner:
    def __init__(self, *, timeout=False, stream=True):
        self.requests = []
        self.timeout, self.stream = timeout, stream

    async def run(self, request):
        self.requests.append(request)
        request.emit_table(TABLE)
        if self.timeout:
            if self.stream:
                request.emit_delta("已生成的合成结论。")
            await asyncio.sleep(5)
        return AnswerBundle(
            markdown="结论在前，第二段也应保留。\n\n这是完整第二段。",
            claims=[{"text": "未经证实的第一条", "status": "insufficient"},
                    {"text": "已确认的第二条", "status": "confirmed"}],
            structured=[TABLE], terminal_reason="web_evidence_confirmed")


def setup(tmp_path, runner, **env):
    settings = make_settings(tmp_path, data_key="synthetic-history-encryption-key", extra=env)
    store = WebStore(settings)
    store.initialize()
    return ChatManager(settings, store, runner), store


async def ask(manager, question="查询合成课程", conversation=None):
    created = await manager.create_run(principal=PRINCIPAL, question=question,
                                       mode="local", conversation_id=conversation)
    await asyncio.gather(*list(manager._tasks.values()))
    return created


def test_final_markdown_and_history_restore_full_tables_encrypted(tmp_path):
    async def scenario():
        runner = RecordingRunner()
        manager, store = setup(tmp_path, runner)
        created = await ask(manager)
        terminal = store.list_events(created["run_id"])[-1]["data"]
        assert terminal["markdown"].endswith("这是完整第二段。")
        assert terminal["structured"] == [TABLE]
        detail = store.get_conversation(created["conversation_id"], PRINCIPAL.history_owner_key)
        metadata = detail["messages"][-1]["metadata"]
        assert metadata["structured"] == [TABLE]
        assert metadata["terminal_reason"] == "web_evidence_confirmed"
        assert metadata["truncated"] is False
        with sqlite3.connect(store.db_path) as db:
            raw = db.execute("SELECT metadata_json FROM web_messages WHERE role='assistant'").fetchone()[0]
        assert raw.startswith("gcm:")
        assert "合成课程" not in raw and "SYN060" not in raw
        assert store.get_conversation(created["conversation_id"], "cas:another-owner") is None
    asyncio.run(scenario())


def test_follow_up_has_ordered_entities_without_replaying_entire_table(tmp_path):
    async def scenario():
        runner = RecordingRunner()
        manager, store = setup(tmp_path, runner)
        created = await ask(manager)
        await ask(manager, "第九门怎么样？", created["conversation_id"])
        request = runner.requests[-1]
        history = json.dumps(request.chat_history, ensure_ascii=False)
        assert "合成课程9" in history and "SYN009" in history
        assert "合成课程60" not in history
        assert len(history) < 2500
        assert request.history_context_private is True
        # The summary is request-local; UI/history retain the original prose.
        detail = store.get_conversation(created["conversation_id"], PRINCIPAL.history_owner_key)
        assert "SYN009" not in detail["messages"][1]["content"]
        await ask(manager, "图书馆在哪？", created["conversation_id"])
        assert runner.requests[-1].history_context_private is False
        assert "SYN009" not in json.dumps(runner.requests[-1].chat_history)
    asyncio.run(scenario())


def test_timeout_partial_answer_and_delivered_tables_survive_history_reload(tmp_path):
    async def scenario():
        manager, store = setup(tmp_path, RecordingRunner(timeout=True),
                               XIAOWO_GENERATION_TIMEOUT_SECONDS="0.05", XIAOWO_RUN_TIMEOUT_SECONDS="1")
        created = await ask(manager)
        terminal = store.list_events(created["run_id"])[-1]
        assert terminal["type"] == "answer.completed"
        assert terminal["data"]["markdown"] == "已生成的合成结论。"
        detail = store.get_conversation(created["conversation_id"], PRINCIPAL.history_owner_key)
        assert len(detail["messages"]) == 2
        assert detail["messages"][-1]["content"] == "已生成的合成结论。"
        assert detail["messages"][-1]["metadata"]["structured"] == [TABLE]
        assert detail["messages"][-1]["metadata"]["truncated"] is True
        assert detail["messages"][-1]["metadata"]["terminal_reason"] == "GENERATION_TIMEOUT_PARTIAL"
    asyncio.run(scenario())


def test_timeout_after_tool_success_retains_data_even_before_first_text_delta(tmp_path):
    async def scenario():
        manager, store = setup(tmp_path, RecordingRunner(timeout=True, stream=False),
                               XIAOWO_GENERATION_TIMEOUT_SECONDS="0.05", XIAOWO_RUN_TIMEOUT_SECONDS="1")
        created = await ask(manager)
        terminal = store.list_events(created["run_id"])[-1]
        assert terminal["type"] == "answer.completed"
        assert terminal["data"]["structured"] == [TABLE]
        assert terminal["data"]["truncated"] is True
        assert terminal["data"]["markdown"]
    asyncio.run(scenario())


@pytest.mark.parametrize("resumed", ["", "重新生成的部分正文。"])
def test_timeout_only_keeps_text_after_the_last_reset(tmp_path, resumed):
    class InterruptedRunner:
        async def run(self, request):
            request.emit_delta("已撤回的前缀。")
            request.emit_reset()
            if resumed:
                request.emit_delta(resumed)
            raise TimeoutError()

    async def scenario():
        manager, store = setup(tmp_path, InterruptedRunner())
        created = await ask(manager)
        terminal = store.list_events(created["run_id"])[-1]
        detail = store.get_conversation(created["conversation_id"], PRINCIPAL.history_owner_key)
        if resumed:
            assert terminal["type"] == "answer.completed"
            assert terminal["data"]["terminal_reason"] == "GENERATION_TIMEOUT_PARTIAL"
            assert terminal["data"]["markdown"] == detail["messages"][-1]["content"] == resumed
        else:
            assert terminal["type"] == "run.failed"
            assert terminal["data"]["code"] == "UPSTREAM_TIMEOUT"
            assert detail["messages"] == []
    asyncio.run(scenario())


def test_late_worker_callbacks_after_terminal_are_ignored(tmp_path):
    async def scenario():
        runner = RecordingRunner()
        manager, store = setup(tmp_path, runner)
        created = await ask(manager)
        before = len(store.list_events(created["run_id"]))
        request = runner.requests[-1]
        request.emit_reset()
        request.emit_delta("不应在终态后追加")
        request.emit_table({**TABLE, "title": "迟到的卡片"})
        request.emit_stage("answering", "迟到的进度")
        assert len(store.list_events(created["run_id"])) == before
    asyncio.run(scenario())


def test_history_reference_scope_and_size_are_bounded():
    from xiaowo_web.chat.history_context import history_for_question, normalize_table
    assert normalize_table({"source_tool": "query_grade", "scope": "public"})["scope"] == "account"
    assert normalize_table({"source_tool": "unknown", "scope": "public"})["scope"] == "account"
    assert normalize_table({"source_tool": "analyze_teacher"})["scope"] == "public"
    table = {"source_tool": "analyze_teacher", "title": "公开课程比较", "columns": ["课程", "教师"],
             "rows": [["合成甲课", "合成甲教师"], ["合成乙课", "合成乙教师"]]}
    messages = [{"role": "assistant", "content": "比较结果。", "metadata": {"structured": [table]}}]
    history, private = history_for_question(messages, "第二门呢？")
    assert "合成乙课" in history[0]["content"] and private is False
    assert "合成甲课" not in history[0]["content"]
    invalid, _ = history_for_question(messages, "第九门呢？")
    assert "所问序号不在本表范围" in invalid[0]["content"]
    enormous = {"source_tool": "query_grade", "title": "合成长表", "columns": [f"课程{i}" for i in range(100)],
                "rows": [["合成内容" * 100 for _ in range(100)] for _ in range(100)]}
    history, private = history_for_question([{**messages[0], "metadata": {"structured": [enormous]}}], "上面那些呢？")
    encoded = history[0]["content"].split("]\n", 1)[1]
    assert len(encoded) <= 4000
    assert json.loads(encoded)
    assert private is True


def test_public_numbered_place_or_platform_does_not_reference_private_rows():
    from xiaowo_web.chat.history_context import history_for_question
    messages = [{"role": "assistant", "content": "合成培养方案。", "metadata": {"structured": [TABLE]}}]
    for question in ("第一教学楼今天有没有空教室？", "第二课堂活动规则是什么？", "其它学校图书馆开放吗？"):
        history, private = history_for_question(messages, question)
        assert private is False
        assert "上轮已展示数据引用" not in history[0]["content"]
    history, private = history_for_question(messages, "第二门呢？")
    assert private is True and "SYN002" in history[0]["content"]


def test_completed_payload_has_safe_diagnostics(tmp_path, caplog):
    async def scenario():
        manager, store = setup(tmp_path, RecordingRunner())
        created = await ask(manager)
        event = store.list_events(created["run_id"])[-1]
        data = event["data"]["diagnostics"]
        records = [r for r in caplog.records if r.name == "xiaowo.chat.diagnostics"]
        assert records and created["run_id"] in records[-1].getMessage()
        assert "合成课程" not in records[-1].getMessage()
        assert data["schema_version"] == 1
        assert data["card_count"] == 1
        assert data["row_count"] == 60
        assert data["total_ms"] >= 0
        assert "合成课程" not in json.dumps(data, ensure_ascii=False)
        await manager.close()
    asyncio.run(scenario())


def test_explicit_recheck_of_an_account_table_reports_unavailable(tmp_path):
    async def scenario():
        recorder = RecordingRunner()
        manager, store = setup(tmp_path, recorder, XIAOWO_WEB_SEARCH_ENABLED="true")
        try:
            created = await ask(manager)
            followup = await manager.create_run(principal=PRINCIPAL, question="第九门怎么样？", mode="web",
                                                conversation_id=created["conversation_id"])
            await asyncio.gather(*list(manager._tasks.values()))
            event = store.list_events(followup["run_id"])[-1]["data"]
            assert event["terminal_reason"] == "EVIDENCE_INSUFFICIENT"
            assert event["claims"][0]["status"] == "insufficient"
            assert "账号内" in event["limitations"][0] and not event["sources"]
            assert len(recorder.requests) == 1
        finally:
            await manager.close()

    asyncio.run(scenario())
