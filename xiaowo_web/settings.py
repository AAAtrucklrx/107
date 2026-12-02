"""Web 应用的安全运行配置。"""

from __future__ import annotations

import ipaddress
import math
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

from xiaowo_web import __version__


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


class SettingsError(ValueError):
    """配置组合不满足安全约束。"""


class AppEnvironment(StrEnum):
    DEVELOPMENT = "development"
    COMPETITION = "competition"
    PRODUCTION = "production"


class AuthMode(StrEnum):
    ANONYMOUS = "anonymous"
    DEMO = "demo"
    CAS = "cas"


DEMO_STUDENT_ID = "PB25111691"
DEFAULT_SIDECAR_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "searxng", "crawl4ai"})


def _env_bool(source: dict[str, str], name: str, default: bool = False) -> bool:
    value = source.get(name)
    if value is None:
        return default
    normalized = value.strip().casefold()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise SettingsError(f"{name} 必须为 true 或 false")


def _enum_value(enum_type, source: dict[str, str], name: str, default: str):
    raw = source.get(name, default).strip().casefold()
    try:
        return enum_type(raw)
    except ValueError as exc:
        choices = ", ".join(item.value for item in enum_type)
        raise SettingsError(f"{name} 必须是以下值之一: {choices}") from exc


def _split_csv(source: dict[str, str], name: str) -> tuple[str, ...]:
    return tuple(value.strip() for value in source.get(name, "").split(",") if value.strip())


def _origin_tuple(value: str, name: str) -> tuple[str, str, int]:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SettingsError(f"{name} 必须是完整的 http/https 来源")
    if parsed.username or parsed.password:
        raise SettingsError(f"{name} 禁止包含用户信息")
    if parsed.path not in {"", "/"} or parsed.params or parsed.query or parsed.fragment:
        raise SettingsError(f"{name} 不能包含路径、查询或 fragment")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise SettingsError(f"{name} 端口无效") from exc
    return parsed.scheme.casefold(), parsed.hostname.casefold(), port


def _service_origin(value: str, name: str) -> tuple[str, str, int]:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SettingsError(f"{name} 必须是完整的 http/https URL")
    if parsed.username or parsed.password or parsed.fragment:
        raise SettingsError(f"{name} 包含不允许的 URL 部分")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise SettingsError(f"{name} 端口无效") from exc
    return parsed.scheme.casefold(), parsed.hostname.casefold(), port


@dataclass(frozen=True, slots=True)
class WebSettings:
    environment: AppEnvironment
    auth_mode: AuthMode
    public_origin: str
    app_db_path: Path
    schema_web_path: Path
    review_db_path: Path
    schema_review_path: Path
    web_evidence_dir: Path
    published_chroma_dir: Path
    published_bm25_dir: Path
    admin_ids: frozenset[str]
    data_key: str
    session_secret: str
    trusted_proxy_cidrs: tuple[str, ...]
    sidecar_allowed_hosts: frozenset[str]
    cas_service_url: str
    web_search_enabled: bool
    searxng_url: str
    crawl4ai_url: str
    ingestion_worker_enabled: bool
    # Production APK deployments expose API services only. The React source is
    # still used to build bundled APK assets and optional local previews.
    api_only: bool = False
    web_sidecar_enabled: bool = False
    web_sidecar_url: str = "http://127.0.0.1:11300"
    web_sidecar_search_timeout_seconds: float = 45.0
    web_sidecar_fetch_timeout_seconds: float = 20.0
    # ingest 清洗器：true（默认）= LLM 语义清洗（失败自动回退确定性）；false = 仅确定性归一化
    ingest_llm_clean: bool = True
    # 进料 LLM 预审（2026-09-17）：四项判定 + 相关性闸门。默认开——它只做判定与
    # 过滤，判定不出来（unknown）时资料照常进人工队列，不会误放行。
    review_pre_review: bool = True
    # 分级自动批准（2026-09-17）：**默认关**。开启前先用管理页日报对照几天，
    # 确认预审判定可靠（自动批准会直接进线上知识库）。
    review_auto_approve: bool = False
    # Phase 2 影子对比（2026-09-17）：线上答案照常返回，后台并行跑"纯搜索+自研合成"
    # **只记录不展示**，用于量化两方案的质量差。默认关；开启不影响回答。
    shadow_compare_enabled: bool = False
    # Web evidence extraction is capability-gated: a configured model must
    # pass the runtime probe before the web gate opens.
    evidence_extractor_enabled: bool = True
    evidence_extractor_model: str = ""
    evidence_extractor_probe_timeout_seconds: float = 4.0
    # 联网检索增强：查询改写（长问句 → 1-2 个关键词查询）与有限加轮（1..3）
    web_query_rewrite: bool = True
    web_search_max_rounds: int = 2
    # 微信公众号通道（科大相关问题优先，受熔断保护；由 XIAOWO_WECHAT_ENABLED 控制）
    wechat_enabled: bool = True
    # 联网搜索源："searxng"（自托管 sidecar）/"bocha"（博查）/ "baidu"（百度千帆，自带权威分）
    search_provider: str = "searxng"
    bocha_api_key: str = ""
    bocha_base_url: str = "https://api.bochaai.com"
    baidu_api_key: str = ""
    baidu_base_url: str = "https://qianfan.baidubce.com"
    # 百度检索答案模式（2026-09-07）："smart"=智能搜索生成直接答复（提示词工程，无引用）；
    # "classic"=经典搜索→抓取→提取→置信门（原链路，保留可切回）
    web_answer_mode: str = "smart"
    baidu_smart_model: str = "ernie-4.5-turbo-128k"
    # 演示重置保护（2026-09-03 事故加固）：默认关闭端点；开启需额外密钥头
    demo_reset_enabled: bool = False
    demo_reset_key: str = ""
    session_vault_key: str = ""            # 方案 B：会话托管密钥（为空则功能关闭）
    session_vault_ttl_seconds: int = 43_200  # 12 小时
    mobile_auth_enabled: bool = False
    school_sso_enabled: bool = False
    mobile_debug_loopback: bool = False
    mobile_auth_db_path: Path = PROJECT_ROOT / "data" / "mobile_auth.db"
    mobile_vault_key: str = ""
    mobile_token_seconds: int = 30 * 24 * 60 * 60  # 已验证学校身份的绝对期限；学校会话可更早失效
    cookie_name: str = "xiaowo_session"
    csrf_cookie_name: str = "xiaowo_csrf"
    cas_state_cookie_name: str = "xiaowo_cas_state"
    anonymous_session_seconds: int = 24 * 60 * 60
    session_idle_seconds: int = 12 * 60 * 60
    session_absolute_seconds: int = 7 * 24 * 60 * 60
    run_event_retention_seconds: int = 60 * 60
    search_timeout_seconds: float = 4.0
    evidence_timeout_seconds: float = 12.0
    generation_timeout_seconds: float = 120.0
    run_timeout_seconds: float = 150.0
    event_wait_timeout_seconds: float = 1.0
    job_done_retention_seconds: int = 7 * 24 * 60 * 60
    job_dead_retention_seconds: int = 90 * 24 * 60 * 60
    orphan_generation_retention_seconds: int = 7 * 24 * 60 * 60
    review_cleanup_interval_seconds: int = 5 * 60
    max_question_chars: int = 8_000
    max_concurrent_runs: int = 30
    max_queued_runs: int = 30
    local_relevance_min: float = 0.60
    version: str = __version__

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "WebSettings":
        source = dict(os.environ if environ is None else environ)
        environment = _enum_value(
            AppEnvironment, source, "XIAOWO_ENV", AppEnvironment.DEVELOPMENT.value,
        )
        auth_mode = _enum_value(
            AuthMode, source, "XIAOWO_AUTH_MODE", AuthMode.ANONYMOUS.value,
        )
        public_origin = source.get("XIAOWO_PUBLIC_ORIGIN", "http://localhost:8000").strip().rstrip("/")
        app_db_path = Path(
            source.get("XIAOWO_APP_DB_PATH", str(PROJECT_ROOT / "database" / "xiaowo.db")),
        ).resolve()
        raw_admin_ids = source.get("XIAOWO_ADMIN_IDS", "")
        admin_ids = frozenset(
            value.strip().upper() for value in raw_admin_ids.split(",") if value.strip()
        )
        try:
            settings = cls(
                environment=environment,
                auth_mode=auth_mode,
                public_origin=public_origin,
                api_only=_env_bool(source, "XIAOWO_API_ONLY"),
                app_db_path=app_db_path,
                schema_web_path=PROJECT_ROOT / "database" / "schema_web.sql",
                review_db_path=Path(
                    source.get("XIAOWO_REVIEW_DB_PATH", str(PROJECT_ROOT / "data" / "review.db")),
                ).resolve(),
                schema_review_path=PROJECT_ROOT / "database" / "schema_review.sql",
                web_evidence_dir=Path(
                    source.get("XIAOWO_WEB_EVIDENCE_DIR", str(PROJECT_ROOT / "data" / "web_evidence")),
                ).resolve(),
                published_chroma_dir=Path(
                    source.get(
                        "XIAOWO_PUBLISHED_CHROMA_DIR",
                        # 中文路径下 chromadb Rust 端无法落盘 hnsw,发布索引也放英文物理路径
                        r"C:\xiaowo_kb\web_approved",
                    ),
                ).resolve(),
                published_bm25_dir=Path(
                    source.get(
                        "XIAOWO_PUBLISHED_BM25_DIR",
                        str(PROJECT_ROOT / "data" / "web_evidence" / "approved" / "bm25"),
                    ),
                ).resolve(),
                admin_ids=admin_ids,
                data_key=source.get("XIAOWO_DATA_KEY", "").strip(),
                session_vault_key=source.get("XIAOWO_SESSION_VAULT_KEY", "").strip(),
                session_vault_ttl_seconds=int(source.get("XIAOWO_SESSION_VAULT_TTL", "43200")),
                mobile_auth_enabled=_env_bool(source, "XIAOWO_MOBILE_AUTH_ENABLED"),
                school_sso_enabled=_env_bool(source, "XIAOWO_SCHOOL_SSO_ENABLED"),
                mobile_debug_loopback=_env_bool(source, "XIAOWO_MOBILE_DEBUG_LOOPBACK"),
                mobile_auth_db_path=Path(source.get("XIAOWO_MOBILE_AUTH_DB_PATH", str(PROJECT_ROOT / "data" / "mobile_auth.db"))).resolve(),
                mobile_vault_key=source.get("XIAOWO_MOBILE_VAULT_KEY", "").strip(),
                mobile_token_seconds=int(source.get("XIAOWO_MOBILE_TOKEN_SECONDS", "2592000")),
                session_secret=source.get("XIAOWO_SESSION_SECRET", "").strip(),
                trusted_proxy_cidrs=_split_csv(source, "XIAOWO_TRUSTED_PROXY_CIDRS"),
                sidecar_allowed_hosts=frozenset(
                    value.casefold() for value in (
                        _split_csv(source, "XIAOWO_SIDECAR_ALLOWED_HOSTS")
                        or tuple(DEFAULT_SIDECAR_HOSTS)
                    )
                ),
                cas_service_url=source.get("CAS_SERVICE_URL", "").strip(),
                web_search_enabled=_env_bool(source, "XIAOWO_WEB_SEARCH_ENABLED"),
                web_sidecar_enabled=_env_bool(source, "XIAOWO_WEB_SIDECAR_ENABLED"),
                web_sidecar_url=source.get("XIAOWO_WEB_SIDECAR_URL", "http://127.0.0.1:11300").rstrip("/"),
                web_sidecar_search_timeout_seconds=float(source.get("XIAOWO_WEB_SIDECAR_SEARCH_TIMEOUT_SECONDS", "45")),
                web_sidecar_fetch_timeout_seconds=float(source.get("XIAOWO_WEB_SIDECAR_FETCH_TIMEOUT_SECONDS", "20")),
                search_provider=source.get("XIAOWO_SEARCH_PROVIDER", "searxng").strip().casefold(),
                bocha_api_key=source.get("XIAOWO_BOCHA_API_KEY", "").strip(),
                bocha_base_url=source.get("XIAOWO_BOCHA_BASE_URL", "https://api.bochaai.com").rstrip("/"),
                baidu_api_key=source.get("XIAOWO_BAIDU_SEARCH_KEY", "").strip(),
                baidu_base_url=source.get("XIAOWO_BAIDU_BASE_URL", "https://qianfan.baidubce.com").rstrip("/"),
                web_answer_mode=source.get("XIAOWO_WEB_ANSWER_MODE", "smart").strip().casefold(),
                baidu_smart_model=source.get("XIAOWO_BAIDU_SMART_MODEL", "ernie-4.5-turbo-128k").strip(),
                searxng_url=source.get("XIAOWO_SEARXNG_URL", "http://127.0.0.1:8080").rstrip("/"),
                crawl4ai_url=source.get("XIAOWO_CRAWL4AI_URL", "http://127.0.0.1:11235").rstrip("/"),
                ingestion_worker_enabled=_env_bool(source, "XIAOWO_INGESTION_WORKER_ENABLED"),
                ingest_llm_clean=_env_bool(source, "XIAOWO_INGEST_LLM_CLEAN", default=True),
                review_pre_review=_env_bool(source, "XIAOWO_REVIEW_PRE_REVIEW", default=True),
                review_auto_approve=_env_bool(
                    source, "XIAOWO_REVIEW_AUTO_APPROVE", default=False
                ),
                shadow_compare_enabled=_env_bool(
                    source, "XIAOWO_SHADOW_COMPARE", default=False
                ),
                evidence_extractor_enabled=_env_bool(
                    source, "XIAOWO_EVIDENCE_EXTRACTOR_ENABLED", default=True,
                ),
                evidence_extractor_model=source.get(
                    "XIAOWO_EVIDENCE_EXTRACTOR_MODEL",
                    source.get("LLM_MODEL", "deepseek-v4-flash"),
                ).strip(),
                evidence_extractor_probe_timeout_seconds=float(source.get(
                    "XIAOWO_EVIDENCE_EXTRACTOR_PROBE_TIMEOUT_SECONDS", "4",
                )),
                web_query_rewrite=_env_bool(source, "XIAOWO_WEB_QUERY_REWRITE", default=True),
                web_search_max_rounds=max(1, min(3, int(source.get("XIAOWO_WEB_SEARCH_ROUNDS", "2")))),
                wechat_enabled=_env_bool(source, "XIAOWO_WECHAT_ENABLED", default=True),
                demo_reset_enabled=_env_bool(source, "XIAOWO_DEMO_RESET_ENABLED", default=False),
                demo_reset_key=source.get("XIAOWO_DEMO_RESET_KEY", "").strip(),
                max_question_chars=int(source.get("XIAOWO_MAX_QUESTION_CHARS", "8000")),
                max_concurrent_runs=int(source.get("XIAOWO_MAX_CONCURRENT_RUNS", "30")),
                max_queued_runs=int(source.get("XIAOWO_MAX_QUEUED_RUNS", "30")),
                local_relevance_min=float(source.get("XIAOWO_LOCAL_RELEVANCE_MIN", "0.60")),
                search_timeout_seconds=float(source.get("XIAOWO_SEARCH_TIMEOUT_SECONDS", "4.0")),
                evidence_timeout_seconds=float(source.get("XIAOWO_EVIDENCE_TIMEOUT_SECONDS", "12.0")),
                generation_timeout_seconds=float(source.get("XIAOWO_GENERATION_TIMEOUT_SECONDS", "120.0")),
                run_timeout_seconds=float(source.get("XIAOWO_RUN_TIMEOUT_SECONDS", "150.0")),
                run_event_retention_seconds=int(source.get(
                    "XIAOWO_RUN_EVENT_RETENTION_SECONDS", str(60 * 60),
                )),
                event_wait_timeout_seconds=float(source.get(
                    "XIAOWO_EVENT_WAIT_TIMEOUT_SECONDS", "1",
                )),
                job_done_retention_seconds=int(source.get(
                    "XIAOWO_JOB_DONE_RETENTION_SECONDS", str(7 * 24 * 60 * 60),
                )),
                job_dead_retention_seconds=int(source.get(
                    "XIAOWO_JOB_DEAD_RETENTION_SECONDS", str(90 * 24 * 60 * 60),
                )),
                orphan_generation_retention_seconds=int(source.get(
                    "XIAOWO_ORPHAN_GENERATION_RETENTION_SECONDS", str(7 * 24 * 60 * 60),
                )),
                review_cleanup_interval_seconds=int(source.get(
                    "XIAOWO_REVIEW_CLEANUP_INTERVAL_SECONDS", str(5 * 60),
                )),
            )
        except ValueError as exc:
            if isinstance(exc, SettingsError):
                raise
            raise SettingsError("Web 数值配置格式无效") from exc
        settings.validate()
        return settings

    @property
    def cookie_secure(self) -> bool:
        return urlparse(self.public_origin).scheme.casefold() == "https"

    def validate(self) -> None:
        public_origin = _origin_tuple(self.public_origin, "XIAOWO_PUBLIC_ORIGIN")
        if self.api_only and not self.mobile_auth_enabled:
            raise SettingsError("API-only 部署要求 XIAOWO_MOBILE_AUTH_ENABLED=true")
        if self.mobile_auth_enabled:
            if not self.data_key:
                raise SettingsError("移动认证必须配置 XIAOWO_DATA_KEY 以加密个人历史")
            if len(self.mobile_vault_key.encode()) < 32:
                raise SettingsError("移动认证必须配置至少32字节独立 XIAOWO_MOBILE_VAULT_KEY")
            if self.mobile_vault_key in {self.data_key, self.session_vault_key, self.session_secret}:
                raise SettingsError("移动认证密钥必须与其他用途密钥独立")
            if not 60 <= self.mobile_token_seconds <= 30 * 24 * 60 * 60:
                raise SettingsError("移动令牌有效期必须在60到2592000秒之间")
            parsed = urlparse(self.public_origin)
            debug_loopback = (self.environment is AppEnvironment.DEVELOPMENT and self.mobile_debug_loopback
                              and parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "::1", "localhost"})
            if not self.cookie_secure and not debug_loopback:
                raise SettingsError("移动认证要求HTTPS；开发HTTP仅限显式启用的回环地址")
            if self.mobile_auth_db_path.resolve() in {self.app_db_path.resolve(), self.review_db_path.resolve()}:
                raise SettingsError("移动认证必须使用独立数据库")
        if self.environment is AppEnvironment.PRODUCTION and self.auth_mode is AuthMode.DEMO:
            raise SettingsError("production 环境禁止 demo 认证")
        if self.school_sso_enabled:
            if not self.cookie_secure:
                raise SettingsError("学校会话认证要求HTTPS")
            if len(self.session_vault_key.encode()) < 32:
                raise SettingsError("学校会话认证必须配置独立会话托管密钥")
            if not self.data_key or len(self.session_secret.encode()) < 32:
                raise SettingsError("学校会话认证必须配置数据加密密钥和会话密钥")
            if self.session_vault_key in {self.data_key, self.session_secret, self.mobile_vault_key}:
                raise SettingsError("学校会话托管密钥必须用途独立")
        if (self.environment is AppEnvironment.PRODUCTION
                and (self.mobile_auth_enabled or self.school_sso_enabled or self.auth_mode is AuthMode.CAS)):
            if not self.data_key or len(self.session_secret.encode()) < 32:
                raise SettingsError("生产个人身份必须配置数据加密密钥与会话密钥")
            if self.data_key == self.session_secret:
                raise SettingsError("生产数据加密与会话密钥必须用途独立")
        if self.auth_mode is AuthMode.ANONYMOUS and self.admin_ids and not self.school_sso_enabled:
            raise SettingsError("anonymous 模式禁止配置管理员 ID")
        if self.auth_mode is AuthMode.DEMO and self.admin_ids - {DEMO_STUDENT_ID}:
            raise SettingsError("demo 模式只能把 PB25111691 配置为演示管理员")
        if self.auth_mode is AuthMode.CAS:
            if not self.cookie_secure:
                raise SettingsError("CAS 模式必须使用 HTTPS public origin")
            cas_url = urlparse(self.cas_service_url)
            if cas_url.scheme != "https" or not cas_url.hostname:
                raise SettingsError("CAS 模式必须配置 HTTPS CAS_SERVICE_URL")
            if _service_origin(self.cas_service_url, "CAS_SERVICE_URL") != public_origin:
                raise SettingsError("CAS_SERVICE_URL 必须属于 XIAOWO_PUBLIC_ORIGIN")
            if not self.data_key:
                raise SettingsError("CAS 模式必须配置 XIAOWO_DATA_KEY")
            if len(self.session_secret.encode("utf-8")) < 32:
                raise SettingsError("CAS 模式必须配置至少 32 字节的 XIAOWO_SESSION_SECRET")
        for value in self.trusted_proxy_cidrs:
            try:
                ipaddress.ip_network(value, strict=False)
            except ValueError as exc:
                raise SettingsError(f"XIAOWO_TRUSTED_PROXY_CIDRS 包含无效网段: {value}") from exc
        if not 0 < self.local_relevance_min <= 1:
            raise SettingsError("XIAOWO_LOCAL_RELEVANCE_MIN 必须在 (0, 1] 范围内")
        if self.demo_reset_enabled and len(self.demo_reset_key) < 16:
            raise SettingsError("启用演示重置必须配置至少 16 字符的 XIAOWO_DEMO_RESET_KEY")
        if self.max_question_chars < 1 or self.max_question_chars > 50_000:
            raise SettingsError("XIAOWO_MAX_QUESTION_CHARS 必须在 1 到 50000 之间")
        if self.max_concurrent_runs < 1 or self.max_concurrent_runs > 500:
            raise SettingsError("XIAOWO_MAX_CONCURRENT_RUNS 必须在 1 到 500 之间")
        if self.max_queued_runs < 0 or self.max_queued_runs > 1000:
            raise SettingsError("XIAOWO_MAX_QUEUED_RUNS 必须在 0 到 1000 之间")
        for name, seconds in (("XIAOWO_GENERATION_TIMEOUT_SECONDS", self.generation_timeout_seconds),
                              ("XIAOWO_RUN_TIMEOUT_SECONDS", self.run_timeout_seconds)):
            if not math.isfinite(seconds) or seconds <= 0:
                raise SettingsError(f"{name} 必须为有限正数")
        if self.evidence_extractor_probe_timeout_seconds <= 0 or self.evidence_extractor_probe_timeout_seconds > 30:
            raise SettingsError("XIAOWO_EVIDENCE_EXTRACTOR_PROBE_TIMEOUT_SECONDS 必须在 (0, 30] 范围内")
        if self.run_event_retention_seconds < 5 * 60 or self.run_event_retention_seconds > 7 * 24 * 60 * 60:
            raise SettingsError("XIAOWO_RUN_EVENT_RETENTION_SECONDS 必须在 300 到 604800 秒之间")
        if self.event_wait_timeout_seconds <= 0 or self.event_wait_timeout_seconds > 10:
            raise SettingsError("XIAOWO_EVENT_WAIT_TIMEOUT_SECONDS 必须在 (0, 10] 范围内")
        if self.job_done_retention_seconds < 24 * 60 * 60:
            raise SettingsError("XIAOWO_JOB_DONE_RETENTION_SECONDS 不能少于 1 天")
        if self.job_dead_retention_seconds < self.job_done_retention_seconds:
            raise SettingsError("dead 任务保留期不能短于 done 任务保留期")
        if self.orphan_generation_retention_seconds < 24 * 60 * 60:
            raise SettingsError("孤儿 generation 保留期不能少于 1 天")
        if self.review_cleanup_interval_seconds < 30:
            raise SettingsError("XIAOWO_REVIEW_CLEANUP_INTERVAL_SECONDS 不能少于 30 秒")
        if self.web_sidecar_enabled:
            self._validate_sidecar_url(self.web_sidecar_url, "XIAOWO_WEB_SIDECAR_URL")
            if urlparse(self.web_sidecar_url).hostname not in {"127.0.0.1", "::1", "localhost"}:
                raise SettingsError("XIAOWO_WEB_SIDECAR_URL 必须使用本机回环地址")
            if not 0 < self.web_sidecar_search_timeout_seconds <= 120:
                raise SettingsError("Node 搜索时限必须在 (0, 120] 秒内")
            if not 0 < self.web_sidecar_fetch_timeout_seconds <= 60:
                raise SettingsError("Node 抓取时限必须在 (0, 60] 秒内")
        elif self.web_search_enabled:
            if self.search_provider == "bocha":
                if not self.bocha_api_key:
                    raise SettingsError(
                        "XIAOWO_SEARCH_PROVIDER=bocha 时必须配置 XIAOWO_BOCHA_API_KEY"
                    )
            elif self.search_provider == "baidu":
                if not self.baidu_api_key:
                    raise SettingsError(
                        "XIAOWO_SEARCH_PROVIDER=baidu 时必须配置 XIAOWO_BAIDU_SEARCH_KEY"
                    )
            else:
                self._validate_sidecar_url(self.searxng_url, "XIAOWO_SEARXNG_URL")
            self._validate_sidecar_url(self.crawl4ai_url, "XIAOWO_CRAWL4AI_URL")
        elif self.ingestion_worker_enabled:
            self._validate_sidecar_url(self.crawl4ai_url, "XIAOWO_CRAWL4AI_URL")

    def _validate_sidecar_url(self, value: str, name: str) -> None:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise SettingsError(f"{name} 必须是完整的 http/https URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise SettingsError(f"{name} 包含不允许的 URL 部分")
        if parsed.path not in {"", "/"}:
            raise SettingsError(f"{name} 不能包含路径")
        host = parsed.hostname.casefold()
        if host not in self.sidecar_allowed_hosts:
            raise SettingsError(f"{name} 主机不在 XIAOWO_SIDECAR_ALLOWED_HOSTS 中")
