"""Regressions from independent campus corpus: route the requested object, not 推荐."""
from types import SimpleNamespace
import pytest
from agents.qa import nodes
from agents.qa.recommendation import is_recommendation_followup


def state(query, **kw):
    return {'query': query, 'intent': '选课推荐', 'student_id': 'SYNTHETIC',
            'user_profile': {'college': '计算机学院', 'major': '计算机科学与技术', 'grade': '2025'},
            'tool_results': [], **kw}

@pytest.mark.parametrize('query', [
 '推荐一部电影', '推荐一个适合我记笔记的软件', '推荐几个校园活动',
 '不要推荐课程，查一下我的成绩', '我的课冲突吗，不用推荐课程',
 '有推荐的吗', '推荐一些适合孩子的户外活动',
])
def test_non_course_recommendation_is_not_course_action(query):
    assert not nodes._is_recommendation_request(query)

@pytest.mark.parametrize('query', [
 '推荐轻松的艺术课', '图论课推荐', '推荐几门课', '下学期选什么课好',
 '不要按我的培养方案推荐，推荐全校轻松课', '有没有水课',
])
def test_explicit_course_recommendation_stays_course_action(query):
    assert nodes._is_recommendation_request(query)

@pytest.mark.parametrize(('query','tools'), [
 ('成绩的事先不管了，推荐几个今晚的校内讲座吧', ['query_activities']),
 ('先看一下我明天的课表，再帮我推荐近期可以报名的活动', ['query_daily_schedule','query_activities']),
 ('我这周课程很多，不想再选课了，推荐几个周末可以报名的校园美育活动', ['query_activities']),
 ('我想看看我已经报名但还没参加的活动，别给我推荐新的', ['get_my_young_pending']),
 ('我报名过的活动在哪里看，青春科大怎么进去', ['get_my_young_pending','render_link']),
 ('先不要推荐活动了，想找几门作业少的通识课', ['recommend_courses']),
 ('不要按方案推荐了，我现在只想知道数学分析多少分', ['query_grade']),
 ('推荐什么先不说了，帮我查一下我的课表', ['query_schedule']),
 ('点评我培养方案课程中的图论', ['analyze_teacher']),
 ('把明天下午三点的组会加到我的日程里面，地点在实验楼', ['add_event']),
])
def test_actual_think_uses_object_and_active_clause(query, tools):
    result=nodes.think(state(query,llm_down=True))
    assert [c['tool'] for c in result.get('tool_calls',[])] == tools


def test_unspecified_recommendation_clarifies_object_first():
    result=nodes.think(state('有推荐的吗？',llm_down=True))
    assert result['decision']=='clarify'
    assert '活动' in result['clarify_question']
    assert '通识课，还是按培养方案' not in result['clarify_question']


def test_activity_history_does_not_activate_course_requirements():
    s=state('轻松一点的', chat_history=[{'role':'user','content':'推荐几个校园活动'},
                                     {'role':'assistant','content':'你想看哪类活动？'}])
    assert not is_recommendation_followup(s)


def test_explicit_cancellation_does_not_inherit_course_recommendation():
    s=state('不要推荐了',chat_history=[{'role':'user','content':'推荐通识课'}])
    result=nodes.think({**s,'llm_down':True})
    assert not result.get('tool_calls')
    assert result['decision']=='compose'


def test_negated_program_scope_does_not_fetch_program():
    s=state('这学期必修压力比较大，推荐几门作业少的文化艺术通识选修课，不用只看培养方案')
    assert nodes.think({**s,'llm_down':True})['tool_calls'][0]['tool']=='recommend_courses'

@pytest.mark.parametrize(('query','world'), [
 ('推荐一部好看的电影',True),('推荐一个适合通勤的耳机，不要课程',True),
 ('校园卡不见了，补办和挂失先后怎么弄，周末还能办理吗',False),
 ('什么是志愿服务，对社会有什么好处',True),
])
def test_parse_world_boundary_respects_object_not_misclassified_label(monkeypatch,query,world):
    monkeypatch.setattr(nodes,'classify',lambda q:{'intent':'选课推荐','top3':[]})
    monkeypatch.setattr(nodes,'_get_rewrite_worker',lambda:SimpleNamespace(enabled=lambda:False))
    monkeypatch.setattr(nodes,'_get_faq_store',lambda:SimpleNamespace(search=lambda *a,**k:{'results':[],'found':False}))
    assert nodes.embedding_parse(state(query))['world_knowledge'] is world

@pytest.mark.parametrize('query', ['不要推荐物理，想要音乐课', '不要推荐课程而是校园活动'])
def test_contrast_keeps_positive_task(query):
    expected='query_activities' if '校园活动' in query else 'recommend_courses'
    assert nodes.think(state(query,llm_down=True))['tool_calls'][0]['tool']==expected


def test_course_workload_background_is_not_selection_pressure_request(monkeypatch):
    def forbidden(*a,**k): raise AssertionError('explicit course request should not require planning model')
    monkeypatch.setattr(nodes,'create_llm',forbidden)
    s=state('这学期必修压力比较大，推荐几门作业少的文化艺术通识选修课，不用只看培养方案')
    first=nodes.think(s)
    assert first.get('llm_down') is not True
    assert first['tool_calls'][0]['tool']=='recommend_courses'
    result={'tool':'recommend_courses','args':first['tool_calls'][0]['args'],'status':'done','result':{'recommendations':[],'total':0}}
    final=nodes.think({**s,'tool_results':[result],'rounds':1})
    assert final['decision']=='compose'
    assert not final['tool_calls']


def test_stop_request_is_not_rewritten_into_another_recommendation(monkeypatch):
    def forbidden(): raise AssertionError('a stop instruction needs no rewrite')
    monkeypatch.setattr(nodes,'_get_rewrite_worker',forbidden)
    out=nodes.embedding_parse(state('不要推荐了',chat_history=[{'role':'user','content':'推荐通识课'}]))
    assert out['chitchat'] is True
    assert out['world_knowledge'] is False
    assert nodes.think({**state('不要推荐了'),**out})['decision']=='compose'

@pytest.mark.parametrize('query', [
 '这学期必修压力比较大，推荐几门作业少的文化艺术通识选修课，不用只看培养方案',
 '我必修已经很多了，想找几门轻松的通识选修课',
])
def test_existing_required_workload_is_not_a_required_course_filter(query):
    result=nodes.think(state(query,llm_down=True))
    request=result['tool_calls'][0]['args']['request']
    assert request['required_status']=='elective'
    assert request['categories']==['general']


def test_capability_question_answers_capabilities_without_fetching_activity_data():
    s=state('你能帮我做什么，能查学校活动吗')
    decision=nodes.think(s)
    answer=nodes.compose({**s,**decision})['answer']
    assert not decision['tool_calls']
    assert '活动' in answer and '课表' in answer

@pytest.mark.parametrize('query', ['我明天的课', '明天的课程', '我下周二的课呢'])
def test_short_day_course_request_remains_a_daily_read(query):
    out=nodes._direct_tool_route(state(query))
    assert [c['tool'] for c in out['tool_calls']]==['query_daily_schedule']


def test_full_day_workload_statement_does_not_start_an_extra_schedule_read():
    out=nodes._direct_tool_route(state('我明天的课程很多，推荐几个周末美育活动'))
    assert [c['tool'] for c in out['tool_calls']]==['query_activities']


def test_negative_workload_is_a_filter_not_stopping_recommendation():
    out=nodes.think(state('不要推荐作业多的课',llm_down=True))
    assert out['tool_calls'][0]['tool']=='recommend_courses'
    assert out['tool_calls'][0]['args']['request']['preferences']['workload']=='low'


def test_contrast_without_comma_keeps_later_grade_read():
    out=nodes.think(state('不用推荐课程了但帮我查一下本学期成绩',llm_down=True))
    assert out['tool_calls'][0]['tool']=='get_semester_list'


def test_contrast_without_comma_keeps_pending_activities():
    out=nodes.think(state('不用推荐新活动但帮我看看已经报名的活动',llm_down=True))
    assert [c['tool'] for c in out['tool_calls']]==['get_my_young_pending']


def test_world_explanation_keeps_explicit_grade_subtask(monkeypatch):
    monkeypatch.setattr(nodes,'classify',lambda q:{'intent':'查成绩','top3':[]})
    monkeypatch.setattr(nodes,'_get_rewrite_worker',lambda:SimpleNamespace(enabled=lambda:False))
    monkeypatch.setattr(nodes,'_get_faq_store',lambda:SimpleNamespace(search=lambda *a,**k:{'results':[],'found':False}))
    s=state('解释一下图论里的欧拉回路，顺便查一下我图论的成绩')
    parsed=nodes.embedding_parse(s)
    assert not parsed['world_knowledge']
    out=nodes.think({**s,**parsed,'llm_down':True})
    assert [c['tool'] for c in out['tool_calls']]==['query_grade']
    assert '欧拉回路' in out['effective_query']


def test_grade_read_and_schedule_write_both_run_in_requested_order():
    s=state('先查一下我的成绩，再把明天下午三点组会添加到日程',llm_down=True)
    first=nodes.think(s)
    assert [c['tool'] for c in first['tool_calls']]==['query_grade']
    assert first['tool_calls'][0]['args']=={}
    results=[{'tool':'query_grade','status':'done','args':first['tool_calls'][0]['args'],'result':{'grades':[]}}]
    second=nodes.think({**s,'tool_results':results,'rounds':1})
    assert [c['tool'] for c in second['tool_calls']]==['add_event']
    assert '成绩' not in second['tool_calls'][0]['args']['title']
    results.append({'tool':'add_event','status':'done','args':second['tool_calls'][0]['args'],'result':{'success':True}})
    final=nodes.think({**s,'tool_results':results,'rounds':2})
    assert final['decision']=='compose' and not final['tool_calls']


def test_grade_background_does_not_authorize_extra_personal_read():
    out=nodes.think(state('我成绩还没出，推荐几个校园活动',llm_down=True))
    assert [c['tool'] for c in out['tool_calls']]==['query_activities']

@pytest.mark.parametrize('clock', ['下午三点', '下午3点', '15:00'])
def test_explicit_schedule_clock_is_not_replaced_with_whole_afternoon(clock):
    out=nodes.think(state(f'把明天{clock}的组会加到我的日程里面',llm_down=True))
    args=out['tool_calls'][0]['args']
    assert args['start_time'].endswith('T15:00:00')
    assert args['end_time'].endswith('T16:00:00')
    assert args['title']=='组会'


def test_world_explanation_keeps_explicit_schedule_write(monkeypatch):
    monkeypatch.setattr(nodes,'classify',lambda q:{'intent':'世界知识','top3':[]})
    monkeypatch.setattr(nodes,'_get_rewrite_worker',lambda:SimpleNamespace(enabled=lambda:False))
    monkeypatch.setattr(nodes,'_get_faq_store',lambda:SimpleNamespace(search=lambda *a,**k:{'results':[],'found':False}))
    s=state('解释欧拉回路，再把明天下午三点的讨论加入我的日程')
    parsed=nodes.embedding_parse(s)
    assert not parsed['world_knowledge']
    out=nodes.think({**s,**parsed,'llm_down':True})
    assert [c['tool'] for c in out['tool_calls']]==['add_event']


@pytest.mark.parametrize(('query','course'), [
 ('先查一下我的成绩', None),
 ('查我的成绩', None),
 ('顺便查一下我图论的成绩', '图论'),
 ('先查一下我的图论成绩', '图论'),
])
def test_grade_request_prefix_is_not_a_course_name(query, course):
    out=nodes.think(state(query,llm_down=True))
    assert out['tool_calls'][0]['tool']=='query_grade'
    assert out['tool_calls'][0]['args'].get('course_name')==course


@pytest.mark.parametrize('query', [
 '怎么在我的日程里添加一个活动？',
 '告诉我怎么把明天下午三点的活动添加到日程',
 '如何添加日程',
])
def test_schedule_usage_question_never_forces_a_write(query):
    s=state(query,llm_down=True)
    results=[]
    for round_no in range(3):
        out=nodes.think({**s,'tool_results':results,'rounds':round_no})
        assert 'add_event' not in [call['tool'] for call in out.get('tool_calls',[])]
        results.extend({'tool':call['tool'],'args':call['args'],'status':'done','result':{'items':[]}}
                       for call in out.get('tool_calls',[]))


@pytest.mark.parametrize('query', [
 '把组会添加到日程',
 '把明天的组会添加到日程',
 '把下午三点的组会添加到日程',
 '把明天25点的组会添加到日程',
 '先查一下我的成绩，再把组会添加到日程',
])
def test_schedule_write_without_a_clock_clarifies_instead_of_using_default_time(query):
    s=state(query,llm_down=True)
    first=nodes.think(s)
    results=[{'tool':call['tool'],'args':call['args'],'status':'done','result':{'grades':[]}}
             for call in first.get('tool_calls',[])]
    out=nodes.think({**s,'tool_results':results,'rounds':1}) if results else first
    assert out['decision']=='clarify'
    assert not out['tool_calls']
    assert '时间' in out['clarify_question']
