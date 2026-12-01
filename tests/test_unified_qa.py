"""Behavioral contract for the report §9, using synthetic tools and model messages."""
import threading

import pytest
from langchain_core.messages import AIMessageChunk
from langchain_core.tools import tool


class Model:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.seen = []
        self.choices = []

    def bind_tools(self, tools, **kwargs):
        self.choices.append((tools, kwargs))
        return self

    def stream(self, messages):
        self.seen.append(list(messages))
        yield next(self.replies)


def reply(text="", *calls):
    return AIMessageChunk(content=text, tool_calls=[
        {"name": name, "args": args, "id": f"call-{i}", "type": "tool_call"}
        for i, (name, args) in enumerate(calls)
    ])


def state(**kwargs):
    return {"query": "查一下", "student_id": "", "user_profile": {},
            "chat_history": [], "tool_results": [], "candidates": [], "rounds": 0,
            **kwargs}


def run(monkeypatch, model, registry=None, **kwargs):
    from agents.qa import unified
    monkeypatch.setattr(unified, "create_llm", lambda **kw: model)
    if registry is not None:
        monkeypatch.setattr(unified, "_build_tool_registry", lambda: registry)
    return unified.run_agent(state(**kwargs))


def test_direct_answer_uses_original_question_history_and_one_model(monkeypatch):
    model = Model([reply("先吃点东西吧，想吃什么？")])
    result = run(monkeypatch, model, query="我饿了", chat_history=[{"role": "user", "content": "今晚还没吃饭"}])
    assert result["answer"] == "先吃点东西吧，想吃什么？"
    assert result["rounds"] == 0 and result["tool_results"] == []
    assert len(model.seen) == 1
    assert model.seen[0][-1].content == "我饿了"
    assert any(m.content == "今晚还没吃饭" for m in model.seen[0])


def test_system_prompt_requires_faq_for_broad_campus_procedures_and_dates_old_policy(monkeypatch):
    model = Model([reply("以查到的校内资料为准。")])
    run(monkeypatch, model, {}, query="毕业前有哪些必须注意的事？")
    system_prompt = model.seen[0][0].content
    assert any(all(word in line for word in ("本科科研入门", "毕业离校", "医保报销", "先调用 search_faq",
                                               "周次", "注销", "报销比例"))
               for line in system_prompt.splitlines())
    assert any(all(word in line for word in ("年度", "版本", "以最新官方通知为准", "现行"))
               for line in system_prompt.splitlines())
    assert any(all(word in line for word in ("无版本", "金额", "报销比例", "办理时限", "不要列出"))
               for line in system_prompt.splitlines())
    assert "逐字使用工具给出的完整 URL" in system_prompt


def test_two_batches_then_forced_answer_and_no_third_execution(monkeypatch):
    called = []
    @tool
    def lookup(key: str) -> dict:
        """Read a synthetic key."""
        called.append(key)
        return {"value": key, "outcome": "ok"}
    model = Model([reply("", ("lookup", {"key": "a"})),
                   reply("", ("lookup", {"key": "b"})), reply("已查到a和b。")])
    result = run(monkeypatch, model, {"lookup": lookup})
    assert called == ["a", "b"] and result["rounds"] == 2
    assert model.choices[-1][1]["tool_choice"] == "none"
    assert result["answer"] == "已查到a和b。"


def test_all_registered_tools_have_native_schemas_without_server_owned_fields():
    from agents.qa.unified import tool_schemas
    from agents.tool_registry import _build_tool_registry
    registry = _build_tool_registry()
    schemas = tool_schemas(registry, authenticated=True)
    assert {s["function"]["name"] for s in schemas} == set(registry)
    for schema in schemas:
        params = schema["function"]["parameters"]
        assert not ({"student_id", "personal_tree", "taken_courses"} & params["properties"].keys())
        assert set(params.get("required", [])) <= params["properties"].keys()


def test_model_receives_full_campus_platform_inventory_instructions(monkeypatch):
    model = Model([reply("以查到的校园平台为准。")])
    run(monkeypatch, model, query="中科大有哪些国家级实验室和全国重点实验室？")
    faculty_tool = next(schema["function"] for schema in model.choices[0][0]
                        if schema["function"]["name"] == "query_faculty_and_org")
    assert "省略 limit" in faculty_tool["description"]
    system_prompt = model.seen[0][0].content
    assert any("科研平台清单" in line and "逐条列出" in line and "org_units" in line
               for line in system_prompt.splitlines())


def test_anonymous_cannot_see_or_execute_personal_tool(monkeypatch):
    @tool
    def query_grade(student_id: str = "") -> dict:
        """Read grades."""
        pytest.fail("anonymous tool must not execute")
    model = Model([reply("", ("query_grade", {"student_id": "another"})), reply("请先登录。")])
    result = run(monkeypatch, model, {"query_grade": query_grade})
    assert not any(s["function"]["name"] == "query_grade" for s in model.choices[0][0])
    assert result["tool_results"][0]["result"]["outcome"] == "auth_required"


def test_authenticated_tool_uses_current_identity_not_model_identity(monkeypatch):
    got = []
    @tool
    def query_grade(student_id: str = "") -> dict:
        """Read grades."""
        got.append(student_id)
        return {"outcome": "empty", "grades": []}
    model = Model([reply("", ("query_grade", {"student_id": "forged"})), reply("暂无记录。")])
    run(monkeypatch, model, {"query_grade": query_grade}, student_id="current")
    assert got == ["current"]


@pytest.mark.parametrize("args", [{}, {"key": 5}, {"key": "x", "unexpected": True}])
def test_invalid_parameters_do_not_execute(monkeypatch, args):
    @tool
    def lookup(key: str) -> dict:
        """Read a synthetic key."""
        pytest.fail("invalid parameters must not execute")
    model = Model([reply("", ("lookup", args)), reply("请补充查询条件。")])
    result = run(monkeypatch, model, {"lookup": lookup})
    assert result["tool_results"][0]["result"]["outcome"] == "needs_input"


def test_repeated_action_is_not_executed_twice(monkeypatch):
    called = []
    @tool
    def lookup(key: str) -> dict:
        """Read a synthetic key."""
        called.append(key)
        return {"outcome": "empty"}
    model = Model([reply("", ("lookup", {"key": "a"})),
                   reply("", ("lookup", {"key": "a"})), reply("没有找到。")])
    run(monkeypatch, model, {"lookup": lookup})
    assert called == ["a"]


def test_cancel_during_model_prevents_tool_execution(monkeypatch):
    from agents.qa.unified import QaCancelled
    stop = threading.Event()
    @tool
    def lookup(key: str) -> dict:
        """Read a synthetic key."""
        pytest.fail("cancelled tool must not execute")
    class CancelModel(Model):
        def stream(self, messages):
            stop.set()
            yield reply("", ("lookup", {"key": "a"}))
    with pytest.raises(QaCancelled):
        run(monkeypatch, CancelModel([]), {"lookup": lookup}, cancel_event=stop)


def test_cancel_during_tool_prevents_next_model_call(monkeypatch):
    from agents.qa.unified import QaCancelled
    stop = threading.Event()
    @tool
    def lookup(key: str) -> dict:
        """Read a synthetic key."""
        stop.set()
        return {"outcome": "ok"}
    model = Model([reply("", ("lookup", {"key": "a"}))])
    with pytest.raises(QaCancelled):
        run(monkeypatch, model, {"lookup": lookup}, cancel_event=stop)
    assert len(model.seen) == 1


def test_knowledge_lookup_is_lazy_and_only_matched_citations_are_used(monkeypatch):
    calls = []
    def search(query):
        calls.append(query)
        return {"found": True, "results": [{"id": "a", "content": "带校园卡", "source": "办事指南", "score": .9}]}
    model = Model([reply("", ("search_faq", {"query": "补卡"})), reply("需带校园卡。【K1】")])
    result = run(monkeypatch, model, knowledge_search=search)
    assert calls == ["补卡"]
    assert result["candidates_found"] is True and len(result["candidates"]) == 1


def test_campus_service_verification_rule_reaches_model(monkeypatch):
    model = Model([reply("请稍等，我先查询校内资料。")])
    run(monkeypatch, model, query="科大宿舍水管坏了想在微信上保修，公众号和菜单咋找？")
    prompt = next(message.content for message in model.seen[0] if message.type == "system")
    rule = next((line for line in prompt.splitlines() if "优先调用 search_faq 查库核实" in line), "")
    assert "报修" in rule and "菜单入口" in rule and "不得凭通用记忆直接作答" in rule


def test_no_retrieval_for_greeting(monkeypatch):
    result = run(monkeypatch, Model([reply("你好！")]), query="你好",
                 knowledge_search=lambda q: pytest.fail("eager retrieval"))
    assert result["answer"] == "你好！"


def test_known_unavailable_tool_not_retried_with_different_args(monkeypatch):
    called = []
    @tool
    def lookup(key: str) -> dict:
        """Read a synthetic key."""
        called.append(key)
        return {"outcome": "unavailable", "retryable": False}
    model = Model([reply("", ("lookup", {"key": "a"})),
                   reply("", ("lookup", {"key": "b"})), reply("接口暂不可用。")])
    run(monkeypatch, model, {"lookup": lookup})
    assert called == ["a"]


def test_model_cannot_send_personal_result_to_web_next_round(monkeypatch):
    @tool
    def query_grade(student_id: str = "") -> dict:
        """Read grades."""
        return {"outcome": "ok", "grades": [{"course": "合成课程", "score": 87}], "scope": "account"}
    def search(query: str) -> dict:
        pytest.fail("private result escaped")
    model = Model([reply("", ("query_grade", {})),
                   reply("", ("search_web", {"query": "合成课程87分"})), reply("已保留成绩。")])
    result = run(monkeypatch, model, {"query_grade": query_grade}, student_id="current", public_search=search)
    assert result["tool_results"][-1]["result"]["outcome"] == "unsupported"


def test_personally_enriched_program_without_scope_is_private(monkeypatch):
    from agents.qa import nodes
    monkeypatch.setattr(nodes, "_enrich_program_args", lambda *a, **kw: None)
    @tool
    def get_program_progress(major: str, grade: str = "") -> dict:
        """Read program progress."""
        return {"source": "personal", "taken_courses_known": True, "completed_credits": 73}
    def search(query: str) -> dict:
        pytest.fail("personal program escaped")
    model = Model([reply("", ("get_program_progress", {"major": "数学"})),
                   reply("", ("search_web", {"query": "已修73学分"})), reply("已保留进度。")])
    result = run(monkeypatch, model, {"get_program_progress": get_program_progress}, student_id="current",
                 user_profile={"major": "数学"}, public_search=search)
    assert result["tool_results"][-1]["result"]["outcome"] == "unsupported"


def test_unsolicited_write_is_rejected(monkeypatch):
    @tool
    def add_event(student_id: str, title: str, start_time: str, end_time: str) -> dict:
        """Write an event."""
        pytest.fail("unsolicited write")
    model = Model([reply("", ("add_event", {"title": "考试", "start_time": "2026-11-18 08:00", "end_time": "2026-11-18 09:00"})), reply("明天有考试。")])
    result = run(monkeypatch, model, {"add_event": add_event}, student_id="current", query="明天有考试吗")
    assert result["tool_results"][0]["result"]["outcome"] == "needs_input"


@pytest.mark.parametrize("question", ["不要导入课表，只告诉我如何操作", "如何导入课表？", "先别帮我导入课表"])
def test_import_requires_positive_execution_request(monkeypatch, question):
    @tool
    def import_schedule(student_id: str) -> dict:
        """Import schedule."""
        pytest.fail("write was not requested")
    model = Model([reply("", ("import_schedule", {})), reply("可以通过日程页面导入。")])
    result = run(monkeypatch, model, {"import_schedule": import_schedule}, student_id="current", query=question)
    assert result["tool_results"][0]["result"]["outcome"] == "needs_input"


def test_add_event_missing_user_time_does_not_accept_model_invention(monkeypatch):
    @tool
    def add_event(student_id: str, title: str, start_time: str, end_time: str) -> dict:
        """Write an event."""
        pytest.fail("time was invented")
    model = Model([reply("", ("add_event", {"title": "讨论", "start_time": "2026-11-18T15:00:00", "end_time": "2026-11-18T16:00:00"})), reply("安排在哪天几点？")])
    result = run(monkeypatch, model, {"add_event": add_event}, student_id="current", query="帮我添加一个日程")
    assert result["tool_results"][0]["result"]["outcome"] == "needs_input"


@pytest.mark.parametrize("result,outcome", [
    ({"source": "locked", "grades": [], "message": "请重新登录"}, "auth_required"),
    ({"source": "unavailable", "grades": [], "error_code": "JW_UNAVAILABLE"}, "unavailable"),
])
def test_legacy_tool_failures_keep_terminal_outcome(result, outcome):
    from agents.qa.unified import _normalize_result
    assert _normalize_result({"tool": "query_grade", "status": "done", "result": result})["result"]["outcome"] == outcome


def test_public_search_can_use_second_batch(monkeypatch):
    queries = []
    def search(query: str) -> dict:
        queries.append(query)
        return {"outcome": "empty", "sources": [], "scope": "public"}
    model = Model([reply("", ("search_web", {"query": "科大通知"})),
                   reply("", ("search_web", {"query": "中国科学技术大学通知"})), reply("未找到。")])
    run(monkeypatch, model, {}, public_search=search)
    assert len(queries) == 2


def test_large_result_keeps_data_but_bounds_model_context(monkeypatch):
    @tool
    def lookup(key: str) -> dict:
        """Read synthetic data."""
        return {"outcome": "ok", "items": ["数据" * 1000] * 100}
    model = Model([reply("", ("lookup", {"key": "a"})), reply("已获取。")])
    result = run(monkeypatch, model, {"lookup": lookup})
    assert len(result["tool_results"][0]["result"]["items"]) == 100
    message = model.seen[-1][-1].content
    assert len(message) <= 18000 and "model_context_truncated" in message


@pytest.mark.parametrize("tool_name", ["get_day_view", "get_week_view", "query_schedule", "check_course_conflict"])
def test_recommendation_boundary_applies_before_recommend_tool_selected(monkeypatch, tool_name):
    def read(student_id: str = "") -> dict:
        pytest.fail("recommendation must not read timetable")
    from langchain_core.tools import StructuredTool
    registry = {tool_name: StructuredTool.from_function(read, name=tool_name, description="Read schedule")}
    model = Model([reply("", (tool_name, {})), reply("推荐不核查课表冲突。")])
    result = run(monkeypatch, model, registry, student_id="current", query="推荐几门和课表不冲突的课程")
    assert result["tool_results"][0]["result"]["outcome"] == "unsupported"


def test_cold_graph_initializes_database_without_loading_vector_index(monkeypatch, tmp_path):
    from agents.qa import graph
    from services.service_container import ServiceContainer
    import config
    container = ServiceContainer()
    monkeypatch.setattr(container, "_db", None)
    monkeypatch.setattr(container, "_faq_store", None)
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "cold.db")
    class Graph:
        def invoke(self, initial):
            assert container.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 0
            assert container._faq_store is None
            return {**initial, "answer": "数据库可用"}
    monkeypatch.setattr(graph, "_get_graph", lambda: Graph())
    result = graph.run_qa("查看日程")
    assert result["answer"] == "数据库可用" and not result.get("error")


def test_cancel_during_schedule_read_prevents_actual_event_write(monkeypatch):
    from services.session_ctx import set_qa_cancel_event, reset_qa_cancel_event, QaCancelled
    from tools import schedule_tools, course_tools
    stop = threading.Event()
    def read(*args):
        stop.set()
        return {"conflicts": []}
    monkeypatch.setattr(schedule_tools, "_check_conflicts", read)
    monkeypatch.setattr(course_tools, "_is_locked", lambda sid: False)
    monkeypatch.setattr(schedule_tools, "_db", lambda: pytest.fail("cancelled operation reached database"))
    token = set_qa_cancel_event(stop)
    try:
        with pytest.raises(QaCancelled):
            schedule_tools.add_event.invoke({"student_id": "synthetic", "title": "讨论", "start_time": "2026-11-18T15:00:00", "end_time": "2026-11-18T16:00:00"})
    finally:
        reset_qa_cancel_event(token)


def test_retrieve_marks_new_match_and_caps_queries(monkeypatch):
    from agents.qa import nodes
    seen = []
    class Store:
        def search(self, query, **kw):
            seen.append(query)
            return {"found": True, "results": [{"id": query, "score": .9}]}
    monkeypatch.setattr(nodes, "_get_faq_store", lambda: Store())
    result = nodes.act(state(decision="retrieve", retrieve_query="a", sub_queries=["b", "c", "d"]))
    assert result["candidates_found"] is True and seen == ["a", "b", "c"]
