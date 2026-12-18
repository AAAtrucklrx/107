"""Deterministic privacy decisions that run before any retrieval provider."""

from __future__ import annotations

import re

from xiaowo_web.privacy_patterns import STUDENT_ID_PATTERN
from agents.qa.domain import is_personal_young
from agents.qa.tasks import is_personal_event

_PERSONAL_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:我的|帮我查|替我查|我这学期).{0,12}(?:成绩|绩点|GPA|课表|考试|选课|学分|培养方案|日程|活动画像)",
        r"(?:我(?:选|修|上)(?:过|了)?的|我已(?:选|修)).{0,10}(?:课|课程).{0,10}(?:评课|口碑|评价|评分|均分|平均分|成绩)",
        r"(?:成绩单|个人课表|个人培养方案|我的专业|我的年级)",
        # 学号名单与边界统一到 privacy_patterns：原先只认 PB，研究生学号整类漏判
        STUDENT_ID_PATTERN,
    )
)


def is_personal_query(question: str) -> bool:
    """Keep personal academic data and private reminders out of public retrieval."""

    return (is_personal_young(question) or any(pattern.search(question) for pattern in _PERSONAL_PATTERNS)
            or is_personal_event(question))
