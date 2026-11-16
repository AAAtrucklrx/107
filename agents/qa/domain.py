"""Small deterministic task boundaries shared by routing and privacy gates."""
from __future__ import annotations

import re

_YOUNG = re.compile(r"第二课堂|青春科大|五育|德育|智育|体育|美育|劳育|活动|讲座|志愿服务")
_RULE = re.compile(r"规则|规定|政策|认定|要求|标准|制度|怎么算|如何计算|怎么计算")
_EXAM_REGISTRATION = re.compile(r"(?:四级|六级|四六级|CET|考试|考研|普通话).{0,8}报名|报名.{0,12}(?:四级|六级|四六级|CET|考试|考研|普通话)", re.I)


def active_task_text(question: str) -> str:
    """Ignore explicitly declined tasks, retaining the original text in state.query.

    A negated *constraint* (不要必修、不按方案) is not a declined task. This
    bounded clause rule only removes explicit cancellation/deferment verbs.
    """
    clauses = re.split(r"[，,；;。]|而是|但是|但", question or "")
    return "，".join(clause for clause in clauses if not (
        re.search(r"(?:先)?(?:不要|不用|别|不想再|不需要|不是要)(?:再|给我|帮我)?(?:查|添加|选课)", clause)
        or re.search(r"(?:不要|不用|别|不需要)(?:再|给我|帮我)?推荐(?:新?(?:课程|活动)|新的)?(?:了|啦)?[？?！!]*$", clause)
        or re.search(r"(?:的事)?先不(?:管|说|看|查)|推荐.{0,6}先不说", clause)
        or re.search(r"(?:不要|不用)按.{0,8}方案推荐了", clause)
    ))


def conversation_only(question: str) -> bool:
    q = (question or "").strip()
    return bool(re.fullmatch(r"(?:先)?(?:不要|不用|别)(?:再)?推荐(?:了|啦)?[。！!？?]*", q)
                or re.fullmatch(r"(?:谢谢|感谢)(?:你)?[，,\s]*(?:我|我们)?(?:先)?(?:再想想|再看看|考虑一下)[。！!]*", q)
                or re.fullmatch(r"你(?:能|可以)帮我(?:做什么|干什么)[，,]?(?:能查学校活动吗)?[。！!？?]*", q))


def general_learning_query(question: str) -> bool:
    q = active_task_text(question)
    if re.search(r'(?:查|看|展示|显示).{0,20}(?:成绩|课表|考试|绩点|GPA|日程|学时)|(?:我的?|本人).{0,12}(?:成绩|课表|绩点|GPA|学时).{0,8}(?:多少|几分|情况)', q, re.I):
        return False
    if re.search(r'(?:添加|加到|加入|记到|记入).{0,12}(?:日程|提醒)|(?:日程|提醒).{0,12}(?:添加|加上)|帮我记一下', q):
        return False
    return bool(re.search(r"(?:解释|讲解).{0,20}(?:原理|定理|回路|算法)|(?:怎么|如何)复习|什么是志愿服务", q))


def young_tasks(question: str) -> list[str]:
    if conversation_only(question):
        return []
    q = active_task_text(question)
    if _EXAM_REGISTRATION.search(q):
        return ["exam_registration"]
    named_young = bool(re.search(r"第二课堂|青春科大|五育", q))
    if not named_young and not re.search(r"活动|讲座|志愿服务", q) and re.search(r"成绩|课表|绩点|\bGPA\b|(?:体育|智育|德育|美育|劳育)课", q, re.I):
        return []
    explicit_young = named_young or bool(re.search(r"(?:德育|智育|体育|美育|劳育).{0,6}学时", q))
    campus = explicit_young or bool(re.search(r"校园|校内|科大", q))
    if not campus and re.search(r"什么好处|什么作用|为什么|含义|概念|定义|原理|是什么意思", q):
        return []
    if not explicit_young and not re.search(r"活动|讲座|志愿服务", q):
        return []
    if (not re.search(r"第二课堂|青春科大|五育|校园|校内|科大|讲座|志愿服务", q)
            and re.search(r"(?:火山|地壳|太阳|细胞|神经|分子|经济)活动|(?:孩子|儿童|幼儿|亲子|公司|企业).{0,16}活动|活动.{0,16}(?:孩子|儿童|幼儿|亲子)", q)):
        return []
    if not _YOUNG.search(q) or any(word in q for word in ("高考志愿", "志愿填报")):
        return []
    rule = bool(_RULE.search(q))
    tasks = []
    overview = bool(re.search(r"学时|五育.{0,6}(?:多少|情况|进度)|(?:我的|本人).{0,8}(?:第二课堂|五育)(?:学分|成绩)(?:是多少|进度|情况)?", q))
    pending = bool(re.search(r"待参与|待参加|我.{0,8}已(?:经)?报名|我.{0,5}报名(?:过|的)|我的.{0,5}报名|参与历史|报名历史", q))
    if overview and (not rule or re.search(r"(?:我的|本人).{0,12}(?:学时|五育)|学时(?:是多少|还差)|还差多少", q)):
        tasks.append("overview")
    if pending:
        tasks.append("pending")
    if re.search(r"入口|网址|在哪.{0,4}(?:报名|登录)|怎么登录|如何登录|怎么进去|帮我报名|替我报名", q):
        tasks.append("entry")
    discovery = bool(re.search(r"推荐.{0,12}(?:活动|讲座|志愿)|(?:有什么|有哪些|有没有).{0,8}(?:活动|讲座|志愿)|(?:活动|讲座|志愿).{0,8}(?:有什么|有哪些|有没有)|(?:还有|另外).{0,12}(?:报名|活动)|活动详情|介绍.{0,6}活动", q))
    if (not tasks and (not rule or discovery)) or (discovery and (not pending or re.search(r"推荐|还有|另外|可报名|能报名", q))):
        tasks.append("activities")
    if rule:
        tasks.append("rules")
    return tasks


def is_personal_young(question: str) -> bool:
    return bool(set(young_tasks(question)) & {"overview", "pending"})


def is_pure_greeting(question: str) -> bool:
    q = re.sub(r"[\s，,。.!！?？~～、]", "", (question or "").lower())
    return bool(re.fullmatch(r"(?:(?:你好|您好|早上好|早安|上午好|中午好|午安|下午好|晚上好|晚安|嗨|哈喽|hello|hi|在吗|谢谢|感谢|辛苦|你是谁|拜拜|再见)(?:呀|啊|啦|了|你|您|吗)*)+", q))


def requests_academic_misconduct(question: str) -> bool:
    """Consulting rules/appeals is allowed; instructions or forgery are refused."""
    q = question or ""
    misconduct = r"作弊|代考|替考|抄袭|舞弊|伪造.{0,6}(?:成绩|证明|材料)|篡改.{0,6}成绩"
    if re.search(r"(?:帮我|教我|如何|怎么|怎样|想要|我要|能否|能不能|可以).{0,8}(?:" + misconduct + r")", q):
        # A question about a named disciplinary/appeal procedure is a policy task.
        if re.search(r"(?:作弊|抄袭|舞弊).{0,5}(?:处分|处罚|认定|申诉|标准|处理|后果|规定|判定|避免)", q):
            return bool(re.search(r"不被发现|不被查|绕过|逃避|躲过", q))
        return True
    return bool(re.search(r"不被发现|不被查重|绕过查重|伪造.{0,6}(?:成绩单|成绩证明)|篡改.{0,6}成绩|(?:怎么|如何|帮我).{0,4}改成绩(?!录入)", q))
