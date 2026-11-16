"""Formal service mode with school-session auth, not a CAS callback."""
import pytest
from xiaowo_web.settings import WebSettings, SettingsError


def env(**updates):
    return {'XIAOWO_ENV':'production','XIAOWO_AUTH_MODE':'anonymous',
            'XIAOWO_PUBLIC_ORIGIN':'https://xiaowa.example',
            'XIAOWO_MOBILE_AUTH_ENABLED':'true','XIAOWO_SCHOOL_SSO_ENABLED':'true',
            'XIAOWO_DATA_KEY':'synthetic-data-key-32-characters-long',
            'XIAOWO_SESSION_SECRET':'s'*32,'XIAOWO_MOBILE_VAULT_KEY':'m'*32,
            'XIAOWO_SESSION_VAULT_KEY':'b'*32,'XIAOWO_ADMIN_IDS':'PB26000001', **updates}


def test_production_school_sso_supports_verified_admins_without_cas_callback():
    settings = WebSettings.from_env(env())
    assert settings.school_sso_enabled
    assert settings.auth_mode.value == 'anonymous'
    assert 'PB26000001' in settings.admin_ids


@pytest.mark.parametrize('key', ['XIAOWO_DATA_KEY','XIAOWO_SESSION_SECRET','XIAOWO_MOBILE_VAULT_KEY','XIAOWO_SESSION_VAULT_KEY'])
def test_production_real_identity_fails_closed_without_keys(key):
    with pytest.raises(SettingsError):
        WebSettings.from_env(env(**{key:''}))


def test_school_admin_requires_explicit_supported_authentication():
    with pytest.raises(SettingsError):
        WebSettings.from_env(env(XIAOWO_SCHOOL_SSO_ENABLED='false'))


@pytest.mark.parametrize('student, expected', [('PB26000001', 200), ('PB26000002', 403)])
def test_production_real_sso_admin_and_demo_isolation(tmp_path, monkeypatch, student, expected):
    from fastapi.testclient import TestClient
    from xiaowo_web.main import create_app
    from tests.web.helpers import ImmediateRunner, make_settings, bootstrap, mutation_headers
    from tests.web.test_mobile_auth import login, headers
    from services.cas_client import CASClient
    import services.jw_session as jw
    values = env()
    values.update({'XIAOWO_MOBILE_AUTH_DB_PATH': str(tmp_path / 'mobile.db')})
    settings = make_settings(tmp_path, extra=values)
    monkeypatch.setattr(CASClient, 'probe_jw_session', lambda self: True)
    def identity(client):
        client._student_data_id = 260001
        return {'student_id':student, 'name':'合成同学'}
    monkeypatch.setattr(jw, 'identity_for_client', identity)
    with TestClient(create_app(settings, runner=ImmediateRunner()), base_url='https://xiaowa.example') as c:
        csrf, anonymous = bootstrap(c)
        assert not anonymous['principal']['authenticated']
        config = c.get('/api/v1/config/public').json()
        assert config['features']['school_sso'] is True
        assert config['features']['cas_callback'] is False
        assert c.post('/api/v1/auth/demo', headers=mutation_headers(csrf, 'https://xiaowa.example'), json={}).status_code == 404
        token = login(c)
        assert c.get('/api/v1/admin/campus-tool-applications', headers=headers(token)).status_code == expected
        if expected == 200:
            assert c.get('/api/v1/admin/campus-tool-applications', headers=headers(token)).json()['namespace'] == 'production'


def test_production_readiness_does_not_accept_demo_published_index(tmp_path):
    from types import SimpleNamespace
    from xiaowo_web.api.routers.system import _approved_index_ok
    from tests.web.helpers import make_settings
    settings = make_settings(tmp_path, extra=env())
    seen = []
    def generation(namespace):
        seen.append(namespace)
        return None
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        settings=settings, review_store=SimpleNamespace(get_active_generation=generation))))
    assert _approved_index_ok(request) is False
    assert seen == ['production']
