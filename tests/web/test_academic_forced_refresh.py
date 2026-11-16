"""Explicit academic refresh reaches school without leaking across requests."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import threading
import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from services.personal_resource_cache import PersonalResourceCache, CacheInvalidated, refresh_resources
from xiaowo_web.api.dependencies import require_authenticated
from xiaowo_web.api.routers.academic import router
from xiaowo_web.auth.models import Principal


@pytest.fixture
def refresh_app(tmp_path):
    cache = PersonalResourceCache(tmp_path / 'refresh.db', 'synthetic-refresh-key')
    calls = []
    state = {'fail': False, 'barrier': None}
    def loader():
        calls.append(1)
        if state['fail']:
            raise TimeoutError('synthetic network failure')
        return {'revision': len(calls)}
    def resource(principal):
        barrier = state['barrier']
        if barrier:
            barrier.wait(3)
        first = cache.fetch(principal.principal_id, 'connection', 'schedule', 'term', loader)
        # Overview/courses consumers can request the same aggregate twice.
        second = cache.fetch(principal.principal_id, 'connection', 'schedule', 'term', loader)
        assert first['data'] == second['data']
        return {'revision': second['data']['revision'],
                'source': {'kind': 'fallback' if second['stale'] else 'real', 'stale': second['stale']},
                'fetched_at': datetime.fromtimestamp(second['fetched_at'], timezone.utc).isoformat(),
                'refresh_failed': second.get('refresh_failed', False)}
    app = FastAPI()
    app.state.academic_service = SimpleNamespace(**{key: resource for key in ('overview', 'courses', 'schedule', 'program')})
    app.dependency_overrides[require_authenticated] = lambda: Principal('SYNTH-A', 'cas', {}, False, 'session')
    app.include_router(router, prefix='/api/v1')
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, cache=cache, calls=calls, state=state)


@pytest.mark.parametrize('key', ['overview', 'courses', 'schedule', 'program'])
def test_explicit_refresh_reaches_school_once_per_request(refresh_app, key):
    c = refresh_app.client
    before = c.get('/api/v1/academic/'+key).json()
    assert before['revision'] == 1
    after = c.get('/api/v1/academic/'+key+'?refresh=true').json()
    assert after['revision'] == 2
    assert len(refresh_app.calls) == 2
    # The force state ends with this request; ordinary loads keep the new cache.
    assert c.get('/api/v1/academic/'+key).json()['revision'] == 2
    assert len(refresh_app.calls) == 2


def test_forced_refresh_failure_keeps_original_time_and_marks_fallback(refresh_app):
    c = refresh_app.client
    before = c.get('/api/v1/academic/schedule').json()
    refresh_app.state['fail'] = True
    after = c.get('/api/v1/academic/schedule?refresh=true').json()
    assert after['revision'] == before['revision']
    assert after['fetched_at'] == before['fetched_at']
    assert after['source']['stale'] is True
    assert after['refresh_failed'] is True
    assert len(refresh_app.calls) == 2  # not twice for two consumers in one request


def test_concurrent_forced_refreshes_share_the_same_school_load(refresh_app):
    refresh_app.cache.put('SYNTH-A', 'connection', 'schedule', 'term', {'revision': 0}, fetched_at=time.time()-10)
    refresh_app.state['barrier'] = threading.Barrier(4)
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = [pool.submit(refresh_app.client.get, '/api/v1/academic/schedule?refresh=true') for _ in range(4)]
        replies = [job.result(timeout=10).json() for job in pending]
    assert [row['revision'] for row in replies] == [1]*4
    assert len(refresh_app.calls) == 1


def test_clear_data_cancels_later_resources_of_same_refresh(refresh_app):
    cache = refresh_app.cache
    with refresh_resources(True):
        cache.fetch('SYNTH-A', 'connection', 'schedule', 'term', lambda: {'revision': 1})
        cache.delete_owner('SYNTH-A')
        with pytest.raises(CacheInvalidated):
            cache.fetch('SYNTH-A', 'connection', 'program', 'all', lambda: {'private': 'must not return'})
    assert cache.describe('SYNTH-A') == []
