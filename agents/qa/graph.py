"""
小蜗 — QA LangGraph 装配与入口
流程：原问题和历史 → 统一模型 → 按任务动态分配工具轮次 → 最终回答。
旧节点函数保留用于离线对照，生产图不再连接旧路由。
"""

from __future__ import annotations

from typing import Callable
from threading import RLock

from langgraph.graph import END, START, StateGraph

from agents.qa.nodes import act, compose, embedding_parse, think, world_knowledge
from agents.qa.state import QaState
from utils.logger import get_logger

log = get_logger("xiaowo.qa.graph")

MAX_ROUNDS = 4


def _route_after_parse(state: QaState) -> str:
    """embedding_parse 分流：世界知识快速通道 / 常规 think 决策"""
    return "world_knowledge" if state.get("world_knowledge") else "think"


def _route_after_think(state: QaState) -> str:
    """think 决策路由：compose/clarify/超轮次 → 结束；否则 → act 执行"""
    decision = state.get("decision") or "compose"
    rounds = state.get("rounds") or 0

    if decision == "compose":
        return "compose"
    if decision == "clarify":
        return "end"
    if rounds >= MAX_ROUNDS:
        log.info(f"达到轮次上限 {MAX_ROUNDS}，强制进入合成")
        return "compose"
    return "act"


def build_graph():
    """生产入口只有统一模型循环，不经过旧分类/改写/关键词路径。"""
    from agents.qa.unified import run_agent
    g = StateGraph(QaState)
    g.add_node("agent", run_agent)
    g.add_edge(START, "agent")
    g.add_edge("agent", END)
    return g.compile()


_compiled_graph = None
_services_lock = RLock()


def _get_graph():
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_graph()
    return _compiled_graph


def _ensure_database():
    """日程等工具冷启动也需要数据库，不能依赖一次先行FAQ检索。"""
    from services.service_container import ServiceContainer
    sc = ServiceContainer()
    with _services_lock:
        try:
            sc.db
        except RuntimeError:
            from config import DATABASE_PATH, SCHEMA_PATH
            from database.seed_data import SEED_SQL
            sc.init_database(DATABASE_PATH, SCHEMA_PATH, seed_sql=SEED_SQL)
    return sc


def _ensure_services():
    """知识索引只在真正需要检索时加载。"""
    sc = _ensure_database()
    with _services_lock:
        try:
            sc.faq_store
        except RuntimeError:
            from config import CHROMA_PERSIST_DIR, KNOWLEDGE_DATA_DIR
            sc.init_vector_store(CHROMA_PERSIST_DIR, knowledge_data_dir=KNOWLEDGE_DATA_DIR)
    return sc


def run_qa(query: str, module_signal: str = "自动判断",
           student_id: str = None, user_profile: dict = None,
           chat_history: list[dict] = None,
           supplemental_candidates: list[dict] = None,
           supplemental_candidates_found: bool = False,
           action_sink: "Callable[[str, dict | None], None] | None" = None,
           knowledge_search=None, public_search=None, cancel_event=None,
           force_web: bool = False, public_rules_only: bool = False) -> dict:
    """
    统一问答入口（替换原 router/agent 分发）。

    Args:
        query: 用户原始问题
        module_signal: 侧边栏模块信号（"自动判断" 或模块名，仅作软提示）
        student_id: 学号（登录用户；未登录为空）
        user_profile: 用户信息（姓名/专业/年级等）
        chat_history: 最近对话历史 [{role, content}, ...]（多轮指代理解）
        supplemental_candidates: 已通过人工审核的 active generation 候选
        supplemental_candidates_found: 补充候选是否达到独立检索阈值

    Returns:
        {"answer": str, "clarify_question": str, "intent": str, "decision": str,
         "tool_results": [...], "rounds": int, "thought_log": [...], "error": str}
    """
    try:
        from services.session_ctx import reset_student, set_student
        _ctx_token = set_student(student_id or "")
        try:
            from agents.qa.unified import check_cancelled
            check_cancelled({"cancel_event": cancel_event})
            _ensure_database()
            if knowledge_search is None:
                from campus_kb.retrieval import fused_knowledge_search

                def approved_search(text: str) -> dict:
                    from contextlib import closing
                    import sqlite3

                    from config import DEMO_STUDENT_ID
                    from xiaowo_web.auth.models import Principal
                    from xiaowo_web.knowledge import ApprovedKnowledgeRetriever
                    from xiaowo_web.review import ReviewStore
                    from xiaowo_web.settings import WebSettings

                    class ReadOnlyReviewStore(ReviewStore):
                        def _connect(self):
                            conn = sqlite3.connect(self.db_path.as_uri() + "?mode=ro", uri=True)
                            conn.row_factory = sqlite3.Row
                            return closing(conn)

                    settings = WebSettings.from_env()
                    auth_mode = "demo" if student_id == DEMO_STUDENT_ID else "anonymous"
                    principal = Principal(student_id or "", auth_mode, {}, False, "")
                    return ApprovedKnowledgeRetriever(ReadOnlyReviewStore(settings), settings).search(text, principal)

                def knowledge_search(query: str) -> dict:
                    return fused_knowledge_search(
                        query, lambda q: _ensure_services().faq_store.search(q), approved_search,
                        check_cancelled=lambda: check_cancelled({"cancel_event": cancel_event}),
                    )
            initial: QaState = {
                "knowledge_search": knowledge_search,
                "public_search": public_search,
                "cancel_event": cancel_event,
                "force_web": force_web,
                "public_rules_only": public_rules_only,
                "query": query,
                "module_signal": module_signal or "自动判断",
                "intent": "",
                "intent_top3": [],
                "candidates": list(supplemental_candidates or []),
                "candidates_found": bool(supplemental_candidates_found and supplemental_candidates),
                "student_id": student_id or "",
                "user_profile": user_profile or {},
                "chat_history": chat_history or [],
                "decision": "compose",
                "world_knowledge": False,
                "action_sink": action_sink,
                "structured": [],
                "retrieve_query": "",
                "sub_queries": [],
                "retrieval_log": [],
                "tool_calls": [],
                "tool_results": [],
                "rounds": 0,
                "thought_log": [],
                "clarify_question": "",
                "answer": "",
                "truncated": False,
                "error": "",
            }
            final = _get_graph().invoke(initial)
            # clarify 决策时追问文本作为回答透出（计划：clarify 返回追问文本，结束）
            if final.get("decision") == "clarify" and not (final.get("answer") or "").strip():
                final["answer"] = final.get("clarify_question") or "请问能再具体一些吗？"
            return final
        finally:
            reset_student(_ctx_token)
    except Exception as e:
        from agents.qa.unified import QaCancelled
        if isinstance(e, QaCancelled):
            raise
        # 错误文案脱敏：answer 面向用户必须用固定文案，原始异常只进 error 诊断字段
        # 与日志（str(e) 可能含 pydantic schema/SQL/内部路径，不得透出）
        log.error("QA 流程执行失败 (%s)", type(e).__name__)
        previous = (chat_history or [{}])[-1]
        continuing = previous.get("role") == "assistant" and previous.get("continuation") is True
        failed_recheck = force_web and public_search is not None and not continuing
        note = "本次联网核实未能完成，请稍后重试。"
        return {
            **({"web_verification": "insufficient", "limitations": [note]} if failed_recheck else {}),
            "query": query,
            "module_signal": module_signal or "自动判断",
            "intent": "",
            "intent_top3": [],
            "candidates": list(supplemental_candidates or []),
            "candidates_found": bool(supplemental_candidates_found and supplemental_candidates),
            "student_id": student_id or "",
            "user_profile": user_profile or {},
            "chat_history": chat_history or [],
            "decision": "compose",
            "world_knowledge": False,
            "action_sink": action_sink,
            "structured": [],
            "retrieve_query": "",
            "sub_queries": [],
            "retrieval_log": [],
            "tool_calls": [],
            "tool_results": [],
            "rounds": 0,
            "thought_log": [],
            "clarify_question": "",
            "answer": note if failed_recheck else "抱歉，处理您的问题时出现了临时故障，请稍后重试或换个说法。",
            "truncated": False,
            "error": type(e).__name__,
        }
