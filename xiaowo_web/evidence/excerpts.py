"""Bounded display text from already-authorized public retrieval, never tool payloads."""
from __future__ import annotations

import re


_PERSONAL_NUMBER = re.compile(r"(?<!\d)(?:1[3-9]\d{9}|\d{17}[\dXx])(?!\d)")
_SECRET_VALUE = re.compile(
    r"(?<![A-Za-z0-9_])(?:password|passwd|pwd|api[_-]?key|secret|"
    r"(?:access[_-]?|refresh[_-]?)?token|authorization|cookie|session)"
    r"[\"']?\s*[:=]\s*[\"']?\S+|(?:密码|口令|密钥)\s*(?:是|为|[:：=])\s*\S+",
    re.IGNORECASE,
)


def public_excerpt(value: object, *, field: str = "excerpt") -> dict:
    if not isinstance(value, str):
        return {}
    # The evidence package also imports chat privacy; delay this dependency so
    # importing evidence before the chat runner cannot create an import cycle.
    from xiaowo_web.evidence.privacy import contains_sensitive_text

    text = value.strip()
    # Check the entire value before truncating: do not publish partial account
    # records or credential-bearing documents just because a secret is later on.
    if not text or contains_sensitive_text(text) or _PERSONAL_NUMBER.search(text) or _SECRET_VALUE.search(text):
        return {}
    return {field: text[:800], f"{field}_truncated": len(text) > 800}
