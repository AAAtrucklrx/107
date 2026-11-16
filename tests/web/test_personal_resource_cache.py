"""Synthetic account cache isolation, deletion races and physical encryption."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import threading

import pytest

from services.personal_resource_cache import PersonalResourceCache, CacheInvalidated


def test_stale_success_cannot_cross_hard_expiry_during_failed_refresh(tmp_path):
    clock = [1000.0]
    cache = PersonalResourceCache(tmp_path / 'ttl.db', 'synthetic-key', clock=lambda: clock[0])
    cache.put('A', 'c1', 'grades', 'all', ['private'])
    clock[0] += 86399
    def failed():
        clock[0] += 2
        raise TimeoutError('synthetic')
    with pytest.raises(TimeoutError):
        cache.fetch('A', 'c1', 'grades', 'all', failed, freshness=0)


def test_cache_read_rechecks_expiry_after_database_and_decryption_delay(tmp_path, monkeypatch):
    clock = [1000.0]
    cache = PersonalResourceCache(tmp_path / 'ttl.db', 'synthetic-key', clock=lambda: clock[0])
    cache.put('A', 'c1', 'grades', 'all', ['private'])
    clock[0] += 86399
    original = cache._cipher.open
    def delayed(value):
        result = original(value)
        clock[0] += 2
        return result
    monkeypatch.setattr(cache._cipher, 'open', delayed)
    assert cache.get('A', 'c1', 'grades', 'all') is None


def test_account_connection_ttl_and_ciphertext(tmp_path):
    now = [1000.0]
    path = tmp_path / "personal.db"
    cache = PersonalResourceCache(path, "synthetic-key", clock=lambda: now[0])
    cache.put("SYNTH-A", "connection-1", "grades", "all", [{"name": "PRIVATE-SYNTH-MARKER"}])
    assert cache.get("SYNTH-A", "connection-1", "grades", "all")["data"][0]["name"] == "PRIVATE-SYNTH-MARKER"
    assert cache.get("SYNTH-B", "connection-1", "grades", "all") is None
    assert cache.get("SYNTH-A", "connection-2", "grades", "all") is None
    for candidate in tmp_path.glob("personal.db*"):
        assert b"PRIVATE-SYNTH-MARKER" not in candidate.read_bytes()
        assert b"SYNTH-A" not in candidate.read_bytes()
    now[0] += 86400
    assert cache.get("SYNTH-A", "connection-1", "grades", "all") is None
    cache.prune()
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM personal_resource_cache").fetchone()[0] == 0


def test_single_flight_preserves_success_on_partial_failure(tmp_path):
    cache = PersonalResourceCache(tmp_path / "cache.db", "synthetic-key")
    entered, release = threading.Event(), threading.Event()
    calls = []
    def fetch():
        calls.append(1)
        entered.set()
        assert release.wait(2)
        return ["SYNTH-GRADE"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        work = [pool.submit(cache.fetch, "A", "c1", "grades", "all", fetch, freshness=60) for _ in range(4)]
        assert entered.wait(1)
        release.set()
        assert [job.result()["data"] for job in work] == [["SYNTH-GRADE"]] * 4
    assert calls == [1]
    old = cache.fetch("A", "c1", "grades", "all", lambda: None, freshness=0)
    assert old["data"] == ["SYNTH-GRADE"] and old["stale"]


def test_delete_generation_blocks_late_school_result(tmp_path):
    cache = PersonalResourceCache(tmp_path / "cache.db", "synthetic-key")
    entered, release = threading.Event(), threading.Event()
    def fetch():
        entered.set()
        assert release.wait(2)
        return ["MUST-NOT-RETURN"]
    with ThreadPoolExecutor() as pool:
        work = pool.submit(cache.fetch, "A", "c1", "schedule", "term", fetch, freshness=60)
        assert entered.wait(1)
        cache.delete_owner("A")
        release.set()
        with pytest.raises(CacheInvalidated):
            work.result()
    assert cache.get("A", "c1", "schedule", "term") is None


def test_missing_key_refuses_persistent_personal_cache(tmp_path):
    with pytest.raises(ValueError, match="key"):
        PersonalResourceCache(tmp_path / "cache.db", "")
