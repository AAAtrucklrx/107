"""Current sidecar confidence/year policy; legacy provider keeps its own gate."""
from __future__ import annotations

import asyncio
import hashlib

import pytest

from tests.web.helpers import make_settings
from tests.web.test_evidence_pipeline import FakeCrawler, FakeSearch, FixedExtractor, _page
from xiaowo_web.evidence.models import ExtractedClaim, ExtractedEvidence, SearchHit
from xiaowo_web.evidence.pipeline import EvidencePipeline
from xiaowo_web.evidence.url_security import UrlGuard


def pipeline(tmp_path, text, *, sidecar=True, url="https://example.org/guide", published="2020-08-01", question="科大学籍证明怎么办"):
    source_id = "s-" + hashlib.sha256(url.encode()).hexdigest()[:12]
    settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": str(sidecar).lower(),
        "XIAOWO_WEB_QUERY_REWRITE": "true"})
    result = EvidencePipeline(settings, FakeSearch([SearchHit("办事指南", url)]),
        FakeCrawler({url: _page(url, text, published_at=published)}),
        url_guard=UrlGuard(lambda *_: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(text, (ExtractedEvidence(source_id, "supports", text),))]))
    return result


def test_sidecar_single_public_source_gives_attributed_reference(tmp_path):
    text = "学籍证明可通过学校办事大厅申请，再由教务部门审核。"
    answer = asyncio.run(pipeline(tmp_path, text).answer("科大学籍证明怎么办"))
    assert answer.terminal_reason == "web_evidence_reference"
    assert text in answer.markdown and "[1]" in answer.markdown
    assert answer.claims[0]["status"] == "attributed"
    assert any("单一来源" in note for note in answer.limitations)


def test_single_source_does_not_confirm_critical_deadline(tmp_path):
    text = "活动报名截止日期为十月三十一日，超过截止日期不能报名。"
    answer = asyncio.run(pipeline(tmp_path, text).answer("科大活动报名截止时间"))
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"
    assert all(claim["status"] != "confirmed" for claim in answer.claims)


def test_old_publication_with_explicit_current_validity_is_retained(tmp_path):
    text = "本办法有效期为2020年至2027年，学籍证明由教务部门审核。"
    answer = asyncio.run(pipeline(tmp_path, text, url="https://www.teach.ustc.edu.cn/policy").answer("中国科大2026年学籍证明规则"))
    assert answer.terminal_reason == "web_evidence_confirmed"
    assert not any("发布年份与问题年份不一致" in note for note in answer.limitations)


def test_expired_applicability_is_excluded_even_if_published_current_year(tmp_path):
    text = "本办法有效期截至2025年12月31日，学籍证明由教务部门审核。"
    answer = asyncio.run(pipeline(tmp_path, text, url="https://www.teach.ustc.edu.cn/policy", published="2026-01-01").answer("中国科大2026年学籍证明规则"))
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"
    assert any("适用" in note or "有效期" in note for note in answer.limitations)


def test_legacy_single_source_threshold_stays_independent(tmp_path):
    text = "学籍证明可通过学校办事大厅申请，再由教务部门审核。"
    answer = asyncio.run(pipeline(tmp_path, text, sidecar=False).answer("科大学籍证明怎么办"))
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"


def test_sidecar_conflicting_sources_explain_disagreement(tmp_path):
    urls = ["https://www.teach.ustc.edu.cn/guide", "https://www.ustc.edu.cn/guide"]
    texts = ["学籍证明统一通过线上提交申请，由教务部门审核。", "学籍证明需要在线下提交申请，由教务部门审核。"]
    evidence = tuple(ExtractedEvidence("s-" + hashlib.sha256(url.encode()).hexdigest()[:12], relation, text)
                     for url, text, relation in zip(urls, texts, ("supports", "contradicts")))
    settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true"})
    runner = EvidencePipeline(settings, FakeSearch([SearchHit("指南", url) for url in urls]),
        FakeCrawler({url: _page(url, text) for url, text in zip(urls, texts)}),
        url_guard=UrlGuard(lambda *_: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim("学籍证明可以线上申请。", evidence)]))
    result = asyncio.run(runner.answer("科大学籍证明怎么办"))
    assert result.terminal_reason == "web_evidence_conflict"
    assert "分歧" in result.markdown and "[1]" in result.markdown and "[2]" in result.markdown
    assert result.claims[0]["status"] == "conflict"


@pytest.mark.parametrize("text", ["申请材料最晚于本周五提交。", "报名将于十月三十一日关闭。",
    "请于十月三十一日前交齐申请材料。", "选课将于下周一开始。"])
def test_chinese_deadline_and_calendar_semantics_require_confirmation(text):
    from xiaowo_web.evidence.gate import claim_requires_confirmation
    assert claim_requires_confirmation(text)


@pytest.mark.parametrize("question", ["中国科大现行学籍证明规则", "中国科大目前学籍证明规则", "中国科大学籍证明规则"])
@pytest.mark.parametrize("expiry", ["2025年12月31日", "2026年1月1日"])
def test_current_policy_checks_full_expiry_date_even_without_year_anchor(tmp_path, monkeypatch, question, expiry):
    from datetime import date
    monkeypatch.setattr("utils.semester_time.semester_today", lambda: date(2026, 10, 29))
    text = f"本办法有效期截至{expiry}，学籍证明由教务部门审核。"
    result = asyncio.run(pipeline(tmp_path, text, url="https://www.teach.ustc.edu.cn/policy", published="2026-01-01").answer(question))
    assert result.terminal_reason == "EVIDENCE_INSUFFICIENT"
    assert all(claim["status"] != "confirmed" for claim in result.claims)


def test_historical_year_keeps_its_own_applicability_instead_of_today(tmp_path, monkeypatch):
    from datetime import date
    monkeypatch.setattr("utils.semester_time.semester_today", lambda: date(2026, 10, 29))
    text = "本办法有效期截至2025年12月31日，学籍证明由教务部门审核。"
    result = asyncio.run(pipeline(tmp_path, text, url="https://www.teach.ustc.edu.cn/policy", published="2020-01-01").answer("中国科大2025年学籍证明规则"))
    assert result.terminal_reason == "web_evidence_confirmed"


@pytest.mark.parametrize("validity", ["本办法自2026年12月1日起施行", "本办法于2026年1月1日废止"])
def test_current_policy_checks_full_effective_start_and_expiry_suffix(tmp_path, monkeypatch, validity):
    from datetime import date
    monkeypatch.setattr("utils.semester_time.semester_today", lambda: date(2026, 10, 29))
    text = validity + "，学籍证明由教务部门审核。"
    result = asyncio.run(pipeline(tmp_path, text, url="https://www.teach.ustc.edu.cn/policy").answer("中国科大现行学籍证明规则"))
    assert result.terminal_reason == "EVIDENCE_INSUFFICIENT"
