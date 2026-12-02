"""Bounded public evidence for continuing a specific server-generated answer."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from urllib.parse import unquote

from xiaowo_web.chat.cache_policy import CAMPUS_SOURCE_TOOLS, tool_data_scope
from xiaowo_web.chat.privacy import is_personal_query


MAX_PUBLIC_CONTINUATION_CHARS = 64_000
_MAX_SOURCES = 8
_PRIVATE_TAGS = {"account", "private", "personal", "sensitive"}
_PUBLIC_TOOLS = {"search_web", "search_faq", *CAMPUS_SOURCE_TOOLS}
_IDENTITY_LABEL = re.compile(r"(?:我叫|我的姓名(?:是|叫)|(?:姓名|家庭住址|身份证号)\s*[:：])")
_CONTINUE = re.compile(r"^(?:请)?(?:继续|继续生成|继续写|接着写|往下写|续写)[。！？!?…]*$")


def is_continuation(question: str) -> bool:
    return ("请从刚才的回答截断处继续往下写" in question or
            bool(_CONTINUE.fullmatch(question.strip())))


def _private_card(card: dict) -> bool:
    tags = card.get("tags", [])
    merged = card.get("tools", [])
    if not isinstance(merged, list):
        return True
    tools = [tool for tool in [*merged, card.get("tool"), card.get("source_tool")] if tool]
    return (card.get("scope", "public") != "public" or card.get("visibility", "public") != "public"
            or any(card.get(flag) for flag in ("private", "is_private", "personal", "sensitive"))
            or not isinstance(tags, list) or any(str(tag).casefold() in _PRIVATE_TAGS for tag in tags)
            or any(tool_data_scope(str(tool), card) == "account" for tool in tools))


def private_answer(question: str, content: str, metadata: dict) -> bool:
    from xiaowo_web.evidence.privacy import contains_personal_identity

    return (metadata.get("continuation_private") is True
            or is_personal_query(question) or contains_personal_identity(question)
            or contains_personal_identity(content) or _IDENTITY_LABEL.search(content) is not None
            or _IDENTITY_LABEL.search(question) is not None
            or any(_private_card(card) for key in ("sources", "structured")
                   for card in metadata.get(key) or [] if isinstance(card, dict)))


def public_sources(sources: list[dict], *, validate_dns: bool) -> list[dict]:
    from xiaowo_web.evidence.excerpts import public_excerpt
    from xiaowo_web.evidence.privacy import contains_personal_identity
    from xiaowo_web.evidence.url_security import UrlGuard, UrlSafetyError

    guard = UrlGuard()
    cards = []
    seen = set()
    for source in sources:
        if len(cards) >= _MAX_SOURCES:
            break
        if not isinstance(source, dict) or _private_card(source):
            continue
        tool = source.get("tool")
        if tool and tool not in _PUBLIC_TOOLS:
            continue
        marker_number = source.get("citation")
        if type(marker_number) is not int or not 1 <= marker_number <= 10000 or marker_number in seen:
            continue
        url = source.get("display_url")
        title = source.get("title")
        excerpt = source.get("excerpt") or ""
        source_id = source.get("source_id")
        if not all(isinstance(value, str) and value for value in (url, title, source_id)):
            continue
        # Scan originals before clipping. Decode URLs for identifiers hidden in the path.
        fields = [unquote(url), title, excerpt, source_id, *source.get("tags", [])]
        fields.extend(source.get(name) for name in ("institution", "level", "validity", "published_at", "fetched_at"))
        if any(not isinstance(value, str) or contains_personal_identity(value) or _IDENTITY_LABEL.search(value)
               or not public_excerpt(value) for value in fields if value):
            continue
        try:
            parts = guard.normalize(url)
            if validate_dns:
                guard.validate(parts.geturl())
        except UrlSafetyError:
            continue
        kind = source.get("excerpt_kind")
        if kind not in {"local_chunk", "web_page", "search_snippet", "link_only"}:
            kind = "link_only"
            excerpt = ""
        prefix = "K" if kind == "local_chunk" or tool in {"search_faq", *CAMPUS_SOURCE_TOOLS} else "W"
        card = {
            "source_id": source_id[:160], "display_url": parts.geturl(), "domain": parts.hostname,
            "title": title[:200], "excerpt_kind": kind, "citation": marker_number,
            "citation_marker": f"【{prefix}{marker_number}】", "scope": "public",
            "tags": [tag[:64] for tag in source.get("tags", [])[:12] if isinstance(tag, str)],
            "level": str(source.get("level") or "unverified")[:64],
            "validity": str(source.get("validity") or "unverified")[:64],
            "institution": str(source.get("institution") or "")[:160],
            "published_at": source.get("published_at"), "fetched_at": source.get("fetched_at"),
            **public_excerpt(excerpt, max_chars=1000),
        }
        if source.get("excerpt_truncated"):
            card["excerpt_truncated"] = True
        if tool:
            card["tool"] = tool
        cards.append(card)
        seen.add(marker_number)
    return cards


def _signature(key: bytes, session_key: str, payload: str) -> str:
    message = f"public-chat-continuation-v1\0{session_key}\0{payload}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def sign_public_continuation(key: bytes, session_key: str, question: str, content: str, metadata: dict) -> str | None:
    from agents.qa.rewrite import bounded_history_content
    from xiaowo_web.evidence.excerpts import public_excerpt

    if (not (metadata.get("truncated") or metadata.get("sources")) or private_answer(question, content, metadata)
            or not public_excerpt(content) or not public_excerpt(question)):
        return None
    sources = public_sources(metadata.get("sources") or [], validate_dns=False)
    if not sources and not metadata.get("truncated"):
        return None
    payload = json.dumps({
        "question": question[:300], "content": bounded_history_content(content, 0, continuation=True),
        "sources": sources, "truncated": bool(metadata.get("truncated")),
    }, ensure_ascii=False, separators=(",", ":"))
    if len(payload) + 65 > MAX_PUBLIC_CONTINUATION_CHARS:
        return None
    return f"{_signature(key, session_key, payload)}.{payload}"


def open_public_continuation(key: bytes, session_key: str, token: str) -> list[dict]:
    signature, separator, payload = token.partition(".")
    if (not separator or not re.fullmatch("[0-9a-f]{64}", signature)
            or not hmac.compare_digest(_signature(key, session_key, payload), signature)):
        return []
    # Only server-issued payloads can reach the decoder. History admission still
    # revalidates every public URL against current DNS and scans every card again.
    value = json.loads(payload)
    return [{"role": "user", "content": value["question"]}, {
        "role": "assistant", "content": value["content"],
        "metadata": {"sources": value["sources"], "truncated": value["truncated"]},
    }]
