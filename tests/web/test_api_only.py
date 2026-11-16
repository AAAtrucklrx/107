"""APK-only deployment retires the website without removing mobile services."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.web.helpers import make_settings, parse_sse
from tests.web.test_mobile_auth import client, headers, login, ORIGIN
from tests.web.test_mobile_sessions_v2 import login_v2, rotate
from xiaowo_web.settings import SettingsError


@pytest.fixture
def settings(tmp_path, monkeypatch):
    settings = make_settings(tmp_path, public_origin="https://xiaowa.example", data_key="synthetic-history-key", extra={
        "XIAOWO_API_ONLY": "true",
        "XIAOWO_MOBILE_AUTH_ENABLED": "true",
        "XIAOWO_MOBILE_AUTH_DB_PATH": str(tmp_path / "mobile-auth.db"),
        "XIAOWO_MOBILE_VAULT_KEY": "synthetic-mobile-test-key-at-least-32-bytes",
    })
    # Even a stale website artifact must never become reachable after deployment.
    dist = tmp_path / "frontend" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>retired-website</html>")
    (dist / "assets" / "old.js").write_text("retired-website")
    monkeypatch.setattr("xiaowo_web.main.PROJECT_ROOT", tmp_path)
    return settings


def test_api_only_configuration_requires_mobile_auth(tmp_path):
    with pytest.raises(SettingsError, match="MOBILE_AUTH_ENABLED"):
        make_settings(tmp_path, extra={"XIAOWO_API_ONLY": "true"})
    assert make_settings(tmp_path).api_only is False


@pytest.mark.parametrize("path", ["/", "/academic", "/profile", "/assets/old.js", "/index.html", "/api/docs", "/api/openapi.json"])
def test_website_and_docs_are_not_served_even_if_dist_exists(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert "retired-website" not in response.text
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize(("method", "path", "status"), [
    ("GET", "/api/v1/auth/cas/login", 404),
    ("GET", "/api/v1/auth/cas/callback", 404),
    ("GET", "/api/v1/auth/jw-wiring", 404),
    ("POST", "/api/v1/auth/demo", 404),
    ("POST", "/api/v1/auth/demo/reset", 404),
    # The DELETE endpoint is still needed by mobile logout, so POST is 405.
    ("POST", "/api/v1/auth/sso_cookie", 405),
])
def test_browser_only_auth_endpoints_are_not_registered(client, method, path, status):
    response = client.request(method, path, json={}, headers={"Origin": ORIGIN})
    assert response.status_code == status
    assert "set-cookie" not in response.headers


def test_retired_browser_sessions_cannot_bootstrap_or_restore_identity(client, monkeypatch):
    token, _ = client.app.state.auth_service.create_anonymous()
    client.cookies.set("xiaowo_session", token)
    client.cookies.set("xiaowo_jw", "retired-browser-school-cookie")
    monkeypatch.setattr(client.app.state.auth_service, "resolve", lambda _: pytest.fail("browser auth must not run"))
    monkeypatch.setattr("services.jw_session.client_from_request", lambda _: pytest.fail("browser school cookie must not be unpacked"))
    for method, path in [("GET", "/api/v1/auth/session"), ("POST", "/api/v1/auth/logout"), ("DELETE", "/api/v1/auth/sso_cookie")]:
        response = client.request(method, path, json={})
        assert response.status_code == 401
        assert "set-cookie" not in response.headers
    client.cookies.clear()
    assert client.get("/api/v1/auth/session").status_code == 401


def test_mobile_anonymous_bootstrap_chat_stream_and_cors_remain_available(client):
    response = client.post("/api/v1/auth/mobile/bootstrap", headers={"Origin": ORIGIN}, json={})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "set-cookie" not in response.headers
    auth = headers(response.json()["access_token"])
    assert client.get("/api/v1/auth/session", headers=auth).json()["principal"]["authenticated"] is False
    assert client.get("/api/v1/academic/courses", headers=auth).status_code == 401
    run = client.post("/api/v1/chat/runs", headers=auth, json={"question": "校园有哪些服务？", "mode": "local"})
    assert run.status_code == 200
    stream = client.get("/api/v1" + run.json()["events_url"], headers=auth)
    assert stream.status_code == 200
    assert parse_sse(stream.text)[-1]["type"] == "answer.completed"
    wrong_origin = client.post("/api/v1/auth/mobile/bootstrap", headers={"Origin": "https://xiaowa.example"}, json={})
    assert wrong_origin.status_code == 403


def test_mobile_personal_apis_history_refresh_and_data_deletion_remain_available(client, monkeypatch):
    bundle = login_v2(client)
    auth = headers(bundle["access_token"])
    # School responses are synthetic; actual API ownership/dependencies/storage run.
    client.app.state.academic_service = SimpleNamespace(**{
        name: lambda principal: {"items": [], "source": {"type": "synthetic-school"}}
        for name in ("overview", "program", "courses", "schedule")
    })
    monkeypatch.setattr("xiaowo_web.academic.young.young_overview", lambda principal: {"items": []})
    for path in ("overview", "program", "courses", "schedule", "young"):
        response = client.get("/api/v1/academic/" + path, headers=auth)
        assert response.status_code == 200
        if path != "young":
            assert response.json()["owner"]["student_id"] == "PB26000001"
    created = client.post("/api/v1/conversations", headers=auth, json={"title": "APK-only synthetic history"})
    assert created.status_code == 200
    cid = created.json()["conversation_id"]
    assert client.get("/api/v1/conversations", headers=auth).json()["items"][0]["conversation_id"] == cid
    assert client.delete("/api/v1/conversations/" + cid, headers=auth).status_code == 200
    assert client.get("/api/v1/data/cache", headers=auth).status_code == 200
    assert client.delete("/api/v1/data/cache", headers=auth).status_code == 200
    assert client.delete("/api/v1/data/preferences", headers=auth).status_code == 200
    refreshed = rotate(client, bundle)
    assert refreshed.status_code == 200
    assert client.get("/api/v1/auth/mobile/session", headers=headers(refreshed.json()["access_token"])).status_code == 200


def test_mobile_upgrade_connections_and_logout_remain_available(client):
    token = login(client)
    upgraded = client.post("/api/v1/auth/mobile/upgrade", headers=headers(token), json={"request_id": "synthetic-upgrade-001"})
    assert upgraded.status_code == 200
    auth = headers(upgraded.json()["access_token"])
    assert client.post("/api/v1/auth/mobile/connections/check", headers=auth, json={}).status_code == 200
    assert client.delete("/api/v1/auth/sso_cookie", headers=auth).status_code == 200
    assert client.get("/api/v1/auth/mobile/session", headers=auth).status_code == 401
    bundle = login_v2(client)
    assert client.post("/api/v1/auth/logout", headers=headers(bundle["access_token"]), json={}).status_code == 200
    assert rotate(client, bundle).status_code == 401


def test_health_and_public_campus_service_remain_available_without_browser_session(client):
    client.app.state.campus_service.services = lambda query, category: {"items": []}
    for path in ("/health/live", "/health/ready", "/config/public", "/campus/services"):
        response = client.get("/api/v1" + path)
        assert response.status_code == 200
        assert "set-cookie" not in response.headers
