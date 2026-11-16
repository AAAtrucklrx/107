"""Readable evidence remains bounded, quote-bound and separate from account tools."""
import asyncio
import hashlib
import subprocess
import sys

import pytest

from tests.web.helpers import make_settings
from tests.web.test_evidence_pipeline import FakeCrawler, FakeSearch, FixedExtractor, _page
from xiaowo_web.chat.runner import _candidate_records, _tool_records
from xiaowo_web.evidence.models import ExtractedClaim, ExtractedEvidence, SearchHit
from xiaowo_web.evidence.pipeline import EvidencePipeline
from xiaowo_web.evidence.trust import SourceTrustStore
from xiaowo_web.evidence.url_security import UrlGuard
from xiaowo_web.chat.models import AnswerBundle


def test_evidence_module_can_be_imported_first_in_a_clean_process():
    completed = subprocess.run([sys.executable, "-c", "from xiaowo_web.evidence.excerpts import public_excerpt; assert public_excerpt('公开办理说明')"],
                               capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("value", [
    {"password": "synthetic-private-value"},
    "身份证号码：110101199001010000",
    "个人手机号：13900000000",
    'password="synthetic-private-value"',
    '"api_key": "synthetic-private-value"',
    '"session": "synthetic-private-value"',
    "公开文字" * 300 + "token=synthetic-private-value",
])
def test_new_excerpt_fields_never_serialize_identifiers_credentials_or_objects(value):
    from xiaowo_web.evidence.excerpts import public_excerpt
    assert public_excerpt(value) == {}


def test_local_sources_keep_bounded_actual_chunks_but_never_account_content():
    text = "学生证补办请前往教务处。" * 100
    records = _candidate_records([
        {"id": "public", "content": text, "score": 1},
        {"id": "account", "content": "我的成绩为95分", "scope": "account", "score": .8},
        {"id": "credential", "content": "token=not-for-public-excerpts", "score": .7},
    ], SourceTrustStore())
    public = records[0][0]
    assert public["excerpt"] == text[:800]
    assert public["excerpt_kind"] == "local_chunk"
    assert public["excerpt_truncated"] is True
    assert all(not source.get("excerpt") for source, _ in records[1:])
    tools = _tool_records([{"tool": "query_grade", "status": "done", "result": {
        "outcome": "ok", "scope": "account", "grades": [{"name": "私人课程", "score": 95}],
    }}])
    assert tools and not tools[0][0].get("excerpt")


def test_web_sources_and_claims_keep_only_original_quote_bound_text(tmp_path):
    url = "https://www.teach.ustc.edu.cn/notice/19339.html"
    text = "公开通知明确说明：学生证遗失后，请提交补办申请并等待通知。"
    source_id = "s-" + hashlib.sha256(url.encode()).hexdigest()[:12]
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch([SearchHit("通知", url)]),
        FakeCrawler({url: _page(url, text)}), url_guard=UrlGuard(lambda *_: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(text="学生证遗失后需提交补办申请。", evidence=(
            ExtractedEvidence(source_id=source_id, relation="supports", quote=text),
            ExtractedEvidence(source_id=source_id, relation="supports", quote="这段文字不存在于原网页，不得出现在可读证据中。"),
        ))]))
    answer = asyncio.run(pipeline.answer("学生证补办流程是什么？"))
    assert answer.sources[0]["excerpt"] == text
    assert answer.sources[0]["excerpt_kind"] == "web_page"
    assert answer.claims[0]["verification_scope"] == "claim"
    assert [item["quote"] for item in answer.claims[0]["evidence"]] == [text]


def test_readable_sources_survive_sse_and_owner_bound_history(tmp_path):
    from tests.web.test_chat_delivery_contract import setup, ask, PRINCIPAL

    source = {"source_id": "public-one", "title": "公开办理指南", "citation": 1,
              "excerpt": "请按公开办理流程提交申请。", "excerpt_kind": "local_chunk",
              "excerpt_truncated": False}

    class SourceRunner:
        async def run(self, request):
            return AnswerBundle(markdown="请按流程办理。[1]", sources=[source])

    async def scenario():
        manager, store = setup(tmp_path, SourceRunner())
        created = await ask(manager, "公开办理流程")
        events = store.list_events(created["run_id"])
        found = next(event["data"] for event in events if event["type"] == "source.found")
        assert found["excerpt"] == "请按公开办理流程提交申请。"
        assert found["excerpt_kind"] == "local_chunk"
        assert events[-1]["data"]["sources"] == [source]
        detail = store.get_conversation(created["conversation_id"], PRINCIPAL.history_owner_key)
        assert detail["messages"][-1]["metadata"]["sources"] == [source]
        assert store.get_conversation(created["conversation_id"], "cas:another-owner") is None

    asyncio.run(scenario())
