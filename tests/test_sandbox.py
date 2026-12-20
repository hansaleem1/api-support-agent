import os

from support_agent.sandbox import replay, run_python


def test_python_snippet_reaches_mock_via_sdk(mock):
    code = (
        "from openai import OpenAI\n"
        "r = OpenAI().chat.completions.create(model='gpt-4o-mini', "
        "messages=[{'role': 'user', 'content': 'hi'}])\n"
        "print(r.choices[0].message.content)"
    )
    r = run_python(code, mock.url, {"OPENAI_API_KEY": "sk-test-valid-1"})
    assert r.ok, r.stderr
    assert "mock completion" in r.stdout


def test_external_network_is_blocked(mock):
    code = "import urllib.request\nurllib.request.urlopen('http://example.com', timeout=2)"
    r = run_python(code, mock.url)
    assert not r.ok
    assert "sandbox" in r.stderr and "blocked" in r.stderr


def test_direct_ip_connection_is_blocked(mock):
    code = "import socket\ns = socket.socket()\ns.settimeout(1)\ns.connect(('1.1.1.1', 443))"
    r = run_python(code, mock.url)
    assert "network access to 1.1.1.1 is blocked" in r.stderr


def test_timeout_kills_snippet(mock):
    r = run_python("import time\ntime.sleep(30)", mock.url, timeout_s=1)
    assert r.timed_out and not r.ok
    assert r.elapsed_s < 10


def test_parent_secrets_do_not_leak(mock, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-real-should-not-leak")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "nope")
    r = run_python(
        "import os\nprint(os.environ.get('OPENAI_API_KEY'), os.environ.get('AWS_SECRET_ACCESS_KEY'))",
        mock.url,
        {"OPENAI_API_KEY": "sk-test-valid-1"},
    )
    assert r.stdout.strip() == "sk-test-valid-1 None"
    assert os.environ["OPENAI_API_KEY"] == "sk-real-should-not-leak"


def test_snippet_runs_in_temp_dir(mock):
    r = run_python("import os\nprint(os.getcwd())", mock.url)
    assert "support-sandbox-" in r.stdout


def test_replay_success_and_redaction(mock):
    cmd = (
        'curl https://api.openai.com/v1/chat/completions -H "Content-Type: application/json" '
        '-H "Authorization: Bearer $OPENAI_API_KEY" '
        '-d \'{"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "hi"}]}\''
    )
    r = replay(cmd, mock.url, {"OPENAI_API_KEY": "sk-test-valid-1"})
    assert r.ok and r.status == 200 and r.request_id
    assert r.request["headers"]["Authorization"] == "Bearer ***"


def test_replay_refuses_unknown_hosts(mock):
    r = replay("curl https://evil.example.com/v1/models", mock.url)
    assert not r.ok and "only replays" in r.error


def test_curl_retry_flag_recovers_from_burst(mock):
    base = (
        "curl RETRY https://api.openai.com/v1/chat/completions "
        '-H "Content-Type: application/json" -H "Authorization: Bearer $K" '
        '-d \'{"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "x"}]}\''
    )
    mock.reset()
    assert replay(base.replace("RETRY", ""), mock.url, {"K": "sk-test-burst-x"}).status == 429
    mock.reset()
    r = replay(base.replace("RETRY", "--retry 3"), mock.url, {"K": "sk-test-burst-x"})
    assert r.ok and r.attempts == 3
