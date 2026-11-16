"""Synthetic regressions for the 2026-10-29 answer-chain audit."""
import asyncio
import threading
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from agents.qa import nodes
from tools import course_tools
from xiaowo_web.chat.models import AnswerBundle
from xiaowo_web.chat.runner import _tool_records
from xiaowo_web.evidence import runner as evidence
from tests.web.test_evidence_runner import _FixedRunner, _StubPipeline, _request


@pytest.mark.parametrize('tool,scope,personal', [
    ('analyze_teacher', 'public', False), ('find_empty_room', 'public', False),
    ('query_grade', 'public', True), ('get_my_young_pending', 'account', True),
    ('unknown_extension', None, True),
])
def test_tool_source_scope_and_tags_are_consistent(tool, scope, personal):
    result = {'source': 'real', 'courses': [{'name': '合成条目'}]}
    if scope:
        result['scope'] = scope
    source = _tool_records([{'tool': tool, 'status': 'done', 'result': result}])[0][0]
    assert ('personal' in source['tags']) is personal
    assert source['scope'] == ('account' if personal else 'public')
    bundle = AnswerBundle(markdown='公开课程评价', sources=[source], terminal_reason='local_answer')
    assert (evidence._local_merge_hint(bundle) is None) is personal


@pytest.mark.parametrize('query', ['我的教秘是谁', '我的学院转专业流程是什么', '我的手机怎么关闭通知'])
def test_possessive_word_alone_does_not_make_public_question_private(query):
    assert not evidence._needs_personal_data(query)


def test_world_fallback_can_be_cancelled_without_blocking_event_loop(monkeypatch):
    release = threading.Event()
    def blocked(_question):
        release.wait(0.5)
        return AnswerBundle(markdown='合成答案')
    monkeypatch.setattr(evidence, '_is_world_query', lambda q: True)
    monkeypatch.setattr(evidence, '_llm_judge_needs_web', lambda q: False)
    monkeypatch.setattr(evidence, '_world_answer', blocked)
    runner = evidence.EvidenceAwareRunner(_FixedRunner(AnswerBundle(markdown='未查到')), _StubPipeline())
    async def run():
        try:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(runner.run(_request('解释二叉树')), timeout=0.03)
        finally:
            release.set()
            await runner.close()
    asyncio.run(run())


@pytest.mark.parametrize('tool', ['query_grade', 'calc_gpa'])
def test_official_grade_summary_retains_all_metrics_scope_and_cache_time(tool):
    stats = dict(gpa=3.712, completed_credits=61, failed_credits=2,
                 total_credits=63, weighted_score=87.123, arithmetic_score=86.456)
    result = dict(grade_contract_version=2, source='fallback', stale=True,
                  fetched_at='2026-10-28T12:00:00Z', semester='2025-2026-1',
                  message='刷新暂未成功，沿用上次正式成绩单。',
                  grades=[], details=[], overview=stats, **stats)
    text = nodes._build_tool_summary([{'tool': tool, 'status': 'done', 'result': result}])
    for value in stats.values():
        assert str(value) in text
    assert '2025-2026-1' in text and result['fetched_at'] in text
    assert '正式成绩' in text and result['message'] in text
    assert '模拟' not in text


def test_empty_room_uses_exact_clock_range_and_half_open_boundaries(monkeypatch):
    timetable = {key: [] for key in ('lessons', 'tmpLessons', 'roomOccupies', 'exams', 'makeupExams', 'tmpExams')}
    timetable['lessons'] = [
        {'buildingCode': 12, 'classroomName': 'B101', 'start': '08:00', 'end': '10:00'},
        {'buildingCode': 12, 'classroomName': 'B102', 'start': '12:00', 'end': '14:00'},
        {'buildingCode': 12, 'classroomName': 'B103', 'start': '11:59', 'end': '13:00'},
    ]
    def get_timetable(day):
        assert day == '2026-10-29'
        return {'timetable': timetable}
    monkeypatch.setattr(course_tools, '_catalog', lambda: SimpleNamespace(
        get_timetable=get_timetable,
        get_classrooms=lambda: {'rooms': [{'cn': name, 'buildingCode': '12'}
                                          for name in ('B101', 'B102', 'B103')],
                                'version': 'synthetic-v1'}))
    result = course_tools.find_empty_room.invoke({'building': '高新B', 'time_desc': '2026-10-29 10:00到12:00'})
    assert result['source'] == 'real'
    assert '10:00-12:00' in result['time']
    assert result['count'] == 2


@pytest.mark.parametrize('time_desc', ['2026-10-29 25:00到26:00', '2026-10-29 23:00到01:00'])
def test_empty_room_rejects_invalid_or_cross_day_clock_ranges(monkeypatch, time_desc):
    monkeypatch.setattr(course_tools, '_catalog', lambda: pytest.fail('must validate before school call'))
    result = course_tools.find_empty_room.invoke({'building': '高新B', 'time_desc': time_desc})
    assert result['error_code'] == 'INVALID_TIME_RANGE'


@pytest.mark.parametrize('private', [False, True])
def test_clarification_is_delivered_without_web_fallback(monkeypatch, private):
    local = AnswerBundle(markdown='哪个教学楼，什么时间段？', retrieval={'clarification_needed': True})
    pipeline = _StubPipeline()
    runner = evidence.EvidenceAwareRunner(_FixedRunner(local), pipeline)
    request = replace(_request('帮我找空教室'), history_context_private=private)
    assert asyncio.run(runner.run(request)) is local
    assert pipeline.calls == 0


@pytest.mark.parametrize('mode', ['auto', 'web'])
def test_account_table_reference_never_goes_to_public_search(mode):
    local = AnswerBundle(markdown='这门课本次未能读取。', retrieval={'effective_query': '合成个人课程的信息'})
    pipeline = _StubPipeline()
    runner = evidence.EvidenceAwareRunner(_FixedRunner(local), pipeline)
    request = replace(_request('第二门呢', mode), history_context_private=True)
    assert asyncio.run(runner.run(request)) is local
    assert pipeline.calls == 0


def test_public_department_query_uses_resolved_query_only(monkeypatch):
    monkeypatch.setattr(evidence, '_is_world_query', lambda q: False)
    resolved = '计算机科学与技术学院 教学秘书 官方联系方式'
    local = AnswerBundle(markdown='暂未找到', retrieval={'public_query': resolved})
    calls = []
    class PublicPipeline(_StubPipeline):
        async def answer(self, query, **kwargs):
            calls.append(query)
            return AnswerBundle(markdown='公开岗位信息', terminal_reason='web_evidence_confirmed')
    runner = evidence.EvidenceAwareRunner(_FixedRunner(local), PublicPipeline())
    asyncio.run(runner.run(_request('我的教秘是谁')))
    assert calls == [resolved]


def test_missing_official_stats_are_not_zero_or_none_strings():
    text = nodes._build_tool_summary([{'tool': 'calc_gpa', 'status': 'done', 'result': {
        'grade_contract_version': 2, 'source': 'real', 'details': [], 'semester': '全部学期'}}])
    assert '教务未提供' in text and 'None' not in text


@pytest.mark.parametrize('source', ['locked', 'unavailable'])
def test_unavailable_grades_are_not_described_as_cached_success(source):
    text = nodes._build_tool_summary([{'tool': 'query_grade', 'status': 'done', 'result': {
        'grade_contract_version': 2, 'source': source, 'grades': [], 'overview': {},
        'message': '没有可用缓存。'}}])
    assert '上次成功读取' not in text
    assert ('需登录' if source == 'locked' else '暂不可用') in text


def test_rewritten_compound_followup_retains_local_part(monkeypatch):
    monkeypatch.setattr(evidence, '_is_world_query', lambda _: False)
    local = AnswerBundle(markdown='合成教师评价：课程讲解清晰。',
        claims=[{'status': 'confirmed'}],
        sources=[{'level': 'tool_result', 'scope': 'public', 'tool': 'analyze_teacher'}],
        terminal_reason='local_answer', retrieval={
            'effective_query': '合成乙老师评价怎么样，还有他的实验室介绍？',
            'candidates_found': False})
    web = AnswerBundle(markdown='合成实验室介绍。', terminal_reason='web_evidence_confirmed')
    runner = evidence.EvidenceAwareRunner(_FixedRunner(local), _StubPipeline(web))
    result = asyncio.run(runner.run(_request('那位老师呢？')))
    assert '课程讲解清晰' in result.markdown and '实验室介绍' in result.markdown


def test_rewritten_current_followup_does_not_fall_back_to_unconfirmed_old_data(monkeypatch):
    monkeypatch.setattr(evidence, '_is_world_query', lambda _: False)
    local = AnswerBundle(markdown='未确认的旧报名办法。', claims=[{'status': 'insufficient'}],
        terminal_reason='local_answer', retrieval={'effective_query': '今年最新的报名规则是什么？'})
    runner = evidence.EvidenceAwareRunner(_FixedRunner(local), _StubPipeline())
    result = asyncio.run(runner.run(_request('那报名规则呢？')))
    assert result.terminal_reason == 'EVIDENCE_INSUFFICIENT'
    assert '旧报名办法' not in result.markdown


@pytest.mark.parametrize('outcome', ['legacy', 'error'])
def test_account_tool_scope_protects_question_even_when_result_is_legacy_or_failed(outcome):
    from xiaowo_web.auth.models import Principal
    local = AnswerBundle(markdown='本次成绩暂未读取。', retrieval={'tool_outcomes': [
        {'tool': 'query_grade', 'scope': 'account', 'outcome': outcome}]})
    pipeline = _StubPipeline()
    runner = evidence.EvidenceAwareRunner(_FixedRunner(local), pipeline)
    request = replace(_request('图论成绩93分算高吗'),
                      principal=Principal('synthetic', 'cas', {}, True, 'synthetic-session'))
    assert asyncio.run(runner.run(request)) is local
    assert pipeline.calls == 0


@pytest.mark.parametrize('tool', ['unknown_extension', 'get_my_young_overview'])
def test_legacy_sources_without_scope_remain_private(tool):
    assert evidence._source_is_personal_data({'level': 'tool_result', 'tool': tool})


def test_readiness_reports_embedding_state_without_initializing_it(monkeypatch):
    from knowledge import intent_classifier
    from xiaowo_web.api.routers.system import ready
    monkeypatch.setattr(intent_classifier, '_default_classifier', None)
    monkeypatch.setattr(intent_classifier.IntentClassifier, '__init__', lambda *_: pytest.fail('health must not initialize embeddings'))
    store = SimpleNamespace(healthcheck=lambda: True)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        settings=SimpleNamespace(web_search_enabled=False), store=store, review_store=store)))
    response = asyncio.run(ready(request))
    payload = json.loads(response.body)
    assert response.status_code == 200
    assert payload['intent_embedding']['initialized'] is False
    assert payload['intent_embedding']['example_count'] == 0
