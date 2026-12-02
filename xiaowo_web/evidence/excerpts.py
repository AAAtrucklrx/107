"""Bounded display text from already-authorized public retrieval, never tool payloads."""
from __future__ import annotations

import html
import math
import re
from bisect import bisect_right
from collections import Counter


_PERSONAL_NUMBER = re.compile(r"(?<!\d)(?:1[3-9]\d{9}|\d{17}[\dXx])(?!\d)")
_SECRET_VALUE = re.compile(
    r"(?<![A-Za-z0-9_])(?:password|passwd|pwd|api[_-]?key|secret|"
    r"(?:access[_-]?|refresh[_-]?)?token|authorization|cookie|session)"
    r"[\"']?\s*[:=]\s*[\"']?\S+|(?:密码|口令|密钥)\s*(?:是|为|[:：=])\s*\S+",
    re.IGNORECASE,
)
_LINK_LINE = re.compile(r"(?:[-*+]\s+)?\[[^\]\r\n]+\]\(\S+\)")
_MENU_LABEL = re.compile(r"(?:[-*+]\s+)?[\w /·&-]{1,22}")
_NAV_ANCHOR = re.compile(
    r"(?:网站)?首页|(?:网站|主)?导航|网站地图|学校概况|院系设置|人才培养|科学研究|"
    r"机构设置|新闻动态|校园生活|信息公开|交流合作|招生就业|联系我们|关于我们|"
    r"home|menu|about(?: us)?|contact(?: us)?",
    re.I,
)
_SEPARATOR = "\n…\n"
_TABLE_RULE = re.compile(r"[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(?:\|[ \t]*:?-{2,}:?[ \t]*)+\|?[ \t]*\r?(?:\n|$)")
_COLUMN = re.compile(
    r"序号|项目编号|项目名称|指导教师|项目负责人|主持人|申请人|受理单位|项目类别|状态|"
    r"开放时间|供应时间|窗口名称|校区|姓名|学院|类别|总面积|生均面积|\b(?:project (?:number|title)|advisor|supervisor|name|status|role)\b",
    re.I,
)
_TABLE_TAG = re.compile(r"<\s*/?\s*(?:table|thead|tbody|tfoot|tr|td|th)\b", re.I)
_ELLIPSIS = re.compile(r"\.{3,}|[…⋯]+")
_HTML_GAP = re.compile(
    r"(?:</(?:td|th|tr)\s*>|<br\s*/?>)\s*…\s*(?:<|$)|"
    r"…\s*<(?:td|th|tr|/tr)\b", re.I,
)
_MARKDOWN_GAP = re.compile(r"(?:^|\|)\s*…\s*(?:\||$)")
_WEB_EXCERPT_RANK = {"web_page": 0, "search_snippet": 1, "link_only": 2}


def web_excerpt_rank(source: dict) -> int:
    return _WEB_EXCERPT_RANK.get(source.get("excerpt_kind"), 3)


def elided_table_snippet(value: str) -> bool:
    """Search highlights can splice a column label onto an unrelated person's cell."""
    text, gaps = _ELLIPSIS.subn("…", html.unescape(value))
    if not gaps:
        return False
    if _TABLE_TAG.search(text):
        # An ellipsis inside the text of a complete cell is ordinary content.
        return bool(_HTML_GAP.search(text))
    lines = text.splitlines()
    rows = [line.strip() for line in lines if "|" in line]
    if not rows or (len(rows) == 1 and rows[0].count("|") < 2):
        return False
    if any(line.strip() == "…" for line in lines):
        return True
    if not any(_MARKDOWN_GAP.search(row) for row in rows):
        return False
    # A literal "..." in a well-formed Markdown cell does not move the other
    # columns. Without a separator and consistent widths we cannot align them.
    widths = {len(re.split(r"(?<!\\)\|", row.strip("|"))) for row in rows}
    return not (len(widths) == 1 and any(_TABLE_RULE.fullmatch(row) for row in rows))


def public_document_title(title: str, basename: str, host: str) -> str:
    """Some search providers put a clipped table in the title field as well."""
    title = html.unescape(title).strip()
    if _TABLE_TAG.search(title) or title.startswith("|") or elided_table_snippet(title):
        from xiaowo_web.evidence.privacy import contains_personal_identity

        title = basename.strip() or host
        if contains_personal_identity(title) or re.search(r"[<>\r\n]", title):
            title = host
    return public_excerpt(title, max_chars=120).get("excerpt", host)


def _without_navigation(text: str) -> str:
    # Skip a menu only when followed by article text. A short list can be content.
    cursor = menu_end = items = 0
    while cursor < len(text):
        newline = text.find("\n", cursor)
        end = len(text) if newline < 0 else newline + 1
        line = text[cursor:end].strip()
        cursor = end
        if not line:
            continue
        if _LINK_LINE.fullmatch(line) or _NAV_ANCHOR.fullmatch(line.lstrip("-*+ ")):
            items += 1
            menu_end = end
        elif _MENU_LABEL.fullmatch(line):
            # An unfamiliar short label between navigation items is common.
            # Preserve trailing unknown labels, which may be the article title.
            items += 1
        else:
            break
    if items >= 4 and menu_end and text[menu_end:].strip():
        return text[menu_end:].lstrip()
    return text


def _query_terms(query: str) -> list[str]:
    words = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+(?:[.\-_][a-z0-9]+)*", query[:512].lower())
    terms = list(words)
    # Names embedded in a Chinese sentence need overlapping phrases. Rare
    # phrases get more weight than general words that occur on every page.
    for size in (3, 2):
        for word in words:
            if not word.isascii():
                terms.extend(word[i:i+size] for i in range(len(word) - size + 1))
    return list(dict.fromkeys(terms))[:64]


def _table_headers(text: str) -> list[tuple[int, int]]:
    headers = []
    for line in re.finditer(r"[^\n]+", text):
        if line.end() - line.start() > 400:
            continue
        value = line[0].strip()
        rule = _TABLE_RULE.match(text, line.end() + 1) if "|" in value else None
        if rule:
            headers.append((line.start(), rule.end()))
        elif len(_COLUMN.findall(value)) >= 2 or _COLUMN.fullmatch(value):
            # Some PDF text layers put each column label on a separate line.
            if headers and line.start() - headers[-1][1] <= 2 and line.end() - headers[-1][0] <= 400:
                headers[-1] = (headers[-1][0], line.end())
            else:
                headers.append(line.span())
    return headers


def _matching_centers(text: str, query: str, block_size: int) -> list[int]:
    terms = _query_terms(query)
    if not terms:
        return []
    blocks = []
    frequency = Counter()
    start = 0
    # Split at line endings when possible, but also handle single huge paragraphs.
    while start < len(text):
        end = min(start + block_size, len(text))
        if end < len(text):
            cut = text.rfind("\n", start + block_size // 2, end)
            if cut >= 0:
                end = cut + 1
        block = text[start:end+24].lower()
        counts = {term: min(4, n) for term in terms if (n := block.count(term))}
        frequency.update(counts.keys())
        blocks.append((start, end, counts))
        start = end
    weights = {term: min(len(term), 12) * math.log1p(len(blocks) / n) for term, n in frequency.items()}
    scores = [(sum(weights[t] * (1 + .25 * (n - 1)) for t, n in counts.items()) /
               max(block_size / 2, end - start), (start + end) // 2)
              for start, end, counts in blocks if counts]
    centers = []
    for _, center in sorted(scores, key=lambda item: -item[0]):
        if all(abs(center - other) >= block_size * 2 for other in centers):
            centers.append(center)
            if len(centers) == 5:
                break
    return centers


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        elif end > start:
            merged.append((start, end))
    return merged


def _window_spans(text: str, query: str, limit: int) -> list[tuple[int, int]]:
    head = min(1200, max(1, limit // 5))
    spans = [(0, head)]
    centers = _matching_centers(text, query, min(500, max(12, limit // 20))) or [head]
    headers = _table_headers(text)
    header_starts = [start for start, _ in headers]

    def room() -> int:
        return limit - sum(e - s for s, e in spans) - (len(spans) - 1) * len(_SEPARATOR)

    nearby = [bisect_right(header_starts, center) - 1 for center in centers]
    for i in dict.fromkeys([0, *nearby]):
        if 0 <= i < len(headers):
            start, end = headers[i]
            if end - start + len(_SEPARATOR) <= room() // 2:
                spans = _merge_spans([*spans, (start, end)])

    # Allocate context around each distinct hit. Merging overlaps releases
    # space for other hits. Finally extend the strongest hit with unused space.
    for i, center in enumerate([*centers, centers[0]]):
        width = (room() - len(_SEPARATOR)) // max(1, len(centers) - i)
        if width <= 0:
            break
        left, right = next(((s, e) for s, e in spans if s <= center < e), (center, center))
        width += right - left
        left = max(0, min((left + right - width) // 2, len(text) - width))
        right = left + width
        # Trim a partially selected row at each edge without exceeding quota.
        cut_left = text.find("\n", left, min(left + 160, center))
        cut_right = text.rfind("\n", max(right - 160, center), right)
        if left and cut_left >= 0:
            left = cut_left + 1
        if right < len(text) and cut_right >= 0:
            right = cut_right
        spans = _merge_spans([*spans, (left, right)])
    return spans


def _safe_text(text: str) -> bool:
    # Lazy import avoids a chat/evidence import cycle.
    from xiaowo_web.evidence.privacy import contains_sensitive_text

    return bool(text.strip() and not (contains_sensitive_text(text) or _PERSONAL_NUMBER.search(text)
                                      or _SECRET_VALUE.search(text)))


def public_pdf_excerpt(pages: list[str], *, query: str | None, max_chars: int,
                       requested_page: int | None = None, printed_page: int | None = None) -> dict:
    text = "\n".join(pages)
    # Scan the original document before focusing, omitting pages, or adding
    # location markers. Joining at page edges catches split identifiers.
    if not _safe_text(text) or (len(pages) > 1 and not _safe_text("".join(pages))):
        return {}
    if requested_page is not None:
        if type(requested_page) is not int or not 1 <= requested_page <= min(80, len(pages)):
            return {}
        return _requested_pdf_page(pages, requested_page, printed_page, query or "", max_chars)
    if len(pages) == 1 or not query:
        return public_excerpt(text, query=query, max_chars=max_chars)
    if len(text) <= max_chars and not any(term in text.lower() for term in _query_terms(query)):
        return {"excerpt": text.strip(), "excerpt_truncated": False}
    return _located_pdf_excerpt(pages, query, max_chars)


def _requested_pdf_page(pages: list[str], number: int, printed_page: int | None, query: str, limit: int) -> dict:
    page = pages[number - 1]
    footer = f"，印刷页码 {printed_page}" if type(printed_page) is int and 1 <= printed_page <= 9999 else ""
    label = f"〔PDF 文件第 {number} 页{footer}〕\n"
    if not page.strip() or limit <= len(label):
        return {}
    # A table continued from the preceding page may repeat only its rows.
    header = ""
    if number > 1 and not _table_headers(page) and re.search(r"\||\S[ \t]{2,}\S", page):
        prior = pages[number - 2]
        headers = _table_headers(prior)
        if headers:
            start, end = headers[-1]
            header = f"〔前页表头，PDF 文件第 {number - 1} 页〕\n" + prior[start:end].strip()

    body_limit = limit - len(label)
    clipped = len(page) > body_limit
    if clipped:
        # Keep the nearest header alongside a long target when possible.
        if header and len(header) + len(_SEPARATOR) < body_limit // 4:
            body_limit -= len(header) + len(_SEPARATOR)
        body = _SEPARATOR.join(page[s:e] for s, e in _window_spans(page, query, body_limit))
    else:
        body = page
    excerpt = label + body
    if header and len(excerpt) + len(_SEPARATOR) + len(header) <= limit:
        excerpt += _SEPARATOR + header
    # No general cross-page supplements for an explicit single-page request.
    # A short heading identifies the document without importing other pages'
    # figures, printed footers, or table-of-contents page references.
    for index, front in enumerate(pages[:number - 1], 1):
        if not front:
            continue
        title_lines = []
        for line in front.splitlines():
            line = line.strip()
            if not line:
                continue
            if (len(line) > 90 or re.search(r"[|。！？：:;；]|\.{2,}|…|\d\.\d|[.!?]$|^\d+$", line)
                    or len(title_lines) == 2):
                break
            title_lines.append(line)
        if title_lines:
            intro = f"〔文档导语，PDF 文件第 {index} 页〕\n" + "\n".join(title_lines)
            if len(excerpt) + len(_SEPARATOR) + len(intro) <= limit:
                excerpt += _SEPARATOR + intro
        break
    omitted_other_pages = any(value for idx, value in enumerate(pages, 1) if idx != number)
    return {"excerpt": excerpt, "excerpt_truncated": clipped or omitted_other_pages}


def _located_pdf_excerpt(pages: list[str], query: str, max_chars: int) -> dict:
    text = "\n".join(pages)
    positions = []
    offset = 0
    for number, page in enumerate(pages, 1):
        if page:
            positions.append((number, offset, offset + len(page)))
        offset += len(page) + 1
    # Render locations from original offsets, including windows starting in the
    # middle of a long page. Printed footer numbers remain quoted source text.
    budget = max_chars
    while budget > 0:
        spans = [(0, len(text))] if len(text) <= budget else _window_spans(text, query, budget)
        windows = []
        for start, end in spans:
            pieces = []
            for number, left, right in positions:
                if left < end and right > start:
                    body = text[max(start, left):min(end, right)].strip()
                    if body:
                        pieces.append(f"〔PDF 文件第 {number} 页〕\n{body}")
            if pieces:
                windows.append("\n".join(pieces))
        excerpt = _SEPARATOR.join(windows)
        if len(excerpt) <= max_chars:
            return {"excerpt": excerpt, "excerpt_truncated": spans != [(0, len(text))]} if excerpt else {}
        # Count actual labels against the same cap as source text. Reselecting
        # windows avoids cutting the last target row to make room for metadata.
        budget -= max(128, len(excerpt) - max_chars)
    return {}


def public_excerpt(
    value: object, *, field: str = "excerpt", max_chars: int = 800, skip_nav_prefix: bool = False,
    query: str | None = None,
) -> dict:
    if not isinstance(value, str) or max_chars <= 0:
        return {}
    text = value.strip()
    # Scan the full material, including navigation, before selecting any excerpt.
    if not _safe_text(text):
        return {}
    if skip_nav_prefix:
        text = _without_navigation(text)
    truncated = len(text) > max_chars
    if truncated and query:
        excerpt = _SEPARATOR.join(text[start:end] for start, end in _window_spans(text, query, max_chars))
    else:
        excerpt = text[:max_chars]
    return {field: excerpt, f"{field}_truncated": truncated}
