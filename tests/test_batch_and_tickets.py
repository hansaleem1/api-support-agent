from support_agent.agent import SupportAgent
from support_agent.batch import run_batch, to_json, to_markdown
from support_agent.providers import StubProvider
from support_agent.tickets import extract_artifact, load_tickets


def test_extract_artifact_kinds():
    assert extract_artifact("help\n\ncurl https://x -d '{}'\n").type == "curl"
    assert extract_artifact("```python\nimport openai\nprint(client.x)\n```").type == "python"
    assert extract_artifact("Error code: 429").type == "error"
    assert extract_artifact("how do I get an invoice?").type == "none"


def test_csv_loads_all_rows():
    tickets = load_tickets("tickets/batch/sample_tickets.csv")
    assert len(tickets) >= 30
    kinds = {t.artifact.type for t in tickets}
    assert {"curl", "python", "error", "none"} <= kinds


def test_batch_report_clusters(mock):
    tickets = load_tickets("tickets/batch/sample_tickets.csv")[:8]
    clusters = run_batch(SupportAgent(StubProvider(), mock.url), tickets)
    assert sum(c.count for c in clusters) == 8
    top = clusters[0]
    assert top.cause == "rate_limit_no_backoff" and top.count == 4
    md = to_markdown(clusters, "sample")
    assert "Recurring issues report" in md and "Suggested docs fix" in md
    assert to_json(clusters)[0]["tickets"] == ["B001", "B002", "B003", "B004"]
