import sqlite3
from pathlib import Path

import pytest
from tools.recommendation_catalog import classify_course, load_discovery_candidates


@pytest.fixture
def interest_catalog(tmp_path, monkeypatch):
    from tools import advisor_tools

    db = tmp_path / 'interests.db'
    with sqlite3.connect(db) as conn:
        conn.executescript((Path(__file__).resolve().parents[2] / 'database/schema_course.sql').read_text())
        for cid, name in enumerate(('人工智能入门', '古建筑赏析', '摄影基础'), 1):
            conn.execute("INSERT INTO courses(id,name,course_level) VALUES(?,?,'一般通识')", (cid, name))
            conn.execute('INSERT INTO course_rates(course_id,rating_count,rating_avg) VALUES(?,20,9)', (cid,))
    monkeypatch.setattr(advisor_tools, 'COURSE_DB', db)
    return advisor_tools.recommend_courses


@pytest.mark.parametrize('query,memory,args', [
    ('我想换个方向，推荐摄影相关的课', '人工智能', {'interests': ['摄影']}),
    ('推荐几门和摄影相关的课程', '人工智能', {'interests': ['摄影']}),
    ('我对摄影感兴趣，推荐几门课', '人工智能', {}),
    ('帮我推荐几门通识课', '摄影', {}),
    ('我想学点摄影，推荐几门通识课', '人工智能', {'profile': {'interests': '摄影'}}),
])
def test_current_or_remembered_interest_ranks_without_filtering(interest_catalog, query, memory, args):
    from agents.qa.nodes import _enrich_recommend_args

    state = {'query': query, 'user_profile': {'assistant_memory': {'兴趣': memory}}}
    _enrich_recommend_args(args, state, '')
    result = interest_catalog.invoke(args)
    assert [row['name'] for row in result['recommendations']] == ['摄影基础', '人工智能入门', '古建筑赏析']
    assert args['request']['domains'] == ['摄影']
    assert 'domains' not in args['request']['hard_fields']


def test_new_interest_preserves_exclusion_of_previous_direction(interest_catalog):
    from agents.qa.nodes import _enrich_recommend_args

    state = {'query': '不要人工智能，推荐摄影相关的课', 'user_profile': {'assistant_memory': {'兴趣': '人工智能'}}}
    args = {'interests': ['摄影']}
    _enrich_recommend_args(args, state, '')
    rows = interest_catalog.invoke(args)['recommendations']
    assert [row['name'] for row in rows] == ['摄影基础', '古建筑赏析']


def test_discovery_accepts_soft_tool_interest_without_overwriting_explicit_scope(interest_catalog):
    request = {'mode': 'discovery'}
    rows = interest_catalog.invoke({'request': request, 'interests': '摄影'})['recommendations']
    assert len(rows) == 3 and rows[0]['name'] == '摄影基础'
    request.update(domains=['人工智能'], hard_fields=['domains'])
    rows = interest_catalog.invoke({'request': request, 'interests': ['摄影']})['recommendations']
    assert [row['name'] for row in rows] == ['人工智能入门']


def test_general_does_not_mean_foundation():
    assert 'general' not in classify_course({'course_level': '通修', 'name': '数学分析'})['categories']
    assert 'general' in classify_course({'course_level': '核心通识'})['categories']


def test_full_public_pool_preserves_teacher_pages_and_raw_categories():
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript((Path(__file__).resolve().parents[2] / 'database/schema_course.sql').read_text())
    for cid, name, level in [(1, '油画赏析', '核心通识'), (2, '油画赏析', '一般通识'), (3, '数学分析', '通修')]:
        conn.execute('INSERT INTO courses(id,name,course_level,dept) VALUES(?,?,?,?)', (cid,name,level,'艺术教学中心' if cid < 3 else '数学'))
        conn.execute('INSERT INTO course_rates(course_id,rating_count,rating_avg) VALUES(?,10,9)', (cid,))
    rows = load_discovery_candidates(conn, {'categories': ['general']})
    assert [r['id'] for r in rows] == [1, 2]
    assert rows[0]['classification']['raw']['course_level'] == '核心通识'


def test_request_discovery_identity_does_not_shrink_pool(monkeypatch):
    import tools.advisor_tools as advisor
    root = Path(__file__).resolve().parents[2]
    def public_db():
        c = sqlite3.connect(f'file:{root / "data/course_data.db"}?mode=ro', uri=True)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA query_only=ON')
        return c
    monkeypatch.setattr(advisor, '_cdb', public_db)
    monkeypatch.setattr(advisor, '_top_reviews', lambda *a, **k: [])
    request = {'mode': 'discovery', 'domains': ['艺术'], 'preferences': {'workload': 'low'}}
    public = advisor.recommend_courses.func(request=request)
    identified = advisor.recommend_courses.func(request=request, major='计算机科学与技术', grade='2025')
    assert public['total_candidates'] > 20
    assert public['total_candidates'] == identified['total_candidates']
    assert [r['id'] for r in public['recommendations']] == [r['id'] for r in identified['recommendations']]
    assert len(public['recommendations']) == 5
    assert public['groups'] is None
    assert all(r['availability_status'] == 'historical' for r in public['recommendations'])
    assert all(r['program_relation'] == 'unknown' for r in public['recommendations'])
    with public_db() as conn:
        names = {r['name'] for r in load_discovery_candidates(conn, request)}
    assert '交响乐赏析' in names
    assert '西方油画艺术赏析' in names


def test_discovery_program_only_without_evidence_does_not_relax(monkeypatch):
    import tools.advisor_tools as advisor
    root = Path(__file__).resolve().parents[2]
    def public_db():
        c = sqlite3.connect(f'file:{root / "data/course_data.db"}?mode=ro', uri=True)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(advisor, '_cdb', public_db)
    result = advisor.recommend_courses.func(request={'mode':'discovery','program_only':True})
    assert result['recommendations'] == []


def test_arts_interest_soft_does_not_filter_public_pool():
    conn = sqlite3.connect(':memory:'); conn.row_factory = sqlite3.Row
    conn.executescript((Path(__file__).resolve().parents[2] / 'database/schema_course.sql').read_text())
    for cid, name in [(1,'艺术'),(2,'数学')]:
        conn.execute('INSERT INTO courses(id,name) VALUES(?,?)',(cid,name))
        conn.execute('INSERT INTO course_rates(course_id,rating_count) VALUES(?,1)',(cid,))
    assert len(load_discovery_candidates(conn, {'domains':['艺术'], 'hard_fields':[]})) == 2
    assert len(load_discovery_candidates(conn, {'domains':['艺术'], 'hard_fields':['domains']})) == 1


def test_parser_general_elective_does_not_require_personal_program(monkeypatch):
    import tools.advisor_tools as advisor
    from agents.qa.recommendation import parse_recommendation_request
    root = Path(__file__).resolve().parents[2]
    def public_db():
        c=sqlite3.connect(f'file:{root / "data/course_data.db"}?mode=ro',uri=True); c.row_factory=sqlite3.Row; return c
    monkeypatch.setattr(advisor,'_cdb',public_db)
    monkeypatch.setattr(advisor,'_top_reviews',lambda *a,**k:[])
    req = parse_recommendation_request('推荐通识选修课')
    req = req.to_dict() if hasattr(req,'to_dict') else dict(req)
    anonymous = advisor.recommend_courses.func(request=req)
    identified = advisor.recommend_courses.func(request=req,major='计算机科学与技术',grade='2025')
    assert anonymous['recommendations']
    assert [r['id'] for r in anonymous['recommendations']] == [r['id'] for r in identified['recommendations']]


def test_no_required_discovery_still_has_public_courses(monkeypatch):
    import tools.advisor_tools as advisor
    from agents.qa.recommendation import parse_recommendation_request
    root = Path(__file__).resolve().parents[2]
    def public_db():
        c=sqlite3.connect(f'file:{root / "data/course_data.db"}?mode=ro',uri=True);c.row_factory=sqlite3.Row;return c
    monkeypatch.setattr(advisor,'_cdb',public_db)
    monkeypatch.setattr(advisor,'_top_reviews',lambda *a,**k:[])
    req=parse_recommendation_request('推荐轻松课，不要必修')
    req=req.to_dict() if hasattr(req,'to_dict') else dict(req)
    result=advisor.recommend_courses.func(request=req)
    assert result['recommendations']
    assert all('foundation' not in r['classification']['categories'] for r in result['recommendations'])


def test_parser_hard_teacher_reaches_actual_tool(monkeypatch):
    import tools.advisor_tools as advisor
    from agents.qa.recommendation import parse_recommendation_request
    root=Path(__file__).resolve().parents[2]
    def public_db():
        c=sqlite3.connect(f'file:{root / "data/course_data.db"}?mode=ro',uri=True);c.row_factory=sqlite3.Row;return c
    monkeypatch.setattr(advisor,'_cdb',public_db)
    monkeypatch.setattr(advisor,'_top_reviews',lambda *a,**k:[])
    req=parse_recommendation_request('推荐轻松的通识课，只要王老师')
    req=req.to_dict() if hasattr(req,'to_dict') else dict(req)
    result=advisor.recommend_courses.func(request=req)
    assert not result['recommendations']  # No teacher is literally 王老师 in the public fixture.


def test_parser_hard_attendance_excludes_unknown_actual_tool(monkeypatch):
    import tools.advisor_tools as advisor
    from agents.qa.recommendation import parse_recommendation_request
    root=Path(__file__).resolve().parents[2]
    def public_db():
        c=sqlite3.connect(f'file:{root / "data/course_data.db"}?mode=ro',uri=True);c.row_factory=sqlite3.Row;return c
    monkeypatch.setattr(advisor,'_cdb',public_db)
    monkeypatch.setattr(advisor,'_top_reviews',lambda *a,**k:[])
    req=parse_recommendation_request('推荐通识课，必须不点名')
    req=req.to_dict() if hasattr(req,'to_dict') else dict(req)
    result=advisor.recommend_courses.func(request=req)
    assert result['recommendations']
    assert all(r['evidence_summary']['attendance']['status']=='known' and r['evidence_summary']['attendance']['value']=='no_attendance' for r in result['recommendations'])


def test_parser_program_only_without_program_never_widens(monkeypatch):
    import tools.advisor_tools as advisor
    from agents.qa.recommendation import parse_recommendation_request
    root=Path(__file__).resolve().parents[2]
    def public_db():
        c=sqlite3.connect(f'file:{root / "data/course_data.db"}?mode=ro',uri=True);c.row_factory=sqlite3.Row;return c
    monkeypatch.setattr(advisor,'_cdb',public_db)
    monkeypatch.setattr(advisor,'_top_reviews',lambda *a,**k:[])
    req=parse_recommendation_request('只看培养方案推荐轻松课')
    req=req.to_dict() if hasattr(req,'to_dict') else dict(req)
    result=advisor.recommend_courses.func(request=req)
    assert result['recommendations'] == []
    assert result['scope_unavailable'] == 'program_only'
    assert result['program_context']['matched'] is False


def test_excluded_categories_filter_public_pool():
    conn=sqlite3.connect(':memory:');conn.row_factory=sqlite3.Row
    conn.executescript((Path(__file__).resolve().parents[2]/'database/schema_course.sql').read_text())
    for cid,level in [(1,'核心通识'),(2,'一般通识'),(3,'通修')]:
        conn.execute('INSERT INTO courses(id,name,course_level) VALUES(?,?,?)',(cid,str(cid),level))
        conn.execute('INSERT INTO course_rates(course_id,rating_count) VALUES(?,1)',(cid,))
    assert [r['id'] for r in load_discovery_candidates(conn, {'excluded_categories':['general']})] == [3]
