"""
小蜗 — QA LangGraph 状态定义
统一问答流程在节点间传递的状态
"""

from typing import Callable, Literal, NotRequired, TypedDict


class QaState(TypedDict):
    """统一问答流程状态"""

    knowledge_search: Callable | None
    public_search: Callable | None
    cancel_event: object
    public_rules_only: bool
    force_web: bool
    web_verification: NotRequired[Literal["cited", "insufficient"]]
    model_calls: int
    input_tokens: int | None
    output_tokens: int | None
    unified: bool
    web_sources: list[dict]
    tool_registry: dict
    allowed_tools: set[str]
    recommendation_request: dict  # 当前会话的显式推荐条件
    effective_query: str  # 已确认上下文与别名归一后的任务问句
    public_query: str  # 仅公共岗位/学院范围，不含个人标识
    conversation_complete: bool  # Deterministic pure dialogue was actually answered
    clarification_needed: bool  # 缺必要条件，不能由联网兜底代答
    query: str  # 用户原始问题
    module_signal: str  # 侧边栏模块信号（"自动判断" 或模块名，仅作软提示）
    intent: str  # embedding 意图分类结果（参考信号）
    rewritten_query: str
    parse_ms: float
    rewrite_ms: float
    rewrite_fallback: bool
    young_tasks: list[str]  # Resolved Young subtasks; contains no personal contents
    intent_top3: list[dict]  # 意图 Top3（含分数）
    candidates: list[dict]  # 知识库候选召回片段（embedding_parse 与 retrieve 填充）
    candidates_found: bool  # 候选召回是否达到阈值
    student_id: str  # 学号（登录用户；未登录为空）
    user_profile: dict  # 用户信息（姓名/专业/年级/登录状态等）
    chat_history: list[dict]  # 最近对话历史（多轮指代理解，保留最近20条）
    decision: str  # think 决策：clarify / retrieve / call_tool / compose
    retrieve_query: str  # retrieve 决策时改写后的检索词
    sub_queries: list[str]  # retrieve 决策时的并列子检索词(查询发散, 可空)
    retrieval_log: list[dict]  # 检索过程记录 [{round, decision, reason}] → thought.step 上屏
    tool_calls: list[dict]  # call_tool 决策的工具调用 [{tool, args}]
    tool_results: list[dict]  # 工具执行结果 [{tool, result, status}]
    rounds: int  # 已执行工具轮次（上限 5）
    thought_log: list[dict]  # think 决策记录 [{round, decision, reason}]
    llm_down: bool  # P3-2 熔断标记：本轮内 LLM 已失败，后续轮次直接确定性规则
    clarify_question: str  # clarify 决策时向用户提出的追问
    personal_qa: str  # think 个人信息问答快速通道命中的字段(grade/major/name/id)
    world_knowledge: bool  # 世界知识快速通道：非校内问答且知识库 0 命中（LLM 常识+免责标注）
    action_sink: Callable | None  # A 方案动作播报：think/act 实时回调（emit_stage("action", msg)）
    answer: str  # 最终回答
    structured: list[dict]  # 结构化数据卡（工具表格：成绩/课表/考试/选课）
    truncated: bool  # 达到输出上限或流式回答中断，可继续生成
    limitations: list[str]
    error: str  # 异常/错误信息（如 LLM API 不可用）
