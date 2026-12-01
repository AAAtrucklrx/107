import os,sys,asyncio,time,json,socket
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
sys.path.insert(0,os.getcwd())
from unittest.mock import patch
from contextlib import ExitStack
from langchain_core.runnables import RunnableLambda
from langchain_core.messages import AIMessage
from agents.qa import nodes,graph
from xiaowo_web.chat.runner import LegacyQaRunner
from xiaowo_web.chat.models import QaRunRequest
from xiaowo_web.auth.models import Principal
from xiaowo_web.evidence.runner import EvidenceAwareRunner
results={}
def blocked(*a,**k):raise AssertionError('network forbidden in audit probe')
with ExitStack() as s:
 s.enter_context(patch.object(socket.socket,'connect',blocked))
 s.enter_context(patch('knowledge.reranker.prewarm',lambda:None));s.enter_context(patch('knowledge.vector_store.prewarm_embedder',lambda:None))
 # A: actual act retrieve behavior, synthetic store only.
 calls=[]
 class Store:
  def search(self,q,top_k=12):
   calls.append(q)
   return {'found':True,'results':[{'id':q,'content':'合成的有效校园材料','score':0.99,'source':'合成资料'}]}
 with patch.object(nodes,'_get_faq_store',lambda:Store()):
  value=nodes.act({'decision':'retrieve','retrieve_query':'主查询','sub_queries':['子一','子二','子三','子四'],'candidates':[],'candidates_found':False})
  results['retrieve_found_and_limit']={'search_calls':len(calls),'candidates':len(value['candidates']),'all_searches_found':True,'final_candidates_found':value['candidates_found']}
 # B: actual graph + adapters with fixed classifier, no database, no network.
 counts={'world_generation':0,'needs_web_judge':0,'other_model':0}
 def fake_model(prompt):
  text=prompt.to_string()
  if '是否需要联网获取最新信息' in text:
   counts['needs_web_judge']+=1;return AIMessage(content='不需要')
  if '非校内' in text or '通用知识' in text or '世界知识' in text:
   counts['world_generation']+=1
  else: counts['other_model']+=1
  return AIMessage(content='合成常识回答：光的散射会影响天空颜色。非联网核实，仅供参考。')
 class Empty:
  def search(self,*a,**k):return {'found':False,'results':[]}
 class Pipeline:
  calls=0
  async def answer(self,*a,**k): self.calls+=1;raise AssertionError('unexpected web')
 with ExitStack() as p:
  p.enter_context(patch.object(graph,'_ensure_services',lambda:None))
  p.enter_context(patch.object(graph,'_compiled_graph',None))
  p.enter_context(patch.object(nodes,'classify',lambda q:{'intent':'世界知识','top3':[{'intent':'世界知识','score':0.9}],'method':'embedding'}))
  p.enter_context(patch.object(nodes,'_get_faq_store',lambda:Empty()))
  p.enter_context(patch.object(nodes,'create_llm',lambda **k:RunnableLambda(fake_model)))
  p.enter_context(patch('utils.llm_client.create_llm',lambda **k:RunnableLambda(fake_model)))
  local=LegacyQaRunner(graph.run_qa);web=Pipeline();runner=EvidenceAwareRunner(local,web)
  req=QaRunRequest('synthetic','为什么天空是蓝色的','auto','auto',Principal('','anonymous',{},False,'synthetic'),None)
  bundle=asyncio.run(runner.run(req));local.close();runner._world_executor.shutdown(wait=True)
  results['world_duplicate']={**counts,'web_calls':web.calls,'final_intent':bundle.intent,'final_phase_timings':bundle.retrieval.get('phase_timings_ms'),'completion_reason':bundle.retrieval.get('completion_reason')}
 # C: actual parse join order, bounded synthetic worker.
 timeline=[];start=time.monotonic()
 class Worker:
  timeout=.06
  def enabled(self):return True
  def rewrite(self,*a,**k):time.sleep(.09);return ('合成改写',90,False)
 class Track:
  def search(self,*a,**k):timeline.append(round((time.monotonic()-start)*1000,2));return {'found':False,'results':[]}
 with patch.object(nodes,'_get_rewrite_worker',lambda:Worker()),patch.object(nodes,'_get_faq_store',lambda:Track()),patch.object(nodes,'classify',lambda q:{'intent':'知识问答','top3':[{'intent':'知识问答','score':.8}],'method':'embedding'}):
  value=nodes.embedding_parse({'query':'那门呢','chat_history':[{'role':'user','content':'合成课程问题'}]})
  results['rewrite_wait']={'scaled_budget_ms':60,'retrieval_started_after_ms':timeline[0],'reported_rewrite_ms':value['rewrite_ms'],'fallback':value['rewrite_fallback']}
 time.sleep(.04)
print(json.dumps(results,ensure_ascii=False,indent=2))
# D: cancelling the awaiting task does not interrupt an executing synchronous graph.
import threading
started=threading.Event();finish=threading.Event();effects=[]
def slow_graph(*a,**k):
 started.set();finish.wait(1);effects.append('synthetic_work_completed');return {'answer':'合成答复','intent':'知识问答'}
async def check_cancel():
 with patch('knowledge.reranker.prewarm',lambda:None),patch('knowledge.vector_store.prewarm_embedder',lambda:None):
  local=LegacyQaRunner(slow_graph)
  req=QaRunRequest('synthetic-cancel','合成查询','local','local',Principal('','anonymous',{},False,'s'),None)
  task=asyncio.create_task(local.run(req))
  while not started.is_set():await asyncio.sleep(.001)
  task.cancel()
  try:await task
  except asyncio.CancelledError:pass
  finish.set()
  await asyncio.sleep(.03)
  local.close()
  return {'awaiting_task_cancelled':task.cancelled(),'background_work_completed':bool(effects),'real_writes':False}
results['cancellation']=asyncio.run(check_cancel())
print('FINAL_JSON='+json.dumps(results,ensure_ascii=False))
