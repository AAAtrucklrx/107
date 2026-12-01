"""Public production acceptance; ephemeral token stays in memory, no personal queries."""
import argparse
import json
import time
from pathlib import Path

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("phase", choices=["before", "after", "extra"])
args = parser.parse_args()
report = {"phase": args.phase, "cases": []}
cases = [("hungry", "我饿了", "auto"), ("knowledge", "月亮为什么有阴晴圆缺", "auto")]
if args.phase == "after":
    cases += [("greeting", "你好", "auto"),
              ("clarify", "帮我比较两门课", "auto"),
              ("faq", "学生证丢了怎么补办", "local"),
              ("course", "查询线性代数的学生评课", "local"),
              ("web", "请联网查询中国科学技术大学最近的公开校园新闻，附来源", "web")]

if args.phase == "extra":
    cases = [("web_source", "请联网查中国科学技术大学图书馆官网与开放服务，以官方信息为准", "web"),
             ("card", "推荐几门轻松的艺术类课程", "local")]

with httpx.Client(base_url="https://xn--fiqy8y78zk5k.com", trust_env=False,
                  timeout=httpx.Timeout(180, connect=15), headers={"Origin": "https://localhost"}) as client:
    for endpoint in ("live", "ready"):
        response = client.get("/api/v1/health/" + endpoint)
        response.raise_for_status()
        report[endpoint] = response.json()
    response = client.post("/api/v1/auth/mobile/bootstrap", json={})
    response.raise_for_status()
    client.headers["Authorization"] = "Bearer " + response.json()["access_token"]

    def events_for(run):
        url = run["events_url"]
        if not url.startswith("/api/v1/"):
            url = "/api/v1" + url
        with client.stream("GET", url) as stream:
            stream.raise_for_status()
            return [json.loads(line[6:]) for line in stream.iter_lines() if line.startswith("data: ")]

    try:
        for case, question, mode in cases:
            started = time.monotonic()
            response = client.post("/api/v1/chat/runs", json={"question": question, "mode": mode})
            response.raise_for_status()
            run = response.json()
            events = events_for(run)
            terminal = next((event for event in reversed(events) if event["type"] in
                             {"answer.completed", "run.failed", "run.cancelled"}), {})
            data = terminal.get("data", {})
            entry = {"case": case, "run_id": run["run_id"], "question": question,
                     "terminal": terminal.get("type"), "seconds": round(time.monotonic() - started, 2),
                     "answer": data.get("markdown", ""), "diagnostics": data.get("diagnostics"),
                     "sources": data.get("sources"), "limitations": data.get("limitations"),
                     "tables": [e["data"] for e in events if e["type"] == "data.table"],
                     "stages": [e["data"] for e in events if e["type"] == "stage.changed"],
                     "delta_count": sum(e["type"] == "answer.delta" for e in events)}
            report["cases"].append(entry)
            print(json.dumps({k: entry[k] for k in ("case", "terminal", "seconds", "diagnostics")}, ensure_ascii=False), flush=True)
            assert entry["terminal"] == "answer.completed", entry
        if args.phase == "after":
            response = client.post("/api/v1/chat/runs", json={"question": "解释月球公转与潮汐的联系", "mode": "auto"})
            response.raise_for_status()
            run = response.json()
            time.sleep(0.3)
            response = client.post("/api/v1/chat/runs/" + run["run_id"] + "/cancel", json={})
            response.raise_for_status()
            events = events_for(run)
            report["cancel"] = {"run_id": run["run_id"], "events": [e["type"] for e in events]}
            assert "run.cancelled" in report["cancel"]["events"], report["cancel"]
    finally:
        report["ready_after"] = client.get("/api/v1/health/ready").status_code
        report["logout_status"] = client.post("/api/v1/auth/logout", json={}).status_code
        report["revoked_status"] = client.get("/api/v1/auth/session").status_code
        Path(__file__).with_name("live-" + args.phase + ".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
