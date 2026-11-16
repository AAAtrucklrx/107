"""Mobile authentication endpoints; no password handling or browser cookies."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from typing import Literal

from xiaowo_web.auth.mobile import require_json, require_mobile_origin, bearer_token
from xiaowo_web.errors import ApiError

router = APIRouter(prefix="/auth/mobile", tags=["auth"])


class AuthorizationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cookies: list[dict] = Field(min_length=1, max_length=20)
    code_challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    code_challenge_method: Literal["S256"]


class ExchangePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=43, max_length=43)
    code_verifier: str = Field(min_length=43, max_length=128)
    session_version: Literal[1, 2] = 1


class RefreshPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,128}$")


class UpgradePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,128}$")


async def _body(request: Request) -> dict:
    if not request.app.state.settings.mobile_auth_enabled:
        raise ApiError(404, "MOBILE_AUTH_DISABLED", "移动认证未启用。")
    require_mobile_origin(request)
    require_json(request)
    request.app.state.mobile_auth.limit(request.client.host if request.client else "unknown")
    size = 0
    chunks = []
    async for chunk in request.stream():
        size += len(chunk)
        if size > 32768:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "登录会话数据过大。")
        chunks.append(chunk)
    try:
        result = json.loads(b"".join(chunks))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (ValueError, UnicodeError):
        raise ApiError(400, "INVALID_JSON", "请求体不是合法 JSON。")


@router.post("/bootstrap")
async def bootstrap(request: Request) -> dict:
    if await _body(request):
        raise ApiError(422, "VALIDATION_ERROR", "匿名启动不接受额外参数。")
    return await asyncio.to_thread(request.app.state.mobile_auth.bootstrap)


@router.post("/authorize")
async def authorize(request: Request) -> dict:
    body = await _body(request)
    try:
        payload = AuthorizationPayload.model_validate(body)
    except ValidationError:
        raise ApiError(422, "VALIDATION_ERROR", "登录参数不符合接口约束。")
    return await asyncio.to_thread(request.app.state.mobile_auth.authorize, payload.cookies, payload.code_challenge)


@router.post("/exchange")
async def exchange(request: Request) -> dict:
    body = await _body(request)
    try:
        payload = ExchangePayload.model_validate(body)
    except ValidationError:
        raise ApiError(400, "MOBILE_CODE_INVALID", "登录授权已失效，请重新登录。")
    return await asyncio.to_thread(request.app.state.mobile_auth.exchange, payload.code, payload.code_verifier, payload.session_version)


def _token(request: Request):
    if not request.app.state.settings.mobile_auth_enabled:
        raise ApiError(404, "MOBILE_AUTH_DISABLED", "移动认证未启用。")
    require_mobile_origin(request)
    token = bearer_token(request)
    if not token:
        raise ApiError(401, "AUTH_REQUIRED", "请登录学校账号。")
    return token


@router.get("/session")
async def device_session(request: Request) -> dict:
    return await asyncio.to_thread(request.app.state.mobile_auth.device_session, _token(request))


@router.post("/refresh")
async def refresh(request: Request) -> dict:
    try:
        payload = RefreshPayload.model_validate(await _body(request))
    except ValidationError:
        raise ApiError(422, "VALIDATION_ERROR", "续期参数不符合接口约束。")
    return await asyncio.to_thread(request.app.state.mobile_auth.refresh_device, payload.refresh_token, payload.request_id)


@router.post("/upgrade")
async def upgrade(request: Request) -> dict:
    token = _token(request)
    try:
        payload = UpgradePayload.model_validate(await _body(request))
    except ValidationError:
        raise ApiError(422, "VALIDATION_ERROR", "升级参数不符合接口约束。")
    service = request.app.state.mobile_auth
    existing = service.cached_upgrade(token, payload.request_id)
    if existing:
        return existing
    resolved = service.resolve_with_payload(token)
    if not resolved or resolved[0].auth_mode != "cas" or resolved[1].get("session_version") == 2:
        raise ApiError(401, "AUTH_REQUIRED", "请重新登录学校账号。")
    from services.jw_session import current_client
    from xiaowo_web.auth.mobile_connections import essential_cookies
    client = current_client()
    baseline = essential_cookies(client) if client is not None else None
    if client is None or not await asyncio.to_thread(client.probe_jw_session):
        if client is not None and getattr(client, "_probe_unavailable", False):
            raise ApiError(503, "SCHOOL_UNAVAILABLE", "学校连接暂不可用，请稍后重试升级。")
        raise ApiError(409, "SCHOOL_SESSION_EXPIRED", "需要重新连接学校账号。")
    # Serialize the last mutation; another request may already have upgraded.
    with service._lock:
        existing = service.cached_upgrade(token, payload.request_id)
        return existing or service.upgrade_device(token, payload.request_id, essential_cookies(client, baseline))


@router.post("/connections/check")
async def check_connections(request: Request) -> dict:
    token = _token(request)
    if await _body(request):
        raise ApiError(422, "VALIDATION_ERROR", "连接检查不接受额外参数。")
    service = request.app.state.mobile_auth
    resolved = service.resolve_device(token)
    if not resolved:
        raise ApiError(401, "AUTH_REQUIRED", "设备登录已失效。")
    from services.jw_session import current_client
    client = current_client()
    connected = client is not None and await asyncio.to_thread(client.probe_jw_session)
    if client is not None and not connected and not getattr(client, '_probe_unavailable', False):
        connected = await asyncio.to_thread(client.reconnect_jw_session)
    if not connected and client is not None and getattr(client, "_probe_unavailable", False):
        raise ApiError(503, "SCHOOL_UNAVAILABLE", "学校连接暂不可用，本机已保存的数据仍可查看。")
    # The revision belongs to this HTTP client's cookie snapshot, not to a
    # fresh database lookup after an awaited body or school request.
    reporter = getattr(client, '_xiaowo_connection_report', None)
    if reporter is not None:
        reporter(client, connection=('jw', 'connected' if connected else 'reconnect_required'))
    return service.device_session(token)


@router.post("/revoke-all")
async def revoke_all(request: Request) -> dict:
    token = _token(request)
    if await _body(request):
        raise ApiError(422, "VALIDATION_ERROR", "撤销设备不接受额外参数。")
    ids = await asyncio.to_thread(request.app.state.mobile_auth.revoke_all_devices, token)
    for key in ids:
        request.app.state.store.cancel_owner_runs(key)
    return {"ok": True}
