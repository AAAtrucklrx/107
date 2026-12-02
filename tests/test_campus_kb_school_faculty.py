from contextlib import closing
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from bs4 import BeautifulSoup

from campus_kb.collectors import SCHOOL_DIRECTORIES, collect_school_faculty, school_people
from campus_kb.entities import Scholar, apply_scholar, org_unit_id
from campus_kb.store import open_db


FIXTURES = Path(__file__).parent / "fixtures/school_faculty"
CS, PHYSICS, CHEM, MATH, INFO, CYBER = SCHOOL_DIRECTORIES
LAB = "https://ubiot.ustc.edu.cn/"
GONG = "https://faculty.ustc.edu.cn/gongwei/zh_CN/index.htm"


def mock_sites(monkeypatch, pages):
    requests = []
    client = httpx.Client

    def respond(request):
        url = str(request.url)
        requests.append(url)
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        payload = pages[url]
        if isinstance(payload, list):
            payload = payload.pop(0)
        if isinstance(payload, int):
            return httpx.Response(payload)
        if payload.endswith(".html"):
            payload = (FIXTURES / payload).read_text()
        return httpx.Response(200, text=payload)

    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr("campus_kb.guards.time.sleep", lambda _: None)
    return requests


def test_school_list_merges_only_same_unit_and_discovers_actual_lab_leader(tmp_path, monkeypatch):
    cs = replace(CS, paths=("/list",))
    base = "https://cs.ustc.edu.cn"
    pages = {
        base + "/list": [503, "cs_list.html"],
        base + "/page2": '<title>教授</title><div class="news_list"><div class="news_title">'
                         '<a href="/gong.htm">龚 伟</a></div></div><a class="next" href="/list">下一页</a>',
        base + CS.lab_catalog: '<div class="col_news_con"><p class="news_title"><a href="/intro.htm">数据实验室</a></p></div>',
        base + "/intro.htm": '<a href="https://kdelab.ustc.edu.cn/">团队主页</a>',
        "https://kdelab.ustc.edu.cn/": '<title>KDELab@USTC</title><h2>知识与数据工程实验室</h2>',
        base + "/cao.htm": "cs_profile.html", base + "/gong.htm": "<title>龚 伟</title><p>职称：教授</p>",
        LAB: "lab_home.html", LAB + "principal/list.htm": "lab_leader.html",
        LAB + "sysjj/list.htm": '<div class="sysjj">实验室信息。联系：test@example.org，13812345678。</div>',
    }
    requests = mock_sites(monkeypatch, pages)
    with closing(open_db(tmp_path / "campus.db")) as db:
        cs_id = org_unit_id(db, "计算机学院")
        apply_scholar(db, Scholar("龚　伟", GONG, org_unit_id=cs_id, research_areas="原有研究方向"))
        apply_scholar(db, Scholar("曹晨红", "https://faculty.ustc.edu.cn/other/", org_unit_id=org_unit_id(db, "物院")))
        collect = lambda: collect_school_faculty(db, directories=(cs,))
        runs = collect()
        assert [run.status for run in runs] == ["成功", "成功", "成功"]
        assert requests.count(base + "/list") == 2
        assert all("example.org" not in url and "passport" not in url and "13812345678" not in url for url in requests)
        cao, = db.execute("SELECT * FROM scholars WHERE name_zh='曹晨红' AND org_unit_id=? AND is_active=1", (cs_id,))
        assert (cao["title"], cao["research_areas"], cao["faculty_url"]) == ("特任副研究员", "无源智能网络", base + "/cao.htm")
        assert cao["source_url"] == base + "/cao.htm"
        assert db.execute("SELECT count(*) FROM scholars WHERE is_active=1").fetchone()[0] == 3
        gong, = db.execute("SELECT * FROM scholars WHERE faculty_url=? AND is_active=1", (GONG,))
        assert gong["research_areas"] == "原有研究方向" and gong["title"] == "教授"
        lab, = db.execute("SELECT * FROM research_labs WHERE is_active=1 AND lab_url=?", (LAB,))
        assert db.execute("SELECT 1 FROM research_labs WHERE name='知识与数据工程实验室'").fetchone()
        assert (lab["name"], lab["leader_name"], lab["scholar_id"]) == ("泛在无源物联网实验室", "龚伟", gong["id"])
        assert (lab["lab_url"], lab["org_unit_id"], lab["research_areas"]) == (LAB, cs_id, "无源网络")
        assert "13812345678" not in lab["summary"] and "example.org" not in lab["summary"]
        pages[base + "/list"] = "cs_list.html"
        collect()
        assert db.execute("SELECT count(*) FROM research_labs").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM scholars").fetchone()[0] == 4


def test_directory_only_rows_and_isolated_failed_site(tmp_path, monkeypatch):
    cs = replace(CS, paths=("/unavailable",), lab_catalog="")
    math_url = "https://math.ustc.edu.cn" + MATH.paths[0]
    pages = {"https://cs.ustc.edu.cn/unavailable": 503, math_url: "math_table.html"}
    requests = mock_sites(monkeypatch, pages)
    with closing(open_db(tmp_path / "campus.db")) as db:
        for _ in range(2):
            failed, ok = collect_school_faculty(db, directories=(cs, MATH))
            assert failed.status == "失败" and "warning" in failed.notes[0] and "503" in failed.notes[0]
            assert ok.status == "成功" and ok.fetched == 3
        rows = {row["name_zh"]: row for row in db.execute("SELECT * FROM scholars")}
        assert len(rows) == 3
        assert rows["王五"]["title"] == "教授" and rows["王五"]["research_areas"] == "代数测试"
        assert all(row["faculty_url"] is None and row["source_url"] == math_url for row in rows.values())
        assert "13812345678" not in rows["赵六"]["research_areas"] and rows["赵六"]["email_prefix"] is None
        assert not any("example.org" in url for url in requests)


def test_collect_lab_from_preexisting_profile_and_skip_unlabeled_leader(tmp_path, monkeypatch):
    mock_sites(monkeypatch, {
        GONG: f'<a href="{LAB}">合作课题组</a><a href="https://others.invalid/">其他</a>',
        LAB: '<title>关联实验室</title><p>研究方向：协作研究</p>',
    })
    with closing(open_db(tmp_path / "campus.db")) as db:
        apply_scholar(db, Scholar("龚伟", GONG))
        runs = collect_school_faculty(db, directories=(), scan_existing=True)
        assert all(run.status == "成功" for run in runs)
        row, = db.execute("SELECT * FROM research_labs")
        assert row["research_areas"] == "协作研究" and row["leader_name"] is None and row["scholar_id"] is None

@pytest.mark.parametrize(("site", "title", "area"), [
    (PHYSICS, None, None), (CHEM, "特任研究员", "无机化学"),
    (INFO, None, "微波系统"), (CYBER, None, None),
])
def test_other_school_directory_layouts(site, title, area):
    soup = BeautifulSoup((FIXTURES / "school_layouts.html").read_text(), "html.parser")
    teacher, = school_people(soup, site, f"https://{site.host}{site.paths[0]}", 42)
    assert (teacher.name_zh, teacher.title, teacher.research_areas) == ("张三", title, area)
    assert teacher.faculty_url == f"https://{site.host}/zhang.htm"


@pytest.mark.parametrize("host", ["outside.example", "*.ustc.edu.cn", "passport.ustc.edu.cn"])
def test_cli_rejects_nonpublic_lab_hosts_before_opening_db(monkeypatch, host):
    import sys

    from scripts.sync_campus_kb import main

    monkeypatch.setattr(sys, "argv", ["sync_campus_kb", "--collect-linked-labs", "--lab-host", host])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
