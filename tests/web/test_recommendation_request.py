"""Explicit recommendation constraints survive routing and conversational updates."""
import pytest
from agents.qa import nodes

@pytest.mark.parametrize('query', ['推荐艺术课', '艺术课推荐'])
def test_art_is_domain_not_exact_course(query):
    profile = nodes._extract_profile(query, {})
    assert '艺术' in profile['interests']
    assert profile['keywords'] == []

def test_negated_required_is_elective():
    assert nodes._extract_profile('推荐只要选修课，不要必修', {})['course_scope'] == 'elective'

def test_negated_easy_is_not_low_workload():
    assert nodes._extract_profile('不要水课，想学到东西', {})['workload_preference'] != 'low'

def test_local_teacher_hard_constraint():
    assert nodes._extract_profile('推荐轻松的历史课，只要王老师', {})['_hard_preferences'] == ['preferred_teachers']

@pytest.mark.parametrize('query', ['水课有哪些', '有没有水课', '有哪些轻松课', '好拿分的课有哪些'])
def test_colloquial_discovery_is_recommendation(query):
    assert nodes._is_recommendation_request(query)

def test_vague_request_clarifies_even_logged_in():
    result = nodes._direct_tool_route({'query': '推荐几门课', 'intent': '选课推荐', 'student_id': 'synthetic', 'user_profile': {'major': '计算机科学'}, 'tool_results': []})
    assert result['decision'] == 'clarify'

from agents.qa.recommendation import parse_recommendation_request as parse, merge_recommendation_request as merge

def test_scope_clearing_and_followup_preserves_workload():
    request = merge(parse('只看培养方案必修课推荐'), parse('推荐全校轻松课'))
    assert request['mode'] == 'discovery'
    assert request['program_only'] is False
    assert request['required_status'] == 'any'
    request = merge(request, parse('换成文化艺术类的课程'))
    assert request['preferences']['workload'] == 'low'
    assert request['domains'] == ['艺术', '文化']

@pytest.mark.parametrize('reply', ['轻松一点', '艺术类的', '随便都行'])
def test_clarification_reply_continues(reply):
    result = nodes._direct_tool_route({'query': reply, 'intent': '未知', 'chat_history': [{'role': 'user', 'content': '推荐几门课'}, {'role': 'assistant', 'content': '你想找轻松通识课，还是按培养方案规划课程？'}]})
    assert result['decision'] == 'call_tool'
    assert result['tool_calls'][0]['args']['request']['mode'] == 'discovery'

def test_discovery_enrichment_never_loads_personal_data(monkeypatch):
    def forbidden(*a): raise AssertionError('discovery requested private data')
    for name in ('_load_gpa', '_load_personal_tree', '_load_taken_courses'):
        monkeypatch.setattr(nodes, name, forbidden)
    args = {'profile': {'course_scope': 'required'}, 'personal_tree': {'old': True}}
    nodes._enrich_recommend_args(args, {'query': '推荐全校轻松课'}, 'synthetic')
    assert args['request']['mode'] == 'discovery'
    assert args['profile']['course_scope'] == 'all'
    assert 'personal_tree' not in args

def test_vague_route_blocks_web_fallback():
    assert nodes._direct_tool_route({'query': '推荐几门课', 'intent': '选课推荐'})['clarification_needed'] is True

@pytest.mark.parametrize('query', ['推荐培养方案以外的艺术通识课', '不要按我的培养方案推荐，推荐全校轻松课'])
def test_program_word_in_discovery_does_not_hijack_route(query):
    result = nodes._direct_tool_route({'query': query, 'intent': '培养方案', 'student_id': 'synthetic', 'user_profile': {'major': '计算机科学', 'grade': '2025'}})
    assert result['tool_calls'][0]['tool'] == 'recommend_courses'
    assert result['tool_calls'][0]['args']['request']['mode'] == 'discovery'

def test_general_and_elective_are_independent():
    request = parse('推荐一些通识选修课')
    assert request['categories'] == ['general']
    assert request['required_status'] == 'elective'

def test_negated_domain_is_excluded():
    request = parse('别推荐物理，想要音乐课')
    assert request['excluded_domains'] == ['物理']
    assert request['domains'] == ['音乐']

def test_llm_fallback_still_clarifies_vague_request():
    result = nodes._think_fallback({'query': '推荐几门课', 'intent': '选课推荐', 'llm_down': True})
    assert result['decision'] == 'clarify'
    assert result['clarification_needed'] is True

def test_parser_identifies_real_specific_course_without_turning_domain_into_name():
    assert parse('图论课推荐')['course_names'] == ['图论']
    assert parse('推荐艺术课')['course_names'] == []

def test_new_topic_does_not_inherit_old_recommendation():
    from agents.qa.recommendation import request_from_state
    request = request_from_state({'query': '推荐几门课', 'chat_history': [{'role': 'user', 'content': '推荐轻松艺术课'}, {'role': 'assistant', 'content': '这些可供参考'}, {'role': 'user', 'content': '明天天气怎么样'}]})
    assert request['domains'] == []
    assert request['preferences'] == {}


def test_workload_refinement_keeps_previous_subject_until_a_new_direction():
    from agents.qa.recommendation import is_recommendation_followup, request_from_state
    history = [{'role': 'user', 'content': '推荐几门人工智能课程'},
               {'role': 'assistant', 'content': '这些课程可供参考。'}]
    state = {'query': '最好作业少一点', 'chat_history': history}
    assert is_recommendation_followup(state)
    request = request_from_state(state)
    assert request['domains'] == ['人工智能'] and request['preferences']['workload'] == 'low'
    history.append({'role': 'user', 'content': state['query']})
    request = request_from_state({'query': '我想换个方向，推荐摄影相关的课', 'chat_history': history})
    assert request['domains'] == ['摄影'] and 'domains' not in request['hard_fields']
    assert request['preferences']['workload'] == 'low'

def test_domain_scope_and_interest_have_different_hardness():
    assert 'domains' in parse('推荐艺术课')['hard_fields']
    assert 'domains' not in parse('对艺术感兴趣，推荐几门课')['hard_fields']

def test_negated_and_unrestricted_general_category():
    request = parse('不要通识课，推荐轻松课')
    assert request['categories'] == []
    assert request['excluded_categories'] == ['general']
    unrestricted = merge(request, parse('不限通识'))
    assert unrestricted['categories'] == []
    assert unrestricted['excluded_categories'] == []

@pytest.mark.parametrize('query', ['艺术史怎么复习', '什么是文化'])
def test_shared_domain_new_question_does_not_become_recommendation(query):
    state = {'query': query, 'intent': '世界知识', 'chat_history': [{'role': 'user', 'content': '推荐轻松艺术课'}]}
    result = nodes._direct_tool_route(state)
    assert not result or all(call['tool'] != 'recommend_courses' for call in result.get('tool_calls', []))
    from agents.qa.recommendation import request_from_state
    assert request_from_state(state)['preferences'] == {}

def test_reselect_excluded_domain_and_reverse():
    request = merge(parse('推荐轻松课，不要音乐，不要物理'), parse('改成音乐课'))
    assert request['domains'] == ['音乐']
    assert request['excluded_domains'] == ['物理']
    assert merge(request, parse('不要音乐'))['domains'] == []

@pytest.mark.parametrize('reply', ['艺术类的', '随便都行'])
def test_embedding_world_classifier_does_not_bypass_recommendation_reply(monkeypatch, reply):
    from types import SimpleNamespace
    from agents.qa.graph import _route_after_parse
    monkeypatch.setattr(nodes, '_get_rewrite_worker', lambda: SimpleNamespace(enabled=lambda: False))
    monkeypatch.setattr(nodes, 'classify', lambda q: {'intent': '世界知识', 'top3': []})
    monkeypatch.setattr(nodes, '_get_faq_store', lambda: SimpleNamespace(search=lambda *a, **kw: {'results': [], 'found': False}))
    state = {'query': reply, 'chat_history': [{'role': 'user', 'content': '推荐几门课'}, {'role': 'assistant', 'content': '你想找轻松通识课，还是按培养方案规划课程？'}]}
    state.update(nodes.embedding_parse(state))
    assert _route_after_parse(state) == 'think'
    assert nodes.think(state)['tool_calls'][0]['tool'] == 'recommend_courses'
