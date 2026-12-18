"""Verify actual calls and the evidence used to decide the next step."""
from langchain_core.tools import tool
import pytest

from agents.qa import policy
from tests.test_unified_qa import Model, reply, run


def review(name):
    return ("get_course_reviews", {"course_name": name})


@tool
def get_course_reviews(course_name: str) -> dict:
    """Synthetic review."""
    return {"course_name": course_name, "rate_count": 6, "rating_avg": 8.2}


def test_duplicate_does_not_disable_other_queries(monkeypatch):
    model = Model([reply("", review("光学"), review("光学")), reply("", review("力学")), reply("查完了。")])
    r = run(monkeypatch, model, {"get_course_reviews": get_course_reviews}, query="查光学和力学评课")
    assert [x["result"].get("course_name") for x in r["tool_results"]] == ["光学", None, "力学"]


@pytest.mark.parametrize("count", [2, 5, 8, 14])
def test_review_plan_uses_the_returned_list_and_stops_at_five(monkeypatch, count):
    courses = [f"示例课{i}" for i in range(count)]

    @tool
    def query_course_selection(student_id: str) -> dict:
        """Synthetic enrollment."""
        return {"source": "real", "selections": [{"course_name": c} for c in courses]}

    class Reviewer(Model):
        def stream(self, messages):
            self.seen.append(list(messages))
            done = sum(m.type == "tool" for m in messages)
            if not done:
                yield reply("", ("query_course_selection", {}))
            elif self.choices[-1][1]["tool_choice"] == "none" or done > count:
                yield reply("已核对，未覆盖项另列。")
            else:
                yield reply("", *(review(c) for c in courses[done - 1:done + 2]))

    model = Reviewer([])
    result = run(monkeypatch, model, {"query_course_selection": query_course_selection,
                 "get_course_reviews": get_course_reviews}, student_id="demo",
                 query="看看本学期在修的课，把每一门的评课人数都列出来")
    assert not result.get("error")
    assert [r["args"]["course_name"] for r in result["tool_results"][1:]] == courses[:12]
    assert result["rounds"] == min(5, 1 + (count + 2) // 3)
    assert result["model_calls"] == result["rounds"] + 1
    if count > 3:
        assert "未查" in model.seen[2][0].content and "4" in model.seen[2][0].content
    if count > 12:
        assert "13" in model.seen[-1][0].content and model.choices[-1][1]["tool_choice"] == "none"


def test_implicit_chain_uses_each_new_fact_but_never_forces_a_lookup(monkeypatch):
    question = "查学校科创服务站的主管科室，找该科室的预约平台，告诉我那个平台的预约代码。按顺序核实，每项附来源。"
    queries = []
    def knowledge(query):
        queries.append(query)
        fact = {"科创服务站": "主管科室是青云科", "青云科": "预约用星辰平台", "星辰平台": "代码 HX-12"}[query]
        return {"found": True, "results": [{"content": fact}]}

    class Reader(Model):
        def stream(self, messages):
            self.seen.append(list(messages))
            context = messages[-1].content
            if self.choices[-1][1]["tool_choice"] == "none" or "HX-12" in context:
                yield reply("青云科【K1】，星辰平台【K2】，代码 HX-12【K3】。")
            else:
                subject = next(word for word in ("星辰平台", "青云科", "科创服务站") if word in context)
                yield reply("", ("search_faq", {"query": subject}))

    model = Reader([])
    r = run(monkeypatch, model, {}, query=question, knowledge_search=knowledge)
    assert queries == ["科创服务站", "青云科", "星辰平台"]
    assert len(r["candidates"]) == 3 and r["rounds"] == 3
    direct = run(monkeypatch, Model([reply("缺少校区，请补充。")]), {}, query=question, knowledge_search=knowledge)
    assert not direct["tool_results"] and direct["model_calls"] == 1


def test_fields_in_an_overview_only_cover_goals_actually_returned():
    task = policy.plan_request("查我成绩和绩点，再核对培养方案、毕业进度和考试地点")
    grade = {"tool": "query_grade", "result": {"outcome": "ok", "grades": [{"score": 88}]}}
    plan = {"tool": "get_my_program", "result": {"outcome": "ok", "courses": [{"name": "图论"}]}}
    first = task.progress([grade, plan], 2)
    assert all(word in first for word in ("绩点", "进度", "考试"))
    grade["result"]["overview"] = {"gpa": 0}
    assert "绩点" not in task.progress([grade, plan], 2)
    assert "课表" not in policy.plan_request("推荐几门和课表不冲突的课程").goals


def test_unavailable_tool_is_not_offered_again_and_other_work_remains(monkeypatch):
    @tool
    def query_exam(student_id: str) -> dict:
        """Test service outage."""
        return {"source": "fallback", "exams": []}

    model = Model([reply("", ("query_exam", {})), reply("", review("光学")), reply("评课 8.2，考试暂不可用。")])
    r = run(monkeypatch, model, {"query_exam": query_exam, "get_course_reviews": get_course_reviews},
            query="查考试时间和光学评课", student_id="demo", public_search=lambda query: {})
    menu = {spec["function"]["name"] for spec in model.choices[1][0]}
    assert "get_course_reviews" in menu and not {"query_exam", "search_web"} & menu
    assert [row["tool"] for row in r["tool_results"]] == ["query_exam", "get_course_reviews"]
    assert "考试" not in model.seen[1][0].content.split("可能还需核实")[-1]


def test_sequential_research_can_follow_new_sources_without_a_fixed_wording(monkeypatch):
    subjects = ["服务站", "学院", "中心", "场馆", "接待台"]
    asked = []
    def knowledge(query):
        asked.append(query)
        return {"found": True, "results": [{"content": "请联系" + subjects[len(asked) % len(subjects)]}]}
    model = Model([*(reply("", ("search_faq", {"query": name})) for name in subjects),
                   reply("已核对至接待台。")])
    result = run(monkeypatch, model, {}, query="跟着服务站指引查到最后的接待地点", knowledge_search=knowledge)
    assert asked == subjects and result["rounds"] == 5 and not result.get("error")
    assert model.choices[-1][1]["tool_choice"] == "none"


def test_repeated_source_is_not_progress(monkeypatch):
    model = Model([reply("", ("search_faq", {"query": name})) for name in ("服务站", "主管科室")] + [reply("无法确认。")])
    run(monkeypatch, model, {}, query="服务站归哪里管", knowledge_search=lambda query: {
        "found": True, "results": [{"content": "同一段未说明主管科室的文字。"}]})
    assert model.choices[-1][1]["tool_choice"] == "none"


def test_all_enrollments_does_not_mean_review_everyone():
    task = policy.plan_request("列出所有在修课程，只查第一门的评课")
    assert task.pending_reviews([{"tool": "query_course_selection", "result": {
        "selections": [{"course_name": "光学"}, {"course_name": "力学"}]}}]) == []


def test_sequential_research_includes_notices_and_faculty():
    task = policy.plan_request("找大创通知，核实联系人所在的院系和院系公示")
    results = [
        {"tool": "search_campus_notices", "result": {"outcome": "ok", "results": [{"title": "申报通知"}]}},
        {"tool": "query_faculty_and_org", "result": {"outcome": "ok", "scholars": [
            {"name_zh": "测试教师", "org_unit": "演示院系"}]}},
    ]
    assert task.next_budget(results, 1, 2, 2) == 3
