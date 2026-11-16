"""Synthetic Young SSO, isolation, revocation and complete-pagination contracts."""
from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests

from services.cas_client import CASClient
from services.jw_session import reset_client, set_client
from services.young_client import EncryptedHttpProvider, YoungActivity
from tools import activity_tools


SERVICE = "https://young.ustc.edu.cn/login/sc-wisdom-group-learning/"


def response(request, *, status=200, payload=None, location=None):
    result = requests.Response()
    result.status_code = status
    result.url = request.url
    result.request = request
    result._content = json.dumps(payload or {}).encode()
    if location:
        result.headers["Location"] = location
    return result


@pytest.fixture
def school(monkeypatch):
    clients = []
    calls = []
    faults = {}
    tokens = {"A": "synthetic-A-" * 6, "B": "synthetic-B-" * 6}
    def client(name="A"):
        value = CASClient()
        value._logged_in = True
        value._student_id = "TEST-" + name
        value._student_data_id = 100 if name == "A" else 200
        value.session.cookies.set("SOURCEID_TGC", name, domain="id.ustc.edu.cn", path="/")
        clients.append(value)
        return value
    def send(session, request, **kwargs):
        parsed = urlsplit(request.url)
        calls.append((parsed.hostname, parsed.path, request.headers.get("X-Access-Token")))
        assert request.method == "GET"
        assert kwargs.get("allow_redirects") is False
        assert request.headers["User-Agent"] == "XiaowaAssistant/1.0"
        assert "X-Access-Token" not in session.headers
        if faults.get("timeout"):
            raise requests.Timeout("private-ticket-or-token-must-not-escape")
        if parsed.hostname == "passport.ustc.edu.cn":
            assert "X-Access-Token" not in request.headers
            return response(request, status=302, location=faults.get("redirect") or (
                "https://id.ustc.edu.cn/cas/login?" + urlencode({"service": SERVICE})))
        if parsed.hostname == "id.ustc.edu.cn":
            if faults.get("challenge"):
                return response(request)
            return response(request, status=302, location=SERVICE + "?ticket=synthetic-ticket")
        assert parsed.hostname == "young.ustc.edu.cn"
        if parsed.path.endswith("/cas/client/checkSsoLogin"):
            assert "X-Access-Token" not in request.headers
            assert set(parse_qs(parsed.query)) == {"_t", "requestParams"}
            owner = next(c.value for c in session.cookies if c.name == "SOURCEID_TGC")
            return response(request, payload={"success": True, "result": {
                "token": tokens[owner], "userInfo": {"username": faults.get("username") or "TEST-" + owner}}})
        token = request.headers.get("X-Access-Token")
        owner = next(name for name, expected in tokens.items() if expected == token)
        if faults.get("api_redirect"):
            return response(request, status=302, location="https://outside.invalid/steal")
        if faults.get("forbidden"):
            return response(request, status=403)
        if faults.get("failed_body"):
            return response(request, payload={"success": False, "message": "private-response"})
        if parsed.path.endswith("/mobile/item/queryItemById"):
            return response(request, payload={"success": True, "result": {"placeInfo": "place-" + owner}})
        assert parsed.path.endswith("/mobile/item/enrolmentList")
        return response(request, payload={"success": True, "result": {
            "records": [{"id": "same-id", "itemName": "activity-" + owner}], "total": 1}})
    monkeypatch.setattr(requests.Session, "send", send)
    yield SimpleNamespace(client=client, calls=calls, faults=faults, tokens=tokens)
    for value in clients:
        value.session.close()


def service(client):
    from services.young_session import young_for_client
    return young_for_client(client)


def test_normal_sso_matches_identity_and_never_persists_token_in_session_headers(school):
    client = school.client()
    svc = service(client)
    acts = svc.fetch_enrolment_activities()
    assert [a.name for a in acts] == ["activity-A"]
    assert "X-Access-Token" not in client.session.headers
    assert len(school.calls) == 4


def test_authenticated_list_and_detail_caches_are_per_client(school, monkeypatch):
    monkeypatch.setattr(activity_tools.time, "sleep", lambda seconds: None)
    for owner in ("A", "B"):
        client = school.client(owner)
        context = set_client(client)
        try:
            first, error = activity_tools._fetch_enrolment_cached()
            assert not error and first[0].name == "activity-" + owner
            second, _ = activity_tools._fetch_enrolment_cached()
            assert second[0].name == "activity-" + owner
            enriched = activity_tools._enrich_places([YoungActivity(id="same-id")], gap=0)
            assert enriched[0].place_info == "place-" + owner
            cached = activity_tools._enrich_places([YoungActivity(id="same-id")], gap=0)
            assert cached[0].place_info == "place-" + owner
        finally:
            reset_client(context)
    assert len([call for call in school.calls if call[1].endswith("enrolmentList")]) == 2
    assert len([call for call in school.calls if call[1].endswith("queryItemById")]) == 2


def test_revocation_blocks_activity_and_detail_cache_access(school):
    from services.young_session import YoungSessionError
    client = school.client()
    revoked = [False]
    def guard():
        if revoked[0]:
            raise PermissionError("private-revoked-session")
    client.session._xiaowo_access_guard = guard
    context = set_client(client)
    try:
        activity_tools._fetch_enrolment_cached()
        activity_tools._enrich_places([YoungActivity(id="same-id")], gap=0)
        revoked[0] = True
        with pytest.raises(YoungSessionError):
            activity_tools._fetch_enrolment_cached()
        with pytest.raises(YoungSessionError):
            activity_tools._enrich_places([YoungActivity(id="same-id")], gap=0)
    finally:
        reset_client(context)


@pytest.mark.parametrize("fault,value", [
    ("challenge", True), ("username", "TEST-OTHER"), ("timeout", True),
    ("forbidden", True), ("api_redirect", True), ("failed_body", True),
])
def test_authentication_or_http_failure_is_safe_and_never_falls_back_to_other_user(school, fault, value):
    from services.young_session import YoungSessionError
    school.faults[fault] = value
    client = school.client()
    with pytest.raises(YoungSessionError) as failure:
        service(client).fetch_enrolment_activities()
    assert "private" not in str(failure.value)
    assert "synthetic" not in str(failure.value)
    assert not any(host == "outside.invalid" for host, _, _ in school.calls)


@pytest.mark.parametrize("redirect", [
    "http://id.ustc.edu.cn/cas/login", "https://id.ustc.edu.cn/cas/logout",
    "https://id.ustc.edu.cn/cas/login?service=https://outside.invalid/",
    "https://young.ustc.edu.cn/login/sc-wisdom-group-learning/?ticket=a&ticket=b",
    "https://outside.invalid/?ticket=secret", "https://id.ustc.edu.cn:8443/cas/login",
])
def test_sso_rejects_unobserved_or_unsafe_redirect_before_request(school, redirect):
    from services.young_session import YoungSessionError
    school.faults["redirect"] = redirect
    with pytest.raises(YoungSessionError):
        service(school.client()).fetch_enrolment_activities()
    assert len(school.calls) == 1


def test_anonymous_context_does_not_inherit_personal_cache(school, monkeypatch):
    context = set_client(school.client())
    try:
        activity_tools._fetch_enrolment_cached()
    finally:
        reset_client(context)
    monkeypatch.setattr(activity_tools, "_cache", {"acts": [YoungActivity(name="public")],
                                                  "ts": activity_tools.time.time(), "err": "旧快照"})
    context = set_client(None)
    try:
        result = activity_tools.query_activities.invoke({})
        assert result["outcome"] == "auth_required"
        assert result["scope"] == "account"
        assert "public" not in str(result)
    finally:
        reset_client(context)


def test_authenticated_failure_does_not_return_global_admin_snapshot(school, monkeypatch):
    school.faults["challenge"] = True
    monkeypatch.setattr(activity_tools, "_cache", {"acts": [YoungActivity(name="other-account")],
                                                  "ts": activity_tools.time.time(), "err": ""})
    context = set_client(school.client())
    try:
        result = activity_tools.query_activities.invoke({"student_id": "TEST-A"})
        assert result.get("error") and result.get("source") == "unavailable"
        assert "other-account" not in str(result)
    finally:
        reset_client(context)


def test_budget_applies_across_sso_and_activity_requests(school, monkeypatch):
    import services.young_session as module
    clock = [0.0]
    monkeypatch.setattr(module, "monotonic", lambda: clock[0])
    client = school.client()
    original = client.session.get
    def get(*args, **kwargs):
        result = original(*args, **kwargs)
        clock[0] += 16
        return result
    monkeypatch.setattr(client.session, "get", get)
    with pytest.raises(module.YoungSessionError):
        service(client).fetch_enrolment_activities()
    assert len(school.calls) == 2


@pytest.mark.parametrize("pages", [
    [{"records": [{"id": "1"}, {"id": "2"}], "total": 3}, {"records": [], "total": 3}],
    [{"records": [{"id": "1"}, {"id": "2"}], "total": 3}, {"records": [{"id": "2"}], "total": 3}],
    [{"records": [{"id": "1"}, {"id": "2"}], "total": 3}, {"records": [{"id": "3"}], "total": 4}],
    [{"records": [{"id": "1"}, {"id": "2"}], "total": 100}],
])
def test_provider_does_not_silently_claim_incomplete_pagination(monkeypatch, pages):
    provider = EncryptedHttpProvider("x" * 64)
    provider.MAX_PAGES = 2
    results = iter(pages)
    monkeypatch.setattr(provider, "_get", lambda *args: {"success": True, "result": next(results)})
    with pytest.raises(RuntimeError):
        provider.fetch_enrolment_activities(page_size=2)


def test_provider_complete_page_count_and_zero_results(monkeypatch):
    provider = EncryptedHttpProvider("x" * 64)
    results = iter([
        {"records": [{"id": "1"}, {"id": "2"}], "total": 3},
        {"records": [{"id": "3"}], "total": 3},
    ])
    monkeypatch.setattr(provider, "_get", lambda *args: {"success": True, "result": next(results)})
    assert len(provider.fetch_enrolment_activities(page_size=2)) == 3
    monkeypatch.setattr(provider, "_get", lambda *args: {"success": True, "result": {"records": [], "total": 0}})
    assert provider.fetch_enrolment_activities() == []


def test_provider_uses_records_and_total_when_school_pager_metadata_is_stale(monkeypatch):
    """The real endpoint changes pageNo records but always reports current=1,size=10."""
    provider = EncryptedHttpProvider("x" * 64)
    results = iter([
        {"records": [{"id": "1"}, {"id": "2"}], "total": 3, "current": 1, "size": 10, "pages": 1},
        {"records": [{"id": "3"}], "total": 3, "current": 1, "size": 10, "pages": 1},
    ])
    monkeypatch.setattr(provider, "_get", lambda *args: {"success": True, "result": next(results)})
    assert len(provider.fetch_enrolment_activities(page_size=2)) == 3


def test_legacy_token_http_never_follows_redirects_or_exposes_response_message(monkeypatch):
    import services.young_client as module
    options = []
    def get(url, **kwargs):
        options.append(kwargs)
        return SimpleNamespace(status_code=302, json=lambda: {"message": "private-response"},
                               raise_for_status=lambda: None)
    monkeypatch.setattr(module.requests, "get", get)
    with pytest.raises(RuntimeError) as failure:
        EncryptedHttpProvider("x" * 64)._get("/mobile/item/enrolmentList")
    assert options[0].get("allow_redirects") is False
    assert "private-response" not in str(failure.value)


def test_anonymous_legacy_failure_without_snapshot_is_unavailable(monkeypatch):
    from services.young_client import YoungService

    def unavailable():
        raise requests.ConnectionError("synthetic-private-token")

    monkeypatch.setattr(YoungService, "from_token", lambda token: SimpleNamespace(
        fetch_enrolment_activities=unavailable))
    monkeypatch.setattr(activity_tools, "_cache", {"acts": None, "ts": 0.0, "err": ""})
    monkeypatch.setattr(activity_tools, "_load_snapshot_activities", lambda: ([], ""))
    context = set_client(None)
    try:
        result = activity_tools.query_activities.invoke({})
    finally:
        reset_client(context)
    assert result.get("error")
    assert result["source"] == "unavailable"
    assert not result.get("activities")
    assert "synthetic-private-token" not in str(result)


def test_optional_detail_network_error_logs_class_without_credentials(monkeypatch, caplog):
    from services.young_client import YoungService

    def unavailable(item_id):
        raise requests.ConnectionError("synthetic-private-ticket synthetic-private-token")

    monkeypatch.setattr(YoungService, "from_token", lambda token: SimpleNamespace(
        fetch_item_detail=unavailable))
    monkeypatch.setattr(activity_tools, "_detail_cache", {})
    caplog.set_level(logging.DEBUG, logger=activity_tools.log.name)
    context = set_client(None)
    try:
        acts = activity_tools._enrich_places([YoungActivity(id="synthetic-item")], gap=0)
    finally:
        reset_client(context)
    assert len(acts) == 1 and not acts[0].place_info
    assert "ConnectionError" in caplog.text
    assert "synthetic-private-ticket" not in caplog.text
    assert "synthetic-private-token" not in caplog.text
