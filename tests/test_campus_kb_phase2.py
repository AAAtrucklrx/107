from contextlib import closing
from pathlib import Path

import chromadb
from chromadb.config import Settings
import httpx
import pymupdf
import pytest

from campus_kb.collectors import collect_notices
from campus_kb.reconciler import Reconciler
from campus_kb.store import Notice, open_db


@pytest.fixture
def db(tmp_path):
    with closing(open_db(tmp_path / "campus.db")) as connection:
        yield connection


def make_pdf(body=None):
    with pymupdf.open() as document:
        page = document.new_page()
        if body:
            page.insert_text((72, 72), body)
            for x in (72, 155, 250):
                page.draw_line((x, 100), (x, 160))
            for y in (100, 130, 160):
                page.draw_line((72, y), (250, y))
            for y, left, right in ((120, "Item", "Value"), (150, "Credits", "12")):
                page.insert_text((80, y), left)
                page.insert_text((165, y), right)
        return document.tobytes()


def test_pdf_extracts_text_and_markdown_table():
    from campus_kb.pdf_ingest import parse_pdf

    parsed = parse_pdf(make_pdf("An official policy establishing the undergraduate academic requirements."))
    assert not parsed.needs_ocr
    assert "undergraduate academic requirements" in parsed.content
    assert "| Item | Value |" in parsed.content
    assert "| Credits | 12 |" in parsed.content


def test_scan_is_archived_but_never_ingested(db, tmp_path):
    from campus_kb.pdf_ingest import PdfLink, ingest_pdf

    url = "https://www.teach.ustc.edu.cn/scan.pdf"
    payload = make_pdf()
    response = httpx.Response(200, content=payload, request=httpx.Request("GET", url))
    decision = ingest_pdf(db, Reconciler(db, tmp_path), "teach-pdf",
                          PdfLink(url, "扫描件"), response, tmp_path / "snapshots")
    assert decision[0] == "needs_ocr"
    row = db.execute("SELECT storage_path FROM raw_snapshots WHERE source_url=?", (url,)).fetchone()
    assert Path(row["storage_path"]).read_bytes() == payload
    assert db.execute("SELECT count(*) FROM policy_docs").fetchone()[0] == 0


def test_policy_version_against_local_sections_and_database(db, tmp_path):
    from campus_kb.reconciler import Policy

    (tmp_path / "本科学习指南_学分.md").write_text(
        "# 学分与培养方案\n\n## 最后更新\n2026-10-01\n\n## 正文\n依据教务处《2025本科学习指南》。",
        encoding="utf-8",
    )
    reconciler = Reconciler(db, tmp_path)

    def candidate(year):
        return Policy("teach-pdf", f"https://www.teach.ustc.edu.cn/{year}.pdf",
                      f"中国科学技术大学本科学习指南（{year}）",
                      f"{year}政策正文 13800138000", published_at=f"{year}-08-15")

    from dataclasses import replace

    assert reconciler.apply_policy(candidate(2024))[0] == "SKIP_STALE"
    repost = replace(candidate(2024), title="本科生学习指南2024版", published_at="2026-10-12")
    assert reconciler.apply_policy(repost)[0] == "SKIP_STALE"
    assert reconciler.apply_policy(candidate(2026))[0] == "UPGRADE"
    assert reconciler.apply_policy(candidate(2027))[0] == "UPGRADE"
    assert reconciler.apply_policy(candidate(2026))[0] == "SKIP_STALE"
    old, new = db.execute("SELECT * FROM policy_docs ORDER BY id").fetchall()
    assert (old["is_active"], old["superseded_by"], new["is_active"]) == (0, new["id"], 1)
    assert "13800138000" not in new["content_text"]


def test_scholar_anchors_and_read_only_course_links(db, tmp_path):
    import sqlite3

    from campus_kb.entities import Scholar, apply_scholar, link_course_teachers

    course = tmp_path / "courses with spaces.db"
    with closing(sqlite3.connect(course)) as connection, connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE teachers (id INTEGER PRIMARY KEY, name TEXT)")
        connection.executemany("INSERT INTO teachers(name) VALUES (?)",
                               [("张三",), ("李四",), ("李四",), ("王五",)])
    original = course.read_bytes()

    def candidate(name, prefix, title=None, date=None):
        return Scholar(name, f"https://faculty.ustc.edu.cn/{prefix}/zh_CN/index.htm",
                       email_prefix=prefix, title=title, published_at=date)

    assert apply_scholar(db, candidate("张三", "zhang-a"))[0] == "NEW"
    assert apply_scholar(db, candidate("张三", "zhang-a", "副教授"))[0] == "ENRICH"
    assert apply_scholar(db, candidate("张三", "zhang-a", "教授", "2025-01-01"))[0] == "UPGRADE"
    assert apply_scholar(db, candidate("张三", "zhang-a", "讲师", "2024-01-01"))[0] == "SKIP_STALE"
    assert apply_scholar(db, candidate("李四", "lisi"))[0] == "NEW"
    assert apply_scholar(db, candidate("王五", "wangwu"))[0] == "NEW"
    assert link_course_teachers(db, course)[0] == 2
    assert apply_scholar(db, candidate("张三", "zhang-b"))[0] == "NEW"
    assert link_course_teachers(db, course)[0] == 1
    links = db.execute(
        "SELECT email_prefix, course_db_teacher_name FROM scholars WHERE is_active=1"
    ).fetchall()
    assert dict(map(tuple, links)) == {
        "zhang-a": None, "zhang-b": None, "lisi": None, "wangwu": "王五",
    }
    assert course.read_bytes() == original
    assert list(tmp_path.glob("courses with spaces.db-*")) == []


def test_org_aliases_and_public_profile_fields(db):
    from campus_kb.entities import org_unit_id, parse_faculty, seed_org_units

    seed_org_units(db)
    assert org_unit_id(db, "中国科学技术大学计算机学院") == org_unit_id(db, "计院")
    assert org_unit_id(db, "火灾科学国家重点实验室") == org_unit_id(db, "FIRE")
    assert org_unit_id(db, "SZ") == org_unit_id(db, "苏州高研院")
    assert org_unit_id(db, "陌生学院") is None
    management = org_unit_id(db, "管理学院")
    assert org_unit_id(db, "科技商学院、管理学院") == management
    assert org_unit_id(db, "外部机构/科技商学院，物理学院") == management
    assert org_unit_id(db, "安徽省立医院") == org_unit_id(db, "中国科学技术大学附属第一医院")
    assert org_unit_id(db, "安徽省立医院") is not None
    page = """
    <div class="teacher_info"><h3>李四</h3><p>英文名：Si Li</p>
    <p>职称：教授</p><p>所在单位：计算机学院</p>
    <p>邮箱：public-id@ustc.edu.cn</p><p>办公电话：0551-63600001</p>
    <p>研究方向：计算机视觉</p></div>"""
    scholar = parse_faculty(db, page, "https://faculty.ustc.edu.cn/lisi/zh_CN/index.htm")
    assert scholar.name_en == "Si Li"
    assert scholar.email_prefix == "public-id"
    assert scholar.title == "教授"
    assert scholar.research_areas == "计算机视觉"
    assert scholar.org_unit_id == org_unit_id(db, "计院")
    assert scholar.office_phone == "0551-63600001"


@pytest.mark.parametrize("phone", ["+86-551-63600046", "86-551-63600046", "0551-63600046"])
def test_office_phone_allows_public_landline_and_redacts_private_values(phone):
    from campus_kb.guards import redact_office_phone

    assert redact_office_phone(phone) == phone
    assert redact_office_phone("13800138000") == "[已脱敏]"
    assert redact_office_phone("11010519491231002X") == "[已脱敏]"
    assert redact_office_phone(phone + " / 13800138000") == "[已脱敏]"


def test_library_rss_500_falls_back_to_public_html(db, tmp_path, monkeypatch):
    original_client = httpx.Client

    def respond(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/feed/":
            return httpx.Response(500)
        if request.url.host == "lib.ustc.edu.cn" and request.url.path == "/":
            return httpx.Response(200, text="""<div id="section2"><div class="new-item"><ul>
              <li><a href="/notice/1"><span class="title">图书馆开放时间调整通知</span>
              <span class="date">2026-11-28</span></a></li>
              </ul></div></div>""")
        return httpx.Response(404)

    monkeypatch.setattr("campus_kb.collectors.httpx.Client",
                        lambda **kw: original_client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr("campus_kb.guards.time.sleep", lambda seconds: None)
    runs = collect_notices(db, Reconciler(db, tmp_path), snapshots=tmp_path / "snapshots",
                           source_id="library")
    assert len(runs) == 1 and runs[0].status != "失败"
    assert "HTTP 500" in " ".join(runs[0].notes)
    row = db.execute("SELECT title, published_at FROM campus_notices").fetchone()
    assert tuple(row) == ("图书馆开放时间调整通知", "2026-11-28")


def test_chroma_sync_skips_unchanged_chunks_and_clears_inactive(db, tmp_path, monkeypatch):
    from campus_kb.reconciler import Policy
    from campus_kb.vector_index import COLLECTION, build_vectors
    from knowledge.vector_store import _KeywordEmbedder

    embedder = _KeywordEmbedder()
    batches = []
    original = embedder.encode

    def encode(texts):
        batches.extend(texts)
        return original(texts)

    monkeypatch.setattr(embedder, "encode", encode)
    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (embedder, "fallback"))
    reconciler = Reconciler(db, tmp_path)
    reconciler.apply_policy(Policy(
        "teach-pdf", "https://www.teach.ustc.edu.cn/test.pdf", "测试办法",
        "这是一份官方教学政策。" * 150, published_at="2026-01-01",
    ))
    reconciler.apply(Notice("library", "https://lib.ustc.edu.cn/test", 1, "开放时间",
                            "图书馆", "图书馆通知", content_text="图书馆开放时间调整。" * 10))
    path = tmp_path / "chroma_campus"
    result = build_vectors(db, path)
    collection = chromadb.PersistentClient(
        path=str(path), settings=Settings(anonymized_telemetry=False),
    ).get_collection(COLLECTION)
    records = collection.get(include=["documents", "metadatas", "embeddings"])
    assert collection.metadata["hnsw:space"] == "cosine"
    assert result.count >= 3 and result.dimension == 384
    required = {"doc_type", "source_tier", "published_at", "is_active", "source_url",
                "doc_title", "department", "content_hash"}
    assert all(required <= metadata.keys() for metadata in records["metadatas"])
    assert {metadata["doc_type"] for metadata in records["metadatas"]} == {"policy", "notice"}
    batches.clear()
    assert build_vectors(db, path).written == 0
    assert not batches
    with db:
        db.execute("UPDATE policy_docs SET is_active=0")
    assert build_vectors(db, path).count == 1
    assert collection.get(include=["metadatas"])["metadatas"][0]["doc_type"] == "notice"


def test_empty_vector_index_can_be_filled_idempotently(db, tmp_path, monkeypatch):
    from campus_kb.vector_index import build_vectors
    from knowledge.vector_store import _KeywordEmbedder

    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (_KeywordEmbedder(), "fallback"))
    path = tmp_path / "empty-index"
    assert build_vectors(db, path).count == 0
    Reconciler(db, tmp_path).apply(Notice(
        "library", "https://lib.ustc.edu.cn/access/", 1, "数据库校外访问",
        "图书馆", "图书馆通知", content_text="图书馆校外访问数据库的操作说明。" * 10,
    ))
    assert build_vectors(db, path).written == 1
    assert build_vectors(db, path).written == 0


def test_faculty_email_anchors_revisited_urls_when_email_later_hidden(db):
    from campus_kb.entities import Scholar, apply_scholar

    home = "https://faculty.ustc.edu.cn"
    first = Scholar("张三", f"{home}/old/zh_CN/index.htm", email_prefix="zhangsan")
    moved = Scholar("张三", f"{home}/new/zh_CN/index.htm", email_prefix="zhangsan")
    hidden_old = Scholar("张三", first.faculty_url)
    hidden_new = Scholar("张三", moved.faculty_url)
    assert apply_scholar(db, first)[0] == "NEW"
    assert apply_scholar(db, moved)[0] == "ENRICH"
    assert apply_scholar(db, hidden_old)[0] == "SKIP_STALE"
    assert apply_scholar(db, hidden_new)[0] == "SKIP_STALE"
    assert db.execute("SELECT count(*) FROM scholars WHERE is_active=1").fetchone()[0] == 1


@pytest.mark.parametrize("refresh", [False, True])
def test_faculty_cli_resumes_with_least_covered_units_first(db, tmp_path, monkeypatch, refresh):
    import sys

    from campus_kb import entities
    from scripts import sync_campus_kb

    home = "https://faculty.ustc.edu.cn"
    profile = "/{}/zh_CN/index.htm"
    math = entities.org_unit_id(db, "数院")
    entities.apply_scholar(db, entities.Scholar(
        "张三", home + profile.format("existing"), org_unit_id=math,
    ))
    entities.apply_scholar(db, entities.Scholar("王五", home + profile.format("inactive")))
    with db:
        db.execute("UPDATE scholars SET is_active=0 WHERE name_zh='王五'")
    rows = (("existing", "张三", "数院"), ("new-math", "李四", "数学科学学院"),
            ("inactive", "王五", "管院"), ("new-management", "赵六", "管理学院"))
    fetched = []

    def respond(request):
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(404)
        if request.url.host == "hr.ustc.edu.cn":
            return httpx.Response(200, text='<div id="oInfoContent">专任教师4人</div>')
        if path == "/":
            return httpx.Response(200, text='<div class="word_list"><a href="/list">A</a></div>')
        if path == "/list":
            return httpx.Response(200, text='<div class="tc_list">' + "".join(
                f'<a href="{profile.format(slug)}"><span class="tc_name">{name}</span>'
                f'<span class="yx_name">{unit}</span></a>' for slug, name, unit in rows
            ) + '</div>')
        slug, _, _ = path.strip("/").split("/")
        fetched.append(slug)
        name = next(name for key, name, _ in rows if key == slug)
        return httpx.Response(200, text=f'<div class="teacher_info"><h3>{name}</h3><p>职称：教授</p></div>')

    client = httpx.Client
    monkeypatch.setattr(entities.httpx, "Client",
                        lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr("campus_kb.guards.time.sleep", lambda seconds: None)
    monkeypatch.setattr(entities, "link_course_teachers", lambda connection: (0, 0))
    monkeypatch.setattr(sync_campus_kb, "DB_PATH", tmp_path / "campus.db")
    monkeypatch.setattr(sync_campus_kb, "REPORT_PATH", tmp_path / "report.md")
    argv = ["sync_campus_kb.py", "--collect-faculty", "--faculty-limit", "3"]
    monkeypatch.setattr(sys, "argv", argv + (["--refresh-existing"] if refresh else []))

    assert sync_campus_kb.main() == 0
    assert fetched == ["inactive", "existing" if refresh else "new-math", "new-management"]
    assert db.execute("SELECT title FROM scholars WHERE name_zh='张三' AND is_active=1"
                      ).fetchone()[0] == ("教授" if refresh else None)


def test_org_seed_migrates_existing_fire_lab_and_reopens(db, tmp_path):
    from campus_kb.entities import org_unit_id, seed_org_units

    with db:
        db.execute("UPDATE org_units SET canonical_name='火灾科学国家重点实验室' WHERE admissions_code='232'")
    first = org_unit_id(db, "火灾科学国家重点实验室")
    with closing(open_db(tmp_path / "campus.db")) as existing:
        seed_org_units(existing)
    with closing(open_db(tmp_path / "campus.db")) as reopened:
        assert org_unit_id(reopened, "FIRE") == first
        assert reopened.execute("SELECT count(*) FROM org_units WHERE admissions_code='232'").fetchone()[0] == 1


def test_faculty_extracts_visible_fields_from_profile_card(db):
    from campus_kb.entities import org_unit_id, parse_faculty, seed_org_units

    seed_org_units(db)
    page = """
    <div class="box-1-middle"><p class="name">李四</p><div class="field">
      <div class="xx_p">教师英文名称：Si Li</div>
      <div class="xx_p">所属院系：数院</div>
      <div class="xx_p">职称：副教授</div>
      <div class="xx_p">联系方式：86-551-63600046</div>
      <div class="xx_p">电子邮箱：<span hidden>fake@ustc.edu.cn</span></div>
    </div></div>
    <div class="box-2-middle"><div class="index-title">研究方向</div>
      <div class="text">概率统计</div>
    </div>"""
    scholar = parse_faculty(db, page, "https://faculty.ustc.edu.cn/test/zh_CN/index.htm")
    assert (scholar.name_en, scholar.title, scholar.research_areas) == ("Si Li", "副教授", "概率统计")
    assert scholar.org_unit_id == org_unit_id(db, "数院")
    assert scholar.email_prefix is None
    assert scholar.office_phone == "86-551-63600046"


@pytest.mark.parametrize(("profile", "research"), [
    ("""<div class="TabbedPanels">
          <ul><li class="TabbedPanelsTab">个人简介</li><li class="TabbedPanelsTab">研究领域</li></ul>
          <div class="TabbedPanelsContent">研究历史</div>
          <div class="TabbedPanelsContent" style="display:none">自然语言处理；语音合成</div>
        </div>""", "自然语言处理；语音合成"),
    ("""<div class="TabbedPanelsTab">研究方向</div>
        <div class="TabbedPanelsContent">暂无内容</div>""", "计算机视觉、模式识别"),
])
def test_faculty_tab_and_bio_fallbacks(db, profile, research):
    from campus_kb.entities import org_unit_id, parse_faculty, seed_org_units

    seed_org_units(db)
    page = f"""<div class="teacher_info"><h3>李四</h3></div>{profile}
      <div class="rightside"><p>现任中国科学技术大学计算机科学与技术学院特任副教授，
      主要研究方向包括计算机视觉、模式识别。曾获教学奖。</p></div>"""
    scholar = parse_faculty(db, page, "https://faculty.ustc.edu.cn/test/zh_CN/index.htm")
    assert scholar.research_areas == research
    assert scholar.title == "特任副教授"
    assert scholar.org_unit_id == org_unit_id(db, "计院")


def test_org_seed_official_platforms_and_admissions_aliases(db):
    from campus_kb.entities import org_unit_id, seed_org_units

    seed_org_units(db)
    seed_org_units(db)
    for name, code, kind in [
        ("精准智能化学全国重点实验室", "249", "laboratory"),
        ("生物医学工程学院", "916", "school"),
        ("材料科学与工程学院（金属研究所）", "169", "school"),
        ("中科院合肥物质研究院", "168", "school"),
        ("语音及语言信息处理国家工程实验室", None, "research_center"),
        ("视觉健康全国重点实验室（联合）", None, "laboratory"),
        ("校领导", None, "department"),
    ]:
        row = db.execute("SELECT * FROM org_units WHERE id=?", (org_unit_id(db, name),)).fetchone()
        assert row is not None and (row["admissions_code"], row["unit_type"]) == (code, kind)
        if kind in {"laboratory", "research_center"}:
            assert row["source_id"] == "research-platforms"


def test_faculty_refresh_resumes_after_interrupt_with_paginated_index(db, monkeypatch):
    from campus_kb import entities

    home = "https://faculty.ustc.edu.cn"
    old_time = "2026-11-29T10:00:00+00:00"
    now = "2026-11-30T10:00:00+00:00"
    monkeypatch.setattr(entities, "utc_now", lambda: old_time)
    entities.apply_scholar(db, entities.Scholar("张三", home + "/first/zh_CN/index.htm"))
    monkeypatch.setattr(entities, "utc_now", lambda: now)
    requested = []
    interrupt = True

    def respond(request):
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(404)
        if request.url.host == "hr.ustc.edu.cn":
            return httpx.Response(200, text="专任教师3人")
        if path == "/":
            return httpx.Response(200, text='<div class="word_list"><a href="/a">A</a><a href="/z">Z</a></div>')
        if path in {"/a", "/a2", "/z"}:
            slug, name = {"/a": ("first", "张三"), "/a2": ("second", "李四"), "/z": ("third", "王五")}[path]
            row = f'<div class="tc_list"><a href="/{slug}/zh_CN/index.htm"><span class="tc_name">{name}</span></a></div>'
            return httpx.Response(200, text=row + ('<a href="/a2">下页</a>' if path == "/a" else ""))
        slug = path.split("/")[1]
        requested.append(slug)
        if slug == "third" and interrupt:
            raise KeyboardInterrupt()
        names = {"first": "张三", "second": "李四", "third": "王五"}
        return httpx.Response(200, text=f'<div class="teacher_info"><h3>{names[slug]}</h3></div>')

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr("campus_kb.guards.time.sleep", lambda seconds: None)
    monkeypatch.setattr(entities, "link_course_teachers", lambda connection: (0, 0))
    with pytest.raises(KeyboardInterrupt):
        entities.collect_faculty(db, 3000, refresh_existing=True)
    assert requested == ["first", "third"]
    assert db.execute("SELECT fetched_at FROM scholars WHERE name_zh='张三'").fetchone()[0] == now

    interrupt = False
    requested.clear()
    _, run = entities.collect_faculty(db, 3000, refresh_existing=True, resume_since=now)
    assert requested == ["third", "second"] and run.status == "成功"
    assert db.execute("SELECT count(*) FROM scholars WHERE is_active=1").fetchone()[0] == 3


@pytest.mark.parametrize(("body", "expected"), [
    ("""<div class="con_bload"><h2>研究方向</h2><li>[1] 计算机视觉</li>
      <li>[2] 目标检测</li><li>[3] 目标检测</li></div>""", "计算机视觉、目标检测"),
    ("""<div class="rightconside1"><h2>研究方向</h2>
      <div class="rightfont"><p>最优控制</p><p>路径规划</p></div></div>""", "最优控制、路径规划"),
    ("""<div class="account"><div class="tit_in">个人简介</div>
      <div class="content"><div id="profile"><p>副教授，主要从事运筹优化，研究成果发表于期刊。</p></div>
      </div></div>""", "运筹优化"),
])
def test_faculty_homepage_research_sections(db, body, expected):
    from campus_kb.entities import parse_faculty

    scholar = parse_faculty(
        db, f'<div class="teacher_info"><h3>李四</h3></div>{body}',
        "https://faculty.ustc.edu.cn/example/zh_CN/index.htm",
    )
    assert scholar.research_areas == expected


def test_redacts_mobile_numbers_with_separators():
    from campus_kb.guards import redact_policy

    assert redact_policy("手机 139-0000-1-2-3-4，办公 0551-63601234") == "手机 [已脱敏]，办公 0551-63601234"


@pytest.mark.parametrize(("path", "listed", "page", "expected_name", "expected_research"), [
    ("/songli/en/index.htm", "宋礼",
     "<title>中国科学技术大学 songli--Home--Home</title><h1>Home</h1>", "宋礼", None),
    ("/lingzhenhua/en/index.htm", "凌震华",
     "<title>中国科学技术大学 lingzhenhua--Home--Home</title>"
     '<div class="t_photo">凌震华</div><div class="rightconside1"><h1>Research Focus</h1>'
     "<ul><li>Speech synthesis</li></ul></div>", "凌震华", "Speech synthesis"),
    ("/zhousy/zh_CN/index.htm", "周双勇/Shuang-Yon...",
     "<title>中国科学技术大学 周双勇/Shuang-Yong Zhou--首页</title>"
     '<div class="t_photo">周双勇/Shuang-Yong Zhou</div>', "周双勇", None),
    ("/chengwan", "程万", "<title>中国科学技术大学 程万--中文主页--首页</title>", "程万", None),
    ("/yqliang/index.jsp", "梁永祺", "<title>梁永祺主页</title>", "梁永祺", None),
    ("/niedemo/en/index.htm", "聂旋",
     "<title>中国科学技术大学 niexuan--Home--</title>", "聂旋", None),
    ("/tangdemo/zh_CN/index.htm", "唐国强",
     "<title>中国科学技术大学 Guoqiang Tang--Home--Home</title>", "唐国强", None),
    ("/hudemo/en/index.htm", "胡洋",
     "<title>中国科学技术大学 Yang Hu--Yang Hu's Homepage--Home</title>", "胡洋", None),
    ("/shangdemo/zh_CN/index.htm", "Honghui Shang",
     "<title>中国科学技术大学 Honghui Shang--中文主页--首页</title>", "Honghui Shang", None),
])
def test_faculty_directory_recognizes_public_home_variants(db, path, listed, page, expected_name, expected_research):
    from campus_kb.entities import parse_faculty, profile_url

    home = "https://faculty.ustc.edu.cn"
    url = profile_url(home, path)
    assert url == home + path
    record = parse_faculty(db, page, url, listed_name=listed)
    assert record.name_zh == expected_name and record.research_areas == expected_research


def test_english_directory_profile_rejects_unopened_template(db):
    from campus_kb.entities import parse_faculty
    from campus_kb.guards import CollectionError

    with pytest.raises(CollectionError):
        parse_faculty(db, "<title>Faculty home page unavailable</title>",
                      "https://faculty.ustc.edu.cn/teacher/en/index.htm", listed_name="李四")
