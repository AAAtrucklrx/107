import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from campus_kb.guards import redact, redact_policy
from campus_kb.store import ENRICHABLE_FIELDS, ROOT, Notice, save_notice, sha256, utc_now, write_transaction


MARKDOWN_DIR = ROOT / "knowledge/data"
REPORT_PATH = ROOT / "data/campus_kb_diff_report.md"
ACTIONS = ("NEW", "UPGRADE", "ENRICH", "SKIP_STALE")
DATE = re.compile(r"(?<!\d)(20\d\d)[-./年](\d{1,2})[-./月](\d{1,2})(?!\d)")
EDITION = re.compile(r"(?<!\d)20\d{2}(?:\s*[-–—至]\s*20\d{2})?")
GUIDE = re.compile(r"本科(?:生)?学习指南")


def date_in(text):
    match = DATE.search(text)
    if match:
        try:
            return datetime(*map(int, match.groups())).date().isoformat()
        except ValueError:
            pass
    return None


def title_key(title):
    return "".join(ch for ch in unicodedata.normalize("NFKC", title).casefold() if ch.isalnum())


def body_hash(body):
    body = redact(unicodedata.normalize("NFKC", body))
    return sha256(re.sub(r"\s+", "", body).encode()) if body.strip() else None


def edition_year(value):
    match = EDITION.search(value or "")
    return int(re.findall(r"20\d{2}", match[0])[-1]) if match else None


def policy_topic(title):
    title = re.sub(EDITION.pattern + r"\s*(?:学年度|学年|年度|年)?\s*(?:修订版|版)?", "",
                   unicodedata.normalize("NFKC", title))
    title = re.sub(r"^关于印发[《「](.+?)[》」]的通知$", r"\1", title.strip())
    title = title.strip("《》「」“” ")
    title = re.sub(r"^(?:中国科学技术大学|中国科大)|(?:试行|修订|修订版|电子版)$", "", title)
    title = re.sub(r"[（(](?:试行|修订|修订版|电子版)?[）)]", "", title).strip()
    if GUIDE.fullmatch(title):
        return "本科学习指南"
    return title_key(title)


@dataclass(frozen=True)
class MarkdownAsset:
    title: str
    path: Path
    updated_at: str | None
    content_hash: str | None


@dataclass(frozen=True)
class Policy:
    source_id: str
    source_url: str
    title: str
    content_text: str
    source_tier: int = 1
    published_at: str | None = None
    issuing_unit_id: int | None = None
    document_number: str | None = None
    version_label: str | None = None
    snapshot_id: int | None = None


class Reconciler:
    def __init__(self, connection, directory=MARKDOWN_DIR):
        self.connection = connection
        self.markdown = defaultdict(list)
        self.source_links = defaultdict(list)
        self.policy_markdown = defaultdict(list)
        self.markdown_count = 0
        for path in sorted(directory.rglob("*.md")):
            text = path.read_text(encoding="utf-8-sig")
            title = re.search(r"^#\s+(.+)$", text, re.M)
            sections = re.split(r"^## +([^\n]+)\n", text, flags=re.M)
            fields = dict(zip(sections[1::2], sections[2::2]))
            asset = MarkdownAsset(
                title[1].strip() if title else path.stem,
                path, date_in(fields.get("最后更新", "")),
                body_hash(fields.get("正文", sections[0] if len(sections) > 1 else text)),
            )
            self.markdown[title_key(asset.title)].append(asset)
            keys = {}
            for label in (asset.title, re.split(r"[_＿]", path.stem, maxsplit=1)[0]):
                key = policy_topic(label)
                keys[key] = edition_year(label) or keys.get(key)
            if "本科学习指南" in keys or GUIDE.search(asset.title):
                versions = re.findall(r"(20\d{2})\s*本科(?:生)?学习指南|本科(?:生)?学习指南[（( ]+(20\d{2})", text)
                guide_year = max((int(left or right) for left, right in versions), default=None)
                keys["本科学习指南"] = guide_year or keys.get("本科学习指南")
            for key, edition in keys.items():
                self.policy_markdown[key].append((asset, edition))
            self.markdown_count += 1
            # Use a document's first article link as its public source reference.
            for url in re.findall(r'https?://[^\s<>()、，。；》]+', fields.get("相关链接", "")):
                key = self._article_key(url.rstrip(".,;]"))
                if key:
                    self.source_links[key].append(asset)
                    break

    @staticmethod
    def _article_key(url):
        try:
            parsed = urlsplit(url)
        except ValueError:
            return None
        if not parsed.path.strip("/") or not parsed.netloc:
            return None
        return (parsed.netloc.casefold(), parsed.path.rstrip("/"), parsed.query)

    def _markdown_matches(self, notice):
        assets = list(self.markdown.get(title_key(notice.title), ()))
        by_url = self.source_links.get(self._article_key(notice.source_url), ())
        if len(by_url) == 1 and by_url[0] not in assets:
            assets.extend(by_url)
        return assets

    def _compare(self, notice, previous):
        assets = self._markdown_matches(notice)
        dates = [(asset.updated_at, str(asset.path.relative_to(ROOT) if asset.path.is_relative_to(ROOT)
                                       else asset.path)) for asset in assets if asset.updated_at]
        if previous and previous["published_at"]:
            dates.append((previous["published_at"], "campus_kb.db"))
        latest_date, latest_source = max(dates, default=(None, None))
        if latest_date and notice.published_at and notice.published_at < latest_date:
            return "SKIP_STALE", f"日期早于 {latest_source} 的 {latest_date}", notice
        digest = body_hash(notice.content_text or notice.summary)
        if digest and any(asset.content_hash == digest for asset in assets):
            return "SKIP_STALE", "正文指纹与本地 Markdown 一致", notice
        if previous and previous["content_hash"] == notice.content_hash:
            return "SKIP_STALE", "通知 SHA-256 未变化", notice
        if not assets and not previous:
            return "NEW", "未匹配到本地条目", notice
        if latest_date and notice.published_at and notice.published_at > latest_date:
            return "UPGRADE", f"发布日期晚于本地 {latest_date}", notice
        if previous and notice.source_tier < previous["source_tier"]:
            if latest_date and not notice.published_at:
                return "SKIP_STALE", "已有版本有日期，来稿日期未知", notice
            return "UPGRADE", f"来源从 Tier {previous['source_tier']} 提升至 Tier {notice.source_tier}", notice
        if previous:
            old_fields = {field: previous[field] for field in ENRICHABLE_FIELDS if field != "attachments"}
            old_fields["attachments"] = tuple(json.loads(previous["attachments_json"]))
            core_conflicts = any(
                old_fields[field] and getattr(notice, field) and old_fields[field] != getattr(notice, field)
                for field in ("summary", "content_text", "deadline_at")
            )
            changes = {field: getattr(notice, field) for field, old in old_fields.items()
                       if not old and getattr(notice, field)}
            joined_attachments = tuple(dict.fromkeys(old_fields["attachments"] + notice.attachments))
            if joined_attachments != old_fields["attachments"]:
                changes["attachments"] = joined_attachments
            if changes and not core_conflicts:
                merged = replace(
                    notice, title=previous["title"], department=previous["department"] or notice.department,
                    category=previous["category"] or notice.category,
                    published_at=notice.published_at or previous["published_at"],
                    **(old_fields | changes),
                )
                # Keep the current source and authority when a weaker source only supplies missing fields.
                if notice.source_tier > previous["source_tier"]:
                    merged = replace(merged, source_id=previous["source_id"],
                                     source_url=previous["source_url"], source_tier=previous["source_tier"])
                return "ENRICH", "补全 " + "、".join(changes), merged
        return "SKIP_STALE", "已匹配本地条目，未发现更新日期、更高来源等级或可补全字段", notice

    def apply(self, candidate):
        notice = candidate.cleaned()
        key = title_key(notice.title)
        alternate_url = ("http://" if notice.source_url.startswith("https://") else "https://"
                         ) + notice.source_url.split("://", 1)[-1]
        with write_transaction(self.connection):
            previous = self.connection.execute(
                """
                SELECT * FROM campus_notices WHERE is_active=1 AND (
                    entity_key=? OR (? AND entity_key IN (
                        SELECT entity_key FROM campus_notices WHERE source_url IN (?, ?)
                    ))
                )
                ORDER BY entity_key=? DESC, id DESC LIMIT 1
                """,
                (key, bool(self._article_key(notice.source_url)), notice.source_url, alternate_url, key),
            ).fetchone()
            entity_key = previous["entity_key"] if previous else key
            action, reason, record = self._compare(notice, previous)
            if action != "SKIP_STALE":
                if self.connection.execute(
                    "SELECT id FROM campus_notices WHERE entity_key=? AND content_hash=?",
                    (entity_key, record.content_hash),
                ).fetchone():
                    return "SKIP_STALE", "SHA-256 已存在于版本链"
                save_notice(self.connection, record, entity_key, previous)
        return action, reason

    def stored_diff(self):
        rows = self.connection.execute(
            "SELECT * FROM campus_notices WHERE is_active=1 ORDER BY id"
        ).fetchall()
        decisions = []
        for row in rows:
            notice = Notice(**{field: row[field] for field in Notice.__dataclass_fields__
                               if field != "attachments"},
                            attachments=tuple(json.loads(row["attachments_json"])))
            action, reason, _ = self._compare(notice, None)
            decisions.append((action, notice, reason))
        return decisions

    def apply_policy(self, candidate):
        policy = replace(candidate, title=redact_policy(candidate.title).strip(),
                         content_text=redact_policy(candidate.content_text).strip())
        topic = policy_topic(policy.title)
        year = edition_year(policy.version_label) or edition_year(policy.title) or edition_year(policy.document_number)
        digest = body_hash(policy.content_text)
        if not topic or not digest:
            return "SKIP_STALE", "政策标题或正文为空"
        markdown = self.policy_markdown.get(topic, ())
        with write_transaction(self.connection):
            current = self.connection.execute("SELECT * FROM policy_docs WHERE is_active=1").fetchall()
            previous = [
                row for row in current
                if (row["source_url"] == policy.source_url
                    or (policy.document_number and row["document_number"] == policy.document_number)
                    or (policy_topic(row["title"]) == topic
                        and (not policy.issuing_unit_id or not row["issuing_unit_id"]
                             or policy.issuing_unit_id == row["issuing_unit_id"])))
            ]
            baselines = [
                (edition, asset.updated_at, asset.content_hash, str(asset.path.name))
                for asset, edition in markdown
            ] + [
                (edition_year(row["version_label"]) or edition_year(row["title"]) or
                 edition_year(row["document_number"]),
                 row["published_at"] or row["effective_at"], body_hash(row["content_text"] or ""),
                 "policy_docs")
                for row in previous
            ]
            newer = False
            for old_year, old_date, old_hash, origin in baselines:
                if year is not None and old_year is not None and year != old_year:
                    comparison = year - old_year
                    old_version = f"{old_year} 版"
                elif year and not old_year and old_date and year < edition_year(old_date):
                    comparison = -1
                    old_version = old_date
                elif old_year and not year and policy.published_at and edition_year(policy.published_at) < old_year:
                    comparison = -1
                    old_version = f"{old_year} 版"
                elif policy.published_at and old_date:
                    comparison = (policy.published_at > old_date) - (policy.published_at < old_date)
                    old_version = old_date
                elif (year or policy.published_at) and (old_year or old_date):
                    incoming_year = year or edition_year(policy.published_at)
                    baseline_year = old_year or edition_year(old_date)
                    comparison = incoming_year - baseline_year
                    old_version = f"{baseline_year} 年"
                else:
                    comparison = 0
                    old_version = old_date or old_year
                if comparison < 0:
                    return "SKIP_STALE", f"版本早于 {origin} 的 {old_version}"
                if digest == old_hash:
                    return "SKIP_STALE", f"正文指纹与 {origin} 一致"
                if (old_year or old_date) and not (year or policy.published_at):
                    return "SKIP_STALE", f"{origin} 已有可确认版本，来稿日期和版次未知"
                newer |= comparison > 0
            if baselines and not newer:
                stronger = previous and all(policy.source_tier < row["source_tier"] for row in previous)
                if markdown or not stronger:
                    return "SKIP_STALE", "已匹配政策主题，未发现更高版次或更新日期"
            cursor = self.connection.execute(
                """
                INSERT INTO policy_docs
                    (title, issuing_unit_id, document_number, version_label, file_url, content_text,
                     snapshot_id, source_id, source_url, source_tier, published_at, fetched_at, content_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (policy.title, policy.issuing_unit_id, policy.document_number, policy.version_label,
                 policy.source_url, policy.content_text, policy.snapshot_id, policy.source_id,
                 policy.source_url, policy.source_tier, policy.published_at, utc_now(), digest),
            )
            self.connection.executemany(
                "UPDATE policy_docs SET is_active=0, superseded_by=? WHERE id=?",
                [(cursor.lastrowid, row["id"]) for row in previous],
            )
        return ("UPGRADE", "新版本取代同主题基线") if baselines else ("NEW", "未匹配到本地政策")


def counts(decisions):
    tally = Counter(action for action, _, _ in decisions)
    return {action: tally[action] for action in ACTIONS}


def markdown_cell(value):
    return escape(redact(str(value))).replace("|", r"\|").replace("\n", " ")


def write_report(path, decisions, runs, markdown_count, mode, summary=(), phase=1):
    now = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S %Z")
    lines = [f"# 校园知识库 Phase {phase} 比对报告", "", f"时间 {now} · {mode} · "
             f"扫描本地 Markdown {markdown_count} 篇", ""]
    if runs:
        lines.extend([
            "| 信源 | 状态 | 抓取 | NEW | UPGRADE | ENRICH | SKIP_STALE | needs_ocr | 条目失败 | 异常及处理 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ])
        for run in runs:
            values = [f"[{run.name}]({run.url})", run.status, run.fetched,
                      *counts(run.decisions).values(), sum(label == "needs_ocr" for label, _, _ in run.decisions),
                      run.failed, "；".join(run.notes) or "—"]
            lines.append("| " + " | ".join(map(markdown_cell, values)) + " |")
        lines.append("")
    if summary:
        lines.extend(["## 产物摘要", "", *(f"- {markdown_cell(item)}" for item in summary), ""])
    lines.extend(["## 比对汇总", ""])
    totals = counts(decisions)
    if phase == 2:
        totals["needs_ocr"] = sum(label == "needs_ocr" for label, _, _ in decisions)
    for action, count in totals.items():
        lines.extend([f"### {action} · {count} 条", ""])
        examples = [(notice, reason) for label, notice, reason in decisions if label == action]
        for notice, reason in (examples if action == "needs_ocr" else examples[:5]):
            label = getattr(notice, "name_zh", notice.title)
            lines.append(f"- {markdown_cell(label)}（{markdown_cell(notice.published_at or '日期未公布')}）"
                         f" · {markdown_cell(reason)} · [原文](<{notice.source_url}>)")
        if not examples:
            lines.append("无。")
        lines.append("")
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as temporary:
        temporary.write("\n".join(lines))
        temp_path = Path(temporary.name)
    try:
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)
