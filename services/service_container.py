"""
小蜗 — 依赖注入容器
集中管理 DatabaseManager、FAQVectorStore 等全局单例，
避免工具模块通过全局变量 + set_xxx() 传递依赖。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from services.session_ctx import current_student

if TYPE_CHECKING:
    from database.db_manager import DatabaseManager
    from knowledge.vector_store import FAQVectorStore
    from services.cas_client import CASClient
    from tools.api_client import CatalogAPI


class ServiceContainer:
    """
    应用级依赖容器（单例模式）。

    使用方式：
        # 启动时初始化
        container = ServiceContainer()
        container.init_database(db_path, schema_path)
        container.init_vector_store(persist_dir)

        # 在工具中获取
        db = container.db
        store = container.faq_store
    """

    _instance: Optional[ServiceContainer] = None

    def __new__(cls) -> ServiceContainer:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._db: Optional[DatabaseManager] = None
        self._faq_store: Optional[FAQVectorStore] = None
        # Phase 2a：CAS 客户端按"当前学生"分桶（多用户会话隔离）；
        # 键为 services.session_ctx.current_student()，未设置时为 ""（脚本/测试默认桶）。
        self._cas_clients: dict[str, CASClient] = {}
        self._cas_client: Optional[CASClient] = None  # 兼容旧代码的最近引用
        self._catalog_api: Optional[CatalogAPI] = None
        self._initialized = True

    # ── 初始化方法 ──────────────────────────────────

    def init_database(self, db_path, schema_path, seed_sql: str = None):
        """初始化数据库并导入种子数据"""
        from database.db_manager import DatabaseManager

        self._db = DatabaseManager(db_path)
        self._db.init_schema(schema_path)

        if seed_sql:
            existing = self._db.query_one("SELECT COUNT(*) as cnt FROM student_courses")
            if not existing or existing.get("cnt", 0) == 0:
                try:
                    self._db.run_script(seed_sql)
                    from utils.logger import get_logger
                    get_logger("xiaowo.init").info("种子数据已导入")
                except Exception as e:
                    from utils.logger import get_logger
                    get_logger("xiaowo.init").warning(f"种子数据导入: {e}（可能已存在）")

        return self._db

    def init_vector_store(self, persist_dir: str, knowledge_data_dir=None):
        """初始化向量知识库"""
        from knowledge.vector_store import FAQVectorStore

        self._faq_store = FAQVectorStore(persist_dir=persist_dir)

        if knowledge_data_dir and self._faq_store.count() == 0:
            from knowledge.document_loader import load_faq_documents
            from utils.logger import get_logger

            docs = load_faq_documents(knowledge_data_dir)
            if docs:
                self._faq_store.add_documents(docs)
                get_logger("xiaowo.init").info(f"知识库已加载 {len(docs)} 篇文档")

        return self._faq_store

    # ── CAS 认证 ──────────────────────────────────────

    def init_cas_client(self) -> CASClient:
        """初始化当前学生桶内的 CAS 客户端（不存在则新建）。"""
        from services.cas_client import CASClient
        key = current_student()
        client = self._cas_clients.get(key)
        if client is None:
            client = CASClient()
            self._cas_clients[key] = client
        self._cas_client = client  # 兼容旧代码的最近引用
        return client

    def login(self, username: str, password: str) -> bool:
        """
        CAS 表单登录（备用）。每次登录新建独立 CASClient，成功后归入该学号桶，
        避免多用户并发共享同一 session 串数据。
        """
        from services.cas_client import CASClient
        client = CASClient()
        if not client.login(username, password):
            return False
        self._cas_clients[username] = client
        self._cas_client = client
        return True

    def authenticate_ticket(self, ticket: str, service_url: str | None = None) -> CASClient | None:
        """
        CAS 重定向登录并返回本次认证创建的客户端。

        回调发生时学生 ContextVar 尚未设置，因此调用方不能紧接着通过
        ``cas_client`` 属性读取认证结果；该属性会命中默认空桶。直接返回客户端
        可以让回调安全地读取学号和个人信息，再由后续请求按学号命中对应桶。
        """
        from services.cas_client import CASClient
        client = CASClient()
        success = client.login_with_ticket(ticket, service_url)
        if not success or not client.student_id:
            return None
        self._cas_clients[client.student_id] = client
        self._cas_client = client
        return client

    def login_with_ticket(self, ticket: str, service_url: str | None = None) -> bool:
        """兼容旧调用：认证成功返回 True。"""
        return self.authenticate_ticket(ticket, service_url) is not None

    def logout(self, student_id: str | None = None) -> None:
        """只清理指定学生（或当前上下文学生）的 CAS 会话。"""
        key = current_student() if student_id is None else (student_id or "")
        client = self._cas_clients.pop(key, None)
        if client is not None:
            client.logout()
        if self._cas_client is client:
            self._cas_client = None

    # ── Catalog API ────────────────────────────────────

    def init_catalog_api(self, session=None) -> CatalogAPI:
        """初始化匿名 Catalog 客户端；个人会话绝不进入此全局实例。"""
        from tools.api_client import CatalogAPI
        # 保留旧参数兼容性，但显式忽略，避免个人 cookie 进入共享单例。
        self._catalog_api = CatalogAPI(session=None)
        return self._catalog_api

    # ── 访问属性 ────────────────────────────────────

    @property
    def cas_client(self) -> CASClient:
        """当前学生桶内的 CAS 客户端（不存在则新建，未登录态）。"""
        from services.jw_session import current_client, request_context_active
        if request_context_active():
            client = current_client()
            if client is not None:
                return client
            from services.cas_client import CASClient
            return CASClient()
        return self.init_cas_client()

    def has_cas(self) -> bool:
        """安全检查当前学生桶是否已登录（不新建客户端、不抛异常）"""
        from services.jw_session import current_client, request_context_active
        if request_context_active():
            client = current_client()
            return client is not None and client.is_logged_in
        client = self._cas_clients.get(current_student())
        return client is not None and client.is_logged_in

    def ensure_session(self) -> bool:
        """
        检查 CAS session 是否有效。
        如果已过期或未登录，返回 False。
        """
        if not self.has_cas():
            return False
        # CAS session 通常是 cookie-based，只要 _is_logged_in 为 True 就认为有效
        # 实际 API 调用失败时会在 Tool 层捕获
        return True

    @property
    def catalog_api(self) -> CatalogAPI:
        from services.jw_session import current_client, request_context_active
        from services.catalog_session import catalog_for_client
        # Explicitly anonymous requests must not inherit legacy student buckets.
        client = current_client() if request_context_active() else self._cas_clients.get(current_student())
        if client is not None and client.is_logged_in:
            return catalog_for_client(client)
        if self._catalog_api is None:
            self._catalog_api = self.init_catalog_api()
        return self._catalog_api

    @property
    def db(self) -> DatabaseManager:
        if self._db is None:
            raise RuntimeError("数据库未初始化，请先调用 init_database()")
        return self._db

    @property
    def faq_store(self) -> FAQVectorStore:
        if self._faq_store is None:
            raise RuntimeError("知识库未初始化，请先调用 init_vector_store()")
        return self._faq_store

    # ── 重置（用于测试） ────────────────────────────

    @classmethod
    def reset(cls):
        """重置单例（仅用于测试；清除所有学生桶）"""
        cls._instance = None
