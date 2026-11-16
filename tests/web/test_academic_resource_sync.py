"""Five concurrently refreshed views share school aggregates."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import threading

from services.personal_resource_cache import PersonalResourceCache, configure_personal_cache
from services.jw_session import set_client, reset_client
from tools import course_tools


def test_parallel_views_fetch_one_grade_and_schedule_aggregate(tmp_path, monkeypatch):
    cache = PersonalResourceCache(tmp_path / "cache.db", "synthetic-key")
    configure_personal_cache(cache)
    calls = {"grades": 0, "schedule": 0}
    lock = threading.Lock()
    client = SimpleNamespace(student_id="SYNTH-A", is_logged_in=True,
                             _xiaowo_connection_generation="connection-1", session=SimpleNamespace())
    monkeypatch.setattr(course_tools, "_is_locked", lambda sid: sid != client.student_id)
    monkeypatch.setattr(course_tools, "_cas", lambda: client)
    monkeypatch.setattr(course_tools, "_get_current_semester", lambda: {"id": 7, "nameZh": "合成学期"})
    def grades(ids, train_type_id=1):
        with lock:
            calls["grades"] += 1
        return {"overview": {"gpa": 4, "passedCredits": 2, "notPassedCredits": 0},
                "semesters": [{"id": 7, "scores": [{"courseNameCh": "合成课程", "credits": 2,
                    "score": "90", "scoreCh": "90", "gp": 4, "canSee": True, "passed": True}]}]}
    def schedule(_, semester):
        with lock:
            calls["schedule"] += 1
        return [{"course_name": "合成课程", "course_code": "SYNTH", "credits": 2}]
    client.get_grade_semesters = lambda: [{"id": 7, "nameZh": "合成学期"}]
    client.get_grade_sheet_types = lambda: [{"id": 1, "nameZh": "合成成绩单"}]
    client.get_grades = grades
    monkeypatch.setattr(course_tools, "_fetch_real_schedule_uncached", schedule)
    try:
        with ThreadPoolExecutor(max_workers=5) as pool:
            work = [pool.submit(tool.invoke, {"student_id": "SYNTH-A"})
                    for tool in (course_tools.query_grade, course_tools.calc_gpa,
                                 course_tools.query_schedule, course_tools.query_grade,
                                 course_tools.query_schedule)]
            results = [job.result() for job in work]
        assert calls == {"grades": 1, "schedule": 1}
        assert all(result["source"] in {"real", "course_cache", "personal_cache"} for result in results)
    finally:
        configure_personal_cache(None)


def test_recommendation_grade_reader_rechecks_current_account(tmp_path, monkeypatch):
    cache = PersonalResourceCache(tmp_path / "cache.db", "synthetic-key")
    cache.put("B", "connection-1", "grades", "all", [{"course_name": "PRIVATE-B"}])
    monkeypatch.setattr("services.personal_resource_cache._CACHE", cache)
    client = SimpleNamespace(student_id="A", is_logged_in=True,
                             _xiaowo_connection_generation="connection-1", session=SimpleNamespace())
    monkeypatch.setattr(course_tools, "_cas", lambda: client)
    # The recommendation consumer does not call the public grade tool, so its
    # shared reader must enforce the same binding before decrypting a row.
    monkeypatch.setattr("services.personal_resource_cache.connection_generation", lambda *_: "connection-1")
    assert course_tools._query_grades("B") == []
