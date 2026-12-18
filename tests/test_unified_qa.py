"""Behavioral contract for the report §9, using synthetic tools and model messages."""
import json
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


def test_room_schedule_is_delivered_with_details_and_official_link(monkeypatch):
    from types import SimpleNamespace
    from tools import course_tools

    timetable = {key: [] for key in ("lessons", "tmpLessons", "roomOccupies", "exams", "makeupExams", "tmpExams")}
    timetable["lessons"] = [{"buildingCode": 2, "classroomName": "2502", "courseName": "近代物理",
                             "teachers": "张老师", "start": "14:00", "end": "15:35"}]
    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_timetable=lambda day: {"timetable": timetable},
        get_classrooms=lambda: {"rooms": [{"buildingCode": 2, "cn": name} for name in ["2502", "2503"]]},
    ))
    model = Model([reply("", ("find_empty_room", {"building": "2502", "time_desc": "今天"})),
                   reply("查询已完成。")])
    result = run(monkeypatch, model, {"find_empty_room": course_tools.find_empty_room}, query="今天2502教室的安排")
    text = result["answer"]
    assert "近代物理" in text and "张老师" in text and "14:00" in text and "15:35" in text
    assert "07:50-14:00" in text and "15:35-21:55" in text and "2503" in text
    assert "[学校公开教室查询](https://catalog.ustc.edu.cn/query/classroom)" in text
    assert "排课无占用不等于教室已开放" in text
    assert result["structured"][0]["rows"] == [["14:00-15:35", "课程", "近代物理", "张老师"]]
    assert result["structured"][1]["rows"] == [["07:50-14:00"], ["15:35-21:55"]]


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


@pytest.mark.parametrize("required", [
    ("食堂", "校车", "快递", "场馆", "教学楼位置", "优先调用 search_faq", "不得凭通用记忆"),
    ("search_faq", "query_faculty_and_org", "search_campus_notices", "部分字段",
     "实验室", "科研项目", "校区", "下一轮", "必须", "search_web", "如实说明"),
    ("search_faq", "入口链接", "具体人名", "电话", "邮箱", "办公地点", "下一轮", "search_web",
     "直接给我联系方式", "不可直接拒答"),
])
def test_system_prompt_requires_facility_lookup_and_web_followup_for_partial_hits(required):
    from agents.qa.unified import PROMPT

    assert any(all(term in line for term in required) for line in PROMPT.splitlines())


def test_new_campus_scope_uses_this_turns_evidence(monkeypatch):
    def search(query: str):
        return {"found": True, "results": [{"id": "new", "content": "乙校区设有服务点乙。", "score": .9}]}

    prior = "甲校区设有服务点甲。[1]"
    model = Model([reply("", ("search_faq", {"query": "乙校区 快递服务点"})),
                   reply("乙校区设有服务点乙。【K1】")])
    result = run(monkeypatch, model, {}, query="乙校区呢？", knowledge_search=search,
                 chat_history=[{"role": "user", "content": "甲校区有哪些快递服务点？"},
                               {"role": "assistant", "content": prior}])
    system, _, history, current = model.seen[0]
    assert current.content == "乙校区呢？"
    assert history.content.startswith("【历史答复") and prior in history.content
    assert any(all(term in line for term in ("追问", "新校区", "服务主题", "本轮", "search_faq"))
               for line in system.content.splitlines())
    assert "上轮的来源编号" in system.content and "当前是否营业" in system.content
    assert "[1]" not in result["answer"] and [row["id"] for row in result["candidates"]] == ["new"]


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
    assert model.choices[0][1]["tool_choice"] == "auto"


def test_force_web_requires_search_first_and_allows_faq_next(monkeypatch):
    model = Model([
        reply("", ("search_web", {"query": "中国科学技术大学 大创项目 申报条件"})),
        reply("", ("search_faq", {"query": "大创项目 申报流程"})),
        reply("未找到当年的申报通知。"),
    ])
    result = run(monkeypatch, model, {}, force_web=True, query="再查一次",
                 chat_history=[{"role": "user", "content": "中科大大创项目怎么申报？"}],
                 public_search=lambda query: {"outcome": "empty", "sources": []},
                 knowledge_search=lambda query: {"found": False, "results": []})

    assert [kwargs["tool_choice"] for _, kwargs in model.choices] == [
        {"type": "function", "function": {"name": "search_web"}}, "auto", "none",
    ]
    assert [(entry["tool"], entry["result"]["outcome"]) for entry in result["tool_results"]] == [
        ("search_web", "empty"), ("search_faq", "empty"),
    ]


@pytest.mark.parametrize("question,previous,area", [
    ("我饿了，东区有哪些食堂", [], "东区"),
    ("西区呢", ["我饿了，东区有哪些食堂"], "西区"),
    ("中区呢", ["我饿了，东区有哪些食堂", "西区呢"], "中区"),
    ("校内食堂在哪里？", [], "校内"),
])
def test_campus_dining_retrieves_before_answering(monkeypatch, question, previous, area):
    queries = []

    def search(query: str):
        queries.append(query)
        return {"found": True, "results": [{"id": area, "content": "本轮食堂名录。", "score": .9}]}

    class DiningModel(Model):
        def stream(self, messages):
            if len(self.choices) == 1:
                if self.choices[0][1]["tool_choice"] == {"type": "function", "function": {"name": "search_faq"}}:
                    yield reply("", ("search_faq", {"query": area + " 食堂"}))
                else:
                    yield reply("凭印象猜测食堂名称。")
            else:
                yield reply("本轮食堂名录。【K1】")

    model = DiningModel([])
    history = [message for text in previous for message in (
        {"role": "user", "content": text}, {"role": "assistant", "content": "上一校区的食堂名录。"},
    )]
    result = run(monkeypatch, model, {}, query=question, chat_history=history, knowledge_search=search)
    assert queries == [area + " 食堂"]
    assert [row["tool"] for row in result["tool_results"]] == ["search_faq"]
    assert [row["id"] for row in result["candidates"]] == [area]
    assert model.choices[1][1]["tool_choice"] == "auto"


@pytest.mark.parametrize("question,previous,force_web,expected", [
    ("东区有哪些食堂？", [], True, {"type": "function", "function": {"name": "search_web"}}),
    ("西区呢", ["东区有哪些食堂？", "东区有哪些球馆？"], False, "auto"),
    ("北京大学东区有哪些食堂？", [], False, "auto"),
    ("今天我在东区食堂吃了午饭", [], False, "auto"),
    ("不要查询，东区有哪些食堂？", [], False, "auto"),
])
def test_dining_choice_respects_mode_and_current_topic(monkeypatch, question, previous, force_web, expected):
    model = Model([reply("收到。")])
    run(monkeypatch, model, {}, query=question, force_web=force_web, knowledge_search=lambda query: {},
        public_search=lambda query: {}, chat_history=[{"role": "user", "content": text} for text in previous])
    assert model.choices[0][1]["tool_choice"] == expected


def test_temporary_dining_notices_need_matching_dates_to_override_regular_hours():
    from agents.qa.unified import PROMPT

    assert any(all(term in line for term in ("常规", "临时", "有效", "未列", "不能"))
               for line in PROMPT.splitlines())


def test_force_web_does_not_require_search_for_private_question(monkeypatch):
    model = Model([reply("请先登录查看成绩。")])
    result = run(monkeypatch, model, force_web=True, query="我的成绩是多少？", public_search=None)

    schemas, kwargs = model.choices[0]
    assert "search_web" not in {schema["function"]["name"] for schema in schemas}
    assert kwargs["tool_choice"] == "auto"
    assert result["answer"] == "请先登录查看成绩。"
    assert result["tool_results"] == [] and not result.get("error")


def test_large_result_keeps_data_but_bounds_model_context(monkeypatch):
    @tool
    def lookup(key: str) -> dict:
        """Read synthetic data."""
        return {"outcome": "ok", "items": ["数据" * 1000] * 100}
    model = Model([reply("", ("lookup", {"key": "a"})), reply("已获取。")])
    result = run(monkeypatch, model, {"lookup": lookup})
    assert len(result["tool_results"][0]["result"]["items"]) == 100
    message = model.seen[-1][-1].content
    assert len(message) <= 18000 and json.loads(message)["仅提供摘要"] is True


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


def test_ascii_citations_only_select_returned_sources_in_prose(monkeypatch):
    def search(query: str) -> dict:
        return {"outcome": "ok", "sources": [{"source_id": "lab"}, {"source_id": "college"}]}

    def faq(query: str) -> dict:
        return {"found": True, "results": [{"id": "local"}]}

    model = Model([reply("", ("search_web", {"query": "实验室"}), ("search_faq", {"query": "教师"})),
                   reply("项目[W2][K1]。无效[W9][官方库]。示例 `[W1]`，索引 x[1]，链接 [W1](https://example.org)。")])
    result = run(monkeypatch, model, {}, public_search=search, knowledge_search=faq)
    assert [row["source_id"] for row in result["web_sources"]] == ["college"]
    assert [row["id"] for row in result["candidates"]] == ["local"]
    assert result["answer"] == "项目【W2】【K1】。无效。示例 `[W1]`，索引 x[1]，链接 [W1](https://example.org)。"


def test_literal_source_url_selects_matching_chunk_and_preserves_markdown(monkeypatch):
    url = "https://ysjt.ustc.edu.cn/18042/list.htm"
    other = "https://example.org/project"
    def lookup(query: str) -> dict:
        return {"found": True, "results": [
            {"id": "east", "source": url, "content": "东区设美食广场和东苑餐厅", "score": .9},
            {"id": "west", "source": url, "content": "西区有西苑餐厅和芳华餐厅", "score": .7},
        ]}
    def search(query: str) -> dict:
        return {"sources": [{"source_id": "project", "display_url": other, "excerpt": "项目申报信息"}]}
    cases = [
        (f"西区可去芳华餐厅、西苑餐厅。来源：{url}", ["west"], [], f"{url}【K2】"),
        (f"东区选东苑餐厅和美食广场。[饮食集团]({url})", ["east"], [], f"]({url})【K1】"),
        (f"另有[项目]({other})。", [], ["project"], f"]({other})【W1】"),
        (f"参考 <{other}>。", [], ["project"], f"<{other}>【W1】"),
        (f"[{url}](https://example.net/other) 及 https://example.net/?next={other}", [], [], None),
        (f"西苑餐厅可就餐【K2】。来源：{url}", ["west"], [], f"【K2】。来源：{url}"),
        (f"请查 {url}x 和 {url}?extra=1，以及 `{url}`。", [], [], None),
        ("项目【W1，第三方转载的申报清单，非官方立项确认】。", [], ["project"], "第三方转载的申报清单，非官方立项确认"),
    ]
    for answer, chunks, web, expected in cases:
        model = Model([reply("", ("search_faq", {"query": "食堂"}), ("search_web", {"query": "项目"})), reply(answer)])
        result = run(monkeypatch, model, {}, knowledge_search=lookup, public_search=search)
        assert [r["id"] for r in result["candidates"]] == chunks
        assert [r["source_id"] for r in result["web_sources"]] == web
        if expected:
            assert expected in result["answer"]
        else:
            assert result["answer"] == answer


@pytest.mark.parametrize("answer,expected", [
    ("中国天气网预计阴天，中央气象台预报晴天，两家预报存在差异。", ["cloud", "sun"]),
    ("受冷空气影响，请备好防风衣物。", ["sun"]),
    ("未检索到可核实的天气数据，无法回答。", []),
    ("抱歉，我不能协助该请求。", []),
    ("本次未采用搜索结果。", []),
])
def test_weather_cards_recovered_from_current_search(monkeypatch, answer, expected):
    def search(query: str) -> dict:
        return {"sources": [
            {"source_id": "other", "title": "新闻目录", "excerpt_kind": "link_only"},
            {"source_id": "cloud", "title": "合肥天气预报 - 中国天气网", "excerpt": "预计阴天。"},
            {"source_id": "sun", "institution": "中央气象台", "excerpt": "晴，有风。", "level": "official_primary"},
        ]}
    model = Model([reply("", ("search_web", {"query": "合肥天气"})), reply(answer)])
    result = run(monkeypatch, model, {}, query="今天合肥天气", public_search=search)
    assert [row["source_id"] for row in result["web_sources"]] == expected
    assert all(row["citation_marker"] in result["answer"] for row in result["web_sources"])
    if not expected:
        assert result["answer"] == answer


def test_prompt_requires_statement_citations_pdf_roles_and_temporary_notice_scope():
    from agents.qa.unified import PROMPT

    for terms in [("句末", "【W数字】", "【K数字】", "机构名"),
                  ("天气", "分歧"), ("指导教师", "负责人", "表头"),
                  ("拟立项", "在研", "结题"), ("窗口", "生效日期", "常规供餐表")]:
        assert any(all(term in line for term in terms) for line in PROMPT.splitlines())


@pytest.mark.parametrize("old_marker", ["【W4】", "[4]"])
def test_continuation_preserves_last_paragraph_and_only_referenced_public_cards(monkeypatch, old_marker):
    carried = [
        {"source_id": f"src{i}", "citation_marker": f"【{marker}】", "citation": i,
         "title": f"标题{i}", "display_url": f"https://example.org/old/{i}", "excerpt": f"摘录{i}"}
        for i, marker in [(2, "K2"), (4, "W4")]
    ]
    old = "开头内容" * 1_500 + "保留六千字的开头" + "后文" * 2_600 + "末段断点"
    model = Model([reply("", ("search_web", {"query": "补充新动态"})), reply(f"接着介绍旧资料{old_marker}和进展【W5】。")])
    def search(query: str) -> dict:
        return {"sources": [{"source_id": "new", "title": "新资料", "excerpt": "进展"}]}

    result = run(monkeypatch, model, {}, query="请从刚才的回答截断处继续往下写", force_web=True,
                 public_search=search, chat_history=[{"role": "assistant", "continuation": True,
                     "content": old, "previous_public_sources": carried}])
    prior = model.seen[0][1].content
    for term in ("末段断点", "后文" * 2000, "上一轮已核验公开来源摘要", "【K2】", "https://example.org/old/4", "摘录4"):
        assert term in prior
    assert len(prior) < 10_000
    assert model.choices[0][1]["tool_choice"] == "auto"
    assert [(s["source_id"], s["citation_marker"]) for s in result["web_sources"]] == [
        ("src4", "【W4】"), ("new", "【W5】")]
    assert result["answer"] == "接着介绍旧资料【W4】和进展【W5】。"


@pytest.mark.parametrize("reference", ["【W4，部分时段未覆盖】", "[4]（部分时段未覆盖）"])
def test_continuation_with_cited_web_evidence_skips_unrelated_new_search(monkeypatch, reference):
    previous = {"source_id": "weather", "citation_marker": "【W4】", "citation": 4,
                "title": "天气观察记录", "display_url": "https://example.org/weather", "excerpt": "多云。"}

    def search(query: str) -> dict:
        return {"sources": [{"source_id": "calendar", "title": "校历", "institution": "研究中心", "excerpt": "春季开学。"}]}

    model = Model([reply("", ("search_web", {"query": "补充预报"})), reply(f"据研究中心的观测记录{reference}。")])
    history = [{"role": "assistant", "continuation": True, "content": "之前的材料见[4]。",
                "previous_public_sources": [previous]}]
    result = run(monkeypatch, model, {}, query="继续生成", public_search=search, chat_history=history)
    assert [source["source_id"] for source in result["web_sources"]] == ["weather"]
    assert result["answer"] == "据研究中心的观测记录【W4】（部分时段未覆盖）。"

    import asyncio
    from dataclasses import replace
    from tests.web.test_legacy_runner import _request
    from xiaowo_web.chat.runner import LegacyQaRunner

    runner = LegacyQaRunner(lambda *args, **kwargs: result)
    try:
        delivered = asyncio.run(runner.run(replace(_request(), question="继续生成", chat_history=history)))
        assert delivered.markdown == "据研究中心的观测记录[4]（部分时段未覆盖）。"
        assert [(row["source_id"], row["citation"]) for row in delivered.sources] == [("weather", 4)]
    finally:
        runner.close()


@pytest.mark.parametrize("topic,followup,batch_has_faq,require_second_faq", [
    (["我饿了，东区有哪些食堂", "西区呢", "中区呢"], "错误", False, True),
    (["校内食堂在哪里？"], "错了！", True, False),
    (["中区夜餐部的常规午餐几点开始？"], "请再核实一下", False, True),
    (["东区有哪些食堂？", "Python 3.13 有什么变化？"], "错误", False, False),
    (["东区有哪些食堂？"], "今天合肥天气如何？", False, False),
])
def test_web_dining_correction_checks_fresh_regular_schedule_once(
    monkeypatch, topic, followup, batch_has_faq, require_second_faq,
):
    web_call = ("search_web", {"query": "中国科学技术大学 中区食堂 营业安排"})
    faq_call = ("search_faq", {"query": "中区 食堂 夜餐部 常规供餐 午餐"})
    first_batch = [web_call, faq_call] if batch_has_faq else [web_call]
    lookup = {"type": "function", "function": {"name": "search_faq"}}

    class DiningCorrectionModel(Model):
        def stream(self, messages):
            self.seen.append(list(messages))
            if len(self.choices) == 1:
                yield reply("", *first_batch)
            elif self.choices[-1][1]["tool_choice"] == lookup:
                yield reply("", faq_call)
            else:
                yield reply("夜餐部常规供应午餐。【K1】" if require_second_faq or batch_has_faq else "已核查。")

    model = DiningCorrectionModel([])
    history = [item for question in topic for item in (
        {"role": "user", "content": question}, {"role": "assistant", "content": "上轮回答。"}
    )]
    result = run(monkeypatch, model, {}, query=followup, force_web=True, chat_history=history,
                 public_search=lambda query: {"sources": [{"source_id": "holiday", "title": "假期部分窗口停业"}]},
                 knowledge_search=lambda query: {"found": True, "results": [
                     {"id": "regular", "content": "夜餐部常规供应午餐。"},
                 ]})
    choices = [opts["tool_choice"] for _, opts in model.choices]
    assert choices[0] == {"type": "function", "function": {"name": "search_web"}}
    assert choices[1:] == ([lookup, "none"] if require_second_faq else ["none"] if batch_has_faq else ["auto"])
    schemas_first, schemas_second = (model.choices[i][0] for i in range(2))
    offered_first = {schema["function"]["name"] for schema in schemas_first}
    if require_second_faq or batch_has_faq:
        assert offered_first == {"search_web"}
    else:
        assert offered_first == {"search_web", "search_faq"}
    if require_second_faq:
        assert {schema["function"]["name"] for schema in schemas_second} == {"search_faq"}
    if require_second_faq or batch_has_faq:
        assert [r["tool"] for r in result["tool_results"]].count("search_faq") == 1
        assert [r["id"] for r in result["candidates"]] == ["regular"]


def test_prompt_checks_regular_schedule_and_complete_table_rows_before_correcting():
    from agents.qa.unified import PROMPT

    for terms in [
        ("食堂", "纠错", "证据冲突", "认错"),
        ("午餐", "常规", "本轮", "起止时间"),
        ("search_snippet", "<td>", "省略", "表头", "目标行", "角色"),
        ("PDF 文件第 N 页", "物理页序", "印刷页码", "封面"),
        ("近期项目", "中性标题", "各条", "在研"),
    ]:
        assert any(all(term in line for term in terms) for line in PROMPT.splitlines())


def test_web_dining_correction_handles_provider_returning_faq_before_requested_web(monkeypatch):
    faq_call = ("search_faq", {"query": "中区食堂 夜餐部 常规供餐"})
    web_call = ("search_web", {"query": "中国科学技术大学 中区夜餐部 近期调整"})
    class FaqFirst(Model):
        def stream(self, messages):
            if len(self.choices) == 1:
                # Observed on the native endpoint even with explicit tool_choice.
                yield reply("", faq_call)
            elif self.choices[-1][1]["tool_choice"] == {"type": "function", "function": {"name": "search_web"}}:
                yield reply("", web_call)
            else:
                yield reply("夜餐部常规供应午餐。【K1】")

    model = FaqFirst([])
    result = run(monkeypatch, model, {}, query="错误", force_web=True,
                 chat_history=[{"role": "user", "content": "中区有哪些食堂？"}],
                 public_search=lambda query: {"sources": []},
                 knowledge_search=lambda query: {"found": True, "results": [{"content": "夜餐部常规供应午餐。"}]})
    for schemas, kwargs in model.choices[:2]:
        assert [s["function"]["name"] for s in schemas] == ["search_web"]
        assert kwargs["tool_choice"] == {"type": "function", "function": {"name": "search_web"}}
    assert [row["tool"] for row in result["tool_results"]] == ["search_faq", "search_web"]
    assert model.choices[-1][1]["tool_choice"] == "none"


@pytest.mark.parametrize("variation,show", [
    ("blended", True), ("already_attributed", False), ("inline_attribution", False),
    ("stale_date", False), ("other_city", False), ("same_publisher", False),
    ("no_weather_data", False), ("malformed_url", False), ("private", False), ("tomorrow", False), ("weather_history", False),
    ("refusal", False), ("truncated", False), ("continuation", False),
])
def test_complete_today_weather_compares_two_dated_station_snippets(monkeypatch, variation, show):
    from agents.qa import nodes

    monkeypatch.setattr(nodes, "_current_date_text", lambda: "2032年06月03日")
    first = {"source_id": "a", "title": "【江城市今天天气】", "display_url": "https://daily.alpha.example/weather",
             "excerpt_kind": "search_snippet",
             "excerpt": "江城市，示例省\n2032年06月03日\n## 今天白天\n阵雨 24°\n## 今天夜间\n雾 16°"}
    second = {"source_id": "b", "title": "江城市天气预报", "display_url": "https://live.beta.example/city",
              "excerpt_kind": "search_snippet",
              "excerpt": "2032-06-03 21:25\n17°\n霾\n今晚晴。明天多云。"}
    question = "今天江城天气怎么样？"
    answer = "白天有雨，晚上可能有雾或晴，预报略有差异。【W1】【W2】"
    history = []
    if variation == "stale_date":
        second["excerpt"] = second["excerpt"].replace("2032-06-03", "2032-06-02")
    if variation == "same_publisher":
        second["display_url"] = "https://hourly.alpha.example/forecast"
    if variation == "malformed_url":
        second["display_url"] = "https://[invalid/path"
    if variation == "private":
        second["scope"] = "account"
    if variation == "other_city":
        second["title"] = "山城天气预报"
    if variation == "no_weather_data":
        second["excerpt"] = "2032-06-03 21:25\n[今晚晴](https://example.org/wiki)\n天气百科 导航"
    if variation == "already_attributed":
        answer = "甲站今晚有雾。【W1】乙站今晚晴。【W2】"
    if variation == "inline_attribution":
        answer = "甲站预报今晚雾【W1】，乙站预报今晚晴【W2】。"
    if variation == "tomorrow":
        question = "江城明天天气如何？"
    if variation == "weather_history":
        question = "江城天气预报简史是什么？"
    if variation == "refusal":
        answer = "没有可用的天气数据，无法核实是否有雨。"
    if variation == "continuation":
        question = "继续生成"
        history = [{"role": "assistant", "content": "江城天气", "continuation": True}]
    last = reply(answer)
    if variation == "truncated":
        last.response_metadata["finish_reason"] = "length"
    model = Model([reply("", ("search_web", {"query": "江城天气"})), last])
    result = run(monkeypatch, model, {}, query=question, chat_history=history,
                 public_search=lambda query: {"sources": [first, second]})
    if show:
        separate = result["answer"].splitlines()[-2:]
        assert len(separate) == 2
        assert all(term in separate[0] for term in ("alpha.example", "江城", "2032年06月03日", "今天白天", "阵雨 24°", "今天夜间", "雾 16°", "【W1】"))
        assert all(term in separate[1] for term in ("beta.example", "江城", "2032-06-03 21:25", "今晚晴", "【W2】"))
        assert "明天多云" not in separate[1]
    else:
        assert result["answer"] == answer


def test_web_recheck_executes_ignored_tool_choice_without_showing_unchecked_draft(monkeypatch):
    queries, deltas = [], []

    def search(query: str):
        queries.append(query)
        return {"outcome": "empty", "sources": []}

    def record(event, payload=None):
        if event == "answer_delta":
            deltas.append(payload["delta"])

    model = Model([reply("未经查证的断言。"), reply("假定已经核实。")])
    result = run(monkeypatch, model, {}, query="校园图书馆最新通知", force_web=True,
                 public_search=search, action_sink=record)
    assert queries == ["校园图书馆最新通知"]
    assert result["answer"] == "本次未取得可用于联网核实的公开来源。"
    assert result["answer"] in result["limitations"]
    assert not deltas


@pytest.mark.parametrize("sources,answer", [
    ([{"excerpt_kind": "link_only", "excerpt": "示例通知标题"}], "我已核实，服务台到十点。【W1】"),
    ([{"excerpt_kind": "page_excerpt", "excerpt": "  "}], "我已核实，服务台到十点。【W1】"),
    ([{"excerpt_kind": "page_excerpt", "excerpt": "示例服务台开放至八点。"}], "我已核实，服务台到十点。"),
    ([{"excerpt_kind": "link_only", "excerpt": "通知"},
      {"excerpt_kind": "search_snippet", "excerpt": "示例服务台开放至八点。"}], "我已核实，服务台到十点。【W1】"),
])
def test_web_recheck_requires_explicit_citation_to_a_usable_excerpt(monkeypatch, sources, answer):
    deltas = []
    model = Model([reply("", ("search_web", {"query": "示例服务时间"})), reply(answer)])
    result = run(monkeypatch, model, {}, query="示例服务时间", force_web=True,
                 public_search=lambda query: {"outcome": "partial", "sources": sources},
                 action_sink=lambda event, payload=None: deltas.append(payload["delta"]) if event == "answer_delta" else None)
    assert "联网核实" in result["answer"] and result["answer"] in result["limitations"]
    assert "十点" not in result["answer"] and result["web_sources"] == []
    assert result["web_verification"] == "insufficient"
    assert not deltas


def test_continuation_without_prior_sources_keeps_streaming_and_can_suggest_fresh_references(monkeypatch):
    events = []
    model = Model([reply("", ("search_web", {"query": "示例服务时间"})), reply("服务台开放至八点。")])
    result = run(monkeypatch, model, {}, query="继续", force_web=True, chat_history=[
        {"role": "assistant", "content": "先介绍服务台。", "continuation": True}],
        public_search=lambda query: {"outcome": "ok", "sources": [
            {"source_id": "notice", "excerpt_kind": "search_snippet", "excerpt": "服务台开放至八点。"}]},
        action_sink=lambda event, payload=None: events.append((event, payload)))
    assert [row["source_id"] for row in result["web_sources"]] == ["notice"]
    assert "检索参考：【W1】" in result["answer"]
    assert "web_verification" not in result
    assert ("answer_delta", {"delta": "服务台开放至八点。"}) in events


def test_web_recheck_delivers_answer_with_an_explicitly_cited_fresh_excerpt(monkeypatch):
    events = []
    model = Model([reply("", ("search_web", {"query": "示例服务时间"})), reply("服务台开放至八点。【W2】")])
    result = run(monkeypatch, model, {}, query="示例服务时间", force_web=True,
                 public_search=lambda query: {"outcome": "partial", "sources": [
                     {"source_id": "link", "excerpt_kind": "link_only", "excerpt": ""},
                     {"source_id": "notice", "excerpt_kind": "search_snippet", "excerpt": "服务台开放至八点。"}]},
                 action_sink=lambda event, payload=None: events.append((event, payload)))
    assert result["answer"] == "服务台开放至八点。【W2】"
    assert result["web_verification"] == "cited"
    assert [row["source_id"] for row in result["web_sources"]] == ["notice"]
    assert not result.get("limitations")
    assert "".join(payload["delta"] for event, payload in events if event == "answer_delta") == result["answer"]
