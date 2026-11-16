"""Remembered device sessions, using only synthetic school credentials."""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.web.test_mobile_auth import settings, client, authorize, headers, VERIFIER, ORIGIN, login


def login_v2(client):
    code = authorize(client).json()['code']
    response = client.post('/api/v1/auth/mobile/exchange', headers={'Origin': ORIGIN},
                           json={'code': code, 'code_verifier': VERIFIER, 'session_version': 2})
    assert response.status_code == 200, response.text
    return response.json()


def rotate(client, bundle, request_id='synthetic-request-0001'):
    return client.post('/api/v1/auth/mobile/refresh', headers={'Origin': ORIGIN},
                       json={'refresh_token': bundle['refresh_token'], 'request_id': request_id})


def test_v2_exchange_bounds_and_fast_session_does_not_probe_school(client, monkeypatch):
    from services.cas_client import CASClient
    value = login_v2(client)
    assert 43198 <= value['expires_in'] <= 43200
    assert value['session_version'] == 2
    assert value['session']['principal']['id'] == 'PB26000001'
    assert 89 * 86400 < value['refresh_expires_at'] - time.time() <= 90 * 86400
    assert value['offline_expires_at'] <= value['refresh_expires_at']
    monkeypatch.setattr(CASClient, 'probe_jw_session', lambda self: pytest.fail('fast restore contacted school'))
    restored = client.get('/api/v1/auth/mobile/session', headers=headers(value['access_token']))
    assert restored.status_code == 200
    assert restored.json()['principal']['authenticated'] is True


def test_refresh_rotation_retries_return_identical_pair_and_preserve_account(client):
    value = login_v2(client)
    first = rotate(client, value)
    second = rotate(client, value)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()['refresh_token'] != value['refresh_token']
    assert first.json()['session']['principal'] == value['session']['principal']
    assert first.json()['refresh_expires_at'] == value['refresh_expires_at']


def test_refresh_same_request_concurrency_is_atomic(client):
    value = login_v2(client)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: rotate(client, value), range(4)))
    assert all(r.status_code == 200 for r in responses)
    assert len({r.json()['access_token'] for r in responses}) == 1


def test_refresh_replay_revokes_only_the_replayed_device(client):
    one, two = login_v2(client), login_v2(client)
    next_one = rotate(client, one).json()
    assert rotate(client, one, 'different-request-0002').status_code == 401
    assert client.get('/api/v1/auth/mobile/session', headers=headers(next_one['access_token'])).status_code == 401
    assert client.get('/api/v1/auth/mobile/session', headers=headers(two['access_token'])).status_code == 200


def test_access_expiry_does_not_erase_device_refresh(client):
    value = login_v2(client)
    service = client.app.state.mobile_auth
    with service._connect() as conn:
        conn.execute('UPDATE mobile_access SET expires_at=?', (time.time()-1,))
    service.prune()
    assert client.get('/api/v1/auth/mobile/session', headers=headers(value['access_token'])).status_code == 401
    assert rotate(client, value).status_code == 200


@pytest.mark.parametrize('column', ['absolute_expires_at', 'idle_expires_at'])
def test_device_expiry_cannot_refresh(client, column):
    value = login_v2(client)
    with client.app.state.mobile_auth._connect() as conn:
        conn.execute(f'UPDATE mobile_devices SET {column}=?', (time.time()-1,))
    assert rotate(client, value).status_code == 401


def test_school_expiry_keeps_app_identity_and_device(client, monkeypatch):
    from services.cas_client import CASClient
    value = login_v2(client)
    monkeypatch.setattr(CASClient, 'probe_jw_session', lambda self: False)
    monkeypatch.setattr(CASClient, 'reconnect_jw_session', lambda self: False)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 200
    assert response.json()['connections']['jw']['status'] == 'reconnect_required'
    assert response.json()['principal']['authenticated'] is True
    assert rotate(client, value).status_code == 200


def test_network_probe_failure_does_not_destroy_remembered_session(client, monkeypatch):
    from services.cas_client import CASClient
    value = login_v2(client)
    def failed(self):
        self._probe_unavailable = True
        return False
    monkeypatch.setattr(CASClient, 'probe_jw_session', failed)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 503
    assert client.get('/api/v1/auth/mobile/session', headers=headers(value['access_token'])).status_code == 200


def test_logout_rejects_refresh_and_delayed_idempotent_retry(client):
    value = login_v2(client)
    new = rotate(client, value).json()
    assert client.post('/api/v1/auth/logout', headers=headers(new['access_token']), json={}).status_code == 200
    assert rotate(client, value).status_code == 401
    assert rotate(client, new, 'new-request-000001').status_code == 401


def test_revoke_all_removes_only_current_identity_devices(client):
    one, two = login_v2(client), login_v2(client)
    response = client.post('/api/v1/auth/mobile/revoke-all', headers=headers(one['access_token']), json={})
    assert response.status_code == 200
    assert rotate(client, one).status_code == rotate(client, two).status_code == 401


def test_upgrade_is_idempotent_does_not_upgrade_revoked_or_anonymous(client):
    old = login(client)
    body = {'request_id': 'upgrade-request-001'}
    first = client.post('/api/v1/auth/mobile/upgrade', headers=headers(old), json=body)
    again = client.post('/api/v1/auth/mobile/upgrade', headers=headers(old), json=body)
    assert first.status_code == again.status_code == 200
    assert first.json() == again.json()
    assert client.get('/api/v1/auth/session', headers=headers(old)).status_code == 401
    anon = client.post('/api/v1/auth/mobile/bootstrap', headers={'Origin': ORIGIN}, json={}).json()['access_token']
    assert client.post('/api/v1/auth/mobile/upgrade', headers=headers(anon), json=body).status_code == 401


def test_secrets_and_identity_never_appear_in_mobile_database(client):
    value = login_v2(client)
    new = rotate(client, value).json()
    raw = client.app.state.mobile_auth.path.read_bytes()
    for marker in [value['access_token'], value['refresh_token'], new['refresh_token'], 'synthetic-school-secret', 'PB26000001', '合成同学']:
        assert marker.encode() not in raw


def test_refresh_requires_exact_origin_and_rejects_extra_fields(client):
    value = login_v2(client)
    assert client.post('/api/v1/auth/mobile/refresh', headers={'Origin':'https://evil.example'},
                       json={'refresh_token':value['refresh_token'],'request_id':'synthetic-request-0001'}).status_code == 403
    assert client.post('/api/v1/auth/mobile/refresh', headers={'Origin':ORIGIN},
                       json={'refresh_token':value['refresh_token'],'request_id':'synthetic-request-0001','student_id':'other'}).status_code == 422


def test_cookie_update_cannot_resurrect_revoked_device(client):
    value = login_v2(client)
    service = client.app.state.mobile_auth
    principal, payload = service.resolve_with_payload(value['access_token'])
    revision = payload['_device_revision']
    service.revoke(value['access_token'])
    assert service.update_connection(value['access_token'], revision, 'jw', 'connected') is False
    assert service.resolve(value['access_token']) is None


def test_connection_generation_survives_worker_clone(client):
    from services.jw_session import client_from_verified_payload, in_thread_context, set_client, reset_client, current_client
    value = login_v2(client)
    payload = client.app.state.mobile_auth.resolve_with_payload(value['access_token'])[1]
    school = client_from_verified_payload(payload)
    marker = set_client(school)
    try:
        assert in_thread_context(lambda: current_client()._xiaowo_connection_generation)() == payload['connection_generation']
    finally:
        reset_client(marker)
        school.session.close()


def test_v2_compat_session_does_not_revoke_app_when_school_expires(client, monkeypatch):
    from services.cas_client import CASClient
    value = login_v2(client)
    monkeypatch.setattr(CASClient, 'probe_jw_session', lambda self: False)
    assert client.get('/api/v1/auth/session', headers=headers(value['access_token'])).status_code == 200
    assert rotate(client, value).status_code == 200


def test_cache_control_endpoints_are_registered_and_account_scoped(client):
    value = login_v2(client)
    response = client.get('/api/v1/data/cache', headers=headers(value['access_token']))
    assert response.status_code == 200
    assert response.json()['retention_seconds'] == 86400
    assert client.delete('/api/v1/data/cache', headers=headers(value['access_token'])).status_code == 200


@pytest.mark.parametrize('expired_seconds', [1, 86401])
def test_expired_access_can_revoke_device_on_logout(client, expired_seconds):
    value = login_v2(client)
    with client.app.state.mobile_auth._connect() as conn:
        conn.execute('UPDATE mobile_access SET expires_at=?', (time.time()-expired_seconds,))
    client.app.state.mobile_auth.prune()
    assert client.delete('/api/v1/auth/sso_cookie', headers=headers(value['access_token'])).status_code == 200
    assert rotate(client, value).status_code == 401


def test_rotated_school_cookie_is_saved_encrypted_but_late_logout_report_is_ignored(client):
    from services.jw_session import client_from_verified_payload
    from xiaowo_web.auth.mobile_connections import attach_connection_reporter
    value = login_v2(client)
    service = client.app.state.mobile_auth
    payload = service.resolve_with_payload(value['access_token'])[1]
    school = client_from_verified_payload(payload)
    attach_connection_reporter(school, service, value['access_token'], payload)
    school.session.cookies.set('SESSION', 'synthetic-rotated-secret', domain='jw.ustc.edu.cn', path='/')
    school._xiaowo_connection_report(school)
    saved = service.resolve_with_payload(value['access_token'])[1]
    assert any(c['value'] == 'synthetic-rotated-secret' for c in saved['cookies'])
    assert b'synthetic-rotated-secret' not in service.path.read_bytes()
    service.revoke(value['access_token'])
    school.session.cookies.set('SESSION', 'synthetic-delayed-secret', domain='jw.ustc.edu.cn', path='/')
    school._xiaowo_connection_report(school)
    assert service.resolve(value['access_token']) is None
    school.session.close()


def test_worker_cookie_rotation_is_not_overwritten_by_parent_cleanup(client):
    from services.jw_session import client_from_verified_payload, set_client, reset_client, in_thread_context, current_client
    from xiaowo_web.auth.mobile_connections import attach_connection_reporter
    value = login_v2(client)
    service = client.app.state.mobile_auth
    school = client_from_verified_payload(service.resolve_with_payload(value['access_token'])[1])
    attach_connection_reporter(school, service, value['access_token'], service.resolve_with_payload(value['access_token'])[1])
    marker = set_client(school)
    def rotate_cookie():
        current_client().session.cookies.set('SESSION', 'worker-rotated-value', domain='jw.ustc.edu.cn', path='/')
    try:
        in_thread_context(rotate_cookie)()
        school._xiaowo_connection_report(school)
        saved = service.resolve_with_payload(value['access_token'])[1]
        assert any(c['value'] == 'worker-rotated-value' for c in saved['cookies'])
    finally:
        reset_client(marker)
        school.session.close()


def test_connection_probe_cannot_replace_newer_cookie_snapshot(client, monkeypatch):
    from xiaowo_web.api.routers import mobile_auth
    value = login_v2(client)
    service = client.app.state.mobile_auth
    original = mobile_auth._body
    async def intervening_update(request):
        result = await original(request)
        if request.url.path.endswith('/connections/check'):
            payload = service.resolve_with_payload(value['access_token'])[1]
            jar = [dict(c) for c in payload['cookies']]
            for cookie in jar:
                if cookie['name'] == 'SESSION':
                    cookie['value'] = 'newer-probe-snapshot'
            assert service.update_connection(value['access_token'], payload['_device_revision'], 'jw', 'connected', jar)
        return result
    monkeypatch.setattr(mobile_auth, '_body', intervening_update)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 200
    saved = service.resolve_with_payload(value['access_token'])[1]
    assert any(c['value'] == 'newer-probe-snapshot' for c in saved['cookies'])
