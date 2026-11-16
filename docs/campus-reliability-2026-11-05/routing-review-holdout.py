import sys,json,logging,hashlib
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
if sys.argv[1]=='before':sys.path.insert(0,str(root/'.superpowers/sdd/2026-11-05-campus-reliability/baseline'))
logging.disable(logging.CRITICAL)
from agents.qa import nodes
from agents.qa import domain
cases=[
 ('H01','不用推荐课程了但帮我查一下本学期成绩','查成绩'),
 ('H02','先查一下我的成绩，再把明天下午三点组会添加到日程','查成绩'),
 ('H03','解释一下图论里的欧拉回路，顺便查一下我图论的成绩','查成绩'),
 ('H04','我成绩还没出，推荐几个校园活动','活动推荐'),
 ('H05','不要推荐作业多的课','选课推荐'),
 ('H06','不用推荐新活动但帮我看看已经报名的活动','活动推荐'),
 ('H07','推荐几门通识课，再推荐两个校园讲座','选课推荐'),
 ('H08','我喜欢看电影，推荐几门艺术通识课','选课推荐'),
]
rows=[]
with patch.object(nodes,'_get_rewrite_worker',lambda:SimpleNamespace(enabled=lambda:False)),patch.object(nodes,'_get_faq_store',lambda:SimpleNamespace(search=lambda *a,**k:{'results':[],'found':False})),patch.object(nodes,'_load_gpa',lambda *a:None),patch.object(nodes,'_load_taken_courses',lambda *a:[]),patch.object(nodes,'_load_personal_tree',lambda *a:None),patch.object(nodes,'create_llm',side_effect=AssertionError('network model prohibited')):
 for ident,q,intent in cases:
  state={'query':q,'student_id':'SYNTHETIC-ONLY','user_profile':{'college':'计算机学院','major':'计算机科学与技术','grade':'2025'},'intent':intent,'tool_results':[],'chat_history':[],'rounds':0,'candidates':[],'llm_down':True}
  with patch.object(nodes,'classify',lambda q:{'intent':intent,'top3':[]}): parsed=nodes.embedding_parse(state)
  direct=nodes.think(state)
  final=parsed if parsed.get('world_knowledge') else {**parsed,**nodes.think({**state,**parsed})}
  rows.append({'id':ident,'query':q,'classification':intent,'active_text':getattr(domain,'active_task_text',lambda q:q)(q),'world':parsed.get('world_knowledge'),'decision':final.get('decision'),'tools':[c['tool'] for c in final.get('tool_calls',[])],'direct_tools':[c['tool'] for c in direct.get('tool_calls',[])],'direct_decision':direct.get('decision'),'direct_thoughts':direct.get('thought_log',[]),'clarification':final.get('clarify_question'),'calls':final.get('tool_calls',[])})
source_root=root/'.superpowers/sdd/2026-11-05-campus-reliability/baseline' if sys.argv[1]=='before' else root
print(json.dumps({'created_at':datetime.now(timezone.utc).isoformat(),'source_sha256':{name:hashlib.sha256((source_root/name).read_bytes()).hexdigest() for name in ('agents/qa/nodes.py','agents/qa/domain.py','agents/qa/recommendation.py')},'mode':'synthetic parse and deterministic think; no embedding/model/tool/network execution','source':sys.argv[1],'cases':rows},ensure_ascii=False,indent=2))
