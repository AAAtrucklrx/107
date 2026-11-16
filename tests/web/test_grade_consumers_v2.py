"""Chat and recommendation readers respect the formal transcript contract."""
from agents.qa import nodes
from services import grade_sheet, personal_resource_cache


def test_recommendation_gpa_uses_official_aggregate_not_row_arithmetic(monkeypatch):
    monkeypatch.setattr(grade_sheet, 'read_cached_sheet', lambda owner: {
        'overview': {'gpa': 3.812}, 'grades': [{'credits': 3, 'grade_point': 0}]})
    monkeypatch.setattr('tools.course_tools._query_grades', lambda owner: [{'credits': 3, 'grade_point': 0}])
    assert nodes._load_gpa('SYNTH-A') == 3.812


def test_shared_grade_reader_uses_only_versioned_rows(monkeypatch):
    monkeypatch.setattr(grade_sheet, 'read_cached_rows', lambda owner: [{'course_name': '合成课程'}])
    assert personal_resource_cache.read_grades('SYNTH-A') == [{'course_name': '合成课程'}]


def test_taken_courses_include_only_visible_confirmed_passes(monkeypatch):
    monkeypatch.setattr('tools.course_tools._query_grades', lambda owner: [
        {'course_name': '通过课', 'passed': True, 'can_see': True},
        {'course_name': '不及格课', 'passed': False, 'can_see': True},
        {'course_name': '待评教课', 'passed': True, 'can_see': False},
        {'course_name': '未知课', 'passed': None, 'can_see': True}])
    assert nodes._load_taken_courses('SYNTH-A') == ['通过课']


def test_chat_grade_cards_and_summary_preserve_visibility_and_missing_gpa():
    result = {'tool': 'query_grade', 'status': 'done', 'result': {'source': 'real', 'grades': [
        {'course_name': '合成等级课', 'score_display': '通过', 'score': None, 'grade_point': None, 'credits': 1},
        {'course_name': '合成待评教', 'score_display': '99', 'score': 99, 'grade_point': 4.3, 'can_see': False, 'credits': 2},
        {'course_name': '合成零分课', 'score_display': '0', 'score': 0, 'grade_point': 0, 'credits': 3},
    ]}}
    rows = nodes._tool_to_structured([result])[0]['rows']
    assert rows[0][-2:] == ['通过', '--']
    assert rows[1][-2:] == ['待评教', '--']
    assert rows[2][-2:] == ['0', '0']
    summary = nodes._build_tool_summary([result])
    assert '成绩通过 绩点--' in summary
    assert '成绩待评教 绩点--' in summary
    assert 'None' not in summary and '99' not in summary
