# -*- coding: utf-8 -*-
"""请求级教务会话（方案 B，2026-10-23）。

问题：`ServiceContainer().cas_client` 是**进程级共享**的单例，只适合"服务端自己登录一次"
的旧模型；方案 B 下会话在**用户浏览器 cookie**里，必须**每请求解包、互不共享**。

做法：用 ContextVar 承载"当前请求的 CASClient"：
  - 请求进来：`client_from_request(request)` 解包 cookie → 构造 CASClient → 塞进 ContextVar
  - 工具调用：`_cas()` 优先取 ContextVar 里的客户端；没有则回退到旧单例（不破坏原行为）
  - 请求结束：`reset()` 清掉（不泄漏到下一个请求）

注意：这里**不做网络探测**（每次请求探测会给工具链加 100~300ms）；
会话是否有效由 `GET /auth/session`（UI 状态）按需探测，或由工具调用失败自然暴露。
"""

from __future__ import annotations

import contextvars
import copy
from collections.abc import Callable
from typing import Any

from services.session_vault import COOKIE_NAME, SessionVault, apply_cookies

_current: contextvars.ContextVar[Any] = contextvars.ContextVar("xiaowo_jw_client", default=None)
_NO_CLIENT = object()
_access_guard: contextvars.ContextVar[Callable[[], None] | None] = contextvars.ContextVar(
    "xiaowo_jw_access_guard", default=None,
)


def mark_connection(client: Any, service: str, status: str) -> None:
    states = getattr(client, '_xiaowo_connection_statuses', None)
    if states is None:
        states = {}
        client._xiaowo_connection_statuses = states
    states[service] = status


def set_access_guard(guard: Callable[[], None]) -> contextvars.Token:
    """Carry live authorization into copied contexts, not just a login snapshot."""
    return _access_guard.set(guard)


def reset_access_guard(token: contextvars.Token) -> None:
    _access_guard.reset(token)


def _guard_client(client: Any) -> None:
    guard = _access_guard.get()
    if guard is None or getattr(client.session, "_xiaowo_access_guard", None) is guard:
        return
    # A retained client must remain guarded even after its parent context resets.
    send = getattr(client.session, "_xiaowo_unguarded_send", client.session.send)

    def guarded_send(*args, **kwargs):
        guard()
        return send(*args, **kwargs)

    client.session._xiaowo_unguarded_send = send
    client.session._xiaowo_access_guard = guard
    client.session.send = guarded_send


def current_client() -> Any:
    """当前请求的教务会话（无则 None）。"""
    client = _current.get()
    return None if client is _NO_CLIENT else client


def set_client(client: Any) -> contextvars.Token:
    if client is not None:
        _guard_client(client)
    return _current.set(_NO_CLIENT if client is None else client)


def request_context_active() -> bool:
    """Explicitly anonymous mobile contexts may never fall back to a global jar."""
    return _current.get() is not None


def bind_verified_identity(client: Any, identity: dict) -> Any:
    """Bind only a school-verified snapshot, never identity from request JSON."""
    sid = str(identity.get("student_id") or identity.get("id") or "").strip().upper()
    if not sid:
        return client
    client._student_id = sid
    client._student_profile = dict(identity)
    return client


def client_from_verified_payload(payload: dict) -> Any:
    if payload.get("auth_mode") != "cas":
        return None
    data_id = payload.get("student_data_id")
    if type(data_id) is not int or data_id <= 0:
        return None
    from services.cas_client import CASClient
    client = CASClient()
    if not apply_cookies(client.session, payload.get("cookies") or []):
        return None
    client._logged_in = True
    client._student_data_id = data_id
    client._xiaowo_connection_generation = payload.get('connection_generation') or ''
    return bind_verified_identity(client, payload["profile"])


def in_thread_context(call):
    """Capture at submission; each execution owns its own mutable HTTP session."""
    context = contextvars.copy_context()
    parent = current_client()
    active = request_context_active()
    # Snapshot before the parent request can finish; no live session crosses threads.
    jar = copy.deepcopy(parent.session.cookies) if parent is not None else None
    identity = {"id": parent.student_id, **copy.deepcopy(getattr(parent, "_student_profile", {}))} if parent is not None else {}
    logged_in = bool(parent.is_logged_in) if parent is not None else False
    data_id = getattr(parent, "student_data_id", None)
    connection_generation = getattr(parent, '_xiaowo_connection_generation', '')
    reporter = getattr(parent, '_xiaowo_connection_report', None)
    connection_revision = getattr(parent, '_xiaowo_connection_revision', None)

    def run(*args, **kwargs):
        def invoke():
            guard = _access_guard.get()
            if guard is not None:
                guard()
            token = None
            client = None
            if active:
                if jar is not None:
                    from services.cas_client import CASClient
                    client = CASClient()
                    client.session.cookies.update(copy.deepcopy(jar))
                    client._logged_in = logged_in
                    client._student_data_id = data_id
                    client._xiaowo_connection_generation = connection_generation
                    client._xiaowo_connection_report = reporter
                    if reporter is not None:
                        from xiaowo_web.auth.mobile_connections import essential_cookies
                        client._xiaowo_connection_revision = connection_revision
                        client._xiaowo_connection_initial_cookies = essential_cookies(client)
                    bind_verified_identity(client, identity)
                token = set_client(client)
            try:
                return call(*args, **kwargs)
            finally:
                if token is not None:
                    reset_client(token)
                if client is not None:
                    if reporter is not None:
                        reporter(client)
                    client.session.close()
        return context.run(invoke)
    return run


def reset_client(token: contextvars.Token) -> None:
    try:
        _current.reset(token)
    except Exception:  # noqa: BLE001
        pass


_identity_cache: dict[str, tuple[float, dict, int | None]] = {}
_IDENTITY_TTL = 600  # 10 分钟


def identity_for_client(client: Any, *, now: float | None = None) -> dict:
    """用 vault 会话从教务取真实身份（学号/姓名/学院/专业），按 cookie 指纹缓存 10 分钟。"""
    import hashlib as _hashlib
    import time as _time

    if client is None:
        return {}
    cookies = sorted((str(c.domain), str(c.path), str(c.name), str(c.value)) for c in client.session.cookies)
    key = _hashlib.sha1(repr(cookies).encode("utf-8")).hexdigest()
    now = _time.time() if now is None else now
    hit = _identity_cache.get(key)
    if hit and hit[0] > now:
        client._student_data_id = hit[2]
        return dict(hit[1])
    info: dict[str, Any] = {}
    data_id = None
    try:
        resolver = getattr(client, "resolve_student_data_id", None)
        data_id = resolver() if callable(resolver) else client._resolve_data_id_from_grades()
        if type(data_id) is int and data_id > 0:
            client._student_data_id = data_id
            prof: dict[str, Any] = {}
            try:
                page = client.get_student_info_page(data_id) or {}
                prof = page.get("profile") or {}
            except Exception:  # noqa: BLE001
                prof = {}
            import re as _re
            raw_major = prof.get("专业") or prof.get("所修专业") or prof.get("所在专业") or ""
            major = _re.sub(r"^\d+", "", str(raw_major)).strip() if raw_major else ""
            info = {
                "student_id": prof.get("学号") or "",
                "name": prof.get("姓名") or "",
                "college": prof.get("所在学院") or "",
                "major": major,
                "grade": prof.get("年级") or "",
            }
            # 姓名/学号不在档案页，先取成绩档案的 stdGradeRank
            if not info["name"] or not info["student_id"]:
                try:
                    gp = client._fetch_grade_profile() or {}
                    rank = (gp.get("stdGradeRank") or {}) if isinstance(gp, dict) else {}
                    info["name"] = info["name"] or str(rank.get("studentName") or "")
                    info["student_id"] = info["student_id"] or str(rank.get("studentCode") or "")
                except Exception:  # noqa: BLE001
                    pass
            # 无成绩新生/研究生可能没有 stdGradeRank，回退课表 print-data 的 studentTableVm
            if (not info["name"] or not info["student_id"]) and hasattr(client, "get_course_table_details"):
                try:
                    sem_id = None
                    try:
                        sems = client.get_grade_semesters()
                        if isinstance(sems, list) and sems:
                            cur = next((s for s in sems if isinstance(s, dict) and s.get("current") is True), None)
                            picked = cur or next((s for s in sems if isinstance(s, dict) and s.get("id")), None)
                            if picked and picked.get("id"):
                                sem_id = int(picked["id"])
                    except Exception:  # noqa: BLE001
                        sem_id = None
                    if not sem_id:
                        try:
                            from tools.api_client import CatalogAPI
                            cur = CatalogAPI().get_current_semester()
                            if isinstance(cur, dict) and cur.get("id"):
                                sem_id = int(cur["id"])
                        except Exception:  # noqa: BLE001
                            sem_id = None
                    if not sem_id:
                        # 兜底尝试从课表入口页提取当前 semesterId，或回退 461（2026秋）
                        try:
                            r_ct = client.session.get(
                                f"{client.JW_BASE}/for-std/course-table/info/{data_id}",
                                timeout=client.TIMEOUT,
                            )
                            if r_ct.status_code == 200 and r_ct.text:
                                m_sem = _re.search(r'"semesterId"\s*:\s*(\d+)|semesterId=(\d+)', r_ct.text)
                                if m_sem:
                                    sem_id = int(m_sem.group(1) or m_sem.group(2))
                                if not info["student_id"]:
                                    m_code = _re.search(r'"(?:code|studentCode|studentNo)"\s*:\s*"([A-Za-z0-9_-]{4,32})"', r_ct.text)
                                    if m_code:
                                        info["student_id"] = m_code.group(1).strip().upper()
                                if not info["name"]:
                                    m_nm = _re.search(r'"(?:name|studentName|nameZh)"\s*:\s*"([^"\\]{2,32})"', r_ct.text)
                                    if m_nm:
                                        info["name"] = m_nm.group(1).strip()
                        except Exception:  # noqa: BLE001
                            pass
                    if not sem_id:
                        sem_id = 461
                    table = None
                    vm = None
                    if (not info["name"] or not info["student_id"]) and sem_id:
                        table = client.get_course_table_details(sem_id, data_id) or {}
                        if isinstance(table, dict):
                            vm = table.get("studentTableVm")
                            if not isinstance(vm, dict):
                                vms = table.get("studentTableVms")
                                if isinstance(vms, list) and vms and isinstance(vms[0], dict):
                                    vm = vms[0]
                        if isinstance(vm, dict):
                            info["student_id"] = info["student_id"] or str(
                                vm.get("code") or vm.get("studentCode") or vm.get("studentNo") or ""
                            ).strip()
                            info["name"] = info["name"] or str(
                                vm.get("name") or vm.get("studentName") or vm.get("nameZh") or ""
                            ).strip()
                            info["college"] = info["college"] or str(vm.get("department") or vm.get("college") or "").strip()
                            vm_major = str(vm.get("major") or "").strip()
                            if vm_major and not info["major"]:
                                info["major"] = _re.sub(r"^\d+", "", vm_major).strip()
                            info["grade"] = info["grade"] or str(vm.get("grade") or "").strip()
                    if not info["name"] or not info["student_id"]:
                        import logging as _logging
                        _logging.getLogger(__name__).warning(
                            "identity_for_client incomplete: info_fields=%d sem_id=%s table_keys=%s vm_keys=%s",
                            len(prof),
                            sem_id,
                            sorted(table.keys())[:10] if isinstance(table, dict) else type(table).__name__,
                            sorted(vm.keys())[:12] if isinstance(vm, dict) else None,
                        )
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001 — 身份拿不到不影响会话
        info = {}
    info = {k: v for k, v in info.items() if v}
    # 禁止负缓存：仅当核验到完整有效身份时才写入缓存，避免瞬时失败或异常重试被锁 10 分钟
    if info.get("student_id") and info.get("name") and type(data_id) is int and data_id > 0:
        _identity_cache[key] = (now + _IDENTITY_TTL, info, data_id)
    return dict(info)


def client_from_cookie_blob(blob: str | None, *, settings: Any, probe: bool = False) -> Any:
    """cookie → CASClient（不触网，除非 probe=True）。"""
    if not blob:
        return None
    if getattr(settings, 'environment', None) == 'production' and not getattr(settings, 'school_sso_enabled', False):
        return None
    vault = SessionVault(settings.session_vault_key, ttl_seconds=settings.session_vault_ttl_seconds)
    if not vault.enabled:
        return None
    cookies = vault.open(blob)
    if not cookies:
        return None
    from services.cas_client import CASClient

    client = CASClient()
    if apply_cookies(client.session, cookies) == 0:
        return None
    client._logged_in = True if not probe else client.probe_jw_session()
    # A stable opaque generation isolates different browser school connections.
    import hashlib
    client._xiaowo_connection_generation = hashlib.sha256(blob.encode()).hexdigest()
    return client


def client_from_request(request: Any, *, probe: bool = False) -> Any:
    """从请求 cookie 取会话（`xiaowo_jw`）。"""
    settings = request.app.state.settings
    blob = request.cookies.get(COOKIE_NAME)
    return client_from_cookie_blob(blob, settings=settings, probe=probe)
