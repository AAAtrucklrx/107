"""Deterministic, conversation-local course recommendation requirements."""
from copy import deepcopy
import re
from agents.qa.domain import active_task_text, young_tasks

RecommendationRequest = dict
DOMAINS = ('人工智能', '机器学习', '编程', '算法', '数学', '物理', '生物', '化学', '金融', '经管', '文学', '历史', '设计', '艺术', '音乐', '文化', '哲学', '人文', '社会科学', '体育', '英语')

def parse_recommendation_request(query: str, *, interests: list[str] | str | None = None) -> dict:
    q = query or ''
    # Existing workload describes why the user is choosing; it is not a filter
    # for the courses being requested in a later clause.
    q = '，'.join(part for part in re.split(r'[，,；;]', q) if not (
        re.search(r'我|这学期|已经|现在', part)
        and re.search(r'必修|选修|课程', part) and re.search(r'多|重|压力', part)
        and not re.search(r'推荐|只要|必须|想|希望|不要|不限', part)))
    r = dict(mode='unspecified', program_only=None, categories=[], excluded_categories=[], domains=[], excluded_domains=[], required_status=None, course_names=[], preferences={}, hard_fields=[], explicit_fields=[])
    def put(k, v, hard=False):
        r[k] = v
        if k not in r['explicit_fields']: r['explicit_fields'].append(k)
        if hard and k not in r['hard_fields']: r['hard_fields'].append(k)
    def pref(k, v, hard=False):
        r['preferences'][k] = v
        r['explicit_fields'].append('preferences.' + k)
        if hard: r['hard_fields'].append('preferences.' + k)
    unrestricted = bool(re.search(r'随便都行|都可以|没有偏好|无偏好|全校|不限范围|不限课程|不限类别|所有课|全部课|没有限制|不限制|不用只限|不限专业|不只限|不限本专业', q))
    if unrestricted:
        put('mode', 'discovery'); put('program_only', False); put('required_status', 'any'); put('categories', []); put('excluded_categories', []); put('course_names', [])
    elif re.search(r'方案(?:以)?外|不(?:要)?按.{0,6}(?:培养)?方案|不要.{0,4}方案|方案之外|不用只看.{0,4}方案', q):
        put('mode', 'discovery'); put('program_only', False)
    elif re.search(r'只(?:看|要|限|选).{0,8}(?:方案|本专业)|按.{0,5}(?:培养)?方案|规划|毕业缺口|还差.{0,8}学分', q):
        put('mode', 'program_plan'); put('program_only', True, True)
    cats = []
    if re.search(r'(?:不限|不限制|不限于)通识', q):
        put('categories', []); put('excluded_categories', [])
    elif re.search(r'(?:不要|不选|排除|别推荐)通识', q):
        put('excluded_categories', ['general'], True)
    elif '通识' in q: cats.append('general')
    if re.search(r'不要专业课|别.{0,3}专业课|不选专业课', q):
        put('excluded_domains', ['professional'], True)
    if cats: put('categories', cats, True)
    if re.search(r'不要必修|不选必修|别.{0,3}必修', q): put('required_status', 'elective', True)
    elif re.search(r'不要选修|不选选修', q): put('required_status', 'required', True)
    elif '必修' in q: put('required_status', 'required', True)
    elif '选修' in q or '任选' in q: put('required_status', 'elective', True)
    if re.search(r'不限必修|必修选修都|不分必修|不限选修', q): put('required_status', 'any')
    # Free-form interests can rank courses, but cannot define a required course scope.
    hints = interests if isinstance(interests, list) else [interests]
    phrase = re.search(r'对(\w{2,16}?)感兴趣|(?:推荐|换成|改成)(?:几门|一些)?[和跟与]?(\w{2,16}?)(?:相关|方向)', q)
    if phrase:
        hints = [phrase[1] or phrase[2]]
    terms = [s.strip() for s in hints if isinstance(s, str) and s.strip()]
    for domain in dict.fromkeys((*DOMAINS, *terms)):
        if domain not in q or (domain not in DOMAINS and 'domains' in r['hard_fields']):
            continue
        for m in re.finditer(re.escape(domain), q):
            before = q[max(0, m.start()-8):m.start()]
            if re.search(r'(?:不要|别推荐|排除|不选|不想要)[^，。；,]{0,4}$', before):
                if domain not in r['excluded_domains']: r['excluded_domains'].append(domain)
                if 'excluded_domains' not in r['explicit_fields']: r['explicit_fields'].append('excluded_domains')
                if 'excluded_domains' not in r['hard_fields']: r['hard_fields'].append('excluded_domains')
            else:
                r['domains'].append(domain)
                if 'domains' not in r['explicit_fields']: r['explicit_fields'].append('domains')
                scope = re.search(r'(?:只要|必须)[^，。；,]{0,4}$', before) or re.match(r'(?:课|类)', q[m.end():])
                if domain in DOMAINS and scope and 'domains' not in r['hard_fields']:
                    r['hard_fields'].append('domains')
    for key, pattern, value in (
        ('workload', r'轻松|水课|作业少|低负担|省时|任务少|摸鱼|工作量小', 'low'),
        ('grading', r'好拿分|给分好|冲分|保绩|提高GPA|提高绩点', 'high'),
        ('difficulty', r'硬核|挑战|学到东西|收获大|深入学习', 'challenging'),
        ('attendance', r'不点名|不签到', 'no_attendance'),
        ('prerequisites', r'低门槛|没有专业门槛|零基础', 'no_prerequisites'),
        ('assessment', r'不开卷|开卷|没有考试|不考试|论文考核', None),
    ):
        m = re.search(pattern, q)
        if m:
            prefix = q[max(0,m.start()-6):m.start()]
            if re.search(r'不要|别要|不想要|不选', prefix):
                pref(key, None)
            else: pref(key, value or m.group(), bool(re.search(r'(只要|必须)[^，。；,]{0,4}$', prefix)))
    if re.search(r'作业多.{0,4}也行|不限工作量|不要求轻松|不用.{0,3}轻松', q): pref('workload', None)
    if re.search(r'(?:不要|别|不想要|不选)(?:给我)?(?:推荐)?[^，。；]{0,5}(?:作业多|任务多|工作量大|负担重)', q):
        pref('workload', 'low', bool(re.search(r'只要|必须', q)))
    teachers = re.findall(r'(?:只要|必须|推荐|选|，|,|^)?([\u4e00-\u9fff]{1,4})老师', q)
    teachers = [re.sub(r'^(?:只要|必须|推荐|想选|选)', '', t) for t in teachers]
    if teachers: pref('teachers', teachers, bool(re.search(r'(只要|必须)[^，。；,]{0,5}老师', q)))
    term = re.search(r'大[一二三四五六]\s*[上下春秋](?:学期)?|[1-6][春秋夏]|下个?学期', q)
    if term: pref('target_term', term.group(), bool(re.search(r'(只要|必须)[^，。；,]{0,8}' + re.escape(term.group()), q)))
    assessment = r['preferences'].get('assessment')
    if assessment:
        r['preferences']['assessment'] = {'没有考试': 'no_exam', '不考试': 'no_exam', '不开卷': 'closed_book', '开卷': 'open_book', '论文考核': 'paper'}.get(assessment, assessment)
    for match in re.finditer(r'([\u4e00-\u9fffA-Za-z0-9·（）()]{2,24}?)(?:课(?:程)?|推荐|怎么样|如何)', q):
        candidate = re.sub(r'^(?:推荐|帮我推荐|给我推荐)', '', match.group(1))
        if candidate in DOMAINS or candidate in {'通识', '选修', '必修', '水课', '轻松', '几门', '一些'}: continue
        try:
            from tools.advisor_tools import course_name_exists
            exists = course_name_exists(candidate)
        except Exception:
            exists = False
        if exists and candidate not in r['course_names']:
            r['course_names'].append(candidate)
    if r['course_names']: r['explicit_fields'].append('course_names'); r['hard_fields'].append('course_names')
    if r['mode'] == 'unspecified' and (r['domains'] or r['categories'] or r['preferences']): put('mode', 'discovery')
    return r

def merge_recommendation_request(previous: dict | None, current: dict) -> dict:
    if not previous: return deepcopy(current)
    out = deepcopy(previous)
    explicit = current.get('explicit_fields', [])
    for key in explicit:
        if key.startswith('preferences.'):
            name = key.split('.', 1)[1]
            out.setdefault('preferences', {})[name] = current.get('preferences', {}).get(name)
        else: out[key] = deepcopy(current.get(key))
    out['hard_fields'] = [k for k in previous.get('hard_fields', []) if k not in explicit] + list(current.get('hard_fields', []))
    out['explicit_fields'] = list(dict.fromkeys(previous.get('explicit_fields', []) + explicit))
    # Explicit positive replacement takes precedence over an older exclusion.
    if 'domains' in explicit:
        out['excluded_domains'] = [d for d in out.get('excluded_domains', []) if d not in current.get('domains', [])]
    out['domains'] = [d for d in out.get('domains', []) if d not in out.get('excluded_domains', [])]
    if 'categories' in explicit:
        out['excluded_categories'] = [c for c in out.get('excluded_categories', []) if c not in current.get('categories', [])]
    out['categories'] = [c for c in out.get('categories', []) if c not in out.get('excluded_categories', [])]
    return out

def needs_recommendation_clarification(request: dict) -> bool:
    return not (request.get('mode') != 'unspecified' or request.get('program_only') is not None or request.get('categories') or request.get('excluded_categories') or request.get('domains') or request.get('excluded_domains') or request.get('course_names') or request.get('required_status') or any(v is not None for v in request.get('preferences', {}).values()))

def recommendation_target(text: str) -> str:
    """A recommendation verb is not a course domain. Return its explicit object."""
    q = active_task_text(text).replace('第二课堂', '第二课堂活动')
    if not q.strip():
        return 'none'
    if young_tasks(q):
        return 'activity'
    action = bool(re.search(r'推荐|选课建议|课程建议|值得选|适合我', q))
    if re.search(r'电影|软件|耳机|手机|电脑|餐厅|美食|食堂|自习|空教室|户外活动|亲子|孩子|图书|书籍', q):
        if action and not re.search(r'(?:推荐|想选|想找)[^，。；]{0,16}(?:门课|课程|通识课|选修课|必修课)', q):
            return 'other'
    course = bool(re.search(r'课程|(?:几|些|门|的|修|识|水|松|术|乐|史|论|学|语|理|化)课|选课|选修|必修|通识|培养方案|老师', q))
    if action:
        return 'course' if course else 'unspecified'
    if re.search(r'(?:想要|想找|想选)[^，。；]{0,16}(?:课|课程)(?:[，。？?]|$)', q):
        return 'course'
    if re.search(r'(?:水课|轻松课|低负担.{0,3}课|好拿分的课).{0,6}(?:有哪些|有什么|有没有)|(?:有没有|有哪些|想选几门|想找几门).{0,10}(?:水课|轻松课|通识课|选修课)|选(?:什么|哪些|哪门|哪几门)(?:课|课程)|(?:什么|哪些|哪门|哪几门)(?:课|课程).{0,10}(?:适合|好拿分|轻松|值得)|(?:有没有|有什么).{0,12}(?:适合|好拿分|轻松|低负担|硬核|有挑战).{0,8}(?:课|课程)|(?:只要|必须).{0,24}(?:课|课程)', q):
        return 'course'
    return 'none'


def _recommendation_action(text: str) -> bool:
    return recommendation_target(text) == 'course'


def _refinement(text: str) -> bool:
    if not active_task_text(text).strip():
        return False
    if re.search(r'怎么|如何|什么是|为什么|复习|定义|原理|介绍', text):
        return False
    return bool(re.match(r'^(?:换成|改成|换|改|不用|不限|不要|别|只要|必须|再(?:推荐|来|换|给我?几门|选|挑|轻松|少一点)|全校|作业多)', text)
                or (re.match(r'^(?:最好|希望|尽量)', text) and parse_recommendation_request(text)['preferences'])
                or re.fullmatch(r'(?:轻松(?:一点|点)?|(?:文化)?艺术(?:类)?(?:的|课程)?|文化(?:类)?(?:的)?|音乐(?:类)?(?:的)?|通识(?:选修)?(?:课)?|随便(?:都行)?|都可以|无偏好|没有偏好)[吧。！!]*', text))


def _previous_request(state: dict) -> tuple[dict | None, bool]:
    previous = state.get('recommendation_request')
    active = bool(previous)
    for message in (state.get('chat_history') or [])[-20:]:
        if message.get('role') != 'user' or not isinstance(message.get('content'), str):
            continue
        text = message['content']
        action = _recommendation_action(text)
        if not action and not (active and _refinement(text)):
            previous, active = None, False
            continue
        active = True
        previous = merge_recommendation_request(previous, parse_recommendation_request(text))
    return previous, active


def is_recommendation_followup(state: dict) -> bool:
    if not _refinement(state.get('query') or state.get('effective_query') or ''):
        return False
    _, active = _previous_request(state)
    return active


def request_from_state(state: dict, *, interests: list[str] | str | None = None) -> dict:
    """Only carry requirements through an uninterrupted recommendation exchange."""
    previous, active = _previous_request(state)
    text = state.get('query') or state.get('effective_query') or ''
    continuation = active and (_recommendation_action(text) or _refinement(text))
    current = parse_recommendation_request(text, interests=interests)
    return merge_recommendation_request(previous if continuation else None, current)
