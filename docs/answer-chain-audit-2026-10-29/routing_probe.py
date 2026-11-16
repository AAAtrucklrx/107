import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from unittest.mock import patch
from agents.qa import nodes
from agents.qa.domain import young_tasks
from agents.qa.graph import _route_after_think

def state(query, **kw):
    return dict(query=query, student_id='SYNTHETIC-ONLY', intent='查成绩', user_profile={'major':'计算机科学与技术','grade':'2025'}, tool_results=[], rounds=0, thought_log=[], **kw)

def simplified(route):
    return None if route is None else {k:route.get(k) for k in ['decision','tool_calls','young_tasks'] if k in route}

out={}
with patch.object(nodes,'_known_majors',return_value=['计算机科学与技术','物理学']), patch.object(nodes,'_known_colleges',return_value=['计算机科学与技术学院','物理学院']):
    for q in ['我2025年秋季学期的绩点是多少','只查我的图论成绩','查我的成绩和课表','我的第二课堂学时还差多少，推荐几个美育活动','查我的待参与活动，再看看还有哪些能报名','点评我培养方案课程中的“图论”','点评我培养方案中的图论','我的图论成绩申诉流程是什么','我明天的课程和个人日程有什么安排']:
        s=state(q)
        r=nodes.think(s)
        after=None
        if r.get('tool_calls'):
            s.update(r)
            s['tool_results']=[{'tool':c['tool'],'status':'done','result':{'synthetic':True}} for c in r['tool_calls']]
            s['rounds']=1
            after=nodes.think(s)
        out[q]={'young_tasks':young_tasks(q),'first':simplified(r),'after_success':simplified(after)}
    out['llm_down_grade']=simplified(nodes.think(state('我的成绩',llm_down=True)))
    calls=[]
    def fail(**args):
        calls.append('query_schedule')
        raise TimeoutError('synthetic timeout')
    s=state('我的课表')
    with patch.object(nodes,'_build_tool_registry',return_value={'query_schedule':fail}):
        for i in range(10):
            s.update(nodes.think(s))
            if _route_after_think(s)!='act': break
            s.update(nodes.act(s))
    out['school_timeout_loop']={'attempts':len(calls),'rounds':s['rounds'],'end':s['decision']}
print(json.dumps(out,ensure_ascii=False,indent=2))
