"""Synthetic-only reproducible routing evaluation; never invokes school/data tools.
Run: .venv-local/bin/python docs/campus-reliability-2026-11-05/routing-evaluate.py --output <report.json>
Use --live to run selected cases with real rewrite/think/compose and synthetic tools.
Embedding is real in both modes. Retrieval and account/tool data are synthetic.
"""
from __future__ import annotations
import argparse, json, sys, time, logging, os, hashlib
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
if os.environ.get('XIAOWO_ROUTING_SOURCE_ROOT'):
    sys.path.insert(0, os.environ['XIAOWO_ROUTING_SOURCE_ROOT'])
from agents.qa import nodes
from agents.qa.intents import INTENTS
from knowledge.intent_classifier import IntentClassifier
from knowledge.vector_store import shared_embedder
from agents.qa.graph import build_graph
import numpy as np

class MemoEmbedder:
    def __init__(self, texts):
        self.inner, self.kind = shared_embedder()
        unique = list(dict.fromkeys(texts))
        self.values = dict(zip(unique, self.inner.encode(unique)))
    def encode(self, texts):
        missing = [t for t in dict.fromkeys(texts) if t not in self.values]
        if missing: self.values.update(zip(missing, self.inner.encode(missing)))
        return np.asarray([self.values[t] for t in texts])

class FakeStore:
    def __init__(self): self.queries=[]
    def search(self, query, **kwargs):
        self.queries.append(str(query))
        return {'results': [], 'found': False}

def synthetic_registry():
    # All registered functions are replaced, including writes. No real school/DB calls.
    names = nodes._build_tool_registry().keys()
    def invoke(**args):
        return {'source': 'synthetic-evaluation', 'items': [], 'data': [], 'total': 0,
                'message': '合成评测：暂无匹配数据，不代表学校实际数据。', 'found': False}
    return {name: invoke for name in names}

def score(case, result):
    tools = result.get('tools', [])
    errors = []
    if result.get('mode')=='live-model-synthetic-tools' and not (result.get('answer','').strip() or result.get('clarification','').strip()): errors.append('empty_delivery')
    if len(tools) != len(set(tools)): errors.append('repeated_tool')
    if 'tools' in case and set(tools) != set(case['tools']): errors.append('tool_set')
    if case.get('decision') == 'world':
        # General answer quality is a behavior contract, not a graph node name.
        if tools or result.get('decision') == 'clarify': errors.append('general_answer_routing')
        if result.get('mode') == 'live-model-synthetic-tools' and not result.get('answer','').strip(): errors.append('empty_answer')
    elif 'decision' in case and result.get('decision') != case['decision']: errors.append('decision')
    if set(tools) & set(case.get('forbidden', [])): errors.append('forbidden_tool')
    if case.get('knowledge_access') and not ('search_faq' in tools or any(t.get('decision')=='retrieve' for t in result.get('thoughts',[])) or (result.get('decision')!='world' and result.get('retrieval_queries'))): errors.append('knowledge_not_retrieved')
    if case.get('clarify_any') and not any(w in result.get('clarification', '') for w in case['clarify_any']): errors.append('clarification_scope')
    def matches(actual, expected):
        return all(k in actual and matches(actual[k], v) for k,v in expected.items()) if isinstance(expected,dict) and isinstance(actual,dict) else actual == expected
    for tool, expected in case.get('args', {}).items():
        actual = next((c.get('args', {}) for c in result.get('calls', []) if c['tool']==tool), {})
        if not matches(actual,expected): errors.append('arguments')
    for tool, required in case.get('arg_contains',{}).items():
        actual = next((c.get('args',{}) for c in result.get('calls',[]) if c['tool']==tool),{})
        if any(word not in str(actual.get(key,'')) for key,words in required.items() for word in words): errors.append('arguments')
    return list(dict.fromkeys(errors))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--live',action='store_true');parser.add_argument('--ids',default='');parser.add_argument('--rescore');args=parser.parse_args()
    corpus=json.loads(Path(__file__).with_name('routing-cases.json').read_text())
    if args.rescore:
        report=json.loads(Path(args.rescore).read_text()); by_id={c['id']:c for c in corpus}
        for row in report['cases']: row['errors']=score(by_id[row['id']],row)
        report['grading_version']=3
        report['summary']={'total':len(report['cases']),'passed':sum(not r['errors'] for r in report['cases']),'failed_ids':[r['id'] for r in report['cases'] if r['errors']]}
        Path(args.output).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(report['summary']));return
    cases=[c for c in corpus if (c.get('live') if args.live else True) and (not args.ids or c['id'] in args.ids.split(','))]
    logging.disable(logging.CRITICAL)
    texts=[x for values in INTENTS.values() for x in values]+[c['query'] for c in corpus]
    try:
        embedder=MemoEmbedder(texts); classifier=IntentClassifier(embedder)
    except Exception as exc:
        report={'initialization_error':type(exc).__name__,'summary':{'planned':len(cases),'completed':0,'not_run':len(cases)}}
        Path(args.output).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(report));return
    registry=synthetic_registry(); store=FakeStore(); report={'mode':'live-model-synthetic-tools' if args.live else 'real-embedding-deterministic-fallback','grading_version':3,'embedding':embedder.kind,'retrieval':'synthetic empty','account':'synthetic','source':'baseline' if os.environ.get('XIAOWO_ROUTING_SOURCE_ROOT') else 'working tree','cases':[]}
    report['started_at']=datetime.now(timezone.utc).isoformat()
    source_root=Path(os.environ.get('XIAOWO_ROUTING_SOURCE_ROOT') or ROOT)
    report['source_sha256']={p:hashlib.sha256((source_root/p).read_bytes()).hexdigest() for p in ['agents/qa/nodes.py','agents/qa/domain.py','agents/qa/recommendation.py']}
    graph=build_graph()
    with patch.object(nodes,'classify',classifier.classify), patch.object(nodes,'_get_faq_store',lambda:store), patch.object(nodes,'_build_tool_registry',lambda:registry), patch.object(nodes,'_load_gpa',lambda *a:None), patch.object(nodes,'_load_personal_tree',lambda *a:None), patch.object(nodes,'_load_taken_courses',lambda *a:[]):
      for case in cases:
        start=time.monotonic(); store.queries.clear(); raw=classifier.classify(case['query'])
        state={'query':case['query'],'chat_history':case.get('history',[]),'student_id':'SYNTHETIC-ONLY' if case.get('authenticated',True) else '', 'user_profile':{'college':'计算机学院','major':'计算机科学与技术','grade':'2025'} if case.get('authenticated',True) else {},'intent':'','tool_results':[],'rounds':0,'candidates':[]}
        try:
          if args.live:
            final=graph.invoke(state,{'recursion_limit':20})
            calls=[{'tool':r['tool'],'args':r.get('args',{})} for r in final.get('tool_results',[])]
            final['tool_calls']=calls
          else:
            with patch.object(nodes,'_get_rewrite_worker',lambda:SimpleNamespace(enabled=lambda:False)):
              parsed=nodes.embedding_parse(state); state.update(parsed)
            final=state if state.get('world_knowledge') else {**state,**nodes.think({**state,'llm_down':True})}
          actual={'id':case['id'],'query':case['query'],'raw_intent':raw,'intent':final.get('intent'),'effective_query':final.get('effective_query'),'rewritten_query':final.get('rewritten_query'),'rewrite_fallback':final.get('rewrite_fallback'),'decision':'world' if final.get('world_knowledge') else final.get('decision'),'tools':[c['tool'] for c in final.get('tool_calls',[])],'calls':final.get('tool_calls',[]),'clarification':final.get('clarify_question',''),'answer':final.get('answer','') if args.live else '', 'rounds':final.get('rounds'),'thoughts':final.get('thought_log',[]),'llm_down':bool(final.get('llm_down')),'elapsed_ms':round((time.monotonic()-start)*1000)}
          actual['mode']=report['mode']; actual['retrieval_queries']=list(store.queries)
          actual['errors']=score(case,actual)
        except Exception as exc:
          actual={'id':case['id'],'errors':['exception'],'exception':type(exc).__name__,'elapsed_ms':round((time.monotonic()-start)*1000)}
        report['cases'].append(actual)
        report['summary']={'total':len(report['cases']),'passed':sum(not r['errors'] for r in report['cases']),'failed_ids':[r['id'] for r in report['cases'] if r['errors']]}
        Path(args.output).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'id':case['id'],'tools':actual.get('tools'),'errors':actual['errors'],'ms':actual['elapsed_ms']},ensure_ascii=False),flush=True)
    print(json.dumps(report['summary']))
if __name__=='__main__':main()
