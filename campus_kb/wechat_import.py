"""Import public WeChat articles into the standalone campus knowledge base."""

import re
from html import unescape
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import yaml

from campus_kb.collectors import SourceRun
from campus_kb.guards import redact_policy
from campus_kb.reconciler import date_in
from campus_kb.store import Notice
from xiaowo_web.evidence.wechat import (
    _OFFICIAL_ACCOUNT_NAMES,
    WechatArticle,
    WechatBlocked,
    WechatClient,
    WechatUnavailable,
)


WECHAT_HOST = "mp.weixin.qq.com"
WECHAT_HOME = f"https://{WECHAT_HOST}"
SOURCE_ID = "wechat-life"
CATEGORY = "微信生活服务"
_METADATA = re.compile(
    r"^(?:>\s*)?(?:\*\*)?([\w ]+?)(?:\*\*)?\s*[:：](?:\*\*)?\s*(.+)$"
)
_FIELDS = {
    "title": ("title", "标题"),
    "account": ("account", "account_name", "公众号"),
    "author": ("author", "作者"),
    "url": ("source_url", "canonical_url", "original_url", "url", "link", "原文链接", "链接"),
    "date": ("published_at", "publish_time", "date", "发布时间", "发布日期"),
}
_METADATA_KEYS = {key for aliases in _FIELDS.values() for key in aliases}


def _article_url(value):
    """Keep article identifiers and drop share tracking and signed redirect URLs."""
    try:
        parsed = urlsplit(unescape(value))
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc.lower() != WECHAT_HOST:
        return None
    if re.fullmatch(r"/s/[A-Za-z0-9_-]+", parsed.path):
        return WECHAT_HOME + parsed.path
    if parsed.path != "/s":
        return None
    try:
        params = parse_qs(parsed.query, max_num_fields=40)
    except ValueError:
        return None
    identity = {}
    for key, pattern in (("__biz", r"[A-Za-z0-9+/=]+"), ("mid", r"\d+"),
                         ("idx", r"\d+"), ("sn", r"[0-9a-fA-F]{32}")):
        values = params.get(key, [])
        if len(values) != 1 or not re.fullmatch(pattern, values[0]):
            return None
        identity[key] = values[0]
    return urlunsplit(("https", WECHAT_HOST, "/s", urlencode(identity), ""))


def _metadata_value(fields, name):
    for key in _FIELDS[name]:
        if value := fields.get(key):
            return str(value).strip()
    return ""


def _read_export(path):
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    fields = {}
    if lines and lines[0] == "---":
        closing = lines.index("---", 1)
        fields = yaml.safe_load("\n".join(lines[1:closing])) or {}
        if not isinstance(fields, dict):
            raise ValueError("invalid article front matter")
        lines = lines[closing + 1:]

    title = ""
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        if line.startswith("# ") and not title:
            title = line[2:].strip()
            continue
        match = _METADATA.fullmatch(line.strip())
        if match and (key := match[1].casefold().replace(" ", "_")) in _METADATA_KEYS:
            fields.setdefault(key, match[2].strip())
            continue
        break
    else:
        index = len(lines)

    link = _metadata_value(fields, "url")
    if match := re.fullmatch(r"\[[^\]]*\]\((https://[^\s)]+)\)", link):
        link = match[1]
    return WechatArticle(
        title=_metadata_value(fields, "title") or title,
        author=_metadata_value(fields, "account") or _metadata_value(fields, "author"),
        url=link.strip("<>"),
        markdown="\n".join(lines[index:]).strip(),
        published_at=date_in(_metadata_value(fields, "date")),
    )


def _import_article(reconciler, run, article, allow_community):
    url = _article_url(article.url)
    author = unescape(article.author).strip()
    official = author in _OFFICIAL_ACCOUNT_NAMES
    title = redact_policy(unescape(article.title)).strip()
    body = redact_policy(unescape(article.markdown)).strip()
    if not url or not title or not author or not body or body == "(无正文)":
        run.failed += 1
        return
    if not official and not allow_community:
        return
    notice = Notice(
        source_id=SOURCE_ID, source_url=url, source_tier=2 if official else 3,
        title=title, department=redact_policy(author), category=CATEGORY,
        content_text=body, published_at=article.published_at,
    )
    action, reason = reconciler.apply(notice)
    run.decisions.append((action, notice, reason))


def _register_source(reconciler):
    with reconciler.connection:
        reconciler.connection.execute(
            """
            INSERT INTO source_registry
                (id, name, domain, source_url, category, department, protocol, default_tier, min_interval)
            VALUES (?, '微信生活服务', ?, ?, ?, '微信公众号', 'HTML', 3, 1.5)
            ON CONFLICT(id) DO NOTHING
            """,
            (SOURCE_ID, WECHAT_HOST, WECHAT_HOME, CATEGORY),
        )


async def import_urls(path, reconciler, *, allow_community=False, client=None):
    _register_source(reconciler)
    run = SourceRun("微信 URL 导入", WECHAT_HOME)
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    seen = set()
    fetcher = client if client is not None else WechatClient()
    try:
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            url = _article_url(line)
            if not url:
                run.failed += 1
                continue
            if url in seen:
                continue
            seen.add(url)
            try:
                article = await fetcher.fetch_article_url(url)
            except WechatBlocked:
                run.failed += 1
                run.status = "部分完成"
                run.notes.append("微信返回访问限制，已停止本次直抓")
                break
            except WechatUnavailable:
                run.failed += 1
                continue
            if article is None:
                run.failed += 1
                continue
            run.fetched += 1
            _import_article(reconciler, run, article, allow_community)
    finally:
        if client is None:
            await fetcher.close()
    return run


def import_directory(directory, reconciler, *, allow_community=False):
    _register_source(reconciler)
    run = SourceRun("微信 Markdown 导入", WECHAT_HOME)
    for path in sorted(directory.rglob("*.md")):
        try:
            article = _read_export(path)
        except (OSError, ValueError, yaml.YAMLError):
            run.failed += 1
            continue
        run.fetched += 1
        _import_article(reconciler, run, article, allow_community)
    return run
