import re
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import asdict, dataclass, field, replace
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

from campus_kb.guards import AccessDenied, CollectionError, PublicFetcher, check_url, redact, redact_policy, validate_rows
from campus_kb.reconciler import date_in
from campus_kb.store import SNAPSHOT_DIR, Notice, record_source_run, save_snapshot, write_transaction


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


@dataclass(frozen=True)
class SchoolDirectory:
    unit: str
    host: str
    paths: tuple[str, ...]
    # One selector per person. Empty means an HTML table with a 姓名 column.
    names: str = ""
    research: str = ""
    title_from_page: bool = False
    lab_catalog: str = ""


SCHOOL_DIRECTORIES = (
    SchoolDirectory("计算机科学与技术学院", "cs.ustc.edu.cn",
                    ("/trfyjy/list.htm", "/js_23235/list.htm", "/trjs/list.htm",
                     "/tryjy_23237/list.htm", "/fjs_23239/list.htm", "/zj/list.htm", "/ys_23622/list.htm"),
                    ".news_list .news_title a[href]", ".news_email", title_from_page=True,
                    lab_catalog="/ysys_22640/list.htm"),
    SchoolDirectory("物理学院", "physics.ustc.edu.cn",
                    ("/2022/1208/c32968a584668/page.htm",), ".sz-cont td font a[href]"),
    SchoolDirectory("化学与材料科学学院", "chem.ustc.edu.cn", ("/2476/list.htm",)),
    SchoolDirectory("数学科学学院", "math.ustc.edu.cn", ("/szdw/list.htm",)),
    SchoolDirectory("信息科学技术学院", "eeis.ustc.edu.cn", ("/2648/list.htm", "/2615/list.htm"),
                    ".card-title a[href]", ".card-text"),
    SchoolDirectory("网络空间安全学院", "cybersec.ustc.edu.cn", ("/zg/list.htm", "/fg_25039/list.htm"),
                    ".teacher dd.fl a[href]"),
)
LINKED_LAB_HOSTS = frozenset({"ubiot.ustc.edu.cn", "linke.ustc.edu.cn", "adsl.ustc.edu.cn", "kdelab.ustc.edu.cn"})
COLLECTION_ERRORS = (CollectionError, httpx.HTTPError)


def _public_page(fetcher, url, hosts):
    """Retry a transient failure once, through the same robots-aware rate limiter."""
    for attempt in range(2):
        try:
            response = fetcher.get(url)
            break
        except httpx.TransportError:
            if attempt:
                raise
        except httpx.HTTPStatusError as exc:
            if attempt or (exc.response.status_code < 500 and exc.response.status_code != 429):
                raise
    base = _school_link(url, str(response.url), hosts)
    if not base:
        raise CollectionError("重定向未到预期的公开站点")
    soup = BeautifulSoup(response.content, "html.parser")
    for node in soup.select("script, style, [hidden]"):
        node.decompose()
    return base, soup


def _school_link(base, href, hosts):
    try:
        url = public_link(base, href, hosts)
    except ValueError:  # urllib rejects malformed IPv6 brackets before the domain check.
        return ""
    return url if redact_policy(unquote(url)) == unquote(url) else ""


def _table_people(soup):
    from campus_kb.entities import ACADEMIC_TITLE

    for table in soup.select(".wp_articlecontent table"):
        columns, rank = {}, None
        for row in table.select("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            labels = [re.sub(r"\s+", "", text(cell)) for cell in cells]
            if len(cells) == 1 and ACADEMIC_TITLE.fullmatch(labels[0]):
                rank = labels[0]
            if "姓名" in labels:
                columns = {label: index for index, label in enumerate(labels)}
                continue
            if not columns or len(cells) < 2 or len(cells) <= columns["姓名"]:
                continue
            name_cell = cells[columns["姓名"]]
            values = {key: text(cells[index]) for key, index in columns.items() if index < len(cells)}
            yield (text(name_cell), name_cell.select_one("a[href]"), values.get("职称") or rank,
                   values.get("研究方向") or values.get("专业"),
                   values.get("电子邮箱") or values.get("电子信箱") or "")


def school_people(soup, directory, base, unit_id):
    from campus_kb.entities import ACADEMIC_TITLE, EMAIL, FACULTY, Scholar, chinese_name, research_text

    if directory.names:
        title = text(soup.title) if directory.title_from_page else ""
        title = title if ACADEMIC_TITLE.fullmatch(title) else None
        rows = []
        for anchor in soup.select(directory.names):
            card = anchor.find_parent(class_=["card-body", "news_box"])
            areas = "、".join(text(node) for node in card.select(directory.research)) if card and directory.research else ""
            rows.append((text(anchor), anchor, title, areas, text(card.select_one(".news_tel")) if card else ""))
    else:
        rows = _table_people(soup)
    people = []
    for label, anchor, title, areas, email in rows:
        name = chinese_name(label)
        if not name or name in {"姓名", "研究方向"}:
            continue
        profile = _school_link(base, anchor["href"], {directory.host, FACULTY}) if anchor else ""
        if profile.startswith(f"http://{FACULTY}/"):
            profile = "https://" + profile.removeprefix("http://")
        matched_email = EMAIL.search(email)
        prefix = matched_email[1].casefold() if matched_email else None
        people.append(Scholar(name, profile, org_unit_id=unit_id, title=redact_policy(title) if title else None,
                              research_areas=research_text(areas),
                              email_prefix=prefix if prefix and redact_policy(prefix) == prefix else None))
    if not people:
        raise CollectionError("师资列表未匹配公开姓名")
    return people


def _save_school_scholar(connection, candidate, source, evidence_url):
    from campus_kb.entities import save_scholar_version, teacher_name_key

    with write_transaction(connection):
        # A roster may link another homepage for the same person, or have no link at all.
        matches = connection.execute(
            """SELECT * FROM scholars WHERE is_active=1 AND
               (faculty_url=? OR (email_prefix IS NOT NULL AND lower(email_prefix)=?)
                OR (org_unit_id=? AND normalized_name(name_zh)=?))""",
            (candidate.faculty_url or None, candidate.email_prefix,
             candidate.org_unit_id, teacher_name_key(candidate.name_zh)),
        ).fetchall()
        if len(matches) > 1:
            return "SKIP_STALE", "姓名院系或主页锚点存在歧义"
        profile = asdict(candidate)
        previous = matches[0] if matches else None
        if previous:
            if (teacher_name_key(previous["name_zh"]) != teacher_name_key(candidate.name_zh)
                    or previous["email_prefix"] and candidate.email_prefix
                    and previous["email_prefix"].casefold() != candidate.email_prefix):
                return "SKIP_STALE", "档案姓名或邮箱锚点冲突"
            profile = {key: previous[key] or value for key, value in profile.items()}
            if all((previous[key] or None) == (value or None) for key, value in profile.items()):
                return "SKIP_STALE", "已有档案，未发现可补全字段"
        # The shared version writer also moves course and lab links. Directory-only
        # evidence has a source URL but no personal URL in the published record.
        personal_url = profile["faculty_url"] or None
        profile["faculty_url"] = personal_url or evidence_url
        new_id = save_scholar_version(connection, profile, previous)
        connection.execute("UPDATE scholars SET source_id=?, source_url=?, faculty_url=? WHERE id=?",
                           (source["id"], evidence_url, personal_url, new_id))
    return ("ENRICH", "学院官网补全档案") if previous else ("NEW", "学院官方师资目录")


def _register_html_source(connection, host, url, category, unit):
    source_id = f"{category}-{host}"
    with connection:
        connection.execute(
            """INSERT INTO source_registry
               (id, name, domain, source_url, category, department, protocol, default_tier, min_interval)
               VALUES (?, ?, ?, ?, ?, ?, 'HTML', 1, 1.2) ON CONFLICT DO NOTHING""",
            (source_id, f"{unit}·{category}", host, url, category, unit),
        )
    return connection.execute(
        "SELECT * FROM source_registry WHERE id=? OR source_url=? ORDER BY id=? DESC LIMIT 1",
        (source_id, url, source_id),
    ).fetchone()


def _discover_labs(page, base, hosts, found):
    for anchor in page.select("a[href]"):
        if url := _school_link(base, anchor["href"], hosts):
            host = urlsplit(url).hostname
            found.setdefault(host, f"https://{host}/")


def _school_detail(connection, detail, landed, scholar, unit):
    from campus_kb.entities import ACADEMIC_TITLE, parse_faculty, research_in_bio, teacher_name_key

    parsed = parse_faculty(connection, str(detail), landed, scholar.name_zh, unit)
    if teacher_name_key(parsed.name_zh) != teacher_name_key(scholar.name_zh):
        raise CollectionError("详情姓名与师资目录不符")
    body = detail.select_one(".wp_articlecontent, .blog-details .content, .v_news_content")
    title = parsed.title or scholar.title
    research = parsed.research_areas
    if body:
        for line in body.select("p"):
            value = text(line)
            research = research or research_in_bio(value)
            if not title and teacher_name_key(value).startswith(scholar.name_zh):
                # Only a rank stated in the subject's opening biographical sentence.
                clauses = re.split(r"[，,]", value.split("。")[0])
                title = next((c.strip() for c in clauses if ACADEMIC_TITLE.fullmatch(c.strip())), None)
    return replace(scholar, faculty_url=landed, title=redact_policy(title) if title else None,
                   research_areas=research or scholar.research_areas,
                   email_prefix=scholar.email_prefix or parsed.email_prefix)


def _catalog_labs(directory, fetcher, lab_hosts, found, run, limit):
    hosts = {directory.host}
    url = f"https://{directory.host}{directory.lab_catalog}"
    try:
        base, page = _public_page(fetcher, url, hosts)
        anchors = page.select(".col_news_con .news_title a[href]")
        validate_rows([(text(a), a["href"]) for a in anchors])
        _discover_labs(page, base, lab_hosts, found)
    except COLLECTION_ERRORS as exc:
        run.failed += 1
        run.notes.append(f"warning {url}（{failure_message(exc)}）")
        return
    for anchor in anchors[:limit]:
        if link := _school_link(base, anchor["href"], hosts):
            try:
                # A directory entry can redirect directly to a whitelisted team site.
                landed, article = _public_page(fetcher, link, hosts | set(lab_hosts))
                if urlsplit(landed).hostname in lab_hosts:
                    host = urlsplit(landed).hostname
                    found.setdefault(host, f"https://{host}/")
                else:
                    _discover_labs(article, landed, lab_hosts, found)
            except COLLECTION_ERRORS as exc:
                run.failed += 1
                run.notes.append(f"warning {link}（{failure_message(exc)}）")


def _collect_school(connection, directory, fetcher, limit, lab_hosts, found, visited_profiles):
    from campus_kb.entities import FACULTY, org_unit_id

    pending = deque(f"https://{directory.host}{path}" for path in directory.paths)
    source = _register_html_source(connection, directory.host, pending[0], "师资", directory.unit)
    run = SourceRun(source["name"], source["source_url"])
    unit = org_unit_id(connection, directory.unit)
    visited_pages, seen = set(), set()
    while pending and len(seen) < limit:
        url = pending.popleft()
        if url in visited_pages:
            continue
        visited_pages.add(url)
        try:
            base, page = _public_page(fetcher, url, {directory.host})
            _discover_labs(page, base, lab_hosts, found)
            people = school_people(page, directory, base, unit)
            next_link = page.select_one("a.next[href]")
            if next_link and (link := _school_link(base, next_link["href"], {directory.host})):
                pending.append(link)
        except COLLECTION_ERRORS as exc:
            run.failed += 1
            run.notes.append(f"warning {url}（{failure_message(exc)}）")
            continue
        for scholar in people:
            identity = (scholar.name_zh, scholar.faculty_url)
            if identity in seen:
                continue
            seen.add(identity)
            evidence = base
            if scholar.faculty_url:
                visited_profiles.add(scholar.faculty_url)
                try:
                    landed, detail = _public_page(fetcher, scholar.faculty_url, {directory.host, FACULTY})
                    scholar = _school_detail(connection, detail, landed, scholar, directory.unit)
                    _discover_labs(detail, landed, lab_hosts, found)
                    evidence = landed
                except COLLECTION_ERRORS as exc:
                    run.failed += 1
                    run.notes.append(f"warning {scholar.name_zh} 详情（{failure_message(exc)}），保留目录字段")
            action, reason = _save_school_scholar(connection, scholar, source, evidence)
            run.decisions.append((action, replace(scholar, faculty_url=evidence), reason))
            run.fetched += 1
            if len(seen) >= limit:
                break
    if directory.lab_catalog:
        _catalog_labs(directory, fetcher, lab_hosts, found, run, limit)
    if run.failed:
        run.status = "部分成功" if run.fetched else "失败"
    record_source_run(connection, source, run, fetcher)
    return run


def _collect_linked_lab(connection, fetcher, host, url):
    from campus_kb.entities import (
        _lab_home, _lab_subpages, _save_lab, lab_body, labeled_leader, leader_name, research_text, unit_in_bio,
    )

    source = _register_html_source(connection, host, url, "实验室", host)
    run = SourceRun(source["name"], url)
    try:
        base, home = _public_page(fetcher, url, {host})
        label = re.compile(r"实验室|课题组|团队|研究组|laboratory|lab\b|research group", re.I)
        name = next((text(node) for node in (home.title, *home.select("h1, h2"))
                     if label.search(text(node)) and len(text(node)) <= 120), "")
        # Some English site titles are acronyms. Prefer the Chinese lab name displayed on the masthead.
        if name and not re.search(r"[\u3400-\u9fff]", name):
            name = next((text(node) for node in home.select("h1, h2")
                         if text(node).endswith(("实验室", "课题组", "团队", "研究组"))), name)
        if not name:
            raise CollectionError("关联站点首页未标注实验室或团队名称")
        candidate = _lab_home(connection, home, redact_policy(name), url, source["id"], None)
        # Some lab sites list their research areas directly in the navigation submenu.
        for anchor in home.select("li > a[href]"):
            if text(anchor) == "研究方向" and not candidate.research_areas:
                areas = [text(item) for item in anchor.parent.select(":scope > ul > li > a")]
                candidate = replace(candidate, research_areas=research_text("、".join(areas)))
        for field, link in _lab_subpages(home, base, host).items():
            if getattr(candidate, field):
                continue
            try:
                _, page = _public_page(fetcher, link, {host})
                body = page.select_one(".biotext, .sysjj, .wp_articlecontent, main article, .format_content")
                if not body:
                    continue
                if field == "leader_name":
                    leader = labeled_leader(text(body)) or leader_name(text(body.select_one("p, h2, h3")))
                    if leader:
                        candidate = replace(candidate, leader_name=leader,
                                            org_unit_id=candidate.org_unit_id or unit_in_bio(connection, [text(body)[:150]]))
                else:
                    candidate = replace(candidate, **{field: lab_body(body, field)})
            except COLLECTION_ERRORS as exc:
                run.failed += 1
                run.notes.append(f"warning {link}（{failure_message(exc)}）")
        action, reason = _save_lab(connection, candidate)
        run.fetched = 1
        run.decisions.append((action, candidate, reason))
    except COLLECTION_ERRORS as exc:
        run.failed += 1
        run.notes.append(f"warning {url}（{failure_message(exc)}）")
    if run.failed:
        run.status = "部分成功" if run.fetched else "失败"
    record_source_run(connection, source, run, fetcher)
    return run


def collect_school_faculty(connection, limit=60, *, directories=SCHOOL_DIRECTORIES,
                           lab_hosts=LINKED_LAB_HOSTS, scan_existing=False, on_source=None):
    from campus_kb.entities import FACULTY, seed_org_units, teacher_name_key

    seed_org_units(connection)
    connection.create_function("normalized_name", 1, teacher_name_key, deterministic=True)
    profile_hosts = {FACULTY, *(site.host for site in SCHOOL_DIRECTORIES), *(site.host for site in directories)}
    found, visited_profiles, runs = {}, set(), []

    def report(run):
        runs.append(run)
        if on_source:
            on_source(run)

    with httpx.Client(timeout=10, trust_env=False) as client:
        interval = connection.execute("SELECT max(min_interval) FROM source_registry").fetchone()[0]
        fetcher = PublicFetcher(client, profile_hosts | set(lab_hosts), interval=max(1.2, interval or 0))
        for site in directories:
            report(_collect_school(connection, site, fetcher, limit, lab_hosts, found, visited_profiles))
        if scan_existing:
            run = SourceRun("现行师资主页关联实验室", f"https://{FACULTY}/")
            for (url,) in connection.execute(
                """SELECT faculty_url FROM scholars WHERE is_active=1 AND faculty_url IS NOT NULL
                   UNION SELECT source_url FROM scholars WHERE is_active=1 ORDER BY 1"""
            ):
                if url in visited_profiles or not _school_link(url, url, profile_hosts):
                    continue
                try:
                    base, page = _public_page(fetcher, url, profile_hosts)
                    _discover_labs(page, base, lab_hosts, found)
                    run.fetched += 1
                except COLLECTION_ERRORS as exc:
                    run.failed += 1
                    run.notes.append(f"warning {url}（{failure_message(exc)}）")
                if run.fetched + run.failed >= limit:
                    break
            if run.failed:
                run.status = "部分成功" if run.fetched else "失败"
            report(run)
        for host, url in found.items():
            report(_collect_linked_lab(connection, fetcher, host, url))
    return runs
