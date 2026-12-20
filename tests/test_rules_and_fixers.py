import pytest

from support_agent import knowledge
from support_agent.fixers import FIXERS, closest_model, propose_fix
from support_agent.rules import Observation, classify


def obs(text, kind="error", **kw):
    return Observation(artifact_type=kind, artifact=text, **kw)


@pytest.mark.parametrize(
    "text,label",
    [
        ("Error code: 429 - insufficient_quota", "insufficient_quota"),
        ("Error code: 429 - Rate limit reached for gpt-4o", "rate_limit_no_backoff"),
        ("APIRemovedInV1: You tried to access openai.ChatCompletion", "sdk_version_mismatch"),
        ("httpx.ReadTimeout: The read operation timed out", "client_timeout_too_low"),
        ("Error code: 404 Invalid URL (POST /chat/completions)", "wrong_base_url"),
        ("Error code: 401 - Incorrect API key provided: sk-proj-***", "auth_invalid_or_revoked_key"),
        ("HTTP 503 The server is overloaded", "server_overloaded"),
        ("The model is less accurate than last month", "unknown"),
    ],
)
def test_classify_from_error_text(text, label):
    assert classify(obs(text))[0] == label


def test_unexpanded_var_beats_generic_401():
    o = obs(
        "curl ...",
        kind="curl",
        status=401,
        error_message="Incorrect API key provided: x",
        request={"unexpanded_vars": ["$OPENAI_API_KEY"]},
    )
    assert classify(o)[0] == "auth_env_var_not_expanded"


def test_every_fixer_has_a_catalog_entry():
    assert set(FIXERS) <= set(knowledge.CAUSES)


def test_catalog_search_ranks_signals():
    assert (
        knowledge.search("Error 429 insufficient_quota exceeded your current quota")[0].label
        == "insufficient_quota"
    )


def test_closest_model():
    assert closest_model("gpt4o-mini") == "gpt-4o-mini"
    assert closest_model("mistral-large") == "mistral-large-latest"
    assert closest_model("totally-unknown-model-xyz") is None


def test_env_var_fixer_switches_quotes():
    fixed = propose_fix(
        "auth_env_var_not_expanded", "curl", "curl x -H 'Authorization: Bearer $OPENAI_API_KEY' -d '{}'"
    )
    assert '-H "Authorization: Bearer $OPENAI_API_KEY"' in fixed
    assert "-d '{}'" in fixed


def test_malformed_json_fixer_handles_python_dict_and_trailing_comma():
    fixed = propose_fix("malformed_json_body", "curl", "curl x -d \"{'model': 'gpt-4o', 'stream': False}\"")
    assert '-d \'{"model": "gpt-4o", "stream": false}\'' in fixed
    fixed = propose_fix("malformed_json_body", "curl", "curl x -d '{\"a\": 1,}'")
    assert "-d '{\"a\": 1}'" in fixed


def test_sdk_fixer_rewrites_call_and_subscripts():
    code = (
        'import openai\nresp = openai.ChatCompletion.create(model="m", messages=[])\n'
        'print(resp["choices"][0]["message"]["content"])'
    )
    fixed = propose_fix("sdk_version_mismatch", "python", code)
    assert "openai.chat.completions.create(" in fixed
    assert "resp.choices[0].message.content" in fixed


@pytest.mark.parametrize(
    "before,after",
    [
        ('OpenAI(base_url="https://api.openai.com")', 'OpenAI(base_url="https://api.openai.com/v1")'),
        (
            'OpenAI(base_url="https://api.openai.com/v1/chat/completions")',
            'OpenAI(base_url="https://api.openai.com/v1")',
        ),
        (
            "curl https://api.openai.com/v1/v1/chat/completions",
            "curl https://api.openai.com/v1/chat/completions",
        ),
    ],
)
def test_base_url_fixer(before, after):
    kind = "curl" if before.startswith("curl") else "python"
    assert propose_fix("wrong_base_url", kind, before) == after


def test_fixer_returns_none_when_nothing_to_change():
    assert propose_fix("unsupported_parameter", "python", "print('no params')") is None
    assert propose_fix("insufficient_quota", "curl", "curl x") is None
