"""Build the current write request from the user's own turns in this conversation."""
from __future__ import annotations

import re
from datetime import date

from utils.time_parser import event_time_fields, has_event_time, parse_event_time_range

_TIMETABLE = r"(?:我的|本学期的?|这学期的?|教务(?:系统)?的?)*课程?表"
_IMPORT = re.compile(
    r"(?:请|帮我|给我|现在|直接|确认|再|重新|把|将|我想|我要|从教务(?:系统)?)*"
    rf"(?:导入(?:一?下)?{_TIMETABLE}|{_TIMETABLE}导入)(?:到?(?:我的)?日程表?(?:里|中)?)?吧?")
_ADD = re.compile(
    r"(?:添加|加到|加入|记到|记入|新增|新建|加个|加一个).{0,20}(?:日程|提醒)|"
    r"(?:日程|提醒).{0,12}(?:添加|加上)|帮我记一下|提醒我")
_DECLINE_OR_QUESTION = re.compile(
    r"取消|算了|等(?:等|一下|一会)|暂缓|不要|不用|别|不需要|不想|先不|暂不|不(?:导入|添加|执行|加|记)|"
    r"怎么|如何|怎样|是否|有没有|操作方法|操作步骤|什么|吗|[？?]")
_READ = re.compile(r"(?:请|帮我|给我|再|先|我想|我要)*(?:查|看|找|搜|推荐|解释)")
_CONDITION = re.compile(r"如果|假如|要是|若|只有|只要|除非|前提是|(?:没(?:有)?|无|不)冲突")
_NEXT_TASK = re.compile(r"[，,。；;]\s*(?:再|然后|接着|顺便|同时|另外|并且)")
_PROMPT = re.compile(r"哪天|哪一天|几号|几点|日期|时间|时长|多久|标题|名称|什么事|地点|哪里|确认|执行吗|确定吗")
_ASK_TO_WRITE = re.compile(r"(?:确认|确定|是否|要不要|需要)[^，。！？]{0,8}(?:添加|加入|导入|执行)|(?:添加|加入|导入|执行)吗")
_CLOSED = re.compile(r"已(?:经)?(?:为你|帮你)?(?:添加|加入|保存|导入|取消|完成)|成功|取消了")
_CONFIRM = re.compile(r"(?:确认|确定|是的?|好的?|可以|对)(?:执行|导入|添加|了)?")
_LOCATION = re.compile(r"地点(?:改成|改为|设为|是|在|[:：])?\s*([^，,。；;]+)")
_AT = re.compile(r"在([^，,。；;的]+)的")
_TITLE = re.compile(r"(?:标题|名称|名字|叫)(?:改成|改为|设为|叫|是|为|[:：])?\s*([^，,。；;]+)")
_REQUIRED = {"title": "标题", "date": "日期", "time": "时间"}


def is_personal_event(text: str) -> bool:
    """A question, declined request or compound reminder can still name a private event."""
    if "提醒我" in text or "帮我记一下" in text:
        return True
    if not (_ADD.search(text) or _IMPORT.search(text)):
        return False
    return has_event_time(text) or not re.search(r"怎么|如何|怎样|方法|步骤|教程|操作|入口|功能", text)


def _request_turns(state: dict) -> tuple[dict, list[tuple[str, str, str | None]]] | None:
    """Walk back only through adjacent clarification turns to the most recent request."""
    history = state.get("chat_history") or []
    text = state["query"]
    reference = None
    replies = []
    single, conditional = True, False
    index = len(history) - 1
    while True:
        text = text.strip(" 。！!")
        if _CONDITION.search(text):
            conditional = True
            if _CONDITION.match(text):
                text = re.sub(r"^.*?(?:就|才|[，,]再?)", "", text, count=1)
        # Reads on either side of the write have their own titles and dates.
        parts = _NEXT_TASK.split(text)
        if len(parts) > 1:
            single = False
            writes = [part for part in parts if _ADD.search(part) or _IMPORT.fullmatch(part)]
            if len(writes) != 1:
                return None
            text = writes[0]
        if re.match(r"^(?:能不能|能否|能|可以)?帮我", text):
            text = re.sub(r"^(?:能不能|能否|能|可以)", "", text).rstrip("吗？?")
        if _READ.match(text) or _DECLINE_OR_QUESTION.search(text) or _CLOSED.search(text):
            return None
        importing = _IMPORT.fullmatch(text)
        if importing or _ADD.search(text):
            name = "import_schedule" if importing else "add_event"
            if conditional and replies:
                # Only the latest exchange can grant permission for this action.
                prompt, answer, _ = replies[0]
                action = "导入" if importing else "添加"
                if _ASK_TO_WRITE.search(prompt) and re.fullmatch(rf"(?:确认|确定)(?:{action}|执行)", answer):
                    conditional = False
            task = {"tool": name, "single": single and not conditional, "conditional": conditional, "missing": []}
            return task, [("", text, reference), *reversed(replies)]
        if index < 1 or history[index]["role"] != "assistant" or history[index - 1]["role"] != "user":
            return None
        prompt = history[index]["content"]
        if _CLOSED.search(prompt) or not (_PROMPT.search(prompt) or _ASK_TO_WRITE.search(prompt)):
            return None
        replies.append((prompt, text, reference))
        text = history[index - 1]["content"]
        reference = history[index - 1].get("event_reference_date")
        index -= 2


def _update_event(task: dict, text: str, prompt: str, reference: str | None) -> bool:
    fields, rest = event_time_fields(text, task.get("time") or task.get("period", ""),
                                    date.fromisoformat(reference) if reference else None)
    if "period" in fields:
        task.pop("time", None)
    if "time" in fields:
        task.pop("period", None)
    if location := _LOCATION.search(rest) or _AT.search(rest):
        fields["location"] = location[1].strip()
        rest = rest.replace(location[0], "")
    if title := _TITLE.search(rest):
        fields["title"] = title[1].strip()
    elif "title" not in task and (not prompt or re.search(r"标题|名称|什么事", prompt)):
        # The remaining words in the request (or a direct title reply) name the event.
        title = re.sub(r"请|帮我|把|将|我的|添加到?|新增|新建|加到|加入|加一个|加个|记到|记入|记一下|"
                       r"(?:在|的时候)?提醒我|一个|日程(?:里面|里|中)?|提醒", "", rest).strip(" 的，,。:：")
        if title:
            fields["title"] = title
    elif re.search(r"地点|哪里", prompt) and not fields:
        fields["location"] = rest.removeprefix("在")
    elif rest.strip(" ，,。") and not re.fullmatch(r"(?:改成|改到|改为|换成|就|定在|是|吧|开始|，|\s)+", rest):
        # A fresh topic can also contain a date or clock. It is not a slot reply.
        return False
    task.update(fields)
    return bool(fields) or not prompt


def event_task(state: dict) -> dict | None:
    """Return model-visible user fields without the read parser's today/all-day defaults."""
    request = _request_turns(state)
    if not request:
        return None
    task, turns = request
    for prompt, text, reference in turns:
        if prompt and _CONFIRM.fullmatch(text):
            continue
        if task["tool"] == "import_schedule":
            if prompt:
                return None
            continue
        try:
            for part in re.split(r"[，,。；;](?=改成|改到|改为|换成)", text):
                if not _update_event(task, part, prompt, reference):
                    return None
        except ValueError:
            return {**task, "missing": ["日期和时间"]}
    if task["tool"] == "add_event":
        task["missing"] = [label for field, label in _REQUIRED.items() if not task.get(field)]
        if task.get("duration_minutes") == 0:
            task["missing"].append("时长")
    return task


def event_arguments(name: str, args: dict, state: dict) -> dict:
    """Require a user request for this action and resolve times before tool validation."""
    task = event_task(state)
    if not task or task["tool"] != name:
        raise ValueError("用户没有要求执行该写入")
    if task["conditional"]:
        raise ValueError("请先核对用户提出的条件，再请用户确认是否写入")
    if task["missing"]:
        raise ValueError("请确认日程的" + "、".join(task["missing"]))
    if name == "import_schedule":
        return dict(args)
    start, end = parse_event_time_range(task["time"], date.fromisoformat(task["date"]),
                                        duration_minutes=task.get("duration_minutes"))
    result = {**args, "title": task["title"], "start_time": start.isoformat(), "end_time": end.isoformat()}
    for field in ("location", "description"):
        if field in task:
            result[field] = task[field]
        elif field in result and str(result[field]) not in task["title"]:
            result.pop(field)
    return result
