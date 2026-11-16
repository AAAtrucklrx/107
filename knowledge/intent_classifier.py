"""
小蜗 — 用户意图分类器
18 类常见意图（2026-09-29 扩充：世界知识 / 课程对比 / 关于小蜗），基于示例句向量相似度分类（复用知识库嵌入模型，示例向量缓存）
嵌入模型不可用时降级为关键词匹配
意图定义见 agents/qa/intents.py（单一事实来源）
"""

import threading
import numpy as np
from utils.logger import get_logger

from agents.qa.intents import INTENTS

log = get_logger("xiaowo.intent")

# 域外判据（2026-09-29）：最高相似度低于此阈值且句中没有校园词 → 判为「世界知识」，
# 而不是硬塞进最接近的校内意图（线上实测 20.2% 的低置信度多为此类）。
_OUT_OF_SCOPE_FLOOR = 0.35
_CAMPUS_WORDS = (
    "科大", "中科大", "中国科学技术大学", "蜗壳", "学号", "课表", "选课", "成绩", "绩点", "gpa",
    "考试", "学分", "培养方案", "转专业", "辅修", "导师", "院系", "学院", "校区", "宿舍", "食堂",
    "图书馆", "教务处", "助学金", "奖学金", "评课", "空教室", "日程", "社团", "校医院", "校园卡",
    "报到", "开学", "放假", "补考", "缓考", "选课冲突", "班主任", "辅导员", "ustc",
)


def _looks_campus(text: str) -> bool:
    probe = (text or "").casefold()
    return any(word.casefold() in probe for word in _CAMPUS_WORDS)


class IntentClassifier:
    """示例句向量相似度分类器"""

    def __init__(self, embedder=None):
        # embedder 需提供 encode(texts) -> np.ndarray；None 时复用 FAQVectorStore 的嵌入模型
        self._embedder = embedder
        self._example_vectors = None
        self._embedder_lock = threading.Lock()
        self._examples_lock = threading.Lock()
        self._diagnostics_lock = threading.Lock()
        self._last_failure_type = None
        self._last_failure_status = None

    def diagnostics(self) -> dict:
        """Non-blocking health snapshot; never initializes or reveals text/vectors."""
        with self._diagnostics_lock:
            vectors = self._example_vectors
            return {"initialized": vectors is not None,
                    "example_count": int(vectors.shape[0]) if vectors is not None else 0,
                    "dimensions": int(vectors.shape[1]) if vectors is not None else None,
                    "last_failure_type": self._last_failure_type,
                    "last_failure_status": self._last_failure_status}

    def _get_embedder(self):
        with self._embedder_lock:
            if self._embedder is None:
                from knowledge.vector_store import shared_embedder
                self._embedder = shared_embedder()[0]
            return self._embedder

    def _cached_example_vectors(self) -> np.ndarray:
        from knowledge.vector_store import _validated_vectors
        with self._examples_lock:
            if self._example_vectors is None:
                examples = [ex for exs in INTENTS.values() for ex in exs]
                vectors = _validated_vectors(self._get_embedder().encode(examples), len(examples))
                norms = np.linalg.norm(vectors.astype(np.float64), axis=1, keepdims=True)
                normalized = (vectors / norms).astype(np.float32)
                normalized.setflags(write=False)
                with self._diagnostics_lock:
                    self._example_vectors = normalized
            return self._example_vectors

    def classify(self, text: str, top_n: int = 3) -> dict:
        text = (text or "").strip()
        if not text:
            return {"intent": "闲聊", "top3": [], "method": "empty"}
        try:
            return self._classify_by_embedding(text, top_n)
        except Exception as e:
            with self._diagnostics_lock:
                self._last_failure_type = type(e).__name__
                self._last_failure_status = getattr(e, "status_code", None)
            log.warning("意图嵌入分类失败，降级为关键词匹配: %s status=%s",
                        type(e).__name__, getattr(e, "status_code", None))
            return self._classify_by_keyword(text, top_n)

    def _classify_by_embedding(self, text: str, top_n: int) -> dict:
        from knowledge.vector_store import _validated_vectors, _KeywordEmbedder
        embedder = self._get_embedder()
        if isinstance(embedder, _KeywordEmbedder):
            return self._classify_by_keyword(text, top_n)
        examples = self._cached_example_vectors()
        query_vec = _validated_vectors(embedder.encode([text]), 1, examples.shape[1])[0]
        query_vec = query_vec / np.linalg.norm(query_vec.astype(np.float64))
        sims = examples @ query_vec

        scores: dict[str, float] = {}
        offset = 0
        for intent, examples in INTENTS.items():
            scores[intent] = float(np.max(sims[offset:offset + len(examples)]))
            offset += len(examples)

        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        top3 = [{"intent": k, "score": round(v, 4)} for k, v in ranked[:top_n]]
        if ranked[0][1] < _OUT_OF_SCOPE_FLOOR and not _looks_campus(text):
            return {"intent": "世界知识", "top3": top3, "method": "embedding+out_of_scope"}
        return {
            "intent": ranked[0][0],
            "top3": [{"intent": k, "score": round(v, 4)} for k, v in ranked[:top_n]],
            "method": "embedding",
        }

    def _classify_by_keyword(self, text: str, top_n: int) -> dict:
        from knowledge.vector_store import _tokenize_cjk
        query_tokens = set(_tokenize_cjk(text))
        scores: dict[str, int] = {}
        for intent, examples in INTENTS.items():
            scores[intent] = max(
                len(query_tokens & set(_tokenize_cjk(ex))) for ex in examples
            )
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        top3 = [{"intent": k, "score": round(v, 4)} for k, v in ranked[:top_n]]
        if ranked[0][1] < _OUT_OF_SCOPE_FLOOR and not _looks_campus(text):
            return {"intent": "世界知识", "top3": top3, "method": "keyword+out_of_scope"}
        return {
            "intent": ranked[0][0],
            "top3": [{"intent": k, "score": v} for k, v in ranked[:top_n]],
            "method": "keyword",
        }


_default_classifier: IntentClassifier | None = None
_default_classifier_lock = threading.Lock()


def classifier_diagnostics() -> dict:
    """Read process-local classifier status without triggering a provider call."""
    with _default_classifier_lock:
        classifier = _default_classifier
    if classifier is None:
        return {"initialized": False, "example_count": 0, "dimensions": None,
                "last_failure_type": None, "last_failure_status": None}
    return classifier.diagnostics()


def classify(text: str, top_n: int = 3) -> dict:
    """模块级便捷入口：复用共享实例（复用知识库嵌入模型，示例向量只算一次）"""
    global _default_classifier
    with _default_classifier_lock:
        if _default_classifier is None:
            _default_classifier = IntentClassifier()
    return _default_classifier.classify(text, top_n)


if __name__ == "__main__":
    for q in ["学生证怎么补办", "食堂几点关门", "密码忘了", "丢东西了"]:
        print(q, "->", classify(q))
