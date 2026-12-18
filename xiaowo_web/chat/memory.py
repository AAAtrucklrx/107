"""User-controlled, account-bound preferences. Only direct requests can change them."""
from __future__ import annotations

import re
from typing import NamedTuple

from agents.qa.recommendation import is_recommendation_followup, recommendation_target
from xiaowo_web.chat.models import AnswerBundle


class Command(NamedTuple):
    action: str
    slot: str = ""
    value: str = ""


_SAVE = re.compile(r"(?:请)?(?:帮我)?记住[，,：: ]*我(?:喜欢|的(兴趣|学习目标|选课偏好)(?:是|为|[：:]))(.+)")
_REMOVE = re.compile(r"(?:请)?(?:忘记|清除|删除)(?:我的)?(兴趣|学习目标|选课偏好|(?:全部|所有|小蛙)?记忆)")
_ADVICE = re.compile(r"选什么课|学习(?:计划|建议|规划|目标)|学业规划|按我的(?:兴趣|偏好)|适合我的课")


def command(text: str) -> Command | None:
    q = text.strip(" 。！!")
    if q in ("查看我的记忆", "查看小蛙记忆", "我的记忆", "查看我的记忆？", "你记住了什么？"):
        return Command("show")
    if match := _REMOVE.fullmatch(q):
        return Command("delete", "" if match[1].endswith("记忆") else match[1])
    if (match := _SAVE.fullmatch(q)) and not q.endswith(("吗", "?", "？")):
        return Command("save", match[1] or "兴趣", match[2].strip())
    return None


def ignores_memory(question: str) -> bool:
    return bool(re.search(r"(?:忽略|不按|不用|不要用|不考虑).{0,5}(?:记忆|偏好|兴趣)|无偏好|没有偏好", question))


def relevant(question: str, history: list[dict]) -> bool:
    return not ignores_memory(question) and (
        bool(_ADVICE.search(question)) or recommendation_target(question) == "course"
        or is_recommendation_followup({"query": question, "chat_history": history})
    )


def respond(cache, principal, cmd: Command) -> AnswerBundle:
    from xiaowo_web.evidence.privacy import contains_personal_identity

    owner = principal.principal_id
    if principal.auth_mode != "cas" or cache is None:
        text = "小蛙记忆需要学校账号和可用的加密存储，本次未读写记忆。"
    elif cmd.action == "show":
        values = cache.read_memory(owner)
        text = ("\n".join(f"- {slot}　{value}" for slot, value in values.items()) if values
                else "还没有保存记忆。你可以说“记住我喜欢人工智能”。")
        text += "\n\n说“忘记我的兴趣”可以删除一项，说“清除全部记忆”可以全部删除。"
    elif cmd.action == "delete":
        count = cache.forget_memory(owner, cmd.slot)
        text = (f"已清除{cmd.slot or '全部小蛙记忆'}。" if count else "没有对应的已保存记忆。") + "聊天记录可在数据与设备中单独删除。"
    elif (not 1 <= len(cmd.value) <= 100 or contains_personal_identity(cmd.value, student_id=owner)
          or re.search(r"密码|口令|密钥|身份证|学号|https?://", cmd.value, re.I)):
        text = "未保存。请用 100 字以内的简短描述，省略个人标识、密码和链接。"
    else:
        cache.save_memory(owner, cmd.slot, cmd.value)
        text = f"已记住你的{cmd.slot}，以后提供学习或选课建议时会参考。说“查看我的记忆”可查看或删除。"
    return AnswerBundle(markdown=text, retrieval={"model_calls": 0, "input_tokens": 0, "output_tokens": 0,
                                                "tool_rounds": 0, "cache_eligible": False, "web_attempted": False})
