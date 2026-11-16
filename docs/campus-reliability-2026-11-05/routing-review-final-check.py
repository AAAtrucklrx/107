"""Independent decision-only review; never executes tools, models or school calls."""
import json,logging,hashlib,sys
from pathlib import Path
from datetime import datetime,timezone
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
logging.disable(logging.CRITICAL)
from agents.qa import nodes

def state(query,intent='查成绩'):
 return {'query':query,'student_id':'SYNTHETIC-ONLY','intent':intent,'tool_results':[],
         'user_profile':{'college':'计算机学院','major':'计算机科学与技术','grade':'2025'},
         'chat_history':[],'rounds':0,'candidates':[],'llm_down':True}

def run_rounds(s):
 rows=[]
 for n in range(3):
  out=nodes.think(s)
  rows.append({'round':n+1,'decision':out.get('decision'),'calls':out.get('tool_calls',[]),'clarification':out.get('clarify_question','')})
  s['tool_results'] += [{'tool':c['tool'],'status':'done','args':c.get('args',{}),'result':{'source':'synthetic-review','data':[]}} for c in out.get('tool_calls',[])]
  s['rounds']+=1
  if out.get('decision') in ('compose','clarify'):break
 return rows

results={}
with patch.object(nodes,'create_llm',side_effect=AssertionError('Model execution prohibited')),patch.object(nodes,'_get_rewrite_worker',lambda:SimpleNamespace(enabled=lambda:False)),patch.object(nodes,'_get_faq_store',lambda:SimpleNamespace(search=lambda *a,**k:{'results':[],'found':False})):
 q='先查一下我的成绩，再把明天下午三点组会添加到日程'
 rows=run_rounds(state(q));results['read_then_write']={'query':q,'rows':rows}
 assert [c['tool'] for c in rows[0]['calls']]==['query_grade']
 assert 'course_name' not in rows[0]['calls'][0]['args'],rows[0]
 assert [c['tool'] for c in rows[1]['calls']]==['add_event']
 args=rows[1]['calls'][0]['args']
 assert args['title']=='组会'
 assert args['start_time'].endswith('T15:00:00') and args['end_time'].endswith('T16:00:00')
 assert rows[2]['decision']=='compose' and not rows[2]['calls']
 q='解释一下图论里的欧拉回路，顺便查一下我图论的成绩'
 s=state(q)
 with patch.object(nodes,'classify',lambda q:{'intent':'查成绩','top3':[]}):p=nodes.embedding_parse(s)
 assert not p['world_knowledge']
 out=nodes.think({**s,**p})
 assert [c['tool'] for c in out['tool_calls']]==['query_grade']
 assert out['tool_calls'][0]['args'].get('course_name')=='图论',out
 results['explicit_course']={'query':q,'calls':out['tool_calls']}
 for key,q in [('how_to','怎么在我的日程里添加一个活动？'),('missing_time','帮我把组会添加到我的日程'),('missing_clock','把明天组会加入我的日程')]:
  rows=run_rounds(state(q,'知识问答'));results[key]={'query':q,'rows':rows}
  assert not any(c['tool']=='add_event' for r in rows for c in r['calls']),rows
  if key!='how_to':assert rows[-1]['decision']=='clarify',rows
report={'created_at':datetime.now(timezone.utc).isoformat(),'mode':'Synthetic decisions and supplied empty tool results only; no tool execution','source_sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in ('agents/qa/domain.py','agents/qa/recommendation.py','agents/qa/nodes.py')},'checks':results,'status':'passed'}
(ROOT/'docs/campus-reliability-2026-11-05/routing-review-final-check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print('Independent final review checks passed')
