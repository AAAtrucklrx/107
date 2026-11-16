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
