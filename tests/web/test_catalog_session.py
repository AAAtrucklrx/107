"""Catalog's off-campus SSO uses only the current, revocable school session."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests

from services.cas_client import CASClient
from services.jw_session import (
    in_thread_context, reset_access_guard, reset_client, set_access_guard, set_client,
)
from services.service_container import ServiceContainer
from tools.api_client import CatalogAPI
from xiaowo_web.errors import ApiError


SERVICE = "https://catalog.ustc.edu.cn/ustc_cas_login?next=https://catalog.ustc.edu.cn/query/classroom"
SEMESTERS = [{"id": 461, "nameZh": "合成学期"}]


class SchoolAdapter(requests.adapters.BaseAdapter):
    """Replace only HTTP transport; keep Requests preparation/cookie/redirect logic."""

    def __init__(self, *, challenge=False, redirect=None, still_denied=False):
        self.calls = []
        self.challenge = challenge
        self.redirect = redirect
        self.still_denied = still_denied

    def send(self, request, **kwargs):
        self.calls.append(request)
        assert kwargs.get("verify", True) is not False
        parsed = urlsplit(request.url)
        status, payload, location, cookie = 200, {}, None, None
        if parsed.path.startswith("/api/teach/"):
            if "catalog_session=" not in request.headers.get("Cookie", "") or self.still_denied:
                status, payload = 401, None
            else:
                payload = SEMESTERS if parsed.path.endswith("semester/list") else {"result": "synthetic"}
        elif parsed.hostname == "passport.ustc.edu.cn":
            assert parse_qs(parsed.query)["service"] == [SERVICE]
            status = 302
            location = self.redirect or "https://id.ustc.edu.cn/cas/login?" + urlencode({"service": SERVICE})
        elif parsed.hostname == "id.ustc.edu.cn":
            assert "SOURCEID_TGC=" in request.headers.get("Cookie", "")
            if self.challenge:
                payload = "<form><input name='password'><input name='sms'></form>"
            else:
                status, location = 302, SERVICE + "&ticket=SYNTHETIC_TICKET"
        elif parsed.path == "/ustc_cas_login":
            status, location = 302, "/query/classroom"
            cookie = "catalog_session=SYNTHETIC_CATALOG; Path=/; Secure; HttpOnly"
        elif parsed.path == "/query/classroom":
            payload = "<html>catalog</html>"
        elif parsed.path == "/api/restricted":
            payload = {"restricted": "catalog_session=" not in request.headers.get("Cookie", "")}
        else:
            pytest.fail("Unexpected HTTP route in Catalog test")
        response = requests.Response()
        response.status_code = status
        response.url = request.url
        response.request = request
        response._content = (json.dumps(payload) if not isinstance(payload, str) else payload).encode()
        response.headers["Content-Type"] = "application/json"
        headers = Message()
        if location:
            response.headers["Location"] = location
        if cookie:
            response.headers["Set-Cookie"] = cookie
            headers.add_header("Set-Cookie", cookie)
        response.raw = SimpleNamespace(_original_response=SimpleNamespace(msg=headers))
        return response

    def close(self):
        pass


@pytest.fixture(autouse=True)
def isolated_container(monkeypatch):
    monkeypatch.setattr(ServiceContainer, "_instance", None)
    original_init = requests.Session.__init__
    def with_adapter(session):
        original_init(session)
        session.mount("https://", SchoolAdapter())
        session.mount("http://", SchoolAdapter())
    monkeypatch.setattr(requests.Session, "__init__", with_adapter)


def school_client(adapter=None, student="SYNTHETIC_A"):
    client = CASClient()
    client._student_id = student
    client._logged_in = True
    client.session.cookies.set("SOURCEID_TGC", "SYNTHETIC_TGC_" + student,
                               domain="id.ustc.edu.cn", path="/cas", secure=True)
    adapter = adapter or SchoolAdapter()
    client.session.mount("https://", adapter)
    return client, adapter


def current_api(client):
    token = set_client(client)
    try:
        return ServiceContainer().catalog_api
    finally:
        reset_client(token)


def test_off_campus_anonymous_401_is_login_required_without_sso():
    session, adapter = requests.Session(), SchoolAdapter()
    session.mount("https://", adapter)
    result = CatalogAPI(session=session).get_timetable("2026-10-27")
    assert result["code"] == "CATALOG_AUTH_REQUIRED"
    assert len(adapter.calls) == 1
    assert adapter.calls[0].headers["User-Agent"] == "XiaowaAssistant/1.0"


def test_current_school_session_authorizes_catalog_and_caches_without_changing_jw_headers():
    client, adapter = school_client()
    original_headers = dict(client.session.headers)
    api = current_api(client)
    assert api.get_semesters() == SEMESTERS
    first_calls = len(adapter.calls)
    assert api.get_semesters() == SEMESTERS
    assert len(adapter.calls) == first_calls
    assert dict(client.session.headers) == original_headers
    assert all(r.headers["User-Agent"] == "XiaowaAssistant/1.0" for r in adapter.calls)
    assert all("SOURCEID_TGC" not in r.headers.get("Cookie", "")
               for r in adapter.calls if urlsplit(r.url).hostname != "id.ustc.edu.cn")
    assert {urlsplit(r.url).hostname for r in adapter.calls} == {
        "catalog.ustc.edu.cn", "id.ustc.edu.cn", "passport.ustc.edu.cn"}


def test_read_only_post_query_retries_after_normal_school_sso():
    client, adapter = school_client()
    result = current_api(client)._post("/api/teach/lesson/infos", {"lessonIds": [1]})
    assert result == {"result": "synthetic"}
    assert [r.method for r in adapter.calls if urlsplit(r.url).path.endswith("/lesson/infos")] == ["POST", "POST"]
    assert all(r.method == "GET" for r in adapter.calls if urlsplit(r.url).hostname != "catalog.ustc.edu.cn")


def test_interactive_school_challenge_is_returned_without_form_submission():
    client, adapter = school_client(SchoolAdapter(challenge=True))
    result = current_api(client).get_timetable("2026-10-27")
    assert result["code"] == "CATALOG_AUTH_REQUIRED"
    assert all(r.method == "GET" for r in adapter.calls)
    assert len(adapter.calls) == 3


@pytest.mark.parametrize("redirect", [
    "http://id.ustc.edu.cn/cas/login", "https://external.invalid/cas/login",
    "https://id.ustc.edu.cn:8443/cas/login", "https://id.ustc.edu.cn@external.invalid/cas/login",
    "https://id.ustc.edu.cn/other", "https://catalog.ustc.edu.cn/api/private",
    "https://id.ustc.edu.cn/cas/login?service=https://external.invalid/callback",
    "https://catalog.ustc.edu.cn/ustc_cas_login?next=https://external.invalid/",
])
def test_auth_redirects_cannot_leave_exact_https_school_routes(redirect):
    client, adapter = school_client(SchoolAdapter(redirect=redirect))
    result = current_api(client).get_timetable("2026-10-27")
    assert result["code"] == "CATALOG_AUTH_UNAVAILABLE"
    assert len(adapter.calls) == 2
    assert redirect not in json.dumps(result)


def test_unsuccessful_authorization_is_attempted_once_per_call():
    client, adapter = school_client(SchoolAdapter(still_denied=True))
    result = current_api(client).get_timetable("2026-10-27")
    assert result["code"] == "CATALOG_AUTH_REQUIRED"
    assert len([r for r in adapter.calls if urlsplit(r.url).hostname == "passport.ustc.edu.cn"]) == 1


def test_two_users_and_explicit_anonymous_context_never_share_catalog_session_or_cache():
    first, _ = school_client(student="SYNTHETIC_A")
    second, _ = school_client(student="SYNTHETIC_B")
    first_api, second_api = current_api(first), current_api(second)
    assert first_api is current_api(first)
    assert first_api is not second_api
    assert first_api._session is first.session
    assert second_api._session is second.session
    assert first_api._cache is not second_api._cache
    container = ServiceContainer()
    container._cas_clients[""] = first
    container._cas_client = first
    anonymous = current_api(None)
    assert anonymous not in (first_api, second_api)
    assert anonymous._session not in (first.session, second.session)
    assert len(anonymous._session.cookies) == 0


def test_revocation_blocks_even_a_retained_catalog_cache_after_parent_context_resets():
    revoked = False
    def guard():
        if revoked:
            raise ApiError(401, "AUTH_REQUIRED", "synthetic session revoked")
    guard_token = set_access_guard(guard)
    try:
        client, adapter = school_client()
        api = current_api(client)
        assert api.get_semesters() == SEMESTERS
    finally:
        reset_access_guard(guard_token)
    count = len(adapter.calls)
    revoked = True
    with pytest.raises(ApiError, match="AUTH_REQUIRED"):
        api.get_semesters()
    assert len(adapter.calls) == count


def test_revocation_between_sso_hops_stops_before_next_school_request():
    client, adapter = school_client()
    def guard():
        if any(urlsplit(r.url).hostname == "passport.ustc.edu.cn" for r in adapter.calls):
            raise ApiError(401, "AUTH_REQUIRED", "synthetic session revoked")
    guard_token = set_access_guard(guard)
    try:
        api = current_api(client)
        with pytest.raises(ApiError, match="AUTH_REQUIRED"):
            api.get_timetable("2026-10-27")
        assert len(adapter.calls) == 2
    finally:
        reset_access_guard(guard_token)


def test_thread_copies_authorize_independently_without_mutating_parent_cookies(monkeypatch):
    original_init = requests.Session.__init__
    def with_adapter(session):
        original_init(session)
        session.mount("https://", SchoolAdapter())
    monkeypatch.setattr(requests.Session, "__init__", with_adapter)
    client, _ = school_client()
    token = set_client(client)
    def invoke():
        api = ServiceContainer().catalog_api
        return api, api.get_semesters()
    try:
        calls = [in_thread_context(invoke), in_thread_context(invoke)]
        with ThreadPoolExecutor(2) as pool:
            results = [f.result() for f in [pool.submit(call) for call in calls]]
    finally:
        reset_client(token)
    assert [r[1] for r in results] == [SEMESTERS, SEMESTERS]
    assert results[0][0]._session is not results[1][0]._session
    assert all(api._session is not client.session for api, _ in results)
    assert not any(c.domain == "catalog.ustc.edu.cn" for c in client.session.cookies)


def test_missing_sso_cookie_reports_login_required_without_attempting_password_login():
    client, adapter = school_client()
    client.session.cookies.clear()
    result = current_api(client).get_timetable("2026-10-27")
    assert result["code"] == "CATALOG_AUTH_REQUIRED"
    assert len(adapter.calls) == 1


def test_authorization_failure_is_not_cached_and_later_school_session_can_recover():
    client, adapter = school_client(SchoolAdapter(challenge=True))
    api = current_api(client)
    assert api.get_semesters()[0]["code"] == "CATALOG_AUTH_REQUIRED"
    adapter.challenge = False
    assert api.get_semesters() == SEMESTERS


def test_successful_catalog_cache_expires(monkeypatch):
    import tools.api_client as module
    now = 1000.0
    monkeypatch.setattr(module.time, "time", lambda: now)
    client, adapter = school_client()
    api = current_api(client)
    assert api.get_semesters() == SEMESTERS
    calls = len(adapter.calls)
    now += api.CACHE_TTL - 1
    assert api.get_semesters() == SEMESTERS
    assert len(adapter.calls) == calls
    now += 2
    assert api.get_semesters() == SEMESTERS
    assert len(adapter.calls) == calls + 1


def test_sso_transport_errors_cannot_expose_cookies_or_ticket_query(monkeypatch, caplog):
    client, adapter = school_client()
    original_send = adapter.send
    def unavailable(request, **kwargs):
        if urlsplit(request.url).hostname == "id.ustc.edu.cn":
            raise requests.ConnectionError("SYNTHETIC_TGC synthetic?ticket=SYNTHETIC_TICKET")
        return original_send(request, **kwargs)
    monkeypatch.setattr(adapter, "send", unavailable)
    result = current_api(client).get_timetable("2026-10-27")
    assert result["code"] == "CATALOG_AUTH_UNAVAILABLE"
    for secret in ("SYNTHETIC_TGC", "SYNTHETIC_TICKET"):
        assert secret not in json.dumps(result) + caplog.text


def test_sso_redirect_loop_is_bounded():
    client, adapter = school_client(SchoolAdapter(redirect="https://passport.ustc.edu.cn/login?" + urlencode({"service": SERVICE})))
    result = current_api(client).get_timetable("2026-10-27")
    assert result["code"] == "CATALOG_AUTH_UNAVAILABLE"
    assert len(adapter.calls) == 9


def test_catalog_api_redirect_is_not_followed(monkeypatch):
    session, adapter = requests.Session(), SchoolAdapter()
    session.mount("https://", adapter)
    original_send = adapter.send
    def redirect(request, **kwargs):
        response = original_send(request, **kwargs)
        response.status_code = 302
        response.headers["Location"] = "https://external.invalid/?ticket=SYNTHETIC_TICKET"
        return response
    monkeypatch.setattr(adapter, "send", redirect)
    result = CatalogAPI(session=session).get_timetable("2026-10-27")
    assert result["code"] == "CATALOG_UNAVAILABLE"
    assert len(adapter.calls) == 1
    assert "SYNTHETIC_TICKET" not in json.dumps(result)


def test_anonymous_on_campus_success_does_not_need_authentication():
    session, adapter = requests.Session(), SchoolAdapter()
    session.mount("https://", adapter)
    # The transport's cookie models its public/on-campus access response.
    session.cookies.set("catalog_session", "SYNTHETIC_PUBLIC", domain="catalog.ustc.edu.cn", secure=True)
    assert CatalogAPI(session=session).get_semesters() == SEMESTERS
    assert len(adapter.calls) == 1
