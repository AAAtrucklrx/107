"""Small, model-independent contracts for task scope and read-call identity.

The original question stays in state.query. This module never reads an account,
network or database; authenticated profile data is supplied by the caller.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

_WRITES = {'add_event', 'import_schedule'}
_BUILDING = re.compile(r'高新\s*([ABCabc])(?:楼)?|信智楼|(?:东区|西区|中区|南区)?[一二三四五]教(?:学楼)?')
_DAY = re.compile(r'(?:20\d{2}[-/年])\d{1,2}[-/月]\d{1,2}日?|\d{1,2}月\d{1,2}[日号]|(?:上|下|本|这)?周[一二三四五六日天]|今天|今日|明天|后天|昨天|今晚')
_PERIOD = re.compile(r'凌晨|早上|上午|中午|下午|傍晚|晚上|今晚|夜里|全天|一?整天|[零〇一二两三四五六七八九十\d]{1,3}(?::\d{2}|点|时)|第?\d+\s*(?:[-至到]\s*第?\d+)?节')
_SEMESTER = re.compile(r'20\d{2}\s*-\s*20\d{2}\s*-\s*[123](?!\d)(?:\s*学期)?|20\d{2}\s*(?:年\s*)?[春夏秋]\s*(?:季\s*)?(?:学期)?')
_RELATIVE_SEMESTER = re.compile(r'本学期|这学期|上学期|上一学期|这个学期')
_PUBLIC_ROLES = re.compile(r'教学秘书|教学副院长|副院长|院长|党委副书记|党委书记|系主任|辅导员|班主任|教学办公室|院办公室')


def normalize_question(text: str) -> str:
    text = re.sub(r'教密|(?<!教学)教秘(?!书)', '教学秘书', str(text or '').strip())
    text = re.sub(r'星期([一二三四五六日天])', r'周\1', text)
    return text


def extract_building(text: str) -> str | None:
    from tools.api_client import resolve_building, building_short_name, building_name
    code = resolve_building(text)
    if code is not None:
        return building_short_name(code) if code in {1, 2, 3, 5, 11, 12, 13, 22} else building_name(code)
    return None


def extract_buildings(text: str) -> list[str]:
    """Retain each explicitly named building, in mention order, without defaults."""
    import unicodedata
    from tools.api_client import BUILDING_ALIAS, BUILDING_CODE_MAP, building_short_name, building_name
    normalized = re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(text))).casefold()
    aliases = {**BUILDING_ALIAS, **{name: code for code, name in BUILDING_CODE_MAP.items()}}
    matches = []
    for alias, code in aliases.items():
        index = normalized.find(alias.casefold())
        if index >= 0:
            matches.append((index, code))
    codes = list(dict.fromkeys(code for _, code in sorted(matches)))
    return [building_short_name(code) if code in {1, 2, 3, 5, 11, 12, 13, 22}
            else building_name(code) for code in codes]



def has_room_time(text: str) -> bool:
    # A time of day without an explicit date means today (e.g. 今晚/下午).
    # A bare day is insufficient unless the user explicitly says 全天.
    return bool(_PERIOD.search(text))


def _is_room_slot_reply(text: str) -> bool:
    from tools.api_client import BUILDING_ALIAS, BUILDING_CODE_MAP
    remainder = text
    for alias in sorted({*BUILDING_ALIAS, *BUILDING_CODE_MAP.values()}, key=len, reverse=True):
        remainder = re.sub(re.escape(alias), '', remainder, flags=re.I)
    remainder = _BUILDING.sub('', remainder)
    remainder = _DAY.sub('', remainder)
    remainder = _PERIOD.sub('', remainder)
    remainder = re.sub(r'还有|以及|和|与|的时间|时间段|时间|呢|都查|全部查|都可以', '', remainder)
    return not re.search(r'[\u4e00-\u9fff]{3,}', remainder.strip('，。、,:： 到至-～~的就行吧'))


def effective_question(state: dict) -> str:
    text = normalize_question(state.get('effective_query') or state.get('query') or '')
    history = state.get('chat_history') or []
    last = str(history[-1].get('content') or '') if history and history[-1].get('role') == 'assistant' else ''
    if '教学秘书' in last and re.fullmatch(r'[\u4e00-\u9fffA-Za-z]{2,30}(?:学院|学部)', text):
        return text + '教学秘书是谁'
    if ('空教室' not in text and '空教室' in last and len(text) <= 80
            and (extract_buildings(text) or has_room_time(text) or _DAY.search(text)
                 or re.fullmatch(r'(?:都查|全部查|都可以)[吧。！!]*', text))
            and _is_room_slot_reply(text)):
        # Follow only an uninterrupted clarification exchange, bounded to four replies.
        values = [text]
        for item in reversed(history[:-1][-8:]):
            content = normalize_question(item.get('content') or '')
            if item.get('role') == 'assistant':
                if '空教室' not in content:
                    break
                continue
            if item.get('role') != 'user':
                continue
            if '空教室' in content:
                values.append(content)
                building = '、'.join(next((v for q in values if (v := extract_buildings(q))), []))
                timing = next((q for q in values if has_room_time(q)), '')
                day = next((m[0] for q in values if (m := _DAY.search(q))), '')
                # A newer date overrides the date attached to the older time slot.
                # 今晚 carries both a day and an evening slot. A date-only
                # follow-up must replace the former without deleting the latter.
                timing = _DAY.sub('', timing.replace('今晚', '今天晚上'))
                # Carry the time slot, not the old building/choice wording.
                from tools.api_client import BUILDING_ALIAS, BUILDING_CODE_MAP
                for alias in sorted({*BUILDING_ALIAS, *BUILDING_CODE_MAP.values()}, key=len, reverse=True):
                    timing = re.sub(re.escape(alias), '', timing, flags=re.I)
                timing = _BUILDING.sub('', timing)
                timing = re.sub(r'或者|还是|或', '', timing)
                return f'查询空教室 {building} {day} {timing}'
            if not _is_room_slot_reply(content):
                break
            values.append(content)
    return text


def call_key(call: dict) -> str:
    tool = str(call.get('tool') or '')
    if tool in _WRITES:
        return tool
    def clean(value):
        if isinstance(value, dict):
            return {str(k): clean(v) for k, v in value.items()
                    if k != 'student_id' and v is not None and v != ''}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value.strip() if isinstance(value, str) else value
    args = call.get('args') if isinstance(call.get('args'), dict) else {}
    return tool + ':' + json.dumps(clean(args), sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def completed_calls(results: list[dict]) -> set[str]:
    return {call_key(r) if 'args' in r else str(r.get('tool') or '')
            for r in results if r.get('status') in {'done', 'error'}}


def pending_calls(calls: list[dict], results: list[dict]) -> list[dict]:
    done = completed_calls(results)
    pending, seen = [], set()
    for call in calls:
        key = call_key(call)
        if key not in done and call['tool'] not in done and key not in seen:
            pending.append(call)
            seen.add(key)
    return pending


def clarify(text: str) -> dict:
    return {'decision':'clarify', 'clarify_question':text, 'clarification_needed':True, 'tool_calls':[]}


def secretary_query(text: str, state: dict) -> tuple[bool, str | None]:
    text = normalize_question(text)
    if '教学秘书' not in text:
        return False, None
    # A role definition is not a request for an account's contact.
    if re.search(r'是什么(?:岗位|工作)|是什么[？?。！!]*$|什么是教学秘书|职责|做什么|负责什么|什么意思', text):
        return True, text
    prefix = text.split('教学秘书', 1)[0]
    explicit = re.search(r'([\u4e00-\u9fffA-Za-z]{2,30}(?:学院|学部))', prefix)
    college = ''
    if explicit:
        college = re.sub(r'^(?:请问|帮我查(?:一下)?|查(?:询|一下)?|我在|我是|找|联系|我的|我|我们|想问|想了解)+', '', explicit[1]).rstrip('的')
    if not explicit or college in {'学院', '学部', '本学院', '本学部', '所在学院', '自己学院', '本校学院'}:
        explicit = None
        college = str((state.get('user_profile') or {}).get('college') or '').strip() if state.get('student_id') else ''
    if not college:
        return True, None
    stated_grade = re.search(r'(20\d{2})级', text)
    grade = stated_grade[1] + '级 ' if stated_grade else ''
    if not explicit and state.get('student_id'):
        raw = str((state.get('user_profile') or {}).get('grade') or '')
        match = re.fullmatch(r'(20\d{2})(?:级)?', raw)
        if match:
            grade = match[1] + '级 '
    # Reconstruct public roles instead of copying the personal question into a
    # web search. In particular, a compound contact request must not lose its
    # second role when the user's verified college fills the missing scope.
    roles = list(dict.fromkeys(_PUBLIC_ROLES.findall(text)))
    subject = '、'.join(roles)
    request = '分别是谁 联系方式' if len(roles) > 1 else '联系方式'
    return True, f'{college} {grade}{subject} {request}'


def date_phrase(text: str) -> str | None:
    match = _DAY.search(text)
    if not match:
        return None
    value = match[0].replace('今日', '今天').replace('今晚', '今天').replace('周天', '周日')
    if value.startswith(('本周', '这周', '上周')) or re.fullmatch(r'\d{1,2}月\d{1,2}[日号]', value):
        from utils.semester_time import semester_today
        today = semester_today()
        if '周' in value:
            day = '一二三四五六日'.index(value[-1])
            return (today - timedelta(days=today.weekday()) + timedelta(days=day, weeks=-1 if value.startswith('上') else 0)).isoformat()
        digits = re.findall(r'\d+', value)
        try:
            return date(today.year, int(digits[0]), int(digits[1])).isoformat()
        except ValueError:
            return None
    return value


def explicit_semesters(text: str) -> list[str]:
    values = []
    for match in _SEMESTER.finditer(text):
        value = re.sub(r'\s+', '', match[0])
        if re.match(r'20\d{2}-20\d{2}-[123]', value):
            value = value.removesuffix('学期')
        else:
            year, season = re.search(r'(20\d{2})年?([春夏秋])', value).groups()
            value = f'{year}年{season}季学期'
        if value not in values:
            values.append(value)
    return values


def grade_semesters(text: str, results: list[dict]) -> tuple[list[str | None], dict | None]:
    explicit = explicit_semesters(text)
    relative = _RELATIVE_SEMESTER.findall(text)
    remainder = _SEMESTER.sub('', text)
    # A specified but unsupported term is a missing slot, never "all terms".
    # Also reject a partially parsed comparison rather than silently dropping
    # its unmatched half.
    unresolved = re.search(r'20\d{2}[^，。？！?!；;]{0,16}(?:学期|[春夏秋冬])|20\d{2}\s*-\s*20\d{2}\s*-', remainder)
    if unresolved or (not explicit and not relative and '学期' in text
                      and not re.search(r'所有|全部|历年|各个', text)):
        return [], None
    if not relative:
        return explicit or [None], None
    result = next((r for r in results if r.get('tool') == 'get_semester_list'), None)
    if result is None:
        return [], {'tool':'get_semester_list','args':{}}
    rows = (result.get('result') or {}).get('semesters') or []
    current = [r for r in rows if r.get('is_current')]
    def term_key(row):
        match = re.fullmatch(r'(20\d{2})年([春夏秋])季学期', str(row.get('name') or ''))
        return (int(match[1]), '春夏秋'.index(match[2])) if match else (0, 0)
    if len(current) != 1 or not term_key(current[0])[0]:
        return [], None
    earlier = sorted((r for r in rows if (0,0) < term_key(r) < term_key(current[0])), key=term_key)
    for word in relative:
        selected = earlier[-1] if word in {'上学期','上一学期'} and earlier else current[0] if word not in {'上学期','上一学期'} else None
        if selected is None:
            return [], None
        name = str(selected['name'])
        if name not in explicit:
            explicit.append(name)
    return explicit, None


def grade_course(text: str) -> str | None:
    quoted = re.findall(r'[“‘"\']([^“”‘’"\'\n]{1,60})[”’"\']', text)
    if len(quoted) == 1:
        return quoted[0]
    clause = re.split(r'成绩|分数|绩点|gpa', text, maxsplit=1, flags=re.I)[0]
    clause = _SEMESTER.sub('', clause)
    # Bare 算/计算/统计 are commands only before a personal/aggregate scope;
    # otherwise they can be part of 计算方法、统计学、算法设计 and must survive.
    calculation = r'(?:计算|算|统计)(?=\s*(?:我|本人|自己|(?:总|累计|平均|整体|加权|算术|学分)*\s*$))'
    clause = re.sub(r'^(?:(?:请问|请|帮我|给我|只查|查询|查一下|查看|查|看看|看一下|算一下|算一算|算算|算下|想知道|想查|告诉我|'
                    + calculation + r'|我自己|我的?|本人|本学期|这个学期|这学期|上学期|上一学期|全部|所有|一下)\s*)+', '', clause)
    clause = clause.strip(' 的，。')
    if re.fullmatch(r'(?:总|累计|平均|整体|加权|算术|已修|已获|学分)+', clause):
        return None
    if not clause or re.search(r'学期|课程|成绩|分数|多少|怎么|怎样|如何|全部|所有|和|与|及|以及|[，。？！?]', clause):
        return None
    return clause if len(clause) <= 40 else None
