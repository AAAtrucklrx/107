"""A small tool menu is a hint, never a new permission boundary."""
from __future__ import annotations

from dataclasses import dataclass
import re

from agents.qa.domain import active_task_text
from agents.qa.recommendation import recommendation_target
from tools.campus_kb_tools import faculty_items

MAX_TOOL_ROUNDS = 5
MAX_BATCH_SIZE = 3

# Keep overlapping groups. Ambiguous questions start with all authorized tools.
_GROUPS = {
    "records": (r"成绩|学分|绩点|加权|GPA|已修|学业|毕业", "query_grade calc_gpa get_semester_list"),
    "academic": (r"学分|培养|毕业|已修|学业|学期规划",
                 "query_program get_my_program get_program_progress plan_semester compare_programs "
                 "evaluate_selection_pressure get_semester_list"),
    "enrollment": (r"在修|已选|选课|学期|学业", "query_course_selection get_semester_list evaluate_selection_pressure"),
    "exams": (r"考试|考场", "query_exam get_semester_list"),
    "calendar": (r"课表|有.{0,4}课|日程|提醒|冲突|安排|待办|导入|教学周",
                 "query_daily_schedule query_schedule query_exam get_semester_list get_day_view get_week_view "
                 "check_conflict check_course_conflict add_event import_schedule"),
    "classroom": (r"教室|自习|[一二三四五]教|\d{4}教室", "find_empty_room"),
    "reviews": (r"评课|口碑", "get_course_reviews compare_courses analyze_teacher search_courses"),
    "courses": (r"课程|推荐|老师|通识|选修|选课|必修|开课|门课|退课",
                "get_course_reviews compare_courses recommend_courses search_courses search_all_lessons "
                "analyze_teacher collect_preferences query_course_selection check_course_conflict "
                "evaluate_selection_pressure get_semester_list"),
    "activity": (r"活动|志愿|二课|青春科大|五育|讲座|学时", "query_activities get_my_young_overview get_my_young_pending"),
    "research": (r"实验室|科研|导师|院系|教授|师资|教师|老师|研究方向|课题组|科研平台|进组",
                 "query_faculty_and_org analyze_teacher"),
    "campus": (r"校区|食堂|餐厅|校车|图书馆|学生证|报修|医保|毕业|大创|大研|快递|宿舍|校园|教学楼|通知|公告"
               r"|校内|校务|服务站|办事|预约|科室|接待点",
               "get_faq_categories"),
}
_GENERAL = {"search_faq", "search_web", "search_campus_notices", "render_link"}
PUBLIC_LOOKUPS = _GENERAL | {"get_faq_categories", "query_faculty_and_org"}
_GREETING = re.compile(r"(?:你好|您好|嗨|在吗|谢谢|多谢|再见|早上好|晚安|hi|hello)[啊呀啦哦~！。？!? ]*", re.I)
CLOCK = re.compile(r"(?:请问|告诉我|(?:真|已经)?(?:是|的|到)?(?:早上|上午|中午|下午|晚上)(?:了)?吗[，,？? ]*)?(?:现在|此刻|北京时间|现在北京时间)?几点(?:钟)?(?:了|啦|啊)?[？?！!。 ]*")
EXPAND_SCHEMA = {"type": "function", "function": {
    "name": "expand_tools", "description": "当前工具不足时单独调用，展开当前身份其余可用的校园工具。",
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
}}

# Sufficient data for bare table requests only. Analysis, filtering, comparisons,
# follow-ups and writes always return to the model.
_TABLES = {
    "query_grade": (r"成绩(?:单)?", "grades", "条成绩"),
    "query_exam": (r"考试(?:安排|时间表)", "exams", "场考试"),
    "query_daily_schedule": (r"(?:今天|明天|后天)(?:的课表|课表|有(?:什么|哪些)课)", "courses", "条课程安排"),
}
_PREFIX = r"(?:请)?(?:帮我|给我)?(?:查看|查询|看|查|列出|展示)?(?:一下)?(?:我的?)?"
_BARE = {key: re.compile(_PREFIX + pattern) for key, (pattern, _, _) in _TABLES.items()}
_ROOM = re.compile(_PREFIX + r"(?:今天|明天|后天|现在|上午|下午|晚上|[东西南北中]区|高新(?:区|[ABC]楼)|[一二三四五]教|\d|[A-Za-z]|第|节|点|到|[-:~]|的|空闲|可用|有|哪些|哪间|空|自习|教学楼|教室|安排|排课|情况|时间|空档)+")
_COMPOUND = re.compile(r"结合|综合|交叉核实|逐[门项一]|分别|对照|并且|然后|再根据|对比|比较|规划|分析")
_GOALS = {
    "成绩": ("成绩", {"query_grade"}),
    "绩点": ("绩点|GPA", {"calc_gpa"}),
    "已获学分": ("已修学分|已获学分", {"calc_gpa"}),
    "考试": ("考试|考场", {"query_exam"}),
    "课表": ("课表|日课表", {"query_schedule", "query_daily_schedule", "get_day_view", "get_week_view"}),
    "在修": ("在修|已选课程|选课情况", {"query_course_selection"}),
    "方案": ("培养方案", {"get_my_program"}),
    "培养进度": ("学分缺口|毕业进度|培养进度|必修进度", {"get_program_progress"}),
    "评课": ("评课|口碑", {"get_course_reviews", "compare_courses"}),
}


def _evidence_text(results: list[dict]) -> set[str]:
    """Only readable facts count. The same source can receive a new citation each round."""
    facts = set()
    for row in results:
        data = row["result"]
        if data["outcome"] not in {"ok", "partial"}:
            continue
        if row["tool"] in {"search_faq", "search_campus_notices"}:
            facts.update((item.get("content") or item.get("title") or "").strip()
                         for item in data.get("results", []))
        elif row["tool"] == "query_faculty_and_org":
            facts.update(item[key] for item in faculty_items(data)
                         for key in ("name_zh", "org_unit", "canonical_name", "name") if item.get(key))
        elif row["tool"] == "search_web":
            facts.update(item["excerpt"].strip() for item in data.get("sources", [])
                         if item.get("excerpt") and item.get("excerpt_kind") != "link_only")
    return facts - {""}


@dataclass(frozen=True)
class TaskPlan:
    groups: frozenset[str]
    goals: tuple[str, ...]
    rounds: int
    bare_tool: str = ""
    each_review: bool = False
    recommending: bool = False

    def menu(self, authorized: set[str]) -> set[str]:
        if not self.groups:
            return authorized
        tools = set() if "chat" in self.groups else _GENERAL.copy()
        for group in self.groups:
            if group in _GROUPS:
                tools.update(_GROUPS[group][1].split())
        return tools & authorized

    def pending_reviews(self, results: list[dict]) -> list[int]:
        """Use 1-based row numbers. Keep names and other user data out of instructions."""
        if not self.each_review:
            return []
        courses = [course for row in results if row["tool"] == "query_course_selection"
                   for course in row["result"].get("selections", [])]
        checked = {row["args"]["course_name"] for row in results if row["tool"] == "get_course_reviews"
                   and row["result"].get("outcome") in {"ok", "empty", "partial"}}
        return [i for i, course in enumerate(courses, 1)
                if course.get("course_name") and course["course_name"] not in checked]

    def next_budget(self, results: list[dict], batch_size: int, rounds: int, budget: int) -> int:
        """Offer room for outstanding work. The model can always answer early."""
        pending = self.pending_reviews(results)
        if pending:
            batches = (len(pending) + MAX_BATCH_SIZE - 1) // MAX_BATCH_SIZE
            budget = max(budget, rounds + batches)
        if rounds == budget and budget < MAX_TOOL_ROUNDS:
            prior = _evidence_text(results[:-batch_size])
            if prior and _evidence_text(results[-batch_size:]) - prior:
                budget += 1
        return min(budget, MAX_TOOL_ROUNDS)

    def progress(self, results: list[dict], remaining: int) -> str:
        """Separate coverage, missing evidence and terminal failures."""
        if not results:
            return ""
        covered, blocked = set(), set()
        for row in results:
            data, tool = row["result"], row["tool"]
            if data["outcome"] in {"auth_required", "unavailable"}:
                blocked.add(tool)
            elif data["outcome"] in {"ok", "empty"} and data.get("complete") is not False:
                covered.update(g for g in self.goals if tool in _GOALS[g][1])
                if tool == "query_grade":
                    overview = data.get("overview") or {}
                    if overview.get("gpa") is not None:
                        covered.add("绩点")
                    if overview.get("completed_credits") is not None:
                        covered.add("已获学分")
        missing = [g for g in self.goals if g not in covered and not _GOALS[g][1] <= blocked]
        attempts = "、".join(dict.fromkeys(r["tool"] for r in results))
        text = f"\n已尝试 {attempts}。剩余 {remaining} 轮。"
        if missing:
            text += "可能还需核实 " + "、".join(missing) + "。"
        pending = self.pending_reviews(results)
        if pending:
            text += "选课列表中评课未查的序号：" + "、".join(map(str, pending)) + "。"
            if remaining and "get_course_reviews" not in blocked:
                text += f"按列表顺序分批，每轮最多查 {MAX_BATCH_SIZE} 门。"
        return text


def plan_request(question: str, *, event=False, dining=False, course_followup=False) -> TaskPlan:
    q = re.sub(r"\s+", "", active_task_text(question)).strip("。！？?!")
    if _GREETING.fullmatch(q):
        return TaskPlan(frozenset({"chat"}), (), 1)
    groups = {g for g, (pattern, _) in _GROUPS.items() if re.search(pattern, q, re.I)}
    if event:
        groups.add("calendar")
    if course_followup:
        groups.add("courses")
    if dining:
        groups.add("campus")
    recommending = course_followup or recommendation_target(question) == "course"
    goals = tuple(g for g, (pattern, _) in _GOALS.items()
                  if re.search(pattern, q, re.I) and not (g == "课表" and recommending))
    each_review = any(re.search(r"每一?门|逐门|分别|各门|所有|全部", clause)
                      for clause in q.split("，") if re.search(r"评课|口碑", clause))
    bare = next((key for key, pattern in _BARE.items() if pattern.fullmatch(q)), "")
    if "classroom" in groups and _ROOM.fullmatch(q):
        bare = "find_empty_room"
    rounds = 2
    if len(goals) >= 3 or _COMPOUND.search(q) and (len(goals) >= 2 or len(groups) >= 2):
        rounds = min(MAX_TOOL_ROUNDS, max(3, len(goals) + 1))
    elif re.search(r"交叉核实|多来源|多步骤|按顺序|逐[一项]核实|深入调查|先.+再.+(?:最后|然后)", q):
        rounds = 3
    return TaskPlan(frozenset(groups), goals, rounds, bare, each_review, recommending)


def table_answer(plan: TaskPlan, entry: dict, cards: list[dict], question: str) -> str | None:
    name, data = entry["tool"], entry["result"]
    if name != plan.bare_tool or name not in _TABLES or not cards:
        return None
    if (data["outcome"] != "ok" or data.get("complete") is False or data.get("stale")
            or data.get("limitations") or data.get("message") or data.get("source") not in {"real", "jw_personal"}):
        return None
    _, field, label = _TABLES[name]
    count = len(cards[0]["rows"])
    if count != len(data[field]) or data.get("count", count) != count:
        return None
    if name == "query_exam" and data["source"] != "jw_personal":
        return None
    if name == "query_daily_schedule":
        from utils.time_parser import parse_natural_time
        if data.get("date") != parse_natural_time(question)["date"].isoformat():
            return None
    elif any(entry.get("args", {}).get(key) for key in ("course_name", "semester")):
        return None
    scope = data.get("date") if name == "query_daily_schedule" else data.get("semester")
    prefix = f"{scope}，" if scope else ""
    return f"{prefix}教务系统共返回 {count} {label}，详见下方表格。"


def event_receipt(entry: dict) -> str:
    """Confirm only a completed write. A partial conflict check is not an all-clear."""
    args, saved = entry["args"], entry["result"]
    start, end = args["start_time"].replace("T", " ")[:16], args["end_time"].replace("T", " ")[:16]
    if start[:10] == end[:10]:
        end = end[11:]
    place = f"，地点为{args['location']}" if args.get("location") else ""
    lines = [f"已添加日程「{args['title']}」，时间为 {start} 至 {end}{place}。"]
    if saved.get("conflicts"):
        titles = "、".join(item["title"] for item in saved["conflicts"])
        lines.append(f"这段时间与「{titles}」有冲突。")
    if saved.get("course_check_complete") is False:
        lines.append("课程时间未完整核实，请再对照教务课表。")
    elif saved.get("message") and not saved["message"].startswith("已添加"):
        lines.append(saved["message"])
    return "\n".join(lines)
