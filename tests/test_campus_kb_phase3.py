import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
import shutil
from types import SimpleNamespace

import chromadb
import numpy as np
import pytest

from campus_kb import retrieval
from campus_kb.store import Notice, open_db
from campus_kb.reconciler import Reconciler
from tests.web.test_legacy_runner import _request
from tools import campus_kb_tools


@pytest.fixture
def campus(tmp_path, monkeypatch):
    db = tmp_path / "data/campus_kb.db"
    vectors = tmp_path / "knowledge/chroma_campus"
    latest = retrieval._today()
    with closing(open_db(db)) as conn:
        rec = Reconciler(conn, tmp_path)
        for slug, title, source, category, age in (
            ("new", "公开科研项目申报通知", "research", "科研通知", 0),
            ("older", "集中申报通知", "teach", "教务通知", 7),
            ("past", "归档项目申报通知", "research", "科研通知", 45),
            ("inactive", "停用的项目申报通知", "research", "科研通知", 0),
        ):
            rec.apply(Notice(source, f"https://www.ustc.edu.cn/{slug}", 1, title,
                             category=category, published_at=str(latest - timedelta(days=age))))
        with conn:
            conn.execute("UPDATE campus_notices SET is_active=0 WHERE source_url LIKE '%/inactive'")
            conn.execute("""
                INSERT INTO policy_docs (title, content_text, source_id, source_url, source_tier,
                    published_at, fetched_at, content_hash)
                VALUES ('本科学习指南（2026）', '本科毕业最低学分以培养方案为准。', 'teach-pdf',
                    'https://www.teach.ustc.edu.cn/2026.pdf', 1, '2026-08-18', '', 'guide')
            """)
            conn.execute("""
                INSERT INTO scholars (name_zh, org_unit_id, title, research_areas, faculty_url,
                    email_prefix, office_phone, course_db_teacher_name, source_id, source_url,
                    source_tier, fetched_at, content_hash)
                VALUES ('张三', (SELECT id FROM org_units WHERE canonical_name='少年班学院'),
                    '教授', '光学', 'https://faculty.ustc.edu.cn/zhang', 'zhang', '0551-63600000',
                    '张三', 'faculty', 'https://faculty.ustc.edu.cn/zhang', 1, '', 'teacher')
            """)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    monkeypatch.setattr(retrieval, "ROOT", tmp_path)
    return db, vectors


def make_vectors(path, *, active=True):
    path.mkdir(parents=True)
    with chromadb.PersistentClient(path=str(path)) as client:
        collection = client.create_collection(retrieval.COLLECTION, embedding_function=None,
                                              metadata={"hnsw:space": "cosine"})
        collection.add(
            ids=["active", "inactive"],
            documents=["2026 版学分，向量切片", "停用切片"],
            embeddings=[[1.0, 0.0], [1.0, 0.0]],
            metadatas=[
                {"doc_title": "本科学习指南（2026）", "source_url": "https://www.teach.ustc.edu.cn/2026.pdf",
                 "source_tier": 1, "published_at": "2026-08-18", "is_active": active},
                {"doc_title": "停用切片", "source_url": "https://www.teach.ustc.edu.cn/inactive",
                 "source_tier": 1, "published_at": "2026-08-18", "is_active": False},
            ],
        )


def test_notices_use_trigram_and_support_short_terms_and_filters(campus):
    search = campus_kb_tools.search_campus_notices
    assert [row["title"] for row in search("项目申报")["results"]] == ["公开科研项目申报通知"]
    assert [row["title"] for row in search("申报")["results"]] == ["公开科研项目申报通知", "集中申报通知"]
    recent = search("", days=90)["results"]
    assert [row["published_at"] for row in recent] == sorted(
        [row["published_at"] for row in recent], reverse=True)
    assert len(recent) == 3
    assert len(search(category="科研通知", days=2)["results"]) == 1
    assert [row["category"] for row in search(category="教务通知", days=2)["results"]] == ["科研通知"]
    assert not search('项目" OR *')["found"]


def test_faculty_and_org_include_public_fields_and_course_link(campus):
    search = campus_kb_tools.query_faculty_and_org
    assert search("少院")["org_units"][0]["canonical_name"] == "少年班学院"
    assert search("中国科学技术大学少年班学院", org_unit="少院")["scholars"][0]["name_zh"] == "张三"
    center = search("234")["org_units"][0]
    assert center["canonical_name"] == "合肥微尺度物质科学国家研究中心"
    assert center["admissions_code"] == "234"
    result = search("张三", org_unit="少院")
    scholar = result["scholars"][0]
    assert scholar["course_db_teacher_name"] == "张三"
    assert scholar["org_unit"] == "少年班学院"
    assert scholar["title"] == "教授" and scholar["research_areas"] == "光学"
    assert scholar["source"] == "campus_kb_official" and scholar["source_tier"] == 1
    assert not search("张三", org_unit="234")["scholars"]
    assert not search("张三", org_unit="未知单位")["found"]


@pytest.mark.parametrize("active_value", [True, 1])
def test_vectors_are_read_only_filter_inactive_and_fall_back_on_mismatch(campus, monkeypatch, active_value):
    _, vectors = campus
    make_vectors(vectors, active=active_value)
    files = {p.relative_to(vectors): p.read_bytes() for p in vectors.rglob("*") if p.is_file()}
    embedder = SimpleNamespace(encode=lambda _: np.array([[1.0, 0.0]]))
    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (embedder, "api"))
    search = retrieval.CampusKBRetriever().search_chunks
    got = search("2026 本科学习指南 学分")
    assert [row["id"] for row in got] == ["active"]
    assert got[0]["retrieval_mode"] == "campus_vector"
    assert {p.relative_to(vectors): p.read_bytes() for p in vectors.rglob("*") if p.is_file()} == files
    embedder.encode = lambda _: np.array([[1.0, 0.0, 0.0]])
    assert search("2026 本科学习指南 学分")[0]["retrieval_mode"] == "campus_sqlite"
    embedder.encode = lambda _: pytest.fail("missing vectors must skip embedding")
    assert retrieval.CampusKBRetriever(chroma_path=vectors / "missing").search_chunks("项目申报")[0]["title"] == "公开科研项目申报通知"
    missing = retrieval.CampusKBRetriever(db_path=campus[0].with_name("missing.db"), chroma_path=vectors)
    assert missing.search_chunks("2026") == []


def test_both_readers_follow_the_same_release(campus, monkeypatch):
    database, _ = campus
    release = database.parent / "campus_kb_releases" / "test-release"
    release.mkdir(parents=True)
    database.rename(release / database.name)
    make_vectors(release / "chroma_campus")
    current = database.parent / "campus_kb_current"
    current.symlink_to(release.relative_to(database.parent))
    embedder = SimpleNamespace(encode=lambda _: np.array([[1.0, 0.0]]))
    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (embedder, "api"))

    assert campus_kb_tools.search_campus_notices("申报")["found"]
    search = retrieval.CampusKBRetriever().search_chunks
    assert search("2026 本科学习指南 学分")[0]["retrieval_mode"] == "campus_vector"
    assert not (release / "campus_kb.db-wal").exists()
    assert not (release / "campus_kb.db-shm").exists()
    current.unlink()
    assert search("2026 本科学习指南 学分") == []


def test_concurrent_readers_reuse_and_retire_only_the_release_copy(campus, monkeypatch):
    database, _ = campus
    releases = [database.parent / "campus_kb_releases" / name for name in ("one", "two")]
    for release in releases:
        make_vectors(release / "chroma_campus", active=release == releases[0])
        shutil.copyfile(database, release / database.name)
    current = database.parent / "campus_kb_current"
    current.symlink_to(releases[0])
    embedder = SimpleNamespace(encode=lambda _: np.array([[1., 0.]]))
    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (embedder, "api"))
    copies = []
    persistent_client = chromadb.PersistentClient

    def open_client(*, path, settings):
        copies.append(Path(path))
        return persistent_client(path=path, settings=settings)

    monkeypatch.setattr(chromadb, "PersistentClient", open_client)
    query = "2026 本科学习指南 学分"

    def read(_):
        return retrieval.CampusKBRetriever().search_chunks(query)[0]["retrieval_mode"]

    with ThreadPoolExecutor(max_workers=4) as workers:
        assert list(workers.map(read, range(8))) == ["campus_vector"] * 8
    assert len(copies) == 1 and copies[0].is_dir()

    standalone = retrieval.CampusKBRetriever(chroma_path=releases[1] / "chroma_campus")
    assert standalone.search_chunks(query)[0]["retrieval_mode"] == "campus_sqlite"
    assert len(copies) == 2 and not copies[1].exists()
    assert read(0) == "campus_vector" and len(copies) == 2

    replacement = current.with_name("next")
    replacement.symlink_to(releases[1])
    replacement.replace(current)
    assert read(0) == "campus_sqlite"
    assert len(copies) == 3 and not copies[0].exists() and copies[2].is_dir()
    current.unlink()
    assert read(0) == "campus_sqlite"
    assert not any(path.exists() for path in copies)


def test_vector_hits_also_recall_exact_policies_notices_and_lab_acronyms(campus, monkeypatch):
    database, _ = campus
    with closing(open_db(database)) as conn, conn:
        conn.execute("""
            INSERT INTO research_labs (name, research_areas, lab_url, source_id, source_url,
                                       source_tier, fetched_at, content_hash)
            VALUES ('ABC 实验室', '芯片', 'https://ustc.edu.cn/abc', 'faculty',
                    'https://ustc.edu.cn/labs', 1, '', 'abc')
        """)
    unrelated = retrieval._candidate("other", "活动", "参与活动", .51, "https://ustc.edu.cn/other",
                                     "", "", 1, "campus_vector")
    monkeypatch.setattr(retrieval.CampusKBRetriever, "_vectors", lambda *_, **kw: [unrelated])
    for query, title in (("2026 本科学习指南", "本科学习指南（2026）"), ("培养方案", "本科学习指南（2026）"),
                         ("项目申报", "公开科研项目申报通知"), ("ABC实验室", "ABC 实验室")):
        result = retrieval.CampusKBRetriever().search_chunks(query)
        assert result[0]["title"] == title
        assert result[0]["retrieval_mode"] == "campus_sqlite"
        assert unrelated in result


@pytest.mark.parametrize(("title", "version"), [("本科学习指南（2025）", None), ("本科学习指南", "2025年版")])
def test_explicit_edition_recovers_older_policy_ahead_of_newer_vector(campus, monkeypatch, title, version):
    database, chroma = campus
    make_vectors(chroma)
    embedder = SimpleNamespace(encode=lambda _: np.array([[1., 0.]]))
    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (embedder, "api"))
    with closing(open_db(database)) as conn, conn:
        conn.execute("""
            INSERT INTO policy_docs (title, version_label, content_text, source_id, source_url, source_tier,
                                     published_at, fetched_at, content_hash)
            VALUES (?, ?, '本版规定的最低学分。', 'teach-pdf',
                    'https://www.teach.ustc.edu.cn/2025.pdf', 1, '2025-08-01', '', 'old-guide')
        """, (title, version))
    search = retrieval.CampusKBRetriever().search_chunks
    for query in ("2025版本科学习指南 学分", "本科学习指南 2025 年修订版 学分"):
        top, = search(query, limit=1)
        assert (top["title"], top["retrieval_mode"]) == (title, "campus_sqlite")
        assert top["source_url"].endswith("/2025.pdf")
    for query in ("本科学习指南 学分", "2025级 本科学习指南 学分"):
        top, = search(query, limit=1)
        assert (top["title"], top["retrieval_mode"]) == ("本科学习指南（2026）", "campus_vector")


def test_fixed_immutable_directory_reuses_copy_and_checks_signature(campus, monkeypatch):
    database, _ = campus
    path, updated = database.parent / "fixed", database.parent / "updated"
    make_vectors(path)
    make_vectors(updated, active=False)
    embedder = SimpleNamespace(encode=lambda _: np.array([[1., 0.]]))
    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (embedder, "api"))
    copies = []
    persistent_client = chromadb.PersistentClient

    def open_client(*, path, settings):
        copies.append(Path(path))
        return persistent_client(path=path, settings=settings)

    monkeypatch.setattr(chromadb, "PersistentClient", open_client)
    first = retrieval.CampusKBRetriever(database, path, immutable=True)
    alias = database.parent / "alias"
    alias.symlink_to(path)
    second = retrieval.CampusKBRetriever(database, alias, immutable=True)
    query = "2026 本科学习指南 学分"
    assert first.search_chunks(query)[0]["retrieval_mode"] == "campus_vector"
    assert retrieval.CampusKBRetriever().search_chunks(query)[0]["retrieval_mode"] == "campus_sqlite"
    assert second.search_chunks(query)[0]["retrieval_mode"] == "campus_vector"
    assert len(copies) == 1 and copies[0].is_dir()

    path.rename(database.parent / "previous")
    updated.rename(path)
    assert second.search_chunks(query)[0]["retrieval_mode"] == "campus_sqlite"
    assert len(copies) == 2 and not copies[0].exists() and copies[1].is_dir()
    del first, second
    assert not copies[1].exists()


def test_runner_and_default_graph_fuse_and_rank_versions(campus, monkeypatch):
    from agents.qa import graph
    from xiaowo_web.chat.runner import LegacyQaRunner
    from xiaowo_web.knowledge.approved import ApprovedKnowledgeRetriever

    old = {"title": "2025本科学习指南", "source": "https://www.ustc.edu.cn/2025.pdf",
           "published_at": "2025-08-01", "source_tier": 1, "score": .99}
    duplicate = {"title": "2026 本科学习指南", "source": "https://www.ustc.edu.cn/repost",
                 "published_at": "2025-11-30", "source_tier": 3, "score": 1}
    duplicate_url = {"title": "本科毕业文档", "source": "https://www.teach.ustc.edu.cn/2026.pdf",
                     "source_tier": 2, "score": 1}
    third = {"title": "学分政策", "source": "https://www.ustc.edu.cn/credits",
             "source_tier": 2, "score": .99}
    faq = SimpleNamespace(search=lambda _: {"found": True, "results": [old, duplicate, duplicate_url]})
    monkeypatch.setattr(graph, "_ensure_services", lambda: SimpleNamespace(faq_store=faq))
    monkeypatch.setattr(graph, "_ensure_database", lambda: None)
    monkeypatch.setattr(ApprovedKnowledgeRetriever, "search",
                        lambda *args: {"found": True, "results": [third]})
    query = "2026 本科学习指南 学分"

    def check(result):
        assert result["found"]
        assert [row["title"] for row in result["results"]] == [
            "本科学习指南（2026）", "2025本科学习指南", "学分政策"]

    def graph_stub(_query, *, knowledge_search, **_kwargs):
        check(knowledge_search(_query))
        checked.append(_query)
        return {"answer": "核验完成"}

    checked = []
    runner = LegacyQaRunner(graph_stub, approved_retriever=SimpleNamespace(
        search=lambda *_: {"found": True, "results": [third]}))
    try:
        asyncio.run(runner.run(replace(_request(), question=query)))
    finally:
        runner.close()
    assert checked == [query]

    def invoke(state, **_kwargs):
        check(state["knowledge_search"](query))
        return {"answer": "核验完成"}
    monkeypatch.setattr(graph, "_get_graph", lambda: SimpleNamespace(invoke=invoke))
    assert graph.run_qa(query)["answer"] == "核验完成"


def test_fusion_authority_bonus_does_not_swamp_relevance():
    campus = {"title": "2026 本科学习指南", "source_tier": 1, "score": .45}
    approved = {"title": "审核资料", "source_level": "official_primary", "score": .88}
    assert retrieval._rank_candidates([campus, approved]) == [approved, campus]


def test_fusion_retains_distinct_clauses_and_prefers_new_edition():
    def row(identifier, body, score, *, year=2026, url="guide", tier=1):
        return {"id": identifier, "title": f"{year} 本科学习指南", "content": body,
                "source_url": f"https://ustc.edu.cn/{url}", "source_tier": tier, "score": score}

    clause = row("new:1", "实验课：每40学时计1学分。", .63)
    rows = [
        row("new:0", "第一学期物理实验课程安排。", .73),
        row("old:0", "实验课：每40学时计1学分。", .77, year=2025, url="old"),
        row("copy", " 实验课：每40学时计1学分。 ", .90, url="repost", tier=3),
        row("new:1", "重复 ID", .43),
        clause,
        row("new:2", "实验课有随堂盯课安排。", .61),
        row("new:3", "选修课可计学分。", .51),
    ]
    ranked = retrieval._rank_candidates(rows, "2026 本科学习指南 实验课 学时")
    assert ranked[0] == clause
    assert "old:0" in {r["id"] for r in ranked[3:]}
    assert len([r for r in ranked if r["source_url"].endswith("/guide")]) == 3
    assert "copy" not in {r["id"] for r in ranked}
    assert sum(r["id"] == "new:1" for r in ranked) == 1


def test_official_faq_relevance_beats_unrelated_tier_one():
    faq = {"title": "学生优惠火车票", "content": "核验通过出行无需出示学生证",
           "score": .54, "is_official": True}
    campus = {"title": "出境经费管理办法", "content": "汇率按当天结算",
              "source_tier": 1, "score": .50, "published_at": str(retrieval._today())}
    assert retrieval._rank_candidates([campus, faq], "核验 学生证")[0] == faq


def test_empty_vector_pool_recovers_using_sqlite(campus, monkeypatch):
    monkeypatch.setattr(retrieval.CampusKBRetriever, "_vectors", lambda *args, **kwargs: [])
    rows = retrieval.CampusKBRetriever().search_chunks("2026 本科学习指南 学分")
    assert rows and rows[0]["retrieval_mode"] == "campus_sqlite"


def test_borderline_campus_vector_requires_lexical_support(campus, monkeypatch):
    make_vectors(campus[1])
    embedder = SimpleNamespace(encode=lambda _: np.array([[.46, (1 - .46 ** 2) ** .5]]))
    monkeypatch.setattr("knowledge.vector_store.shared_embedder", lambda: (embedder, "api"))
    search = retrieval.CampusKBRetriever().search_chunks
    assert not search("南极企鹅能用铝箔瞬移到火星吗")
    assert search("2026 本科学习指南 学分")[0]["retrieval_mode"] == "campus_vector"


def test_notice_overlap_alias_category_fallback_and_body_window(campus):
    db, _ = campus
    with closing(open_db(db)) as conn:
        rec = Reconciler(conn, db.parent.parent)
        rec.apply(Notice(
            "teach", "https://ustc.edu.cn/photo", 1, "2027届本科毕业生电子图像采集通知",
            category="教务通知", summary="已发布相关通知，请查看正文。",
            content_text="与本次安排无关的前言。" * 80 + "图像采集地点：东区第五教学楼5105。",
            published_at=str(retrieval._today() - timedelta(days=45)),
        ))
    search = campus_kb_tools.search_campus_notices
    assert search("申报，科研", category="科研")["results"][0]["title"] == "公开科研项目申报通知"
    assert search("毕业照 东区 拍摄", category="科研")["results"][0]["source_url"].endswith("/photo")
    assert "东区第五教学楼5105" in search("图像采集")["results"][0]["summary"]
    assert not search("毕业照 东区", days=2)["found"]
    assert not search("月球 火星 教务")["found"]


def test_faculty_resolves_honorific_research_terms_and_partial_unit(campus):
    db, _ = campus
    with closing(open_db(db)) as conn, conn:
        conn.execute("UPDATE scholars SET research_areas='量子计算、光子芯片、多模态遥感解译' WHERE name_zh='张三'")
        conn.execute("""
            INSERT INTO org_units (canonical_name, unit_type, source_id, source_url, source_tier,
                                   fetched_at, content_hash)
            VALUES ('网络空间安全学院','school','org-directory','https://ustc.edu.cn/cyber',1,'','cyber')
        """)
    search = campus_kb_tools.query_faculty_and_org
    assert search("张三副教授", org_unit="少年班的")["scholars"][0]["name_zh"] == "张三"
    assert search("量子计算，光子芯片", org_unit="少院")["scholars"][0]["name_zh"] == "张三"
    assert search("多模态遥感解译 图像分类", org_unit="少院")["scholars"][0]["name_zh"] == "张三"
    assert search("多模态遥感 量子天气", org_unit="少院")["scholars"][0]["name_zh"] == "张三"
    assert search("网安院")["org_units"][0]["canonical_name"] == "网络空间安全学院"
    assert search("量子计算，火星天气", org_unit="少院")["scholars"][0]["name_zh"] == "张三"
    assert not search("量子天气 火星天气")["scholars"]


def test_exact_faculty_name_keeps_homonyms_and_only_their_units_and_labs(campus):
    db, _ = campus
    with closing(open_db(db)) as conn, conn:
        conn.executemany("""
            INSERT INTO scholars (name_zh, org_unit_id, source_id, source_url, source_tier, fetched_at, content_hash)
            SELECT ?, id, 'faculty', ?, 1, '', ? FROM org_units WHERE canonical_name=?
        """, [
            ("张三", "https://faculty.ustc.edu.cn/other-zhang", "other", "少年班学院"),
            ("张三丰", "https://faculty.ustc.edu.cn/sanfeng", "sanfeng", "合肥微尺度物质科学国家研究中心"),
        ])
        conn.executemany("""
            INSERT INTO research_labs (name, scholar_id, summary, lab_url, source_id, source_url,
                                       source_tier, fetched_at, content_hash)
            SELECT ?, id, ?, ?, 'faculty', source_url, 1, '', ? FROM scholars WHERE content_hash=?
        """, [
            ("光学小组", "", "https://ustc.edu.cn/optics", "lab-zhang", "teacher"),
            ("材料小组", "与张三合作", "https://ustc.edu.cn/materials", "lab-sanfeng", "sanfeng"),
        ])
    search = campus_kb_tools.query_faculty_and_org
    exact = search("张三老师")
    assert [row["name_zh"] for row in exact["scholars"]] == ["张三", "张三"]
    assert [row["canonical_name"] for row in exact["org_units"]] == ["少年班学院"]
    assert [row["name"] for row in exact["labs"]] == ["光学小组"]
    assert {row["name_zh"] for row in search("张三 张三丰")["scholars"]} == {"张三", "张三丰"}
    assert {row["name_zh"] for row in search("三丰")["scholars"]} == {"张三丰"}


def test_faculty_or_search_ranks_by_coverage_then_exactness(campus):
    db, _ = campus
    with closing(open_db(db)) as conn, conn:
        conn.execute("UPDATE scholars SET research_areas='多模态大模型、深度学习' WHERE name_zh='张三'")
        conn.executemany("""
            INSERT INTO scholars (name_zh, research_areas, source_id, source_url, source_tier,
                                  fetched_at, content_hash, is_active)
            VALUES (?, ?, 'faculty', 'https://faculty.ustc.edu.cn/' || ?, 1, '', ?, ?)
        """, [
            ("赵一", "量子多模态", "zhao", "zhao", 1),
            ("李四", "多模态", "li", "li", 1),
            ("王五", "深度学习、视觉、多模态", "wang", "wang", 0),
        ])
    search = campus_kb_tools.query_faculty_and_org
    result = search("深度学习老师、视觉、多模态、多模态 教授", limit=3)
    assert [row["name_zh"] for row in result["scholars"]] == ["张三", "李四", "赵一"]
    assert "match_mode" not in result
    assert [row["name_zh"] for row in search("大模型 自然语言处理")["scholars"]] == ["张三"]


def test_faculty_falls_back_to_active_scholars_in_selected_unit(campus):
    db, _ = campus
    with closing(open_db(db)) as conn, conn:
        conn.execute("""
            INSERT INTO scholars (name_zh, org_unit_id, research_areas, source_id, source_url,
                                  source_tier, fetched_at, content_hash, is_active)
            SELECT '旧学者', id, '未收录方向', 'faculty', 'https://faculty.ustc.edu.cn/old',
                   1, '', 'inactive', 0 FROM org_units WHERE canonical_name='少年班学院'
        """)
    search = campus_kb_tools.query_faculty_and_org
    for query in ("少年班学院 教师 导师 教授 研究方向 推荐名单", "未收录方向"):
        result = search(query, org_unit="少院", limit=1)
        assert result["found"] and result["match_mode"] == "org_fallback"
        assert [row["name_zh"] for row in result["scholars"]] == ["张三"]
    assert not search("教师 导师 研究方向 相关名单")["found"]
    assert not search("未收录方向", org_unit="不存在的学院")["found"]


def test_faculty_tool_lists_active_official_platforms_for_generic_terms(campus):
    db, _ = campus
    with closing(open_db(db)) as conn, conn:
        conn.executemany("""
            INSERT INTO org_units (canonical_name, unit_type, source_id, source_url, source_tier,
                                   fetched_at, content_hash, is_active)
            VALUES (?, ?, 'org-directory', 'https://ustc.edu.cn/' || ?, 1, '', ?, ?)
        """, [
            ("精准智能化学全国重点实验室", "laboratory", "chem", "chem", 0),
            ("高性能计算研究中心", "department", "compute", "compute", 1),
            ("交叉学科平台", "platform", "cross", "cross", 1),
        ])
    search = campus_kb_tools.query_faculty_and_org
    result = search("科大有哪些国家实验室、国家重点实验室或者科研平台？", limit=4)
    names = [row["canonical_name"] for row in result["org_units"]]
    assert result["found"] and not result["scholars"]
    assert len(names) == 4
    assert {"国家同步辐射实验室", "火灾安全全国重点实验室"} <= set(names)
    all_names = {row["canonical_name"] for row in search("科研平台")["org_units"]}
    assert {"高性能计算研究中心", "交叉学科平台"} <= all_names
    assert "精准智能化学全国重点实验室" not in all_names
    assert all(row["source_url"].startswith("https://") and row["source"] == "campus_kb_official"
               for row in result["org_units"])
    assert [row["canonical_name"] for row in search("火灾科学国家重点实验室")["org_units"]] == [
        "火灾安全全国重点实验室"
    ]


def test_default_national_platform_query_covers_platforms_beyond_eight(campus):
    from campus_kb.entities import seed_org_units

    db, _ = campus
    with closing(open_db(db)) as conn:
        seed_org_units(conn)
    search = campus_kb_tools.query_faculty_and_org
    question = "中科大有哪些国家级实验室和全国重点实验室？"
    result = search(question)
    platforms = {row["canonical_name"]: row for row in result["org_units"]}
    assert {
        "国家同步辐射实验室", "免疫应答与免疫治疗全国重点实验室",
        "国家高性能计算中心（合肥）", "安徽蒙城地球物理国家野外科学观测研究站",
        "中国科学院量子信息与量子科技创新研究院", "未来网络试验设施（合肥分中心）",
    } <= platforms.keys()
    assert platforms["未来网络试验设施（合肥分中心）"]["source_url"] == "https://ceni.ustc.edu.cn/"
    assert not result["labs"] and not result["scholars"]
    assert len(search(question, limit=4)["org_units"]) == 4


@pytest.mark.parametrize(("query", "platform"), [
    ("自然语言处理", "语音及语言信息处理国家工程研究中心"),
    ("语言信息处理", "语音及语言信息处理国家工程研究中心"),
    ("推荐几位做自然语言处理或语音方向的导师和实验室", "语音及语言信息处理国家工程研究中心"),
    ("认知智能", "认知智能全国重点实验室"),
    ("深空", "深空探测全国重点实验室"),
    ("免疫", "免疫应答与免疫治疗全国重点实验室"),
])
def test_faculty_topics_also_recall_official_platforms(campus, query, platform):
    from campus_kb.entities import Scholar, apply_scholar, org_unit_id, seed_org_units

    db, _ = campus
    with closing(open_db(db)) as conn:
        seed_org_units(conn)
        apply_scholar(conn, Scholar(
            "李明", "https://faculty.ustc.edu.cn/lm/zh_CN/index.htm",
            org_unit_id=org_unit_id(conn, "信息学院"),
            research_areas="自然语言处理、语言信息处理、语音",
        ))
    result = campus_kb_tools.query_faculty_and_org(query)
    assert result["org_units"][0]["canonical_name"] == platform
    if platform == "语音及语言信息处理国家工程研究中心":
        assert result["org_units"][0]["source_url"] == "https://nelslip.ustc.edu.cn/"
        assert "李明" in {row["name_zh"] for row in result["scholars"]}


def test_campus_tool_records_use_unique_bounded_official_urls():
    from xiaowo_web.chat.runner import _tool_records

    rows = _tool_records([
        {"status": "done", "tool": "query_faculty_and_org", "result": {"found": True, "scholars": [
            {"name_zh": "张三", "faculty_url": "https://faculty.ustc.edu.cn/zhang",
             "source_url": "https://ustc.edu.cn/faculty"},
            {"name_zh": "张三", "source_url": "https://faculty.ustc.edu.cn/zhang#bio"},
            {"name_zh": "李四", "faculty_url": "javascript:invalid", "source_url": "https://ustc.edu.cn/li"},
        ], "org_units": [{"canonical_name": "计院", "source_url": "https://cs.ustc.edu.cn/"}]}},
        {"status": "done", "tool": "search_campus_notices", "result": {"found": True, "results": [
            {"title": f"通知 {i}", "source_url": f"https://ustc.edu.cn/notices/{i}"} for i in range(8)
        ]}},
    ])
    links = [source["display_url"] for source, _ in rows]
    assert links[:3] == ["https://faculty.ustc.edu.cn/zhang", "https://cs.ustc.edu.cn/", "https://ustc.edu.cn/li"]
    assert 3 < len(links) < 11
    assert len(links) == len(set(links))


def test_public_tools_are_registered_and_cacheable(campus):
    from agents.qa.nodes import _TOOL_ENTRIES
    from agents.qa.unified import tool_schemas
    from agents.tool_registry import _build_tool_registry
    from xiaowo_web.chat.cache_policy import sources_allow_cache, tool_data_scope, tools_allow_cache
    from xiaowo_web.chat.runner import _TOOL_TITLES

    registry = _build_tool_registry()
    assert registry["search_campus_notices"].invoke({"query": "申报"})["found"]
    assert registry["query_faculty_and_org"].invoke({"query": "234"})["found"]
    schemas = {schema["function"]["name"] for schema in tool_schemas(registry, authenticated=False)}
    for name in ("search_campus_notices", "query_faculty_and_org"):
        assert name in registry and name in schemas
        assert name in _TOOL_TITLES and any(name in row for row in _TOOL_ENTRIES)
        assert tool_data_scope(name) == "public"
        assert tools_allow_cache([{"tool": name, "status": "done", "result": {"found": True}}])
        assert sources_allow_cache([{"tool": name, "level": "tool_result"}])


def test_deploy_dry_run_validates_without_ssh(campus, tmp_path, monkeypatch, capsys):
    from scripts import deploy_campus_kb_remote as deploy
    make_vectors(campus[1])
    monkeypatch.setattr(deploy, "ROOT", tmp_path)
    monkeypatch.setattr(deploy.subprocess, "run", lambda *a, **kw: pytest.fail("dry-run called SSH"))
    assert deploy.main([]) == 0
    assert deploy.main(["--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "integrity_check: ok" in output and "SHA-256" in output
    assert "campus_official_chunks=2D" in output
    assert "xiaowo-cloud:/opt/xiaowo/data/campus_kb_current" in output
    compile(deploy.POINTER_CODE + deploy.INSTALL_CODE, "<campus installer>", "exec")
    compile(deploy.POINTER_CODE + deploy.ROLLBACK_CODE, "<campus rollback>", "exec")
