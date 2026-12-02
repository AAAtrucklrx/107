import json
from xiaowo_web.chat.models import AnswerBundle
from xiaowo_web.chat.diagnostics import run_diagnostics


def test_diagnostics_keep_facts_not_private_payloads():
    bundle = AnswerBundle(markdown="私人答案", intent="查成绩", terminal_reason="local_answer",
        thoughts=[{"reason":"秘密推理"}], rewritten_query="个人改写", rewrite_ms=3,
        retrieval={"candidate_count":12,"candidates_found":False,"generation_degraded":True,
                   "effective_query":"私人问题", "public_query":"秘密查询", "secret":"token-value",
                   "tool_outcomes":[{"tool":"query_grade","outcome":"ok","scope":"account","raw":"password"}],
                   "phase_timings_ms":{"local_qa":50,"password":999}},
        structured=[{"rows":[["秘密成绩"]]}])
    data = run_diagnostics(bundle, 100)
    assert data["intent"] == "查成绩"
    assert data["tools"] == [{"tool":"query_grade","outcome":"ok","scope":"account"}]
    assert data["row_count"] == 1 and data["generation_degraded"] is True
    assert data["phase_timings_ms"] == {"local_qa":50}
    encoded = json.dumps(data, ensure_ascii=False)
    for forbidden in ("私人", "秘密", "password", "token-value", "秘密推理", "\"raw\""):
        assert forbidden not in encoded


def test_diagnostics_reject_unexpected_values_and_nonfinite_timings():
    data = run_diagnostics(AnswerBundle(markdown="",intent="秘密",terminal_reason="token-value",
        retrieval={"candidate_count":-1,"phase_timings_ms":{"local_qa":float('nan')},
                   "tool_outcomes":[{"tool":"password","outcome":"secret"}]}), float('inf'))
    assert data["intent"] == "unknown" and data["terminal_reason"] == "unknown"
    assert data["tools"] == [] and data["phase_timings_ms"] == {}
    assert data["total_ms"] is None and data["candidate_count"] is None


def test_diagnostics_include_bounded_round_count_and_public_tool():
    data = run_diagnostics(AnswerBundle(markdown="完成", retrieval={
        "completion_reason": "unified_answer", "tool_rounds": 2,
        "tool_outcomes": [{"tool": "search_web", "outcome": "needs_input", "scope": "public"}]}), 20)
    assert data["tool_rounds"] == 2 and data["completion_reason"] == "unified_answer"
    assert data["tools"][0]["outcome"] == "needs_input"


def test_diagnostics_record_campus_tool_outcomes_and_timings():
    names = ["search_campus_notices", "query_faculty_and_org"]
    outcomes = [{"tool": name, "scope": "public", "outcome": "ok"} for name in names]
    timings = [{"tool": name, "elapsed_ms": ms} for name, ms in zip(names, (12.5, 7.25))]
    data = run_diagnostics(AnswerBundle(markdown="完成", retrieval={
        "tool_outcomes": outcomes, "tool_timings_ms": timings,
    }), 24)
    assert data["tools"] == outcomes
    assert data["tool_timings_ms"] == timings


def test_failed_and_cancelled_runs_emit_diagnostics_once(caplog):
    import logging
    import time
    from types import SimpleNamespace
    from xiaowo_web.chat.manager import ChatManager
    class Store:
        finished = False
        def get_run(self, run_id):
            return SimpleNamespace(created_at=time.time() - .1)
        def finish_run(self, *args, **kwargs):
            if self.finished:
                return None
            self.finished = True
            return object()
    with caplog.at_level(logging.INFO, logger="xiaowo.chat.diagnostics"):
        for method, args in [("_finish_cancelled", ("synthetic-cancel",)),
                             ("_fail", ("synthetic-fail", "UPSTREAM_TIMEOUT", "不应写进诊断的正文"))]:
            manager = ChatManager(SimpleNamespace(max_concurrent_runs=1, session_secret=""), Store(), None)
            getattr(manager, method)(*args)
            getattr(manager, method)(*args)
    records = [r.message for r in caplog.records if "run_diagnostics" in r.message]
    assert len(records) == 2
    assert all("不应写进诊断" not in record for record in records)
    assert '"status": "cancelled"' in records[0]
    assert '"status": "failed"' in records[1]
