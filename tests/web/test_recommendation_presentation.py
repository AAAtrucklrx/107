"""Discovery answers retain evidence while avoiding unrelated program obligations."""
from agents.qa import nodes


def result():
    return {"tool": "recommend_courses", "status": "done", "result": {
        "mode": "discovery", "source_label": "评课社区历史评价", "total_candidates": 25,
        "recommendations": [{
            "name": "合成艺术赏析", "credit": 2, "teachers": [{"name": "合成教师"}],
            "rating_avg": 9.2, "rate_count": 30, "selected_page_id": 1,
            "reasons": ["作业评价较少，符合低负担需求"],
            "evidence_summary": {"workload": "作业较少 · 28 条评价", "attendance": "考勤暂无明确证据",
                                 "assessment": "历史评论提及课程论文"},
            "alternative_pages": [{"id": 2, "teachers": [{"name": "其他教师"}], "rating_avg": 8.5, "rate_count": 12}],
            "community_url": "https://icourse.club/course/101/",
            "availability_status": "historical", "program_relation": "unknown",
        }], "limitations": ["本学期开课与学分认定尚未核验。"],
    }}


def test_discovery_card_retains_evidence_and_page_sources_without_program_term():
    card = nodes._tool_to_structured([result()])[0]
    cells = dict(zip(card["columns"], card["rows"][0]))
    assert "方案学期" not in cells
    assert cells["适合原因"] == "作业评价较少，符合低负担需求"
    assert "28 条" in cells["作业负担"]
    assert "暂无明确证据" in cells["考核与考勤"] and "课程论文" in cells["考核与考勤"]
    assert "其他教师" in cells["其他班级"]
    assert cells["评课来源"] == "https://icourse.club/course/101/"
    assert "历史" in cells["开课状态"]
    assert card["row_questions"] == ["合成艺术赏析 合成教师 老师怎么样？"]


def test_discovery_summary_keeps_requested_evidence_and_does_not_impose_program_obligations():
    summary = nodes._build_tool_summary([result()])
    assert "课程发现" in summary
    assert "28 条" in summary and "课程论文" in summary
    assert "尚未核验" in summary
    for text in ("必修组", "应优先安排", "下一选课学期", "未取得完整已修", "未提供专业"):
        assert text not in summary


def test_legacy_program_card_keeps_program_term():
    entry = result()
    entry["result"]["mode"] = "program_plan"
    entry["result"]["recommendations"][0]["program_hint"] = {"term": "2春"}
    card = nodes._tool_to_structured([entry])[0]
    assert "方案学期" in card["columns"]
    assert "2春" in card["rows"][0]


def test_exact_class_listing_does_not_acquire_discovery_constraints():
    entry = result()
    entry["result"]["source"] = "exact_course"
    entry["result"]["groups"] = {"required": entry["result"]["recommendations"]}
    card = nodes._tool_to_structured([entry])[0]
    assert "适合原因" not in card["columns"]
    assert "指定课程直查" in nodes._build_tool_summary([entry])


def test_actual_evidence_shape_exposes_independent_dimensions_and_conflict():
    entry = result()
    entry["result"]["recommendations"][0]["evidence_summary"] = {
        "workload": {"mean": 9, "sample_count": 28, "adjusted_mean": 8.5},
        "attendance": {"status": "conflicting", "signals": []},
        "assessment": {"status": "known", "value": "no_exam", "signals": [
            {"value": "no_exam", "excerpt": "没有考试", "term": "2030春", "teacher": "合成教师"},
            {"value": "paper", "excerpt": "期末论文", "term": "2030春", "teacher": "合成教师"}]},
    }
    card = nodes._tool_to_structured([entry])[0]
    cells = dict(zip(card["columns"], card["rows"][0]))
    assert cells["作业负担"] == "作业较少 · 28 条评价"
    assert "不一致" in cells["考核与考勤"]
    assert "论文" in cells["考核与考勤"]
    assert "2030春" in cells["证据摘录"]


def test_graduate_only_warning_survives_reason_truncation_and_summary():
    entry = result()
    item = entry["result"]["recommendations"][0]
    item["reasons"] = ["作业较少", "音乐方向", "来源元数据标为研究生课程，不能确认本科生可选。"]
    item["eligibility_note"] = item["reasons"][-1]
    card = nodes._tool_to_structured([entry])[0]
    cells = dict(zip(card["columns"], card["rows"][0]))
    assert cells["适合原因"].startswith("来源元数据标为研究生课程")
    assert "研究生课程" in cells["开课状态"]
    assert "不能确认本科生可选" in nodes._build_tool_summary([entry])


def test_pure_discovery_generation_excludes_unrelated_policy_and_personal_profile(monkeypatch):
    from types import SimpleNamespace
    from langchain_core.runnables import RunnableLambda
    prompts = []
    def generate(prompt):
        prompts.append(prompt.to_string())
        return SimpleNamespace(content="按作业评价筛选了这些课程，详情见卡片。", response_metadata={})
    monkeypatch.setattr(nodes, "create_llm", lambda **kwargs: RunnableLambda(generate))
    out = nodes.compose({"query":"推荐轻松的艺术课", "intent":"选课推荐", "tool_results":[result()],
        "candidates_found": True, "candidates":[{"content":"合成政策噪声：艺术必修32学时", "title":"合成政策噪声", "score":1}],
        "user_profile":{"name":"合成私人姓名", "gpa":1.23, "major":"合成私人专业"},
        "chat_history":[{"role":"user","content":"之前我的GPA是1.23"}]})
    assert len(out["structured"][0]["rows"]) == 1
    assert "合成艺术赏析" in prompts[0] and "28 条" in prompts[0]
    for irrelevant in ("合成政策噪声", "艺术必修32学时", "合成私人姓名", "之前我的GPA是1.23"):
        assert irrelevant not in prompts[0]
