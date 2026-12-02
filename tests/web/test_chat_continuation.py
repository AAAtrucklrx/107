from dataclasses import replace
import asyncio

from fastapi.testclient import TestClient

from agents.qa.rewrite import RewriteWorker
from tests.web.helpers import bootstrap, make_settings, mutation_headers, parse_sse
from tests.web.test_legacy_runner import _request
from xiaowo_web.chat.history_context import history_for_question
from xiaowo_web.chat.models import AnswerBundle
from xiaowo_web.chat.runner import LegacyQaRunner
from xiaowo_web.main import create_app


CONTINUE = "请从刚才的回答截断处继续往下写（不要重复已经写过的内容）"
ANSWER = "开头标识" + "甲" * 4500 + "中点标识" + "乙" * 4700 + "断点标识[4]"
SOURCE = {"source_id": "web-official", "title": "学校公告", "display_url": "https://www.ustc.edu.cn/news",
          "excerpt": "已公布的结果", "excerpt_kind": "web_page", "level": "official_primary",
          "citation": 4, "citation_marker": "【W8】", "validity": "active"}


def test_stored_continuation_selects_only_public_cards_and_keeps_account_boundary(monkeypatch):
    monkeypatch.setattr("xiaowo_web.evidence.url_security._system_resolver", lambda host, port: ["8.8.8.8"])
    cards = [SOURCE, {**SOURCE, "title": "学业私有", "scope": "account"},
             {**SOURCE, "title": "私人标记", "tags": ["personal"]},
             {**SOURCE, "title": "内网", "display_url": "https://127.0.0.1/"},
             {**SOURCE, "title": "路径泄密", "display_url": "https://www.ustc.edu.cn/PB25111691"},
             {**SOURCE, "title": "摘要泄密", "excerpt": "长" * 9000 + "邮件 owner@example.org"}]
    cards = [{**card, "citation": 4 + i} for i, card in enumerate(cards)]
    msgs = [{"role": "assistant", "content": ANSWER, "metadata": {"truncated": True, "sources": cards}}]
    history, private = history_for_question(msgs, CONTINUE)
    assert private
    assert history[-1]["continuation"]
    assert [card["title"] for card in history[-1]["previous_public_sources"]] == ["学校公告"]
    assert history[-1]["previous_public_sources"][0]["citation_marker"] == "【W4】"
    assert "previous_public_sources" not in history_for_question(msgs, "学校的通知在哪里？")[0][-1]
    assert "continuation" not in history_for_question(msgs + [{"role": "assistant", "content": "已结束"}], CONTINUE)[0][-1]
    prompts = []
    RewriteWorker(invoke=lambda prompt: prompts.append(prompt)).rewrite(CONTINUE, history)
    assert "断点标识" in prompts[0] and "中点标识" in prompts[0] and "开头标识" not in prompts[0]


def test_guest_capsule_is_issued_for_public_answer_and_verified_on_replay(tmp_path, monkeypatch):
    addresses = ["8.8.8.8"]
    monkeypatch.setattr("xiaowo_web.evidence.url_security._system_resolver", lambda host, port: addresses)
    seen = []

    class RecordingRunner:
        async def run(self, request):
            seen.append(request)
            return AnswerBundle(markdown=ANSWER, truncated=True, sources=[SOURCE])

        def close(self): pass

    app = create_app(make_settings(tmp_path, mode="demo"), runner=RecordingRunner())
    with TestClient(app) as first, TestClient(app) as other:
        csrf, _ = bootstrap(first)
        def ask(client, token, question, **body):
            created = client.post("/api/v1/chat/runs", headers=mutation_headers(token),
                                  json={"question": question, **body})
            assert created.status_code == 200, created.text
            return parse_sse(client.get("/api/v1" + created.json()["events_url"]).text)[-1]["data"]

        completed = ask(first, csrf, "学校的通知讲了什么？")
        capsule = completed.get("public_continuation")
        assert capsule
        ask(first, csrf, CONTINUE, previous_public_continuation=capsule)
        history = seen[-1].chat_history
        assert history[-1]["content"].endswith("断点标识[4]") and len(history[-1]["content"]) <= 8000
        assert history[-1]["previous_public_sources"][0]["display_url"] == SOURCE["display_url"]
        ask(first, csrf, "看看最新报道", previous_public_continuation=capsule)
        assert not seen[-1].chat_history
        other_csrf, _ = bootstrap(other)
        for who, token, value in ((first, csrf, capsule + "x"), (other, other_csrf, capsule)):
            refused = who.post("/api/v1/chat/runs", headers=mutation_headers(token),
                               json={"question": CONTINUE, "previous_public_continuation": value})
            assert refused.status_code == 409
            assert refused.json()["error"]["code"] == "CONTINUATION_UNAVAILABLE"
        addresses[:] = ["127.0.0.1"]
        ask(first, csrf, CONTINUE, previous_public_continuation=capsule)
        assert not seen[-1].chat_history[-1].get("previous_public_sources")
        csrf = first.post("/api/v1/auth/demo", headers=mutation_headers(csrf)).json()["csrf_token"]
        ask(first, csrf, CONTINUE, previous_public_continuation=capsule)
        assert not seen[-1].chat_history


def test_runner_keeps_previous_citation_numbers_and_interrupt_limitations():
    old = {**SOURCE, "citation_marker": "【W4】"}
    new = {**SOURCE, "source_id": "web-new", "display_url": "https://example.org/new",
           "citation_marker": "【W5】", "citation": 1}
    request = replace(_request(), question=CONTINUE, chat_history=[{
        "role": "assistant", "content": ANSWER, "continuation": True, "previous_public_sources": [old]}])
    runner = LegacyQaRunner(lambda *args, **kwargs: {
        "unified": True, "answer": "旧资料【W4】。新资料【W5】。", "web_sources": [old, new],
        "limitations": ["回答生成中断，已保留断点。"], "truncated": True})
    try:
        answer = asyncio.run(runner.run(request))
    finally:
        runner.close()
    assert answer.sources[0]["citation"] == 4
    assert answer.markdown == f"旧资料[4]。新资料[{answer.sources[1]['citation']}]。"
    assert answer.sources[1]["citation"] != 4
    assert answer.claims[0]["evidence"][0]["citation"] == 4
    assert "回答生成中断，已保留断点。" in answer.limitations
    assert old["display_url"] not in answer.ingestion_urls


def test_anonymous_private_body_cannot_be_signed_even_if_sensitive_text_precedes_tail():
    from xiaowo_web.chat.continuation import sign_public_continuation

    meta = {"truncated": True, "sources": [SOURCE]}
    for content, metadata in [
        ("联系 abc@example.org " + ANSWER, meta),
        ("password=fixture " + ANSWER, meta),
        (ANSWER, {**meta, "structured": [{"tool": "query_grade", "scope": "public"}]}),
        (ANSWER, {**meta, "sources": [{**SOURCE, "scope": "account"}]}),
    ]:
        assert sign_public_continuation(b"test", "session-one", "校园公告", content, metadata) is None


def test_legacy_anonymous_continuation_recovers_only_same_session_unexpired_run(tmp_path, monkeypatch):
    monkeypatch.setattr("xiaowo_web.evidence.url_security._system_resolver", lambda *_: ["8.8.8.8"])
    seen = []

    class Runner:
        async def run(self, request):
            seen.append(request)
            return AnswerBundle(markdown=ANSWER, truncated=True, sources=[SOURCE])

        def close(self): pass

    app = create_app(make_settings(tmp_path), runner=Runner())
    with TestClient(app) as client, TestClient(app) as other:
        csrf, _ = bootstrap(client)
        def ask(who, token, question, **context):
            post = who.post("/api/v1/chat/runs", headers=mutation_headers(token), json={"question": question, **context})
            assert post.status_code == 200, post.text
            created = post.json()
            who.get("/api/v1" + created["events_url"])
            return created["run_id"]

        run_id = ask(client, csrf, "校园公告讲了什么")
        ask(client, csrf, CONTINUE, continue_from_run_id=run_id)
        assert seen[-1].chat_history[-1]["previous_public_sources"][0]["source_id"] == "web-official"
        token, _ = bootstrap(other)
        refused = other.post("/api/v1/chat/runs", headers=mutation_headers(token),
                             json={"question": CONTINUE, "continue_from_run_id": run_id})
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "CONTINUATION_UNAVAILABLE"


def test_dns_deadline_preserves_the_breakpoint_and_other_validated_cards(monkeypatch):
    import threading
    from xiaowo_web.chat.history_context import history_for_request

    blocked = threading.Event()
    def dns(host, port):
        if host == "slow.example.org":
            blocked.wait(2)
        return ["8.8.8.8"]

    monkeypatch.setattr("xiaowo_web.evidence.url_security._system_resolver", dns)
    messages = [{"role": "assistant", "content": "学校安排的下半部分", "metadata": {"sources": [
        {**SOURCE, "citation": 1, "display_url": "https://slow.example.org/"},
        {**SOURCE, "citation": 2, "tags": ["wechat_unverified"], "level": "unverified"},
    ]}}]

    async def check():
        try:
            history, _ = await asyncio.wait_for(history_for_request(messages, CONTINUE, timeout=.08), timeout=1)
            assert history[-1]["content"] == "学校安排的下半部分"
            cards = history[-1]["previous_public_sources"]
            assert [card["citation"] for card in cards] == [2]
            assert cards[0]["tags"] == ["wechat_unverified"]
        finally:
            blocked.set()
    asyncio.run(check())


def test_auth_continuation_uses_selected_conversation_turn_and_never_an_unrelated_capsule(tmp_path, monkeypatch):
    monkeypatch.setattr("xiaowo_web.evidence.url_security._system_resolver", lambda *_: ["8.8.8.8"])
    seen = []
    class Runner:
        async def run(self, request):
            seen.append(request)
            return AnswerBundle(markdown=request.question + " 的断点。", truncated=True, sources=[SOURCE])

        def close(self): pass

    app = create_app(make_settings(tmp_path, mode="demo"), runner=Runner())
    with TestClient(app) as client:
        csrf, _ = bootstrap(client)
        csrf = client.post("/api/v1/auth/demo", headers=mutation_headers(csrf)).json()["csrf_token"]
        def ask(question, **context):
            post = client.post("/api/v1/chat/runs", headers=mutation_headers(csrf), json={"question": question, **context})
            assert post.status_code == 200, post.text
            created = post.json()
            client.get("/api/v1" + created["events_url"])
            return created
        first = ask("第一份通知")
        ask("第二份通知", conversation_id=first["conversation_id"])
        ask(CONTINUE, conversation_id=first["conversation_id"], continue_from_run_id=first["run_id"],
            previous_public_continuation="untrusted")
        assert seen[-1].chat_history[-1]["content"] == "第一份通知 的断点。"
        assert seen[-1].chat_history[-1]["previous_public_sources"][0]["citation_marker"] == "【W4】"
        assert "第二份通知" not in str(seen[-1].chat_history)


def test_standalone_continue_refers_to_the_immediately_preceding_partial_answer():
    partial = {"role": "assistant", "content": ANSWER, "metadata": {"truncated": True}}
    assert history_for_question([partial], "继续。")[0][-1].get("continuation") is True
    assert "continuation" not in history_for_question([partial], "继续查下周校历")[0][-1]


def test_citing_a_carried_page_also_found_in_local_search_keeps_one_card_and_its_previous_id():
    old = {**SOURCE, "citation_marker": "【W4】", "previous_display_citation": 4}
    candidate = {"source": old["display_url"], "title": "本地收录同文", "content": "本地片段",
                 "citation_marker": "【K1】", "score": 1.0}
    request = replace(_request(), question=CONTINUE, chat_history=[{
        "role": "assistant", "continuation": True, "previous_public_sources": [old]}])
    runner = LegacyQaRunner(lambda *args, **kwargs: {
        "unified": True, "answer": "第一项【K1】。第二项【W4】。", "web_sources": [old],
        "candidates_found": True, "candidates": [candidate]})
    try:
        answer = asyncio.run(runner.run(request))
    finally:
        runner.close()
    assert [(s["source_id"], s["citation"]) for s in answer.sources] == [("web-official", 4)]
    assert answer.markdown == "第一项[4]。第二项[4]。"
    assert answer.claims[0]["evidence"][0]["source_id"] == "web-official"
