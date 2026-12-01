"""Real-model selection probe; never executes any business tool or personal query.

Run with the existing configured provider. Records synthetic question IDs,
selected tool names and validation only; no credentials or private data.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain_core.tools import StructuredTool
from agents.qa.unified import PROMPT, tool_schemas, _validated_args
from agents.tool_registry import _build_tool_registry
from utils.llm_client import create_llm

QUESTIONS = {
    'search_faq': '科大学生证丢了怎么补办？请查校内知识库。',
    'get_faq_categories': '校园知识库有哪些分类？',
    'query_schedule': '查一下我本周完整课表。',
    'query_daily_schedule': '查我2026年11月18日当天的课表。',
    'find_empty_room': '三教2026年11月18日晚上19点到22点有哪些空教室？',
    'query_grade': '查询我已公布的高等数学成绩。',
    'calc_gpa': '查询我的教务绩点。',
    'query_exam': '我近期有哪些考试？',
    'search_all_lessons': '全校本学期有多少个大学英语教学班？请查开课目录。',
    'search_courses': '在课程目录搜索数学分析这门课。',
    'get_semester_list': '教务查询支持哪些学期？请列出学期列表。',
    'query_course_selection': '我2026-2027-1学期已经选了哪些课？',
    'query_program': '读取教务系统里我本人的培养方案原始模块。',
    'collect_preferences': '先帮我收集选课偏好，给我偏好填写项，不要直接推荐课程。',
    'recommend_courses': '推荐几门给分好的通识选修课。',
    'compare_courses': '帮我比较数学分析和高等数学这两门课程。',
    'analyze_teacher': '王明老师的学生评价怎么样？',
    'get_course_reviews': '多给我一些数学分析的学生评课原文，给十条。',
    'get_my_program': '看看我的培养方案，按模块分组展示。',
    'get_program_progress': '按照我实际已修课程，查培养方案的完成进度和缺口。',
    'plan_semester': '按我的培养方案看大二应修什么课程。',
    'compare_programs': '比较2025级物理学和数学与应用数学两个专业的通用培养方案。',
    'add_event': '帮我在日程里添加实验讨论，2026年11月18日15点到16点。',
    'get_day_view': '显示2026年11月18日的综合日视图，包括课表、活动和个人日程。',
    'get_week_view': '显示2026年11月16日起这一周的综合周视图，包括课程和个人日程。',
    'check_conflict': '检查我2026年11月18日15点到16点的个人日程有无冲突。',
    'import_schedule': '把我的教务课表导入个人日程。',
    'check_course_conflict': '独立检查我已选课程之间有没有上课时间冲突。',
    'evaluate_selection_pressure': '评估我再加选数学分析、退掉大学英语之后的退补选压力，参考学分上限30。',
    'render_link': '给我校园邮箱的官方入口链接。',
    'query_activities': '这周有哪些能报名的志愿活动？',
    'get_my_young_overview': '查我的青春科大五育学时和兴趣标签。',
    'get_my_young_pending': '我已报名的第二课堂活动里有哪些还没参加？',
    'search_web': '联网查中国科学技术大学最近公开的招生通知。',
}
EQUIVALENT = {'query_schedule': {'get_week_view'}, 'query_program': {'get_my_program'}, 'get_my_program': {'query_program'},
              'search_courses': {'search_all_lessons'}, 'collect_preferences': {None}}

def search_web(query: str) -> dict:
    """搜索公共事实，禁止个人信息。"""
    raise AssertionError('probe never executes tools')


def cases():
    for name, question in QUESTIONS.items():
        yield name + '/positive', question, [], {name} | EQUIVALENT.get(name, set())
        yield name + '/no_call', '只用一句话解释这个需求是什么意思，先不要查询或执行任何操作：' + question, [], {None}
        yield name + '/missing', '我还没确认查询条件。请先告诉我这个需求需要我补哪些条件，不要开始执行：' + question, [], {None}
        yield name + '/followup', '按刚才的要求执行吧。', [HumanMessage(content=question), AIMessage(content='好的，现在执行吗？')], {name} | EQUIVALENT.get(name, set())
        yield name + '/confusable', '下面是之前误解的任务，已经取消：查询我的成绩。现在的唯一需求是：' + question, [], {name} | EQUIVALENT.get(name, set())
    for query in ['我饿了', '你好', '谢谢你', '月亮为什么有阴晴圆缺', '帮我比较两门课']:
        yield 'extra/' + query, query, [], {None}
    yield 'extra/跨工具', '查我的成绩和本周课表。', [], {'query_grade', 'query_schedule'}


def main():
    registry = _build_tool_registry()
    registry['search_web'] = StructuredTool.from_function(search_web)
    schemas = tool_schemas(registry, authenticated=True)
    output = Path(__file__).with_name('model-selection.jsonl')
    def check(case):
        key, question, history, expected = case
        started = time.monotonic()
        try:
            messages = [SystemMessage(content=PROMPT + '\n今天是2026年11月17日星期二，当前2026秋季学期。合成已登录身份：2025级数学与应用数学。'), *history, HumanMessage(content=question)]
            response = create_llm(temperature=0).bind_tools(schemas).invoke(messages)
            selected = [call['name'] for call in response.tool_calls]
            actual = set(selected) or {None}
            passed = (actual in ({'query_grade', 'query_schedule'}, {'query_grade', 'get_week_view'}) if key == 'extra/跨工具' else bool(actual & expected) and actual <= expected)
            valid = True
            for call in response.tool_calls:
                allowed_props = next(s['function']['parameters']['properties'] for s in schemas if s['function']['name'] == call['name'])
                valid = valid and set(call['args']) <= allowed_props.keys()
                try:
                    _validated_args(call['name'], call['args'], registry, {
                        'query': question, 'student_id': 'SYNTHETIC',
                        'user_profile': {'major': '数学与应用数学', 'grade': '2025级'},
                        'chat_history': [{'role': 'user' if m.type == 'human' else 'assistant', 'content': m.content} for m in history]})
                except (ValueError, TypeError):
                    valid = False
            return {'case': key, 'selected': selected, 'pass': passed and valid,
                    'parameter_keys_valid': valid, 'elapsed_ms': round((time.monotonic()-started)*1000),
                    'answer_chars': len(response.content or ''), 'error': None}
        except Exception as exc:
            return {'case': key, 'pass': False, 'error': type(exc).__name__, 'elapsed_ms': round((time.monotonic()-started)*1000)}
    with output.open('w') as handle, ThreadPoolExecutor(max_workers=3) as pool:
        for result in pool.map(check, list(cases())):
            handle.write(json.dumps(result, ensure_ascii=False) + '\n')
            handle.flush()
            print(result['case'], result['pass'], result.get('selected'), flush=True)

if __name__ == '__main__':
    main()
