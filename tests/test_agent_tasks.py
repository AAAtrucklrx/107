"""Synthetic event writes through the real QA tool loop."""
from datetime import date, datetime

import pytest
from langchain_core.tools import tool

from tests.test_unified_qa import Model, reply, run
from utils import semester_time, time_parser


@pytest.fixture(autouse=True)
def campus_clock(monkeypatch):
    monkeypatch.setattr(semester_time, "semester_now", lambda: datetime(2026, 12, 17, 8))


def history(*turns):
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": text}
            for i, text in enumerate(turns)]


def attempt(monkeypatch, question, *turns, name="add_event", title="组会"):
    written = []

    @tool
    def add_event(student_id: str, title: str, start_time: str, end_time: str, location: str = "") -> dict:
        """Record the event in memory."""
        written.append((student_id, title, start_time, end_time, location))
        return {"success": True, "event_id": 1}

    @tool
    def import_schedule(student_id: str) -> dict:
        """Import synthetic schedule."""
        written.append(student_id)
        return {"success": True, "imported": 1}

    args = {"title": title, "student_id": "ignored", "start_time": "2026-12-17T09:00:00",
            "end_time": "2026-12-17T10:00:00"} if name == "add_event" else {}
    model = Model([reply("", (name, args)), reply("请确认。")])
    result = run(monkeypatch, model, {"add_event": add_event, "import_schedule": import_schedule},
                 student_id="synthetic", query=question, chat_history=history(*turns))
    return written, result["tool_results"][0]["result"]["outcome"]


def test_month_day_is_parsed_by_both_reader_and_writer(monkeypatch):
    written, outcome = attempt(monkeypatch, "把12月25日下午3点的组会加到我的日程")
    assert written == [("synthetic", "组会", "2026-12-25T15:00:00", "2026-12-25T16:00:00", "")]
    assert outcome == "ok"
    assert time_parser.parse_natural_time("12月25号")["date"] == date(2026, 12, 25)


def test_only_dates_and_clocks_from_pending_event_reach_tool(monkeypatch):
    written, _ = attempt(monkeypatch, "明天下午3点",
                         "今天上午9点有什么课？", "今天上午9点没有课。",
                         "帮我把组会添加到日程", "安排在哪天几点？")
    assert written == [("synthetic", "组会", "2026-12-18T15:00:00", "2026-12-18T16:00:00", "")]


def test_slot_updates_preserve_other_fields_and_replace_earlier_values(monkeypatch):
    written, _ = attempt(monkeypatch, "改成12月25日下午三点到四点半",
                         "帮我添加一个日程", "请告诉我日程标题。",
                         "组会", "安排在哪一天？",
                         "明天", "几点开始？",
                         "上午9点，地点在实验楼", "请确认时间。")
    assert written == [("synthetic", "组会", "2026-12-25T15:00:00", "2026-12-25T16:30:00", "实验楼")]


@pytest.mark.parametrize("turns", [
    ("把明天的组会添加到日程", "几点开始？", "算了", "已取消。"),
    ("把明天的组会添加到日程", "几点开始？", "那图书馆呢？", "想查什么时间？"),
    ("把明天上午九点的组会添加到日程", "已添加，时间为上午九点。"),
    ("把明天的组会添加到日程", "几点开始？", "再添加一个日程，叫组会", "几点开始？"),
])
def test_new_or_closed_task_cannot_reuse_old_date(monkeypatch, turns):
    assert attempt(monkeypatch, "下午3点", *turns) == ([], "needs_input")


@pytest.mark.parametrize("question", [
    "取消，别加了", "明天下午3点有什么课？", "图书馆明天下午3点开门吗",
    "把明天下午3点的组会加到日程后会有什么提示？", "帮我添加日程，2月30日下午3点组会",
    "帮我添加明天下午3点的日程", "帮我把明天下午的组会加到日程",
])
def test_missing_or_unrequested_writes_never_use_model_supplied_fields(monkeypatch, question):
    assert attempt(monkeypatch, question, "帮我把组会加到日程", "安排在哪天几点？") == ([], "needs_input")


def test_import_confirmation_belongs_to_requested_operation(monkeypatch):
    turns = ("帮我导入课表", "现在确认执行吗？")
    assert attempt(monkeypatch, "确认", *turns, name="import_schedule") == (["synthetic"], "ok")
    assert attempt(monkeypatch, "算了", *turns, name="import_schedule") == ([], "needs_input")
    assert attempt(monkeypatch, "确认", "如何导入课表？", "确认吗？", name="import_schedule") == ([], "needs_input")


@pytest.mark.parametrize(("query", "turns", "expected"), [
    ("明天下午 3 点，地点在实验楼", ("把组会加到日程", "安排在哪天几点？"), "2026-12-18T15:00:00"),
    ("三点", ("把明天下午的组会加到日程", "下午几点开始？"), "2026-12-18T15:00:00"),
    ("改成12月25号", ("把明天下午3点的组会加到日程", "确认添加吗？"), "2026-12-25T15:00:00"),
    ("改到下午四点", ("把明天上午9点的组会加到日程", "确认添加吗？"), "2026-12-18T16:00:00"),
    ("12月25号", ("把下午3点的组会加到日程", "哪天？"), "2026-12-25T15:00:00"),
    ("把下星期一下午3点的组会加到日程", (), "2026-12-21T15:00:00"),
    ("把今晚7点的组会加到日程", (), "2026-12-17T19:00:00"),
])
def test_missing_fields_are_completed_independently(monkeypatch, query, turns, expected):
    written, _ = attempt(monkeypatch, query, *turns)
    assert len(written) == 1 and written[0][2] == expected


@pytest.mark.parametrize(("question", "when", "title", "where"), [
    ("可以帮我把明天下午三点的组会加到日程吗？", "2026-12-18T15:00:00", "组会", ""),
    ("请帮我添加一个日程，明天下午3点去实验楼开会，地点在实验楼", "2026-12-18T15:00:00", "去实验楼开会", "实验楼"),
    ("提醒我1月3日上午9点交材料", "2027-01-03T09:00:00", "交材料", ""),
    ("明年12月25日下午3点提醒我交材料", "2027-12-25T15:00:00", "交材料", ""),
    ("提醒我2026年1月3日上午9点交材料", "2026-01-03T09:00:00", "交材料", ""),
    ("先查今天上午九点的课表，再把明天下午三点的组会加入日程", "2026-12-18T15:00:00", "组会", ""),
    ("帮我把明天下午3点的中期汇报加到我的日程里", "2026-12-18T15:00:00", "中期汇报", ""),
])
def test_only_target_task_fields_are_written(monkeypatch, question, when, title, where):
    written, _ = attempt(monkeypatch, question)
    assert len(written) == 1
    _, actual_title, start, _, location = written[0]
    assert (actual_title, start, location) == (title, when, where)


@pytest.mark.parametrize("question", [
    "不导入课表", "能告诉我如何导入课表吗？", "课表已经导入了", "导入课表会覆盖之前的吗？",
])
def test_mentioning_an_import_is_not_an_import_request(monkeypatch, question):
    assert attempt(monkeypatch, question, name="import_schedule") == ([], "needs_input")


def test_task_context_includes_only_the_fields_still_needed():
    from agents.qa.tasks import event_task

    state = {"chat_history": history("把组会添加到日程", "安排在哪天几点？"), "query": "12月25号下午"}
    task = event_task(state)
    assert task["title"] == "组会" and task["date"] == "2026-12-25"
    assert task["missing"] == ["时间"]
    assert event_task({**state, "query": "算了"}) is None


def test_location_followup_cannot_convert_a_new_query_into_an_event(monkeypatch):
    turns = ("把明天下午三点的组会添加到日程", "地点在哪里？")
    assert attempt(monkeypatch, "帮我查明天的成绩", *turns) == ([], "needs_input")
    written, _ = attempt(monkeypatch, "在实验楼", *turns)
    assert written == [("synthetic", "组会", "2026-12-18T15:00:00", "2026-12-18T16:00:00", "实验楼")]


@pytest.mark.parametrize("question", [
    "查询我的课表是否导入", "我想知道导入课表的方法", "导入课表失败了", "是否可以导入课表",
])
def test_import_status_or_capabilities_are_read_only(monkeypatch, question):
    assert attempt(monkeypatch, question, name="import_schedule") == ([], "needs_input")


def test_keep_the_original_reminder_without_invented_model_details():
    from agents.qa.tasks import event_arguments

    args = {"title": "考试", "location": "虚构教室", "description": "虚构说明"}
    event = event_arguments("add_event", args, {"query": "请在明天下午3点提醒我交材料"})
    assert event == {"title": "交材料", "start_time": "2026-12-18T15:00:00", "end_time": "2026-12-18T16:00:00"}


def test_correction_preserves_requested_location_and_name(monkeypatch):
    written, _ = attempt(monkeypatch, "把明天下午三点在实验楼的组会记到日程里，改到后天下午四点")
    assert written == [("synthetic", "组会", "2026-12-19T16:00:00", "2026-12-19T17:00:00", "实验楼")]


def test_different_command_is_not_a_title_reply(monkeypatch):
    assert attempt(monkeypatch, "帮我查成绩", "添加明天下午三点的日程", "请告诉我标题") == ([], "needs_input")


def test_invalid_date_can_be_corrected_without_losing_event(monkeypatch):
    written, _ = attempt(monkeypatch, "改成3月2号", "把2月30日下午3点的组会加入日程", "请确认日期。")
    assert written == [("synthetic", "组会", "2027-03-02T15:00:00", "2027-03-02T16:00:00", "")]


def test_explicit_year_without_day_suffix_still_overrides_today():
    assert time_parser.parse_natural_time("2027年1月3")["date"] == date(2027, 1, 3)


@pytest.mark.parametrize("question", [
    "把本学期课表导入日程", "帮我把课表导入到我的日程里", "可以帮我导入课表吗？",
    "从教务系统导入课表", "把我的课程表导入日程", "帮我导入下课表", "请把这学期的课表导入日程表",
])
def test_direct_import_request(monkeypatch, question):
    assert attempt(monkeypatch, question, name="import_schedule") == (["synthetic"], "ok")


@pytest.mark.parametrize(("query", "turns"), [
    ("查一下明天下午3点的组会有没有添加到日程", ()),
    ("我想看看成绩", ("添加明天下午三点的日程", "请告诉我标题")),
    ("先等等", ("把明天下午3点的组会加到日程", "地点在哪里？")),
])
def test_read_or_pause_never_authorizes_an_event(query, turns):
    from agents.qa.tasks import event_arguments, event_task

    state = {"query": query, "chat_history": history(*turns)}
    assert event_task(state) is None
    with pytest.raises(ValueError):
        event_arguments("add_event", {"title": "组会"}, state)


def test_clock_correction_inherits_the_previous_period(monkeypatch):
    written, _ = attempt(monkeypatch, "改成四点", "把明天下午3点的组会加到日程", "请确认时间")
    assert written == [("synthetic", "组会", "2026-12-18T16:00:00", "2026-12-18T17:00:00", "")]


@pytest.mark.parametrize("question", [
    "如果没冲突就帮我把明天下午3点的组会加到日程",
    "没有冲突，再帮我把明天下午3点的组会加到日程",
])
def test_conditional_event_requires_verification_before_writing(question):
    from agents.qa.tasks import event_arguments, event_task

    state = {"query": question}
    task = event_task(state)
    assert task["conditional"] and not task["single"]
    assert task["title"] == "组会" and task["missing"] == []
    with pytest.raises(ValueError):
        event_arguments("add_event", {}, state)


@pytest.mark.parametrize(("question", "single"), [
    ("帮我把明天下午3点的组会加到日程，再看一下我的成绩", False),
    ("先查今天上午9点的课表，再把明天下午3点的组会加到日程", False),
    ("把明天下午3点的组会加到日程，地点是实验楼", True),
])
def test_linked_read_is_separate_from_the_event_title(question, single):
    from agents.qa.tasks import event_arguments, event_task

    state = {"query": question}
    args = event_arguments("add_event", {}, state)
    assert args["title"] == "组会"
    task = event_task(state)
    assert task["single"] is single and not task["conditional"]


@pytest.mark.parametrize(("prompt", "answer", "approved"), [
    ("该时段没有冲突，确认添加吗？", "确认添加", True),
    ("是否要添加到日程？", "确定执行", True),
    ("该时段没有冲突，确认添加吗？", "好的", False),
    ("请确认时间。", "确认添加", False),
])
def test_conditional_followup_needs_explicit_action_on_both_sides(prompt, answer, approved):
    from agents.qa.tasks import event_arguments, event_task

    state = {"query": answer, "chat_history": history("如果没冲突就把明天下午三点的组会加到日程", prompt)}
    task = event_task(state)
    assert task["conditional"] is not approved
    if approved:
        assert event_arguments("add_event", {}, state)["start_time"] == "2026-12-18T15:00:00"
    else:
        with pytest.raises(ValueError):
            event_arguments("add_event", {}, state)


@pytest.mark.parametrize("query", [
    "提醒我明天下午3点去校医院复诊好吗？",
    "明天下午3点去校医院复诊有没有添加到日程",
    "提醒我明天下午3点去校医院复诊，顺便提醒我后天下午2点测血压",
    "不要把下午三点复诊添加到日程",
])
def test_private_schedule_does_not_require_write_authorization(query):
    from agents.qa.tasks import event_task
    from xiaowo_web.chat.privacy import is_personal_query
    from xiaowo_web.evidence.privacy import QuerySafetyError, sanitize_public_query

    assert event_task({"query": query}) is None
    assert is_personal_query(query)
    with pytest.raises(QuerySafetyError) as exc:
        sanitize_public_query(query)
    assert exc.value.code == "PERSONAL_QUERY"


@pytest.mark.parametrize("query", ["如何添加日程？", "导入课表的操作步骤", "怎么设置日程提醒？"])
def test_generic_calendar_instructions_can_still_be_public(query):
    from xiaowo_web.evidence.privacy import sanitize_public_query
    assert sanitize_public_query(query).text == query


@pytest.mark.parametrize(("query", "title", "start", "end"), [
    ("提醒我大后天9点开会", "开会", "2026-12-20T09:00:00", "2026-12-20T10:00:00"),
    ("提醒我明天下午3点组会，持续2小时", "组会", "2026-12-18T15:00:00", "2026-12-18T17:00:00"),
    ("提醒我明天下午3点组会，持续90分钟", "组会", "2026-12-18T15:00:00", "2026-12-18T16:30:00"),
])
def test_requested_day_and_duration_reach_the_tool(monkeypatch, query, title, start, end):
    written, _ = attempt(monkeypatch, query)
    assert written == [("synthetic", title, start, end, "")]


@pytest.mark.parametrize("duration", ["两三个小时", "2到3小时", "一会儿", "0分钟"])
def test_ambiguous_duration_is_not_the_one_hour_default(duration):
    from agents.qa.tasks import event_arguments, event_task
    state = {"query": f"提醒我明天下午3点组会，持续{duration}"}
    assert "时长" in event_task(state)["missing"]
    with pytest.raises(ValueError):
        event_arguments("add_event", {}, state)


@pytest.mark.parametrize("turns", [
    ("把明天的组会加入日程", "几点开始？"),
    ("把组会加入日程", "哪天？", "明天", "几点开始？"),
])
def test_relative_day_uses_the_turn_when_it_was_supplied(monkeypatch, turns):
    from agents.qa.tasks import event_arguments
    monkeypatch.setattr(semester_time, "semester_now", lambda: datetime(2026, 12, 18, 0, 1))
    messages = history(*turns)
    messages[-2]["event_reference_date"] = "2026-12-17"
    state = {"query": "上午9点", "chat_history": messages}
    assert event_arguments("add_event", {}, state)["start_time"] == "2026-12-18T09:00:00"
