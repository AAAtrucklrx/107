from contextlib import closing

import httpx
import pytest

from campus_kb.entities import Scholar, apply_scholar, org_unit_id
from campus_kb.retrieval import CampusKBRetriever
from campus_kb.store import open_db


INSTITUTION = "https://institution.ustc.edu.cn"
TEAM = "https://team.ustc.edu.cn"
LAB = INSTITUTION + "/example/zh_CN/index.htm"
PROFILE = "https://faculty.ustc.edu.cn/example/zh_CN/index.htm"


@pytest.fixture
def labs_db(tmp_path, monkeypatch):
    from campus_kb.entities import collect_labs

    with closing(open_db(tmp_path / "campus.db")) as db:
        apply_scholar(db, Scholar("张三", PROFILE))
        apply_scholar(db, Scholar("同名", PROFILE.replace("example", "one"), research_areas="网络安全"))
        apply_scholar(db, Scholar("同名", PROFILE.replace("example", "two")))
        calls = []
        intro = ["探索弱监督目标识别，测试联系号码 138-1234-5678 和 private@example.org。"]

        def respond(request):
            calls.append(str(request.url))
            host, path = request.url.host, request.url.path
            if path == "/robots.txt":
                return httpx.Response(404)
            if host == "team.ustc.edu.cn" and path == "/":
                return httpx.Response(200, text="""
                    <ul class="list_box3"><li><a href="/group/zh_CN/index.htm">公开量子团队</a>
                    <p>负责人：同名</p><p>研究方向：量子信息</p></li></ul>""")
            if path == "/syslb.jsp":
                return httpx.Response(200, text="""
                    <div class="row_team"><h2><a href="http://institution.ustc.edu.cn/example/zh_CN/index.htm">
                    公开视觉实验室</a></h2>
                    <h2><a href="/class/zh_CN/index.htm">中国科大班级主页——9206</a></h2>
                    <h2><a href="/system/tipmsg.jsp">待开通实验室</a></h2>
                    <h2><a href="https://example.com/other/zh_CN/index.htm">校外实验室</a></h2>
                    </div>""")
            if path == "/team_list.jsp":
                if "PAGENUM" not in request.url.params:
                    return httpx.Response(200, text="""
                        <ul class="list_box5"><li><a href="/group/en/index.htm">公开量子团队</a></li></ul>
                        <a href="?PAGENUM=2">下页</a>""")
                return httpx.Response(200, text="""
                  <ul class="list_box5"><li><a href="/empty/zh_CN/index.htm">停用团队</a></li></ul>""")
            if host == "institution.ustc.edu.cn" and path == "/example/zh_CN/index.htm":
                return httpx.Response(200, text=f"""
                    <h1>公开视觉实验室</h1>
                    <p>负责人：张三教授</p><p>所属院系：计算机学院</p>
                    <div class="intro-t"><h3>团队简介</h3><p>{intro[0]}</p></div>
                    <a href="/example/zh_CN/zdylm/1/list/index.htm">研究方向</a>""")
            if path == "/example/zh_CN/zdylm/1/list/index.htm":
                return httpx.Response(200, text='<div class="format_content"><p>计算机视觉与目标识别</p></div>')
            if path == "/group/en/index.htm":
                return httpx.Response(200, text="""
                     <h2>公开量子团队</h2>""")
            if path == "/empty/zh_CN/index.htm":
                return httpx.Response(302, headers={"Location": "/system/tipmsg.jsp?value=no"})
            if path == "/system/tipmsg.jsp" and request.url.params:
                return httpx.Response(200, text="<title>主页未开通</title>")
            raise AssertionError(f"unexpected request: {request.url}")

        client = httpx.Client
        monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
        monkeypatch.setattr("campus_kb.guards.time.sleep", lambda seconds: None)
        yield db, tmp_path / "campus.db", lambda: collect_labs(db), calls, intro


def test_collect_labs_paginated_official_pages_and_non_destructive_enrich(labs_db):
    db, _, collect, calls, intro = labs_db
    runs = collect()
    assert all(run.status == "成功" for run in runs)
    assert TEAM + "/team_list.jsp?PAGENUM=2" in calls
    assert not any("class/zh_CN" in url or "example.com" in url for url in calls)
    rows = db.execute("SELECT * FROM research_labs WHERE is_active=1 ORDER BY id").fetchall()
    assert len(rows) == 2
    lab, team = rows
    assert (lab["lab_url"], lab["leader_name"], lab["org_unit_id"]) == (LAB, "张三", org_unit_id(db, "计院"))
    assert "138" not in lab["summary"] and "private@example.org" not in lab["summary"]
    active = db.execute("SELECT * FROM scholars WHERE id=?", (lab["scholar_id"],)).fetchone()
    assert active["is_active"] and active["research_areas"] == "计算机视觉与目标识别"
    assert active["org_unit_id"] == lab["org_unit_id"]
    assert team["scholar_id"] is None
    assert team["leader_name"] == "同名" and team["research_areas"] == "量子信息"
    assert db.execute("SELECT count(research_areas) FROM scholars WHERE name_zh='同名' AND is_active=1").fetchone()[0] == 1
    collect()
    assert db.execute("SELECT count(*) FROM research_labs").fetchone()[0] == 2
    intro[0] = "公开介绍更新，强调目标分割。"
    collect()
    old = db.execute("SELECT * FROM research_labs WHERE id=?", (lab["id"],)).fetchone()
    assert not old["is_active"] and old["superseded_by"]
    assert db.execute("SELECT research_areas FROM scholars WHERE id=?", (active["id"],)).fetchone()[0] == "计算机视觉与目标识别"


def test_lab_retrieval_vectors_and_clickable_source(labs_db):
    from campus_kb.vector_index import desired_chunks
    from xiaowo_web.chat.runner import _tool_records

    db, path, collect, _, _ = labs_db
    collect()
    lookup = CampusKBRetriever(db_path=path).query_faculty_and_org
    exact = lookup("公开视觉实验室的导师是谁")
    assert exact["labs"][0]["name"] == "公开视觉实验室"
    assert exact["scholars"][0]["name_zh"] == "张三"
    assert exact["scholars"][0]["source"] == "campus_kb_official"
    assert lookup("计算机视觉")["labs"][0]["lab_url"] == LAB
    assert lookup("", org_unit="计院")["labs"][0]["lab_url"] == LAB
    assert not lookup("量子信息", org_unit="计院")["labs"]
    assert not lookup("中科大有哪些国家级实验室和重点实验室")["labs"]
    assert lookup("中科大有哪些国家级实验室和重点实验室")["org_units"]
    records = _tool_records([
        {"status": "done", "tool": "query_faculty_and_org", "result": {"found": True, **exact}},
    ])
    assert any(source["display_url"] == LAB and "公开视觉实验室" in source["title"] for source, _ in records)
    chunks = {document: metadata for document, metadata in desired_chunks(db).values()
              if metadata["doc_type"] == "lab"}
    assert len(chunks) == 2
    document = next(document for document in chunks if "公开视觉实验室" in document)
    assert "张三" in document and "计算机科学与技术学院" in document
    assert "计算机视觉与目标识别" in document and chunks[document]["source_url"] == LAB


def test_lab_registry_sources_are_not_collected_as_notices(labs_db):
    from campus_kb.collectors import collect_notices

    db, _, _, calls, _ = labs_db
    for source_id in ("institution", "team", "research-platforms"):
        assert collect_notices(db, None, source_id=source_id) == []
    assert calls == []
