from types import SimpleNamespace
import pytest
from services.cas_client import CASClient


def response(status, location=''):
    return SimpleNamespace(status_code=status, headers={'Location': location})


def test_unknown_probe_failure_is_unavailable_not_expired(monkeypatch):
    client = CASClient()
    monkeypatch.setattr(client.session, 'get', lambda *a, **k: response(404))
    assert not client.probe_jw_session()
    assert client._probe_unavailable


def test_silent_school_reconnect_follows_only_normal_sso_redirects(monkeypatch):
    client = CASClient()
    client._student_id = 'PB26000001'
    client.session.cookies.set('SOURCEID_TGC', 'synthetic', domain='id.ustc.edu.cn')
    calls = []
    responses = iter([response(302, 'https://jw.ustc.edu.cn/ucas-sso/login?ticket=synthetic'),
                      response(302, '/home'), response(200)])
    def get(url, **kwargs):
        calls.append(url)
        assert kwargs['allow_redirects'] is False
        return next(responses)
    monkeypatch.setattr(client.session, 'get', get)
    monkeypatch.setattr(client, 'probe_jw_session', lambda: True)
    monkeypatch.setattr(client, '_fetch_grade_profile', lambda: {'stdGradeRank': {'studentCode':'PB26000001'}})
    assert client.reconnect_jw_session()
    assert len(calls) == 3


@pytest.mark.parametrize('location', ['', 'http://jw.ustc.edu.cn/home', 'https://evil.example/login'])
def test_reconnect_does_not_submit_password_or_follow_unrelated_url(monkeypatch, location):
    client = CASClient()
    client._student_id = 'PB26000001'
    client.session.cookies.set('SOURCEID_TGC', 'synthetic', domain='id.ustc.edu.cn')
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return response(302 if location else 200, location)
    monkeypatch.setattr(client.session, 'get', get)
    assert not client.reconnect_jw_session()
    assert len(calls) == 1


def test_reconnect_rejects_changed_school_identity(monkeypatch):
    client = CASClient()
    client._student_id = 'PB26000001'
    client.session.cookies.set('SOURCEID_TGC', 'synthetic', domain='id.ustc.edu.cn')
    responses = iter([response(302, 'https://jw.ustc.edu.cn/home'), response(200)])
    monkeypatch.setattr(client.session, 'get', lambda *a, **k: next(responses))
    monkeypatch.setattr(client, 'probe_jw_session', lambda: True)
    monkeypatch.setattr(client, '_fetch_grade_profile', lambda: {'stdGradeRank': {'studentCode':'PB26000002'}})
    assert not client.reconnect_jw_session()


def test_unavailable_identity_probe_during_reconnect_is_not_expired(monkeypatch):
    client = CASClient()
    client._student_id = 'PB26000001'
    client.session.cookies.set('SOURCEID_TGC', 'synthetic', domain='id.ustc.edu.cn')
    responses = iter([response(302, 'https://jw.ustc.edu.cn/home'), response(200)])
    monkeypatch.setattr(client.session, 'get', lambda *a, **k: next(responses))
    monkeypatch.setattr(client, 'probe_jw_session', lambda: True)
    monkeypatch.setattr(client, '_fetch_grade_profile', lambda: None)
    assert not client.reconnect_jw_session()
    assert client._probe_unavailable


@pytest.mark.parametrize('status,location,reason', [
    (302, 'https://unknown.example/private?ticket=synthetic-ticket', 'unexpected_redirect'),
    (503, '', 'upstream_status'),
    (302, 'https://[invalid?ticket=synthetic-ticket', 'invalid_redirect'),
])
def test_probe_records_safe_unavailable_diagnostics(monkeypatch, caplog, status, location, reason):
    client = CASClient()
    monkeypatch.setattr(client.session, 'get', lambda *a, **k: response(status, location))
    with caplog.at_level('INFO', logger='xiaowo.cas'):
        assert not client.probe_jw_session()
    assert client._probe_unavailable
    assert 'stage=probe' in caplog.text
    assert 'result=unavailable' in caplog.text
    assert f'reason={reason}' in caplog.text
    assert f'http_status={status}' in caplog.text
    assert 'elapsed_ms=' in caplog.text
    assert 'synthetic-ticket' not in caplog.text
    assert 'unknown.example' not in caplog.text


def test_reconnect_records_bounded_loop_diagnostics_without_ticket(monkeypatch, caplog):
    client = CASClient()
    client._student_id = 'PB26000001'
    client.session.cookies.set('SOURCEID_TGC', 'synthetic-secret', domain='id.ustc.edu.cn')
    monkeypatch.setattr(client.session, 'get', lambda *a, **k: response(302, 'https://jw.ustc.edu.cn/ucas-sso/login?ticket=synthetic-ticket'))
    with caplog.at_level('INFO', logger='xiaowo.cas'):
        assert not client.reconnect_jw_session()
    assert client._probe_unavailable
    assert 'stage=reconnect' in caplog.text
    assert 'reason=redirect_limit' in caplog.text
    assert 'synthetic-ticket' not in caplog.text
    assert 'synthetic-secret' not in caplog.text
    assert 'PB26000001' not in caplog.text


def test_reconnect_uses_rotated_cookie_on_the_next_redirect_request(monkeypatch):
    client = CASClient()
    client._student_id = 'PB26000001'
    client.session.cookies.set('SOURCEID_TGC', 'synthetic', domain='id.ustc.edu.cn')
    client.session.cookies.set('SESSION', 'obsolete', domain='jw.ustc.edu.cn', path='/')
    def get(url, **kwargs):
        if url.startswith('https://id.ustc.edu.cn/'):
            return response(302, 'https://jw.ustc.edu.cn/ucas-sso/login')
        if url.endswith('/ucas-sso/login'):
            client.session.cookies.set('SESSION', 'rotated', domain='.jw.ustc.edu.cn', path='/')
            return response(302, '/home')
        sessions = [c.value for c in client.session.cookies if c.name == 'SESSION']
        return response(200 if sessions == ['rotated'] else 401)
    monkeypatch.setattr(client.session, 'get', get)
    monkeypatch.setattr(client, '_fetch_grade_profile', lambda: {'stdGradeRank': {'studentCode': 'PB26000001'}})
    assert client.reconnect_jw_session()


def test_success_gate_redirect_is_recoverable_but_is_not_a_connected_probe(monkeypatch):
    school = CASClient()
    monkeypatch.setattr(school.session, 'get', lambda *a, **k: response(302, 'https://id.ustc.edu.cn/gate/cas-success?ticket=synthetic'))
    assert not school.probe_jw_session()
    assert not school._probe_unavailable


@pytest.mark.parametrize('gate_status', [200, 302])
def test_success_gate_continues_to_jw_and_requires_the_same_identity(monkeypatch, gate_status):
    school = CASClient()
    school._student_id = 'PB26000001'
    school.session.cookies.set('SOURCEID_TGC', 'synthetic', domain='id.ustc.edu.cn')
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        if '/cas/login?' in url:
            return response(302, 'https://id.ustc.edu.cn/gate/cas-success?service=https://unrelated.example/')
        if '/gate/cas-success' in url:
            return response(gate_status, 'https://jw.ustc.edu.cn/ucas-sso/login' if gate_status == 302 else '')
        if url == 'https://jw.ustc.edu.cn/ucas-sso/login':
            return response(302, '/home')
        if url in ('https://jw.ustc.edu.cn/home', 'https://jw.ustc.edu.cn/home/menu'):
            return response(200)
        raise AssertionError('Unexpected network target')
    identities = []
    def identity():
        identities.append(True)
        return {'stdGradeRank': {'studentCode': 'PB26000001'}}
    monkeypatch.setattr(school.session, 'get', get)
    monkeypatch.setattr(school, '_fetch_grade_profile', identity)
    assert school.reconnect_jw_session()
    assert calls[-1] == 'https://jw.ustc.edu.cn/home/menu'
    assert identities == [True]
    assert all(not url.startswith('https://unrelated.example') for url in calls)


def test_success_gate_without_a_usable_school_session_never_claims_connected(monkeypatch):
    school = CASClient()
    school._student_id = 'PB26000001'
    school.session.cookies.set('SOURCEID_TGC', 'synthetic', domain='id.ustc.edu.cn')
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        if '/cas/login?' in url:
            return response(302, 'https://id.ustc.edu.cn/gate/cas-success')
        if '/gate/cas-success' in url:
            return response(200)
        return response(302, 'https://id.ustc.edu.cn/gate/cas-success')
    monkeypatch.setattr(school.session, 'get', get)
    assert not school.reconnect_jw_session()
    assert school._probe_unavailable
    assert len(calls) == 8
