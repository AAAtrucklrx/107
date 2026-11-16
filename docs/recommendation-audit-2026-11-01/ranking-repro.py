"""Read-only recommendation audit: public review DB + synthetic profile, no LLM/network.
Run: .venv-local/bin/python docs/recommendation-audit-2026-11-01/ranking-repro.py
Writes only ranking-repro.json beside this script; never reads a student's data.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
import sys
import types
from datetime import date

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
# Block network and config loading before project imports (no credentials loaded).
def no_network(*args, **kwargs):
    raise RuntimeError('Network is disabled for this audit')
socket.socket.connect = no_network
socket.create_connection = no_network
sys.modules['config'] = types.SimpleNamespace(SEMESTER={'tz_offset_hours': 8})
from tools import advisor_tools as a

def cdb():
    c = sqlite3.connect((ROOT / 'data/course_data.db').as_uri() + '?mode=ro')
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA query_only=ON')
    return c

a._cdb = cdb
a.semester_today = lambda: date(2026, 11, 1)
# We do not need review author names or text to diagnose ranking.
a._top_reviews = lambda *args, **kwargs: []

FIELDS = ['name', 'rating_avg', 'rating_count', 'diff_avg', 'hw_avg', 'score_avg', 'gain_avg']
def row_summary(r):
    return {**{k:r.get(k) for k in FIELDS}, 'rank': r.get('_rank')}

def run_case(label, **kw):
    result = a.recommend_courses.func(current_year_index=2, **{'max_results': 10, **kw})
    groups = result.get('groups')
    return {
        'label': label, 'input': kw,
        'total_candidates': result['total_candidates'],
        'groups': {k:len(v) for k,v in groups.items()} if groups else None,
        'program_context': result.get('program_context'),
        'profile_note': result.get('profile_note'),
        'limitations': result.get('limitations'),
        'recommendations': [{k:r.get(k) for k in ('name','rating_avg','rate_count','dims','match','recommendation_score')} for r in result['recommendations']],
    }

cases = [
    run_case('chat_default5_low_synthetic_major', max_results=5, major='计算机科学与技术', grade='2025', workload_preference='low'),
    run_case('chat_default5_low_general_synthetic_major', max_results=5, major='计算机科学与技术', grade='2025', workload_preference='low', course_scope='general'),
    run_case('low_no_program', workload_preference='low'),
    run_case('low_synthetic_major', major='计算机科学与技术', grade='2025', workload_preference='low'),
    run_case('low_general_no_program', workload_preference='low', course_scope='general'),
    run_case('low_general_synthetic_major', major='计算机科学与技术', grade='2025', workload_preference='low', course_scope='general'),
    run_case('low_art_no_program', interests=['艺术'], workload_preference='low'),
    run_case('low_art_synthetic_major', major='计算机科学与技术', grade='2025', interests=['艺术'], workload_preference='low'),
    run_case('low_general_art_synthetic_major', major='计算机科学与技术', grade='2025', interests=['艺术'], workload_preference='low', course_scope='general'),
    run_case('low_elective_art_synthetic_major', major='计算机科学与技术', grade='2025', interests=['艺术'], workload_preference='low', course_scope='elective'),
    run_case('low_synthetic_taken_professional', major='计算机科学与技术', grade='2025', workload_preference='low', taken_courses=['计算机程序设计','数学分析(B1)','线性代数(B1)']),
]
conn = cdb()
all_rows = [dict(r) for r in conn.execute(f'SELECT {a._RATED_SELECT} FROM courses c JOIN course_rates r ON r.course_id=c.id WHERE r.rating_count > 0 ORDER BY r.rating_avg DESC,r.rating_count DESC')]
seen = set()
all_highest_pages = []
for r in all_rows:
    nk=a._norm_course_name(r['name'])
    if nk not in seen:
        seen.add(nk)
        all_highest_pages.append(r)
raw400=all_rows[:400]
base_pool, _=a._candidate_pool(conn, {}, [])
base_names={a._norm_course_name(r['name']) for r in base_pool}
low_profile={'workload_preference':'low','preference_type':'easy_grade','_explicit_preference':True,'_explicit_needs':True}
ranked_all=a._rank_rows(conn, all_highest_pages, low_profile, 2, 'unscoped')
ranked400=a._rank_rows(conn,base_pool,low_profile,2,'unscoped')
missingtop=[r for r in ranked_all[:20] if a._norm_course_name(r['name']) not in base_names]

# Within one normalized course name, compare preselected highest-average page with
# an alternative page that better fits low workload after sample shrinkage.
ranked_pages=a._rank_rows(conn, all_rows, low_profile, 2, 'unscoped')
best_low={}
for r in ranked_pages:
    best_low.setdefault(a._norm_course_name(r['name']),r)
page_divergences=[]
for r in ranked_all:
    other=best_low[a._norm_course_name(r['name'])]
    if other['id'] != r['id'] and other['_rank']['score']-r['_rank']['score'] >= .08:
        page_divergences.append({'selected_highest_rating':row_summary(r),'better_low_workload_page':row_summary(other),'score_gap':round(other['_rank']['score']-r['_rank']['score'],4)})
page_divergences.sort(key=lambda x:-x['score_gap'])

# Isolate auto-inferred professional-interest influence on the same broad rows.
auto_profile={**low_profile, 'interests':['计算机','数学分析','线性代数'], '_auto_interests':True, '_explicit_interests':False}
auto_ranked=a._rank_rows(conn, all_highest_pages,auto_profile,2,'unscoped')

# Check _build_item keeps dimensions from the selected page rather than mixing
# values from separate pages. Public metadata only; top_reviews stays stubbed.
items = [a._build_item(conn,r,low_profile) for r in ranked_all[:20]]
consistent = all(it['dims']['avg']['作业']==round(r['hw_avg'] or 0,1) and it['rate_count']==r['rating_count'] for it,r in zip(items,ranked_all[:20]))

out={
 'method':{'data':'local public data/course_data.db','sha256':hashlib.sha256((ROOT/'data/course_data.db').read_bytes()).hexdigest(),'network':'blocked','db':'mode=ro and query_only','identity':'synthetic major/year and synthetic taken list; no student records','date':'2026-11-01','comments':'not read; _top_reviews stubbed'},
 'cases':cases,
 'pretruncation':{'all_rated_pages':len(all_rows),'all_unique_course_names':len(all_highest_pages),'sql_broad_limit':400,'sql_focus_limit':250,'raw400_rating_min':min(r['rating_avg'] for r in raw400),'raw400_rating_max':max(r['rating_avg'] for r in raw400),'raw400_le2_reviews':sum(r['rating_count']<=2 for r in raw400),'broad_unique_after_dedupe':len(base_pool),'top20_lowworkload_missing_from_broad':len(missingtop),'missing_top20_examples':[row_summary(r) for r in missingtop[:10]],'existing_top10':[row_summary(r) for r in ranked400[:10]],'diagnostic_unlimited_top10':[row_summary(r) for r in ranked_all[:10]]},
 'page_preselection':{'course_count_with_gap_ge_008':len(page_divergences),'examples':page_divergences[:8],'build_item_20_selected_page_dimension_consistency':consistent},
 'auto_interest_isolation':{'profile':auto_profile,'without_auto_top10':[row_summary(r) for r in ranked_all[:10]],'with_auto_top10':[row_summary(r) for r in auto_ranked[:10]],'formula_interest_weight':0.55/(0.55+0.30),'formula_lowworkload_weight':0.30/(0.55+0.30)}
}
conn.close()
path=Path(__file__).with_suffix('.json')
path.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'cases':[{k:c[k] for k in ('label','total_candidates','groups')} for c in cases],'pretruncation':{k:v for k,v in out['pretruncation'].items() if not isinstance(v,list)},'page_divergences':len(page_divergences),'artifact':str(path)},ensure_ascii=False,indent=2))
