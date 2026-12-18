"""School response contracts: complete pagination and own nonempty program tree."""
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from services.cas_client import CASClient
import services.cas_client as cas_module


@pytest.fixture
def client():
    value = CASClient()
    value._logged_in = True
    value._student_data_id = 12345
    yield value
    value.session.close()


def program_page(client, monkeypatch, html, *, owner=12345):
    response = requests.Response()
    response.status_code = 200
    response.url = f"https://jw.ustc.edu.cn/for-std/program/info/{owner}"
    response._content = html.encode()
    monkeypatch.setattr(client.session, "get", lambda *args, **kwargs: response)


TREE = {"children": [{"planCourses": [{"course": {"code": "TEST101"}}]}]}


def test_program_accepts_boolean_attachment_and_repeated_same_identifier(client, monkeypatch):
    program_page(client, monkeypatch,
                 "var p={'hasAttachment':false, 'id':321, 'major':{}};"
                 'var q={"hasAttachment":true,"id":321,"logs":[]};')
    monkeypatch.setattr(client, "get_json", lambda path: TREE if path.endswith("/321") else {})
    assert client.get_my_program_tree() == TREE


def test_program_preserves_root_quota_when_courses_are_in_submodules(client, monkeypatch):
    program_page(client, monkeypatch, "{'hasAttachment':null,'id':321,'logs':[]}")
    tree = {"requireInfo": {"requiredCredits": 7}, "subModules": TREE["children"]}
    monkeypatch.setattr(client, "get_json", lambda path: tree)
    assert client.get_my_program_tree() == tree


@pytest.mark.parametrize("html", [
    "{'hasAttachment':null,'id':0,'logs':[]}",
    "{'hasAttachment':null,'id':-1,'logs':[]}",
    "{'hasAttachment':null,'id':321,'logs':[]};{'hasAttachment':false,'id':322,'major':{}}",
    "<html>Authentication required</html>",
])
def test_program_rejects_missing_zero_negative_or_ambiguous_identifier(client, monkeypatch, html):
    program_page(client, monkeypatch, html)
    requested = []
    monkeypatch.setattr(client, "get_json", lambda path: requested.append(path) or TREE)
    assert "error" in client.get_my_program_tree()
    assert not requested


def test_program_rejects_other_students_page(client, monkeypatch):
    program_page(client, monkeypatch, "{'hasAttachment':null,'id':321,'logs':[]}", owner=99999)
    monkeypatch.setattr(client, "get_json", lambda path: TREE)
    assert "error" in client.get_my_program_tree()


@pytest.mark.parametrize("tree", [{}, {"children": [], "planCourses": []},
                                  {"children": [{"planCourses": [{}]}]}])
def test_program_rejects_course_free_shell(client, monkeypatch, tree):
    program_page(client, monkeypatch, "{'hasAttachment':null,'id':321,'logs':[]}")
    monkeypatch.setattr(client, "get_json", lambda path: tree)
    assert "error" in client.get_my_program_tree()


def page(rows, current=1, total=3, per_page=2, total_pages=2):
    return {"data": rows, "_page_": {"currentPage": current, "rowsInPage": len(rows),
            "rowsPerPage": per_page, "totalRows": total, "totalPages": total_pages}, "_sorts_": []}


def lesson_transport(client, monkeypatch, results):
    calls = []
    def get_json(path, **kwargs):
        query = parse_qs(urlsplit(path).query)
        calls.append(query)
        assert query["queryPage__"] == ["1,50"]
        field = next((name for name in query if name != "queryPage__"), "")
        return results[field]
    monkeypatch.setattr(client, "get_json", get_json)
    return calls


def test_lessons_default_page_discloses_full_school_total(client, monkeypatch):
    calls = lesson_transport(client, monkeypatch, {"": page([{"id": 11}, {"id": 12}])})
    result = client.search_all_lessons(461)
    assert result == {"data": [{"id": 11}, {"id": 12}], "total": 3,
                      "matched_at_least": 3, "truncated": True}
    assert len(calls) == 1


def test_keyword_uses_school_filters_and_deduplicates_overlapping_matches(client, monkeypatch):
    empty = page([], total=0, per_page=50, total_pages=0)
    row = {"id": 901, "courseName": "数学"}
    calls = lesson_transport(client, monkeypatch, {
        "courseNameZhLike": page([row], total=1, per_page=50, total_pages=1),
        "courseCodeLike": empty,
        "teacherNameLike": page([row], total=1, per_page=50, total_pages=1),
        "codeLike": empty,
    })
    result = client.search_all_lessons(461, keyword=" 数学 ")
    assert result == {"data": [row], "total": 1, "matched_at_least": 1, "truncated": False}
    assert {next(k for k in query if k != "queryPage__") for query in calls} == {
        "courseNameZhLike", "courseCodeLike", "teacherNameLike", "codeLike"}
    assert all("数学" in next(v for k, v in query.items() if k != "queryPage__") for query in calls)


def test_keyword_partial_union_has_no_invented_exact_total(client, monkeypatch):
    empty = page([], total=0, per_page=50, total_pages=0)
    lesson_transport(client, monkeypatch, {
        "courseNameZhLike": page([{"id": 11}, {"id": 12}]),
        "courseCodeLike": empty,
        "teacherNameLike": page([{"id": 12}], total=1, per_page=50, total_pages=1),
        "codeLike": empty,
    })
    result = client.search_all_lessons(461, keyword="math")
    assert result["truncated"] is True
    assert result["total"] is None
    assert result["matched_at_least"] == 3
    assert len(result["data"]) == 2


@pytest.mark.parametrize("value", [
    {"data": []}, {"data": ["invalid"], "_page_": {}},
    page([{"id": 1}], current=2, total=1, total_pages=1),
    page([{"id": 1}, {"id": 1}]),
    page([], total=3),
    {"error": "upstream unavailable"},
])
def test_lessons_rejects_unknown_incomplete_or_duplicate_page(client, monkeypatch, value):
    monkeypatch.setattr(client, "get_json", lambda *args, **kwargs: value)
    result = client.search_all_lessons(461)
    assert isinstance(result, dict) and result.get("error")


def test_keyword_one_failed_field_does_not_claim_complete_results(client, monkeypatch):
    lesson_transport(client, monkeypatch, {
        "courseNameZhLike": page([{"id": 11}], total=1, per_page=50, total_pages=1),
        "courseCodeLike": {"error": "upstream unavailable"},
    })
    result = client.search_all_lessons(461, keyword="math")
    assert result.get("error")
    assert "data" not in result


def test_lessons_accepts_confirmed_empty_semester(client, monkeypatch):
    monkeypatch.setattr(client, "get_json", lambda *args, **kwargs:
                        page([], total=0, per_page=50, total_pages=0))
    assert client.search_all_lessons(461) == {
        "data": [], "total": 0, "matched_at_least": 0, "truncated": False}


def test_lessons_rejects_cross_student_scope(client, monkeypatch):
    monkeypatch.setattr(client, "get_json", lambda *args, **kwargs: [{"id": 1}])
    assert "error" in client.search_all_lessons(461, data_id=99999)


def test_lessons_stops_when_overall_budget_expires(client, monkeypatch):
    clock = iter([0.0, 0.0, 1.0, 31.0])
    monkeypatch.setattr(cas_module, "monotonic", lambda: next(clock))
    calls = lesson_transport(client, monkeypatch, {
        "courseNameZhLike": page([{"id": 11}], total=1, per_page=50, total_pages=1),
    })
    assert "error" in client.search_all_lessons(461, keyword="math")
    assert len(calls) == 1


def test_json_error_does_not_log_private_path_or_exception(client, monkeypatch, caplog):
    def get(*args, **kwargs):
        raise requests.RequestException("synthetic-private-response")
    monkeypatch.setattr(client.session, "get", get)
    result = client.get_json("/for-std/program/info/12345")
    assert result.get("error")
    assert "synthetic-private-response" not in caplog.text
    assert "12345" not in caplog.text
    assert "synthetic-private-response" not in result["error"]


def test_json_request_respects_remaining_deadline(client, monkeypatch):
    response = requests.Response()
    response.status_code = 200
    response._content = b"[]"
    timeouts = []
    def get(*args, **kwargs):
        timeouts.append(kwargs["timeout"])
        return response
    monkeypatch.setattr(client.session, "get", get)
    assert client.get_json("/test", timeout=2.5) == []
    assert timeouts == [2.5]


def test_cas_outgoing_request_identifies_the_application_honestly(client, monkeypatch):
    headers = []
    def send(request, **kwargs):
        headers.append(request.headers["User-Agent"])
        response = requests.Response()
        response.status_code = 200
        response._content = b"[]"
        return response
    monkeypatch.setattr(client.session, "send", send)
    assert client.get_json("/synthetic-contract") == []
    assert headers == ["XiaowaAssistant/1.0"]
