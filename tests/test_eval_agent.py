"""Offline regression for the benchmark itself, including the paid-mode boundary."""
from dataclasses import replace
import json
import socket
import sqlite3
import sys

from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage
import pytest

from scripts import eval_agent as ev


def pick(key):
    return next(c for c in ev.cases() if c.key == key)


def test_replay_runs_the_real_policy_without_network_or_account_tools(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected external call")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(sqlite3, "connect", forbidden)
    monkeypatch.setattr(ev, "create_llm", forbidden)
    monkeypatch.setattr(ev.unified.nodes, "act", forbidden)
    bank = list(ev.cases())
    assert len(bank) == len({c.key for c in bank}) == len({(c.question, c.history) for c in bank}) == 500
    report = ev.evaluate(bank)
    summary = report["summary"]
    assert summary["followup"]["tested"] == 132
    assert summary["evidence"]["tested"] == 140
    assert summary["errors"] == 0
    assert not [row["id"] for row in report["rows"] if not row["completed"]]
    assert summary["input_tokens"] is summary["output_tokens"] is summary["cost"] is None
    assert summary["model_selection"]["tested"] == 0
    rows = {row["id"]: row for row in report["rows"]}
    assert rows["clock-0"]["model_calls"] == 0
    for key in ("tool_schema_chars", "system_prompt_chars"):
        assert rows["clock-0"][key] == 0
        assert summary[key] == sum(row[key] for row in rows.values()) > 0
    assert rows["transcript-0"]["model_calls"] == 1
    assert rows["chain-0"]["tool_rounds"] == 3
    assert rows["chain-0"]["input_chars"] > rows["transcript-0"]["input_chars"] > 0
    assert rows["private-0"]["executed"] == ["query_grade"]
    assert rows["cancel-0"]["executed"] == []


def test_provider_counts_current_tools_and_system_text_per_stream():
    provider = ev.Provider((), "完成")
    menu = [{"function": {"name": "lookup", "description": "查询"}}]
    messages = [SystemMessage(content="规则\n一"), HumanMessage(content="问题"), SystemMessage(content="二")]
    provider.bind_tools(menu, tool_choice="auto")
    list(provider.stream(messages))
    list(provider.stream(messages))
    provider.bind_tools([], tool_choice="none")
    list(provider.stream(messages[:1]))
    assert provider.tool_schema_chars == 2 * len(json.dumps(menu, ensure_ascii=False)) + len("[]")
    assert provider.system_prompt_chars == 2 * len("规则\n一二") + len("规则\n一")
    payload = [(m.type, m.content, []) for m in messages]
    assert provider.input_chars == (2 * len(json.dumps([menu, payload], ensure_ascii=False))
                                    + len(json.dumps([[], payload[:1]], ensure_ascii=False)))


def test_scoring_uses_observed_calls_not_replay_or_gold_answers():
    grade = pick("grade-0")
    wrong_tool = ev.run_case(replace(grade, batches=((("query_exam", {}),),)))
    assert not wrong_tool["tools"] and not wrong_tool["completed"]
    wrong_args = ev.run_case(replace(grade, batches=((("query_grade", {"course_name": "微积分"}),),)))
    assert wrong_args["tools"] and not wrong_args["parameters"] and not wrong_args["completed"]
    stale = ev.run_case(replace(pick("scope-0"), history=(), direct_reply="在演示楼099。【K1】"))
    assert not stale["answer"] and not stale["evidence"]
    swapped = ev.run_case(replace(pick("supplement-0"), direct_reply="演示楼101【W1】。11号窗口【K1】。"))
    assert swapped["answer"] and not swapped["evidence"] and not swapped["completed"]
    chain = pick("chain-0")
    parallel = ev.run_case(replace(chain, batches=(sum(chain.batches, ()),)))
    assert not parallel["tools"] and not parallel["completed"]


class StubLiveModel:
    model_name = "stub-live"

    def bind_tools(self, tools, **kwargs):
        return self

    def stream(self, messages):
        yield AIMessageChunk(content="没有核实。", usage_metadata={
            "input_tokens": 250, "output_tokens": 50, "total_tokens": 300})


def test_paid_mode_is_opt_in_and_counts_provider_usage(monkeypatch):
    model = StubLiveModel()
    monkeypatch.setattr(ev, "create_llm", lambda **kw: model)
    report = ev.evaluate([pick("grade-0")], live=True, prices=(2, 10))
    row, = report["rows"]
    assert report["model"] == model.model_name and model.stream_usage
    assert not row["tools"] and not row["completed"] and row["model_selection"] is False
    assert report["summary"]["cost"] == pytest.approx(0.001)
    assert row["first_content_ms"] is not None and row["first_content_ms"] <= row["total_ms"]
    assert ev.summarize([row, {**row, "input_tokens": None}], prices=(2, 10))["cost"] is None


def test_live_model_request_is_isolated_and_scored_before_server_normalization():
    class ReadGrade(StubLiveModel):
        def stream(self, messages):
            usage = {"input_tokens": 50, "output_tokens": 5, "total_tokens": 55}
            if messages[-1].type == "tool":
                assert json.loads(messages[-1].content)["grades"][0]["score"] == 73
                yield AIMessageChunk(content="请看成绩单。", usage_metadata=usage)
            else:
                yield AIMessageChunk(content="", usage_metadata=usage, tool_calls=[{
                    "id": "call", "name": "query_grade", "args": {"course_name": "图论", "student_id": "forged"},
                }])

    case = replace(pick("grade-0"), batches=())
    row = ev.run_case(case, ReadGrade())
    assert row["model_selection"] and row["parameters"] and row["completed"]
    assert (row["model_calls"], row["input_tokens"], row["output_tokens"]) == (2, 100, 10)
    assert "forged" not in json.dumps(row) and ev.ACCOUNT not in json.dumps(row)


def test_cli_and_same_question_comparison(monkeypatch, tmp_path):
    output = tmp_path / "sample.json"
    monkeypatch.setattr(sys, "argv", ["eval_agent", "--prefix", "date-", "--limit", "2",
                                     "--label", "previous", "--output", str(output)])
    ev.main()
    before = json.loads(output.read_text(encoding="utf-8"))
    assert before["mode"] == "replay" and before["summary"]["cases"] == 2
    selected = [pick("date-0"), pick("date-1")]
    after = ev.evaluate(selected, baseline=before)
    assert after["delta"]["regressed"] == [] and after["delta"]["input_chars"] == 0
    for key in ("tool_schema_chars", "system_prompt_chars"):
        assert after["delta"][key] == 0
        del before["summary"][key]
    legacy = ev.compare(after, before)
    assert legacy["tool_schema_chars"] is legacy["system_prompt_chars"] is None
    assert legacy["input_chars"] == 0
    before["rows"][0]["completed"] = False
    assert ev.compare(after, before)["fixed"] == ["date-0"]
    with pytest.raises(ValueError):
        ev.evaluate([replace(selected[0], question="新问题"), selected[1]], baseline=before)
    with pytest.raises(ValueError):
        ev.evaluate(selected, live=True, baseline=before)


@pytest.mark.parametrize("options", [["--model", "test"], ["--prices", "3", "nan"], ["--limit", "0"]])
def test_cli_rejects_ambiguous_or_invalid_options(monkeypatch, options):
    monkeypatch.setattr(sys, "argv", ["eval_agent", *options])
    with pytest.raises(SystemExit) as error:
        ev.main()
    assert error.value.code == 2
