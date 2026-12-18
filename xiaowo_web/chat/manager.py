"""Chat run ownership, deadlines, persistence, and terminal-state orchestration."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.models import AnswerBundle, QaRunRequest, StreamProgress
from xiaowo_web.chat.diagnostics import run_diagnostics
from xiaowo_web.chat import memory
from xiaowo_web.chat.continuation import is_continuation, open_public_continuation, sign_public_continuation
from xiaowo_web.chat.history_context import history_for_request, is_public_recheck, normalize_table, public_question_eligible
from xiaowo_web.chat.privacy import is_personal_query
from agents.qa.domain import young_tasks
from agents.qa.tasks import event_task
from xiaowo_web.chat.runner import QaRunner
from xiaowo_web.errors import ApiError
from xiaowo_web.settings import WebSettings
from xiaowo_web.storage import WebStore

from utils.logger import get_logger


log = get_logger(__name__)
diagnostic_log = get_logger("xiaowo.chat.diagnostics")


def _table_key(table: dict[str, Any]) -> str:
    """结构化卡的**内容指纹**：内容相同即视为同一张卡（用于抑制重复推送）。

    刻意不用 `title|source_tool|行数` 这类弱键——不同内容但同形的卡会被误判为重复。
    """
    try:
        blob = json.dumps(table, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        blob = repr(table)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class _Job:
    request: QaRunRequest
    initial_limitations: list[str]
    tables: dict[str, dict] = field(default_factory=dict)
    started_at: float = field(default_factory=time.monotonic)


class ChatManager:
    def __init__(
        self,
        settings: WebSettings,
        store: WebStore,
        runner: QaRunner,
        ingestion_sink: Any | None = None,
        page_fetcher: Any | None = None,
        personal_cache=None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.runner = runner
        self.personal_cache = personal_cache
        self._continuation_key = settings.session_secret.encode() or secrets.token_bytes(32)
        self.ingestion_sink = ingestion_sink
        # 联网引用 → 整页候选 的抓取器（EvidencePipeline.fetch_candidates_for_ingestion）
        self.page_fetcher = page_fetcher
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_runs)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._ingestion_tasks: set[asyncio.Task[None]] = set()
        # 每个 run 已实时推送过的结构化卡内容指纹（run 结束重推时据此跳过，避免同卡两条事件）
        self._emitted_table_keys: dict[str, set[str]] = {}

    async def create_run(
        self,
        *,
        principal: Principal,
        question: str,
        mode: str,
        conversation_id: str | None,
        previous_public_question: str | None = None,
        previous_public_continuation: str | None = None,
        continue_from_run_id: str | None = None,
    ) -> dict[str, Any]:
        if len(self._tasks) >= self.settings.max_concurrent_runs + self.settings.max_queued_runs:
            raise ApiError(503, "RUN_BUSY", "当前回答队列已满，请稍后重试。")
        memory_command = memory.command(question)
        personal = bool(memory_command) or is_personal_query(question)
        if personal and not principal.is_authenticated:
            raise ApiError(401, "AUTH_REQUIRED", "个人学业问题需要先登录。")

        effective_mode = mode
        limitations: list[str] = []
        if personal and mode != "local":
            # Only a deterministic public rules subtask may be supplemented.
            # EvidenceAwareRunner constructs the public query itself; this
            # never sends the original personal question to its pipeline.
            if not memory_command and "rules" in young_tasks(question):
                effective_mode = "auto"
            else:
                effective_mode = "local"
                limitations.append("本题使用校内数据，未进行公开网络搜索。")

        history_owner = principal.history_owner_key
        if conversation_id and history_owner is None:
            raise ApiError(401, "AUTH_REQUIRED", "匿名会话只保存在当前浏览器。")
        if conversation_id and not self.store.conversation_belongs_to(conversation_id, history_owner or ""):
            raise ApiError(404, "CONVERSATION_NOT_FOUND", "没有找到该会话。")
        if history_owner and not conversation_id:
            conversation = self.store.create_conversation(history_owner, question)
            conversation_id = conversation["conversation_id"]

        history: list[dict] = []
        history_context_private = False
        if conversation_id and history_owner:
            conversation = self.store.get_conversation(conversation_id, history_owner)
            if conversation:
                history, history_context_private = await history_for_request(
                    conversation["messages"], question, timeout=self.settings.search_timeout_seconds,
                    continue_from_run_id=continue_from_run_id)
        elif not principal.is_authenticated and is_continuation(question):
            capsule = previous_public_continuation
            if not capsule and continue_from_run_id:
                saved = self.store.previous_guest_answer(continue_from_run_id, principal.session_key)
                if saved:
                    topic, event = saved
                    capsule = sign_public_continuation(self._continuation_key, principal.session_key, topic,
                                                       event.get("markdown", ""), event)
            if capsule:
                previous = open_public_continuation(self._continuation_key, principal.session_key, capsule)
                history, history_context_private = await history_for_request(
                    previous, question, timeout=self.settings.search_timeout_seconds)
        elif (not principal.is_authenticated and effective_mode == "web" and is_public_recheck(question)
              and previous_public_question and public_question_eligible(previous_public_question)):
            history = [{"role": "user", "content": previous_public_question}]

        if history and principal.is_authenticated and event_task({"query": question, "chat_history": history}):
            history_context_private = True
            effective_mode = "local"
        preferences = {}
        if not memory_command and self.personal_cache and principal.auth_mode == "cas":
            advisory = mode != "web" and await asyncio.to_thread(memory.relevant, question, history)
            if advisory:
                preferences = await asyncio.to_thread(self.personal_cache.read_memory, principal.principal_id)
                if preferences:
                    history_context_private = True
                    effective_mode = "local"
            if (advisory and not preferences) or memory.ignores_memory(question):
                for turn in history:
                    if turn.get("memory_used"):
                        reference = turn["content"][turn["preference_text_length"]:]
                        turn["content"] = "上一轮曾参考个人偏好，本轮不沿用。" + reference
        requested_target = continue_from_run_id or (not principal.is_authenticated and previous_public_continuation)
        if (requested_target and is_continuation(question)
                and not (history and history[-1].get("continuation"))):
            raise ApiError(409, "CONTINUATION_UNAVAILABLE", "上次回答的断点已失效，请在原问题下按原模式重试。")

        run = self.store.create_run(principal.session_key, mode, history_owner=history_owner, conversation_id=conversation_id)
        progress = StreamProgress()
        tables: dict[str, dict] = {}
        emitted_keys = self._emitted_table_keys.setdefault(run.run_id, set())

        def _emit_table(table: dict) -> None:
            if self._cancel_requested(run.run_id):
                return
            # 记录内容指纹后实时推卡；run 结束时的重推会跳过已推过的卡
            table = normalize_table(table)
            key = _table_key(table)
            if key in emitted_keys:
                return
            tables[key] = table
            emitted_keys.add(key)
            try:
                self.store.append_event(run.run_id, "data.table", table)
                progress.first_content_at = progress.first_content_at or time.monotonic()
            except KeyError:
                return  # A cancelled/timed-out worker may finish after the run.

        def _emit_delta(delta: str) -> None:
            if self._cancel_requested(run.run_id):
                return
            progress.text += delta
            try:
                self.store.append_event(run.run_id, "answer.delta", {"delta": delta})
                if delta.strip():
                    progress.first_content_at = progress.first_content_at or time.monotonic()
            except KeyError:
                return

        def _emit_reset() -> None:
            if self._cancel_requested(run.run_id):
                return
            progress.text = ""
            if not tables:
                progress.first_content_at = None
            try:
                self.store.append_event(run.run_id, "answer.segment", {
                    "segment_id": "__placeholder__",
                    "placeholder": True,
                    "markdown": "小蛙助手正在为你整理答案，请稍候…",
                    "claim_ids": [],
                })
            except KeyError:
                return

        request = QaRunRequest(
            run_id=run.run_id,
            question=question,
            requested_mode=mode,
            effective_mode=effective_mode,
            principal=principal,
            conversation_id=conversation_id,
            chat_history=history,
            preferences=preferences,
            history_context_private=history_context_private,
            emit_stage=lambda stage, message: self._stage(run.run_id, stage, message),
            emit_table=_emit_table,
            emit_delta=_emit_delta,
            emit_reset=_emit_reset,
            progress=progress,
        )
        self.store.append_event(
            run.run_id,
            "run.created",
            {
                "requested_mode": mode,
                "effective_mode": effective_mode,
                "stage": "queued",
                "time_budget_seconds": self.settings.run_timeout_seconds,
                "conversation_id": conversation_id,
            },
        )
        task = asyncio.create_task(
            self._execute(_Job(request=request, initial_limitations=limitations, tables=tables)),
            name=f"chat-run:{run.run_id}",
        )
        self._tasks[run.run_id] = task
        task.add_done_callback(lambda done, run_id=run.run_id: self._task_done(run_id, done))
        return {
            "run_id": run.run_id,
            "conversation_id": conversation_id,
            "requested_mode": mode,
            "effective_mode": effective_mode,
            "events_url": f"/chat/runs/{run.run_id}/events",
            **({"public_question_eligible": True}
               if not principal.is_authenticated and public_question_eligible(question) else {}),
        }

    async def _execute(self, job: _Job) -> None:
        request = job.request
        try:
            async with asyncio.timeout(self.settings.run_timeout_seconds):
                async with self._semaphore:
                    if self._cancel_requested(request.run_id):
                        self._finish_cancelled(request.run_id)
                        return
                    if not self.store.transition_run(request.run_id, "running"):
                        return

                    if request.effective_mode == "web":
                        self._stage(request.run_id, "action", "准备联网核实")
                    else:
                        self._stage(request.run_id, "local_retrieval", "正在理解问题")
                    request.emit_reset()
                    web_blocked = ""
                    if request.effective_mode == "web":
                        if not self.settings.web_search_enabled:
                            web_blocked = "联网检索当前未启用。"
                        elif request.history_context_private and not (
                            request.chat_history and request.chat_history[-1].get("continuation")
                        ):
                            web_blocked = "本题引用了账号内的数据，未发送到公开网络核实。"
                    if cmd := memory.command(request.question):
                        bundle = memory.respond(self.personal_cache, request.principal, cmd)
                    elif web_blocked:
                        self._stage(request.run_id, "evidence_check", "正在核验证据")
                        bundle = AnswerBundle(
                            markdown="暂未找到足够可靠的联网证据。" + web_blocked,
                            claims=[{
                                "claim_id": "c1",
                                "text": "暂未找到足够可靠的联网证据。",
                                "kind": "factual",
                                "status": "insufficient",
                                "evidence": [],
                            }],
                            sources=[],
                            limitations=[web_blocked],
                            terminal_reason="EVIDENCE_INSUFFICIENT",
                        )
                    else:
                        bundle = await asyncio.wait_for(
                            self.runner.run(request),
                            timeout=self.settings.generation_timeout_seconds,
                        )

                    if self._cancel_requested(request.run_id):
                        self._finish_cancelled(request.run_id)
                        return
                    await self._complete(job, bundle)
        except TimeoutError:
            markdown = request.progress.text.strip()
            if markdown or job.tables:
                # 2026-09-05 流式部分收尾：正文已在逐段推出时，超时不再整体失败，
                # 以已生成内容收尾（truncated），前端保留已流出的文本
                log.warning(
                    "chat run %s 生成超时，已有 %d 字流式正文，部分收尾",
                    request.run_id, len(markdown),
                )
                # Use the normal completion path so partial text and delivered
                # tool cards survive reload and can ground a follow-up.
                sources = []
                if markdown and request.progress.resolve_citations:
                    markdown, sources = request.progress.resolve_citations(markdown)
                await self._complete(job, AnswerBundle(
                    sources=sources,
                    markdown=markdown or "已取得部分查询数据，但回答尚未整理完成。可展开下方数据查看。",
                    structured=list(job.tables.values()),
                    limitations=["生成超时，已保留部分内容；可继续提问获取完整回答。"],
                    terminal_reason="GENERATION_TIMEOUT_PARTIAL", truncated=True,
                ))
            else:
                self._fail(request.run_id, "UPSTREAM_TIMEOUT", "回答超过时间预算，请重试。")
        except asyncio.CancelledError:
            self._finish_cancelled(request.run_id)
            raise
        except Exception:
            log.exception("chat run %s 内部错误", request.run_id)
            self._fail(request.run_id, "INTERNAL_ERROR", "处理请求时发生错误，请重试。")

    async def _complete(self, job: _Job, bundle: AnswerBundle) -> None:
        if self._cancel_requested(job.request.run_id):
            self._finish_cancelled(job.request.run_id)
            return
        # 意图埋点（2026-09-29）：本地嵌入分类结果写进 web_chat_runs，零 LLM 调用；
        # 埋点失败绝不影响答题。
        try:
            # _Job 只持有 request：run_id 在 job.request.run_id（2026-09-29 修正）
            request = job.request
            run_id = getattr(request, "run_id", None)
            if run_id:
                self.store.set_run_intent(
                    run_id,
                    str(getattr(bundle, "intent", "") or ""),
                    getattr(bundle, "intent_score", None),
                    list(getattr(bundle, "intent_top3", None) or []),
                    question=str(getattr(request, "question", "") or ""),
                    rewritten_query=str(getattr(bundle, "rewritten_query", "") or ""),
                    rewrite_ms=getattr(bundle, "rewrite_ms", None),
                    rewrite_fallback=getattr(bundle, "rewrite_fallback", None),
                )
        except Exception:  # noqa: BLE001
            pass

        request = job.request
        # A tool may have streamed its card before compose failed or returned a
        # text-only bundle. Persist exactly what the user has already received.
        final_tables = dict(job.tables)
        for raw_table in bundle.structured:
            table = normalize_table(raw_table)
            final_tables[_table_key(table)] = table
        bundle.structured = list(final_tables.values())
        self._stage(request.run_id, "answering", "正在生成回答")
        # B2: think 决策过程逐条推送(回答之前), 前端折叠卡展示
        for thought in bundle.thoughts:
            self.store.append_event(request.run_id, "thought.step", thought)
        for source in bundle.sources:
            self.store.append_event(
                request.run_id,
                "source.found",
                {
                    key: source.get(key)
                    for key in (
                        "source_id", "title", "display_url", "institution", "domain",
                        "published_at", "fetched_at", "level", "validity", "citation", "tags",
                        "excerpt", "excerpt_kind", "excerpt_truncated",
                    )
                },
            )
        # 数据卡可以先于正文送达；前端保留正文在前、数据预览在后的顺序。
        # act 节点已实时推过的卡在此跳过——旧实现两处都推，导致同一张卡发两条事件
        # （前端虽按 key 覆盖不可见，但浪费 SSE 带宽并在 web_chat_events 里多存一行）。
        emitted_keys = self._emitted_table_keys.get(request.run_id) or set()
        for table in list(getattr(bundle, "structured", None) or []):
            if _table_key(table) in emitted_keys:
                continue
            self.store.append_event(request.run_id, "data.table", table)
        first_content = request.progress.first_content_at or time.monotonic()
        bundle.retrieval["first_content_ms"] = (first_content - job.started_at) * 1000
        segment_id = secrets.token_urlsafe(10)
        self.store.append_event(
            request.run_id,
            "answer.segment",
            {
                "segment_id": segment_id,
                "markdown": bundle.markdown,
                "claim_ids": [claim.get("claim_id") for claim in bundle.claims if claim.get("claim_id")],
            },
        )
        limitations = [*job.initial_limitations, *bundle.limitations]
        answer_id = secrets.token_urlsafe(18)

        history_owner = request.principal.history_owner_key
        if history_owner and request.conversation_id:
            try:
                self.store.append_exchange(
                    conversation_id=request.conversation_id,
                    owner_key=history_owner,
                    run_id=request.run_id,
                    question=request.question,
                    answer=bundle.markdown,
                    metadata={
                        "answer_id": answer_id,
                        "mode": request.requested_mode,
                        "claims": bundle.claims,
                        "sources": bundle.sources,
                        "limitations": limitations,
                        "structured": bundle.structured,
                        "terminal_reason": bundle.terminal_reason,
                        "truncated": bundle.truncated,
                        "memory_command": bool(memory.command(request.question)),
                        "memory_used": bool(request.preferences),
                        "continuation_private": request.history_context_private or is_personal_query(request.question),
                    },
                )
            except (KeyError, ValueError):
                limitations.append("本次回答未能写入服务端历史。")

        public_continuation = None
        if not request.principal.is_authenticated and not request.history_context_private:
            original = request.question
            if is_continuation(original) and request.chat_history:
                original = next((item["content"] for item in reversed(request.chat_history)
                                 if item.get("role") == "user"), original)
            public_continuation = sign_public_continuation(
                self._continuation_key, request.principal.session_key, original, bundle.markdown,
                {"sources": bundle.sources, "structured": bundle.structured, "truncated": bundle.truncated},
            )
        diagnostics = run_diagnostics(bundle, (time.monotonic() - job.started_at) * 1000)
        finished = self.store.finish_run(
            request.run_id,
            "completed",
            "answer.completed",
            {
                "answer_id": answer_id,
                "diagnostics": diagnostics,
                # Canonical final prose; claims are verification metadata and
                # can contain rejected statements, never a replacement answer.
                "markdown": bundle.markdown,
                "structured": bundle.structured,
                "claims": bundle.claims,
                "sources": bundle.sources,
                "limitations": limitations,
                "terminal_reason": bundle.terminal_reason,
                "truncated": bundle.truncated,
                "stage": "completed",
                "conversation_id": request.conversation_id,
                **({"public_continuation": public_continuation} if public_continuation else {}),
            },
        )
        if finished is not None:
            diagnostic_log.info("run_diagnostics %s", json.dumps({"run_id": request.run_id, "status": "completed", **diagnostics}, ensure_ascii=False, allow_nan=False))
        if finished is not None and bundle.ingestion_candidates and self.ingestion_sink is not None:
            namespace = "demo" if request.principal.auth_mode == "demo" else "production"
            task = asyncio.create_task(
                self._enqueue_candidates(namespace, bundle.ingestion_candidates),
                name=f"review-enqueue:{request.run_id}",
            )
            self._ingestion_tasks.add(task)
            task.add_done_callback(self._ingestion_tasks.discard)

        # 联网引用进料（2026-09-16）：smart 只给片段，交给后台抓整页再入审核库
        ref_urls = [str(u).strip() for u in (getattr(bundle, "ingestion_urls", None) or []) if str(u).strip()]
        if (
            finished is not None
            and ref_urls
            and self.ingestion_sink is not None
            and self.page_fetcher is not None
        ):
            namespace = "demo" if request.principal.auth_mode == "demo" else "production"
            task = asyncio.create_task(
                self._ingest_references(
                    namespace, ref_urls, getattr(bundle, "ingestion_snippets", None)
                ),
                name=f"review-ingest-refs:{request.run_id}",
            )
            self._ingestion_tasks.add(task)
            task.add_done_callback(self._ingestion_tasks.discard)

    async def _ingest_references(
        self, namespace: str, urls: list[str],
        snippets: dict[str, dict[str, str]] | None = None,
    ) -> None:
        """后台把联网引用的页面抓成整页后入审核库（失败不影响已返回的回答）。

        `snippets` 是检索器随 references 返回的摘要，供 robots 禁抓站点兜底
        （抓不到正文时改用摘要，并由下游标注「仅搜索摘要」）。
        """
        try:
            candidates = await self.page_fetcher(urls, snippets=snippets)
            if candidates:
                await asyncio.to_thread(self.ingestion_sink.enqueue, namespace, candidates)
                snippet_only = sum(
                    1 for item in candidates
                    if str(item.get("content_type") or "") == "text/search-snippet"
                )
                log.info(
                    f"联网引用入审核库: 抓成 {len(candidates)}/{len(urls)} 条"
                    f"（其中仅摘要 {snippet_only} 条）(namespace={namespace})"
                )
        except Exception as exc:  # noqa: BLE001
            log.warning(f"联网引用入审核库失败: {exc}")

    async def _enqueue_candidates(self, namespace: str, candidates: list[dict[str, Any]]) -> None:
        try:
            await asyncio.to_thread(self.ingestion_sink.enqueue, namespace, candidates)
        except Exception:
            return

    def cancel(self, run_id: str, principal: Principal) -> bool:
        run = self.store.get_run(run_id, principal.session_key)
        if run is None or run.status in {"completed", "cancelled", "failed"}:
            return False
        requested = self.store.request_cancel(run_id, principal.session_key)
        task = self._tasks.get(run_id)
        if requested and task is not None:
            task.cancel()
        return requested

    def cancel_owner(self, principal: Principal) -> None:
        """Cancel in-memory work before demo-owned persistence is reset."""
        self.store.cancel_owner_runs(principal.session_key)
        for run_id, task in tuple(self._tasks.items()):
            run = self.store.get_run(run_id)
            if run is not None and run.owner_key == principal.session_key:
                task.cancel()

    def cancel_history(self, principal: Principal, conversation_id: str | None = None) -> None:
        owner = principal.history_owner_key
        if owner is None:
            return
        for run_id in self.store.history_run_ids(owner, conversation_id):
            run = self.store.get_run(run_id)
            if run is not None:
                self.store.request_cancel(run_id, run.owner_key)
            task = self._tasks.get(run_id)
            if task is not None:
                task.cancel()

    def _task_done(self, run_id: str, task: asyncio.Task[None]) -> None:
        self._tasks.pop(run_id, None)
        self._emitted_table_keys.pop(run_id, None)  # 去重账本随 run 结束释放，避免泄漏
        if task.cancelled():
            self._finish_cancelled(run_id)

    def _stage(self, run_id: str, stage: str, message: str) -> None:
        if self._cancel_requested(run_id):
            return
        try:
            self.store.append_event(run_id, "stage.changed", {"stage": stage, "message": message})
        except KeyError:
            return

    def _cancel_requested(self, run_id: str) -> bool:
        run = self.store.get_run(run_id)
        return run is None or run.cancel_requested or run.status in {"completed", "failed", "cancelled"}

    def _finish_cancelled(self, run_id: str) -> None:
        finished = self.store.finish_run(
            run_id,
            "cancelled",
            "run.cancelled",
            {"stage": "cancelled", "message": "已停止生成。"},
        )

        if finished is not None:
            self._log_terminal(run_id, "cancelled", "cancelled")

    def _fail(self, run_id: str, code: str, message: str) -> None:
        finished = self.store.finish_run(
            run_id,
            "failed",
            "run.failed",
            {"code": code, "message": message},
            error_code=code,
        )

        if finished is not None:
            self._log_terminal(run_id, "failed", code)

    def _log_terminal(self, run_id: str, status: str, reason: str) -> None:
        run = self.store.get_run(run_id)
        elapsed = max(0, (time.time() - run.created_at) * 1000) if run else 0
        diagnostics = run_diagnostics(AnswerBundle(markdown="", terminal_reason=reason), elapsed)
        diagnostic_log.info("run_diagnostics %s", json.dumps(
            {"run_id": run_id, "status": status, **diagnostics}, ensure_ascii=False, allow_nan=False))

    async def close(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._ingestion_tasks:
            await asyncio.gather(*tuple(self._ingestion_tasks), return_exceptions=True)
        close = getattr(self.runner, "close", None)
        if callable(close):
            import inspect

            result = close()
            if inspect.isawaitable(result):
                await result
