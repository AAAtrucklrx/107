"""School restore regressions: synthetic cookies, local DB, no school traffic."""
from types import SimpleNamespace

import pytest

from services.cas_client import CASClient
from tests.web.test_mobile_auth import settings, client, headers, login, authorize, JAR, ORIGIN, VERIFIER
from tests.web.test_mobile_sessions_v2 import login_v2


@pytest.mark.parametrize('entry', ['authorize', 'upgrade', 'check', 'worker'])
def test_dot_domain_rotation_persists_the_new_cookie_at_every_entry(client, monkeypatch, entry):
    from services.jw_session import client_from_verified_payload, current_client, in_thread_context, set_client, reset_client
    from xiaowo_web.auth.mobile_connections import attach_connection_reporter
    service = client.app.state.mobile_auth
    value = login_v2(client) if entry in ('check', 'worker') else None
    legacy = login(client) if entry == 'upgrade' else None
    def rotated(self):
        self.session.cookies.set('SESSION', 'synthetic-new-dot', domain='.jw.ustc.edu.cn', path='/', secure=True, expires=2000000000)
        return True
    monkeypatch.setattr(CASClient, 'probe_jw_session', rotated)
    if entry == 'authorize':
        grant = authorize(client)
        assert grant.status_code == 200
        value = client.post('/api/v1/auth/mobile/exchange', headers={'Origin': ORIGIN},
                            json={'code': grant.json()['code'], 'code_verifier': VERIFIER, 'session_version': 2}).json()
    elif entry == 'upgrade':
        response = client.post('/api/v1/auth/mobile/upgrade', headers=headers(legacy), json={'request_id': 'synthetic-upgrade-0001'})
        assert response.status_code == 200
        value = response.json()
        assert client.post('/api/v1/auth/mobile/upgrade', headers=headers(legacy), json={'request_id': 'synthetic-upgrade-0001'}).json() == value
    elif entry == 'check':
        response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
        assert response.status_code == 200
    else:
        payload = service.resolve_with_payload(value['access_token'])[1]
        school = client_from_verified_payload(payload)
        attach_connection_reporter(school, service, value['access_token'], payload)
        marker = set_client(school)
        try:
            in_thread_context(lambda: rotated(current_client()))()
            school._xiaowo_connection_report(school)
        finally:
            reset_client(marker)
            school.session.close()
    saved = service.resolve_with_payload(value['access_token'])[1]
    sessions = [c for c in saved['cookies'] if c['name'] == 'SESSION']
    assert len(sessions) == 1
    assert sessions[0]['value'] == 'synthetic-new-dot'
    assert sessions[0]['domain'] == '.jw.ustc.edu.cn'
    assert sessions[0]['expires'] == 2000000000
    assert sessions[0]['secure'] is True
    restored = client_from_verified_payload(saved)
    try:
        cookie = next(c for c in restored.session.cookies if c.name == 'SESSION')
        assert cookie.domain == '.jw.ustc.edu.cn'
        assert cookie.expires == 2000000000
        assert cookie.secure is True
    finally:
        restored.session.close()


def test_upgrade_rotated_cookie_is_used_by_next_check(client, monkeypatch):
    token = login(client)
    def rotated(self):
        self.session.cookies.set('SESSION', 'synthetic-upgrade', domain='jw.ustc.edu.cn', path='/')
        return True
    monkeypatch.setattr(CASClient, 'probe_jw_session', rotated)
    response = client.post('/api/v1/auth/mobile/upgrade', headers=headers(token), json={'request_id': 'upgrade-rotated-0001'})
    assert response.status_code == 200
    def next_probe(self):
        return any(c.name == 'SESSION' and c.value == 'synthetic-upgrade' for c in self.session.cookies)
    monkeypatch.setattr(CASClient, 'probe_jw_session', next_probe)
    monkeypatch.setattr(CASClient, 'reconnect_jw_session', lambda self: False)
    checked = client.post('/api/v1/auth/mobile/connections/check', headers=headers(response.json()['access_token']), json={})
    assert checked.json()['connections']['jw']['status'] == 'connected'


def test_authorize_removes_obsolete_cookie_before_fetching_verified_identity(client, monkeypatch):
    import services.jw_session as jw
    def rotated(self):
        self.session.cookies.set('SESSION', 'fresh-identity-session', domain='.jw.ustc.edu.cn', path='/')
        return True
    def identity(school):
        sessions = [c.value for c in school.session.cookies if c.name == 'SESSION']
        if sessions != ['fresh-identity-session']:
            return {}  # The identity endpoint rejects duplicate SESSION values.
        school._student_data_id = 260001
        return {'student_id': 'PB26000001', 'name': '合成同学'}
    monkeypatch.setattr(CASClient, 'probe_jw_session', rotated)
    monkeypatch.setattr(jw, 'identity_for_client', identity)
    assert authorize(client).status_code == 200


@pytest.mark.parametrize('conflict', ['unrelated', 'cookies', 'target_state', 'revoked', 'generation'])
def test_cookie_rebase_only_accepts_unrelated_revision_changes(client, conflict):
    from services.jw_session import client_from_verified_payload
    from xiaowo_web.auth.mobile_connections import attach_connection_reporter
    value = login_v2(client)
    service = client.app.state.mobile_auth
    token = value['access_token']
    payload = service.resolve_with_payload(token)[1]
    school = client_from_verified_payload(payload)
    attach_connection_reporter(school, service, token, payload)
    if conflict == 'revoked':
        service.revoke(token)
    elif conflict == 'generation':
        with service._connect() as conn:
            row = conn.execute('SELECT * FROM mobile_devices').fetchone()
            newer = service._device_payload(row)
            newer['connection_generation'] = 'another-generation'
            conn.execute('UPDATE mobile_devices SET sealed=?,revision=revision+1', (service._seal(newer, 'device:' + row['device_id']),))
    else:
        jar = [dict(c) for c in payload['cookies']] if conflict == 'cookies' else None
        if jar:
            next(c for c in jar if c['name'] == 'SESSION')['value'] = 'synthetic-newer'
        assert service.update_connection(token, payload['_device_revision'], 'jw' if conflict == 'target_state' else 'young', 'reconnect_required', jar)
    school.session.cookies.set('SESSION', 'synthetic-rebased', domain='jw.ustc.edu.cn', path='/')
    try:
        school._xiaowo_connection_report(school)
        resolved = service.resolve_with_payload(token)
        if conflict == 'revoked':
            assert resolved is None
        else:
            saved = resolved[1]
            assert any(c['value'] == 'synthetic-rebased' for c in saved['cookies']) is (conflict == 'unrelated')
            if conflict == 'unrelated':
                assert saved['connections']['young']['status'] == 'reconnect_required'
                assert saved['connections']['jw'] == payload['connections']['jw']
    finally:
        school.session.close()


@pytest.mark.parametrize('stage', ['probe', 'reconnect'])
def test_unavailable_cookie_rotation_preserves_all_connection_timestamps(client, monkeypatch, stage):
    value = login_v2(client)
    service = client.app.state.mobile_auth
    before = service.resolve_with_payload(value['access_token'])[1]
    monkeypatch.setattr('xiaowo_web.auth.mobile_sessions.time.time', lambda: before['connections']['jw']['checked_at'] + 60)
    def unavailable(self):
        self.session.cookies.set('SESSION', 'synthetic-unavailable', domain='jw.ustc.edu.cn', path='/')
        self._probe_unavailable = True
        return False
    monkeypatch.setattr(CASClient, 'probe_jw_session', unavailable if stage == 'probe' else lambda self: False)
    monkeypatch.setattr(CASClient, 'reconnect_jw_session', unavailable)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 503
    assert response.json()['error']['code'] == 'SCHOOL_UNAVAILABLE'
    saved = service.resolve_with_payload(value['access_token'])[1]
    assert saved['connections'] == before['connections']
    assert saved['_device_revision'] == before['_device_revision'] + 1
    assert any(c['value'] == 'synthetic-unavailable' for c in saved['cookies'])


def test_redirect_exhaustion_keeps_last_connection_and_returns_temporary_error(client, monkeypatch):
    import requests
    value = login_v2(client)
    before = value['session']['connections']
    monkeypatch.setattr(CASClient, 'probe_jw_session', lambda self: False)
    calls = []
    def looping(self, url, **kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=302, headers={'Location': url})
    monkeypatch.setattr(requests.Session, 'get', looping)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 503
    assert len(calls) == 8
    assert client.app.state.mobile_auth.device_session(value['access_token'])['connections'] == before


def test_export_preserves_distinct_paths_domains_and_host_only_scope():
    from services.session_vault import apply_cookies
    from xiaowo_web.auth.mobile_connections import essential_cookies
    school = CASClient()
    try:
        apply_cookies(school.session, [{'name': 'SOURCEID_TGC', 'value': 'tgc', 'domain': 'id.ustc.edu.cn', 'path': '/', 'host_only': True, 'secure': True, 'expires': 2000000000}])
        school.session.cookies.set('SESSION', 'root', domain='jw.ustc.edu.cn', path='/')
        school.session.cookies.set('SESSION', 'nested', domain='jw.ustc.edu.cn', path='/for-std')
        school.session.cookies.set('SESSION', 'untrusted', domain='.ustc.edu.cn', path='/')
        jar = essential_cookies(school)
        assert {(c['domain'], c['path'], c['value']) for c in jar} == {('id.ustc.edu.cn', '/', 'tgc'), ('jw.ustc.edu.cn', '/', 'root'), ('jw.ustc.edu.cn', '/for-std', 'nested')}
        tgc = next(c for c in school.session.cookies if c.name == 'SOURCEID_TGC')
        assert tgc.domain_specified is False
        assert tgc.secure is True
        assert tgc.expires == 2000000000
    finally:
        school.session.close()


def test_ambiguous_cookie_rotation_is_rejected_without_guessing(client):
    from services.jw_session import client_from_verified_payload
    from xiaowo_web.auth.mobile_connections import attach_connection_reporter
    value = login_v2(client)
    service = client.app.state.mobile_auth
    payload = service.resolve_with_payload(value['access_token'])[1]
    school = client_from_verified_payload(payload)
    attach_connection_reporter(school, service, value['access_token'], payload)
    school.session.cookies.set('SESSION', 'changed-host', domain='jw.ustc.edu.cn', path='/')
    school.session.cookies.set('SESSION', 'changed-domain', domain='.jw.ustc.edu.cn', path='/')
    try:
        school._xiaowo_connection_report(school)
        assert service.resolve_with_payload(value['access_token'])[1]['cookies'] == payload['cookies']
    finally:
        school.session.close()


def test_external_cookie_validation_still_rejects_broad_domains_and_duplicates(client):
    for cookies in ([*JAR, {**JAR[1], 'domain': '.ustc.edu.cn'}], [*JAR, {**JAR[1], 'domain': '.jw.ustc.edu.cn'}]):
        assert authorize(client, cookies=cookies).status_code == 400


@pytest.mark.parametrize('delete_all', [False, True])
def test_school_deleted_credentials_do_not_block_explicit_reconnect_state(client, monkeypatch, delete_all):
    value = login_v2(client)
    def expired(self):
        for cookie in list(self.session.cookies):
            if delete_all or cookie.name == 'SOURCEID_TGC':
                self.session.cookies.clear(cookie.domain, cookie.path, cookie.name)
        return False
    monkeypatch.setattr(CASClient, 'probe_jw_session', expired)
    monkeypatch.setattr(CASClient, 'reconnect_jw_session', lambda self: False)
    response = client.post('/api/v1/auth/mobile/connections/check', headers=headers(value['access_token']), json={})
    assert response.status_code == 200
    assert response.json()['connections']['jw']['status'] == 'reconnect_required'
    assert response.json()['principal']['authenticated'] is True
    saved = client.app.state.mobile_auth.resolve_with_payload(value['access_token'])[1]
    assert not any(c['name'] == 'SOURCEID_TGC' for c in saved['cookies'])
    if delete_all:
        assert saved['cookies'] == []


def test_restored_host_only_cookie_is_only_sent_to_its_exact_host_and_path():
    from requests import Request
    from services.session_vault import apply_cookies
    school = CASClient()
    try:
        apply_cookies(school.session, [{'name': 'SESSION', 'value': 'host-only', 'domain': 'jw.ustc.edu.cn', 'path': '/for-std', 'host_only': True, 'secure': True}])
        for url, expected in [
            ('https://jw.ustc.edu.cn/for-std/data', 'SESSION=host-only'),
            ('https://sub.jw.ustc.edu.cn/for-std/data', None),
            ('http://jw.ustc.edu.cn/for-std/data', None),
            ('https://jw.ustc.edu.cn/elsewhere', None),
        ]:
            assert school.session.prepare_request(Request('GET', url)).headers.get('Cookie') == expected
    finally:
        school.session.close()


def test_host_only_scope_is_preserved_during_requests_automatic_redirects():
    import requests
    from services.session_vault import apply_cookies
    seen = []
    class LocalAdapter(requests.adapters.BaseAdapter):
        def send(self, request, **kwargs):
            seen.append((request.url, request.headers.get('Cookie')))
            response = requests.Response()
            response.request = request
            response.url = request.url
            response._content = b''
            response.raw = SimpleNamespace(_original_response=None)
            response.status_code = 302 if len(seen) == 1 else 200
            if len(seen) == 1:
                response.headers['Location'] = 'https://sub.jw.ustc.edu.cn/home'
            return response
        def close(self):
            pass
    school = CASClient()
    school.session.mount('https://', LocalAdapter())
    try:
        apply_cookies(school.session, [{'name': 'SESSION', 'value': 'host-only', 'domain': 'jw.ustc.edu.cn', 'path': '/', 'host_only': True}])
        school.session.get('https://jw.ustc.edu.cn/home')
        assert seen == [('https://jw.ustc.edu.cn/home', 'SESSION=host-only'), ('https://sub.jw.ustc.edu.cn/home', None)]
    finally:
        school.session.close()
