"""Exercise the real model/tool loop with synthetic, network-free responses."""
from datetime import datetime
import json

import pytest
from langchain_core.tools import tool

from tests.test_unified_qa import Model, reply, run


def names(model, index=0):
    return {s["function"]["name"] for s in model.choices[index][0]}


def test_small_domain_has_escape_to_authorized_tools(monkeypatch):
    model = Model([reply("", ("expand_tools", {})), reply("请补充课程名称。")])
    result = run(monkeypatch, model, query="我的成绩单", student_id="demo")
    assert "query_grade" in names(model)
    assert "expand_tools" in names(model) and "get_my_young_pending" not in names(model)
    assert "get_my_young_pending" in names(model, 1) and "expand_tools" not in names(model, 1)
    assert "食堂临时通知" not in model.seen[0][0].content
    assert "食堂临时通知" in model.seen[1][0].content
    assert "tool" == model.seen[1][-1].type
    assert not result["tool_results"] and result["model_calls"] == 2


def test_guest_cannot_expand_into_account_tools(monkeypatch):
    model = Model([reply("", ("expand_tools", {})), reply("无法查看。")])
    run(monkeypatch, model, query="东区图书馆几点关门")
    assert "expand_tools" in names(model)
    assert "query_grade" not in names(model, 1) and "search_courses" in names(model, 1)


def test_greeting_and_unknown_question_have_different_budgets(monkeypatch):
    model = Model([reply("你好")])
    run(monkeypatch, model, query="你好！", student_id="demo")
    assert len(names(model)) < 5
    fallback = Model([reply("请再说具体一点。")])
    run(monkeypatch, fallback, query="请帮我查那个", student_id="demo")
    assert {"search_courses", "query_grade", "add_event"} <= names(fallback)
    assert len(json.dumps(model.choices[0][0])) < len(json.dumps(fallback.choices[0][0])) / 2


@pytest.mark.parametrize("name,question,collection,row", [
    ("query_daily_schedule", "今天有什么课", "courses", {"course_name": "数学分析", "periods": "1-2节"}),
    ("query_grade", "帮我查一下我的成绩单", "grades", {"course_name": "数学分析", "score": 90}),
    ("query_exam", "我的考试安排", "exams", {"course": "数学分析", "date": "2026-12-28"}),
])
def test_single_exact_table_skips_extra_model_turn(monkeypatch, name, question, collection, row):
    from utils.semester_time import semester_today

    @tool(name)
    def read(student_id: str) -> dict:
        """Read synthetic data."""
        return {collection: [row], "date": semester_today().isoformat(), "count": 1,
                "source": "jw_personal" if name == "query_exam" else "real"}

    events = []
    model = Model([reply("", (name, {}))])
    r = run(monkeypatch, model, {name: read}, query=question, student_id="demo",
            action_sink=lambda k, p=None: events.append((k, p)))
    assert len(model.seen) == 1 and not r.get("error")
    assert r["structured"][0]["rows"] and "1" in r["answer"]
    assert [v["delta"] for k,v in events if k == "answer_delta"] == [r["answer"]]


@pytest.mark.parametrize("question,complete", [
    ("今天有什么课，再帮我分析复习安排", True), ("今天有什么课", False),
])
def test_incomplete_or_compound_request_keeps_reasoning(monkeypatch, question, complete):
    @tool
    def query_daily_schedule(student_id: str) -> dict:
        """Read schedule."""
        return {"courses": [{"course_name": "力学"}], "complete": complete, "source": "real"}

    model = Model([reply("", ("query_daily_schedule", {})), reply("课程和复习建议。")])
    result = run(monkeypatch, model, {"query_daily_schedule": query_daily_schedule},
                 query=question, student_id="demo")
    assert result["answer"] == "课程和复习建议。"


def test_complex_task_tracks_progress_and_stops_at_five(monkeypatch):
    @tool
    def lookup(key: str) -> dict:
        """Look up a fact."""
        return {"outcome": "ok", "fact": key}

    model = Model([*(reply("", ("lookup", {"key": str(i)})) for i in range(5)), reply("完成。")])
    r = run(monkeypatch, model, {"lookup": lookup}, student_id="demo",
            query="结合我的培养方案、已修学分、在修课程和考试安排，综合分析学业压力并规划下学期")
    assert r["rounds"] == 5 and r["model_calls"] == 6 and r["answer"] == "完成。"
    assert model.choices[-1][1]["tool_choice"] == "none"
    assert "剩余" in model.seen[2][0].content and "lookup" in model.seen[2][0].content


def test_sufficient_results_need_no_additional_read(monkeypatch):
    @tool
    def query_grade(student_id: str) -> dict:
        """Read scores."""
        return {"grades": [{"course_name": "算法"}], "source":"real"}
    @tool
    def query_exam(student_id: str) -> dict:
        """Read exams."""
        return {"exams": [{"course": "算法"}], "source":"jw_personal"}
    model = Model([reply("", ("query_grade", {}), ("query_exam", {})), reply("查到成绩和考试。")])
    r = run(monkeypatch, model, {"query_grade":query_grade,"query_exam":query_exam},
            query="查一下我的成绩和考试安排", student_id="demo")
    assert len(r["tool_results"]) == 2 and r["model_calls"] == 2
    assert "可能还需核实" not in model.seen[1][0].content


def test_tokens_summed_only_when_reported(monkeypatch):
    first, second = reply("", ("search_faq", {"query": "数学"})), reply("没有查到。")
    for chunk in (first, second):
        chunk.usage_metadata = {"input_tokens": 150, "output_tokens": 10, "total_tokens": 160}
    model = Model([first, second])
    r = run(monkeypatch, model, {}, knowledge_search=lambda query: {"found":False})
    assert (r["input_tokens"], r["output_tokens"]) == (300,20)
    assert run(monkeypatch, Model([reply("hi")]), {})["input_tokens"] is None


def test_clock_reads_local_time_without_model(monkeypatch):
    monkeypatch.setattr("utils.semester_time.semester_now", lambda: datetime(2026, 12, 17, 1, 27))
    r = run(monkeypatch, Model([]), {}, query="现在几点了？")
    assert "01:27" in r["answer"] and r["model_calls"] == r["rounds"] == 0


def test_ordered_lookup_opens_web_after_campus_lookup(monkeypatch):
    model = Model([reply("", ("search_faq", {"query": "校内快递站"})),
                   reply("", ("search_web", {"query": "科大快递站临时接待窗口"})),
                   reply("一楼【K1】，临时窗口在南区【W1】。")])
    result = run(monkeypatch, model, {}, query="先查校内资料中东区快递站的位置，再联网补查临时接待窗口。",
                 knowledge_search=lambda query: {"found": True, "results": [{"content":"一楼"}]},
                 public_search=lambda query: {"sources": [{"title":"校内通知","excerpt":"南区"}]})
    assert "search_web" not in names(model) and "search_web" in names(model,1)
    assert result["rounds"] == 2 and result["web_sources"]


def test_complete_event_uses_builtin_conflict_check(monkeypatch):
    model = Model([reply("收到。")])
    run(monkeypatch, model, query="把明天下午3点的组会加到日程", student_id="demo")
    assert "add_event" in names(model) and "check_conflict" not in names(model)
    assert "自动检查冲突" in model.seen[0][0].content


def test_streamed_protocol_isolated_after_five_rounds(monkeypatch):
    @tool
    def lookup(key: str) -> dict:
        """Read synthetic data."""
        return {"outcome":"ok","private":"NOT_FOR_DISPLAY"}
    events = []
    model = Model([*(reply("", ("lookup", {"key":str(i)})) for i in range(5)),
                   reply("<｜｜DSML｜｜ calls>TOOL_PAYLOAD</｜｜DSML｜｜ calls>")])
    r = run(monkeypatch, model, {"lookup": lookup},
            query="结合我的培养方案、已修学分、在修课程和考试安排，综合分析学业压力",
            action_sink=lambda *args: events.append(args))
    assert r["rounds"] == 5 and r.get("error")
    exposed = str(events) + r["answer"]
    assert all(x not in exposed for x in ["DSML","TOOL_PAYLOAD","NOT_FOR_DISPLAY"])


def test_event_receipt_reflects_the_actual_write_and_warns_about_conflicts(monkeypatch):
    @tool
    def add_event(student_id: str, title: str, start_time: str, end_time: str) -> dict:
        """Write synthetic event."""
        return {"success": True, "event_id": 1, "course_check_complete": False,
                "has_conflict": True, "conflicts": [{"title":"高等数学"}]}

    model = Model([reply("", ("add_event", {"title":"组会"}))])
    r = run(monkeypatch, model, {"add_event": add_event}, student_id="demo",
            query="帮我添加明天下午三点的组会日程")
    assert r["model_calls"] == 1 and "15:00" in r["answer"] and "16:00" in r["answer"]
    assert "已添加" in r["answer"] and "高等数学" in r["answer"] and "未完整" in r["answer"]


@pytest.mark.parametrize("force", [True, False])
@pytest.mark.parametrize("host,excerpt,ok", [
    ("cs.ustc.edu.cn", "本院本年度推免加权平均分最低为 85 分。", True),
    ("cs.ustc.edu.cn", "本院本年度推免名额为 85 人。", False),
    ("www.ucas.edu.cn", "该校本年度推免加权平均分为 85 分。", False),
])
def test_policy_number_must_match_school_and_metric(monkeypatch, force, host, excerpt, ok):
    def search(query: str):
        return {"sources":[{"source_id":"test", "domain":host, "title":"推免工作细则",
                            "display_url":f"https://{host}/a", "excerpt_kind":"web_page","excerpt":excerpt}]}
    model = Model([reply("", ("search_web", {"query":"中国科大推免"})), reply("本年度推免加权平均分最低为 85 分。【W1】")])
    events = []
    r = run(monkeypatch, model, {}, query="中国科大推免加权平均分一般需要多少分？",
            force_web=force, public_search=search, action_sink=lambda *args:events.append(args))
    assert ("85" in r["answer"]) == ok and bool(r["web_sources"]) == ok
    assert ("85" in "".join(payload["delta"] for key,payload in events if key == "answer_delta")) == ok


def test_expansion_does_not_consume_last_business_round(monkeypatch):
    @tool
    def query_course_selection(student_id: str) -> dict:
        """Read synthetic enrollment."""
        return {"courses": [{"course_name": "算法"}]}

    @tool
    def get_course_reviews(course_name: str) -> dict:
        """Read synthetic reviews."""
        return {"reviews": ["有趣"], "count": 1}

    model = Model([reply("", ("query_course_selection", {})), reply("", ("expand_tools", {})),
                   reply("", ("get_course_reviews", {"course_name": "算法"})), reply("评价为有趣。")])
    result = run(monkeypatch, model, {"query_course_selection": query_course_selection,
                                     "get_course_reviews": get_course_reviews},
                 query="先查我在修的课，再查第一门的评价", student_id="demo")
    assert "get_course_reviews" not in names(model) and "get_course_reviews" in names(model, 2)
    assert result["rounds"] == 2 and result["model_calls"] == 4 and not result.get("error")


def test_compound_write_does_not_skip_remaining_read(monkeypatch):
    @tool
    def add_event(student_id: str, title: str, start_time: str, end_time: str) -> dict:
        """Save a synthetic event."""
        return {"success": True, "source": "calendar", "course_check_complete": False}

    @tool
    def query_grade(student_id: str) -> dict:
        """Read scores."""
        return {"grades": [{"course_name": "算法", "score": 87}], "source": "real"}

    model = Model([reply("", ("add_event", {})), reply("", ("query_grade", {})), reply("已添加组会，算法 87 分。")])
    result = run(monkeypatch, model, {"add_event": add_event, "query_grade": query_grade},
                 query="帮我把明天下午三点的组会加到日程，再看一下我的成绩", student_id="demo")
    assert result["tool_results"][0]["args"]["title"] == "组会"
    assert result["tool_results"][0]["result"]["outcome"] == "ok"
    assert result["rounds"] == 2 and "87" in result["answer"]


def test_conditional_event_and_private_preferences_stay_local(monkeypatch):
    model = Model([reply("请先确认。")])
    run(monkeypatch, model, query="如果没冲突就帮我把明天下午3点的组会加到日程",
        student_id="demo", public_search=lambda query: pytest.fail("private query"), force_web=True)
    assert "check_conflict" in names(model) and {"add_event", "search_web"}.isdisjoint(names(model))
    assert "确认添加" in model.seen[0][0].content


def test_suggested_reading_cannot_support_an_uncited_score(monkeypatch):
    def search(query: str):
        return {"sources": [{"source_id": "ustc", "title": "推免细则", "excerpt_kind": "web_page",
                             "display_url": "https://cs.ustc.edu.cn/a", "excerpt": "推免加权平均分最低 85 分。"}]}
    model = Model([reply("", ("search_web", {"query": "中国科大推免"})), reply("推免加权平均分最低 85 分。")])
    result = run(monkeypatch, model, {}, query="中国科大推免加权平均分多少？", public_search=search)
    assert "85" not in result["answer"] and not result["web_sources"]
