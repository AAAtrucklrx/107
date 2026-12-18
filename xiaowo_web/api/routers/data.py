"""Independent account cache and explicit-preference deletion controls."""
from typing import Annotated
from fastapi import APIRouter, Depends, Request
from xiaowo_web.api.dependencies import require_authenticated, require_mutation
from xiaowo_web.auth.models import Principal
from xiaowo_web.errors import ApiError
from services.personal_resource_cache import HARD_TTL_SECONDS, current_cache

router = APIRouter(prefix="/data", tags=["data"])


def _owner(principal):
    if not principal.is_authenticated:
        raise ApiError(401, "AUTH_REQUIRED", "请先登录账号。")
    return principal.principal_id if principal.auth_mode == "cas" else "demo:" + principal.session_key


def _cache(request):
    return getattr(request.app.state, "personal_cache", None) or current_cache()


@router.get("/cache")
async def describe_cache(request: Request, principal: Annotated[Principal, Depends(require_authenticated)]) -> dict:
    cache = _cache(request)
    resources = cache.describe(_owner(principal)) if cache else []
    return {"resources": [row for row in resources if row["resource"] not in {"activity_preferences", "activity_interactions"}],
            "retention_seconds": HARD_TTL_SECONDS}


@router.delete("/cache")
async def delete_cache(request: Request, principal: Annotated[Principal, Depends(require_mutation)]) -> dict:
    cache = _cache(request)
    # Deletion epochs invalidate school requests already in flight. Login,
    # explicit preferences, manual schedules and chat history are independent.
    return cache.delete_owner(_owner(principal)) if cache else {"deleted": 0, "generation": 0}


@router.delete("/preferences")
async def delete_preferences(request: Request, principal: Annotated[Principal, Depends(require_mutation)]) -> dict:
    cache = _cache(request)
    return cache.delete_owner(_owner(principal), preferences_only=True) if cache else {"deleted": 0, "generation": 0}


@router.delete("/memory")
async def delete_memory(request: Request, principal: Annotated[Principal, Depends(require_mutation)]) -> dict:
    owner = _owner(principal)
    cache = _cache(request)
    return {"deleted": cache.forget_memory(owner) if cache else 0}
