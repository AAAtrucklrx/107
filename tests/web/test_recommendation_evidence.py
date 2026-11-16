import json
import sqlite3
from pathlib import Path

from tools.recommendation_evidence import build_course_evidence, get_evidence_index


def db():
    conn = sqlite3.connect(':memory:')
    conn.executescript((Path(__file__).resolve().parents[2] / 'database/schema_course.sql').read_text())
    for cid in (1, 2):
        conn.execute('INSERT INTO courses(id,name) VALUES(?,?)', (cid, '艺术课'))
    return conn


def review(conn, cid=1, content='', term='2026春', teacher='甲', homework='很少', difficulty='简单', grade='超好'):
    iid = conn.execute('SELECT count(*) FROM reviews').fetchone()[0] + 1
    conn.execute('INSERT INTO reviews(course_id,icourse_id,review_iid,teacher,author,term,homework,difficulty,give_score,content) VALUES(?,?,?,?,?,?,?,?,?,?)', (cid, cid + 100, iid, teacher, 'PRIVATE_AUTHOR', term, homework, difficulty, grade, content))


def test_dimensions_do_not_imply_attendance_assessment_or_prerequisites():
    conn = db()
    review(conn)
    e = build_course_evidence(conn, 1)
    assert e['workload']['mean'] == 10
    assert e['workload']['sample_count'] == 1
    assert all(e[key]['status'] == 'unknown' for key in ('attendance','assessment','prerequisites'))
    assert 'PRIVATE_AUTHOR' not in json.dumps(e)


def test_changed_attendance_and_semester_conflicts_preserve_sources():
    conn = db()
    review(conn, content='以前不点名现在每次点名')
    e = build_course_evidence(conn, 1)['attendance']
    assert e['status'] == 'conflicting'
    assert e['value'] is None
    assert {s['value'] for s in e['signals']} == {'no_attendance', 'attendance_required'}
    assert all(s['teacher'] == '甲' and s['page_id'] == 101 and s['term'] == '2026春' for s in e['signals'])


def test_teacher_pages_stay_separate_and_dimensions_shrink():
    conn = db()
    review(conn, content='不点名，无考试，无需先修基础')
    for _ in range(30):
        review(conn, cid=2, content='每次点名，闭卷考试，需要高数基础', teacher='乙')
    idx = get_evidence_index(conn)
    assert idx[1]['attendance']['value'] == 'no_attendance'
    assert idx[2]['attendance']['value'] == 'attendance_required'
    assert idx[1]['assessment']['value'] == 'no_exam'
    assert idx[1]['prerequisites']['value'] == 'no_prerequisites'
    assert idx[1]['workload']['mean'] == idx[2]['workload']['mean'] == 10
    assert idx[1]['workload']['adjusted_mean'] < idx[2]['workload']['adjusted_mean']


def test_cache_reuses_projection_invalidates_writes_and_isolates_memory_databases():
    a, b = db(), db()
    review(a, content='不点名')
    review(b, content='每次点名')
    queries = []
    a.set_trace_callback(queries.append)
    assert build_course_evidence(a, 1)['attendance']['value'] == 'no_attendance'
    queries.clear()
    build_course_evidence(a, 1)
    assert not any('FROM reviews' in q for q in queries)
    assert build_course_evidence(b, 1)['attendance']['value'] == 'attendance_required'
    review(a, content='每次点名', term='2025秋')
    assert build_course_evidence(a, 1)['attendance']['status'] == 'conflicting'


def test_negated_exam_and_uncertain_attendance_are_not_false_positive():
    conn = db()
    review(conn, content='不知道是否点名；不是无考试，也不是不点名；作业很少')
    e = build_course_evidence(conn, 1)
    assert e['attendance']['value'] != 'no_attendance'
    assert e['assessment']['value'] != 'no_exam'


def test_read_only_connection(tmp_path):
    path = tmp_path / 'review.db'
    conn = sqlite3.connect(path)
    source = db()
    source.commit()
    source.backup(conn)
    conn.close()
    ro = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    assert build_course_evidence(ro, 1)['attendance']['status'] == 'unknown'


def test_file_cache_invalidates_external_commits_and_rebuild(tmp_path):
    path = tmp_path / 'review.db'
    writer = sqlite3.connect(path)
    source = db()
    review(source, content='不点名')
    source.commit()
    source.backup(writer)
    reader = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    assert build_course_evidence(reader, 1)['attendance']['value'] == 'no_attendance'
    review(writer, content='每次点名')
    writer.commit()
    assert build_course_evidence(reader, 1)['attendance']['status'] == 'conflicting'
    reader.close()
    writer.close()
    path.unlink()
    writer = sqlite3.connect(path)
    other = db()
    review(other, content='需要签到')
    other.commit()
    other.backup(writer)
    writer.close()
    replacement = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    assert build_course_evidence(replacement, 1)['attendance']['value'] == 'attendance_required'


def test_no_prerequisites_negation_and_questions_are_conservative():
    conn = db()
    review(conn, content='不需要基础；不点名吗？如果无考试就好了')
    e = build_course_evidence(conn, 1)
    assert e['prerequisites']['value'] == 'no_prerequisites'
    assert e['attendance']['status'] == 'unknown'
    assert e['assessment']['status'] == 'unknown'


def test_signin_conflicts_and_paper_is_compatible_with_no_exam():
    conn = db()
    review(conn, content='不点名但要签到；无考试只有期末论文和小组展示')
    e = build_course_evidence(conn, 1)
    assert e['attendance']['status'] == 'conflicting'
    assert e['assessment']['status'] == 'known'
    assert e['assessment']['value'] == 'no_exam'
    assert set(e['assessment']['formats']) == {'paper', 'presentation'}


def test_aggregate_fallback_uses_dimension_counts_without_inventing_text():
    conn = db()
    conn.execute('INSERT INTO course_rates(course_id,hw_avg,hw_count,diff_avg,diff_count,score_avg,score_count) VALUES(1,9,20,8,2,10,1)')
    e = build_course_evidence(conn, 1)
    assert e['workload']['mean'] == 9
    assert e['workload']['sample_count'] == 20
    assert e['difficulty']['sample_count'] == 2
    assert e['grading']['confidence'] < e['workload']['confidence']
    assert e['assessment']['status'] == 'unknown'
