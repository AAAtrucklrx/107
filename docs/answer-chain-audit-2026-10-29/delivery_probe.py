import sys, asyncio, time, json, tempfile, hashlib
from pathlib import Path
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.models import AnswerBundle, QaRunRequest
from xiaowo_web.chat.runner import _tool_records
from xiaowo_web.chat.manager import ChatManager
from xiaowo_web.storage import WebStore
from xiaowo_web.evidence import runner as er
from xiaowo_web.evidence.pipeline import EvidencePipeline
from xiaowo_web.evidence.models import ExtractedClaim, ExtractedEvidence, SearchHit
from xiaowo_web.evidence.url_security import UrlGuard
from tests.web.helpers import make_settings
from tests.web.test_evidence_pipeline import FakeSearch, FakeCrawler, FixedExtractor, ScriptedRewriter, _page

class Fixed:
    def __init__(self, bundle): self.bundle=bundle
    async def run(self, request): return self.bundle
class Web:
    def __init__(self): self.calls=[]
    async def answer(self, question, **kwargs):
        self.calls.append(kwargs)
        return AnswerBundle(markdown='公开实验室介绍。', claims=[{'text':'公开实验室介绍。','status':'confirmed'}], terminal_reason='web_evidence_confirmed')

async def main():
    reports={}
    with tempfile.TemporaryDirectory(prefix='xiaowa-answer-audit-') as temp:
        settings=make_settings(Path(temp), extra={'XIAOWO_WEB_SIDECAR_ENABLED':'true','XIAOWO_WEB_QUERY_REWRITE':'false'})
        url='https://www.teach.ustc.edu.cn/audit-notice.html'
        markdown='选课通知请通过教务处教学通知栏目查看，具体流程以公告为准。'
        source_id='s-'+hashlib.sha256(url.encode()).hexdigest()[:12]
        pipeline=EvidencePipeline(settings, FakeSearch([SearchHit('教务公告',url)]), FakeCrawler({url:_page(url,markdown)}), url_guard=UrlGuard(lambda h,p:['8.8.8.8']), extractor=FixedExtractor([
            ExtractedClaim(text='无依据：学校将发放一万元补贴。',evidence=()),
            ExtractedClaim(text=markdown,evidence=(ExtractedEvidence(source_id=source_id,relation='supports',quote=markdown),))
        ]),rewriter=ScriptedRewriter([['教务流程']]))
        async def rank(q,r): return r
        pipeline._rerank_hits=rank
        bundle=await pipeline.answer('教务通知在哪里查看？')
        # exact completed-event selection at ChatWorkspace.tsx:840-846
        final_text=next((c['text'] for c in bundle.claims if isinstance(c.get('text'),str) and c['text'].strip()),'')
        reports['first_claim_overwrites_final_answer']={'terminal':bundle.terminal_reason,'backend_markdown':bundle.markdown,'claim_statuses':[c['status'] for c in bundle.claims], 'ui_content_on_completed':final_text,'shows_unsupported_instead_of_safe_answer':final_text!=bundle.markdown}

    sources=[source for source,evidence in _tool_records([{'tool':'analyze_teacher','status':'done','result':{'courses':[{'name':'合成课'}],'source':'real','scope':'public'}}])]
    local=AnswerBundle(markdown='公开教师评价：授课清楚。实验室资料暂未收录。', claims=[{'text':'公开教师评价：授课清楚。','status':'confirmed'}],sources=sources,retrieval={'candidates_found':False,'tool_outcomes':[{'tool':'analyze_teacher','scope':'public','outcome':'legacy'}]},terminal_reason='local_answer')
    req=QaRunRequest('audit','老师评价怎么样，还有老师的实验室介绍？','auto','auto',Principal('','anonymous',{},False,'audit-session'),None)
    web=Web()
    with patch.object(er,'_is_world_query',return_value=False):
        result=await er.EvidenceAwareRunner(Fixed(local),web).run(req)
    reports['public_tool_lost_on_merge']={'scope':sources[0]['scope'],'tags':sources[0]['tags'],'merge_hint':web.calls[0].get('local_hint'),'final_markdown':result.markdown,'local_evaluation_lost':'授课清楚' not in result.markdown}

    req=QaRunRequest('world','解释什么是二叉树','auto','auto',Principal('','anonymous',{},False,'audit-session'),None)
    def slow_world(question):
        time.sleep(.3)
        return AnswerBundle(markdown='合成世界知识回答',terminal_reason='local_answer')
    start=time.monotonic(); tick=[]
    async def heartbeat():
        await asyncio.sleep(.04); tick.append(time.monotonic()-start)
    with patch.object(er,'_is_world_query',return_value=True),patch.object(er,'_llm_judge_needs_web',return_value=False),patch.object(er,'_world_answer',side_effect=slow_world):
        beat=asyncio.create_task(heartbeat())
        try:
            world=await asyncio.wait_for(er.EvidenceAwareRunner(Fixed(AnswerBundle(markdown='本地无法确认',terminal_reason='local_answer')),Web()).run(req),timeout=.06)
            outcome='returned_after_deadline_without_timeout'
        except TimeoutError: outcome='timeout'
        await beat
    reports['world_sync_blocks_event_loop']={'budget_seconds':.06,'elapsed_seconds':round(time.monotonic()-start,3),'heartbeat_expected_seconds':.04,'heartbeat_actual_seconds':round(tick[0],3),'outcome':outcome}

    with tempfile.TemporaryDirectory(prefix='xiaowa-timeout-audit-') as temp:
        settings=make_settings(Path(temp),extra={'XIAOWO_GENERATION_TIMEOUT_SECONDS':'0.05','XIAOWO_RUN_TIMEOUT_SECONDS':'2'})
        store=WebStore(settings);store.initialize()
        class TimeoutRunner:
            async def run(self,request):
                request.emit_delta('合成的部分回答。'); await asyncio.sleep(.3)
        manager=ChatManager(settings,store,TimeoutRunner())
        principal=Principal('synthetic-student','cas',{},False,'synthetic-session')
        run=await manager.create_run(principal=principal,question='解释测试概念',mode='local',conversation_id=None)
        await asyncio.gather(*list(manager._tasks.values()))
        events=store.list_events(run['run_id']); conversation=store.get_conversation(run['conversation_id'],principal.history_owner_key)
        reports['partial_timeout_lost_from_history']={'terminal':events[-1]['data']['terminal_reason'],'visible_delta_count':sum(e['type']=='answer.delta' for e in events),'history_message_count':len(conversation['messages'])}
    print(json.dumps(reports,ensure_ascii=False,indent=2))
asyncio.run(main())
