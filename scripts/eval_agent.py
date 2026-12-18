"""Evaluate the real unified QA loop with synthetic student and campus data only."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timedelta
import hashlib
import json
from math import ceil, isfinite
from pathlib import Path
import re
import sys
from time import perf_counter
from unittest.mock import patch

from langchain_core.messages import AIMessageChunk, ToolMessage

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.qa import unified
from scripts.eval_agent_cases import ACCOUNT, Case, cases
from utils import semester_time
from utils.llm_client import create_llm

NOW = datetime(2026, 12, 17, 8)
CHECKS = ("first_menu", "model_selection", "tools", "parameters", "answer", "followup", "evidence", "completed")
TOTALS = ("model_calls", "tool_rounds", "input_chars", "tool_schema_chars", "system_prompt_chars",
          "input_tokens", "output_tokens")


def replay_text(messages):
    """Summarize observed tool messages. Tables are rendered by the product itself."""
    parts = []
    for message in messages:
        if not isinstance(message, ToolMessage) or message.name == "expand_tools":
            continue
        result = json.loads(message.content)
        if result.get("outcome") == "auth_required":
            parts.append("请先登录。")
        elif result.get("message"):
            parts.append(result["message"])
        for row in result.get("results", []) + result.get("sources", []):
            parts.append((row.get("content") or row.get("excerpt") or "") + row["citation_marker"])
    return "".join(parts) or "查询结果见数据卡。"


class Provider:
    """Observe model inputs in either mode. The replay receives no scoring rules."""

    def __init__(self, batches, direct_reply, model=None):
        self.batches = list(batches)
        self.direct_reply = direct_reply
        self.model = model
        self.first_menu = None
        self.calls = self.input_chars = 0
        self.tool_schema_chars = self.system_prompt_chars = 0

    def bind_tools(self, tools, **kwargs):
        self.tools = tools
        self.choice = kwargs["tool_choice"]
        self.names = {t["function"]["name"] for t in tools}
        if self.first_menu is None:
            self.first_menu = self.names
        if self.model is not None:
            self.bound = self.model.bind_tools(tools, **kwargs)
        return self

    def stream(self, messages):
        self.calls += 1
        # Same counting convention across providers, independent of tokenizer.
        payload = [(m.type, m.content, getattr(m, "tool_calls", [])) for m in messages]
        self.input_chars += len(json.dumps([self.tools, payload], ensure_ascii=False))
        self.tool_schema_chars += len(json.dumps(self.tools, ensure_ascii=False))
        self.system_prompt_chars += sum(len(text) for role, text, _ in payload if role == "system")
        if self.model is not None:
            yield from self.bound.stream(messages)
            return
        if self.choice == "none" or not self.batches:
            yield AIMessageChunk(content=self.direct_reply or replay_text(messages))
            return
        if "expand_tools" in self.names and any(name not in self.names for name, _ in self.batches[0]):
            batch = (("expand_tools", {}),)
        else:
            batch = self.batches.pop(0)
        yield AIMessageChunk(content="", tool_calls=[
            {"name": name, "args": args, "id": f"r{self.calls}-{i}", "type": "tool_call"}
            for i, (name, args) in enumerate(batch)])


def matches(name, args, required):
    if name == "compare_courses":
        return {args.get(k) for k in ("course_a", "course_b")} == set(required.values())
    for key, expected in required.items():
        value = args.get(key)
        if key == "date" and value in ("今天", "明天", "后天"):
            offset = ("今天", "明天", "后天").index(value)
            value = (NOW.date() + timedelta(days=offset)).isoformat()
        if isinstance(expected, tuple):
            if not all(term in str(value) for term in expected):
                return False
        elif value != expected:
            return False
    return True


def score(case, result, executed, first_menu, batches):
    """Score only validated executions, final visible content and resolved sources."""
    names = [tool for tool, _ in case.expected]
    tools = Counter(names) == Counter(tool for tool, _ in executed)
    if case.dependent:
        tools &= batches == [[name] for name in names]
    # Ignore ordering of independent reads. Repeated tools must match in sequence.
    params = tools and all(
        name == tool and matches(tool, args, required)
        for (name, required), (tool, args) in zip(sorted(case.expected, key=lambda row: row[0]),
                                                 sorted(executed, key=lambda row: row[0])))
    answer = result.get("answer", "")
    visible = answer + "\n" + json.dumps([c["rows"] for c in result["structured"]], ensure_ascii=False)
    content = (bool(answer.strip()) and not result.get("error") and not result.get("truncated")
               and all(re.search(term, visible) for term in case.required)
               and not any(re.search(term, visible) for term in case.forbidden))
    evidence = None
    if case.sources is not None:
        rows = result.get("candidates", []) + result.get("web_sources", [])
        cited = {row.get("source_id") or row.get("id"): row for row in rows}
        evidence = set(cited) == set(case.sources)
        for source, fact in zip(case.sources, case.required):
            row = cited.get(source, {})
            text = row.get("content") or row.get("excerpt") or ""
            marker = row.get("citation_marker")
            # The matching marker must follow the fact within the same statement.
            nearby = fact + r"[^【。！？\n]*[。！？]?\s*(?:【[KW]\d+】\s*)*"
            evidence &= bool(marker and re.search(fact, text) and re.search(nearby + marker, answer))
        if not case.sources:
            evidence &= result.get("web_verification") == "insufficient" and content
    completed = params and content and evidence is not False
    return {"first_menu": set(names[:1] if case.dependent else names) <= (first_menu or set()) if names else None,
            "tools": tools, "parameters": params if any(args for _, args in case.expected) else None,
            "answer": content, "evidence": evidence, "followup": completed if case.history else None,
            "completed": completed}


def search_stub(query: str) -> dict:
    """Provide the production tool schema. All execution stops at the fixture boundary."""
    raise AssertionError("tools must execute through the fixture boundary")


def run_case(case: Case, model=None):
    provider = Provider(case.batches, case.direct_reply, model)
    executed = []
    batches = []
    proposed = []
    stream_turn = unified._stream_turn

    def record_turn(*args, **kwargs):
        response = stream_turn(*args, **kwargs)
        proposed.extend(call["name"] for call in response.tool_calls if call["name"] != "expand_tools")
        return response

    fixtures = {k: iter(rows) for k, rows in case.fixtures.items()}
    first_ms = None

    def act(state):
        entries = list(state["tool_results"])
        batches.append([call["tool"] for call in state["tool_calls"]])
        for call in state["tool_calls"]:
            name = call["tool"]
            executed.append((name, call["args"]))
            value = next(fixtures.get(name, iter(())), {"outcome": "unavailable"})
            entries.append({**call, "status": "done", "result": value})
        return {"tool_results": entries}

    def observe(kind, payload=None):
        nonlocal first_ms
        if kind == "answer_delta" and payload.get("delta") and first_ms is None:
            first_ms = (perf_counter() - started) * 1000

    state = {"query": case.question, "action_sink": observe, "force_web": case.web,
             "student_id": ACCOUNT if case.authenticated else "",
             "user_profile": {"major": "数学", "grade": "2025级"} if case.authenticated else {},
             "knowledge_search": search_stub, "public_search": search_stub,
             "chat_history": [{"role": "assistant" if i % 2 else "user", "content": text}
                              for i, text in enumerate(case.history)]}
    with (patch.object(unified, "create_llm", lambda **kw: provider),
          patch.object(unified, "_stream_turn", record_turn),
          patch.object(unified.nodes, "act", act),
          patch("tools.advisor_tools.course_name_exists", return_value=False),
          patch.object(semester_time, "semester_now", lambda: NOW)):
        started = perf_counter()
        result = unified.run_agent(state)
        elapsed = (perf_counter() - started) * 1000
    raw_selection = None
    if model is not None and provider.calls:
        raw_selection = not result.get("error") and Counter(proposed) == Counter(t for t, _ in case.expected)
    return {"id": case.key, **score(case, result, executed, provider.first_menu, batches),
            "model_selection": raw_selection,
            "executed": [name for name, _ in executed], "error": result.get("error"),
            "model_calls": result.get("model_calls", provider.calls), "tool_rounds": result["rounds"],
            "tool_schema_chars": provider.tool_schema_chars, "system_prompt_chars": provider.system_prompt_chars,
            "input_chars": provider.input_chars, "input_tokens": result.get("input_tokens"),
            "output_tokens": result.get("output_tokens"), "total_ms": round(elapsed, 3),
            "first_content_ms": round(first_ms, 3) if first_ms is not None else None}


def summarize(rows, prices=None):
    summary = {"cases": len(rows), "errors": sum(bool(r["error"]) for r in rows)}
    for key in CHECKS:
        values = [r[key] for r in rows if r[key] is not None]
        summary[key] = {"passed": sum(values), "tested": len(values)}
    for key in TOTALS:
        values = [r[key] for r in rows]
        summary[key] = None if None in values else sum(values)
    for key in ("first_content_ms", "total_ms"):
        times = sorted(r[key] for r in rows if r[key] is not None)
        summary[key] = {"samples": len(times), **{
            f"p{p}": times[ceil(p / 100 * len(times)) - 1] if times else None for p in (50, 95)}}
    summary["cost"] = None
    if prices and None not in (summary["input_tokens"], summary["output_tokens"]):
        summary["cost"] = (summary["input_tokens"] * prices[0] + summary["output_tokens"] * prices[1]) / 1e6
    return summary


def compare(report, baseline):
    old = {r["id"]: r for r in baseline["rows"]}
    changes = {"baseline": baseline["label"], "regressed": [], "fixed": []}
    for row in report["rows"]:
        before = old[row["id"]]
        if before["completed"] != row["completed"]:
            changes["fixed" if row["completed"] else "regressed"].append(row["id"])
    for key in TOTALS:
        current, prior = report["summary"][key], baseline["summary"].get(key)
        changes[key] = None if None in (current, prior) else current - prior
    return changes


def evaluate(selected, *, live=False, model_name=None, label="", prices=None, baseline=None):
    selected = list(selected)
    suite = json.dumps([NOW.isoformat(), [asdict(case) for case in selected]], sort_keys=True)
    report = {"suite": hashlib.sha256(suite.encode()).hexdigest(), "mode": "live" if live else "replay",
              "clock": NOW.isoformat(), "label": label, "prices_per_million": prices, "model": None}
    if baseline is not None and any(report[k] != baseline.get(k) for k in ("mode", "suite")):
        raise ValueError("无法对照不同模式或题集")
    model = None
    if live:
        model = create_llm(temperature=0, model=model_name)
        model.stream_usage = True
        report["model"] = model.model_name
    registry = unified._build_tool_registry()
    with patch.object(unified, "_build_tool_registry", lambda: registry):
        report["rows"] = [run_case(case, model) for case in selected]
    report["summary"] = summarize(report["rows"], prices)
    if baseline:
        report["delta"] = compare(report, baseline)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="真实模型，仍使用合成工具数据；会发出计费请求")
    parser.add_argument("--model", help="仅 --live 时覆盖配置中的模型名")
    parser.add_argument("--label", default="", help="代码版本或实验名称")
    parser.add_argument("--prices", type=float, nargs=2, metavar=("INPUT", "OUTPUT"), help="每百万 token 输入、输出单价")
    parser.add_argument("--prefix", default="", help="只跑指定题号前缀")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", type=Path, help="写入含逐题结果的 JSON")
    parser.add_argument("--baseline", type=Path, help="同题集旧版结果 JSON")
    args = parser.parse_args()
    if args.model and not args.live:
        parser.error("指定模型需要显式 --live")
    if args.prices and any(p < 0 or not isfinite(p) for p in args.prices):
        parser.error("单价须为非负有限数")
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit 须为正数")
    selected = [c for c in cases() if c.key.startswith(args.prefix)][:args.limit]
    if not selected:
        parser.error("未匹配题目")
    baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
    try:
        report = evaluate(selected, live=args.live, model_name=args.model, label=args.label,
                          prices=args.prices, baseline=baseline)
    except ValueError as exc:
        parser.error(str(exc))
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
