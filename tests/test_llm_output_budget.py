"""Exercise the serialized provider request, including LangChain's parameter aliases."""
import json

import httpx
import pytest

from utils.llm_client import LLM_CONFIG, create_llm


@pytest.mark.parametrize(("host", "budget_field"), [
    ("api.deepseek.com", "max_tokens"),
    ("compatible.example", "max_completion_tokens"),
])
def test_configured_output_limit_reaches_provider(monkeypatch, host, budget_field):
    monkeypatch.setitem(LLM_CONFIG, "base_url", f"https://{host}/v1")
    monkeypatch.setitem(LLM_CONFIG, "api_key", "fixture-key")
    monkeypatch.setitem(LLM_CONFIG, "max_tokens", 360)
    sent = {}

    def complete(client, request, **kwargs):
        sent.update(json.loads(request.content))
        return httpx.Response(200, request=request, json={
            "id": "fixture", "model": "fixture", "object": "chat.completion", "created": 0,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                         "finish_reason": "stop"}],
        })

    monkeypatch.setattr(httpx.Client, "send", complete)
    assert create_llm().invoke("hello").content == "ok"
    assert sent.get(budget_field) == 360
    assert len(set(sent) & {"max_completion_tokens", "max_tokens"}) == 1
