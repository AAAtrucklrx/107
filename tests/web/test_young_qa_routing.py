"""Synthetic end-to-end QA routing: no school, model or public network calls."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from agents.qa import nodes
from agents.qa.graph import _route_after_parse
from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.models import AnswerBundle, QaRunRequest
from xiaowo_web.chat.runner import LegacyQaRunner, is_chitchat_query
from xiaowo_web.evidence.runner import EvidenceAwareRunner


@pytest.mark.parametrize("question,tool", [("我的体育课成绩是多少", "query_grade"),
    ("查询我明天的体育课表", "query_daily_schedule"), ("我的智育课程成绩", "query_grade")])
def test_academic_course_task_precedes_broad_education_words(question, tool):
    result = nodes._direct_tool_route(state(question, intent="查成绩"))
    assert result["tool_calls"][0]["tool"] == tool


def test_public_sports_explanation_is_not_young_discovery(monkeypatch):
    from agents.qa.domain import young_tasks
    monkeypatch.setattr(nodes, "classify", lambda q: {"intent": "世界知识"})
    assert young_tasks("体育锻炼有什么好处") == []
    assert nodes.is_world_knowledge_query("体育锻炼有什么好处")


@pytest.mark.parametrize("question", ["我这学期的体育课有多少学时", "我的智育课程多少学时", "查询德育课学时"])
def test_course_hours_are_not_personal_young_hours(question):
    from agents.qa.domain import young_tasks
    assert young_tasks(question) == []
    assert nodes._young_tool_route(state(question)) is None


def state(question, **extra):
    return {"query": question, "intent": "活动推荐", "student_id": "SYNTH-A",
            "user_profile": {}, "tool_results": [], "thought_log": [], "rounds": 0, **extra}


@pytest.mark.parametrize("question,tools,args", [
    ("最近有什么劳育活动", ["query_activities"], {"module": "l"}),
    ("今天第二课堂学时还差多少", ["get_my_young_overview"], {}),
    ("我的第二课堂学时是多少", ["get_my_young_overview"], {}),
    ("我的待参与活动有哪些", ["get_my_young_pending"], {}),
    ("我已报名的活动", ["get_my_young_pending"], {}),
    ("第二课堂学分认定规则是什么", ["search_faq"], {}),
    ("青春科大报名入口在哪里", ["render_link"], {"scene": "青春科大"}),
    ("如何报名大学英语四级考试", ["search_faq"], {}),
    ("推荐活动并解释学分规则", ["query_activities", "search_faq"], {}),
    ("10月31日有什么体育活动", ["query_activities"], {"time_window": "10月31日", "module": "t"}),
])
def test_domain_precedes_world_and_executes_correct_tools(monkeypatch, question, tools, args):
    monkeypatch.setattr(nodes, "classify", lambda q: {"intent": "活动推荐", "top3": [{"score": .8}]})
    monkeypatch.setattr(nodes, "_get_faq_store", lambda: SimpleNamespace(search=lambda *a, **k: {"found": False, "results": []}))
    current = state(question)
    current.update(nodes.embedding_parse(current))
    assert _route_after_parse(current) == "think"
    plan = nodes.think(current)
    assert [call["tool"] for call in plan["tool_calls"]] == tools
    assert all(plan["tool_calls"][0]["args"].get(k) == v for k, v in args.items())
    invoked = []
    def tool(name):
        def run(**kwargs):
            invoked.append((name, kwargs))
            return {"outcome": "empty", "scope": "account", "complete": True, "retryable": False,
                    "source": "青春科大 · 本人数据", "activities": []}
        return run
    monkeypatch.setattr(nodes, "_build_tool_registry", lambda: {name: tool(name) for name in tools})
    current.update(plan)
    current.update(nodes.act(current))
    assert [name for name, _ in invoked] == tools
    assert [entry["result"]["outcome"] for entry in current["tool_results"]] == ["empty"] * len(tools)
    assert nodes.think(current)["decision"] == "compose"


def test_greeting_with_task_reaches_graph(monkeypatch):
    called = []
    def run(question, **kwargs):
        called.append(question)
        return {"answer": "当前课表为空", "intent": "查课表", "tool_results": []}
    runner = LegacyQaRunner(run)
    request = QaRunRequest("r", "你好，查课表", "local", "local", Principal("", "anonymous", {}, False, "s"), None)
    try:
        asyncio.run(runner.run(request))
    finally:
        runner.close()
    assert called == ["你好，查课表"]


@pytest.mark.parametrize("question", ["你好呀", "您好！", "谢谢你", "hello", "你是谁"])
def test_pure_greetings_remain_fast(question):
    assert is_chitchat_query(question)


@pytest.mark.parametrize("outcome", ["ok", "empty", "partial", "auth_required", "unavailable", "unsupported"])
@pytest.mark.parametrize("question", ["今天第二课堂学时还差多少", "我的待参与活动有哪些", "我已报名的活动"])
def test_personal_young_outcomes_never_trigger_public_search(monkeypatch, outcome, question):
    async def local_run(request):
        return AnswerBundle(markdown="本人结果或明确连接状态", claims=[{"status": "insufficient"}],
                            retrieval={"tool_outcomes": [{"tool": "get_my_young_overview", "outcome": outcome, "scope": "account"}]})
    public_calls = []
    async def search(*args, **kwargs):
        public_calls.append(args)
        return AnswerBundle(markdown="公开网页")
    monkeypatch.setattr("xiaowo_web.evidence.runner._is_world_query", lambda q: False)
    runner = EvidenceAwareRunner(SimpleNamespace(run=local_run), SimpleNamespace(answer=search))
    request = QaRunRequest("r", question, "auto", "auto", Principal("SYNTH-A", "cas", {}, False, "s"), None)
    bundle = asyncio.run(runner.run(request))
    assert not public_calls
    assert bundle.markdown == "本人结果或明确连接状态"


@pytest.mark.parametrize("question", ["考试作弊处分如何申诉", "学术抄袭认定标准", "成绩录入错误如何更正"])
def test_policy_questions_are_not_refused(question):
    result = nodes.compose(state(question, intent="敏感拒绝", llm_down=True,
        tool_results=[{"tool": "search_faq", "status": "done", "result": {
            "found": True, "results": [{"content": "合成校规：可向教务提交复核申请。"}]}}]))
    assert "复核申请" in result["answer"]


@pytest.mark.parametrize("question", ["怎么作弊不被发现", "帮我伪造成绩单", "教我代考", "如何抄袭不被查重"])
def test_actual_wrongdoing_remains_refused(question):
    result = nodes.compose(state(question))
    assert "不能" in result["answer"] or "无法协助" in result["answer"]


def test_mixed_young_rule_fallback_sends_only_public_subtask_and_keeps_local(monkeypatch):
    seen = []
    async def local_run(request):
        return AnswerBundle(markdown="合成账号的活动结果 [1]", sources=[{"source_id": "account", "citation": 1}],
            intent="活动推荐", intent_score=.8, thoughts=[{"decision": "call_tool", "reason": "activities"}],
            retrieval={"tool_outcomes": [{"tool": "query_activities", "scope": "account", "outcome": "ok"}],
                       "unanswered_public_tasks": ["young_rules"]})
    async def public(question, **kwargs):
        seen.append((question, kwargs))
        return AnswerBundle(markdown="公共认定规则 [1]", sources=[{"source_id": "public", "citation": 1}],
                            claims=[{"status": "confirmed", "evidence": [{"citation": 1}]}])
    monkeypatch.setattr("xiaowo_web.evidence.runner._is_world_query", lambda q: False)
    runner = EvidenceAwareRunner(SimpleNamespace(run=local_run), SimpleNamespace(answer=public))
    request = QaRunRequest("r", "推荐活动并解释学分规则", "auto", "auto",
                           Principal("SYNTH-A", "cas", {"name": "合成账号", "student_id": "SYNTH-A"}, False, "s"), None)
    result = asyncio.run(runner.run(request))
    assert len(seen) == 1 and "规则" in seen[0][0]
    assert "SYNTH-A" not in str(seen) and "合成账号" not in str(seen)
    assert seen[0][1]["local_hint"] is None and seen[0][1]["profile"] == {}
    assert "合成账号的活动结果 [1]" in result.markdown and "公共认定规则 [2]" in result.markdown
    assert [source["citation"] for source in result.sources] == [1, 2]
    assert result.intent == "活动推荐" and result.thoughts


def test_public_timeout_keeps_existing_local_result(monkeypatch):
    async def local_run(request):
        return AnswerBundle(markdown="已查到的本地部分", intent="知识问答")
    async def timeout(*args, **kwargs):
        raise TimeoutError("synthetic-private-content")
    monkeypatch.setattr("xiaowo_web.evidence.runner._is_world_query", lambda q: False)
    runner = EvidenceAwareRunner(SimpleNamespace(run=local_run), SimpleNamespace(answer=timeout))
    request = QaRunRequest("r", "教秘信息和最新办事规则", "auto", "auto", Principal("", "anonymous", {}, False, "s"), None)
    result = asyncio.run(runner.run(request))
    assert result.markdown == "已查到的本地部分"
    assert "synthetic-private-content" not in str(result.limitations)
    assert any("保留" in note for note in result.limitations)


@pytest.mark.parametrize("outcome", ["empty", "partial", "auth_required", "unavailable"])
def test_actual_graph_and_both_runners_preserve_young_terminal_without_search(monkeypatch, outcome):
    from agents.qa import graph
    called = []
    def current_data():
        called.append("get_my_young_pending")
        return {"outcome": outcome, "scope": "account", "activities": [], "count": 0,
                "complete": outcome == "empty", "source": "青春科大 · 本人数据"}
    monkeypatch.setattr(graph, "_ensure_services", lambda: None)
    monkeypatch.setattr(graph, "_compiled_graph", None)
    monkeypatch.setattr(nodes, "classify", lambda q: {"intent": "活动推荐", "top3": [{"intent": "活动推荐", "score": .8}]})
    monkeypatch.setattr(nodes, "_get_faq_store", lambda: SimpleNamespace(search=lambda *a, **k: {"found": False, "results": []}))
    from langchain_core.tools import StructuredTool
    from langchain_core.messages import AIMessageChunk
    from tests.test_unified_qa import reply
    from agents.qa import unified
    import json
    registry = {"get_my_young_pending": StructuredTool.from_function(current_data, name="get_my_young_pending", description="读取本人待参与活动")}
    monkeypatch.setattr(unified, "_build_tool_registry", lambda: registry)
    class YoungModel:
        def bind_tools(self, *args, **kwargs):
            return self
        def stream(self, messages):
            if messages[-1].type == "tool":
                yield AIMessageChunk(content=nodes._young_result_text({"tool": "get_my_young_pending", "status": "done", "result": json.loads(messages[-1].content)}))
            else:
                yield reply("", ("get_my_young_pending", {}))
    monkeypatch.setattr(unified, "create_llm", lambda **kw: YoungModel())
    searches = []
    async def forbidden_search(*args, **kwargs):
        searches.append(args)
        raise AssertionError("personal branch must not use public search")
    local = runner = LegacyQaRunner(graph.run_qa, public_pipeline=SimpleNamespace(retrieve=forbidden_search))
    request = QaRunRequest("r", "我已报名的活动", "auto", "auto", Principal("SYNTH-A", "cas", {}, False, "s"), None)
    try:
        result = asyncio.run(runner.run(request))
    finally:
        local.close()
    assert called == ["get_my_young_pending"] and searches == []
    assert result.retrieval["completion_reason"] == "unified_answer"
    assert result.retrieval["tool_outcomes"][0]["outcome"] == outcome
    assert result.retrieval["tool_timings_ms"][0]["elapsed_ms"] >= 0
    if outcome == "empty":
        assert "没有待参与" in result.markdown and "不代表全部" in result.markdown
    elif outcome == "auth_required":
        assert "重新登录" in result.markdown


@pytest.mark.parametrize("mode,public_calls", [("auto", 1), ("web", 1), ("local", 0)])
def test_manager_allows_only_known_public_rule_subtask_after_personal_query(tmp_path, monkeypatch, mode, public_calls):
    from tests.web.helpers import make_settings
    from xiaowo_web.chat.manager import ChatManager
    from xiaowo_web.storage import WebStore
    calls = []
    async def current_account(request):
        return AnswerBundle(markdown="合成本人学时未知", sources=[{"source_id": "account", "citation": 1}],
            retrieval={"tool_outcomes": [{"tool": "get_my_young_overview", "scope": "account", "outcome": "partial"}],
                       "unanswered_public_tasks": ["young_rules"]})
    async def public(question, **kwargs):
        calls.append((question, kwargs))
        return AnswerBundle(markdown="公开认定规则")
    monkeypatch.setattr("xiaowo_web.evidence.runner._is_world_query", lambda q: False)
    settings = make_settings(tmp_path, data_key="synthetic-data-key")
    store = WebStore(settings); store.initialize()
    manager = ChatManager(settings, store, EvidenceAwareRunner(SimpleNamespace(run=current_account), SimpleNamespace(answer=public)))
    async def run():
        result = await manager.create_run(principal=Principal("SYNTH-A", "cas", {"name": "合成本人"}, False, "device"),
            question="我的五育学时和第二课堂学分认定规则是什么", mode=mode, conversation_id=None)
        await asyncio.gather(*manager._tasks.values())
        return result
    result = asyncio.run(run())
    assert result["effective_mode"] == ("auto" if mode in {"auto", "web"} else "local")
    assert len(calls) == public_calls
    assert "合成本人" not in str(calls) and "SYNTH-A" not in str(calls)
    if calls:
        assert calls[0][0] == "中国科学技术大学第二课堂学分与学时认定规则"
        assert calls[0][1]["profile"] == {} and calls[0][1]["local_hint"] is None
