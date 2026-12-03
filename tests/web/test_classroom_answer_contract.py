"""Regression cases from classroom queries; no identities or live school calls."""
import pytest

from agents.qa import nodes
from agents.qa.routing import effective_question


def state(query, **kw):
    return dict(query=query, student_id='', intent='知识问答', user_profile={},
                tool_results=[], rounds=0, chat_history=[], **kw)


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    monkeypatch.setattr(nodes, 'create_llm', lambda **kw: pytest.fail('classroom counts must not be rewritten by a model'))


@pytest.mark.parametrize('query', [
    '第二教学楼第三教学楼还有第五教学楼今天全天的空教室',
    '二教、三教、五教今天全天的空教室',
])
def test_multiple_buildings_are_independent_public_queries(query):
    out = nodes.think(state(query))
    assert [c['args']['building'] for c in out['tool_calls']] == ['二教', '三教', '五教']
    assert all(c['tool'] == 'find_empty_room' for c in out['tool_calls'])


def test_multi_building_followup_preserves_all_requested_buildings():
    s = state('第二教学楼第三教学楼还有第五教学楼今天全天的时间')
    s['chat_history'] = [
        {'role': 'user', 'content': '帮我找一个适合自习的空教室。'},
        {'role': 'assistant', 'content': '想查询哪个教学楼、什么时间段的空教室？'},
    ]
    out = nodes.think(s)
    assert [c['args']['building'] for c in out['tool_calls']] == ['二教', '三教', '五教']
    assert all('今天' in c['args']['time_desc'] for c in out['tool_calls'])


def test_date_followup_retains_evening_when_previous_question_said_tonight():
    s = state('明天呢')
    s['chat_history'] = [
        {'role': 'user', 'content': '三教今晚空教室'},
        {'role': 'assistant', 'content': '三教空教室查询已完成。'},
    ]
    effective = effective_question(s)
    from utils.time_parser import parse_classroom_time_range
    result = parse_classroom_time_range(effective)
    assert result['period_start'] == '19:00' and result['period_end'] == '22:00'


def test_new_building_replaces_old_building_in_time_followup():
    s = state('五教呢')
    s['chat_history'] = [
        {'role': 'user', 'content': '三教今晚空教室'},
        {'role': 'assistant', 'content': '三教空教室查询已完成。'},
    ]
    calls = nodes.think(s)['tool_calls']
    assert [c['args']['building'] for c in calls] == ['五教']
    assert '三教' not in calls[0]['args']['time_desc']


@pytest.mark.parametrize('reply,expected', [('二教', ['二教']), ('都查', ['二教', '三教'])])
def test_building_choice_after_alternative_question(reply, expected):
    s = state(reply)
    s['chat_history'] = [
        {'role': 'user', 'content': '二教或者三教明天下午的空教室'},
        {'role': 'assistant', 'content': '你想查询哪个教学楼的空教室，还是这几栋都查？'},
    ]
    calls = nodes.think(s)['tool_calls']
    assert [c['args']['building'] for c in calls] == expected


@pytest.mark.parametrize('time', ['第3节', '一点到三点', '第3到第4节'])
def test_precise_time_is_forwarded_instead_of_asking_again(time):
    out = nodes.think(state(f'三教明天{time}空教室'))
    assert out['decision'] == 'call_tool'
    assert time in out['tool_calls'][0]['args']['time_desc']


def entry(**overrides):
    result = dict(building='三教', date='2026-11-01', time='晚上(19:00-22:00)',
                  mode='range', source='real', count=44, displayed_count=44,
                  total_rooms=64, occupied_rooms=20, fully_free_count=44,
                  unknown_count=0, source_url='https://catalog.ustc.edu.cn/query/classroom',
                  empty_rooms=[{'room': '3A101', 'free_slots': '19:00-22:00'}])
    result.update(overrides)
    return {'tool': 'find_empty_room', 'status': 'done', 'result': result}


def test_classroom_answer_counts_are_rendered_without_llm_or_room_recommendations():
    s = state('三教今晚空教室')
    s['tool_results'] = [entry()]
    out = nodes.compose(s)
    assert '44' in out['answer'] and '19:00-22:00' in out['answer']
    assert '放心' not in out['answer'] and '人少' not in out['answer']
    assert out['structured'][0]['rows'] == [['3A101', '19:00-22:00']]


def test_day_overview_reports_gaps_not_whole_day_unavailability():
    s = state('三教全天空教室')
    s['tool_results'] = [entry(mode='day_overview', time='全天(07:50-21:55)',
                              count=64, fully_free_count=0,
                              empty_rooms=[{'room': '3A101', 'free_slots': '12:10-14:00；18:20-21:55'}])]
    out = nodes.compose(s)
    assert '64' in out['answer'] and '空档' in out['answer']
    assert '全天无空闲' not in out['answer'] and '全部占用' not in out['answer']
    assert out['structured'][0]['rows'][0][1] == '12:10-14:00；18:20-21:55'


def test_bad_records_are_reported_separately_not_as_occupied_or_empty():
    s = state('五教今天下午空教室')
    s['tool_results'] = [entry(building='五教', count=12, total_rooms=35,
                              unknown_count=1, unknown_rooms=['5105'])]
    answer = nodes.compose(s)['answer']
    assert '1' in answer and '无法确认' in answer and '12' in answer


def test_school_network_restriction_does_not_become_personal_login_requirement():
    s = state('三教今天下午空教室')
    s['tool_results'] = [entry(source='fallback', count=0, empty_rooms=[],
                              error_code='CATALOG_AUTH_REQUIRED', error='legacy login text')]
    answer = nodes.compose(s)['answer']
    assert '校外' in answer and '公开查询' in answer
    assert '请先登录' not in answer and '0 间' not in answer


@pytest.mark.parametrize("scene", ["给我公共查询的网站", "空闲教室查询", "教室查询"])
def test_classroom_link_resolves_the_public_query_page(scene):
    from tools.link_tools import render_link
    result = render_link.invoke({"scene": scene})
    assert result["found"] and result["source"] == "官方"
    assert result["url"] == "https://catalog.ustc.edu.cn/query/classroom"


def test_partial_availability_has_its_own_answer_and_card():
    s = state("三教下午有哪些教室空着")
    s["tool_results"] = [entry(count=0, fully_free_count=0, empty_rooms=[], partial_rooms=[
        {"room": "3A102", "free_slots": "15:00-18:00", "longest_free_minutes": 180, "fully_free": False},
    ])]
    result = nodes.compose(s)
    assert "未找到该时段整段无占用" in result["answer"]
    assert "部分时段" in result["answer"]
    assert "部分" in result["structured"][0]["title"]
    assert result["structured"][0]["rows"] == [["3A102", "15:00-18:00", "180 分钟"]]


def test_campus_card_labels_counts_and_representative_rooms_by_building():
    s = state("东区今天下午空教室")
    s["tool_results"] = [entry(mode="campus_overview", building="东区", count=2, fully_free_count=2,
                               building_summaries=[
        {"building": "一教", "outcome": "ok", "total_rooms": 5, "fully_free_count": 2,
         "empty_rooms": [{"room": "1101"}, {"room": "1102"}]},
        {"building": "二教", "outcome": "unavailable", "total_rooms": 7, "fully_free_count": None,
         "empty_rooms": []},
    ], empty_rooms=[])]
    result = nodes.compose(s)
    assert "一教" in result["answer"] and "二教" in result["answer"] and "无法确认" in result["answer"]
    assert result["structured"][0]["rows"] == [["一教", "2", "5", "1101、1102"], ["二教", "无法确认", "7", "—"]]
