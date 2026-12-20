import json

import pytest
from fastapi.testclient import TestClient

from support_agent.mock_api.server import app

client = TestClient(app)
OK = {"Authorization": "Bearer sk-test-valid-1"}
CHAT = "/v1/chat/completions"


def chat(body, headers=OK, **kw):
    return client.post(CHAT, json=body, headers=headers, **kw)


def msgs(text="hi"):
    return [{"role": "user", "content": text}]


@pytest.fixture(autouse=True)
def reset():
    client.post("/_mock/reset")


def err(resp):
    return resp.json()["error"]


def test_happy_path_has_request_id():
    r = chat({"model": "gpt-4o-mini", "messages": msgs()})
    assert r.status_code == 200
    assert r.headers["x-request-id"].startswith("req_mock_")
    assert r.json()["choices"][0]["message"]["content"]


@pytest.mark.parametrize(
    "headers,needle",
    [
        ({}, "didn't provide an API key"),
        ({"Authorization": "sk-test-valid-1"}, "didn't provide an API key"),
        ({"Authorization": "Bearer $OPENAI_API_KEY"}, "Incorrect API key provided: $OPENAI"),
        ({"Authorization": "Bearer sk-test-revoked"}, "revoked"),
        ({**OK, "OpenAI-Organization": "org-other"}, "No such organization"),
    ],
)
def test_auth_failures(headers, needle):
    r = chat({"model": "gpt-4o-mini", "messages": msgs()}, headers=headers)
    assert r.status_code == 401
    assert needle in err(r)["message"]


def test_burst_key_fails_twice_then_succeeds():
    h = {"Authorization": "Bearer sk-test-burst-1"}
    codes = [chat({"model": "gpt-4o-mini", "messages": msgs()}, headers=h).status_code for _ in range(3)]
    assert codes == [429, 429, 200]


def test_burst_429_has_retry_headers():
    r = chat(
        {"model": "gpt-4o-mini", "messages": msgs()}, headers={"Authorization": "Bearer sk-test-burst-1"}
    )
    assert err(r)["code"] == "rate_limit_exceeded"
    assert "retry-after-ms" in r.headers


def test_quota_and_overload():
    r = chat({"model": "gpt-4o", "messages": msgs()}, headers={"Authorization": "Bearer sk-test-noquota"})
    assert (r.status_code, err(r)["code"]) == (429, "insufficient_quota")
    r = chat({"model": "gpt-4o", "messages": msgs()}, headers={"Authorization": "Bearer sk-test-overloaded"})
    assert r.status_code == 503


def test_malformed_json_and_content_type():
    r = client.post(CHAT, content=b'{"model": "gpt-4o",}', headers={**OK, "Content-Type": "application/json"})
    assert r.status_code == 400 and "could not parse the JSON body" in err(r)["message"]
    r = client.post(
        CHAT,
        content=json.dumps({"model": "gpt-4o", "messages": msgs()}),
        headers={**OK, "Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 400 and "x-www-form-urlencoded" in err(r)["message"]


@pytest.mark.parametrize(
    "body,status,code",
    [
        ({"model": "gpt4o", "messages": msgs()}, 404, "model_not_found"),
        ({"model": "o3-mini", "max_tokens": 10, "messages": msgs()}, 400, "unsupported_parameter"),
        ({"model": "gpt-4o", "temperature": 3, "messages": msgs()}, 400, "decimal_above_max_value"),
        ({"model": "gpt-4o-mini", "messages": msgs("x" * 600_000)}, 400, "context_length_exceeded"),
        ({"model": "gpt-4o", "messages": [{"role": "bot", "content": "x"}]}, 400, "invalid_value"),
        ({"model": "text-embedding-3-small", "messages": msgs()}, 400, "model_not_supported"),
    ],
)
def test_request_validation(body, status, code):
    r = chat(body)
    assert r.status_code == status
    assert err(r)["code"] == code


def test_json_mode_requires_json_word():
    body = {"model": "gpt-4o-mini", "response_format": {"type": "json_object"}}
    assert chat({**body, "messages": msgs("give me a city")}).status_code == 400
    assert chat({**body, "messages": msgs("answer in JSON")}).status_code == 200


def test_tool_message_needs_preceding_tool_calls():
    tools = [{"type": "function", "function": {"name": "get_weather", "parameters": {}}}]
    first = chat({"model": "gpt-4o-mini", "messages": msgs(), "tools": tools}).json()
    call = first["choices"][0]["message"]["tool_calls"][0]
    tool_msg = {"role": "tool", "tool_call_id": call["id"], "content": "{}"}
    bad = chat({"model": "gpt-4o-mini", "messages": msgs() + [tool_msg]})
    assert bad.status_code == 400 and "role 'tool'" in err(bad)["message"]
    good = chat({"model": "gpt-4o-mini", "messages": msgs() + [first["choices"][0]["message"], tool_msg]})
    assert good.status_code == 200


def test_embeddings_reject_empty_strings():
    r = client.post(
        "/v1/embeddings", json={"model": "text-embedding-3-small", "input": ["a", " "]}, headers=OK
    )
    assert r.status_code == 400 and "empty string" in err(r)["message"]


def test_unknown_path_is_invalid_url():
    r = client.post("/chat/completions", json={}, headers=OK)
    assert r.status_code == 404
    assert err(r)["message"] == "Invalid URL (POST /chat/completions)"


def test_streaming_uses_sse_framing():
    with client.stream(
        "POST", CHAT, headers=OK, json={"model": "gpt-4o-mini", "stream": True, "messages": msgs()}
    ) as r:
        lines = [ln for ln in r.iter_lines() if ln]
    assert all(ln.startswith("data: ") for ln in lines)
    assert lines[-1] == "data: [DONE]"
    json.loads(lines[0][len("data: ") :])
