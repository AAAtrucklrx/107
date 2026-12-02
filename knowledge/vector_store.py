"""
小蜗 — 向量存储管理模块
基于 ChromaDB 的 FAQ 知识库检索
支持: OpenAI兼容API Embedding / 本地 SentenceTransformer / 关键词fallback
检索: 向量 + BM25 混合检索（RRF 融合）
"""

import math
import os
import re
import threading
from collections import OrderedDict
from time import monotonic
from typing import Any, NamedTuple

import chromadb
from chromadb.config import Settings as ChromaSettings
from config import CHROMA_PERSIST_DIR, EMBEDDING_CONFIG, FAQ_TOP_K, FAQ_SIMILARITY_THRESHOLD, LLM_CONFIG
from utils.logger import get_logger

log = get_logger("xiaowo.vector")

# 不同 embedding 模式下的相似度阈值
# api 模式按 qwen3-embedding(4096维)实测校准：相关命中 0.45+，不相关 ≤0.38
THRESHOLD_MAP = {"api": 0.42, "local": 0.35, "fallback": 0.25}

RRF_K = 60
LEXICAL_RECOVERY_MIN_SIMILARITY = 0.28


def _faq_document_id(chunk_id: str) -> str:
    return re.sub(r"_chunk\d+$", "", chunk_id)


def _recovery_terms(query: str) -> set[str]:
    # Keep absent terms in the denominator so familiar campus words do not
    # certify an otherwise unrelated question.
    parts = re.split(
        r"中国科学技术大学|到?科大|请问|有?哪(?:些|几[个家])|有啥|在哪[里儿]?|哪[里儿]|"
        r"是?什么|有?多少个|怎么样?|怎样|如何|能不能|能不报|能去|"
        r"得带|携带证件|流程|看|咋|啥|啊|呀|吗|(?:的|那次)|[^\w]+",
        query.casefold(),
    )
    return {term for part in parts for term in _tokenize_cjk(part)
            if len(term) >= 2 and not term.isdecimal()}


def _lexical_recovery_ids(query, scored, vec_scores, bm25, bm25_ids):
    terms = _recovery_terms(query)
    if len(terms) < 2 or not scored or scored[0][1] <= 0:
        return []
    best = scored[0][1]
    leading_documents = {_faq_document_id(doc_id) for doc_id, score in scored[:4] if score >= .72 * best}
    coverage = {doc_id: set() for doc_id in leading_documents}
    direct = {}
    for chunk_id, frequencies in zip(bm25_ids, bm25.doc_freqs):
        document = _faq_document_id(chunk_id)
        if document in coverage:
            matches = terms.intersection(frequencies)
            coverage[document].update(matches)
            direct[chunk_id] = matches
    return [
        doc_id for doc_id, score in scored[:4]
        if score >= .40 * best and vec_scores.get(doc_id, 0) >= LEXICAL_RECOVERY_MIN_SIMILARITY
        and direct.get(doc_id) and len(coverage[_faq_document_id(doc_id)]) >= max(2, .56 * len(terms))
    ]

# P3-2：进程级嵌入器缓存（FAQVectorStore 非单例，避免多实例重复探测/加载模型）
_EMBEDDER_CACHE: dict = {}
_EMBEDDER_LOCK = threading.Lock()  # prewarm/首次检索并发加载互斥（避免双载 22s）


def shared_embedder() -> tuple[Any, str]:
    """共享 embedder（encode 接口）+ 检索模式；供语义缓存等复用，不建 Chroma collection。

    复用模块级 _EMBEDDER_CACHE 单例，与 FAQVectorStore 的检索使用同一向量空间。"""
    shim = FAQVectorStore.__new__(FAQVectorStore)  # 跳过 __init__（不建 collection）
    model = shim._init_embedding()
    return model, shim._embed_method


class _QueryEmbedding(NamedTuple):
    expires: float
    vector: list[float]
    model: Any
    encode: Any


_QUERY_CACHE_SIZE = 64
_QUERY_CACHE_TTL = 30
_QueryKey = tuple[int, str, int, str]
_QUERY_CACHE: OrderedDict[_QueryKey, _QueryEmbedding] = OrderedDict()
_QUERY_PENDING: set[_QueryKey] = set()
_QUERY_CONDITION = threading.Condition()


def encode_query_cached(query: str, *, embedder: tuple[Any, str] | None = None) -> list[float]:
    """Reuse a query vector briefly; callers receive their own list."""
    model, mode = shared_embedder() if embedder is None else embedder
    encode = model.encode
    # Bound methods are recreated on access. Keep the model and encoder alive
    # in the entry so their identities cannot be recycled under a cached key.
    implementation = getattr(encode, "__func__", encode)
    key = (id(model), mode, id(implementation), query)
    with _QUERY_CONDITION:
        _QUERY_CONDITION.wait_for(lambda: key not in _QUERY_PENDING)
        cached = _QUERY_CACHE.get(key)
        if cached is not None and cached.expires > monotonic():
            _QUERY_CACHE.move_to_end(key)
            return cached.vector.copy()
        _QUERY_PENDING.add(key)
    try:
        # Other queries can encode concurrently, including slow provider I/O.
        vector = _validated_vectors(encode([query]), 1)[0].tolist()
        with _QUERY_CONDITION:
            _QUERY_CACHE[key] = _QueryEmbedding(monotonic() + _QUERY_CACHE_TTL, vector, model, encode)
            _QUERY_CACHE.move_to_end(key)
            if len(_QUERY_CACHE) > _QUERY_CACHE_SIZE:
                _QUERY_CACHE.popitem(last=False)
        return vector.copy()
    finally:
        with _QUERY_CONDITION:
            _QUERY_PENDING.remove(key)
            _QUERY_CONDITION.notify_all()


_PREWARMED: set[str] = set()
_PREWARM_LOCK = threading.Lock()


def prewarm_embedder() -> None:
    """后台预热共享 embedder（服务启动时调用，不阻塞）：
    本地模型首次加载 ~20s，预热后首问 1s 生效；重复调用幂等。"""
    with _PREWARM_LOCK:
        if _EMBEDDER_CACHE.get("shared") is not None or "embedder" in _PREWARMED:
            return
        _PREWARMED.add("embedder")

    def _load() -> None:
        # 不加外层锁：_init_embedding 内部已持锁并做二次检查（防重入死锁+防双载）
        try:
            shared_embedder()
            log.info("embedder 已预热")
        except Exception as e:  # noqa: BLE001
            log.warning("embedder 预热失败: %s", type(e).__name__)
        finally:
            with _PREWARM_LOCK:
                _PREWARMED.discard("embedder")

    threading.Thread(target=_load, name="embedder-prewarm", daemon=True).start()


class FAQVectorStore:
    """FAQ 知识库向量存储"""

    def __init__(self, persist_dir: str = CHROMA_PERSIST_DIR):
        self.persist_dir = persist_dir
        os.makedirs(persist_dir, exist_ok=True)
        self.collection_name = "faq_knowledge"
        self._embedding_model = None
        self._embed_method = None
        self._bm25_index = None
        self._bm25_ids: list[str] = []

        try:
            self.client = chromadb.PersistentClient(
                path=persist_dir,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            self._init_collection()
        except Exception as e:
            log.error(f"ChromaDB 初始化失败，已保留原数据: {e}")
            raise RuntimeError(
                "ChromaDB 初始化失败，原索引未被删除。"
                "请先排查文件占用或权限；确认索引损坏后运行 "
                "rebuild_kb.py --yes 显式重建。"
            ) from e

    def _init_collection(self):
        existing = [c.name for c in self.client.list_collections()]
        if self.collection_name in existing:
            self.collection = self.client.get_collection(name=self.collection_name)
        else:
            self.collection = self.client.create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )

    @property
    def embedding_model(self):
        if self._embedding_model is None:
            self._embedding_model = self._init_embedding()
        return self._embedding_model

    def _init_embedding(self):
        # P3-2：嵌入器模块级缓存（FAQVectorStore 非单例，历史上每个实例都重新
        # 探测 API —— 断网时每次探测 ~21s 防火墙丢包超时，一问可撞多次）
        with _EMBEDDER_LOCK:
            cached = _EMBEDDER_CACHE.get("shared")
            if cached is not None:
                self._embed_method = cached[1]
                return cached[0]
            # Keep construction inside the lock: otherwise concurrent first
            # requests can each probe and publish a different shared embedder.
            return self._load_embedding()

    def _load_embedding(self):
        from utils.llm_client import llm_circuit_open

        def _cache(model, method):
            _EMBEDDER_CACHE["shared"] = (model, method)
            self._embed_method = method
            return model

        # 模式开关：XIAOWO_EMBEDDING_MODE = auto（默认，探针优先）| api 强制 | local 强制
        _mode = os.getenv("XIAOWO_EMBEDDING_MODE", "auto").strip().casefold()

        # 策略1: OpenAI 兼容 API（熔断窗内直接跳过探测）
        if _mode == "local":
            _use_api = False
        elif _mode == "api":
            _use_api = True
        else:
            _use_api = not llm_circuit_open() and self._probe_embedding_api()
        if _use_api:
            ef = _OpenAIEmbeddingBatch()
            log.info("Embedding: API 模式")
            return _cache(_APIEmbedder(ef), "api")

        # 策略2: 本地模型已下线（2026-10-25 全量切 API embedding）

        # 策略3: 关键词 fallback
        log.info("Embedding: 关键词 fallback 模式")
        return _cache(_KeywordEmbedder(), "fallback")

    @staticmethod
    def _probe_embedding_api(timeout: float = 5.0) -> bool:
        """API 可用性探测（短超时、不重试），替代直接 ef(["test"]) 的长撞墙。

        仅连接级失败（平台不可达）才开熔断窗；读超时等瞬时失败只降级本进程
        的 embedding 模式选择，不殃及后续 LLM 调用。
        """
        try:
            ef = _OpenAIEmbeddingBatch(timeout=timeout, max_retries=0)
            try:
                _APIEmbedder(ef).encode(["test"])
            finally:
                ef.client.close()
            return True
        except Exception as e:
            from utils.llm_client import mark_llm_down_if_unreachable
            mark_llm_down_if_unreachable(e)
            log.warning("Embedding API 不可用（%ss 探测失败）: %s", timeout, type(e).__name__)
            return False

    def _collection_dim(self) -> int | None:
        """现有集合的 embedding 维度（无数据返回 None）。"""
        try:
            got = self.collection.get(limit=1, include=["embeddings"])
            embs = got.get("embeddings")
            if embs is not None and len(embs) and embs[0] is not None:
                return len(embs[0])
        except Exception:
            pass
        return None

    def add_documents(self, documents: list[dict]):
        if not documents:
            return
        ids = []
        for d in documents:
            meta = d["metadata"] or {}
            if "chunk_index" in meta:
                ids.append(f"{d['id']}_chunk{meta['chunk_index']}")
            else:
                ids.append(d["id"])
        contents = [d["content"] for d in documents]
        metadatas = [d["metadata"] for d in documents]
        embeddings = self.embedding_model.encode(contents).tolist()
        # 维度冲突守卫：集合已存在且维度与当前 embedder 不一致时拒绝写入（避免混合维度集合）
        cdim = self._collection_dim()
        qdim = len(embeddings[0])
        if cdim is not None and cdim != qdim:
            raise RuntimeError(
                f"Embedding 维度冲突（集合 {cdim}D vs 当前 {qdim}D），"
                f"请运行 rebuild_kb.py --yes 全量重建后重试")
        self.collection.add(
            ids=ids, embeddings=embeddings,
            documents=contents, metadatas=metadatas,
        )
        self._invalidate_bm25()

    def _bm25_only_search(self, query: str, top_k: int, reason: str = "") -> dict:
        """向量检索不可用时的 BM25-only 降级检索（P3-2）。

        BM25 索引建立在集合存储文档上，与向量维度无关；结果带
        search_mode="bm25" 与 message 说明，调用方可据此标注降级来源。
        """
        try:
            bm25 = self._get_bm25_index()
            tokens = _tokenize_cjk(query)
            if bm25 is None or not tokens:
                return {"found": False, "results": [], "top_score": 0.0,
                        "mismatch": True, "message": reason or "向量检索不可用且无 BM25 索引"}
            scored = sorted(zip(self._bm25_ids, bm25.get_scores(tokens)), key=lambda kv: -kv[1])
            positive = [doc_id for doc_id, s in scored if s > 0]
            ranked = (positive or [doc_id for doc_id, _ in scored])[:top_k]
            if not ranked:
                return {"found": False, "results": [], "top_score": 0.0,
                        "mismatch": True, "message": reason}
            fetched = self.collection.get(ids=ranked)
            id_to_doc = dict(zip(fetched["ids"], fetched["documents"]))
            id_to_meta = dict(zip(fetched["ids"], fetched["metadatas"])) if fetched["metadatas"] else {}
            score_map = dict(scored)
            results = []
            for doc_id in ranked:
                meta = id_to_meta.get(doc_id) or {}
                results.append({
                    "id": doc_id,
                    "content": id_to_doc.get(doc_id, ""),
                    "score": round(float(score_map.get(doc_id, 0.0)), 4),
                    "source": meta.get("source", "未知来源"),
                    "category": meta.get("category", "其他"),
                    "subcategory": meta.get("subcategory", ""),
                    "is_official": meta.get("is_official", True),
                    "title": meta.get("title", ""),
                    "last_updated": meta.get("last_updated", ""),
                })
            return {"found": bool(positive), "results": results,
                    "top_score": results[0]["score"] if results else 0.0,
                    "search_mode": "bm25", "message": reason}
        except Exception as e:
            log.warning(f"BM25-only 降级检索失败: {e}")
            return {"found": False, "results": [], "top_score": 0.0, "mismatch": True}

    def search(self, query: str, top_k: int = FAQ_TOP_K) -> dict:
        if not query.strip() or self.collection.count() == 0:
            return {"found": False, "results": [], "top_score": 0.0}

        count = self.collection.count()
        # ① 召回池扩大(top_k*5): 多召回给 rerank 精排留空间, 提升 top 命中
        pool = min(max(top_k * 5, top_k + 5), count)

        # 1) 向量候选
        vector = encode_query_cached(query, embedder=(self.embedding_model, self._embed_method))
        qdim = len(vector)
        cdim = self._collection_dim()
        if cdim is not None and cdim != qdim:
            # 维度不匹配（如 API embedding 建的 4096D 集合遇本地 768D 降级）：
            # P3-2 起降级为 BM25-only 检索（索引建立在集合文档上，与向量维度无关），
            # 不再直接返回空结果——断网/维度不匹配时知识库仍可关键词检索
            log.warning(
                f"Embedding 维度不匹配（集合 {cdim}D vs 当前 {qdim}D），"
                f"降级为 BM25 关键词检索（如需恢复语义检索请运行 rebuild_kb.py --yes 重建）")
            return self._bm25_only_search(
                query, top_k, reason=f"向量检索不可用（维度不匹配 {cdim}D/{qdim}D），已降级为关键词检索")
        try:
            raw = self.collection.query(
                query_embeddings=[vector],
                n_results=pool,
            )
        except Exception as e:
            if "dimension" in str(e).lower():
                log.warning(
                    f"Embedding 维度不匹配（查询失败），降级为 BM25 关键词检索: {e}")
                return self._bm25_only_search(
                    query, top_k, reason="向量检索不可用（查询失败），已降级为关键词检索")
            raise
        vec_ids: list[str] = []
        vec_scores: dict[str, float] = {}
        if raw["ids"] and raw["ids"][0]:
            for i in range(len(raw["ids"][0])):
                doc_id = raw["ids"][0][i]
                vec_ids.append(doc_id)
                vec_scores[doc_id] = 1 - raw["distances"][0][i]

        # 2) BM25 候选
        bm_ranking: list[str] = []
        bm25, scored = None, []
        try:
            bm25 = self._get_bm25_index()
            query_tokens = _tokenize_cjk(query)
            if bm25 is not None and query_tokens:
                scored = list(zip(self._bm25_ids, bm25.get_scores(query_tokens)))
                scored.sort(key=lambda kv: -kv[1])
                # 过滤：保留正分块；负分块仅当池内正分块不足时兜底补入（负分多为命中
                # 高频虚词所致，如名单类块，绝对值无意义；直接剔除会让名单块永远检索不到）
                bm_ranking = [doc_id for doc_id, s in scored[:pool] if s > 0]
                if len(bm_ranking) < pool:
                    bm_ranking += [doc_id for doc_id, s in scored[:pool] if s <= 0][: pool - len(bm_ranking)]
        except Exception as e:
            log.warning(f"BM25 检索失败，仅用向量检索: {e}")

        # 3) RRF 融合（k=60），以融合排名决定最终顺序
        fused = _rrf_merge([vec_ids, bm_ranking], k=RRF_K)
        fused_ranked = [doc_id for doc_id, _ in
                        sorted(fused.items(), key=lambda kv: -kv[1])]
        ranked_ids = fused_ranked[:top_k]

        # 4) 可选 rerank 精排: 交叉编码器对 RRF 前 N 候选重排(模型缺失时静默回退)
        try:
            from knowledge.reranker import RERANK_POOL, rerank, rerank_available
            rerank_candidates = fused_ranked[:RERANK_POOL]
            if rerank_available() and len(rerank_candidates) > top_k:
                fetched_pre = self.collection.get(ids=rerank_candidates)
                doc_map = dict(zip(fetched_pre["ids"], fetched_pre["documents"]))
                doc_texts = [str(doc_map.get(doc_id, ""))[:300] for doc_id in rerank_candidates]
                top_idx = rerank(query, doc_texts, top_k)
                ranked_ids = [rerank_candidates[i] for i in top_idx]
                log.info(f"rerank 精排: {len(rerank_candidates)} 候选 → top{top_k}")
        except Exception as e:
            log.warning(f"rerank 精排跳过, 使用 RRF 顺序: {e}")

        threshold = THRESHOLD_MAP.get(self._embed_method, FAQ_SIMILARITY_THRESHOLD)
        top_score = max((vec_scores.get(doc_id, 0.0) for doc_id in ranked_ids), default=0.0)
        recovered = []
        if bm25 is not None and LEXICAL_RECOVERY_MIN_SIMILARITY <= top_score < threshold:
            recovered = _lexical_recovery_ids(query, scored, vec_scores, bm25, self._bm25_ids)[:top_k]
            if recovered:
                ranked_ids = recovered
                top_score = max(vec_scores[doc_id] for doc_id in recovered)

        results = []
        if ranked_ids:
            fetched = self.collection.get(ids=ranked_ids)
            id_to_doc = dict(zip(fetched["ids"], fetched["documents"]))
            id_to_meta = dict(zip(fetched["ids"], fetched["metadatas"])) if fetched["metadatas"] else {}
            for position, doc_id in enumerate(ranked_ids, 1):
                score = vec_scores.get(doc_id, 0.0)
                meta = id_to_meta.get(doc_id) or {}
                results.append({
                    "id": doc_id,
                    "content": id_to_doc.get(doc_id, ""),
                    "score": round(score, 4),
                    "source": meta.get("source", "未知来源"),
                    "category": meta.get("category", "其他"),
                    "subcategory": meta.get("subcategory", ""),
                    "is_official": meta.get("is_official", True),
                    "title": meta.get("title", ""),
                    "last_updated": meta.get("last_updated", ""),
                    **({"lexical_recovery_rank": position} if recovered else {}),
                })

        return {
            "found": top_score >= threshold or bool(recovered),
            "results": results,
            "top_score": round(top_score, 4),
        }

    def get_categories(self) -> list[str]:
        if self.collection.count() == 0:
            return []
        metas = self.collection.get()["metadatas"]
        categories = set()
        for m in metas:
            if m and "category" in m:
                categories.add(m["category"])
        return sorted(categories)

    def count(self) -> int:
        return self.collection.count()

    def clear(self):
        self.client.delete_collection(name=self.collection_name)
        self._init_collection()
        self._invalidate_bm25()

    # ── BM25 混合检索支持 ──────────────────────────────

    def _invalidate_bm25(self):
        self._bm25_index = None
        self._bm25_ids = []

    def _get_bm25_index(self):
        """构建/复用 BM25 索引（优先 rank_bm25，失败用内置实现）"""
        if self._bm25_index is None:
            data = self.collection.get()
            self._bm25_ids = data["ids"]
            corpus = [_tokenize_cjk(doc or "") for doc in data["documents"]]
            try:
                from rank_bm25 import BM25Okapi
                self._bm25_index = BM25Okapi(corpus)
            except ImportError:
                log.info("rank_bm25 不可用，使用内置 BM25")
                self._bm25_index = _BuiltinBM25(corpus)
        return self._bm25_index


def _rrf_merge(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
    """Reciprocal Rank Fusion：各检索器排名按 1/(k+rank) 累加融合"""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank + 1)
    return scores


def _tokenize_cjk(text: str) -> list[str]:
    """中文检索词切分：单字 + CJK bigram；非中文字母数字按词保留"""
    tokens = []
    prev = ""
    word = ""
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            if word:
                tokens.append(word.lower())
                word = ""
            if prev:
                tokens.append(prev + ch)
            prev = ch
            tokens.append(ch)
        else:
            prev = ""
            if ch.isalnum():
                word += ch
            else:
                if word:
                    tokens.append(word.lower())
                    word = ""
    if word:
        tokens.append(word.lower())
    return tokens


class _BuiltinBM25:
    """内置 BM25 兜底实现（接口兼容 rank_bm25.BM25Okapi）"""

    def __init__(self, corpus: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.corpus_size = len(corpus)
        self.avgdl = sum(len(doc) for doc in corpus) / self.corpus_size if corpus else 0.0
        self.doc_freqs = []
        self.doc_len = []
        df: dict[str, int] = {}
        for doc in corpus:
            freq = {}
            for term in doc:
                freq[term] = freq.get(term, 0) + 1
            for term in freq:
                df[term] = df.get(term, 0) + 1
            self.doc_freqs.append(freq)
            self.doc_len.append(len(doc))
        # +1 平滑保证 idf 恒正，避免负 idf 惩罚高频词
        self.idf = {term: math.log(1 + (self.corpus_size - n + 0.5) / (n + 0.5))
                    for term, n in df.items()}

    def get_scores(self, query: list[str]) -> list[float]:
        scores = []
        for i in range(self.corpus_size):
            score = 0.0
            doc_freq = self.doc_freqs[i]
            doc_len = self.doc_len[i]
            for term in query:
                if term not in self.idf or term not in doc_freq:
                    continue
                f = doc_freq[term]
                score += (self.idf[term] * f * (self.k1 + 1)
                          / (f + self.k1 * (1 - self.b + self.b * doc_len / self.avgdl)))
            scores.append(score)
        return scores


def _nuke_chroma_db(persist_dir: str, keep=None) -> list:
    """清除 ChromaDB 持久化数据；返回**被保留**的子项名。

    ⚠️ 审核发布索引（`XIAOWO_PUBLISHED_CHROMA_DIR`，如 `knowledge/chroma_db/web_approved`）
    默认就嵌在本目录下。原先"清空整个目录"会把发布索引一起删掉，readiness 的
    `approved_index` 随即变红（2026-09-15 实测确认）。

    因此：**子目录里自带 `chroma.sqlite3` 的（即另一个独立 Chroma 实例）一律跳过**——
    那是另一个库，不是本次要重建的 FAQ 索引。调用方还可用 `keep=` 显式追加保留项。
    """
    import shutil

    keep_names = {os.path.basename(str(k).rstrip("/\\")) for k in (keep or ()) if str(k).strip()}
    skipped: list = []
    for item in os.listdir(persist_dir):
        item_path = os.path.join(persist_dir, item)
        if item in keep_names:
            skipped.append(item)
            continue
        if os.path.isdir(item_path) and os.path.exists(os.path.join(item_path, "chroma.sqlite3")):
            skipped.append(item)  # 嵌套的独立 Chroma 实例（如 web_approved）
            continue
        try:
            if os.path.isfile(item_path) or os.path.islink(item_path):
                os.unlink(item_path)
            elif os.path.isdir(item_path):
                shutil.rmtree(item_path)
        except Exception:
            pass
    return skipped


def _validated_vectors(value, count: int, dimension: int | None = None):
    """Reject incomplete/non-numeric vectors before callers can cache or insert."""
    import numpy as np
    try:
        vectors = np.asarray(value)
        if (vectors.ndim != 2 or vectors.shape[0] != count or vectors.shape[1] == 0
                or vectors.dtype.kind not in "iuf"):
            raise ValueError
        with np.errstate(over="ignore", invalid="ignore"):
            vectors = vectors.astype(np.float32)
        if not np.isfinite(vectors).all() or not np.any(vectors != 0, axis=1).all():
            raise ValueError
        if dimension is not None and vectors.shape[1] != dimension:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        # No response values or input text in diagnostics.
        raise ValueError("Invalid embedding response: count, dimension or numeric values") from None
    return vectors


class EmbeddingAPIError(RuntimeError):
    """Safe provider diagnostics: never retain the response body or input."""

    def __init__(self, error_type: str, status_code: int | None):
        self.status_code = status_code
        super().__init__(f"Embedding API request failed ({error_type}, status={status_code})")


class _OpenAIEmbeddingBatch:
    """One bounded SDK request, restoring the API's documented index ordering."""

    def __init__(self, *, timeout: float = 10.0, max_retries: int = 1):
        import openai
        self.model = EMBEDDING_CONFIG["api_model"]
        self.client = openai.OpenAI(
            api_key=EMBEDDING_CONFIG["api_key"], base_url=EMBEDDING_CONFIG["api_base"],
            timeout=timeout, max_retries=max_retries,
        )

    def __call__(self, texts):
        import openai
        try:
            response = self.client.embeddings.create(
                model=self.model, input=texts, encoding_format="float")
        except openai.APIError as exc:
            # SDK errors may echo input/credentials in provider response bodies.
            status = getattr(exc, "status_code", None)
            raise EmbeddingAPIError(type(exc).__name__, status) from None
        data = response.data
        if not isinstance(data, list) or len(data) != len(texts):
            raise ValueError("Invalid embedding response: result count")
        by_index = {}
        for item in data:
            index = item.index
            if type(index) is not int or index not in range(len(texts)) or index in by_index:
                raise ValueError("Invalid embedding response: result indices")
            by_index[index] = item.embedding
        return [by_index[index] for index in range(len(texts))]


class _APIEmbedder:
    """OpenAI 兼容 API embedding 适配器：统一 encode() 接口，兼容本地模型与关键词 fallback"""

    def __init__(self, ef):
        self._ef = ef
        self._dimension = None
        self._dimension_lock = threading.Lock()

    def encode(self, texts):
        import numpy as np
        if isinstance(texts, str):
            texts = [texts]
        texts = list(texts)
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("Embedding inputs must be nonempty strings")
        with self._dimension_lock:
            dimension = self._dimension
        if not texts:
            return np.empty((0, dimension or 0), dtype=np.float32)
        batches = []
        # Bailian text-embedding-v3/v4: at most 10 strings/request. Keep the
        # common adapter conservative for all OpenAI-compatible providers.
        # https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api
        for offset in range(0, len(texts), 10):
            batch = texts[offset:offset + 10]
            try:
                vectors = _validated_vectors(self._ef(batch), len(batch), dimension)
            except Exception as exc:
                log.warning("Embedding batch failed: offset=%d size=%d error=%s status=%s",
                            offset, len(batch), type(exc).__name__, getattr(exc, "status_code", None))
                raise
            dimension = vectors.shape[1]
            batches.append(vectors)
        result = np.concatenate(batches, axis=0)
        # Publish only after every batch has succeeded, including concurrent
        # first calls; a partial request must never establish a vector space.
        with self._dimension_lock:
            if self._dimension is not None and self._dimension != dimension:
                raise ValueError("Invalid embedding response: dimension changed")
            self._dimension = dimension
        return result


class _KeywordEmbedder:
    """简易关键词向量化器（API和本地模型都不可用时降级使用）"""
    def encode(self, texts):
        if isinstance(texts, str):
            texts = [texts]
        import numpy as np
        return np.array([self._vec(t) for t in texts])

    def _vec(self, text, dim=384):
        import numpy as np
        vec = np.zeros(dim, dtype=np.float32)
        for i, ch in enumerate(text):
            vec[ord(ch) % dim] += 1
            if i < len(text) - 1:
                vec[(ord(ch) * 31 + ord(text[i + 1])) % dim] += 0.5
        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec
