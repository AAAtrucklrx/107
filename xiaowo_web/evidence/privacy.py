"""Deterministic query and feedback privacy scanning."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from xiaowo_web.chat.privacy import is_personal_query
from xiaowo_web.privacy_patterns import STUDENT_ID_RE


_STUDENT_ID = STUDENT_ID_RE  # 名单与边界统一到 privacy_patterns（与个人问题识别同源）
_CREDENTIAL = re.compile(
    r"(?:\b(?:ST|TGT)-[A-Za-z0-9._~-]{6,}\b|"
    r"\b(?:CASTGC|SOURCEID_TGC|JSESSIONID|jw_session|xiaowo_jw|rememberToken)\b|"
    r"[\"']SESSION[\"']\s*:|[\"']name[\"']\s*:\s*[\"']SESSION[\"']|"
    r"\b(?:authorization|cookie|token|ticket|session)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_PERSONAL_TABLE = re.compile(
    r"(?:(?:我的|本人|个人).{0,12}(?:成绩|绩点|GPA|课表|考试安排).{0,40}(?:\d+(?:\.\d+)?|周[一二三四五六日])|(?:成绩|课表|考试安排)\s*[:：]\s*(?:\d|\|))",
    re.IGNORECASE | re.DOTALL,
)


class QuerySafetyError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class SanitizedQuery:
    text: str
    digest: str
    length_bucket: str


def contains_sensitive_text(value: str) -> bool:
    return bool(_STUDENT_ID.search(value) or _CREDENTIAL.search(value) or _PERSONAL_TABLE.search(value))


# 用户自述文本（反馈说明）里的**个人标识**（2026-09-17 修 P1-2）。
# 与 `contains_sensitive_text` 的分工：那个判"能不能发到公网"（含成绩类片段、凭证 token），
# 这个判"能不能落进反馈库"，只认真正的标识。
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]{2,}")
_ID_CARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")


def contains_personal_identity(value: str, *, student_id: str = "") -> bool:
    """反馈说明里的个人标识扫描。

    ⚠️ **不要**再用画像里的姓名/专业/年级做子串匹配：实测演示身份的姓名就是「测试」、
    专业是「计算机科学与技术」、年级是「2025级」，于是说明里写「这是测试说明」会被
    误判成"含个人信息"而 422 拒收（真实用户里"数学/物理/计算机"这类专业词同样会中招）。
    现在只认：手机号 / 邮箱 / 身份证 / 本人学号（整串出现）。
    """
    if contains_sensitive_text(value):
        return True
    if _PHONE.search(value) or _EMAIL.search(value) or _ID_CARD.search(value):
        return True
    identifier = str(student_id or "").strip()
    return len(identifier) >= 4 and identifier in value


def sanitize_public_query(question: str, profile: dict[str, Any] | None = None) -> SanitizedQuery:
    if is_personal_query(question):
        raise QuerySafetyError("PERSONAL_QUERY", "个人数据问题禁止联网。")
    if _CREDENTIAL.search(question) or _PERSONAL_TABLE.search(question):
        raise QuerySafetyError("WEB_QUERY_UNSAFE", "问题包含不能发送到公网的敏感信息。")

    cleaned = question
    name = str((profile or {}).get("name") or "").strip()
    if len(name) >= 2:
        # Remove only an explicit self-introduction, keeping common subject
        # words (major/cohort or names used inside ordinary public sentences).
        self_intro = (r"(?:我是|我叫|我的(?:姓名|名字)(?:是|为)?|姓名\s*[:：])\s*"
                      r"(?P<context>[^，,。；;！？!?\n]{0,40}?)" + re.escape(name))
        cleaned, introduced = re.subn(self_intro, lambda match: match.group("context").strip().rstrip("的"), cleaned)
        if introduced and name in cleaned:
            raise QuerySafetyError("WEB_QUERY_UNSAFE", "问题仍包含本人姓名，无法安全用于公开搜索。")
        cleaned = re.sub(r"^" + re.escape(name) + r"(?=(?:想|要|希望|请|需要))", "", cleaned)
    # Major/cohort/name are common public words. Never erase them by substring;
    # only explicit identifiers should be removed from an otherwise public query.
    for key in ("student_id", "id", "phone", "email", "id_card"):
        text = str((profile or {}).get(key) or "").strip()
        if len(text) >= 4:
            cleaned = cleaned.replace(text, " ")
    cleaned = _STUDENT_ID.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or len(cleaned) < 2 or contains_sensitive_text(cleaned):
        raise QuerySafetyError("WEB_QUERY_UNSAFE", "问题无法在保留含义的同时完成脱敏。")
    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    length = len(cleaned)
    bucket = "short" if length <= 40 else ("medium" if length <= 120 else "long")
    return SanitizedQuery(text=cleaned, digest=digest, length_bucket=bucket)
