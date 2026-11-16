"""Only evidence consumed by discovery composition may support its answer."""
import asyncio
from dataclasses import replace
from types import SimpleNamespace
import pytest
from tests.web.test_legacy_runner import _request
from xiaowo_web.chat.runner import LegacyQaRunner


@pytest.mark.parametrize('kind,retain_candidates', [
    ('discovery', False), ('mixed', True), ('program_plan', True),
    ('exact_course', True), ('generic', True),
])
def test_runner_discovery_sources_match_compose_evidence(kind, retain_candidates):
    candidate = {'id': 'unrelated-policy', 'title': '毕业学分政策',
                 'source': '教务处：https://www.teach.ustc.edu.cn/policy',
                 'content': '第二课堂及毕业要求说明', 'score': .9, 'is_official': True}
    approved_candidate = {**candidate, 'id': 'approved-policy',
                          'source': '教务处：https://www.teach.ustc.edu.cn/approved',
                          'content': '另一个未用于课程发现的制度片段'}
    discovery = {'tool': 'recommend_courses', 'status': 'done',
                 'result': {'mode': 'discovery', 'source': 'public_catalog',
                            'outcome': 'ok', 'recommendations': [{'name': '音乐赏析'}]}}
    tools = [discovery]
    if kind == 'mixed':
        tools.append({'tool': 'search_faq', 'status': 'done', 'result': {'outcome': 'ok', 'answer': '制度说明'}})
    elif kind == 'program_plan':
        tools = [{**discovery, 'result': {**discovery['result'], 'mode': 'program_plan'}}]
    elif kind == 'exact_course':
        tools = [{**discovery, 'result': {**discovery['result'], 'source': 'exact_course'}}]
    elif kind == 'generic':
        tools = []
    def qa(*args, **kwargs):
        return {'answer': '这些课程可供参考。', 'intent': '选课推荐',
                'tool_results': tools, 'candidates': [candidate], 'candidates_found': True}
    runner = LegacyQaRunner(qa, approved_retriever=SimpleNamespace(search=lambda *args: {
        'results': [approved_candidate], 'found': True}))
    try:
        answer = asyncio.run(runner.run(replace(_request(), question='推荐音乐课')))
    finally:
        runner.close()
    local_sources = [s for s in answer.sources if not s.get('tool')]
    assert bool(local_sources) is retain_candidates
    assert answer.retrieval['candidates_found'] is retain_candidates
    assert answer.retrieval['candidate_count'] == (2 if retain_candidates else 0)
    assert bool(answer.cache_source_hashes) is retain_candidates
    local_evidence = [e for claim in answer.claims for e in claim['evidence'] if e['evidence_type'] == 'local']
    assert bool(local_evidence) is retain_candidates
    if tools:
        assert any(source.get('tool') == 'recommend_courses' for source in answer.sources)
