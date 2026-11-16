"""Synthetic current-account Young data: no shared token, snapshot or school traffic."""
from __future__ import annotations

import base64
import json
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests
from Crypto.Cipher import AES
from fastapi.testclient import TestClient

from services.cas_client import CASClient
from tests.web.helpers import ImmediateRunner, bootstrap, make_settings, mutation_headers
from tests.web.test_mobile_auth import CHALLENGE, ORIGIN, VERIFIER, headers
from xiaowo_web.main import create_app

SERVICE = "https://young.ustc.edu.cn/login/sc-wisdom-group-learning/"
PATH = "/api/v1/academic/young"


@pytest.fixture
def young_api(tmp_path, monkeypatch):
    faults, calls = {}, []
    tokens = {owner: "synthetic-" + owner + "-" * 48 for owner in ("A", "B")}
    settings = make_settings(tmp_path, mode="demo", public_origin="http://127.0.0.1:8000",
                             data_key="synthetic-personal-history-key", extra={
        "XIAOWO_MOBILE_AUTH_ENABLED": "true",
        "XIAOWO_MOBILE_DEBUG_LOOPBACK": "true",
        "XIAOWO_MOBILE_AUTH_DB_PATH": str(tmp_path / "mobile.db"),
        "XIAOWO_MOBILE_VAULT_KEY": "synthetic-mobile-key-with-32-characters",
    })
    monkeypatch.setattr(CASClient, "probe_jw_session", lambda self: True)
    def identity(client):
        owner = next(c.value for c in client.session.cookies if c.name == "SOURCEID_TGC")
        client._student_data_id = 101 if owner == "A" else 102
        return {"student_id": "TEST-" + owner, "name": "合成同学"}
    monkeypatch.setattr("services.jw_session.identity_for_client", identity)

    def send(session, request, **kwargs):
        parsed = urlsplit(request.url)
        owner = next(c.value for c in session.cookies if c.name == "SOURCEID_TGC")
        path = parsed.path.split("wisdom-group-learning-bg")[-1]
        calls.append((owner, path))
        assert kwargs.get("allow_redirects") is False
        result = requests.Response()
        result.status_code, result.url, result.request = 200, request.url, request
        if parsed.hostname == "passport.ustc.edu.cn":
            result.status_code = 302
            result.headers["Location"] = "https://id.ustc.edu.cn/cas/login?" + urlencode({"service": SERVICE})
            return result
        if parsed.hostname == "id.ustc.edu.cn":
            if faults.get("challenge"):
                result._content = b"school login required"
                return result
            result.status_code = 302
            result.headers["Location"] = SERVICE + "?ticket=synthetic-ticket"
            return result
        assert parsed.hostname == "young.ustc.edu.cn"
        if path == "/cas/client/checkSsoLogin":
            payload = {"token": tokens[owner], "userInfo": {"username": "TEST-" + owner}}
        else:
            assert request.headers["X-Access-Token"] == tokens[owner]
            assert "X-Access-Token" not in session.headers
            query = parse_qs(parsed.query)
            cipher = AES.new(tokens[owner][-16:].encode(), AES.MODE_CBC, iv=tokens[owner][-32:-16].encode())
            params = json.loads(cipher.decrypt(base64.b64decode(query["requestParams"][0])).rstrip(b"\x00"))
            if faults.get("revoke_at") == path:
                faults["revoke"]()
            if faults.get("fail_path") == path:
                raise requests.Timeout("upstream-private-body-must-not-escape")
            if faults.get("auth_path") == path:
                result.status_code = 403
                return result
            if faults.get("raw_path") == path:
                result._content = json.dumps(faults["raw_response"]).encode()
                return result
            if path == "/paramdesign/scMyInfo/info":
                payload = {
                    "username": faults.get("profile_username", "TEST-" + owner),
                    "periodTotal": "13.5", "periodVirtue": "1.5", "periodWisdom": None,
                    "periodBody": "NaN", "periodPretty": "-1", "periodWork": True,
                    "recordVirtue": "0.25", "recordWisdom": "Infinity",
                    "tel": "private-phone", "token": "private-token", "deptTree": {"private": True},
                }
            elif path == "/paramdesign/scMyLabel/allLabel":
                payload = [{"labelId": "label-" + owner, "createTime": "2026-10-01", "secret": "private-label"}]
                if faults.get("malformed_labels"):
                    payload = {"unexpected": "private-label"}
            elif path == "/paramdesign/scLabel/queryListLabel":
                payload = [{"id": "label-" + owner, "labelName": "兴趣-" + owner}]
            elif path == "/personal/scExperience/tobeInvolvedList":
                assert params["type"] == 0
                assert set(params) == {"type", "pageNo", "pageSize", "_t"}
                page, size = params["pageNo"], params["pageSize"]
                total = faults.get("total", 51)
                start = (page - 1) * size
                if faults.get("repeat_page"):
                    start = 0
                records = [{"id": f"enrol-{owner}-{i}", "itemId": f"item-{i}",
                            "itemName": f"待参与-{owner}-{i}", "st": "2026-11-01 10:00:00",
                            "et": "2026-11-01 12:00:00", "state": 1, "tel": "private-contact"}
                           for i in range(start, min(start + size, total))]
                if faults.get("short_page"):
                    records = records[:1]
                payload = {"records": records, "total": total, "current": 1, "size": 10}
                if faults.get("total_changes") and page == 2:
                    payload["total"] += 1
            else:
                raise AssertionError("unexpected Young endpoint: " + path)
        result._content = json.dumps({"success": True, "result": payload}).encode()
        return result
    monkeypatch.setattr(requests.Session, "send", send)
    def forbidden(*args, **kwargs):
        raise AssertionError("personal data must not use shared legacy data")
    monkeypatch.setattr("services.young_client.YoungService.from_token", forbidden)
    monkeypatch.setattr("services.activity_profile.load_module_hours", forbidden)
    monkeypatch.setattr("services.activity_profile.load_platform_labels", forbidden)
    app = create_app(settings, runner=ImmediateRunner())
    with TestClient(app) as client:
        def login(owner="A"):
            jar = [{"name": "SOURCEID_TGC", "value": owner, "domain": "id.ustc.edu.cn", "path": "/"}]
            grant = client.post("/api/v1/auth/mobile/authorize", headers={"Origin": ORIGIN}, json={
                "cookies": jar, "code_challenge": CHALLENGE, "code_challenge_method": "S256"})
            assert grant.status_code == 200, grant.text
            exchange = client.post("/api/v1/auth/mobile/exchange", headers={"Origin": ORIGIN}, json={
                "code": grant.json()["code"], "code_verifier": VERIFIER})
            assert exchange.status_code == 200, exchange.text
            return exchange.json()["access_token"]
        yield SimpleNamespace(client=client, login=login, faults=faults, calls=calls, app=app)


def test_young_personal_current_account_contract_and_whitelist(young_api):
    token = young_api.login()
    response = young_api.client.get(PATH, headers=headers(token))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema_version"] == 1
    assert body["owner"] == {"student_id": "TEST-A"}
    assert body["source"] == {"kind": "young_live", "label": "青春科大 · 本人数据", "stale": False}
    assert datetime.fromisoformat(body["fetched_at"].replace("Z", "+00:00")).utcoffset().total_seconds() == 0
    assert body["profile"] == {"total_hours": 13.5, "modules": [
        {"key": "virtue", "name": "德", "hours": 1.5, "score": 0.25},
        {"key": "wisdom", "name": "智", "hours": None, "score": None},
        {"key": "body", "name": "体", "hours": None, "score": None},
        {"key": "pretty", "name": "美", "hours": None, "score": None},
        {"key": "work", "name": "劳", "hours": None, "score": None},
    ]}
    assert body["labels"] == [{"id": "label-A", "name": "兴趣-A", "chosen_at": "2026-10-01"}]
    assert len(body["pending_activities"]) == 51
    assert body["pending_activities"][0] == {"id": "enrol-A-0", "item_id": "item-0", "name": "待参与-A-0",
        "start_time": "2026-11-01 10:00:00", "end_time": "2026-11-01 12:00:00", "state": "1"}
    for section in body["sections"].values():
        assert section["status"] == "ok" and section["complete"] is True and section["fetched_at"]
    assert "private-" not in response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert "历史" in "".join(body["limitations"])


def test_young_personal_two_accounts_and_new_requests_do_not_reuse_shared_data(young_api):
    for owner in ("A", "B", "A"):
        token = young_api.login(owner)
        body = young_api.client.get(PATH, headers=headers(token)).json()
        assert body["owner"]["student_id"] == "TEST-" + owner
        assert body["labels"][0]["name"] == "兴趣-" + owner
        assert body["pending_activities"][0]["name"] == "待参与-" + owner + "-0"
    assert len([path for _, path in young_api.calls if path == "/paramdesign/scMyInfo/info"]) == 3


def test_young_personal_anonymous_and_demo_never_query_school(young_api):
    bootstrap(young_api.client)
    response = young_api.client.get(PATH)
    assert response.status_code == 401
    csrf, _ = bootstrap(young_api.client)
    young_api.client.post("/api/v1/auth/demo", headers=mutation_headers(csrf, "http://127.0.0.1:8000"))
    response = young_api.client.get(PATH)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "YOUNG_AUTH_REQUIRED"
    assert young_api.calls == []


@pytest.mark.parametrize("username", ["TEST-B", "", None])
def test_young_personal_profile_identity_mismatch_rejects_every_section(young_api, username):
    young_api.faults["profile_username"] = username
    response = young_api.client.get(PATH, headers=headers(young_api.login()))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "YOUNG_IDENTITY_MISMATCH"
    assert not any("scMyLabel" in path or "tobeInvolvedList" in path for _, path in young_api.calls)


@pytest.mark.parametrize("fault", ["challenge", "auth_path"])
def test_young_reauthentication_does_not_revoke_app_bearer(young_api, fault):
    token = young_api.login()
    young_api.faults[fault] = True if fault == "challenge" else "/paramdesign/scMyInfo/info"
    response = young_api.client.get(PATH, headers=headers(token))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "YOUNG_AUTH_REQUIRED"
    assert young_api.client.get("/api/v1/auth/session", headers=headers(token)).status_code == 200


def test_young_partial_failure_is_marked_not_claimed_empty_success(young_api):
    young_api.faults["fail_path"] = "/paramdesign/scMyLabel/allLabel"
    response = young_api.client.get(PATH, headers=headers(young_api.login()))
    assert response.status_code == 200
    body = response.json()
    assert body["sections"]["labels"] == {"status": "unavailable", "fetched_at": None, "complete": False,
                                            "error": "YOUNG_UNAVAILABLE"}
    assert body["labels"] == []
    assert body["sections"]["profile"]["status"] == "ok"
    assert body["sections"]["pending_activities"]["status"] == "ok"
    assert "private-" not in response.text


@pytest.mark.parametrize("fault", ["repeat_page", "short_page", "total_changes", "malformed_labels"])
def test_young_malformed_or_incomplete_data_never_claims_complete(young_api, fault):
    young_api.faults[fault] = True
    response = young_api.client.get(PATH, headers=headers(young_api.login()))
    assert response.status_code == 200, response.text
    key = "labels" if fault == "malformed_labels" else "pending_activities"
    assert response.json()[key] == []
    assert response.json()["sections"][key]["complete"] is False
    assert response.json()["sections"][key]["status"] == "unavailable"


def test_young_verified_empty_pending_list_is_complete(young_api):
    young_api.faults["total"] = 0
    response = young_api.client.get(PATH, headers=headers(young_api.login()))
    assert response.status_code == 200
    assert response.json()["pending_activities"] == []
    assert response.json()["sections"]["pending_activities"]["complete"] is True


def test_young_revocation_during_fetch_returns_app_401_not_personal_data(young_api):
    token = young_api.login()
    young_api.faults.update(revoke_at="/paramdesign/scMyLabel/allLabel",
                           revoke=lambda: young_api.app.state.mobile_auth.revoke(token))
    response = young_api.client.get(PATH, headers=headers(token))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"
    assert "profile" not in response.json()


def test_young_pending_upper_bound_never_silently_truncates(young_api):
    young_api.faults["total"] = 1001
    response = young_api.client.get(PATH, headers=headers(young_api.login()))
    assert response.status_code == 200
    assert response.json()["pending_activities"] == []
    assert response.json()["sections"]["pending_activities"]["complete"] is False
    assert len([path for _, path in young_api.calls if path.endswith("tobeInvolvedList")]) == 1


def test_young_overall_deadline_covers_all_personal_sections(young_api, monkeypatch):
    import services.young_session as module
    monkeypatch.setattr(module, "monotonic", lambda: 31.0 if any(
        path == "/paramdesign/scMyInfo/info" for _, path in young_api.calls) else 0.0)
    response = young_api.client.get(PATH, headers=headers(young_api.login()))
    assert response.status_code == 200
    assert all(section["error"] == "YOUNG_TIMEOUT" for section in response.json()["sections"].values())
    assert not any("scMyLabel" in path or "tobeInvolvedList" in path for _, path in young_api.calls)


def test_young_personal_provider_does_not_allow_management_list(young_api):
    from services.young_session import YoungSessionError, young_for_client
    client = CASClient()
    client._logged_in, client._student_id = True, "TEST-A"
    client.session.cookies.set("SOURCEID_TGC", "A", domain="id.ustc.edu.cn", path="/")
    try:
        service = young_for_client(client)
        assert service.fetch_my_profile()["username"] == "TEST-A"
        calls_before = len(young_api.calls)
        with pytest.raises(YoungSessionError):
            service._get_provider()._get("/personal/scExperience/list", {"type": 1})
        assert len(young_api.calls) == calls_before
    finally:
        client.session.close()


def test_young_principal_client_mismatch_cannot_read_another_account(young_api):
    from services.jw_session import reset_client, set_client
    from xiaowo_web.academic.young import young_overview
    from xiaowo_web.auth.models import Principal
    from xiaowo_web.errors import ApiError
    client = CASClient()
    client._logged_in, client._student_id = True, "TEST-A"
    context = set_client(client)
    try:
        with pytest.raises(ApiError) as error:
            young_overview(Principal("TEST-B", "cas", {"id": "TEST-B"}, False, "test"))
        assert error.value.status_code == 409
        assert not young_api.calls
    finally:
        reset_client(context)
        client.session.close()


@pytest.mark.parametrize("resource", ["overview", "program", "courses", "schedule"])
def test_academic_owner_metadata_is_from_authenticated_principal_not_service_result(young_api, resource):
    def business_result(_principal):
        return {"owner": {"student_id": "OTHER-ACCOUNT"}, "scope": "demo", "schema_version": 999,
                "fetched_at": "2000-01-01T00:00:00Z", "data": "synthetic-business-data"}
    young_api.app.state.academic_service = SimpleNamespace(**{resource: business_result})
    response = young_api.client.get("/api/v1/academic/" + resource, headers=headers(young_api.login()))
    assert response.status_code == 200
    body = response.json()
    assert body["owner"] == {"student_id": "TEST-A"}
    assert body["scope"] == "account"
    assert body["schema_version"] == 1
    assert body["data"] == "synthetic-business-data"
    stamp = datetime.fromisoformat(body["fetched_at"].replace("Z", "+00:00"))
    # Preserve the cached resource's real age instead of extending its client
    # retention whenever a transport envelope is regenerated.
    assert stamp.utcoffset().total_seconds() == 0 and body["fetched_at"] == "2000-01-01T00:00:00Z"


@pytest.mark.parametrize("resource", ["overview", "program", "courses", "schedule"])
def test_academic_owner_metadata_preserves_demo_scope(young_api, resource):
    young_api.app.state.academic_service = SimpleNamespace(**{resource: lambda _principal: {}})
    csrf, _ = bootstrap(young_api.client)
    login = young_api.client.post("/api/v1/auth/demo", headers=mutation_headers(csrf, "http://127.0.0.1:8000"))
    assert login.status_code == 200
    response = young_api.client.get("/api/v1/academic/" + resource)
    assert response.status_code == 200
    assert response.json()["owner"] == {"student_id": login.json()["principal"]["id"]}
    assert response.json()["scope"] == "demo"
    assert response.json()["schema_version"] == 1


@pytest.mark.parametrize("resource", ["overview", "program", "courses", "schedule"])
def test_academic_owner_metadata_never_authorizes_anonymous_reads(young_api, resource):
    def forbidden(_principal):
        raise AssertionError("anonymous request reached personal service")
    young_api.app.state.academic_service = SimpleNamespace(**{resource: forbidden})
    bootstrap(young_api.client)
    response = young_api.client.get("/api/v1/academic/" + resource)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


@pytest.mark.parametrize("body", [
    {"success": False, "message": "private-business-error"},
    ["private-malformed-response"],
    None,
    {"result": {"message": "private-missing-success"}},
    {"success": False, "message": "private-error mentioning Token失效 is not the exact code"},
])
def test_young_business_and_malformed_responses_preserve_other_personal_sections(young_api, body):
    young_api.faults.update(raw_path="/paramdesign/scMyLabel/allLabel", raw_response=body)
    response = young_api.client.get(PATH, headers=headers(young_api.login()))
    assert response.status_code == 200, response.text
    sections = response.json()["sections"]
    assert sections["labels"] == {"status": "unavailable", "fetched_at": None,
                                  "complete": False, "error": "YOUNG_UNAVAILABLE"}
    assert sections["profile"]["status"] == "ok"
    assert sections["pending_activities"]["status"] == "ok"
    assert len([path for _, path in young_api.calls if path == "/cas/client/checkSsoLogin"]) == 1
    assert "private-" not in response.text


def test_young_exact_known_token_expiry_requires_young_login_without_revoking_app(young_api):
    token = young_api.login()
    young_api.faults.update(raw_path="/paramdesign/scMyLabel/allLabel",
                           raw_response={"success": False, "message": "Token失效"})
    response = young_api.client.get(PATH, headers=headers(token))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "YOUNG_AUTH_REQUIRED"
    assert young_api.client.get("/api/v1/auth/session", headers=headers(token)).status_code == 200
    assert not any(path.endswith("tobeInvolvedList") for _, path in young_api.calls)
