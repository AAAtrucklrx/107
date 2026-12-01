import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urljoin
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

from campus_kb.guards import AccessDenied, CollectionError, PublicFetcher, check_url, redact, validate_rows
from campus_kb.reconciler import date_in
from campus_kb.store import SNAPSHOT_DIR, Notice, record_source_run, save_snapshot


ATTACHMENT = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|zip|rar|7z)(?:[?#]|$)", re.I)
DEADLINE = re.compile(r"(?:截止时间|报名截止|申报截止|截至)[^。；\n]{0,55}")
NEWS_LIST = (
    ".news-index .news-item, .news-index .news-list-right li, "
    ".index-main .news-all .news-list li, .index-main .news-all .news-detail"
)
RESEARCH_LIST = "#wp_news_w86 li, #wp_news_w89 .hot, #wp_news_w89 .list li, #wp_news_w84 li"
SHANGHAI = ZoneInfo("Asia/Shanghai")
LIBRARY_HOME = "https://lib.ustc.edu.cn/"


@dataclass
class SourceRun:
    name: str
    url: str
    status: str = "成功"
    notes: list[str] = field(default_factory=list)
    decisions: list = field(default_factory=list)
    fetched: int = 0
    failed: int = 0


def public_link(base, href, hosts):
    if not href or href.startswith("#"):
        return ""
    try:
        url = check_url(urljoin(base, href.strip()), hosts)
    except CollectionError:
        return ""
    return url if redact(unquote(url)) == unquote(url) else ""


def text(node):
    return node.get_text(" ", strip=True) if node else ""


def html_content(container, base, hosts):
    for element in container.select("script, style"):
        element.decompose()
    content = container.get_text("\n", strip=True)
    attachments = []
    for anchor in container.find_all("a", href=True):
        href = anchor["href"]
        if ATTACHMENT.search(href) or text(anchor).startswith("附件"):
            url = public_link(base, href, hosts)
            if url:
                attachments.append(url)
    return content, tuple(dict.fromkeys(attachments))


def deadline_in(content):
    for match in DEADLINE.finditer(content):
        if date := date_in(match[0]):
            return date
    return None


def rss_date(value):
    try:
        date = parsedate_to_datetime(value)
    except (ValueError, TypeError, OverflowError):
        return date_in(value)
    if date.tzinfo:
        date = date.astimezone(SHANGHAI)
    return date.date().isoformat()


def xml_root(content):
    if not content.strip():
        raise CollectionError("HTTP 200 但 RSS 正文为空")
    if b"<!DOCTYPE" in content.upper():
        raise CollectionError("RSS XML 含不支持的 DOCTYPE")
    try:
        return ET.fromstring(content)
    except (LookupError, ValueError, ET.ParseError) as first:
        encoding = re.match(rb'<\?xml[^>]*encoding=["\']([A-Za-z0-9_-]+)["\']', content)
        if encoding:
            try:
                return ET.fromstring(content.decode(encoding[1].decode("ascii")))
            except (LookupError, UnicodeError, ValueError, ET.ParseError):
                pass
        raise CollectionError("RSS XML 为空或格式无效") from first


def make_notice(source, url, title, **fields):
    return Notice(source["id"], url, source["default_tier"], title,
                  department=fields.pop("department", source["department"]),
                  category=source["category"], **fields)


def ready_rows(rows, votes, limit):
    validate_rows(votes)
    unique = {}
    for notice in rows:
        unique.setdefault((notice.source_url, notice.title), notice)
    if not unique:
        raise CollectionError("列表无可采集的白名单条目")
    return list(unique.values())[:limit]


def parse_rss(content, base, source, hosts, limit):
    candidates = xml_root(content).findall(".//{*}item")
    rows, votes = [], []
    for item in candidates[:limit]:
        title = BeautifulSoup(item.findtext("{*}title", ""), "html.parser").get_text(" ", strip=True)
        href = item.findtext("{*}link", "").strip()
        votes.append((title, href))
        url = public_link(base, href, hosts)
        if not title or not url:
            continue
        description = BeautifulSoup(item.findtext("{*}description", ""), "html.parser")
        summary, related = html_content(description, url, hosts)
        body = BeautifulSoup(item.findtext("{*}encoded", ""), "html.parser")
        content_text, attachments = html_content(body, url, hosts)
        enclosures = [
            link for enclosure in item.findall("{*}enclosure")
            if ATTACHMENT.search(enclosure.get("url", ""))
            and (link := public_link(url, enclosure.get("url"), hosts))
        ]
        rows.append(make_notice(
            source, url, title, summary=summary, content_text=content_text or summary,
            published_at=rss_date(item.findtext("{*}pubDate") or item.findtext("{*}date", "")),
            deadline_at=deadline_in(content_text or summary),
            attachments=tuple(dict.fromkeys(related + attachments + tuple(enclosures))),
        ))
    return ready_rows(rows, votes, limit)


def list_date(row, url):
    date = date_in(text(row))
    if date:
        return date
    path_date = re.search(r"/(20\d{2})/(\d{2})(\d{2})/", url)
    if path_date:
        return date_in("-".join(path_date.groups()))
    block = row.select_one(".date, .date-xwbl, .news-date, .time")
    parts = re.findall(r"\d+", text(block))
    if len(parts) == 3:
        if len(parts[0]) < 4:
            parts = parts[1:] + parts[:1]
        return date_in("-".join(parts))
    return None


def defense_rows(soup, url, source, limit):
    rows, votes = [], []
    for table in soup.find_all("table"):
        table_rows = table.find_all("tr")
        if not table_rows:
            continue
        columns = [text(cell) for cell in table_rows[0].find_all(["td", "th"])]
        required = ("论文题目", "学科专业", "答辩时间", "答辩地点", "院系")
        if not set(required).issubset(columns):
            continue
        for row in table_rows[1:limit + 1]:
            cells = row.find_all("td")
            if len(cells) != len(columns):
                votes.append(("", ""))
                continue
            title, major, scheduled, location, department = (text(cells[columns.index(key)]) for key in required)
            votes.append((title, url))
            if title:
                body = "\n".join(f"{label}：{value}" for label, value in (
                    ("学科专业", major), ("答辩时间", scheduled), ("答辩地点", location),
                ) if value)
                rows.append(make_notice(source, url, title, department=department or source["department"],
                                        summary=body.replace("\n", " · "), content_text=body))
        break
    return ready_rows(rows, votes, limit)


def parse_html(content, base, source, hosts, limit):
    soup = BeautifulSoup(content, "html.parser")
    if source["id"] == "defense":
        return defense_rows(soup, base, source, limit)
    rows, votes = [], []
    if source["id"] == "library":
        panels = soup.select("#section2 .new-item")
        panel = next((node for node in panels if "服务公告" in text(node.select_one(".new-item-tit"))),
                     panels[0] if panels else None)
        candidates = panel.select("ul li") if panel else []
    else:
        candidates = soup.select(NEWS_LIST if source["id"] == "news" else RESEARCH_LIST)
    for row in candidates:
        anchor = next((node for node in row.select("a") if node.get("title") or text(node)), None)
        if source["id"] == "library" and anchor:
            heading = anchor.select_one("p.ellipsis, .title")
            title = (anchor.get("title") or text(heading) or text(anchor)).strip()
        else:
            title = (anchor.get("title") or text(anchor)).strip() if anchor else ""
        href = anchor.get("href", "") if anchor else ""
        votes.append((title, href))
        url = public_link(base, href, hosts)
        if title and url:
            summary = text(row.select_one(".summary, .abstract, .info p, .intro"))
            rows.append(make_notice(source, url, title, summary=summary,
                                    content_text=summary, published_at=list_date(row, url)))
    return ready_rows(rows, votes, limit)


def detail_notice(response, notice, hosts):
    soup = BeautifulSoup(response.content, "html.parser")
    article = soup.select_one(
        ".v_news_content, .wp_articlecontent, .article-content, .wp_editor_art_p, .Article_Content, .entry-content"
    )
    if notice.source_id == "library":
        article = soup.select_one(".detail-content") or article
    if not article:
        raise CollectionError("详情正文 DOM 无匹配")
    title = text(soup.select_one(".article-title, .arti_title, h1, .articleTitle"))
    if not title and soup.title:
        title = re.sub(r"\s*[-|]\s*(?:中国科大新闻网|中科大科研部|中国科学技术大学)\s*$", "", text(soup.title))
    url = str(response.url)
    body, attachments = html_content(article, url, hosts)
    if not body and not attachments:
        raise CollectionError("详情正文为空")
    date_node = soup.select_one(".article-date, .arti_update, .article-time, .news-time, form .date, time[datetime]")
    if notice.source_id == "library" and not date_node:
        date_node = article.select_one("h2")
    date = (date_node.get("datetime") or text(date_node)) if date_node else ""
    return replace(notice, source_url=public_link(url, url, hosts) or notice.source_url,
                   title=title or notice.title, content_text=body, attachments=attachments,
                   deadline_at=deadline_in(body), published_at=date_in(date) or notice.published_at)


def failure_message(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.TimeoutException):
        return f"请求超时（{type(exc).__name__}）"
    if isinstance(exc, httpx.HTTPError):
        return f"HTTP 连接失败（{type(exc).__name__}）"
    return str(exc)


def collect_notices(connection, reconciler, limit=20, snapshots=SNAPSHOT_DIR, on_source=None, source_id=None):
    sources = connection.execute(
        "SELECT * FROM source_registry WHERE protocol IN ('RSS', 'HTML') "
        "AND category NOT IN ('师资', '院系', '实验室', '科研平台') AND (? IS NULL OR id=?) ORDER BY rowid",
        (source_id, source_id),
    ).fetchall()
    if not sources:
        return []
    hosts = {source["domain"] for source in sources} | {"ustc.edu.cn", "teach.ustc.edu.cn"}
    runs = []
    errors = (httpx.HTTPError, CollectionError)
    with httpx.Client(timeout=8, trust_env=False) as client:
        fetcher = PublicFetcher(client, hosts, interval=max(source["min_interval"] for source in sources))
        for source in sources:
            run = SourceRun(source["name"], source["source_url"])
            runs.append(run)
            try:
                protocol = source["protocol"]
                try:
                    response = fetcher.get(run.url)
                    if response.status_code != 200:
                        raise CollectionError(f"HTTP {response.status_code}")
                    parse = parse_rss if protocol == "RSS" else parse_html
                    notices = parse(response.content, str(response.url), source, hosts, limit)
                except errors as exc:
                    if source["id"] != "library":
                        raise
                    run.notes.append(f"RSS {failure_message(exc)}，降级为官网首页 HTML")
                    response = fetcher.get(LIBRARY_HOME)
                    if response.status_code != 200:
                        raise CollectionError(f"官网 HTML HTTP {response.status_code}")
                    protocol = "HTML"
                    notices = parse_html(response.content, str(response.url), source, hosts, limit)
                    run.notes.append(f"官网 HTML HTTP {response.status_code}，取得 {len(notices)} 条公告列表记录")
                run.fetched = len(notices)
                save_snapshot(connection, snapshots, source["id"], str(response.url), response.content,
                              "xml" if protocol == "RSS" else "html")
                if source["id"] in {"ustc-news", "ustc-notices"}:
                    run.notes.append("使用主站实际发布的完整 RSS 参数")
                detail_errors = {}
                for notice in notices:
                    if source["id"] in {"news", "research"} or (source["id"] == "library" and protocol == "HTML"):
                        try:
                            detail = fetcher.get(notice.source_url)
                            notice = detail_notice(detail, notice, hosts)
                            save_snapshot(connection, snapshots, source["id"], str(detail.url), detail.content, "html")
                        except errors as exc:
                            denied = isinstance(exc, AccessDenied) or (
                                isinstance(exc, httpx.HTTPStatusError)
                                and exc.response.status_code in (401, 403)
                            )
                            handling = "跳过条目" if denied else "保留列表字段"
                            reason = f"{failure_message(exc)}，{handling}"
                            detail_errors[reason] = detail_errors.get(reason, 0) + 1
                            run.failed += 1
                            if denied:
                                continue
                    action, reason = reconciler.apply(notice)
                    run.decisions.append((action, notice.cleaned(), reason))
                if detail_errors:
                    run.status = "部分成功" if run.decisions else "失败"
                    run.notes.extend(f"{number} 条详情：{reason}"
                                     for reason, number in detail_errors.items())
                if source["id"] == "defense":
                    run.notes.append("官方表格共用列表 URL，答辩时间保存在正文")
            except errors as exc:
                run.status = "失败"
                run.notes.append(f"{failure_message(exc)}，跳过信源")
            record_source_run(connection, source, run, fetcher)
            if on_source:
                on_source(run)
    return runs
