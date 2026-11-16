"""Cross-layer completion contracts, with external services replaced only."""
import asyncio
from dataclasses import replace
import pytest
from agents.qa.domain import is_pure_greeting
from agents.qa import nodes
from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.models import AnswerBundle, QaRunRequest
from xiaowo_web.chat.runner import LegacyQaRunner
from xiaowo_web.chat.diagnostics import run_diagnostics
from xiaowo_web.evidence import runner as mod


def request(q):
    return QaRunRequest(run_id='synthetic',question=q,requested_mode='auto',effective_mode='auto',principal=Principal('','anonymous',{},False,'s'),conversation_id=None)
class Local:
    def __init__(self,bundle): self.bundle=bundle; self.calls=0
    async def run(self,q): self.calls+=1; return self.bundle
class Web:
    def __init__(self,fail=False): self.calls=0; self.fail=fail
    async def answer(self,*a,**kw):
        self.calls+=1
        if self.fail: raise RuntimeError('synthetic')
        return AnswerBundle(markdown='未找到证据',terminal_reason='EVIDENCE_INSUFFICIENT')
def chat(**signal):
    return AnswerBundle(markdown='很高兴和你聊天。',intent='闲聊',claims=[{'kind':'chitchat','status':'confirmed'}],retrieval={'candidates_found':False,**signal},terminal_reason='local_answer')

def run(q,bundle,monkeypatch,judge=True,fail=False):
    local,web=Local(bundle),Web(fail)
    monkeypatch.setattr(mod,'_is_world_query',lambda q:False)
    monkeypatch.setattr(mod,'_llm_judge_answered',lambda *a:judge)
    runner=mod.EvidenceAwareRunner(local,web)
    try: result=asyncio.run(runner.run(request(q)))
    finally: runner._world_executor.shutdown(wait=False)
    return result,local,web

@pytest.mark.parametrize('q',['早上好','早安！','晚上好呀','午安','晚安'])
def test_greeting_fast_path(q,monkeypatch):
    result,local,web=run(q,chat(),monkeypatch)
    assert local.calls==web.calls==0
    assert result.retrieval['completion_reason']=='conversation_complete'

@pytest.mark.parametrize('q',['早上好，查一下我的成绩','早安，今天会下雨吗','晚上好，最新通知是什么'])
def test_greeting_with_task_is_not_fast_path(q):
    assert not is_pure_greeting(q)


def test_completed_conversation_not_in_greeting_list_stops(monkeypatch):
    q='你能帮我做什么'
    out=nodes.compose({'query':q,'intent':'闲聊','chitchat':True})
    assert out['conversation_complete'] is True
    result,local,web=run(q,chat(conversation_complete=True),monkeypatch,judge=False)
    assert local.calls==1 and web.calls==0
    assert result.retrieval['completion_reason']=='conversation_complete'


def test_unlisted_classified_chat_uses_answer_judge_not_knowledge_hit(monkeypatch):
    result,local,web=run('见到你真开心',chat(),monkeypatch)
    assert local.calls==1 and web.calls==0

@pytest.mark.parametrize('judge',[False,None])
def test_misclassified_factual_question_not_silently_finished(monkeypatch,judge):
    result,local,web=run('早上好，今天会下雨吗',chat(),monkeypatch,judge=judge)
    assert local.calls==web.calls==1
    assert not result.retrieval.get('conversation_complete')

@pytest.mark.parametrize('fail',[False,True])
def test_web_attempt_retained_when_final_answer_is_local(monkeypatch,fail):
    bundle=AnswerBundle(markdown='本地已有部分说明',claims=[{'kind':'factual','status':'confirmed'}],retrieval={'candidates_found':False},terminal_reason='local_answer')
    result,_,web=run('某校办事条件是什么',bundle,monkeypatch,fail=fail)
    data=run_diagnostics(result,50)
    assert web.calls==1 and result is bundle
    assert data['web_attempted'] is True
    assert data['phase_timings_ms']['public_evidence']>=0
    assert data['completion_reason'] in {'web_insufficient_local_fallback','web_error_local_fallback'}


def test_adapter_removes_unmatched_sources_from_actual_chat(monkeypatch):
    monkeypatch.setattr('knowledge.reranker.prewarm',lambda:None)
    monkeypatch.setattr('knowledge.vector_store.prewarm_embedder',lambda:None)
    def graph(*a,**kw):
        return {'answer':'很高兴和你聊天。','intent':'闲聊','candidates_found':False,'candidates':[{'id':'unrelated','content':'无关办事材料','source':'学校'}],'tool_results':[],'error':''}
    runner=LegacyQaRunner(graph)
    try: bundle=asyncio.run(runner.run(request('见到你真开心')))
    finally: runner.close()
    assert not bundle.sources and '[' not in bundle.markdown


def test_uncertain_claim_is_not_answered(monkeypatch):
    bundle=AnswerBundle(markdown='没有证据',claims=[{'kind':'factual','status':'insufficient'}])
    assert asyncio.run(mod._local_answered(bundle,'某校政策是什么')) is False


def test_explicit_web_mode_records_attempt(monkeypatch):
    local,web=Local(chat()),Web()
    runner=mod.EvidenceAwareRunner(local,web)
    req=replace(request('某校最新公告'),effective_mode='web')
    try: result=asyncio.run(runner.run(req))
    finally: runner._world_executor.shutdown(wait=False)
    assert local.calls==0 and web.calls==1
    assert run_diagnostics(result,50)['web_attempted'] is True
    assert result.retrieval['phase_timings_ms']['public_evidence']>=0


def test_false_chat_label_does_not_create_completion_contract():
    out=nodes.compose({'query':'早上好，今天会下雨吗','intent':'闲聊','candidates_found':False})
    assert not out.get('conversation_complete')


def test_pending_public_task_overrides_conversation_marker(monkeypatch):
    bundle=chat(conversation_complete=True,unanswered_public_tasks=['rules'])
    result,local,web=run('某校第二课堂规则',bundle,monkeypatch)
    assert web.calls==1


def test_diagnostic_route_fields_are_allowlisted():
    data=run_diagnostics(chat(completion_reason='secret text',web_attempted='private'),0)
    assert data['completion_reason'] is None and data['web_attempted'] is None

@pytest.mark.parametrize('q',['谢谢你，先查学校最新通知，我再想想','感谢你，帮我查成绩再考虑一下','谢谢，今天会下雨吗，我再看看'])
def test_thanks_must_not_swallow_an_embedded_task(q):
    from agents.qa.domain import conversation_only
    assert not conversation_only(q)
    out=nodes.compose({'query':q,'intent':'闲聊','candidates_found':False})
    assert not out.get('conversation_complete')

@pytest.mark.parametrize('q',['谢谢你，我再想想','谢谢，我先考虑一下','感谢你，再看看'])
def test_pure_thanks_deferral_is_complete(q):
    from agents.qa.domain import conversation_only
    assert conversation_only(q)


def test_completion_marker_survives_real_adapter_and_outer_runner(monkeypatch):
    monkeypatch.setattr('knowledge.reranker.prewarm',lambda:None)
    monkeypatch.setattr('knowledge.vector_store.prewarm_embedder',lambda:None)
    def graph(q,**kw):
        state={'query':q,'intent':'闲聊','chitchat':True,'candidates_found':False,'tool_results':[]}
        return {**state,**nodes.compose(state)}
    local,web=LegacyQaRunner(graph),Web()
    runner=mod.EvidenceAwareRunner(local,web)
    monkeypatch.setattr(mod,'_llm_judge_answered',lambda *a:pytest.fail('deterministic completion needs no judge'))
    try: result=asyncio.run(runner.run(request('你能帮我做什么')))
    finally: local.close();runner._world_executor.shutdown(wait=False)
    assert web.calls==0 and result.retrieval['completion_reason']=='conversation_complete'
    assert '校园活动' in result.markdown and result.sources==[]
