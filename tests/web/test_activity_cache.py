"""Synthetic cross-request activity data caching and cheap list rendering."""
from contextlib import contextmanager
from unittest.mock import Mock

import pytest

from services.cas_client import CASClient
from services.jw_session import set_client, reset_client
from services.personal_resource_cache import PersonalResourceCache, configure_personal_cache, current_cache, refresh_resources
from services.young_client import YoungActivity
from services.young_session import YoungRequestService, YoungSessionError
from tools import activity_tools
from xiaowo_web.campus.service import CampusService
from tests.web.test_young_personal import young_api
from tests.web.test_mobile_auth import headers


@pytest.fixture
def account_cache(tmp_path, monkeypatch):
    old = current_cache()
    clock = [1793836800.0]
    cache = PersonalResourceCache(tmp_path / "personal.db", "synthetic-cache-key", clock=lambda: clock[0])
    configure_personal_cache(cache)
    monkeypatch.setattr(activity_tools.time, "time", lambda: clock[0])
    fetch = Mock(return_value=[YoungActivity(id="item-1", name="合成讲座", description="完整介绍", category="讲座")])
    detail = Mock(return_value={"placeInfo": "合成活动室", "baseContent": "详细介绍", "token": "must-not-persist"})
    monkeypatch.setattr(YoungRequestService, "fetch_enrolment_activities", lambda self: fetch())
    monkeypatch.setattr(YoungRequestService, "fetch_item_detail", lambda self, item_id: detail(item_id))
    yield cache, clock, fetch, detail
    configure_personal_cache(old)


@contextmanager
def account(owner="SYNTHETIC_A", generation="school-1"):
    client = CASClient()
    client._student_id = owner
    client._logged_in = True
    client._xiaowo_connection_generation = generation
    ctx = set_client(client)
    try:
        yield client
    finally:
        reset_client(ctx)
        client.session.close()


def test_activity_list_is_reused_by_new_http_client_and_isolated_by_account(account_cache):
    _, _, fetch, _ = account_cache
    with account():
        assert activity_tools._fetch_enrolment_cached()[0][0].name == "合成讲座"
    with account():
        assert activity_tools._fetch_enrolment_cached()[0][0].name == "合成讲座"
    assert fetch.call_count == 1
    with account("SYNTHETIC_B"):
        activity_tools._fetch_enrolment_cached()
    assert fetch.call_count == 2
    with account(generation="school-2"):
        activity_tools._fetch_enrolment_cached()
    assert fetch.call_count == 3


def test_activity_list_refresh_expiry_and_failure_do_not_renew_capture_time(account_cache):
    _, clock, fetch, _ = account_cache
    with account():
        activity_tools._fetch_enrolment_cached()
    clock[0] += 60
    with account(), refresh_resources(True):
        activity_tools._fetch_enrolment_cached()
    assert fetch.call_count == 2
    clock[0] += 901
    fetch.side_effect = YoungSessionError("YOUNG_UNAVAILABLE", "暂不可用")
    with account():
        rows, warning = activity_tools._fetch_enrolment_cached()
        assert rows[0].name == "合成讲座"
        assert warning
        assert activity_tools._young_service().activity_cache["ts"] == clock[0] - 901
    clock[0] += 86400
    with account(), pytest.raises(YoungSessionError):
        activity_tools._fetch_enrolment_cached()


def test_activity_auth_failure_never_serves_old_server_data(account_cache):
    _, clock, fetch, _ = account_cache
    with account():
        activity_tools._fetch_enrolment_cached()
    clock[0] += 901
    fetch.side_effect = YoungSessionError("YOUNG_AUTH_REQUIRED", "重新登录")
    with account(), pytest.raises(YoungSessionError):
        activity_tools._fetch_enrolment_cached()


def test_browse_does_not_wait_for_schedule_or_detail_and_marks_full_snapshot(account_cache, monkeypatch):
    from services.activity_recommender import FreeTimeMatcher
    schedule = Mock(side_effect=AssertionError("list must not query schedule"))
    monkeypatch.setattr(FreeTimeMatcher, "from_db", schedule)
    _, _, _, detail = account_cache
    with account():
        value = CampusService().activities(limit=0, student_id="SYNTHETIC_A")
    assert not schedule.called
    assert not detail.called
    assert value["items"][0]["id"] == "item-1"
    assert value["complete"] is True
    assert value["scope"] == "account"
    assert value["owner"]["student_id"] == "SYNTHETIC_A"
    with account():
        filtered = CampusService().activities(query="合成", limit=0, student_id="SYNTHETIC_A")
    assert filtered["complete"] is False


def test_activity_modules_survive_browse_and_cross_request_cache_without_extra_fetches(account_cache):
    _, _, fetch, detail = account_cache
    modules = ["d", "z", "t", "m", "l", "future-module", "", None]
    fetch.return_value = [
        YoungActivity(id=f"item-{index}", name="合成艺术志愿讲座", category="系列项目", module=module)
        for index, module in enumerate(modules)
    ]
    service = CampusService()
    with account():
        fresh = service.activities(limit=0, student_id="SYNTHETIC_A")
    with account():
        cached = service.activities(limit=0, student_id="SYNTHETIC_A")
    for response in (fresh, cached):
        assert [item["module"] for item in response["items"]] == modules
        assert [item["category"] for item in response["items"]] == ["系列项目"] * 8
        assert response["complete"] is True
        assert response["total"] == response["count"] == 8
    assert cached["fetched_at"] == fresh["fetched_at"]
    assert fetch.call_count == 1
    assert detail.call_count == 0


def test_activity_dto_does_not_infer_a_missing_module_from_title_or_project_type():
    service = CampusService(activity_provider=lambda **kwargs: {
        "activities": [{"id": "legacy", "name": "体育与志愿服务合成活动", "category": "单次项目"}],
        "total_enrolment": 1,
        "source": "实时数据",
    })
    response = service.activities(limit=0, student_id="SYNTHETIC_A")
    assert response["items"][0]["module"] is None
    assert response["items"][0]["category"] == "单次项目"
    assert response["complete"] is True


def test_detail_is_lazy_cached_and_projects_only_display_fields(account_cache):
    _, _, fetch, detail = account_cache
    service = CampusService()
    with account():
        service.activities(limit=0, student_id="SYNTHETIC_A")
        assert detail.call_count == 0
        value = service.activity_detail("item-1", "SYNTHETIC_A")
    with account():
        again = service.activity_detail("item-1", "SYNTHETIC_A")
    assert value["item"]["location"] == "合成活动室"
    assert again["item"] == value["item"]
    assert "token" not in str(value)
    assert detail.call_count == 1
    assert fetch.call_count == 1


def test_anonymous_activity_list_does_not_inherit_any_account_cache(account_cache):
    with account():
        CampusService().activities(limit=0, student_id="SYNTHETIC_A")
    assert CampusService().activities(limit=0)["source"]["kind"] == "unavailable"


def test_browser_promoted_school_identity_owns_activity_snapshot(account_cache):
    with account():
        assert CampusService().activities(limit=0)["owner"] == {"student_id": "SYNTHETIC_A"}


def test_detail_invalid_school_context_is_a_structured_auth_error(account_cache):
    from xiaowo_web.errors import ApiError
    with account() as client:
        client._logged_in = False
        with pytest.raises(ApiError) as captured:
            CampusService().activity_detail("item-1", "SYNTHETIC_A")
    assert captured.value.status_code == 409


def test_normal_activity_api_cross_request_cache_force_refresh_and_lazy_detail(young_api, monkeypatch):
    fetch = Mock(return_value=[YoungActivity(id="activity-1", name="合成列表", description="摘要")])
    detail = Mock(return_value={"placeInfo": "合成活动室", "baseContent": "完整介绍"})
    monkeypatch.setattr(YoungRequestService, "fetch_enrolment_activities", lambda self: fetch())
    monkeypatch.setattr(YoungRequestService, "fetch_item_detail", lambda self, item_id: detail(item_id))
    token = young_api.login()
    path = "/api/v1/campus/activities"
    auth = headers(token)
    first = young_api.client.get(path + "?limit=0", headers=auth)
    assert first.status_code == 200
    assert first.json()["complete"] is True
    assert first.json()["owner"] == {"student_id": "TEST-A"}
    again = young_api.client.get(path + "?limit=0", headers=auth)
    assert again.json()["fetched_at"] == first.json()["fetched_at"]
    assert fetch.call_count == 1
    assert detail.call_count == 0
    subset = young_api.client.get(path + "?query=合成&limit=0", headers=auth)
    assert subset.json()["complete"] is False
    assert fetch.call_count == 1
    forced = young_api.client.get(path + "?limit=0&refresh=true", headers=auth)
    assert forced.status_code == 200
    assert fetch.call_count == 2
    assert young_api.client.get(path + "/activity-1", headers=auth).json()["item"]["location"] == "合成活动室"
    assert young_api.client.get(path + "/activity-1", headers=auth).status_code == 200
    assert detail.call_count == 1
    assert young_api.client.get(path + "/unknown", headers=auth).status_code == 404
    assert young_api.client.get(path + "/activity-1").status_code == 401


def test_qa_query_keeps_recommendation_and_optional_enrichment(account_cache, monkeypatch):
    from types import SimpleNamespace
    from services.activity_recommender import FreeTimeMatcher
    monkeypatch.setattr("services.service_container.ServiceContainer", lambda: SimpleNamespace(db=object()))
    schedule = Mock(return_value=None)
    enrichment = Mock(side_effect=lambda rows: rows)
    monkeypatch.setattr(FreeTimeMatcher, "from_db", schedule)
    monkeypatch.setattr("services.activity_profile.get_profile", lambda *args: None)
    monkeypatch.setattr(activity_tools, "_enrich_places", enrichment)
    with account():
        result = activity_tools.query_activities.invoke({"limit": 0})
    assert result["count"] == 1
    assert schedule.call_count == 1
    assert enrichment.call_count == 1


def test_deleted_account_cache_cannot_be_refilled_by_late_school_list(account_cache):
    from services.personal_resource_cache import CacheInvalidated
    cache, _, fetch, _ = account_cache
    def deleted_during_fetch():
        cache.delete_owner("SYNTHETIC_A")
        return [YoungActivity(id="late", name="迟到活动")]
    fetch.side_effect = deleted_during_fetch
    with account(), pytest.raises(CacheInvalidated):
        activity_tools._fetch_enrolment_cached()
    assert cache.describe("SYNTHETIC_A") == []


def test_explicit_revocation_blocks_cached_detail_before_response(account_cache, monkeypatch):
    from xiaowo_web.errors import ApiError
    cache, _, _, _ = account_cache
    with account():
        CampusService().activity_detail("item-1", "SYNTHETIC_A")
    with account() as client:
        original = cache.fetch
        def revoke(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[2] == "young_activity_detail":
                client._logged_in = False
            return result
        monkeypatch.setattr(cache, "fetch", revoke)
        with pytest.raises(ApiError):
            CampusService().activity_detail("item-1", "SYNTHETIC_A")
