"""Contracts at the boundary between the model and the campus tools."""
import json

from langchain_core.tools import tool

from agents.qa import unified
from agents.tool_registry import _build_tool_registry
from tests.test_unified_qa import Model, reply, run


def definitions(schemas):
    return {row["function"]["name"]: row["function"] for row in schemas}


def test_model_exposes_one_recommendation_format_and_keeps_legacy_calls():
    registry = _build_tool_registry()
    spec = definitions(unified.tool_schemas(registry, authenticated=True))
    fields = spec["recommend_courses"]["parameters"]["properties"]
    assert set(fields) == {"major", "grade", "interests", "keywords", "max_results", "preference_type",
                           "workload_preference", "course_scope", "preferred_teachers", "target_term"}
    for key in ("interests", "keywords", "preferred_teachers"):
        assert fields[key] == {"type": "array", "items": {"type": "string"}}
    assert "interests" in spec["recommend_courses"]["description"]
    assert "compare_courses" in spec["get_course_reviews"]["description"]
    assert "样本数" in spec["compare_courses"]["description"]
    state = {"query": "想选摄影课", "student_id": "demo", "user_profile": {"major": "数学", "grade": "2025级"}}
    raw = {"profile": {"interests": ["摄影"], "major": "伪造"}, "preference": "balanced", "request": {}}
    actual = unified._validated_args("recommend_courses", raw, registry, state)
    assert actual["major"] == "数学" and actual["profile"] == {"interests": ["摄影"]}
    assert actual["preference"] == "balanced" and "request" not in actual
    progress = unified._validated_args("get_program_progress", {"taken_credits": [300]}, registry, state)
    assert "taken_credits" not in progress and "taken_credits" not in spec["get_program_progress"]["parameters"]["properties"]


def test_derived_event_times_do_not_replace_required_conflict_times():
    registry = _build_tool_registry()
    spec = definitions(unified.tool_schemas(registry, authenticated=True))
    assert spec["add_event"]["parameters"]["required"] == []
    assert set(spec["add_event"]["parameters"]["properties"]) == {"location", "description"}
    assert {"start_time", "end_time"} <= set(spec["check_conflict"]["parameters"]["required"])
    state = {"student_id": "demo", "query": "帮我把明天下午三点的组会加到日程"}
    actual = unified._validated_args("add_event", {}, registry, state)
    assert actual["title"] == "组会" and actual["start_time"].endswith("15:00:00")
    assert actual["end_time"].endswith("16:00:00")
    assert spec["find_empty_room"]["parameters"]["properties"]["time_desc"]["default"] == "今天"
    assert spec["query_grade"]["parameters"]["properties"]["semester"] == {"type": "string"}
    assert set(spec["query_schedule"]["parameters"]["properties"]) == {"day"}


def test_lesson_search_uses_the_login_without_passing_it_to_the_model(monkeypatch):
    calls = []

    @tool
    def search_all_lessons(student_id: str = None, keyword: str = None) -> dict:
        """Synthetic school catalog."""
        calls.append((student_id, keyword))
        return {"student_id": student_id, "lessons": [{"course_name": keyword}], "truncated": True,
                "total": None, "matched_at_least": 40, "source": "jw_lesson_search"}

    registry = {"search_all_lessons": search_all_lessons}
    assert not unified.tool_schemas(registry, authenticated=False)
    model = Model([reply("", ("search_all_lessons", {"keyword": "光学", "student_id": "other"})),
                   reply("至少 40 个教学班。")])
    result = run(monkeypatch, model, registry, query="查全校光学开课", student_id="demo")
    assert calls == [("demo", "光学")]
    assert result["tool_results"][0]["args"] == {"keyword": "光学"}
    assert "student_id" not in json.loads(model.seen[1][-1].content)
    context = model.seen[1][0].content + model.seen[1][-1].content
    assert all(text in context for text in ("至少", "40", "总数", "未知", "仅展示部分"))
    assert not any(key in context for key in ("matched_at_least", "truncated", "jw_lesson_search"))
    assert result["tool_results"][0]["result"]["matched_at_least"] == 40


def test_explicit_program_can_differ_from_verified_major():
    registry = _build_tool_registry()
    state = {"student_id": "demo", "query": "查物理学的通用培养方案",
             "user_profile": {"major": "数学", "grade": "2025级"}}
    args = unified._validated_args("get_my_program", {"major": "物理学"}, registry, state)
    assert args["major"] == "物理学"
    spec = definitions(unified.tool_schemas(registry, authenticated=False))
    assert "指定专业" in spec["get_my_program"]["description"]


def test_progress_answer_distinguishes_required_credits_and_graduation(monkeypatch):
    @tool
    def get_program_progress(major: str, grade: str) -> dict:
        """Synthetic progress without student records."""
        return {"credits_taken": 0, "credits_required": 96, "taken_courses_known": False,
                "graduation_required_credits": 160}

    monkeypatch.setattr(unified.nodes, "_enrich_program_args", lambda *args, **kwargs: None)
    model = Model([reply("", ("get_program_progress", {})), reply("已修记录未知。")])
    run(monkeypatch, model, {"get_program_progress": get_program_progress}, student_id="demo",
        user_profile={"major": "数学", "grade": "2025级"}, query="核对培养进度，还差多少毕业学分？")
    assert "graduation_required_credits" not in model.seen[0][0].content
    instructions = model.seen[1][0].content
    assert all(text in instructions for text in ("必修", "毕业缺口", "已修未知"))
    context = instructions + model.seen[1][-1].content
    assert all(text in context for text in ("必修要求", "96", "毕业总要求", "160"))
    assert not any(key in context for key in ("credits_taken", "graduation_required_credits", "taken_courses_known"))


def test_result_rules_follow_executed_tools_through_multiple_rounds(monkeypatch):
    @tool
    def query_exam(student_id: str) -> dict:
        """Read synthetic exams."""
        return {"source": "real", "exams": [{"course": "概率论"}]}

    @tool
    def query_grade(student_id: str) -> dict:
        """Read synthetic grades."""
        return {"grades": [{"score": 88}]}

    @tool
    def calc_gpa(student_id: str) -> dict:
        """Unused GPA tool."""
        raise AssertionError

    model = Model([reply("", ("query_exam", {})), reply("", ("query_grade", {})), reply("已核对。")])
    result = run(monkeypatch, model, {"query_exam": query_exam, "query_grade": query_grade, "calc_gpa": calc_gpa},
                 query="先查我的考试地点，再查成绩", student_id="demo")
    assert result["rounds"] == 2 and not result.get("error")
    assert "jw_personal" not in str(model.choices[0]) + model.seen[0][0].content
    for turn in model.seen[1:]:
        context = turn[0].content + "".join(m.content for m in turn if m.type == "tool")
        assert "jw_personal" not in context and "教学班" in context and "全校考试目录" in context
        assert "PDF 文件第 N 页" not in turn[0].content
    assert model.choices[-1][1]["tool_choice"] == "none"
    assert set(definitions(model.choices[-1][0])) == {"query_exam", "query_grade"}


def test_public_evidence_rules_arrive_when_needed_even_for_unknown_topic(monkeypatch):
    model = Model([reply("", ("search_faq", {"query": "工程项目"})),
                   reply("", ("search_web", {"query": "中科大工程项目"})),
                   reply("正在申报。【W1】")])
    result = run(monkeypatch, model, {}, query="那个怎么样",
                 knowledge_search=lambda query: {"found": False},
                 public_search=lambda query: {"sources": [{"title": "通知", "excerpt": "正在申报"}]})
    assert result["web_sources"]
    start, local, web = [turn[0].content for turn in model.seen]
    assert "个人" in start and "上轮的来源编号" in start
    assert "PDF 文件第 N 页" not in start
    assert "下一轮" in local and "search_web" in local and "入口链接" in local
    assert "PDF 文件第 N 页" in web and "表头" in web and "【W数字】" in web
    assert "link_only" in web
    assert all(json.loads(m.content) for m in model.seen[-1] if m.type == "tool")


def test_continuation_uses_evidence_rules_without_another_search(monkeypatch):
    history = [{"role": "assistant", "continuation": True, "content": "开头",
                "previous_public_sources": [{"citation": 1, "citation_marker": "【W1】",
                                             "display_url": "https://example.org/x", "excerpt": "第一页"}]}]
    model = Model([reply("第一页。【W1】")])
    result = run(monkeypatch, model, {}, query="继续", chat_history=history)
    assert result["web_sources"] and result["rounds"] == 0
    assert "【W数字】" in model.seen[0][0].content and "物理页序" in model.seen[0][0].content


def test_public_followup_gets_search_guidance_before_the_first_call(monkeypatch):
    model = Model([reply("暂未查到。")])
    run(monkeypatch, model, {}, query="直接给我联系方式", public_search=lambda query: {},
        chat_history=[{"role": "user", "content": "校医院办公室在哪？"},
                      {"role": "assistant", "content": "只查到官网入口。"}])
    description = definitions(model.choices[0][0])["search_web"]["description"]
    assert "联系方式" in description and "公开" in description
    assert description not in model.seen[0][0].content


def test_research_faq_keeps_source_rules_without_suggesting_private_search(monkeypatch):
    @tool
    def query_grade(student_id: str) -> dict:
        """Synthetic grade."""
        return {"grades": [{"score": 88}]}

    model = Model([reply("", ("query_grade", {}), ("search_faq", {"query": "科研项目"})),
                   reply("没有足够信息。")])
    run(monkeypatch, model, {"query_grade": query_grade}, query="结合成绩和科研项目公示给我建议",
        student_id="demo", knowledge_search=lambda query: {"found": False}, public_search=lambda query: {})
    instructions = model.seen[1][0].content
    assert "表头" in instructions and "物理页序" in instructions
    assert "下一轮必须用 search_web" not in instructions
