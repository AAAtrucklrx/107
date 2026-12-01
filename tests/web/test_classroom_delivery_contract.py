"""Public classroom reads survive the real graph and both delivery runners.

Only school HTTP and retrieval/model boundaries are replaced. The actual tool,
room inventory, occupancy calculation, compose and AnswerBundle mapper run.
"""
from __future__ import annotations

import asyncio
import json
from langchain_core.messages import AIMessageChunk
from tests.test_unified_qa import reply
from agents.qa import unified
from types import SimpleNamespace

import pytest
import requests

from agents.qa import graph, nodes
from services import jw_session
from services.service_container import ServiceContainer
from tools.api_client import CatalogAPI
from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.models import AnswerBundle, QaRunRequest
from xiaowo_web.chat.runner import LegacyQaRunner
from xiaowo_web.evidence.runner import EvidenceAwareRunner


@pytest.mark.parametrize("outcome", ["ok", "empty", "partial", "unavailable"])
def test_anonymous_classroom_result_reaches_client_without_web_replacement(monkeypatch, outcome):
    api = CatalogAPI()
    rooms = [room["cn"] for room in api.get_classrooms()["rooms"]
             if str(room["buildingCode"]) == "3"]
    assert len(rooms) > 1
    timetable = {key: [] for key in (
        "lessons", "tmpLessons", "roomOccupies", "exams", "makeupExams", "tmpExams")}
    if outcome == "empty":
        timetable["lessons"] = [
            {"buildingCode": "3", "classroomName": room, "start": "19:00", "end": "22:00"}
            for room in rooms
        ]
    elif outcome == "partial":
        timetable["lessons"] = [
            {"buildingCode": "3", "classroomName": rooms[0], "start": "invalid", "end": "22:00"}
        ]
    http_calls = []

    def school_response(session, method, url, **kwargs):
        http_calls.append((method, url))
        assert method == "GET"
        assert url == "https://catalog.ustc.edu.cn/api/teach/timetable-public-all/2026-11-01"
        assert not session.cookies and "Authorization" not in kwargs.get("headers", {})
        return SimpleNamespace(status_code=401 if outcome == "unavailable" else 200,
                               json=lambda: {"timetable": timetable})

    monkeypatch.setattr(requests.Session, "request", school_response)
    monkeypatch.setattr(ServiceContainer(), "_catalog_api", api)
    monkeypatch.setattr(graph, "_ensure_services", lambda: None)
    monkeypatch.setattr(graph, "_compiled_graph", None)
    monkeypatch.setattr(nodes, "classify", lambda q: {"intent": "知识问答", "top3": [{"score": .9}]})
    monkeypatch.setattr(nodes, "_get_faq_store", lambda: SimpleNamespace(
        search=lambda *a, **kw: {"found": False, "results": []}))
    monkeypatch.setattr(nodes, "_get_rewrite_worker", lambda: SimpleNamespace(enabled=lambda: False))
    class ClassroomModel:
        def bind_tools(self, *args, **kwargs):
            return self
        def stream(self, messages):
            if messages[-1].type == "tool":
                yield AIMessageChunk(content=nodes._classroom_result_text({"tool": "find_empty_room", "status": "done", "result": json.loads(messages[-1].content)}))
            else:
                yield reply("", ("find_empty_room", {"building": "三教", "time_desc": "2026-11-01晚上"}))
    monkeypatch.setattr(unified, "create_llm", lambda **kw: ClassroomModel())
    monkeypatch.setattr("knowledge.reranker.prewarm", lambda: None)
    monkeypatch.setattr("knowledge.vector_store.prewarm_embedder", lambda: None)
    monkeypatch.setattr("xiaowo_web.evidence.runner._is_world_query", lambda q: False)
    searches = []

    async def search(*args, **kwargs):
        searches.append(args)
        return AnswerBundle(markdown="synthetic web replacement", terminal_reason="web_answer")

    async def close_pipeline():
        pass

    request = QaRunRequest("classroom-audit", "三教2026-11-01晚上空教室", "auto", "auto",
                           Principal("", "anonymous", {}, False, "anonymous-audit"), None)
    runner = LegacyQaRunner(graph.run_qa, public_pipeline=SimpleNamespace(retrieve=search))

    async def run():
        token = jw_session.set_client(None)
        try:
            return await runner.run(request)
        finally:
            jw_session.reset_client(token)
            runner.close()

    result = asyncio.run(run())
    assert len(http_calls) == 1, "anonymous users must reach the public school's read endpoint"
    assert searches == [], "occupancy and access failures must never be replaced with web search"
    assert result.retrieval["tool_outcomes"][0]["tool"] == "find_empty_room"
    assert result.retrieval["tool_outcomes"][0]["outcome"] == outcome
    assert result.retrieval["tool_outcomes"][0]["scope"] == "public"
    assert "请先登录" not in result.markdown
    if outcome == "unavailable":
        assert "校外" in result.markdown and "不能据此判断没有空教室" in result.markdown
        assert result.structured == []
    elif outcome == "empty":
        assert "未找到该时段整段无占用" in result.markdown
        assert result.structured == []
    else:
        expected = len(rooms) - (outcome == "partial")
        assert f"有 {expected} 间" in result.markdown
        assert len(result.structured[0]["rows"]) == expected
        assert result.structured[0]["source_tool"] == "find_empty_room"
        assert all(row[1] == "19:00-22:00" for row in result.structured[0]["rows"])
        if outcome == "partial":
            assert "1 间因占用记录异常无法确认" in result.markdown
            assert rooms[0] not in [row[0] for row in result.structured[0]["rows"]]
