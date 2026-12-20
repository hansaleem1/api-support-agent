"""The offline eval runs in CI: every ticket must reproduce and the baseline must hold."""

from support_agent.agent import SupportAgent
from support_agent.evals import evaluate, to_markdown
from support_agent.providers import StubProvider
from support_agent.tickets import load_tickets


def test_offline_eval_meets_thresholds(mock):
    tickets = load_tickets("tickets")
    assert 15 <= len(tickets) <= 30
    result = evaluate(SupportAgent(StubProvider(), mock.url), tickets)
    s = result["summary"]
    assert s["tickets_reproduced"] == 1.0, "every runnable ticket must fail in the sandbox"
    assert s["diagnosis_accuracy"] >= 0.9
    assert s["fix_success_rate"] >= 0.9
    assert s["escalation_accuracy"] == 1.0
    assert "Diagnosis accuracy" in to_markdown(result)


def test_ticket_labels_are_in_catalog():
    from support_agent import knowledge

    for t in load_tickets("tickets"):
        assert t.expected.cause in knowledge.CAUSES, t.id
        assert t.expected.category == knowledge.CAUSES[t.expected.cause].category, t.id
