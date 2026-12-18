"""离线验收草案。显式运行，不加入现有 pytest 默认收集范围。"""
import asyncio
from datetime import datetime
import json
import socket

import pytest
from langchain_core.messages import AIMessageChunk
from langchain_core.tools import tool

from agents.qa import graph, nodes, unified
from tests.test_unified_qa import Model, reply, run
from tests.web.test_chat_delivery_contract import PRINCIPAL, ask, setup
from tools import course_tools
from tools.program_tools import get_my_program, get_program_progress
from xiaowo_web.chat import cache_policy
from xiaowo_web.chat.history_context import history_for_question
from xiaowo_web.chat.privacy import is_personal_query
from xiaowo_web.chat.runner import LegacyQaRunner, _tool_records

DSML = ('<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="get_course_reviews">\n'
        '<｜｜DSML｜｜ parameter name="course_name" string="true">SYNTHETIC_PAYLOAD</｜｜DSML｜｜ parameter>\n'
        '</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>')
SAFE = "已查到部分课程，尚不能计算全部课程的平均分。"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("合成试验不得调用外部服务")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr("knowledge.vector_store.prewarm_embedder", lambda: None)
    monkeypatch.setattr("knowledge.reranker.prewarm", lambda: None)


@pytest.fixture(autouse=True)
def fake_model_only(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("试验必须使用模拟模型")
    monkeypatch.setattr(unified, "create_llm", forbidden)
    monkeypatch.setattr(graph, "_ensure_database", lambda: None)


def result_entry(name, payload):
    return unified._normalize_result({"tool": name, "status": "done", "result": payload})


@pytest.mark.parametrize("n,width,body", [
    (6, 7, DSML), (3, 1, DSML), (3, 999, DSML),
    (3, 999, "<｜DSML｜tool_calls>SYNTHETIC_PAYLOAD</｜DSML｜tool_calls>"),
    (3, 4, "已完成部分查询。" + DSML),
    (3, 7, DSML.split("</")[0]),
    (6, 5, SAFE),
], ids=["over-budget", "characters", "one-chunk", "balanced-legacy",
        "mixed", "unfinished-stop", "normal-control"])
def test_protocol_delivery(tmp_path, monkeypatch, n, width, body):
    executed = []

    @tool
    def query_course_selection(student_id: str = "") -> dict:
        """读虚构选课。"""
        return {"source": "real", "selections": [{"course_name": f"模拟{i}"} for i in range(12)]}

    @tool
    def get_course_reviews(course_name: str) -> dict:
        """读虚构评课。"""
        executed.append(course_name)
        return {"reviews": [{"content": "合成评价"}], "count": 1, "rating_avg": 8, "rate_count": 1}

    chunks = [AIMessageChunk(content=body[i:i+width]) for i in range(0, len(body), width)]
    chunks.append(AIMessageChunk(content="", response_metadata={"finish_reason": "stop"}))
    steps = iter([[reply("", ("query_course_selection", {}))],
                  [reply("", *(("get_course_reviews", {"course_name": f"模拟{i}"}) for i in range(n)))],
                  chunks])

    class Stream(Model):
        def stream(self, messages):
            yield from next(steps)

    model = Stream([])
    monkeypatch.setattr(unified, "create_llm", lambda **kw: model)
    monkeypatch.setattr(unified, "_build_tool_registry", lambda: {
        "query_course_selection": query_course_selection, "get_course_reviews": get_course_reviews})

    async def scenario():
        manager, store = setup(tmp_path, LegacyQaRunner())
        try:
            created = await ask(manager, "我选的课的评课社区平均分")
            events = store.list_events(created["run_id"])
            stored = store.get_conversation(created["conversation_id"], PRINCIPAL.history_owner_key)
            assert events[-1]["type"] == "answer.completed"
            final = events[-1]["data"]
            assert sorted(executed) == ["模拟0", "模拟1", "模拟2"]
            assert model.choices[-1][1]["tool_choice"] == "none"
            assert final["markdown"].strip() == stored["messages"][-1]["content"] and final["markdown"].strip()
            assert any(card["source_tool"] == "query_course_selection" and len(card["rows"]) == 12
                       for card in final["structured"])
            deltas = "".join(e["data"]["delta"] for e in events if e["type"] == "answer.delta")
            exposed = {"增量": deltas, "事件": json.dumps(events, ensure_ascii=False),
                       "历史": json.dumps(stored["messages"], ensure_ascii=False)}
            leaked = [key for key, text in exposed.items() if "DSML" in text or "SYNTHETIC_PAYLOAD" in text]
            assert not leaked, leaked
            if body == SAFE:
                assert final["markdown"] == SAFE
            else:
                assert final["diagnostics"]["generation_degraded"] is True
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_protocol_history():
    raw = [{"role": "user", "content": "查询评课"}, {"role": "assistant", "content": DSML}]
    history, _ = history_for_question(raw, "怎么回答乱码了", validate_dns=False)
    assert "DSML" not in str(history)
    assert raw[-1]["content"] == DSML  # 保持存档原样


def test_protocol_shared_cache():
    sources = [{"tool": "search_faq", "level": "local", "scope": "public", "title": "合成来源"}]
    assert cache_policy.answer_allows_cache("正常公开回答", sources)
    assert not cache_policy.answer_allows_cache(DSML, sources)
    assert not cache_policy.cached_answer_is_safe({
        "answer": DSML, "sources": sources, "policy_version": cache_policy.CACHE_POLICY_VERSION})


@pytest.mark.parametrize("question,expected", [
    ("我选的课的评课社区平均分", True), ("我修的课口碑如何", True),
    ("我选的这些课口碑怎么样", True), ("数学分析这门课的评课怎么样", False)],
    ids=["my-selection", "my-courses", "my-followup", "public-control"])
def test_review_scope(question, expected):
    assert is_personal_query(question) is expected


def test_review_empty():
    no_page = result_entry("get_course_reviews", {"reviews": [], "count": 0,
        "rate_count": 0, "rating_avg": 0, "community_url": ""})
    assert no_page["result"]["outcome"] == "empty"


def test_review_zero_with_samples():
    zero = result_entry("get_course_reviews", {"reviews": [], "count": 0,
        "rate_count": 2, "rating_avg": 0, "community_url": "https://example.org/p/1"})
    assert zero["result"]["outcome"] == "ok"


def curriculum(quota=3):
    electives = [{"course": {"code": code, "nameZh": code, "credits": 3}, "compulsory": False}
                 for code in ("A", "B")]
    return {"requireInfo": {"requiredCredits": quota}, "children": [
        {"name": "选修课", "requireInfo": {"requiredCredits": 3}, "planCourses": electives}]}


@pytest.mark.parametrize("quota", [3, 0, None])
def test_program_quota(quota):
    plan = get_my_program.invoke({"major": "合成专业", "personal_tree": curriculum(quota)})
    assert plan["totalCredits"] == quota
    assert plan["listed_credits"] == 6
    assert plan["modules"][0]["required_credits"] == 3


def test_program_card():
    plan = get_my_program.invoke({"major": "合成专业", "personal_tree": curriculum()})
    card = nodes._tool_to_structured([result_entry("get_my_program", plan)])[0]
    assert [row[card["columns"].index("性质")] for row in card["rows"]] == ["选修", "选修"]


def test_program_progress_separate_quota():
    tree = curriculum(7)
    tree["children"].append({"name": "必修课", "planCourses": [
        {"course": {"code": "C", "nameZh": "合成必修", "credits": 4}, "compulsory": True}]})
    progress = get_program_progress.invoke({"major": "合成专业", "personal_tree": tree})
    assert progress["taken_courses_known"] is False
    assert progress["credits_required"] == 4
    assert progress.get("graduation_required_credits") == 7


def test_clock_in_context(monkeypatch):
    monkeypatch.setattr("utils.semester_time.semester_now", lambda: datetime(2026, 12, 11, 0, 27, 55))
    model = Model([reply("想吃点什么？")])
    run(monkeypatch, model, {}, query="我饿了", chat_history=[
        {"role": "assistant", "content": "第二节课在 12:10 结束。"}])
    assert "00:27" in model.seen[0][0].content


def test_clock_direct_answer(monkeypatch):
    monkeypatch.setattr("utils.semester_time.semester_now", lambda: datetime(2026, 12, 11, 0, 27, 55))
    model = Model([reply("我没有时钟。")])
    result = run(monkeypatch, model, {}, query="真的中午吗现在几点了")
    assert "00:27" in result["answer"] and not result.get("tool_results")


def test_citation_orphan():
    text, _, _ = unified.resolve_turn_evidence("可以重新下载[1]。", [], [], [])
    assert text == "可以重新下载。"


def test_citation_literals():
    example = "保留 x[1]、`[1]`、[1](https://example.org) 和 a < b。"
    assert unified.resolve_turn_evidence(example, [], [], [])[0] == example


@pytest.mark.parametrize("force,marker", [(False, ""), (True, "【W1】")],
                         ids=["automatic", "wrong-school-cited"])
def test_policy_wrong_school(monkeypatch, force, marker):
    def search(query: str) -> dict:
        return {"outcome": "ok", "sources": [
            {"source_id": "foreign", "title": "中国科学院大学人工智能学院推免细则",
             "domain": "ai.ucas.edu.cn", "display_url": "https://ai.ucas.edu.cn/example",
             "excerpt_kind": "page_excerpt", "excerpt": "中国科学院大学人工智能学院推免按综合成绩排名。"}]}

    deltas = []
    model = Model([reply("", ("search_web", {"query": "中国科大人工智能学院推免细则"})),
                   reply("中国科大人工智能学院推免加权平均分 85 分以上比较稳。" + marker)])
    result = run(monkeypatch, model, {}, query="中国科大人工智能专业保研一般要加权多少分",
                 force_web=force, public_search=search,
                 action_sink=lambda key, data=None: deltas.append(data["delta"]) if key == "answer_delta" else None)
    assert result["answer"].strip() and "85" not in result["answer"] + "".join(deltas)
    assert not result["web_sources"]


@pytest.mark.parametrize("source,expected", [("real", "empty"), ("stale_cache", "unavailable")])
def test_schedule_no_current_data(source, expected):
    entry = result_entry("query_daily_schedule", {"source": source, "courses": [], "count": 0})
    assert entry["result"]["outcome"] == expected


def test_schedule_source():
    entry = result_entry("query_daily_schedule", {"source": "stale_cache", "courses": [], "count": 0})
    assert not any(s["validity"] == "active" for s, _ in _tool_records([entry]))


@pytest.mark.parametrize("payload,code", [
    ({"code": "CATALOG_AUTH_REQUIRED", "error": "auth"}, "CATALOG_AUTH_REQUIRED"),
    ({"timetable": {"lessons": []}}, "CLASSROOM_INVALID_RESPONSE"),
    ({"timetable": {key: [] for key in course_tools._OCCUPANCY_KINDS}}, None),
])
def test_classroom_fail_closed(payload, code):
    class Api:
        def get_timetable(self, day):
            return payload
    table, failure = course_tools._classroom_timetable(Api(), "2026-12-06")
    if code is None:
        assert table is not None and failure is None
    else:
        assert table is None and failure[0] == code


def test_review_web_boundary(monkeypatch, tmp_path):
    """用本地替身记录搜索调用次数，禁用所有真实网络请求。"""
    received = []

    class Pipeline:
        async def retrieve(self, query, **kwargs):
            received.append(query)
            return {"outcome": "empty", "sources": []}

    q = "我选的课的评课社区平均分"
    model = Model([reply("", ("search_web", {"query": q})), reply("未查询。")])
    monkeypatch.setattr(unified, "create_llm", lambda **kw: model)
    monkeypatch.setattr(unified, "_build_tool_registry", lambda: {})

    async def scenario():
        manager, store = setup(tmp_path, LegacyQaRunner(public_pipeline=Pipeline()),
                               XIAOWO_WEB_SEARCH_ENABLED="true")
        try:
            created = await manager.create_run(principal=PRINCIPAL, question=q, mode="web", conversation_id=None)
            await asyncio.gather(*list(manager._tasks.values()))
            events = store.list_events(created["run_id"])
            assert events[-1]["type"] == "answer.completed"
            assert not received
            assert events[0]["data"]["effective_mode"] == "local"
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_program_module_is_not_root():
    module = curriculum()["children"][0]
    plan = get_my_program.invoke({"major": "合成专业", "personal_tree": module})
    assert plan["totalCredits"] is None


def test_program_false_string():
    tree = curriculum()
    tree["children"][0]["planCourses"][0]["compulsory"] = "false"
    plan = get_my_program.invoke({"major": "合成专业", "personal_tree": tree})
    assert plan["courses"][0]["required"] != "必修"


def test_clock_skip_cache():
    from types import SimpleNamespace
    assert not cache_policy.request_allows_cache(SimpleNamespace(question="几点了"))


@pytest.mark.parametrize("stage", ["semesters", "lessons"])
def test_schedule_decode_error(monkeypatch, stage):
    from types import SimpleNamespace
    from requests import Response
    from services.cas_client import CASClient

    calls = []

    def receive(url, **kwargs):
        step = "semesters" if "getSemesters" in url else "lessons"
        calls.append(step)
        response = Response()
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        if step == stage and calls.count(step) == 1:
            response.headers["Content-Type"] = "text/html"
            response._content = b"<html>synthetic</html>"
        elif step == "semesters":
            response._content = b'[{"id":701,"current":true}]'
        else:
            response._content = b'{"error":"synthetic"}'
        return response

    client = CASClient.__new__(CASClient)
    client._logged_in, client._student_data_id = True, 123
    client._session = SimpleNamespace(get=receive)
    monkeypatch.setattr(course_tools, "_OFFLINE", False)
    monkeypatch.setattr(course_tools, "_cas", lambda: client)
    monkeypatch.setattr("services.jw_session.current_client", lambda: client)
    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_current_semester=lambda: {"error": "auth"}))
    monkeypatch.setattr(course_tools, "_is_locked", lambda sid: False)
    monkeypatch.setattr(course_tools, "_local_courses_current_semester", lambda sid: {
        "courses": [], "source": "stale_cache", "semester": "", "message": "当前学期缓存缺失"})
    data = course_tools.query_daily_schedule.invoke({"date": "2026-12-14", "student_id": "synthetic"})
    assert calls[0] == "semesters" and ("lessons" in calls) == (stage == "lessons")
    assert result_entry("query_daily_schedule", data)["result"]["outcome"] == "unavailable"


def test_calendar_sunday_mapping():
    from datetime import date
    from utils.schedule_normalize import calendar_from_school, week_for_date
    school = calendar_from_school({"startDate": "2026-08-30", "endDate": "2027-01-15",
                                   "weekStartOnSunday": True})
    assert [week_for_date(date(2026, 12, d), school) for d in (5, 6, 7, 13)] == [14, 15, 15, 16]
    assert week_for_date(date(2027, 1, 5), school) == 19


def test_classroom_invalid_building():
    rows = {key: [] for key in course_tools._OCCUPANCY_KINDS}
    rows["lessons"] = [{"buildingCode": None}]

    class Api:
        def get_timetable(self, day):
            return {"timetable": rows}

    table, error = course_tools._classroom_timetable(Api(), "2026-12-06")
    assert table is None and error[0] == "CLASSROOM_INVALID_RESPONSE"
