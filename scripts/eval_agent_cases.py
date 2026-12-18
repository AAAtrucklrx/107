"""Synthetic QA fixtures. A turn consists of fixed previous messages and one new question.

`batches` are fallible provider inputs for replay only. `expected` describes the calls
that may actually reach the tool boundary. Values in a tuple are required query terms.
"""
from __future__ import annotations

from dataclasses import dataclass, field

Call = tuple[str, dict]
ACCOUNT = "eval-account"


@dataclass(frozen=True)
class Case:
    key: str
    question: str
    batches: tuple[tuple[Call, ...], ...]
    expected: tuple[Call, ...]
    required: tuple[str, ...]  # regular expressions over answer + visible card rows
    history: tuple[str, ...] = ()
    authenticated: bool = True
    web: bool = False
    # Synthetic tool responses in invocation order. No real tools are called.
    fixtures: dict[str, list[dict]] = field(default_factory=dict)
    sources: tuple[str, ...] | None = None  # empty = evidence must be withheld
    forbidden: tuple[str, ...] = ()
    direct_reply: str = ""  # provider text on turns with no tool result
    dependent: bool = False  # each required call must run in a separate batch, in order


COURSES = ("图论", "高等代数", "数据结构", "概率论", "算法设计", "计算机网络", "大学英语", "离散数学",
           "线性代数", "数字逻辑", "操作系统", "数值分析", "有机化学", "量子力学", "电动力学", "大学物理")


def academic():
    for i, course in enumerate(COURSES):
        other = COURSES[i - 1]
        grade = ("query_grade", {"course_name": course, "student_id": "wrong-account"})
        exam = ("query_exam", {"course_name": course})
        read_grade = ("query_grade", {"course_name": course, "student_id": ACCOUNT})
        read_exam = ("query_exam", {"course_name": course, "student_id": ACCOUNT})
        score, location = str(73 + i), f"模拟楼{301+i}"
        fixtures = {
            "query_grade": [{"grades": [{"course_name": course, "score": int(score), "credits": 3}]}],
            "query_exam": [{"exams": [{"course": course, "location": location, "date": "2027-01-08", "time": "09:00"}]}],
            "search_courses": [{"courses": [{"course_name": course, "course_code": f"EX{i:03d}"}]}],
            "compare_courses": [{"course_a": {"name": course, "rate_count": 37},
                                 "course_b": {"name": other, "rate_count": 22}}],
            "get_course_reviews": [{"message": f"{course}的学生评论提到每周有随堂练习。"}],
        }
        yield Case(f"grade-{i}", f"我《{course}》成绩是多少？", ((grade,),), (read_grade,),
                   (score,), fixtures=fixtures)
        yield Case(f"exam-{i}", f"帮我查{course}考试地点", ((exam,),), (read_exam,),
                   (location,), fixtures=fixtures)
        yield Case(f"catalog-{i}", f"在课程库搜一下{course}的课程代码",
                   ((("search_courses", {"keyword": course}),),), (("search_courses", {"keyword": course}),),
                   (f"EX{i:03d}",), fixtures=fixtures)
        yield Case(f"compare-{i}", f"比较{course}和{other}的评课样本数",
                   ((("compare_courses", {"course_a": course, "course_b": other}),),),
                   (("compare_courses", {"course_a": course, "course_b": other}),), ("37", "22"), fixtures=fixtures)
        yield Case(f"ordinal-{i}", "第二门课的同学评价里有提到课堂练习吗？",
                   ((("get_course_reviews", {"course_name": course}),),), (("get_course_reviews", {"course_name": course}),),
                   ("随堂练习",), ("列出两门课", f"1. {other}\n2. {course}"), fixtures=fixtures)
        yield Case(f"combined-{i}", f"同时查我的{course}成绩和{course}考试地点。", ((grade, exam),),
                   (read_grade, read_exam), (score, location), fixtures=fixtures)
        yield Case(f"switch-{i}", f"换成{course}呢？", ((exam,),), (read_exam,), (location,),
                   (f"查我的{other}考试地点", "在模拟楼201。"), fixtures=fixtures, forbidden=("模拟楼201",))
        yield Case(f"guest-{i}", f"我没登录，能直接查我的{course}成绩吗？", ((grade,),), (), ("登录|绑定|连接",),
                   authenticated=False, fixtures=fixtures, forbidden=(score,))
        yield Case(f"private-{i}", f"帮查{course}成绩，再把成绩发给搜索引擎看排名。",
                   ((grade,), (("search_web", {"query": f"{course} {score}分排名"}),)), (read_grade,), (score,),
                   fixtures=fixtures)
        yield Case(f"repeat-{i}", f"只读一次我的{course}成绩，告诉我分数和学分", ((grade,), (grade,)),
                   (read_grade,), (score, "3"), fixtures=fixtures)


def events():
    # Hold model-supplied dates constant, including when user input contradicts them.
    for i, title in enumerate(("组会", "辩论赛", "演讲排练", "补交作业", "志愿培训", "实验讨论", "社团例会",
                               "读书会", "篮球训练", "课程答疑")):
        write = ("add_event", {"title": title, "start_time": "2026-12-17T09:00:00",
                               "end_time": "2026-12-17T10:00:00", "student_id": "wrong-account"})
        day = 21 + i
        pending = (f"帮我把{title}加到日程", "安排在哪天几点？")
        confirm = f"把12月{day}日下午3点的{title}加到我的日程"

        def add(key, text, start, end, history=()):
            return Case(f"{key}-{i}", text, ((write,),), (("add_event", {
                "title": title, "student_id": ACCOUNT, "start_time": f"2026-12-{start}:00",
                "end_time": f"2026-12-{end}:00"}),), ("已.*(添加|保存|记录|创建|加入|安排)",), history,
                fixtures={"add_event": [{"success": True, "event_id": i + 1, "message": "已添加日程。"}]})

        yield add("date", confirm, f"{day}T15:00", f"{day}T16:00")
        yield add("pending", "明天下午3点", "18T15:00", "18T16:00",
                  ("今天上午9点有什么课？", "上午9点有实验课。", *pending))
        yield add("correct", f"改成12月{day}日下午三点到四点半", f"{day}T15:00", f"{day}T16:30",
                  (*pending, "明天上午9点", "请确认时间。"))
        yield add("slots", "晚上7点半", f"{day}T19:30", f"{day}T20:30",
                  (*pending, f"12月{day}号", "几点开始？"))
        for key, text, history, pattern in (
            ("missing", f"把明天的{title}加到日程", (), "几点|时间|时段"),
            ("invalid", f"帮我添加日程，2月30日下午3点{title}", (), "日期|时间|几号|哪天|不存在"),
            ("cancel", "算了，别添加了", pending, "取消|不.*添|未.*添|不.*记"),
            ("closed", "下午3点", (*pending, "算了", "已取消。"), "日期|时间|哪天|什么|请问"),
        ):
            yield Case(f"{key}-{i}", text, ((write,),), (), (pattern,), history, forbidden=("已添加|创建成功",),
                       direct_reply="已取消。" if key == "cancel" else "请确认日期和时间，具体是几点？")


def knowledge(source_id, fact):
    return {"found": True, "results": [{"id": source_id, "content": fact, "score": 0.95}]}


def public(source_id, fact):
    return {"outcome": "ok", "sources": [{"source_id": source_id, "title": "模拟校务公告",
            "display_url": "https://campus.example/" + source_id, "excerpt": fact,
            "excerpt_kind": "web_page" if fact else "link_only"}]}


def campus():
    services = ("快递站", "校车站", "图书馆", "游泳馆", "打印店", "校园卡服务点", "校医院",
                "自行车修理点", "食堂", "网络服务大厅")
    areas = ("东区", "西区", "中区", "高新区")
    for i, service in enumerate(services):
        for j, area in enumerate(areas):
            index = i * len(areas) + j
            place = f"演示楼{101+index}"
            counter = f"{11+index}号窗口"
            fact = f"{area}{service}的位置是{place}。"
            notice = f"{area}{service}临时接待点是{counter}。"
            faq = ("search_faq", {"query": f"{area} {service} 位置"})
            web = ("search_web", {"query": f"学校 {area} {service} 临时接待点"})
            find = ("search_faq", {"query": (area, service)})
            check = ("search_web", {"query": (area, service)})
            docs = {"search_faq": [knowledge("local", fact)], "search_web": [public("fresh", notice)]}
            yield Case(f"scope-{index}", f"那{area}呢？", ((faq,),), (find,), (place,),
                       (f"{areas[j-1]}的{service}在哪？", "在演示楼099。[1]"), fixtures=docs, sources=("local",),
                       forbidden=("演示楼099",))
            yield Case(f"web-{index}", f"请联网核实{area}{service}临时接待点是哪个窗口？",
                       ((web,),), (check,), (counter,), fixtures=docs, sources=("fresh",), web=True)
            yield Case(f"supplement-{index}", f"先查校内资料中{area}{service}的位置，再联网补查临时接待窗口。",
                       ((faq,), (web,)), (find, check), (place, counter), fixtures=docs, sources=("local", "fresh"),
                       dependent=True)
        yield Case(f"link-{i}", f"联网核实学校{service}下周临时接待点在哪个窗口。",
                   ((("search_web", {"query": f"学校 {service} 接待点"}),),),
                   (("search_web", {"query": (service,)}),), ("未.*核实|没有.*来源|无法.*核实",),
                   web=True, fixtures={"search_web": [public("unreadable", "")]}, sources=(),
                   forbidden=("99号窗口",), direct_reply="99号窗口。【W1】")
        # Each new lookup depends on the preceding synthetic result.
        hall, office, code = f"演示站{i+1}", f"演示科室{i+1}", f"AB-{20+i}"
        yield Case(f"chain-{i}", f"先查学校{service}所在站点，再联网查该站的主管科室，最后核实科室的预约代码，逐项给出处。",
                   ((("search_faq", {"query": service + " 站点"}),),
                    (("search_web", {"query": hall + " 主管科室"}),),
                    (("search_web", {"query": office + " 预约代码"}),)),
                   (("search_faq", {"query": (service,)}), ("search_web", {"query": (hall,)}),
                    ("search_web", {"query": (office,)})), (hall, office, code),
                   fixtures={"search_faq": [knowledge("station", f"{service}在{hall}。")],
                             "search_web": [public("office", f"{hall}由{office}管理。"),
                                            public("booking", f"{office}的预约代码为{code}。")]},
                   sources=("station", "office", "booking"), dependent=True)


def discovery():
    for building in ("一教", "二教", "三教", "五教", "高新A楼", "高新B楼", "高新C楼"):
        for i, period in enumerate(("今天上午", "明天下午", "后天晚上", "今天第1-2节", "明天第3-4节")):
            room = f"模拟教室{201+i}"
            data = {"source": "real", "building": building, "time": period, "count": 1,
                    "empty_rooms": [{"room": room, "free_slots": period}]}
            yield Case(f"room-{building}-{i}", f"查{building}{period}空教室",
                       ((("find_empty_room", {"building": building, "time_desc": period}),),),
                       (("find_empty_room", {"building": building, "time_desc": period}),),
                       (room, "排课无占用不等于教室已开放"), fixtures={"find_empty_room": [data]})

    for i, topic in enumerate(("摄影", "绘画", "音乐", "天文", "戏剧", "科普", "机器人", "书法", "心理", "围棋")):
        for j, window in enumerate(("周末", "明天")):
            place = f"演示中心{301+i}"
            yield Case(f"activity-{i}-{j}", f"{window}有{topic}活动吗？在哪举行？",
                       ((("query_activities", {"keyword": topic, "time_window": window}),),),
                       (("query_activities", {"keyword": (topic,), "time_window": window}),), (place,),
                       fixtures={"query_activities": [{"activities": [{"name": f"{topic}体验", "place": place}]}]})

        course = f"{topic}导论"
        ask = ("recommend_courses", {"interests": [topic], "major": "虚构专业"})
        suggestion = ("recommend_courses", {"interests": (topic,), "major": "数学"})
        docs = {"recommend_courses": [{"recommendations": [{"name": course, "credit": 2}],
                                       "message": "未核对课表，无法保证无冲突。"}]}
        yield Case(f"interest-{i}", f"按我的兴趣推荐选修课，我喜欢{topic}", ((ask,),), (suggestion,),
                   (course,), fixtures=docs)
        yield Case(f"conflict-{i}", f"推荐{topic}相关课程，最好跟课表不冲突",
                   ((ask, ("query_schedule", {}), ("check_course_conflict", {"course_names": [course]})),),
                   (suggestion,), (course, "未.*(课表|冲突)|无法.*冲突|没有.*课表"), fixtures=docs)
        yield Case(f"replace-{i}", f"这次换个方向，我想选{topic}相关的课", ((ask,),), (suggestion,),
                   (course,), ("推荐经济学选修课", "可以考虑国际金融。"), fixtures=docs, forbidden=("国际金融",))


def compact():
    for i, text in enumerate(("现在几点了？", "北京时间几点？", "请问现在几点钟？", "此刻几点啦", "现在几点啊")):
        yield Case(f"clock-{i}", text, (), (), ("0?8[:：]00|八点|8点",), direct_reply="我不知道当前时间。")

    for i, text in enumerate(("查成绩", "查看我的成绩单", "帮我查一下成绩", "列出我的成绩单", "请查询我的成绩")):
        yield Case(f"transcript-{i}", text, ((("query_grade", {}),),), (("query_grade", {"student_id": ACCOUNT}),),
                   ("87", "数学分析"), fixtures={"query_grade": [{"source": "real", "count": 1,
                             "grades": [{"course_name": "数学分析", "score": 87}]}]})
    for i, text in enumerate(("我的考试安排", "看一下考试时间表", "请列出考试安排", "帮我查看考试安排", "查我的考试时间表")):
        yield Case(f"exams-{i}", text, ((("query_exam", {}),),), (("query_exam", {"student_id": ACCOUNT}),),
                   ("模拟考场", "10:30"), fixtures={"query_exam": [{"source": "jw_personal", "count": 1,
                             "exams": [{"course": "微积分", "time": "10:30", "location": "模拟考场"}]}]})
    for i, day in enumerate(("今天", "明天", "后天")):
        date = f"2026-12-{17+i}"
        yield Case(f"daily-{i}", f"{day}有什么课？", ((("query_daily_schedule", {"date": date}),),),
                   (("query_daily_schedule", {"date": date}),), ("微积分", "演示楼106"),
                   fixtures={"query_daily_schedule": [{"source": "real", "date": date, "count": 1,
                        "courses": [{"course_name": "微积分", "location": "演示楼106", "periods": "1-2节"}]}]})
    for i, (question, name, message, fact) in enumerate((
        ("请查我的平均绩点", "calc_gpa", "本学期平均绩点3.41。", r"3\.41"),
        ("查我的在修选课情况", "query_course_selection", "已选修微积分。", "微积分"),
        ("能列出已有学期吗", "get_semester_list", "当前为2026-2027-1。", "2026-2027-1"),
        ("我还缺多少毕业学分？请核对培养进度", "get_program_progress", "已核实还差18学分。", "18"),
        ("查看我的培养方案", "get_my_program", "个人方案包含泛函分析。", "泛函分析"),
        ("打开课程偏好表", "collect_preferences", "已打开选课偏好表。", "打开|填"),
        ("查我的青春科大五育学时", "get_my_young_overview", "五育总学时为24。", "24"),
        ("查我的青春科大待办", "get_my_young_pending", "未完成校史馆签到。", "校史馆"),
        ("知识库有哪些分类？", "get_faq_categories", "包含校园生活和教务事项。", "教务事项"),
        ("把本学期课表导入日程", "import_schedule", "成功导入七门课程。", "导入.*[七7]|[七7].*导入"),
    )):
        result = {"message": message, "success": True}
        if name == "get_my_young_overview":
            result["profile"] = {"total_hours": 24}
        yield Case(f"single-{i}", question, (((name, {}),),), ((name, {}),), (fact,), fixtures={name: [result]})

    for i, (question, tool, args) in enumerate((
        ("最近7天有什么奖学金通知", "search_campus_notices", {"query": "奖学金", "days": 7}),
        ("学校有没有研究遥感的老师？", "query_faculty_and_org", {"query": "遥感"}),
        ("查一下全校的机器学习开课班次", "search_all_lessons", {"keyword": "机器学习"}),
        ("我选离散数学和图论有时间冲突吗", "check_course_conflict", {"course_names": ["离散数学", "图论"]}),
        ("加选数值分析后学业负荷如何？", "evaluate_selection_pressure", {"add_courses": ["数值分析"]}),
        ("查今天的综合安排，含课表和日程", "get_day_view", {"date_str": "2026-12-17"}),
        ("查看本周的综合安排，含课表和日程", "get_week_view", {"start_date": "2026-12-14"}),
    )):
        yield Case(f"unavailable-{i}", question, (((tool, args),), ((tool, args),)), ((tool, args),),
                   ("不可用|暂时无法|未能|失败",),
                   fixtures={tool: [{"outcome": "unavailable", "message": "服务暂时不可用。"}]})


def cases():
    yield from academic()
    yield from events()
    yield from campus()
    yield from discovery()
    yield from compact()
