"""Historical, source-local course evidence; no author fields or model calls.

The bounded process cache projects review text once per database snapshot. Raw
means remain display values; adjusted means use a neutral six-point prior (n=5).
Text signals describe cited historical comments, never current enrolment rules.
"""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
import os
import re
import threading

_CACHE = OrderedDict()
_LOCK = threading.RLock()
_CACHE_SIZE = 4
_MAX_SIGNALS = 6
_MAPS = {
    'workload': ('homework', {'很少': 10, '少': 8, '中等': 6.5, '多': 4, '很多': 2}),
    'difficulty': ('difficulty', {'简单': 10, '中等': 6.5, '困难': 3}),
    'grading': ('give_score', {'很差': 2, '差': 4, '一般': 6, '好': 8, '超好': 10}),
}
_PATTERNS = {
    'attendance': [('no_attendance', r'不点名|不签到|无需签到|没有点名|从不点名'),
                   ('attendance_required', r'每次点名|需要签到|必须签到|要签到|要点名|会点名|随机点名|经常点名')],
    'assessment': [('no_exam', r'无考试|没有考试|不用考试|不考试'),
                   ('closed_book', r'闭卷(?:考试)?'), ('open_book', r'开卷(?:考试)?'),
                   ('exam_required', r'需要考试|要考试|有期末考试'),
                   ('paper', r'期末论文|课程论文|小论文'), ('project', r'课程项目|小组项目|大作业'),
                   ('presentation', r'小组展示|课堂展示|课程展示|汇报展示')],
    'prerequisites': [('no_prerequisites', r'无需先修(?:基础)?|不需要基础|零基础也可|无先修要求'),
                      ('prerequisites_required', r'需要[^，。；;！？\n]{0,14}基础|要求[^，。；;！？\n]{0,14}基础|先修过[^，。；;！？\n]{1,14}')],
}

_COMPILED = {dim: [(value, re.compile(pattern)) for value, pattern in patterns] for dim, patterns in _PATTERNS.items()}
_UNCERTAIN = re.compile(r'不知道|不确定|听说|是否|会不会|可能|据说|好像|如果|假如|希望|吗|么')
_NEGATED = re.compile(r'不是|并非|并不|不需要|无需|不$')
_RELEVANT = re.compile(r'点名|签到|考试|闭卷|开卷|基础|先修|论文|项目|大作业|展示')


def _empty(course_id):
    result = {'course_id': course_id, 'historical': True}
    for dim in _MAPS:
        result[dim] = {'mean': None, 'sample_count': 0, 'adjusted_mean': None, 'confidence': 0.0}
    for dim in _PATTERNS:
        result[dim] = {'status': 'unknown', 'value': None, 'signals': [], 'reason': '没有可定位的历史评课证据'}
    return result


def _fingerprint(conn):
    path = next((r[2] for r in conn.execute('PRAGMA database_list') if r[1] == 'main'), '')
    def stat(name):
        try:
            s = os.stat(name)
            return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        except OSError:
            return None
    # Retain the actual connection for private/dirty databases: object-id reuse
    # cannot alias two temporary fixtures, and eviction bounds retained handles.
    identity = (os.path.realpath(path), stat(path), stat(path + '-wal')) if path and not conn.in_transaction else conn
    return (identity, conn.total_changes, conn.execute('PRAGMA data_version').fetchone()[0])


def _project(conn):
    ids = [r[0] for r in conn.execute('SELECT id FROM courses')]
    index = {cid: _empty(cid) for cid in ids}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'reviews' not in tables:
        return index
    totals = {}
    seen = {}
    # Intentionally exclude authors and unrelated fields even at read time.
    for cid, page, teacher, term, hw, diff, grade, content in conn.execute(
        'SELECT course_id, icourse_id, teacher, term, homework, difficulty, give_score, content FROM reviews'
    ):
        e = index.setdefault(cid, _empty(cid))
        values = {'homework': hw, 'difficulty': diff, 'give_score': grade}
        for dim, (field, mapping) in _MAPS.items():
            val = mapping.get(values[field])
            if val is not None:
                total, count = totals.get((cid, dim), (0, 0))
                totals[cid, dim] = (total + val, count + 1)
        for clause in re.split(r'[，。；;！？\n]', content or ''):
            if not _RELEVANT.search(clause) or _UNCERTAIN.search(clause):
                continue
            for dim, patterns in _COMPILED.items():
                for value, pattern in patterns:
                    for match in pattern.finditer(clause):
                        prefix = clause[max(0, match.start()-5):match.start()]
                        if _NEGATED.search(prefix):
                            continue
                        seen.setdefault((cid, dim), set()).add(value)
                        signals = e[dim]['signals']
                        signal = {'value': value, 'excerpt': clause[max(0, match.start()-35):match.end()+45][:100],
                                  'page_id': page, 'teacher': teacher, 'term': term,
                                  'url': f'https://icourse.club/course/{page}/'}
                        # Keep at least one citation of each polarity/type even
                        # when abundant older comments fill the citation budget.
                        if signal not in signals:
                            if len(signals) < _MAX_SIGNALS:
                                signals.append(signal)
                            elif not any(s['value'] == value for s in signals):
                                signals[-1] = signal
    if 'course_rates' in tables:
        for cid, hw, hn, diff, dn, grade, gn in conn.execute(
            'SELECT course_id,hw_avg,hw_count,diff_avg,diff_count,score_avg,score_count FROM course_rates'
        ):
            index.setdefault(cid, _empty(cid))
            for dim, mean, count in [('workload', hw, hn), ('difficulty', diff, dn), ('grading', grade, gn)]:
                if (cid, dim) not in totals and count and mean is not None:
                    totals[cid, dim] = (mean * count, count)
    for (cid, dim), (total, count) in totals.items():
        index[cid][dim] = {'mean': total / count, 'sample_count': count,
                           'adjusted_mean': (total + 30) / (count + 5), 'confidence': count / (count + 5)}
    for (cid, dim), values in seen.items():
        e = index[cid][dim]
        formats = values & {'paper', 'project', 'presentation'} if dim == 'assessment' else set()
        choices = values - formats
        if dim == 'assessment':
            e['formats'] = sorted(formats)
            exam = choices & {'closed_book', 'open_book', 'exam_required'}
            conflict = ('no_exam' in choices and bool(exam)) or {'closed_book', 'open_book'} <= choices
            if not conflict:
                choices.discard('exam_required') if choices & {'closed_book', 'open_book'} else None
        else:
            conflict = len(choices) > 1
        e['status'] = 'conflicting' if conflict else 'known'
        e['value'] = None if conflict else next(iter(sorted(choices)), next(iter(sorted(formats)), None))
        e['reason'] = '历史评课描述，不代表本学期保证' if not conflict else '历史评课存在不同描述或学期变化'
    return index


def get_evidence_index(conn) -> dict:
    """Return a defensive copy of the cached source-page evidence projection."""
    with _LOCK:
        key = _fingerprint(conn)
        if key not in _CACHE:
            _CACHE[key] = _project(conn)
            while len(_CACHE) > _CACHE_SIZE:
                _CACHE.popitem(last=False)
        _CACHE.move_to_end(key)
        return deepcopy(_CACHE[key])


def build_course_evidence(conn, course_id: int) -> dict:
    """Evidence for one course/teacher page; unknown never implies a match."""
    with _LOCK:
        key = _fingerprint(conn)
        if key not in _CACHE:
            get_evidence_index(conn)
        return deepcopy(_CACHE[key].get(course_id, _empty(course_id)))
