"""Personal cache, explicit preferences and chat history are independent."""
from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient
from services.personal_resource_cache import PersonalResourceCache
from xiaowo_web.api.dependencies import require_authenticated, require_mutation
from xiaowo_web.api.routers.data import router
from xiaowo_web.auth.models import Principal


def test_server_cache_delete_preserves_preferences_and_other_accounts(tmp_path):
    cache = PersonalResourceCache(tmp_path / "cache.db", "synthetic-key")
    for owner in ("A", "B"):
        cache.put(owner, "connection", "grades", "all", ["SYNTHETIC-GRADE"])
        cache.put(owner, "connection", "activity_interactions", "all", [{"action": "favorited"}])
    principal = Principal("A", "cas", {"id": "A"}, False, "device-a")
    app = FastAPI()
    app.state.personal_cache = cache
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[require_authenticated] = lambda: principal
    app.dependency_overrides[require_mutation] = lambda: principal
    with TestClient(app) as client:
        assert client.get("/api/v1/data/cache").json()["retention_seconds"] == 86400
        response = client.delete("/api/v1/data/cache")
        assert response.json() == {"deleted": 1, "generation": 1}
        assert cache.get("A", "connection", "grades", "all") is None
        assert cache.get("A", "connection", "activity_interactions", "all") is not None
        assert cache.get("B", "connection", "grades", "all") is not None
        assert client.delete("/api/v1/data/preferences").json()["deleted"] == 1
        assert cache.get("B", "connection", "activity_interactions", "all") is not None
