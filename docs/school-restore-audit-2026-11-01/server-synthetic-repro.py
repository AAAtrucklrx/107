"""Audit-only synthetic regressions; no school traffic and no live data."""
from types import SimpleNamespace
import pytest
from tests.web.test_mobile_auth import settings, client, headers
from tests.web.test_mobile_sessions_v2 import login_v2


def test_domain_dot_cookie_rotation_rejected_by_connection_check(client, monkeypatch):
    from services.cas_client import CASClient
    value = login_v2(client)
    service = client.app.state.mobile_auth
    before = service.resolve_with_payload(value['access_token'])[1]
    def rotated(self):
        self.session.cookies.set('SESSION', 'synthetic-rotated', domain='.jw.ustc.edu.cn', path='/')
        return True
    monkeypatch.setattr(CASClient, 'probe_jw_session', rotated)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 400
    assert response.json()['error']['code'] == 'INVALID_COOKIES'
    assert service.resolve_with_payload(value['access_token'])[1]['cookies'] == before['cookies']


def test_independent_young_status_update_drops_fresh_jw_rotation(client):
    from services.jw_session import client_from_verified_payload, mark_connection
    from xiaowo_web.auth.mobile_connections import attach_connection_reporter
    value = login_v2(client)
    service = client.app.state.mobile_auth
    payload = service.resolve_with_payload(value['access_token'])[1]
    young = client_from_verified_payload(payload)
    jw = client_from_verified_payload(payload)
    for c in (young, jw):
        attach_connection_reporter(c, service, value['access_token'], payload)
    try:
        mark_connection(young, 'young', 'connected')
        young._xiaowo_connection_report(young)
        jw.session.cookies.set('SESSION', 'synthetic-fresh-rotated', domain='jw.ustc.edu.cn', path='/')
        jw._xiaowo_connection_report(jw)
        saved = service.resolve_with_payload(value['access_token'])[1]
        assert saved['connections']['young']['status'] == 'connected'
        assert saved['cookies'] == payload['cookies']
    finally:
        young.session.close()
        jw.session.close()


def test_reconnect_redirect_limit_is_misclassified_as_expiry(client, monkeypatch):
    from services.cas_client import CASClient
    value = login_v2(client)
    monkeypatch.setattr(CASClient, 'probe_jw_session', lambda self: False)
    calls = []
    def looping(self, url, **kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=302, headers={'Location': url})
    import requests
    monkeypatch.setattr(requests.Session, 'get', looping)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 200
    assert len(calls) == 8
    assert response.json()['connections']['jw']['status'] == 'reconnect_required'
    assert response.json()['principal']['authenticated'] is True


def test_failed_check_preserves_cookie_jar(client, monkeypatch):
    from services.cas_client import CASClient
    value = login_v2(client)
    service = client.app.state.mobile_auth
    before = service.resolve_with_payload(value['access_token'])[1]['cookies']
    monkeypatch.setattr(CASClient, 'probe_jw_session', lambda self: False)
    monkeypatch.setattr(CASClient, 'reconnect_jw_session', lambda self: False)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 200
    after = service.resolve_with_payload(value['access_token'])[1]
    assert after['connections']['jw']['status'] == 'reconnect_required'
    assert after['cookies'] == before


def test_upgrade_discards_cookie_rotated_by_successful_probe(client, monkeypatch):
    from services.cas_client import CASClient
    from tests.web.test_mobile_auth import login
    legacy = login(client)
    service = client.app.state.mobile_auth
    old = service.resolve_with_payload(legacy)[1]['cookies']
    def rotated(self):
        self.session.cookies.set('SESSION', 'synthetic-upgrade-rotation', domain='jw.ustc.edu.cn', path='/')
        return True
    monkeypatch.setattr(CASClient, 'probe_jw_session', rotated)
    response = client.post('/api/v1/auth/mobile/upgrade', headers=headers(legacy), json={'request_id':'synthetic-upgrade-0001'})
    assert response.status_code == 200
    v2 = response.json()
    assert v2['session']['connections']['jw']['status'] == 'connected'
    saved = service.resolve_with_payload(v2['access_token'])[1]
    assert saved['cookies'] == old
    assert not any(c['value'] == 'synthetic-upgrade-rotation' for c in saved['cookies'])


@pytest.mark.parametrize('unavailable_stage', ['probe', 'reconnect'])
def test_unavailable_check_rotating_cookie_refreshes_connected_timestamp(client, monkeypatch, unavailable_stage):
    from services.cas_client import CASClient
    value = login_v2(client)
    service = client.app.state.mobile_auth
    before = service.resolve_with_payload(value['access_token'])[1]
    check_time = before['connections']['jw']['checked_at'] + 60
    monkeypatch.setattr('xiaowo_web.auth.mobile_sessions.time.time', lambda: check_time)
    def unavailable(self):
        self.session.cookies.set('SESSION', 'synthetic-unavailable-rotation', domain='jw.ustc.edu.cn', path='/')
        self._probe_unavailable = True
        return False
    def expired(self):
        self._probe_unavailable = False
        return False
    monkeypatch.setattr(CASClient, 'probe_jw_session', unavailable if unavailable_stage == 'probe' else expired)
    monkeypatch.setattr(CASClient, 'reconnect_jw_session', unavailable)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 503
    assert response.json()['error']['code'] == 'SCHOOL_UNAVAILABLE'
    saved = service.resolve_with_payload(value['access_token'])[1]
    assert saved['_device_revision'] == before['_device_revision'] + 1
    assert saved['connections']['jw'] == {'status': 'connected', 'checked_at': check_time}
    assert any(c['value'] == 'synthetic-unavailable-rotation' for c in saved['cookies'])
    assert {c['name'] for c in saved['cookies']} == {c['name'] for c in before['cookies']}
