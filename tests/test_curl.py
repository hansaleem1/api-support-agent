import pytest

from support_agent.sandbox.curl import CurlParseError, parse_curl, tokenize
from support_agent.sandbox.rewrite import rewrite_hosts

ENV = {"OPENAI_API_KEY": "sk-test-valid-9"}


def test_single_quotes_do_not_expand_vars():
    words, literal = tokenize("curl -H 'Authorization: Bearer $OPENAI_API_KEY' x", ENV)
    assert words[2] == "Authorization: Bearer $OPENAI_API_KEY"
    assert literal == ["$OPENAI_API_KEY"]


def test_double_quotes_and_braces_expand():
    words, literal = tokenize('curl -H "Authorization: Bearer ${OPENAI_API_KEY}" x', ENV)
    assert words[2] == "Authorization: Bearer sk-test-valid-9"
    assert literal == []


def test_line_continuations_and_body():
    req = parse_curl("curl https://h/v1/x \\\n  -H 'A: b' \\\n  -d '{\"k\": 1}'", ENV)
    assert req.method == "POST"
    assert req.headers["A"] == "b"
    assert req.body == '{"k": 1}'


def test_data_without_content_type_defaults_to_form():
    req = parse_curl("curl https://h -d '{}'")
    assert req.header("content-type") == "application/x-www-form-urlencoded"


def test_json_flag_sets_content_type_and_retry_and_timeout():
    req = parse_curl("curl --retry 3 -m 5 --json '{}' https://h")
    assert req.header("Content-Type") == "application/json"
    assert (req.retries, req.max_time, req.url) == (3, 5.0, "https://h")


def test_rejects_non_curl():
    with pytest.raises(CurlParseError):
        parse_curl("wget https://h")


def test_rewrite_keeps_path():
    out = rewrite_hosts(
        "https://api.openai.com/chat/completions and https://api.mistral.ai/v1/models", "http://127.0.0.1:9"
    )
    assert out == "http://127.0.0.1:9/chat/completions and http://127.0.0.1:9/v1/models"
