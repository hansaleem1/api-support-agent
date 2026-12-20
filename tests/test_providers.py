import json
from types import SimpleNamespace

import httpx
import pytest

from support_agent.providers import StubProvider, get_provider
from support_agent.providers.anthropic import AnthropicProvider, to_anthropic
from support_agent.providers.openai_compat import OpenAICompatProvider
from support_agent.tools import TOOL_SPECS

HISTORY = [
    {"role": "system", "content": "sys"},
    {"role": "user", "content": "ticket"},
    {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "t1", "type": "function", "function": {"name": "list_models", "arguments": "{}"}}
        ],
    },
    {"role": "tool", "tool_call_id": "t1", "content": '{"models": []}'},
]


def test_default_provider_falls_back_to_stub_without_key():
    assert isinstance(get_provider(), StubProvider)


def test_strict_mode_raises_without_key():
    with pytest.raises(RuntimeError):
        get_provider("mistral", allow_fallback=False)


def test_unknown_provider():
    with pytest.raises(ValueError):
        get_provider("nope")


def test_env_var_selects_provider(monkeypatch):
    monkeypatch.setenv("SUPPORT_AGENT_PROVIDER", "stub")
    assert get_provider().name == "stub"


def test_to_anthropic_translates_tools_and_results():
    payload = to_anthropic(HISTORY, TOOL_SPECS)
    assert payload["system"] == "sys"
    assert [m["role"] for m in payload["messages"]] == ["user", "assistant", "user"]
    assert payload["messages"][1]["content"][0]["type"] == "tool_use"
    assert payload["messages"][2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "t1",
        "content": '{"models": []}',
    }
    assert {t["name"] for t in payload["tools"]} >= {"replay_http", "submit_diagnosis"}
    assert "input_schema" in payload["tools"][0]


def test_anthropic_adapter_parses_tool_use():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["key"] = request.headers["x-api-key"]
        return httpx.Response(
            200,
            json={
                "content": [
                    {"type": "text", "text": "Reproducing."},
                    {"type": "tool_use", "id": "tu1", "name": "replay_http", "input": {"curl": "curl x"}},
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    p = AnthropicProvider(model="claude-test", api_key="sk-test-anthropic", client=client)
    turn = p.complete(HISTORY, TOOL_SPECS)
    assert turn.content == "Reproducing."
    assert turn.tool_calls[0].name == "replay_http"
    assert turn.tool_calls[0].arguments == {"curl": "curl x"}
    assert seen["key"] == "sk-test-anthropic" and seen["body"]["model"] == "claude-test"


def test_openai_compat_adapter_parses_tool_calls():
    call = SimpleNamespace(
        id="c1", function=SimpleNamespace(name="run_python", arguments='{"code": "print(1)"}')
    )
    resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=[call]))],
        usage=SimpleNamespace(prompt_tokens=3, completion_tokens=4),
    )
    captured = {}

    class FakeCompletions:
        def create(self, **kw):
            captured.update(kw)
            return resp

    fake = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    p = OpenAICompatProvider("mistral", "mistral-large-latest", "k", client=fake)
    turn = p.complete(HISTORY, TOOL_SPECS)
    assert turn.tool_calls[0].arguments == {"code": "print(1)"}
    assert captured["tools"] is TOOL_SPECS and captured["model"] == "mistral-large-latest"


def test_openai_adapter_against_mock_server(mock):
    """The real OpenAI SDK path, pointed at the local mock (tool calling round trip)."""
    p = OpenAICompatProvider("openai", "gpt-4o-mini", "sk-test-valid-1", base_url=mock.url + "/v1")
    turn = p.complete([{"role": "user", "content": "hi"}], TOOL_SPECS)
    assert turn.tool_calls and turn.tool_calls[0].name == TOOL_SPECS[0]["function"]["name"]
