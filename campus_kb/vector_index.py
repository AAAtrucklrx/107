"""Synchronize the standalone official-campus vector collection."""
import fcntl
import re
from dataclasses import dataclass
from pathlib import Path

import chromadb
from chromadb.config import Settings

from campus_kb.guards import redact_policy
from campus_kb.store import ROOT


PERSIST_DIR = ROOT / "knowledge/chroma_campus"
COLLECTION = "campus_official_chunks"
CHUNK_SIZE = 700
OVERLAP = 80
NOTICE_CATEGORIES = ("公告", "教务通知", "图书馆通知", "科研通知")


@dataclass(frozen=True)
class VectorRun:
    count: int
    written: int
    removed: int
    mode: str
    dimension: int
    model: str


def chunks(body):
    start = 0
    while start < len(body):
        end = min(start + CHUNK_SIZE, len(body))
        if end < len(body):
            min_end = start + 500
            boundary = max(body.rfind(marker, min_end, end) for marker in ("\n", "。", "；"))
            if boundary != -1:
                end = boundary + 1
        if chunk := body[start:end].strip():
            yield chunk
        if end == len(body):
            break
        start = end - OVERLAP


def desired_chunks(connection):
    policies = connection.execute(
        """
        SELECT p.*, COALESCE(o.canonical_name, s.department) AS department
        FROM policy_docs p JOIN source_registry s ON s.id=p.source_id
        LEFT JOIN org_units o ON o.id=p.issuing_unit_id
        WHERE p.is_active=1 ORDER BY p.id
        """
    )
    notices = connection.execute(
        """
        SELECT * FROM campus_notices WHERE is_active=1 AND (
            (source_tier=1 AND category IN (?, ?, ?, ?, '校园报修'))
            OR (source_id='wechat-life' AND source_tier IN (2, 3))
        ) ORDER BY id
        """, NOTICE_CATEGORIES,
    )
    desired = {}
    for kind, rows in (("policy", policies), ("notice", notices)):
        for row in rows:
            body = redact_policy((row["content_text"] or
                                  (row["summary"] if kind == "notice" else "")).strip())
            if not body or (kind == "notice" and row["source_id"] != "wechat-life"
                            and sum(ch.isalnum() for ch in body) < 30):
                continue
            title = redact_policy(row["title"])
            metadata = {
                "doc_type": kind, "source_tier": row["source_tier"], "published_at": row["published_at"] or "",
                "is_active": True, "source_url": row["source_url"], "doc_title": title,
                "department": row["department"], "content_hash": row["content_hash"],
            }
            for index, chunk in enumerate(chunks(re.sub(r"\n{3,}", "\n\n", body))):
                chunk_id = f"{kind}:{row['id']}:{row['content_hash']}:{index}"
                desired[chunk_id] = (f"{title}\n\n{chunk}", metadata)
    for row in connection.execute("""
        SELECT l.*, o.canonical_name AS department FROM research_labs l
        LEFT JOIN org_units o ON o.id=l.org_unit_id AND o.is_active=1
        WHERE l.is_active=1 ORDER BY l.id
    """):
        title = redact_policy(row["name"])
        fields = [("负责人", row["leader_name"], 40), ("院系", row["department"], 80),
                  ("研究方向", row["research_areas"], 400), ("简介", row["summary"], 220)]
        body = "\n".join([title, *(f"{label}：{redact_policy(value)[:size]}" for label, value, size in fields if value)])
        key = f"lab:{row['id']}:{row['content_hash']}:0"
        desired[key] = (body, {
            "doc_type": "lab", "source_tier": row["source_tier"], "published_at": "",
            "is_active": True, "source_url": row["lab_url"] or row["source_url"],
            "doc_title": title, "department": row["department"] or "", "content_hash": row["content_hash"],
        })
    return desired


def build_vectors(connection, path=PERSIST_DIR):
    from config import EMBEDDING_CONFIG
    from knowledge.vector_store import shared_embedder

    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    with (path / ".sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        embedder, mode = shared_embedder()
        model = EMBEDDING_CONFIG["api_model"] if mode == "api" else type(embedder).__name__
        desired = desired_chunks(connection)
        client = chromadb.PersistentClient(path=str(path), settings=Settings(anonymized_telemetry=False))
        exists = any(item.name == COLLECTION for item in client.list_collections())
        collection = client.get_collection(COLLECTION) if exists else None
        prior = (collection.metadata or {}) if exists else {}
        same_space = (prior.get("embedder_mode"), prior.get("embedding_model"),
                      prior.get("hnsw:space")) == (mode, model, "cosine")
        records = collection.get(include=["metadatas"]) if exists else {"ids": [], "metadatas": []}
        existing = dict(zip(records["ids"], records["metadatas"]))
        pending = {key: value for key, value in desired.items() if not same_space or key not in existing}
        # Encode first, so a provider failure cannot remove the previous index.
        vectors = embedder.encode([document for document, _ in pending.values()]) if pending else None
        dimension = int(vectors.shape[1]) if pending else int(prior.get("embedding_dimension", 0))
        if not pending and (not same_space or not dimension):
            dimension = int(embedder.encode(["校园知识库"]).shape[1])
        if same_space and pending and prior.get("embedding_dimension") not in (None, 0, dimension):
            same_space = False
            pending = desired
            vectors = embedder.encode([document for document, _ in pending.values()])
            dimension = int(vectors.shape[1])
        metadata = {"hnsw:space": "cosine", "embedder_mode": mode, "embedding_model": model,
                    "embedding_dimension": dimension}
        removed = set(existing) - set(desired)
        if exists and not same_space:
            client.delete_collection(COLLECTION)
            collection = None
            removed = set(existing)
        if collection is None:
            collection = client.create_collection(COLLECTION, metadata=metadata, embedding_function=None)
        limit = client.get_max_batch_size()
        pending_ids = list(pending)
        for offset in range(0, len(pending_ids), limit):
            ids = pending_ids[offset:offset + limit]
            collection.upsert(ids=ids, embeddings=vectors[offset:offset + limit],
                              documents=[pending[key][0] for key in ids],
                              metadatas=[pending[key][1] for key in ids])
        if same_space:
            updates = [key for key, (_, values) in desired.items()
                       if key in existing and values != existing[key]]
            for offset in range(0, len(updates), limit):
                ids = updates[offset:offset + limit]
                collection.update(ids=ids, metadatas=[desired[key][1] for key in ids])
            stale = sorted(removed)
            for offset in range(0, len(stale), limit):
                collection.delete(ids=stale[offset:offset + limit])
        return VectorRun(collection.count(), len(pending), len(removed), mode, dimension, model)
