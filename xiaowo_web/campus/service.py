"""Curated official links and public activity data with explicit provenance."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import yaml

from xiaowo_web.settings import PROJECT_ROOT


class CampusService:
    def __init__(self, activity_provider: Callable[..., dict[str, Any]] | None = None) -> None:
        self._activity_provider = activity_provider
        self._links: list[dict[str, Any]] | None = None

    def services(self, query: str = "", category: str = "") -> dict[str, Any]:
        links = self._load_links()
        needle = query.strip().casefold()
        category = category.strip()
        items = []
        for item in links:
            if category and item.get("category") != category:
                continue
            haystack = " ".join(
                [
                    str(item.get("name") or ""),
                    str(item.get("description") or ""),
                    " ".join(str(value) for value in item.get("scene") or []),
                ]
            ).casefold()
            if needle and needle not in haystack:
                continue
            priority = item.get("priority")
            items.append({
                "name": item.get("name") or "",
                "url": item.get("url") or "",
                "description": item.get("description") or "",
                "category": item.get("category") or "",
                "featured": item.get("featured") is True,
                "priority": priority if isinstance(priority, int) and priority > 0 else None,
                "third_party": item.get("third_party") is True,
                "contributor": str(item.get("contributor") or ""),
            })
        categories = list(dict.fromkeys(
            str(item.get("category") or "") for item in links if item.get("category")
        ))
        return {
            "items": items,
            "categories": categories,
            "source": {"kind": "curated_config", "label": "仓库审核官方入口", "stale": False},
        }

    def activities(self, query: str = "", category: str = "", limit: int = 12,
                   time_window: str = "", student_id: str = "") -> dict[str, Any]:
        if self._activity_provider is not None:
            result = self._activity_provider(
                keyword=query,
                category=category,
                time_window=time_window,
                limit=limit,
                student_id=student_id,
            )
        else:
            from tools.activity_tools import browse_activities
            result = browse_activities(keyword=query, category=category, time_window=time_window,
                                       limit=limit, student_id=student_id)
        if result.get("error"):
            return {
                "items": [],
                "source": {"kind": "unavailable", "label": "青春科大暂不可用", "stale": False},
                "limitations": [str(result["error"])],
            }
        source_text = str(result.get("source") or "")
        stale = "缓存" in source_text or "快照" in source_text
        # 前端 CampusActivity 契约：start_time/end_time/deadline/location（2026-09-02
        # 对齐；此前 API 直透 start/end/apply_end/place 导致卡片时间/地点恒显示"待核验"）
        items = []
        for a in (result.get("activities") or []):
            items.append({
                "id": a.get("id") or (a.get("name") or ""),
                "title": a.get("name") or "",
                "name": a.get("name") or "",
                "category": a.get("category") or "",
                # Five-education module comes from Young, independently of project type.
                "module": a.get("module"),
                "description": str(a.get("description") or "")[:600],
                "location": a.get("place") or "",
                "start_time": a.get("start") or None,
                "end_time": a.get("end") or None,
                "deadline": a.get("apply_end") or None,
                "organizer": a.get("organizer") or "",
                "contact": a.get("contact") or "",
                "form": a.get("form") or "",
            })
        return {
            "schema_version": 1,
            "scope": "account",
            "owner": result.get("owner") or {"student_id": student_id},
            # Filtered/today/top-N lists cannot replace the full account snapshot.
            "complete": not (query or category or time_window) and limit == 0 and len(items) == int(result.get("total_enrolment", len(items))),
            "items": items,
            "count": len(items),
            # 平台报名中活动总数（本次返回可能是其子集，limit=0 时为全量）
            "total": int(result.get("total_enrolment") or len(items)),
            "fetched_at": result.get("fetched_at"),
            "source": {
                "kind": "young_snapshot" if stale else "young_live",
                "label": source_text or "青春科大公开活动",
                "stale": stale,
            },
            "limitations": (["活动来自历史快照，请在报名前前往官方页面核验。"] if stale else []),
        }

    def activity_detail(self, activity_id: str, student_id: str) -> dict[str, Any]:
        from datetime import datetime, timezone
        from services.personal_resource_cache import current_cache, connection_generation
        from services.young_session import YoungSessionError
        from tools.activity_tools import _fetch_enrolment_cached, _young_service, _plain_text
        from xiaowo_web.errors import ApiError
        try:
            service = _young_service()
            if service is None or service.student_id != student_id:
                raise ApiError(409, "YOUNG_AUTH_REQUIRED", "请先连接学校账号。")
            rows, _ = _fetch_enrolment_cached()
            if not any(str(row.id) == activity_id for row in rows):
                raise ApiError(404, "ACTIVITY_NOT_FOUND", "该活动已不在当前可报名列表中，请刷新后再试。")
            def load():
                raw = service.fetch_item_detail(activity_id)
                service.check_access()
                if not isinstance(raw, dict):
                    raise YoungSessionError("YOUNG_UNAVAILABLE", "活动详情暂不可用。")
                values = {"location": raw.get("placeInfo"), "description": raw.get("baseContent") or raw.get("conceive"),
                          "form": raw.get("formName") or raw.get("form_dictText"),
                          "organizer": raw.get("businessDeptName"),
                          "contact": " ".join(str(raw.get(key) or "").strip() for key in ("linkMan", "tel")).strip()}
                return {key: _plain_text(value)[:12000] for key, value in values.items() if isinstance(value, (str, int)) and str(value).strip()}
            cache = current_cache()
            value = cache.fetch(student_id, connection_generation(service.client), "young_activity_detail", activity_id,
                                load, freshness=900, source="young", fallback_on_error=lambda exc: isinstance(exc, YoungSessionError)
                                and exc.code not in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH"}) if cache else None
            item = value["data"] if value else load()
            service.check_access()
            stamp = datetime.fromtimestamp(value["fetched_at"], timezone.utc) if value else datetime.now(timezone.utc)
            return {"item": {"id": activity_id, **item}, "owner": {"student_id": student_id},
                    "fetched_at": stamp.isoformat().replace("+00:00", "Z"), "stale": bool(value and value["stale"])}
        except YoungSessionError as exc:
            raise ApiError(409 if exc.code in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH"} else 503,
                           exc.code, exc.message) from None

    def _load_links(self) -> list[dict[str, Any]]:
        if self._links is None:
            path = PROJECT_ROOT / "config" / "links.yaml"
            payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            links = payload.get("links") or []
            self._links = [dict(item) for item in links if isinstance(item, dict)]
        return self._links
