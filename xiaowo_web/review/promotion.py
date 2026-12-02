"""Preview and publish reviewed demo evidence into the production namespace."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from campus_kb.entities import teacher_name_key
from campus_kb.guards import AccessDenied, check_url
from xiaowo_web.evidence.privacy import contains_sensitive_text
from xiaowo_web.review.publisher import PublicationWorker
from xiaowo_web.review.store import ReviewStore, _digest
from xiaowo_web.settings import WebSettings
from xiaowo_web.worker.pre_review import PreReviewVerdict


_ACTOR = "system:promote-reviewed-demo"
_NOISE = re.compile(
    r"仅搜索摘要|未抓正文|合成演示|演示数据|仅供演示|仅用于比赛演示|访问被拒绝|请完成安全验证"
    r"|access denied|checking your browser|enable javascript|404\s*(?:not found|页面不存在)", re.I,
)


@contextmanager
def _readonly(path: Path, *, preview: bool = False):
    path = path.resolve(strict=True)
    # Read a checkpointed backup without creating SQLite's -wal/-shm files.
    wal = path.with_name(path.name + "-wal")
    suffix = "&immutable=1" if preview and not wal.exists() else ""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro" + suffix, uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        yield conn


def _campus_keys(db: Path, *, preview: bool):
    urls, titles, scholars = set(), set(), set()
    with _readonly(db, preview=preview) as conn:
        for row in conn.execute(
            "SELECT name_zh, faculty_url, source_url FROM scholars WHERE is_active=1 AND source_tier<=2"
        ):
            scholars.add(teacher_name_key(row["name_zh"]))
            urls.update(ReviewStore._url_key(url) for url in row[1:] if url)
        for row in conn.execute(
            "SELECT title, source_url FROM campus_notices WHERE is_active=1 AND source_tier<=2"
        ):
            titles.add(teacher_name_key(row["title"]))
            urls.add(ReviewStore._url_key(row["source_url"]))
    return urls, titles, scholars


def _source_reason(row, campus_keys):
    if row["category"] not in {"policy", "stable_general"} or row["title"].endswith(("公告", "通知", "公示")):
        return "time_sensitive_category"
    if row["content_type"] == "text/search-snippet" or _NOISE.search(row["title"]):
        return "snippet_or_low_quality"
    if row["pre_review"] is not None:
        try:
            detail = json.loads(row["pre_review"])
        except (ValueError, TypeError):
            return "pre_review_ineligible"
        if not isinstance(detail, dict):
            return "pre_review_ineligible"
        verdict = PreReviewVerdict(**{
            key: detail.get(key, "unknown") for key in ("stability", "sensitivity", "duplication", "relevance")
        })
        if not verdict.auto_approve_eligible(level=detail.get("level", ""), category=row["category"]):
            return "pre_review_ineligible"
    urls, titles, scholars = campus_keys
    title = teacher_name_key(row["title"])
    name = re.sub(r"(?:教授|副教授|研究员|老师|个人主页|教师简介)+$", "", title)
    if title in titles or name in scholars:
        return "covered_by_campus_kb"
    for url in (row["normalized_url"], row["final_url"]):
        try:
            if ReviewStore._url_key(url) in urls:
                return "covered_by_campus_kb"
            parts = urlsplit(url)
            host = parts.hostname or ""
            if host != "ustc.edu.cn" and not host.endswith(".ustc.edu.cn"):
                return "not_official_campus_source"
            if contains_sensitive_text(url):
                return "sensitive_source"
            check_url(url, {host})
        except (AccessDenied, ValueError):
            return "not_official_campus_source"
        if not parts.path.strip("/"):
            return "site_landing_page"
    return None


def _approved_chunks(conn, row, now):
    live = conn.execute(
        """SELECT content_text, content_hash, expires_at FROM review_chunks
           WHERE version_id=? AND approval_status='approved' AND expires_at>? ORDER BY position""",
        (row["version_id"], now),
    ).fetchall()
    if not live:
        return [], "no_unexpired_approved_chunks"
    raw = row["raw_text"]
    if raw is not None and _digest(raw) != row["snapshot_hash"]:
        return [], "source_hash_mismatch"
    if contains_sensitive_text(row["title"]) or (raw and contains_sensitive_text(raw)):
        return [], "sensitive_source"
    chunks = []
    prose_chars = 0
    for chunk in live:
        body = chunk["content_text"]
        if _digest(body) != chunk["content_hash"]:
            return [], "source_hash_mismatch"
        if _NOISE.search(body):
            return [], "snippet_or_low_quality"
        if contains_sensitive_text(body):
            return [], "sensitive_source"
        # Count standalone prose after removing navigation links, URLs and markup.
        prose = re.sub(r"\[[^\]]*\]\([^)]*\)|https?://\S+|<[^>]+>", "", body)
        length = len(re.findall(r"\w", prose))
        if length:
            prose_chars += length
            chunks.append((body.strip(), chunk["expires_at"]))
    # Assess length per item so a short condition or exception survives with its main text.
    return (chunks, None) if prose_chars >= 40 else ([], "short_or_navigation_only")


def _read_candidates(conn, campus_keys, item_ids, report):
    selected = []
    now = time.time()
    rows = conn.execute(
        """SELECT ri.item_id, ri.title, ri.category, ri.scope, ri.ttl_days, ri.current_version,
                  ws.normalized_url, ws.final_url, ws.snapshot_hash, ws.content_type, ws.fetched_at,
                  rv.version_id, rv.kind,
                  raw.content_text AS raw_text, (
                      SELECT a.detail_json FROM review_audit a WHERE a.namespace='demo'
                        AND a.object_type='review_item' AND a.object_id=ri.item_id AND a.action='pre_review'
                      ORDER BY a.created_at DESC, a.rowid DESC LIMIT 1
                  ) AS pre_review
           FROM review_items ri JOIN web_snapshots ws ON ws.snapshot_id=ri.snapshot_id
           LEFT JOIN review_versions rv ON rv.item_id=ri.item_id AND rv.version_number=ri.current_version
                                        AND rv.kind IN ('model','human')
           LEFT JOIN review_versions raw ON raw.item_id=ri.item_id AND raw.kind='raw'
                                      AND raw.version_number=1
           WHERE ri.namespace='demo' AND ri.status='active' AND ws.namespace='demo'
           ORDER BY ri.item_id"""
    )
    for row in rows:
        if item_ids and row["item_id"] not in item_ids:
            continue
        reason = _source_reason(row, campus_keys)
        if not reason:
            chunks, reason = _approved_chunks(conn, row, now)
        if reason:
            report["skipped"][reason] += 1
        else:
            selected.append((row, chunks))
    return selected


class _PromotionStore(ReviewStore):
    def select_and_stage(self, conn, candidates, report, *, commit):
        urls, hashes, existing = set(), set(), {}
        if conn is not None:
            for row in conn.execute(
                """SELECT ri.item_id, ri.status, ws.normalized_url, ws.final_url, ws.snapshot_hash
                   FROM web_snapshots ws LEFT JOIN review_items ri ON ws.snapshot_id=ri.snapshot_id
                   WHERE ws.namespace='production'"""
            ):
                existing[row["item_id"]] = row["status"]
                hashes.add(row["snapshot_hash"])
                urls.update(self._url_key(u) for u in (row["normalized_url"], row["final_url"]))
        pending = []
        for row, chunks in candidates:
            target = "promoted-" + _digest(row["item_id"])[:32]
            status = existing.get(target)
            keys = {self._url_key(row["normalized_url"]), self._url_key(row["final_url"])}
            if status in {"approved", "pending_publish", "publish_failed"}:
                pending.append(target)
                report["resume"].append(target)
            elif status or keys & urls or row["snapshot_hash"] in hashes:
                report["skipped"]["already_in_production"] += 1
            else:
                report["selected"].append({"item_id": row["item_id"], "title": row["title"],
                                           "url": row["normalized_url"], "chunks": len(chunks)})
                hashes.add(row["snapshot_hash"])
                urls.update(keys)
                if commit:
                    self._stage(conn, target, row, chunks)
                    pending.append(target)
        return pending

    def _stage(self, conn, target, row, chunks):
        now = time.time()
        snapshot_hash = row["snapshot_hash"]
        snapshot_id = "snap-" + _digest(f"production:{snapshot_hash}")[:24]
        raw = row["raw_text"]
        content_path = self._write_immutable_snapshot(snapshot_hash, raw) if raw is not None else None
        conn.execute(
            """INSERT INTO web_snapshots(snapshot_id,namespace,normalized_url,final_url,
                   snapshot_hash,content_path,content_type,fetched_at,created_at)
               VALUES (?,'production',?,?,?,?,?,?,?)""",
            (snapshot_id, row["normalized_url"], row["final_url"], snapshot_hash, content_path,
             row["content_type"], row["fetched_at"], now),
        )
        conn.execute(
            """INSERT INTO review_items(item_id,namespace,snapshot_id,title,scope,category,ttl_days,
                   status,current_version,created_at,updated_at)
               VALUES (?,'production',?,?,?,?,?,'in_review',1,?,?)""",
            (target, snapshot_id, row["title"], row["scope"], row["category"], row["ttl_days"], now, now),
        )
        if raw is not None:
            self._insert_version(conn, target, 1, "raw", raw, _ACTOR, now)
        texts = [text for text, _expiry in chunks]
        approved_text = "\n\n".join(texts)
        version = self._insert_version(conn, target, 1, row["kind"], approved_text, _ACTOR, now)
        self._insert_chunks(conn, target, version, texts)
        conn.executemany(
            """UPDATE review_chunks SET approved=1, approval_status='approved', approved_by=?,
                      approved_at=?, expires_at=? WHERE version_id=? AND position=?""",
            [(_ACTOR, now, expiry, version, i) for i, (_text, expiry) in enumerate(chunks)],
        )
        # Carry forward the source decision and deadline, then use normal approval and publication.
        self._finish_approval_locked(
            conn, "production", target, 1, approved_text, row["category"], row["ttl_days"],
            _ACTOR, f"promote:demo:{row['item_id']}:v{row['current_version']}", now,
        )

    def publish_pending(self, pending):
        for item in pending:
            if self.item_status("production", item) == "publish_failed":
                self.retry_publish("production", item, _ACTOR, "resume:" + item)
        worker = PublicationWorker(self, self.settings)
        with _readonly(self.db_path) as conn:
            placeholders = ",".join("?" for _ in pending)
            generations = conn.execute(
                f"""SELECT DISTINCT pj.generation_id, pj.created_at FROM publish_job_items pji
                    JOIN publish_jobs pj ON pj.job_id=pji.job_id
                    WHERE pji.item_id IN ({placeholders}) AND pj.namespace='production'
                      AND pj.status IN ('queued','leased','retry') ORDER BY pj.created_at, pj.generation_id""",
                pending,
            ).fetchall()
        for generation, _created_at in generations:
            outcome = worker.run_once(generation_id=generation)
            if outcome not in ("active", None):
                raise RuntimeError(f"production generation {generation}: {outcome}; rerun --commit to resume")
        if any(self.item_status("production", item) != "active" for item in pending):
            raise RuntimeError("production items still pending; check the publisher and rerun --commit")


def publish_production(source_db: Path, campus_db: Path, settings: WebSettings, *,
                       commit: bool = False, item_ids: tuple[str, ...] = ()) -> dict:
    report = {"mode": "commit" if commit else "dry-run", "selected": [], "resume": [],
              "skipped": Counter(), "generation_id": None}
    source_db = source_db.resolve(strict=True)
    campus_keys = _campus_keys(campus_db, preview=not commit)
    store = _PromotionStore(settings)
    if not commit:
        with _readonly(source_db, preview=True) as source:
            candidates = _read_candidates(source, campus_keys, item_ids, report)
        if store.db_path.is_file():
            with _readonly(store.db_path, preview=True) as conn:
                store.select_and_stage(conn, candidates, report, commit=False)
        else:
            store.select_and_stage(None, candidates, report, commit=False)
        return report
    if not store.db_path.is_file():
        store.initialize()
    with closing(store._connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if source_db.samefile(store.db_path):
            candidates = _read_candidates(conn, campus_keys, item_ids, report)
        else:
            with _readonly(source_db) as source:
                candidates = _read_candidates(source, campus_keys, item_ids, report)
        pending = store.select_and_stage(conn, candidates, report, commit=True)
    if pending:
        store.publish_pending(pending)
    if store.db_path.is_file():
        active = store.get_active_generation("production")
        if active is not None:
            from xiaowo_web.knowledge.approved import ApprovedKnowledgeRetriever

            generation = active["generation_id"]
            if not ApprovedKnowledgeRetriever(store, settings).validate_generation("production", generation):
                raise RuntimeError(f"active production index {generation} failed integrity validation")
            report["generation_id"] = generation
    return report
