"""Collect and ingest a bounded set of public policy PDFs."""
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pymupdf
from bs4 import BeautifulSoup

from campus_kb.collectors import SourceRun, failure_message, list_date, public_link, text
from campus_kb.guards import CollectionError, PublicFetcher
from campus_kb.reconciler import GUIDE, Policy, date_in, edition_year
from campus_kb.store import SNAPSHOT_DIR, record_source_run, save_snapshot


LISTINGS = {
    "teach-pdf": (
        ("/category/service/svc-student", ".article-list li:has(a)", r"本科(?:生)?学习指南", 3),
        ("/category/service/svc-teacher", ".article-list li:has(a)", r"教师教学工作手册", 1),
        ("/category/document/doc-research", ".article-list li:has(a)", r"本科教学质量报告", 1),
        ("/category/document", "li:has(a)", r"管理办法|实施细则", 5),
    ),
    "finance-pdf": (
        ("/22116/list2.psp", ".news_list li", r"学生活动经费", 1),
        ("/cwzd/list.htm", ".news_list li", r"纵向科研项目|学校部署项目", 2),
        ("/cwzd/list.htm", ".news_list li", r"科研项目|专项资金|经费管理|财务公开", 8),
    ),
    "gradschool-pdf": (
        ("/column/160", ".detail-list .r-box li", r"研究生培养方案总则", 2),
        ("/column/37", ".detail-list .r-box li", r"培养|管理办法|规定", 8),
        ("/column/36", ".white-p20 li", r"研究生手册", 1),
    ),
    "yz-pdf": (
        ("/column/179", ".line-box-new[onclick]", r"招生章程|招生简章|专业目录|考试大纲", 7),
        ("/column/176?num=1", ".line-box-new[onclick]", r"推免生(?:接收|推荐)办法", 4),
        ("/column/176?num=1", ".line-box-new[onclick]", r"招生.*(?:方案|分数线)|博士生专项计划招生简章", 7),
    ),
}
DOCUMENT_NUMBER = re.compile(r"(?:校[\u4e00-\u9fff]{1,5}字|教字|研字)\s*[〔\[（(]\s*(20\d{2})\s*[〕\]）)]\s*\d+\s*号")
EXPLICIT_EDITION = re.compile(r"(?<!\d)(20\d{2})\s*(?:年版|版|修订版)")
WEAK_ATTACHMENT = re.compile(r"^(?:点击|下载|附件|查看|原文|PDF|正文|链接)", re.I)
COMPACT_TITLE = re.compile(r"^(.+?)\.pdf$", re.I)


@dataclass(frozen=True)
class ParsedPdf:
    content: str
    needs_ocr: bool


@dataclass(frozen=True)
class PdfLink:
    url: str
    title: str
    published_at: str | None = None


def markdown_table(rows):
    if not rows or not rows[0]:
        return ""
    cells = [
        "| " + " | ".join(" ".join((cell or "").split()).replace("|", "&#124;") for cell in row) + " |"
        for row in rows
    ]
    return "\n".join([cells[0], "| " + " | ".join("---" for _ in rows[0]) + " |", *cells[1:]])


def parse_pdf(data):
    with pymupdf.open(stream=data, filetype="pdf") as document:
        if document.needs_pass or not document.page_count:
            raise CollectionError("PDF 加密或无页面")
        pages = [page.get_text(sort=True) for page in document]
        useful = sum(ch.isalnum() for page in pages for ch in page)
        if useful < 30 * document.page_count:
            return ParsedPdf("", True)
        blocks = []
        for page, body in zip(document, pages):
            if not body.strip():
                continue
            # PyMuPDF's line-based finder uses the drawings from this page.
            paths = page.get_drawings()
            tables = page.find_tables(paths=paths).tables if paths else []
            if not tables:
                blocks.append(body.strip())
                continue
            table_blocks = [(table.bbox, markdown_table(table.extract())) for table in tables]
            body_blocks = [
                (block[:4], block[4].strip()) for block in page.get_text("blocks", sort=True)
                if block[6] == 0 and not any(pymupdf.Rect(box).contains(pymupdf.Rect(block[:4]))
                                             for box, _ in table_blocks)
            ]
            blocks.extend(value for _, value in sorted(body_blocks + table_blocks,
                                                       key=lambda block: (block[0][1], block[0][0])) if value)
        return ParsedPdf("\n\n".join(blocks), False)


def pdf_url(base, href, hosts):
    url = public_link(base, href, hosts)
    if not url:
        return ""
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    for parameter in ("file", "redirectUrl"):
        if parameter in query:
            target = public_link(url, query[parameter][0], hosts)
            if target and urlsplit(target).path.lower().endswith(".pdf"):
                return target
    return url if parsed.path.lower().endswith(".pdf") else ""


def policy_links(response, selector, pattern, limit, hosts):
    base = str(response.url)
    links = []
    soup = BeautifulSoup(response.content, "html.parser")
    for row in soup.select(selector):
        node = row.select_one(".txt, a")
        if not node:
            continue
        title = node.get("title") or text(node)
        if not re.search(pattern, title):
            continue
        onclick = re.search(r"window\.open\(\s*['\"]([^'\"]+)", row.get("onclick", ""))
        href = onclick[1] if onclick else node.get("href", "")
        url = pdf_url(base, href, hosts) or public_link(base, href, hosts)
        if url and url not in {link.url for link in links}:
            links.append(PdfLink(url, title, list_date(row, url)))
        if len(links) == limit:
            break
    return links


def detail_links(response, listing, hosts):
    soup = BeautifulSoup(response.content, "html.parser")
    container = soup.select_one("article, .wp_articlecontent, .detail-content, .article-content")
    if not container:
        # WordPress attachment download pages may use a standalone download area.
        container = soup if "attachment_id" in str(response.url) else None
    if not container:
        return []
    links = {}
    for node in container.select("a[href], iframe[src], embed[src], [pdfsrc]"):
        href = node.get("pdfsrc") or node.get("href") or node.get("src")
        url = pdf_url(str(response.url), href, hosts)
        if not url and href and "attachment_id=" in href:
            url = public_link(str(response.url), href, hosts)
        if not url:
            continue
        label = node.get("title") or text(node)
        if match := COMPACT_TITLE.fullmatch(label):
            label = match[1]
        title = label if len(label) >= 8 and not WEAK_ATTACHMENT.match(label) else listing.title
        # The article provides the full policy title for guides and inline readers.
        if GUIDE.search(listing.title) or not label or WEAK_ATTACHMENT.match(label):
            title = listing.title
        links.setdefault(url, PdfLink(url, title, listing.published_at))
    return list(links.values())


def ingest_pdf(connection, reconciler, source_id, link, response, snapshots):
    if b"%PDF-" not in response.content[:1024]:
        raise CollectionError("响应未包含 PDF 文件头")
    url = str(response.url)
    snapshot = save_snapshot(connection, snapshots, source_id, url, response.content, "pdf", link.published_at)
    parsed = parse_pdf(response.content)
    source = connection.execute(
        "SELECT default_tier, department FROM source_registry WHERE id=?", (source_id,)
    ).fetchone()
    unit = connection.execute("SELECT id FROM org_units WHERE canonical_name=?",
                              (source["department"],)).fetchone()
    first_pages = parsed.content[:3500]
    document_number = DOCUMENT_NUMBER.search(re.sub(r"\s+", "", first_pages[:1500]))
    year = edition_year(link.title)
    if not year:
        cover = first_pages[:650]
        match = EXPLICIT_EDITION.search(cover) or EXPLICIT_EDITION.search(unquote(urlsplit(url).path))
        if match:
            year = int(match[1])
    signature = re.search(
        r"(?m)^\s*中国科学技术大学\s*\n\s*(20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)",
        first_pages,
    )
    # A policy signature dates the document even when a new web page republishes it.
    signed_at = date_in(re.sub(r"\s+", "", signature[1])) if signature else None
    publication = signed_at or link.published_at
    policy = Policy(
        source_id, url, link.title, parsed.content, source["default_tier"], publication,
        unit["id"] if unit else None,
        document_number[0] if document_number else None,
        str(year) if year else None, snapshot,
    )
    if parsed.needs_ocr:
        return "needs_ocr", policy, "平均每页有效文字少于 30 字，已归档 PDF"
    action, reason = reconciler.apply_policy(policy)
    return action, policy, reason


def collect_pdfs(connection, reconciler, limit=6, snapshots=SNAPSHOT_DIR, on_source=None):
    sources = connection.execute("SELECT * FROM source_registry WHERE protocol='PDF'").fetchall()
    hosts = {source["domain"] for source in sources} | {"teach.ustc.edu.cn"}
    runs = []
    errors = (httpx.HTTPError, CollectionError, pymupdf.FileDataError, ValueError, RuntimeError)
    with httpx.Client(timeout=15, trust_env=False) as client:
        fetcher = PublicFetcher(client, hosts)
        for source in sources:
            if source["id"] not in LISTINGS:
                continue
            run = SourceRun(source["name"], source["source_url"])
            runs.append(run)
            seen = set()
            listings = {}
            attempted = 0
            for path, selector, pattern, listing_limit in LISTINGS[source["id"]]:
                if attempted >= limit:
                    break
                listing_url = public_link(run.url, path, hosts)
                try:
                    if listing_url not in listings:
                        listings[listing_url] = fetcher.get(listing_url)
                    response = listings[listing_url]
                    links = policy_links(response, selector, pattern, listing_limit, hosts)
                    if not links:
                        run.notes.append(f"{path} 未找到符合主题的链接")
                except errors as exc:
                    run.failed += 1
                    run.notes.append(f"{path} 列表失败（{failure_message(exc)}）")
                    continue
                for link in links:
                    if attempted >= limit:
                        break
                    queue = [(link, 0)]
                    while queue and attempted < limit:
                        item, depth = queue.pop(0)
                        if item.url in seen:
                            continue
                        seen.add(item.url)
                        direct = bool(pdf_url(item.url, item.url, hosts))
                        attempted += direct
                        try:
                            response = fetcher.get(item.url)
                            if b"%PDF-" in response.content[:1024]:
                                attempted += not direct
                                final_url = str(response.url)
                                if final_url != item.url and final_url in seen:
                                    continue
                                seen.add(final_url)
                                run.fetched += 1
                                run.decisions.append(ingest_pdf(connection, reconciler, source["id"],
                                                                item, response, snapshots))
                            elif direct:
                                raise CollectionError("响应未包含 PDF 文件头")
                            elif depth < 2:
                                children = detail_links(response, item, hosts)
                                if not children:
                                    run.notes.append(f"{item.title} 未找到公开 PDF 附件")
                                queue.extend((child, depth + 1) for child in children)
                        except errors as exc:
                            run.failed += 1
                            run.notes.append(f"{item.title}（{failure_message(exc)}）")
            if not run.decisions:
                run.status = "失败"
            elif run.failed:
                run.status = "部分成功"
            record_source_run(connection, source, run, fetcher)
            if on_source:
                on_source(run)
    return runs
