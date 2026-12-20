import json

from typer.testing import CliRunner

from support_agent.cli import app

runner = CliRunner()


def test_diagnose_json_with_stub():
    r = runner.invoke(app, ["diagnose", "tickets/T009-model-typo.yaml", "-p", "stub", "--json"])
    assert r.exit_code == 0, r.output
    d = json.loads(r.stdout[r.stdout.index("{") :])
    assert d["cause"] == "model_not_found" and d["fix_verified"] is True


def test_diagnose_inline_text_error():
    r = runner.invoke(
        app,
        [
            "diagnose",
            "-p",
            "stub",
            "--text",
            "Error code: 429 - insufficient_quota, exceeded your current quota",
        ],
    )
    assert r.exit_code == 0
    assert "insufficient_quota" in r.stdout


def test_batch_writes_report(tmp_path):
    out = tmp_path / "report.md"
    r = runner.invoke(
        app, ["batch", "tickets/batch/sample_tickets.csv", "-p", "stub", "--limit", "5", "-o", str(out)]
    )
    assert r.exit_code == 0, r.output
    assert out.exists() and out.with_suffix(".json").exists()


def test_version():
    assert runner.invoke(app, ["version"]).stdout.strip() == "0.1.0"
