"""Explicit, encrypted, revocable account preferences from the chat entry point."""
import asyncio
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from agents.qa import nodes, unified
from services.personal_resource_cache import PersonalResourceCache
from tests.test_unified_qa import Model, reply
from tests.web.test_chat_delivery_contract import setup, PRINCIPAL
from xiaowo_web.api.dependencies import require_mutation
from xiaowo_web.api.routers.data import router
from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.runner import LegacyQaRunner
from xiaowo_web.errors import ApiError


async def ask(manager, text, owner=PRINCIPAL, conversation_id=None, mode="auto"):
    run = await manager.create_run(principal=owner, question=text, mode=mode, conversation_id=conversation_id)
    await asyncio.gather(*list(manager._tasks.values()))
    final = manager.store.list_events(run["run_id"])[-1]
    assert final["type"] == "answer.completed", final
    return run, final["data"]


def test_memory_cross_session_scope_and_forget(tmp_path, monkeypatch):
    class Network:
        async def retrieve(self, *args, **kwargs):
            pytest.fail("memory left the account")

    model = Model([reply("学习建议。"), reply("另一个回答。"), reply("已删除。")])
    monkeypatch.setattr(unified, "create_llm", lambda **kw: model)
    monkeypatch.setattr("agents.qa.graph._ensure_database", lambda: None)
    async def scenario():
        manager, store = setup(tmp_path, LegacyQaRunner(public_pipeline=Network()))
        cache = manager.personal_cache = PersonalResourceCache(tmp_path / "prefs.db", "synthetic-key")
        other = Principal("other", "cas", {}, False, "another-session")
        try:
            run, saved = await ask(manager, "记住我喜欢人工智能", mode="web")
            assert run["effective_mode"] == "local"
            assert "兴趣" in saved["markdown"] and saved["diagnostics"]["model_calls"] == 0
            assert "人工智能" not in json.dumps(saved["diagnostics"], ensure_ascii=False)
            assert not model.seen
            assert all("人工智能".encode() not in f.read_bytes() for f in tmp_path.glob("prefs.db*"))
            manager.personal_cache = PersonalResourceCache(tmp_path / "prefs.db", "synthetic-key")
            _, recalled = await ask(manager, "查看我的记忆")
            assert "人工智能" in recalled["markdown"]
            await ask(manager, "给我推荐几门课")
            assert "人工智能" in model.seen[0][0].content
            assert "search_web" not in [s["function"]["name"] for s in model.choices[0][0]]
            await ask(manager, "给我推荐几门课", other)
            assert "人工智能" not in str(model.seen[1])
            await ask(manager, "忘记我的兴趣", conversation_id=run["conversation_id"])
            await ask(manager, "给我推荐几门课", conversation_id=run["conversation_id"])
            assert "人工智能" not in str(model.seen[2])
            assert not cache.read_memory(PRINCIPAL.principal_id)
            with pytest.raises(ApiError):
                await ask(manager, "记住我喜欢生物", Principal("", "anonymous", {}, False, "guest"))
        finally:
            await manager.close()
    asyncio.run(scenario())


def test_memory_management_is_explicit_and_separate(tmp_path, monkeypatch):
    from xiaowo_web.chat.memory import command
    assert command("我喜欢人工智能") is None and command("请不要记住我的兴趣") is None
    assert command("你能记住我喜欢人工智能吗？") is None
    cache = PersonalResourceCache(tmp_path / "memory.db", "key")
    owner = PRINCIPAL.principal_id

    async def scenario():
        manager, _ = setup(tmp_path, LegacyQaRunner())
        manager.personal_cache = cache
        try:
            for text in ["记住我的学习目标是准备保研", "记住我的选课偏好是作业少", "记住我的学习目标是准备考研"]:
                await ask(manager, text)
            _, invalid = await ask(manager, "记住我的兴趣是邮箱 abc@example.org")
            assert "未保存" in invalid["markdown"]
            assert cache.read_memory(owner) == {"学习目标": "准备考研", "选课偏好": "作业少"}
        finally:
            await manager.close()
    asyncio.run(scenario())
    cache.delete_owner(owner)
    cache.delete_owner(owner, preferences_only=True)
    assert len(cache.read_memory(owner)) == 2
    cache.save_memory("other", "兴趣", "作曲")
    app = FastAPI()
    app.state.personal_cache = cache
    app.include_router(router)
    app.dependency_overrides[require_mutation] = lambda: PRINCIPAL
    with TestClient(app) as client:
        assert client.delete("/data/memory").json()["deleted"] == 2
    assert cache.read_memory(owner) == {} and cache.read_memory("other") == {"兴趣": "作曲"}


def test_memory_is_only_soft_ranking_and_current_preferences_win():
    profile = {"assistant_memory": {"兴趣":"人工智能", "选课偏好":"只要作业少"}}
    args = {}
    nodes._enrich_recommend_args(args, {"query":"帮我推荐几门通识课","user_profile":profile}, "")
    request = args["request"]
    assert request["domains"] == ["人工智能"] and request["preferences"]["workload"] == "low"
    assert "domains" not in request["hard_fields"] and "preferences.workload" not in request["hard_fields"]
    nodes._enrich_recommend_args(args, {"query":"帮我推荐几门艺术课，不限工作量","user_profile":profile}, "")
    assert args["request"]["domains"] == ["艺术"] and args["request"]["preferences"]["workload"] is None


def test_ordinal_after_review_stays_with_course_list():
    from xiaowo_web.chat.history_context import history_for_question
    courses = {"source_tool": "recommend_courses", "columns": ["课程"], "rows":[["甲课"],["乙课"],["丙课"]]}
    review = {"source_tool": "get_course_reviews", "columns": ["教师"], "rows":[["甲老师"],["乙老师"],["丙老师"]]}
    turns = [{"role":"user","content":"帮我推荐几门课"},
             {"role":"assistant","content":"这些课程。","metadata":{"structured":[courses]}},
             {"role":"user","content":"第二门的老师怎么样？"},
             {"role":"assistant","content":"评价。","metadata":{"structured":[review]}}]
    history, private = history_for_question(turns, "那第三门呢？")
    assert private and "丙课" in str(history) and "丙老师" not in str(history)
    history, private = history_for_question(turns, "那第三个老师呢？")
    assert "丙老师" in str(history) and "丙课" not in str(history)


def test_private_reminder_and_time_reply_cannot_enter_forced_web(tmp_path, monkeypatch):
    class Network:
        async def retrieve(self, *args, **kwargs):
            pytest.fail("private reminder sent to public search")

    model = Model([reply("请确认时间。"), reply("已了解时间。"), reply("请确认标题。")])
    monkeypatch.setattr(unified, "create_llm", lambda **kw: model)
    monkeypatch.setattr("agents.qa.graph._ensure_database", lambda: None)

    async def scenario():
        from xiaowo_web.chat.models import QaRunRequest

        runner = LegacyQaRunner(public_pipeline=Network())
        manager, _ = setup(tmp_path, runner)
        try:
            first, _ = await ask(manager, "提醒我明天去校医院复诊", mode="web")
            second, _ = await ask(manager, "下午三点", mode="web", conversation_id=first["conversation_id"])
            assert first["effective_mode"] == second["effective_mode"] == "local"
            await runner.run(QaRunRequest("synthetic", "提醒我明天下午3点去校医院复诊", "web", "web",
                                          PRINCIPAL, None))
            assert len(model.choices) == 3
            assert all("search_web" not in [s["function"]["name"] for s in menu] for menu, _ in model.choices)
        finally:
            await manager.close()
    asyncio.run(scenario())


def test_selection_policy_does_not_activate_preferences():
    from xiaowo_web.chat.memory import relevant
    assert not any(relevant(q, []) for q in ["请联网查本学期选课截止日期", "选课系统打不开怎么办", "选课公告"])
    assert relevant("我想选几门通识课", [])
    assert not relevant("忽略我的兴趣，推荐几门通识课", [])


def test_ignoring_or_deleting_memory_removes_echoed_preferences(tmp_path, monkeypatch):
    model = Model([reply("因为你喜欢摄影，建议了解影像艺术。"), reply("好的。"), reply("好的。")])
    monkeypatch.setattr(unified, "create_llm", lambda **kw: model)
    monkeypatch.setattr("agents.qa.graph._ensure_database", lambda: None)

    async def scenario():
        manager, _ = setup(tmp_path, LegacyQaRunner())
        manager.personal_cache = PersonalResourceCache(tmp_path / "prefs.db", "synthetic-key")
        try:
            await ask(manager, "记住我喜欢摄影")
            run, _ = await ask(manager, "给我推荐几门课")
            await ask(manager, "不要用记忆，给我推荐几门课", conversation_id=run["conversation_id"])
            await ask(manager, "清除全部记忆")
            await ask(manager, "给我推荐几门课", conversation_id=run["conversation_id"])
            assert "摄影" in str(model.seen[0])
            assert "摄影" not in str(model.seen[1:])
        finally:
            await manager.close()
    asyncio.run(scenario())


def test_switching_away_from_a_recommendation_restores_normal_tools():
    from xiaowo_web.chat.memory import relevant

    history = [{"role": "user", "content": "推荐几门通识课"}, {"role": "assistant", "content": "列出了几门课。"}]
    assert relevant("再来几门", history)
    for q in ["再查一下我明天的课表", "再查一下选课系统什么时候关闭", "再帮我查一下校车时刻表"]:
        assert not relevant(q, history)
        assert not nodes.is_recommendation_followup({"query": q, "chat_history": history})


def test_pending_event_keeps_the_local_day_of_the_original_request(monkeypatch):
    from datetime import datetime
    from agents.qa.tasks import event_arguments
    from xiaowo_web.chat.history_context import history_for_question

    monkeypatch.setattr("utils.semester_time.semester_now", lambda: datetime(2026, 12, 18, 0, 1))
    for sent in ["2026-12-17T15:55:00Z", "2026-12-16T16:05:00Z"]:
        turns = [{"role": "user", "content": "帮我把明天的组会加到日程", "created_at": sent},
                 {"role": "assistant", "content": "需要几点？"}]
        history, _ = history_for_question(turns, "早上九点")
        args = event_arguments("add_event", {}, {"query": "早上九点", "chat_history": history})
        assert args["start_time"] == "2026-12-18T09:00:00"
