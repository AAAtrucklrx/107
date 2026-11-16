"""Offline routing audit: synthetic bundles, no network or account access."""
import asyncio, json, sys
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from agents.qa.domain import is_pure_greeting
from xiaowo_web.chat.models import AnswerBundle,QaRunRequest
from xiaowo_web.auth.models import Principal
from xiaowo_web.evidence.runner import EvidenceAwareRunner
from xiaowo_web.chat.diagnostics import run_diagnostics

class Local:
    calls=0
    async def run(self,request):
        self.calls+=1
        return AnswerBundle(markdown='合成闲聊回复',intent='闲聊',claims=[{'kind':'chitchat','status':'confirmed'}],retrieval={'candidates_found':False,'candidate_count':12},terminal_reason='local_answer')
class Web:
    calls=0
    async def answer(self,*args,**kwargs):
        self.calls+=1
        return AnswerBundle(markdown='合成联网不足',terminal_reason='EVIDENCE_INSUFFICIENT')
async def main():
    results=[]
    for q in ['你好呀','早上好','早安','晚上好','你好，查一下我的成绩']:
        local,web=Local(),Web()
        runner=EvidenceAwareRunner(local,web)
        req=QaRunRequest(run_id='synthetic',question=q,requested_mode='auto',effective_mode='auto',principal=Principal('','anonymous',{},False,'synthetic'),conversation_id=None)
        # Isolate the outer policy: no classifier/model/web service is invoked.
        with patch('xiaowo_web.evidence.runner._is_world_query',return_value=False):
            bundle=await runner.run(req)
        results.append({'question':q,'greeting_rule':is_pure_greeting(q),'local_calls':local.calls,'web_calls':web.calls,'terminal':bundle.terminal_reason,'timings':run_diagnostics(bundle,0)['phase_timings_ms']})
        runner._world_executor.shutdown(wait=False)
    print(json.dumps(results,ensure_ascii=False,indent=2))
asyncio.run(main())
