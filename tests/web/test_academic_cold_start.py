"""Academic HTTP requests initialize only the business database, before any QA run."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

import config
from database.db_manager import DatabaseManager
from services.cas_client import CASClient
from services.jw_session import reset_client, set_client
from services.service_container import ServiceContainer
from xiaowo_web.academic.service import AcademicService
from xiaowo_web.api.dependencies import require_authenticated
from xiaowo_web.api.routers.academic import router
from xiaowo_web.auth.models import Principal
from xiaowo_web.errors import ApiError

PRINCIPAL = Principal("SYNTHETIC-COLD", "cas", {"id": "SYNTHETIC-COLD", "name": "合成同学",
                                            "major": "测试专业", "grade": "2026"}, False, "synthetic-session")


@pytest.fixture
def cold_app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "business.db")
    monkeypatch.setattr(ServiceContainer, "_instance", None)
    container = ServiceContainer()
    def forbidden(*_args, **_kwargs):
        raise AssertionError("academic prefetch must not seed, load vectors, log in globally or use network")
    monkeypatch.setattr(ServiceContainer, "init_vector_store", forbidden)
    monkeypatch.setattr(ServiceContainer, "init_cas_client", forbidden)
    monkeypatch.setattr(DatabaseManager, "run_script", forbidden)
    monkeypatch.setattr(requests.Session, "request", forbidden)
    monkeypatch.setattr(CASClient, "get_grade_semesters", lambda self: [])
    monkeypatch.setattr(CASClient, "get_my_program_tree", lambda self: None)
    monkeypatch.setattr(CASClient, "get_current_teach_week", lambda self: {})
    import tools.program_tools as programs
    monkeypatch.setattr(programs, "get_my_program", SimpleNamespace(invoke=lambda _args: {"source": "unavailable"}))
    monkeypatch.setattr(programs, "get_program_progress", SimpleNamespace(invoke=lambda _args: {}))
    app = FastAPI()
    app.state.academic_service = AcademicService()
    app.dependency_overrides[require_authenticated] = lambda: PRINCIPAL
    @app.middleware("http")
    async def school_context(request, call_next):
        school = CASClient()
        school._logged_in, school._student_id = True, PRINCIPAL.principal_id
        token = set_client(school)
        try:
            return await call_next(request)
        finally:
            reset_client(token)
            school.session.close()
    app.include_router(router, prefix="/api/v1")
    with TestClient(app, raise_server_exceptions=False) as client:
        yield SimpleNamespace(client=client, container=container, path=config.DATABASE_PATH, app=app)
    if container._db is not None:
        container._db.close()


@pytest.mark.parametrize("resource", ["overview", "courses", "schedule", "program"])
def test_cold_academic_http_does_not_require_a_previous_question(cold_app, resource):
    assert cold_app.container._db is None
    response = cold_app.client.get("/api/v1/academic/" + resource)
    assert response.status_code == 200, response.text
    assert response.json()["owner"] == {"student_id": PRINCIPAL.principal_id}
    assert cold_app.path.exists()
    assert cold_app.container.db.query_one("SELECT count(*) AS n FROM student_courses")["n"] == 0
    assert cold_app.container.db.query_one("SELECT count(*) AS n FROM student_grades")["n"] == 0
    assert cold_app.container._faq_store is None
    assert cold_app.container._cas_clients == {}


def test_parallel_academic_prefetch_waits_for_one_complete_schema(cold_app, monkeypatch):
    original = DatabaseManager.init_schema
    entered, release, start = Event(), Event(), Barrier(5)
    initializations = []
    def delayed_schema(db, schema_path=None):
        initializations.append(db)
        entered.set()
        assert release.wait(5)
        return original(db, schema_path)
    monkeypatch.setattr(DatabaseManager, "init_schema", delayed_schema)
    def request(resource):
        start.wait(5)
        return cold_app.client.get("/api/v1/academic/" + resource)
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(request, resource) for resource in ("overview", "courses", "schedule", "program", "overview")]
        try:
            assert entered.wait(5), "academic requests never initialized the business schema"
            assert not any(future.done() for future in futures), "requests used the partially initialized database"
        finally:
            release.set()
        responses = [future.result(timeout=10) for future in futures]
    assert [response.status_code for response in responses] == [200] * 5
    assert len(initializations) == 1
    assert cold_app.container.db is initializations[0]


def test_academic_prefetch_reuses_existing_database_without_overwriting(cold_app, monkeypatch, tmp_path):
    existing = DatabaseManager(tmp_path / "existing.db")
    existing.init_schema(config.SCHEMA_PATH)
    existing.execute("INSERT INTO student_grades (student_id,semester,course_name,credits,score,grade_point) VALUES (?,?,?,?,?,?)",
                     (PRINCIPAL.principal_id, "2026", "合成既有成绩", 2, 90, 4))
    cold_app.container._db = existing
    monkeypatch.setattr(ServiceContainer, "init_database", lambda *_args, **_kwargs: pytest.fail("must reuse the existing database"))
    response = cold_app.client.get("/api/v1/academic/overview")
    assert response.status_code == 200, response.text
    # Pre-migration plaintext is never a runtime fallback. The reviewed
    # migration preserves it in an encrypted, time-bounded resource first.
    assert response.json()["grades"] == []
    assert existing.query_one("SELECT COUNT(*) AS n FROM student_grades")["n"] == 1
    assert cold_app.container.db is existing
    assert not cold_app.path.exists()


def test_demo_and_invalid_principal_do_not_initialize_business_database(cold_app, monkeypatch):
    service = AcademicService()
    fixture = {"courses": [], "grades": [], "program": {}}
    monkeypatch.setattr(service, "_load_demo", lambda: fixture)
    demo = Principal("SYNTHETIC-DEMO", "demo", {"id": "SYNTHETIC-DEMO", "major": "测试", "grade": "2026"}, False, "demo")
    for resource in ("overview", "courses", "schedule", "program"):
        assert getattr(service, resource)(demo)["source"]["demo"] is True
    invalid = Principal("SYNTHETIC-COLD", "cas", {"id": "OTHER", "major": "测试", "grade": "2026"}, False, "bad")
    with pytest.raises(ApiError):
        service.overview(invalid)
    assert cold_app.container._db is None
    assert not cold_app.path.exists()


def test_failed_schema_is_not_published_and_next_request_can_retry(cold_app, monkeypatch):
    original = DatabaseManager.init_schema
    attempts = []
    def schema(db, path=None):
        attempts.append(db)
        if len(attempts) == 1:
            raise RuntimeError("synthetic schema failure")
        return original(db, path)
    monkeypatch.setattr(DatabaseManager, "init_schema", schema)
    first = cold_app.client.get("/api/v1/academic/overview")
    assert first.status_code == 500
    assert cold_app.container._db is None
    assert cold_app.client.get("/api/v1/academic/overview").status_code == 200
    assert len(attempts) == 2
    assert cold_app.container.db is attempts[1]
