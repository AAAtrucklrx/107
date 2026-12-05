"""请求级教务会话（方案 B）：cookie 解包 → CASClient 注入（2026-10-23）。"""
from __future__ import annotations

import pytest

from services.jw_session import (
    client_from_cookie_blob, current_client, reset_client, set_client,
)
from services.session_vault import SessionVault

COOKIES = [
    {"name": "SOURCEID_TGC", "value": "T" * 32, "domain": "id.ustc.edu.cn", "path": "/"},
    {"name": "SESSION", "value": "S" * 32, "domain": "jw.ustc.edu.cn", "path": "/"},
]


class _Settings:
    session_vault_key = "unit-test-key"
    session_vault_ttl_seconds = 600


def test_blob_builds_client_with_cookies():
    vault = SessionVault(_Settings.session_vault_key, ttl_seconds=600)
    client = client_from_cookie_blob(vault.seal(COOKIES), settings=_Settings)
    assert client is not None
    assert {c.name for c in client.session.cookies} == {"SOURCEID_TGC", "SESSION"}
    assert client.probe_jw_session  # 方法存在（未调用，不触网）


def test_missing_or_invalid_blob_returns_none():
    assert client_from_cookie_blob(None, settings=_Settings) is None
    assert client_from_cookie_blob("garbage", settings=_Settings) is None


def test_disabled_vault_returns_none():
    class _Disabled:
        session_vault_key = ""
        session_vault_ttl_seconds = 600

    vault = SessionVault("k", ttl_seconds=600)
    assert client_from_cookie_blob(vault.seal(COOKIES), settings=_Disabled) is None


def test_contextvar_set_and_reset():
    sentinel = object()
    token = set_client(sentinel)
    try:
        assert current_client() is sentinel
    finally:
        reset_client(token)
    assert current_client() is None


def test_cas_prefers_request_client(monkeypatch):
    from tools import course_tools

    sentinel = object()
    token = set_client(sentinel)
    try:
        assert course_tools._cas() is sentinel
    finally:
        reset_client(token)


def test_identity_resolves_data_id_from_redirect_for_freshman_without_grades(monkeypatch):
    import requests
    import services.jw_session as jw
    from services.cas_client import CASClient

    monkeypatch.setattr(jw, "_identity_cache", {})
    base = "https://jw.ustc.edu.cn"

    def fake_send(_session, request, **kwargs):
        resp = requests.Response()
        resp.request, resp.url = request, request.url
        if request.url == f"{base}/for-std/grade/sheet/getSemesters":
            resp.status_code = 200
            resp._content = b"[]"
        elif request.url == f"{base}/for-std/student-info":
            assert kwargs.get("allow_redirects") is False
            resp.status_code = 302
            resp.headers["Location"] = "/for-std/student-info/info/512345"
            resp._content = b""
        elif request.url == f"{base}/for-std/student-info/info/512345":
            resp.status_code = 200
            resp._content = (
                "<dl><dt>学号</dt><dd>PB26000099</dd><dt>姓名</dt><dd>新生同学</dd>"
                "<dt>所在学院</dt><dd>少年班学院</dd><dt>所修专业</dt><dd>01101计算机科学与技术</dd>"
                "<dt>年级</dt><dd>2026</dd></dl>"
            ).encode("utf-8")
        else:
            raise AssertionError(f"unexpected url: {request.url}")
        resp.encoding = "utf-8"
        return resp

    monkeypatch.setattr(requests.Session, "send", fake_send)
    client = CASClient()
    client._logged_in = True
    try:
        info = jw.identity_for_client(client)
        assert client.student_data_id == 512345
        assert info["student_id"] == "PB26000099"
        assert info["name"] == "新生同学"
        assert info["major"] == "计算机科学与技术"
    finally:
        client.session.close()


def test_identity_failure_is_not_negative_cached(monkeypatch):
    import services.jw_session as jw
    from services.cas_client import CASClient

    monkeypatch.setattr(jw, "_identity_cache", {})
    attempts = {"count": 0}

    class _FlakyClient(CASClient):
        def resolve_student_data_id(self):
            attempts["count"] += 1
            return None if attempts["count"] == 1 else 512346

        def get_student_info_page(self, data_id=None):
            return {"profile": {"学号": "PB26000100", "姓名": "重试同学"}}

    client = _FlakyClient()
    client._logged_in = True
    try:
        assert jw.identity_for_client(client) == {}
        second = jw.identity_for_client(client)
        assert second["student_id"] == "PB26000100"
        assert second["name"] == "重试同学"
        assert attempts["count"] == 2
    finally:
        client.session.close()


def test_identity_falls_back_to_course_table_vm_when_profile_lacks_name_and_no_grades(monkeypatch):
    import json
    import requests
    import services.jw_session as jw
    from services.cas_client import CASClient

    monkeypatch.setattr(jw, "_identity_cache", {})
    base = "https://jw.ustc.edu.cn"

    def fake_send(_session, request, **kwargs):
        resp = requests.Response()
        resp.request, resp.url = request, request.url
        if request.url == f"{base}/for-std/grade/sheet/getSemesters":
            resp.status_code = 200
            resp._content = json.dumps([{"id": 461, "current": True}]).encode("utf-8")
        elif request.url.startswith(f"{base}/for-std/grade/sheet/getGradeList"):
            resp.status_code = 200
            resp._content = json.dumps({"semesters": []}).encode("utf-8")
        elif request.url == f"{base}/for-std/student-info":
            resp.status_code = 302
            resp.headers["Location"] = "/for-std/student-info/info/512347"
            resp._content = b""
        elif request.url == f"{base}/for-std/student-info/info/512347":
            resp.status_code = 200
            # 模拟真实教务档案页：有学院/专业/年级，但没有姓名和学号 dt/dd
            resp._content = (
                "<dl><dt>所在学院</dt><dd>信息科学技术学院</dd>"
                "<dt>所修专业</dt><dd>01101计算机科学与技术</dd><dt>年级</dt><dd>2026</dd></dl>"
            ).encode("utf-8")
        elif request.url == f"{base}/for-std/course-table/semester/461/print-data/512347":
            resp.status_code = 200
            resp._content = json.dumps({
                "studentTableVm": {
                    "code": "PB26000101",
                    "name": "大一新生",
                    "department": "信息科学技术学院",
                    "major": "计算机科学与技术",
                    "grade": "2026",
                    "activities": [],
                }
            }).encode("utf-8")
        else:
            raise AssertionError(f"unexpected url: {request.url}")
        resp.encoding = "utf-8"
        return resp

    monkeypatch.setattr(requests.Session, "send", fake_send)
    client = CASClient()
    client._logged_in = True
    try:
        info = jw.identity_for_client(client)
        assert client.student_data_id == 512347
        assert info["student_id"] == "PB26000101"
        assert info["name"] == "大一新生"
        assert info["major"] == "计算机科学与技术"
    finally:
        client.session.close()
