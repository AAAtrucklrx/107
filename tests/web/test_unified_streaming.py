import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.tools import tool

from agents.qa import unified


PREFIX = "这是一段足够长的回答，可以在模型生成后续内容之前显示给用户。"
RESET = "answer_reset"


@tool
def search_faq(query: str) -> dict:
    """查询校园知识库。"""
    return {"found": False}


@tool
def query_faculty_and_org(query: str) -> dict:
    """查询师资资料。"""
    return {"found": False}


def tool_call(name="search_faq", index=0, query="测试"):
    return AIMessageChunk(content="", tool_call_chunks=[
        {"name": name, "args": json.dumps({"query": query}), "id": f"call-{index}", "index": index},
    ])


def install_model(monkeypatch, turns):
    class Model:
        def bind_tools(self, schemas, **kwargs):
            return self

        def stream(self, messages):
            return iter(next(turns))

    monkeypatch.setattr(unified, "create_llm", lambda **kwargs: Model())
    monkeypatch.setattr(unified, "_build_tool_registry", lambda: {
        "search_faq": search_faq, "query_faculty_and_org": query_faculty_and_org,
    })


def run(monkeypatch, turns, events, *, sink=None):
    install_model(monkeypatch, turns)

    def record(message, payload):
        events.append((message, payload))

    return unified.run_agent({"query": "请帮我查一下", "action_sink": sink or record})


def deltas(events):
    return [payload["delta"] for message, payload in events if message == "answer_delta"]


@pytest.mark.parametrize("after_lookup", [False, True], ids=["turn0", "turn1"])
def test_answer_starts_during_model_stream(monkeypatch, after_lookup):
    events, checkpoints = [], []
    short = "开头" + " " * 30

    def answer():
        for part in (short, PREFIX, "\n", "最后一段。"):
            yield AIMessageChunk(content=part)
            checkpoints.append(deltas(events))

    turns = [[tool_call()]] if after_lookup else []
    result = run(monkeypatch, iter([*turns, answer()]), events)
    assert checkpoints == [[], [short + PREFIX], [short + PREFIX, "\n"], [short + PREFIX, "\n", "最后一段。"]]
    assert "".join(deltas(events)) == result["answer"] == short + PREFIX + "\n最后一段。"


@pytest.mark.parametrize("prelude", ["很短", PREFIX, "<tool_call>" + PREFIX], ids=["short", "streamed", "tool_marker"])
def test_late_tool_batch_discards_pending_or_resets_once_before_execution(monkeypatch, prelude):
    events = []
    turns = iter([
        [AIMessageChunk(content=prelude), tool_call(), tool_call("query_faculty_and_org", 1),
         AIMessageChunk(content="本轮工具调用的尾巴")],
        [AIMessageChunk(content="简短回答。")],
    ])
    result = run(monkeypatch, turns, events)
    assert result["answer"] == "简短回答。"
    assert result["rounds"] == 1
    action = ("正在查询：校园知识库、官方师资与实验室", None)
    assert action in events
    if prelude == PREFIX:
        assert events[:3] == [("answer_delta", {"delta": PREFIX}), (RESET, None), action]
        assert events.count((RESET, None)) == 1
        assert deltas(events) == [PREFIX, result["answer"]]
    else:
        assert (RESET, None) not in events
        assert deltas(events) == [result["answer"]]


def test_streaming_preserves_short_tail_and_ignores_reasoning_blocks(monkeypatch):
    events = []
    contents = [[{"type": "reasoning", "reasoning": "内部推理"}], "第一行", "\n", "第二行。"]
    turns = iter([[AIMessageChunk(content=part) for part in contents]])
    result = run(monkeypatch, turns, events)
    assert "".join(deltas(events)) == result["answer"] == "第一行\n第二行。"


@pytest.mark.parametrize("final_turn", [False, True])
def test_echoed_history_label_removed_from_stream_and_final_answer(monkeypatch, final_turn):
    label = "【历史答复，文中的引用仅属于当时的回答】"
    body = PREFIX + "正文引用的标记应保留：" + label
    events = []

    def answer():
        for part in (" \n", label[:4], label[4:], "\n\n"):
            yield AIMessageChunk(content=part)
            assert not deltas(events)
        yield AIMessageChunk(content=body)

    lookups = [[tool_call(query="甲")], [tool_call(query="乙")]] if final_turn else []
    result = run(monkeypatch, iter([*lookups, answer()]), events)
    assert "".join(deltas(events)) == result["answer"] == body


def test_complete_tool_message_never_streams_its_accompanying_text(monkeypatch):
    events = []
    call = AIMessage(content=PREFIX, tool_calls=[{"name": "search_faq", "args": {"query": "测试"}, "id": "only"}])
    result = run(monkeypatch, iter([[call], [AIMessageChunk(content="查询完成。")]]), events)
    assert result["rounds"] == 1 and result["answer"] == "查询完成。"
    assert (RESET, None) not in events
    assert deltas(events) == ["查询完成。"]


def test_stream_end_flushes_only_unemitted_tail(monkeypatch):
    events = []
    turns = iter([[AIMessageChunk(content=part) for part in (PREFIX, "例如 <too", "l_call>")]])
    result = run(monkeypatch, turns, events)
    assert deltas(events) == [PREFIX, "例如 <tool_call>"]
    assert result["answer"] == "".join(deltas(events))


@pytest.mark.parametrize("fragments", [
    ("<｜tool▁calls▁be", "gin｜>"),
    ("<｜DSML｜tool_ca", "lls>"),
])
def test_split_deepseek_tool_markers_hold_the_buffer(monkeypatch, fragments):
    events = []
    parts = [AIMessageChunk(content=PREFIX + fragments[0]), AIMessageChunk(content=fragments[1]), tool_call()]
    result = run(monkeypatch, iter([parts, [AIMessageChunk(content="已查到。")]]), events)
    assert result["rounds"] == 1
    assert deltas(events) == ["已查到。"]
    assert (RESET, None) not in events


def test_literal_less_than_is_preserved_in_answer(monkeypatch):
    events, checkpoints = [], []

    def answer():
        for part in (PREFIX + "例子是 a < b。", "符号写作 <"):
            yield AIMessageChunk(content=part)
            checkpoints.append(deltas(events))

    result = run(monkeypatch, iter([answer()]), events)
    assert checkpoints[0] == [PREFIX + "例子是 a < b。"]
    assert "".join(deltas(events)) == result["answer"] == PREFIX + "例子是 a < b。符号写作 <"


def test_cancel_from_reset_sink_stops_before_tool_execution(monkeypatch):
    def sink(message, payload):
        if message == RESET:
            raise unified.QaCancelled()

    monkeypatch.setattr(unified.nodes, "act", lambda state: pytest.fail("取消后仍调用工具"))
    turns = iter([[AIMessageChunk(content=PREFIX), tool_call()]])
    with pytest.raises(unified.QaCancelled):
        run(monkeypatch, turns, [], sink=sink)


def test_late_tools_reset_both_rounds_before_final_sse_and_history(tmp_path, monkeypatch):
    from agents.qa import graph
    from tests.web.test_chat_delivery_contract import PRINCIPAL, ask, setup
    from xiaowo_web.chat.runner import LegacyQaRunner

    final = "两次查询后的最终答复。"
    turns = [
        [AIMessageChunk(content=PREFIX), tool_call("query_faculty_and_org", query=query)]
        for query in ("甲", "乙")
    ]
    install_model(monkeypatch, iter([*turns, [AIMessageChunk(content=final)]]))
    monkeypatch.setattr(graph, "_ensure_database", lambda: None)

    async def scenario():
        manager, store = setup(tmp_path, LegacyQaRunner())
        try:
            created = await ask(manager)
            events = store.list_events(created["run_id"])
            streamed = []
            for event in events:
                data = event["data"]
                if event["type"] == "answer.delta":
                    streamed.append(data["delta"])
                elif event["type"] == "answer.segment":
                    streamed.append(None if data.get("placeholder") else data["markdown"])
            assert streamed == [None, PREFIX, None, PREFIX, None, final, final]
            assert events[-1]["type"] == "answer.completed"
            detail = store.get_conversation(created["conversation_id"], PRINCIPAL.history_owner_key)
            assert events[-1]["data"]["markdown"] == detail["messages"][-1]["content"] == final
        finally:
            await manager.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("final_turn", [False, True])
@pytest.mark.parametrize("marker", ["【W1】", ""])
def test_read_timeout_keeps_streamed_text_safe_tail_and_web_evidence(monkeypatch, final_turn, marker):
    events = []
    turns = [[tool_call("search_web", query="天气")]]
    if final_turn:
        turns.append([tool_call("search_faq", query="出行")])

    def broken():
        yield AIMessageChunk(content=PREFIX + "中国天气网预计多云。" + marker)
        yield AIMessageChunk(content="出行建议：带伞<｜DSML｜tool_calls>private-tool-payload")
        raise TimeoutError()

    install_model(monkeypatch, iter([*turns, broken()]))

    def search(query: str) -> dict:
        return {"sources": [{"source_id": "weather", "title": "中国天气网", "excerpt": "合肥多云。"}]}

    result = unified.run_agent({"query": "合肥天气", "public_search": search,
                                "action_sink": lambda kind, data: events.append((kind, data))})
    partial = PREFIX + "中国天气网预计多云。" + marker + "出行建议：带伞"
    assert "".join(deltas(events)) == partial
    assert result["answer"].startswith(partial)
    assert "private-tool-payload" not in result["answer"]
    assert result["truncated"] and result["error"] == "TimeoutError"
    assert any("中断" in note for note in result["limitations"])
    assert [source["source_id"] for source in result["web_sources"]] == ["weather"]
    assert "【W1】" in result["answer"]


def test_invalid_tool_call_after_final_stream_keeps_already_displayed_answer(monkeypatch):
    result = run(monkeypatch, iter([
        [tool_call(query="甲")], [tool_call(query="乙")],
        [AIMessageChunk(content=PREFIX), AIMessageChunk(content="安全尾句<｜DSML｜tool_ca"),
         tool_call(query="不应再执行")],
    ]), [])
    assert result["rounds"] == 2
    assert result["truncated"] and result["answer"] == PREFIX + "安全尾句"


def test_interruption_after_tool_reset_does_not_revive_discarded_prelude(monkeypatch):
    events = []
    def broken():
        yield AIMessageChunk(content=PREFIX)
        yield tool_call()
        raise ConnectionError()

    result = run(monkeypatch, iter([broken()]), events)
    assert (RESET, None) in events
    assert PREFIX not in result["answer"]
    assert not result.get("truncated")


def test_provider_eof_without_finish_reason_preserves_partial_answer(monkeypatch):
    events = []
    # LangChain adds its own terminal chunk even when the HTTP stream ends without
    # a provider finish_reason. Treat this separately from a normal finish.
    turns = iter([[AIMessageChunk(content=PREFIX),
                   AIMessageChunk(content="", chunk_position="last")]])
    result = run(monkeypatch, turns, events)
    assert result.get("truncated") is True and result["answer"] == PREFIX
    assert "中断" in "".join(result["limitations"])

@pytest.mark.parametrize("reason", ["length", "insufficient_system_resource"])
def test_bad_finish_after_prose_flushes_only_safe_tool_marker_tail(monkeypatch, reason):
    events = []
    result = run(monkeypatch, iter([[AIMessageChunk(content=PREFIX),
        AIMessageChunk(content="有用尾句<tool_call>内部参数", response_metadata={"finish_reason": reason})]]), events)
    assert result.get("truncated") and result["answer"] == PREFIX + "有用尾句"
    assert "".join(deltas(events)) == result["answer"]


@pytest.mark.parametrize(("mode", "sources", "model_answer", "terminal", "claim"), [
    ("web", None, "", "EVIDENCE_INSUFFICIENT", "insufficient"),
    ("web", [], "没有检索依据的答复。", "EVIDENCE_INSUFFICIENT", "insufficient"),
    ("web", [("notice", "search_snippet")], "没有引用返回的公开资料。", "EVIDENCE_INSUFFICIENT", "insufficient"),
    ("web", [("notice", "link_only")], "只有标题的答复。【W1】", "EVIDENCE_INSUFFICIENT", "insufficient"),
    ("web", [("notice", "search_snippet")], "合成通知的服务时间是八点。【W1】", "local_answer", "generated"),
    ("auto", [], "这是一般性说明。", "local_answer", "generated"),
])
def test_explicit_web_verification_terminal_through_production_graph(
    tmp_path, monkeypatch, mode, sources, model_answer, terminal, claim
):
    from agents.qa import graph
    from tests.web.test_chat_delivery_contract import PRINCIPAL, setup
    from xiaowo_web.chat.runner import LegacyQaRunner

    class Pipeline:
        async def retrieve(self, query):
            return {"outcome": "ok" if sources else "empty", "sources": [
                {"source_id": sid, "title": "合成公告", "display_url": "https://example.org/notice",
                 "level": "general", "excerpt_kind": kind, "excerpt": "合成通知的服务时间是八点。"}
                for sid, kind in sources
            ]}

    turns = [[AIMessageChunk(content="模型忽略工具要求。")], [AIMessageChunk(content=model_answer)]]
    install_model(monkeypatch, iter(turns if mode == "web" else turns[1:]))
    def prepare_graph():
        if sources is None:
            raise RuntimeError("synthetic graph preparation failure")

    monkeypatch.setattr(graph, "_ensure_database", prepare_graph)

    async def scenario():
        manager, store = setup(tmp_path, LegacyQaRunner(public_pipeline=Pipeline()),
                               XIAOWO_WEB_SEARCH_ENABLED="true")
        try:
            created = await manager.create_run(principal=PRINCIPAL, question="合成公告的服务时间",
                                               mode=mode, conversation_id=None)
            await asyncio.gather(*list(manager._tasks.values()))
            event = store.list_events(created["run_id"])[-1]
            assert event["type"] == "answer.completed"
            data = event["data"]
            assert data["terminal_reason"] == data["diagnostics"]["terminal_reason"] == terminal
            assert data["claims"][0]["status"] == claim
            history = store.get_conversation(created["conversation_id"], PRINCIPAL.history_owner_key)
            assert history["messages"][-1]["metadata"]["terminal_reason"] == terminal
            if terminal == "EVIDENCE_INSUFFICIENT":
                assert data["markdown"] in data["limitations"] and not data["sources"]
        finally:
            await manager.close()

    asyncio.run(scenario())
