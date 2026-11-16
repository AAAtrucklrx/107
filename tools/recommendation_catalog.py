"""Public course discovery: preserve source pages until request-based ranking."""
from __future__ import annotations
import re


DOMAIN_TERMS = {
    'arts': ('艺术', '音乐', '绘画', '油画', '歌唱', '交响', '美术', '舞蹈', '摄影'),
    'culture': ('文化', '文明', '遗产', '文学', '历史'),
    'humanities': ('人文', '文学', '哲学', '历史'),
    'social_science': ('社科', '社会', '经济', '政治', '心理'),
}


def classify_course(row: dict) -> dict:
    raw = {k: row.get(k) or '' for k in ('course_type', 'course_level', 'dept')}
    text = ' '.join(str(v) for v in raw.values())
    categories, provenance = [], {}
    for category, words in {
        'core_general': ('核心通识',), 'general': ('核心通识', '一般通识', '通识'),
        'foundation': ('通修',), 'professional': ('专业',),
        'extension': ('素能拓展', '英语拓展', '自由选修', '综合素质'),
    }.items():
        if any(w in text for w in words):
            categories.append(category)
            provenance[category] = 'source_metadata'
    content = text + ' ' + str(row.get('name') or '')
    for category, words in DOMAIN_TERMS.items():
        if any(w in content for w in words):
            categories.append(category)
            provenance[category] = 'content_keyword'
    return {'categories': categories or ['unknown'], 'raw': raw, 'provenance': provenance,
            'eligibility': 'graduate_only_historical' if '研究生' in text else 'unknown'}


def _matches_domain(row, domain):
    text = ' '.join(str(row.get(k) or '') for k in ('name', 'dept', 'course_type', 'course_level'))
    categories = row['classification']['categories']
    aliases = {'art': 'arts', 'music': 'arts', 'cultural': 'culture', 'social_sciences': 'social_science', '艺术': 'arts', '音乐': 'arts', '文化': 'culture', '人文': 'humanities', '社科': 'social_science', '专业': 'professional', '通识': 'general'}
    key = aliases.get(domain, domain)
    # Specific music is narrower than the entire arts category.
    if domain in ('音乐', 'music'):
        return any(w in text for w in ('音乐', '交响', '歌唱', '乐器', '声乐'))
    return key in categories or domain in text


def load_discovery_candidates(conn, request) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        'SELECT c.*, r.rating_avg, r.rating_count, r.diff_avg, r.diff_count, '
        'r.hw_avg, r.hw_count, r.score_avg, r.score_count, r.gain_avg, r.gain_count '
        'FROM courses c JOIN course_rates r ON r.course_id=c.id WHERE r.rating_count>0 ORDER BY c.id')]
    teacher_map = {}
    for r in conn.execute('SELECT ct.course_id,t.name FROM course_teachers ct JOIN teachers t ON t.id=ct.teacher_id'):
        teacher_map.setdefault(r[0], []).append(r[1])
    out = []
    for row in rows:
        row['classification'] = classify_course(row)
        row['teacher_names'] = teacher_map.get(row['id'], [])
        if request.get('categories') and not any(_matches_domain(row, x) for x in request['categories']):
            continue
        if request.get('domains') and ('hard_fields' not in request or 'domains' in request.get('hard_fields', [])) and not any(_matches_domain(row, x) for x in request['domains']):
            continue
        if any(_matches_domain(row, x) for x in request.get('excluded_categories', [])):
            continue
        if any(_matches_domain(row, x) for x in request.get('excluded_domains', [])):
            continue
        out.append(row)
    return out


def rank_discovery_candidates(rows: list[dict], request, profile: dict) -> list[dict]:
    prefs = {k: v for k, v in (request.get('preferences') or {}).items() if v not in (None, '', 'any')}
    # Parser field paths are qualified; normalize only at the ranking boundary.
    hard = {str(field).removeprefix('preferences.') for field in request.get('hard_fields') or []}
    ranked = []
    for source in rows:
        row = dict(source)
        evidence = row.get('evidence_summary') or {}
        n = row.get('rating_count') or 0
        rating = ((row.get('rating_avg') or 0)*n + 7*8)/(n+8)
        def metric(field, col):
            e = evidence.get(field) or {}
            if e.get('adjusted_mean') is not None:
                return e['adjusted_mean']
            count = row.get(col.replace('_avg', '_count')) or 0
            return ((row.get(col) or 0)*count + 6.5*8)/(count+8)
        values = {'workload': metric('workload','hw_avg'), 'difficulty': metric('difficulty','diff_avg'), 'grading': metric('grading','score_avg')}
        if prefs.get('difficulty') in ('high', 'hard', 'challenging'):
            values['difficulty'] = 10 - values['difficulty']
        if prefs.get('workload') in ('high', 'heavy'):
            values['workload'] = 10 - values['workload']
        weights = {'rating': 1.0}
        if prefs.get('workload') in ('low', 'light'):
            weights = {'workload': .55, 'difficulty': .15, 'grading': .15, 'rating': .15}
        elif prefs.get('grading'):
            weights = {'grading': .65, 'rating': .35}
        elif prefs.get('difficulty'):
            weights = {'difficulty': .65, 'rating': .35}
        if prefs.get('grading') and prefs.get('workload'):
            weights = {'workload': .4, 'grading': .4, 'difficulty': .1, 'rating': .1}
        if prefs.get('difficulty') and prefs.get('workload'):
            weights = {'workload': .4, 'difficulty': .4, 'grading': .1, 'rating': .1}
        failures, notes = [], []
        preference_bonus = 0.0
        if request.get('domains') and 'domains' not in hard:
            row.setdefault('classification', classify_course(row))
            if any(_matches_domain(row, x) for x in request['domains']):
                preference_bonus += .4
        for field in ('workload', 'grading', 'difficulty', 'attendance', 'assessment', 'prerequisites', 'teachers', 'target_term'):
            if not prefs.get(field):
                continue
            e = evidence.get(field) or {}
            if field == 'teachers':
                wanted = prefs[field] if isinstance(prefs[field], list) else [prefs[field]]
                def teacher_key(name):
                    return re.sub(r'(老师|教师|教授)$', '', str(name).strip())
                actual = {teacher_key(n) for t in row.get('teacher_names', []) for n in re.split(r'[,，、/;；&和]', t) if n.strip()}
                match = any(teacher_key(w) in actual for w in wanted)
                if match:
                    rating += .5
            elif field in values:
                match = e.get('sample_count', row.get({'workload':'hw_count','grading':'score_count','difficulty':'diff_count'}[field], 0)) > 0 and values[field] >= 7.5
            else:
                wanted = str(prefs[field])
                match = e.get('status') == 'known' and (wanted == str(e.get('value')) or wanted in [str(s.get('value')) for s in e.get('signals', [])])
            if match and field in ('attendance', 'assessment', 'prerequisites'):
                preference_bonus += .65
            if not match:
                (failures if field in hard else notes).append({'workload':'作业负担','grading':'给分','difficulty':'难度','attendance':'考勤','assessment':'考核','prerequisites':'先修','teachers':'教师','target_term':'目标学期'}[field] + '：证据未知或不满足偏好')
        if failures:
            continue
        score = sum(weights[k] * (rating if k == 'rating' else values[k]) for k in weights) + preference_bonus
        row['_rank'] = {'score': round(score, 5), 'fields': list(weights), 'weights': weights, 'uncertainty_notes': notes, 'evidence_preference_bonus': preference_bonus}
        row['selected_page_id'] = row['id']
        row['availability_status'] = 'historical'
        row['evidence_summary'] = evidence
        ranked.append(row)
    ranked.sort(key=lambda r: (-r['_rank']['score'], -r.get('rating_count', 0), r['id']))
    grouped = {}
    for row in ranked:
        key = re.sub(r'[\s（）()·・\-]', '', row['name']).lower()
        if key in grouped:
            grouped[key]['alternative_pages'].append({'id': row['id'], 'name': row['name'], 'teacher_names': row.get('teacher_names', []), 'rating_avg': row.get('rating_avg'), 'rating_count': row.get('rating_count'), 'evidence_summary': row['evidence_summary'], 'recommendation_score': row['_rank']['score']})
        else:
            row['alternative_pages'] = []
            grouped[key] = row
    return list(grouped.values())
