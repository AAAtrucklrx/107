"""Authenticated, principal-bound academic workspace endpoints."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from xiaowo_web.api.dependencies import require_authenticated
from xiaowo_web.auth.models import Principal


router = APIRouter(prefix="/academic", tags=["academic"])


async def _call(request: Request, method: str, principal: Principal, *, refresh: bool = False) -> dict:
    function = getattr(request.app.state.academic_service, method)
    from services.personal_resource_cache import CacheInvalidated, refresh_resources
    from xiaowo_web.errors import ApiError
    try:
        with refresh_resources(refresh):
            result = await asyncio.to_thread(function, principal)
    except CacheInvalidated:
        raise ApiError(409, "DATA_REFRESH_CANCELLED", "缓存删除已取消本次同步，请重新刷新。") from None
    # The session that authorized this request owns its data, even if another
    # browser tab changes cookies while the response is in flight.
    return {
        **result,
        "schema_version": 1,
        "owner": {"student_id": principal.principal_id},
        "scope": "account" if principal.auth_mode == "cas" else "demo",
        "fetched_at": result.get("fetched_at") or (result.get("source") or {}).get("fetched_at") or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


@router.get("/overview")
async def overview(
    request: Request,
    principal: Annotated[Principal, Depends(require_authenticated)],
    refresh: bool = False,
) -> dict:
    return await _call(request, "overview", principal, refresh=refresh)


@router.get("/program")
async def program(
    request: Request,
    principal: Annotated[Principal, Depends(require_authenticated)],
    refresh: bool = False,
) -> dict:
    return await _call(request, "program", principal, refresh=refresh)


@router.get("/courses")
async def courses(
    request: Request,
    principal: Annotated[Principal, Depends(require_authenticated)],
    refresh: bool = False,
) -> dict:
    return await _call(request, "courses", principal, refresh=refresh)


@router.get("/schedule")
async def schedule(
    request: Request,
    principal: Annotated[Principal, Depends(require_authenticated)],
    refresh: bool = False,
) -> dict:
    return await _call(request, "schedule", principal, refresh=refresh)


@router.get("/young")
async def young(
    principal: Annotated[Principal, Depends(require_authenticated)],
    refresh: bool = False,
) -> dict:
    from xiaowo_web.academic.young import young_overview

    from services.personal_resource_cache import CacheInvalidated, refresh_resources
    from xiaowo_web.errors import ApiError
    try:
        with refresh_resources(refresh):
            return await asyncio.to_thread(young_overview, principal)
    except CacheInvalidated:
        raise ApiError(409, "DATA_REFRESH_CANCELLED", "缓存删除已取消本次同步，请重新刷新。") from None
