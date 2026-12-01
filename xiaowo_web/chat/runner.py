"""Adapters between the async Web contract and the existing synchronous QA graph."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import re
import threading
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from itertools import zip_longest
from typing import Any, Callable, Protocol
from urllib.parse import urlsplit, urlunsplit

from xiaowo_web.chat.models import AnswerBundle, QaRunRequest
from xiaowo_web.chat.cache_policy import (
    CACHE_POLICY_VERSION, PERSONAL_TOOLS, answer_allows_cache, cached_answer_is_safe,
    request_allows_cache, tools_allow_cache, tool_data_scope,
)
from xiaowo_web.evidence.trust import SourceTrustStore
from xiaowo_web.evidence.excerpts import public_excerpt
from agents.qa.domain import is_pure_greeting
from xiaowo_web.chat.privacy import is_personal_query


_URL_PATTERN = re.compile(r"https?://[^\s<>\]】)），。；？！、`]+", re.IGNORECASE)
_INLINE_CITATION = re.compile(r"\[\d+\]")
_CAMPUS_TOOL_SOURCE_LIMIT = 5
_CAMPUS_SOURCE_TOOLS = {"query_faculty_and_org", "search_campus_notices"}

# ── 闲聊入口快路径（2026-09-03：短问候句走模板，跳过知识库检索与整个 QA 图） ──
_CHITCHAT_WORDS_CACHE: tuple[str, ...] | None = None
_CHITCHAT_REPLY = "你好呀！我是小蛙助手，科大校园智能助手，有什么可以帮你？"


def _chitchat_words() -> tuple[str, ...]:
    global _CHITCHAT_WORDS_CACHE
    if _CHITCHAT_WORDS_CACHE is None:
        try:
            from agents.qa.nodes import _CHITCHAT_WORDS as words
            _CHITCHAT_WORDS_CACHE = tuple(words)
        except Exception:
            _CHITCHAT_WORDS_CACHE = (
                "你好", "您好", "嗨", "哈喽", "hello", "hi", "在吗",
                "谢谢", "感谢", "辛苦", "你是谁", "拜拜", "再见",
            )
    return _CHITCHAT_WORDS_CACHE


def is_chitchat_query(question: str) -> bool:
    """全句匹配纯问候；带实际任务的句子不走模板。"""
    return is_pure_greeting(question)


def chitchat_reply() -> AnswerBundle:
    """闲聊模板回答（不依赖 LLM/检索，毫秒级）。"""
    return AnswerBundle(
        markdown=_CHITCHAT_REPLY,
        claims=[{
            "claim_id": "c1", "text": _CHITCHAT_REPLY, "kind": "chitchat",
            "status": "confirmed", "evidence": [],
        }],
        sources=[], limitations=[], terminal_reason="local_answer",
        retrieval={"conversation_complete": True, "completion_reason": "conversation_complete", "web_attempted": False},
    )
_TOOL_TITLES = {
    "query_schedule": "个人课表",
    "query_daily_schedule": "个人日课表",
    "find_empty_room": "空教室查询",
    "query_grade": "个人成绩",
    "calc_gpa": "个人绩点",
    "query_exam": "考试安排",
    "search_courses": "课程目录",
    "query_course_selection": "个人选课记录",
    "query_program": "培养方案",
    "get_my_program": "个人培养方案",
    "get_program_progress": "培养进度",
    "plan_semester": "学期规划",
    "recommend_courses": "课程推荐",
    "compare_courses": "课程对比",
    "analyze_teacher": "教师评价",
    "check_course_conflict": "独立课表冲突检查",
    "evaluate_selection_pressure": "退补选压力评估",
    "render_link": "校园官方入口",
    "query_activities": "青春科大可报名活动",
    "get_my_young_overview": "青春科大本人五育",
    "get_my_young_pending": "青春科大本人待参与活动",
    "search_faq": "小蛙助手校园知识库",
    "search_campus_notices": "校内官方通知与公示",
    "query_faculty_and_org": "官方师资与院系资料",
}
_RESULT_COLLECTION_KEYS = frozenset({
    "activities", "conflicts", "courses", "data", "events", "exams", "grades",
    "items", "recommendations", "results", "schedule", "semesters",
})
_RESULT_METADATA_KEYS = frozenset({
    "count", "error", "limitations", "message", "source", "status", "success",
    "top_score", "found",
})


_PERSONAL_TOOLS = PERSONAL_TOOLS


def _used_personal_tools(tool_results: list[dict]) -> bool:
    """本轮回答是否消费了个人数据工具结果——个人化回答禁止写语义缓存。"""
    for r in tool_results or []:
        if isinstance(r, dict) and str(r.get("tool") or "") in _PERSONAL_TOOLS:
            return True
    return False


def _digest(value: Any) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _public_url(value: Any) -> str | None:
    match = _URL_PATTERN.search(str(value or ""))
    if match is None:
        return None
    raw = match.group(0).rstrip(".,;:!?，。；：！？'\"")
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if parts.scheme.casefold() not in {"http", "https"} or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    return urlunsplit((parts.scheme.casefold(), parts.netloc, parts.path or "/", parts.query, ""))


def _score(value: Any) -> float:
    try:
        return round(float(value), 4)
    except (TypeError, ValueError):
        return 0.0


def _tool_result_is_usable(entry: dict[str, Any]) -> bool:
    if entry.get("status") != "done" or not isinstance(entry.get("result"), dict):
        return False
    result = entry["result"]
    if result.get("outcome") in {"ok", "empty", "partial"}:
        return True
    if result.get("outcome") in {"auth_required", "unavailable", "unsupported"}:
        return False
    if result.get("error") or result.get("success") is False or result.get("found") is False:
        return False
    present_collections = [key for key in _RESULT_COLLECTION_KEYS if key in result]
    if present_collections:
        if any(bool(result.get(key)) for key in present_collections):
            return True
        if result.get("found") is True:
            return True
        try:
            if float(result.get("count") or 0) > 0:
                return True
        except (TypeError, ValueError):
            pass
        return False
    meaningful = {
        key: value
        for key, value in result.items()
        if key not in _RESULT_METADATA_KEYS and value not in (None, "", [], {})
    }
    return bool(meaningful) or result.get("found") is True


def _candidate_records(
    candidates: list[dict[str, Any]],
    trust_store: SourceTrustStore,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    best_by_origin: dict[str, dict[str, Any]] = {}
    for candidate in sorted(candidates, key=lambda item: -_score(item.get("score"))):
        url = _public_url(candidate.get("display_url") or candidate.get("source"))
        identity = url or str(candidate.get("id") or candidate.get("chunk_id") or _digest(candidate))
        best_by_origin.setdefault(identity, candidate)

    records: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for identity, candidate in list(best_by_origin.items())[:5]:
        url = identity if identity.startswith(("http://", "https://")) else None
        decision = trust_store.classify_url_without_dns(url) if url else None
        title = str(candidate.get("title") or candidate.get("subcategory") or "本地知识片段").strip()
        relevance = _score(candidate.get("score"))
        source_id = "local-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
        institution = str(candidate.get("institution") or (decision.institution if decision else "") or "小蛙助手本地知识库")
        level = str(candidate.get("source_level") or candidate.get("level") or (decision.level if decision else "local_curated"))
        tags = list(candidate.get("tags") or ())
        if candidate.get("namespace") == "demo" and "demo" not in tags:
            tags.append("demo")
        source = {
            "source_id": source_id,
            "title": title,
            "display_url": url,
            "institution": institution,
            "domain": (urlsplit(url).hostname or "") if url else None,
            "published_at": candidate.get("published_at") or candidate.get("last_updated") or None,
            "fetched_at": candidate.get("fetched_at") or None,
            "level": level,
            "validity": str(candidate.get("validity") or "active"),
            "tags": tags,
            "relevance_score": relevance,
        }
        if candidate.get("scope") != "account" and "personal" not in tags:
            source.update(public_excerpt(candidate.get("content")))
            if source.get("excerpt"):
                source["excerpt_kind"] = "local_chunk"
        evidence = {
            "source_id": source_id,
            "evidence_type": "local",
            "relation": "supports",
            "excerpt_hash": _digest(str(candidate.get("content") or "")),
            "relevance_score": relevance,
        }
        records.append((source, evidence))
    return records


def _tool_source_rows(tool_results):
    for entry in tool_results:
        if not _tool_result_is_usable(entry):
            continue
        result = entry["result"]
        tool_name = str(entry.get("tool") or "campus_tool")
        if tool_name == "query_faculty_and_org":
            for scholar, unit, lab in zip_longest(
                result.get("scholars") or (), result.get("org_units") or (), result.get("labs") or (),
            ):
                for row, label, url_field in ((scholar, "name_zh", "faculty_url"),
                                              (unit, "canonical_name", "source_url"),
                                              (lab, "name", "lab_url")):
                    if not row:
                        continue
                    url = _public_url(row.get(url_field)) or _public_url(row.get("source_url"))
                    if url:
                        yield tool_name, row, url, row.get(label) or _TOOL_TITLES[tool_name], True
            continue
        if tool_name == "search_campus_notices":
            for row in result.get("results") or ():
                if url := _public_url(row.get("source_url")):
                    yield tool_name, row, url, row.get("title") or _TOOL_TITLES[tool_name], True
            continue
        url = _public_url(
            result.get("url")
            or result.get("official_url")
            or result.get("source_url")
            or ""
        )
        title = str(result.get("name") or result.get("title") or _TOOL_TITLES.get(tool_name) or tool_name)
        yield tool_name, result, url, title, False


def _source_label_key(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", value).casefold() if char.isalnum())


def _prioritized_tool_source_rows(tool_results: list[dict[str, Any]], answer: str):
    rows = _tool_source_rows(tool_results)
    if not answer:
        return rows
    # Abbreviations inside parentheses can interrupt the wording of a notice title.
    def prose_key(text):
        return _source_label_key(re.sub(r"[（(][A-Za-z][A-Za-z0-9+ /-]*[）)]", "", text))

    # Count URL mentions in the same coordinates as the normalized answer text.
    urls, parts = {}, []
    cursor = offset = 0
    for match in _URL_PATTERN.finditer(answer):
        part = prose_key(answer[cursor:match.start()])
        parts.append(part)
        offset += len(part)
        if url := _public_url(match[0]):
            urls.setdefault(url, offset)
        cursor = match.end()
    parts.append(prose_key(answer[cursor:]))
    body = "".join(parts)
    unmatched = len(body) + 1

    def priority(item):
        tool, row, url, title, campus_row = item
        if not campus_row:
            return unmatched, True
        label = _source_label_key(str(title))
        labels = [label, *(_source_label_key(str(alias)) for alias in row.get("aliases") or ())]
        if tool == "search_campus_notices":
            short_title = re.sub(r"^(?:关于)?(?:20\d{2}(?:20\d{2})?学年)?", "", label)
            short_title = re.sub(r"的(?:通知|公告|公示)$", "", short_title)
            if len(short_title) >= 6:
                labels.append(short_title)
        title_position = min((position for text in labels if len(text) >= 2
                              and (position := body.find(text)) != -1), default=unmatched)
        url_position = min(urls.get(url, unmatched), urls.get(_public_url(row.get("source_url")), unmatched))
        return min(title_position, url_position), title_position == unmatched

    ranked = sorted(rows, key=priority)
    faculty_indexes = {}
    for index, item in enumerate(ranked):
        if item[0] == "query_faculty_and_org":
            faculty_indexes.setdefault(item[2], index)
    faculty_order = list(faculty_indexes.values())
    if len(faculty_order) > _CAMPUS_TOOL_SOURCE_LIMIT:
        last_visible = faculty_order[_CAMPUS_TOOL_SOURCE_LIMIT - 1]
        for index in faculty_order:
            item = ranked[index]
            if (item[1].get("unit_type") in {"laboratory", "research_center", "institute", "platform"}
                    and priority(item)[0] < unmatched):
                # Keep one source for a mentioned platform even when the answer lists mentors first.
                if index > last_visible:
                    ranked.insert(last_visible, ranked.pop(index))
                break
    return ranked


def _tool_records(tool_results: list[dict[str, Any]], answer: str = "") -> list[tuple[dict[str, Any], dict[str, Any]]]:
    records: list[tuple[dict[str, Any], dict[str, Any]]] = []
    seen: set[str] = set()
    campus_counts: Counter[str] = Counter()
    for tool_name, result, url, title, campus_row in _prioritized_tool_source_rows(tool_results, answer):
        identity = url or f"tool:{tool_name}:{title}"
        if identity in seen or (campus_row and campus_counts[tool_name] >= _CAMPUS_TOOL_SOURCE_LIMIT):
            continue
        seen.add(identity)
        if campus_row:
            campus_counts[tool_name] += 1
        source_label = str(result.get("source") or "").strip()
        cached = source_label.casefold() in {"fallback", "cache", "cached", "personal_cache", "course_cache"} or "缓存" in source_label
        if campus_row:
            institution = str(result.get("department") or result.get("org_unit") or "中国科学技术大学")
        else:
            institution = (
                source_label
                if source_label and source_label.casefold() not in {"real", "fallback", "cache", "cached"}
                else ("小蛙助手本地缓存" if cached else "小蛙助手校园数据工具")
            )
        source_id = "tool-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
        source = {
            "source_id": source_id,
            "title": str(title),
            "display_url": url,
            "institution": institution,
            "domain": (urlsplit(url).hostname or "") if url else None,
            "published_at": result.get("published_at") or None,
            "fetched_at": result.get("fetched_at") or None,
            "level": "tool_cache" if cached else "tool_result",
            "validity": "cached" if cached else "active",
            # 2026-09-18：带出**工具名**，下游才能区分"公开工具结果"（教师评价/课程对比/
            # 空教室…可以进联网合并）与"个人数据"（成绩/课表/考试…绝不外带）
            "tool": tool_name,
            "scope": tool_data_scope(tool_name, result),
            "tags": ["personal"] if tool_data_scope(tool_name, result) == "account" else [],
        }
        evidence = {
            "source_id": source_id,
            "evidence_type": "tool",
            "relation": "supports",
            "excerpt_hash": _digest(result),
        }
        records.append((source, evidence))
    return records


def _with_citations(
    records: list[tuple[dict[str, Any], dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sources: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    campus_urls = {source["display_url"] for source, _ in records
                   if source.get("tool") in _CAMPUS_SOURCE_TOOLS and source.get("display_url")}
    seen: dict[str, int] = {}
    for source, relation in records:
        url = source.get("display_url")
        if url in campus_urls:
            if url in seen:
                index = seen[url]
                previous = sources[index]
                if source.get("excerpt") and not previous.get("excerpt"):
                    previous.update({key: source[key] for key in ("excerpt", "excerpt_kind", "excerpt_hash")
                                     if key in source})
                    evidence[index] = {**relation, "source_id": previous["source_id"], "citation": previous["citation"]}
                continue
            seen[url] = len(sources)
        citation = len(sources) + 1
        sources.append({**source, "citation": citation})
        evidence.append({**relation, "citation": citation})
    return sources, evidence


class QaRunner(Protocol):
    async def run(self, request: QaRunRequest) -> AnswerBundle: ...


class ApprovedRetriever(Protocol):
    def search(self, question: str, principal: Any) -> dict[str, Any]: ...


class LegacyQaRunner:
    """Run the existing LangGraph entrypoint in a bounded executor."""

    def __init__(
        self,
        run_qa_func: Callable[..., dict[str, Any]] | None = None,
        *,
        max_workers: int = 4,
        approved_retriever: ApprovedRetriever | None = None,
        semantic_cache: Any | None = None,
        defer_cache_write: bool = False,
        public_pipeline: Any | None = None,
    ) -> None:
        self._run_qa_func = run_qa_func
        self.public_pipeline = public_pipeline
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="xiaowo-qa")
        self._trust_store = SourceTrustStore()
        self._approved_retriever = approved_retriever
        # 语义缓存（可选）：None = 禁用（测试默认）；生产由 main 注入共享单例
        self._semantic_cache = semantic_cache
        # 2026-09-18：外层 EvidenceAwareRunner 存在时，缓存写入交给它 —— 否则会把
        # "本地草稿"写进缓存，而用户看到的其实是被联网覆盖后的答案
        self._defer_cache_write = bool(defer_cache_write)
        # ①: reranker/embedder 后台预热(避免首次问答卡顿 3s/20s; 缺失时静默跳过)
        try:
            from knowledge.reranker import prewarm
            prewarm()
        except Exception:
            pass
        try:
            from knowledge.vector_store import prewarm_embedder
            prewarm_embedder()
        except Exception:
            pass

    def _resolve_runner(self) -> Callable[..., dict[str, Any]]:
        if self._run_qa_func is None:
            from agents.qa.graph import run_qa

            self._run_qa_func = run_qa
        return self._run_qa_func

    async def run(self, request: QaRunRequest) -> AnswerBundle:
        # Shared-cache eligibility must be checked before lookup, so old answers
        # cannot bypass live tools, current authorization or conversation context.
        namespace = "demo" if request.principal.auth_mode == "demo" else "production"
        cache_eligible = request_allows_cache(request)
        cached = None
        if self._semantic_cache is not None and cache_eligible:
            try:
                cached = self._semantic_cache.lookup(request.question, namespace)
            except Exception:
                cached = None  # 缓存层任何异常都旁路，不影响主链路
        if cached is not None and cached_answer_is_safe(cached):
            if request.emit_stage is not None:
                request.emit_stage("缓存命中", f"⚡ 语义缓存命中（相似度 {cached['score']}）")
            # 2026-09-17 修 P1-3：还原**原始来源**（缓存里现在会存 sources）。
            # 原来这里只硬造一条「语义缓存回答」：用户看不到任何可核对的来源（与
            # "可核验"的定位相悖），反馈分诊也因为拿不到 URL 而永远无法自动转动作。
            restored = [s for s in (cached.get("sources") or []) if isinstance(s, dict)]
            cache_marker = {
                "citation": "缓存", "source_id": "semantic-cache",
                "title": "语义缓存回答", "source": "本地语义缓存",
            }
            # 2026-09-18：联网缓存与本地缓存必须区分——联网答案不能冒充"已确认"，
            # 且当初的限制说明（未核实来源/未命中官方来源…）要跟着一起还原
            kind = str(cached.get("kind") or "local")
            restored_limits = [
                str(item) for item in (cached.get("limitations") or []) if str(item).strip()
            ]
            cache_note = (
                "本条回答来自语义缓存（联网检索结果，最多缓存 30 分钟）；"
                "下列来源是该答案最初生成时的引用。"
                if kind == "web"
                else "本条回答来自语义缓存；下列来源是该答案最初生成时的引用。"
            )
            return AnswerBundle(
                markdown=cached["answer"],
                claims=[{
                    "claim_id": "c1", "text": cached["answer"], "kind": "factual",
                    "status": "confirmed" if kind == "local" else "generated",
                    "evidence": [{"source_id": "semantic-cache", "relation": "supports",
                                  "quote": f"语义缓存命中（相似度 {cached['score']}）"}],
                }],
                sources=[cache_marker, *restored],
                structured=list(cached.get("structured") or []),
                limitations=[cache_note, *restored_limits] if (restored or restored_limits) else [cache_note],
                cache_kind=kind,
                terminal_reason="cache_hit",
                thoughts=[{"round": 0, "decision": "cache_hit",
                           "reason": f"语义缓存命中（相似度 {cached['score']}），跳过全链路"}],
            )
        runner = self._resolve_runner()
        profile = dict(request.principal.profile) if request.principal.is_authenticated else {}
        student_id = request.principal.principal_id if request.principal.is_authenticated else None
        approved_limitations: list[str] = []
        cancel_event = threading.Event()
        loop = asyncio.get_running_loop()
        web_futures = set()
        future_lock = threading.Lock()

        def knowledge_search(query: str) -> dict:
            from agents.qa.graph import _ensure_services
            from agents.qa.unified import check_cancelled
            from campus_kb.retrieval import fused_knowledge_search

            approved = self._approved_retriever
            return fused_knowledge_search(
                query, lambda q: _ensure_services().faq_store.search(q),
                (lambda q: approved.search(q, request.principal)) if approved is not None else None,
                check_cancelled=lambda: check_cancelled({"cancel_event": cancel_event}),
                approved_limitations=approved_limitations,
            )

        from agents.qa.domain import young_tasks
        public_rules_only = is_personal_query(request.question) and "rules" in young_tasks(request.question)
        from xiaowo_web.evidence.privacy import contains_sensitive_text
        private_history = any(is_personal_query(str(item.get("content") or ""))
                              or contains_sensitive_text(str(item.get("content") or ""))
                              or '"scope": "account"' in str(item.get("content") or "")
                              for item in request.chat_history)

        def public_search(query: str) -> dict:
            from agents.qa.unified import check_cancelled
            from xiaowo_web.evidence.privacy import contains_personal_identity, sanitize_public_query, QuerySafetyError
            check_cancelled({"cancel_event": cancel_event})
            if public_rules_only:
                query = "中国科学技术大学第二课堂学分与学时认定规则"
            elif private_history:
                query = request.question
            # No history/profile/tool payload is sent to the search service.
            try:
                if contains_personal_identity(query, student_id=student_id or ""):
                    raise QuerySafetyError("WEB_QUERY_UNSAFE", "私人内容不能公开搜索")
                name = str(profile.get("name") or "")
                if len(name) >= 2 and name in query:
                    raise QuerySafetyError("WEB_QUERY_UNSAFE", "本人姓名不能公开搜索")
                public = sanitize_public_query(query, profile).text
            except QuerySafetyError:
                return {"outcome": "unsupported", "sources": [], "message": "查询包含私人信息，未发送到公网。"}
            with future_lock:
                check_cancelled({"cancel_event": cancel_event})
                future = asyncio.run_coroutine_threadsafe(self.public_pipeline.retrieve(public), loop)
                web_futures.add(future)
            try:
                return future.result()
            finally:
                with future_lock:
                    web_futures.discard(future)

        allow_web = (self.public_pipeline is not None and request.effective_mode != "local"
                     and not request.history_context_private and (not is_personal_query(request.question) or public_rules_only))

        call_args: dict[str, Any] = {
            "module_signal": "智能问答",
            "student_id": student_id,
            "user_profile": profile,
            "chat_history": request.chat_history,
        }
        try:
            parameters = inspect.signature(runner).parameters.values()
            accepts_kwargs = any(value.kind is inspect.Parameter.VAR_KEYWORD for value in parameters)
            parameter_names = {value.name for value in parameters}
        except (TypeError, ValueError):
            accepts_kwargs = False
            parameter_names = set()
        for name, value in {"knowledge_search": knowledge_search,
                            "public_search": public_search if allow_web else None,
                            "cancel_event": cancel_event,
                            "force_web": request.effective_mode == "web",
                            "public_rules_only": public_rules_only}.items():
            if accepts_kwargs or name in parameter_names:
                call_args[name] = value
        # A 方案动作播报：agent 决策/工具动作经 emit_stage("action", msg) 实时推给前端
        if (
            (accepts_kwargs or "action_sink" in parameter_names)
            and request.emit_stage is not None
        ):
            def _action_sink(message: str, payload: dict | None = None) -> None:
                if message == "answer_delta":
                    # compose 增量流式：正文 token 推 answer.delta 事件，不走 stage/table 通道
                    if payload and request.emit_delta is not None:
                        request.emit_delta(str(payload.get("delta") or ""))
                    return
                request.emit_stage("action", message)
                if payload and request.emit_table is not None:
                    request.emit_table(payload)

            call_args["action_sink"] = _action_sink
        call = partial(runner, request.question, **call_args)
        loop = asyncio.get_running_loop()
        from services.jw_session import in_thread_context
        local_started = loop.time()
        try:
            result = dict(await loop.run_in_executor(self._executor, in_thread_context(call)))
        except BaseException:
            cancel_event.set()
            with future_lock:
                for future in web_futures:
                    future.cancel()
            raise
        # Public discovery composition uses only recommendation tool evidence.
        # Keep retrieval metadata aligned with the evidence actually consumed.
        discovery_results = result.get("tool_results") or []
        discovery_only = bool(discovery_results) and all(
            isinstance(entry, dict)
            and entry.get("tool") == "recommend_courses"
            and isinstance(entry.get("result"), dict)
            and entry["result"].get("mode") == "discovery"
            and entry["result"].get("source") != "exact_course"
            for entry in discovery_results
        )
        if discovery_only:
            result["candidates"] = []
            result["candidates_found"] = False
            approved_limitations = []
        answer = str(result.get("answer") or result.get("clarify_question") or "").strip()
        if not answer:
            answer = "暂时没有形成可用回答。"

        tool_results = [value for value in (result.get("tool_results") or []) if isinstance(value, dict)]
        candidates = [value for value in (result.get("candidates") or []) if isinstance(value, dict)]
        # B2: think 决策过程透出(前端折叠卡); 只透 decision/reason, 不露提示词与工具原始数据
        thoughts: list[dict[str, Any]] = []
        for entry in (result.get("thought_log") or []):
            if not isinstance(entry, dict):
                continue
            thoughts.append({
                "round": entry.get("round") or 0,
                "decision": str(entry.get("decision") or "compose"),
                "reason": str(entry.get("reason") or "").strip(),
            })
        # ③: 检索过程记录(首轮召回/子查询重查)并入思考链, 按 round 排序
        for entry in (result.get("retrieval_log") or []):
            if not isinstance(entry, dict):
                continue
            thoughts.append({
                "round": entry.get("round") or 0,
                "decision": str(entry.get("decision") or "retrieve"),
                "reason": str(entry.get("reason") or "").strip(),
            })
        private_run = is_personal_query(request.question) or any((entry.get("result") or {}).get("scope") == "account" for entry in tool_results)
        if private_run:
            for thought in thoughts:
                thought["reason"] = "根据当前账号工具状态处理本次查询。"
        thoughts.sort(key=lambda item: (item["round"], len(str(item["reason"]))))
        tool_records = _tool_records(tool_results, answer)
        candidate_records = _candidate_records(candidates, self._trust_store) if result.get("candidates_found") else []
        candidate_supports = candidate_records if result.get("candidates_found") else []
        # 结构信号（见 AnswerBundle.retrieval 的说明）：只把**可靠**的判据往外传，
        # 相关度分数一并带上仅供排查，切勿用于判定。
        retrieval_signal: dict[str, Any] = {
            "effective_query": str(result.get("effective_query") or request.question),
            "public_query": str(result.get("public_query") or ""),
            "clarification_needed": bool(result.get("clarification_needed") or result.get("clarify_question")),
            "candidates_found": bool(result.get("candidates_found")),
            "candidate_count": len(candidates or []),
            "generation_degraded": bool(result.get("error")),
            "conversation_complete": bool(result.get("conversation_complete")) and not tool_results and not result.get("error"),
            "tool_used": bool(tool_records),
            "tool_outcomes": [{"tool": str(entry.get("tool") or ""),
                               "outcome": str((entry.get("result") or {}).get("outcome") or ("error" if entry.get("status") == "error" else "legacy")),
                               "scope": tool_data_scope(str(entry.get("tool") or ""), entry.get("result") or {}),
                               "complete": (entry.get("result") or {}).get("complete"),
                               "retryable": (entry.get("result") or {}).get("retryable", False)}
                              for entry in tool_results],
            "young_tasks": list(result.get("young_tasks") or []),
            "phase_timings_ms": {"classify_retrieve": result.get("parse_ms"),
                                 "local_qa": round((loop.time() - local_started) * 1000, 2)},
            "fallback_reason": "local_tool_outcome" if any((entry.get("result") or {}).get("outcome") for entry in tool_results) else "local_answer",
            # Failed tools may have no source record. Keep the safety decision
            # when EvidenceAwareRunner owns the final cache write.
            "cache_eligible": cache_eligible and tools_allow_cache(tool_results),
        }
        tasks = set(result.get("young_tasks") or [])
        if "rules" in tasks and not result.get("candidates_found") and not any(
            entry.get("tool") == "search_faq" and (entry.get("result") or {}).get("found")
            for entry in tool_results
        ):
            retrieval_signal["unanswered_public_tasks"] = ["young_rules"]
        retrieval_signal["tool_timings_ms"] = [{"tool": entry.get("tool"), "elapsed_ms": entry.get("elapsed_ms")}
                                                for entry in tool_results if entry.get("elapsed_ms") is not None]
        try:
            retrieval_signal["top_score"] = round(
                max((float(c.get("score") or 0) for c in (candidates or [])), default=0.0), 4
            )
        except (TypeError, ValueError):
            retrieval_signal["top_score"] = 0.0
        web_records = [(source, {"source_id": source["source_id"], "evidence_type": "web",
                                "relation": "context", "excerpt_hash": _digest(source.get("excerpt", ""))})
                       for source in result.get("web_sources") or []]
        # Different query terms can return the same cited page. Keep one
        # source row so source IDs and rendered citation numbers stay unique.
        web_records = list({source["source_id"]: (source, relation) for source, relation in web_records}.values())
        if result.get("unified"):
            tool_records = _tool_records(
                [entry for entry in tool_results if entry.get("tool") not in {"search_faq", "search_web"}],
                answer,
            )
        sources, evidence = _with_citations(tool_records + candidate_records + web_records)
        if result.get("unified"):
            for item in [*candidates, *(result.get("web_sources") or [])]:
                marker = item.get("citation_marker")
                if not marker:
                    continue
                target_id = item.get("source_id") or _candidate_records([item], self._trust_store)[0][0]["source_id"]
                matching = next((source for source in sources if source["source_id"] == target_id), None)
                if matching is None and (url := _public_url(item.get("display_url") or item.get("source"))):
                    matching = next((source for source in sources if source.get("display_url") == url
                                     and source.get("tool") in _CAMPUS_SOURCE_TOOLS), None)
                answer = answer.replace(marker, f"[{matching['citation']}]" if matching else "")
            answer = re.sub(r"【[KW]\d+】", "", answer)
            answer = re.sub(r"(\[\d+\])(?:\s*\1)+", r"\1", answer)
            retrieval_signal.update({"completion_reason": "unified_answer", "tool_rounds": result.get("rounds", 0),
                                     "web_attempted": any(entry.get("tool") == "search_web" for entry in tool_results)})
        supporting_ids = {
            relation["source_id"]
            for _, relation in (tool_records + candidate_supports)
        }
        evidence = [
            ({**relation, "relation": "supports"} if relation["source_id"] in supporting_ids else {**relation, "relation": "context"})
            for relation in evidence
        ]
        intent = str(result.get("intent") or "")
        if intent in {"闲聊", "chitchat"}:
            claim_kind = "chitchat"
        elif "推荐" in intent:
            claim_kind = "recommendation"
        else:
            claim_kind = "factual"
        if claim_kind == "chitchat" and not tool_records and not result.get("candidates_found"):
            # Unmatched knowledge candidates are not sources for a conversation.
            sources, evidence = [], []
        # 2026-09-04：链路降级（LLM 不可用/返回空等 error）不算确认，
        # 防止降级内容被当作证据并写入语义缓存
        claim_status = (
            "confirmed"
            if (supporting_ids or claim_kind == "chitchat") and not result.get("error")
            else "insufficient"
        )
        if result.get("unified"):
            claim_status = "generated"  # Provenance is not whole-answer verification.
        claim = {
            "claim_id": "c1",
            "verification_scope": "answer",
            "text": answer,
            "kind": claim_kind,
            "status": claim_status,
            "evidence": evidence if claim_kind != "chitchat" else [],
        }
        limitations: list[str] = []
        if result.get("unified"):
            for entry in tool_results:
                for note in (entry.get("result") or {}).get("limitations") or []:
                    if note not in limitations:
                        limitations.append(str(note))
        if result.get("error"):
            limitations.append("本地问答链路发生降级，回答可能不完整。")
        limitations.extend(value for value in approved_limitations if value not in limitations)
        if claim_status == "insufficient" and claim["kind"] == "factual":
            limitations.append("当前本地结果未暴露足够的结构化证据元数据。")
        if claim_status == "confirmed" and not _INLINE_CITATION.search(answer):
            citations = "".join(f"[{source['citation']}]" for source in sources[:3])
            answer = f"{answer.rstrip()} {citations}".rstrip()
            claim["text"] = answer
        # 语义缓存写入：仅公共知识回答（确认有支撑 + 未调用个人数据工具），
        # 个人化回答不缓存，避免跨会话/跨用户复用个人数据。
        # 2026-09-18：外层 runner 会接管写入（它能等到"最终答案"定下来），此时本地
        # runner 只负责把 chunk hash 带出去，不自己写 —— 否则缓存的是用户没看到的草稿。
        source_hashes = sorted(
            {_digest(c.get("content") or "") for c in candidates if c.get("content")}
        )
        if (
            not self._defer_cache_write
            and self._semantic_cache is not None
            and (claim_status == "confirmed" or (result.get("unified") and bool(candidate_records)))
            and not result.get("error")
            and retrieval_signal["cache_eligible"]
            and not _used_personal_tools(tool_results)
            and answer_allows_cache(answer, sources, result.get("structured"))
        ):
            try:
                self._semantic_cache.store(
                    request.question, answer, namespace,
                    source_hashes=source_hashes,
                    structured=list(result.get("structured") or []),
                    sources=list(sources),   # P1-3：连来源一起存，命中时还原
                    kind="local",
                    limitations=list(limitations),
                    policy_version=CACHE_POLICY_VERSION,
                )
            except Exception:
                pass  # 缓存写入失败不影响回答
        return AnswerBundle(
            markdown=answer,
            claims=[claim],
            sources=sources,
            limitations=limitations,
            structured=list(result.get("structured") or []),
            retrieval=retrieval_signal,
            intent=intent,
            intent_score=(
                float(top3[0].get("score"))
                if (top3 := (result.get("intent_top3") or [])) and isinstance(top3[0], dict)
                else None
            ),
            intent_top3=list(result.get("intent_top3") or []),
            rewritten_query="" if private_run else str(result.get("rewritten_query") or ""),
            rewrite_ms=result.get("rewrite_ms"),
            rewrite_fallback=result.get("rewrite_fallback"),
            cache_source_hashes=source_hashes,
            terminal_reason="local_answer",
            thoughts=thoughts,
            truncated=bool(result.get("truncated")),
            ingestion_urls=[source["display_url"] for source in result.get("web_sources") or [] if source.get("display_url")],
            ingestion_snippets={source["display_url"]: {"content": source.get("excerpt", ""), "title": source.get("title", "")}
                                for source in result.get("web_sources") or [] if source.get("display_url")},
        )

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
