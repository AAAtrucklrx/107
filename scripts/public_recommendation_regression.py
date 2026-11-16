"""Offline public snapshot acceptance; outputs aggregate counts/timings only."""
from __future__ import annotations
import json
from pathlib import Path
import sqlite3
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CASES = {
    'water': '水课有哪些', 'easy': '推荐轻松课', 'grading': '推荐给分好的课',
    'art': '推荐艺术课', 'music': '推荐音乐课', 'culture': '推荐文化课',
    'general_elective': '推荐通识选修课', 'outside_plan': '推荐方案外轻松课',
    'exclude_professional': '不要专业课，推荐轻松课',
    'exclude_general': '不要通识课，推荐轻松课',
    'program_only': '只看培养方案推荐轻松课',
    'teacher_only': '推荐轻松的通识课，只要王老师',
    'attendance_only': '推荐通识课，必须不点名',
    'no_preferences': '推荐几门课',
}


def run_acceptance():
    from agents.qa.recommendation import parse_recommendation_request, merge_recommendation_request, needs_recommendation_clarification
    import tools.advisor_tools as advisor
    from tools.recommendation_catalog import load_discovery_candidates
    original_db, original_reviews = advisor._cdb, advisor._top_reviews
    def public_db():
        conn = sqlite3.connect(f'file:{ROOT / "data/course_data.db"}?mode=ro', uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA query_only=ON')
        return conn
    advisor._cdb, advisor._top_reviews = public_db, lambda *a, **k: []
    records = []
    original_connect, original_connect_ex, original_create_connection = socket.socket.connect, socket.socket.connect_ex, socket.create_connection
    network_attempts = []
    def forbid_network(*args, **kwargs):
        network_attempts.append(True)
        raise AssertionError('Public regression must not access the network')
    socket.socket.connect = socket.socket.connect_ex = socket.create_connection = forbid_network
    try:
        for key, query in CASES.items():
            req = parse_recommendation_request(query)
            if key == 'no_preferences':
                assert needs_recommendation_clarification(req)
                records.append({'case': key, 'mode': req['mode'], 'clarification_required': True})
                continue
            before = time.perf_counter()
            anonymous = advisor.recommend_courses.func(request=req)
            cold_ms = round((time.perf_counter()-before)*1000, 2)
            before = time.perf_counter()
            identified = advisor.recommend_courses.func(request=req, major='计算机科学与技术', grade='2025')
            warm_ms = round((time.perf_counter()-before)*1000, 2)
            items = anonymous['recommendations']
            if req['mode'] == 'discovery':
                assert anonymous['total_candidates'] == identified['total_candidates'], key
                assert [r['id'] for r in items] == [r['id'] for r in identified['recommendations']], key
                assert all(r['availability_status']=='historical' for r in items), key
                if key != 'teacher_only':
                    assert items, key
            if key == 'program_only':
                assert not items and anonymous['scope_unavailable']=='program_only'
                assert all(r['program_relation']=='in_program' for r in identified['recommendations'])
            if key == 'teacher_only':
                assert not items
            if key == 'attendance_only':
                assert all(r['evidence_summary']['attendance']['status']=='known' and r['evidence_summary']['attendance']['value']=='no_attendance' for r in items)
            if key == 'exclude_professional':
                assert all('professional' not in r['classification']['categories'] for r in items)
            if key == 'exclude_general':
                assert all('general' not in r['classification']['categories'] for r in items)
            if key == 'general_elective':
                assert all('general' in r['classification']['categories'] and 'foundation' not in r['classification']['categories'] for r in items)
            records.append({'case':key,'mode':anonymous['mode'], 'public_candidates':anonymous['total_candidates'],
                            'returned_courses':len(items),'identified_returned_courses':len(identified['recommendations']),
                            'anonymous_ms':cold_ms,'synthetic_identity_ms':warm_ms,'passed':True})
        previous=parse_recommendation_request('只看培养方案推荐必修课')
        current=parse_recommendation_request('全校不限范围，推荐轻松课，不要专业课')
        merged=merge_recommendation_request(previous,current)
        assert merged['mode']=='discovery' and merged['program_only'] is False
        assert merged['required_status'] in (None,'any')
        reset=advisor.recommend_courses.func(request=merged)
        assert reset['recommendations']
        assert all('professional' not in r['classification']['categories'] for r in reset['recommendations'])
        records.append({'case':'multi_turn_reset','mode':reset['mode'],'returned_courses':len(reset['recommendations']),'passed':True})
        with public_db() as conn:
            rows=load_discovery_candidates(conn,parse_recommendation_request('推荐轻松课'))
        names={r['name'] for r in rows}
        assert len(rows)>400 and {'交响乐赏析','西方油画艺术赏析'} <= names
        assert not network_attempts
        return {'dataset':'public read-only SQLite snapshot', 'network_calls':len(network_attempts), 'private_data_used':False,
                'comment_content_exported':False,'rated_pages':len(rows), 'cases':records, 'passed':True,
                'timing_note':'First case includes cold evidence cache; later cases reuse public cached evidence. Timings are local, not a service-level guarantee.'}
    finally:
        advisor._cdb, advisor._top_reviews = original_db, original_reviews
        socket.socket.connect, socket.socket.connect_ex, socket.create_connection = original_connect, original_connect_ex, original_create_connection


if __name__ == '__main__':
    result=run_acceptance()
    path=ROOT/'docs/recommendation-release-2026-11-01/public-regression.json'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':result['passed'],'cases':len(result['cases']),'rated_pages':result['rated_pages']}))
