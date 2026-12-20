import pytest

from support_agent.agent import SupportAgent, render_reply
from support_agent.providers import AssistantTurn, StubProvider, ToolCall
from support_agent.tickets import Artifact, Ticket, load_ticket


def test_stub_agent_reproduces_fixes_and_verifies(mock):
    t = load_ticket("tickets/T001-curl-401-single-quotes.yaml")
    d = SupportAgent(StubProvider(), mock.url).run(t)
    assert d.cause == "auth_env_var_not_expanded"
    assert d.reproduced is True and d.fix_verified is True
    assert d.tool_calls[0] == "replay_http" and d.tool_calls[-1] == "submit_diagnosis"
    reply = render_reply(t, d)
    assert "verified" in reply and '"Authorization: Bearer $OPENAI_API_KEY"' in reply


def test_stub_fixes_two_bugs_in_sequence(mock):
    t = load_ticket("tickets/T025-two-bugs.yaml")
    d = SupportAgent(StubProvider(), mock.url).run(t)
    assert d.cause == "model_not_found"
    assert d.tool_calls.count("verify_fix") == 2
    assert 'model="o3-mini"' in d.fixed_artifact
    assert "max_completion_tokens" in d.fixed_artifact
    assert d.fix_verified


def test_platform_error_is_escalated_with_details(mock):
    t = load_ticket("tickets/T023-overloaded.yaml")
    d = SupportAgent(StubProvider(), mock.url).run(t)
    assert d.escalate and d.fixed_artifact is None
    assert any("request-id" in x for x in d.escalation_details)
    assert "Escalation" in render_reply(t, d)


class LyingProvider:
    """Claims a fix that does not work: the harness must catch it."""

    name, model = "fake", "liar"

    def complete(self, messages, tools):
        return AssistantTurn(
            None,
            [
                ToolCall(
                    "c1",
                    "submit_diagnosis",
                    {
                        "cause": "model_not_found",
                        "category": "models",
                        "confidence": 0.99,
                        "summary": "s",
                        "evidence": [],
                        "fix": "f",
                        "fixed_artifact": "raise SystemExit(1)",
                        "escalate": False,
                        "escalation_details": [],
                    },
                )
            ],
        )


def test_harness_reverifies_fix_instead_of_trusting_model(mock):
    t = Ticket("X", "x", "x", Artifact("python", "raise SystemExit(2)"))
    d = SupportAgent(LyingProvider(), mock.url).run(t)
    assert d.fix_verified is False


class ChattyProvider:
    name, model = "fake", "chatty"

    def complete(self, messages, tools):
        return AssistantTurn("I think it's fine.", [])


def test_agent_stops_after_max_steps(mock):
    t = Ticket("X", "x", "x", Artifact("error", "boom"))
    d = SupportAgent(ChattyProvider(), mock.url, max_steps=3).run(t)
    assert d.cause == "unknown" and d.escalate and d.steps == 3


class BrokenToolProvider:
    name, model = "fake", "badtool"

    def __init__(self):
        self.n = 0

    def complete(self, messages, tools):
        self.n += 1
        if self.n == 1:
            return AssistantTurn(None, [ToolCall("c1", "no_such_tool", {})])
        assert '"error"' in messages[-1]["content"]
        return AssistantTurn(
            None,
            [
                ToolCall(
                    "c2",
                    "submit_diagnosis",
                    {
                        "cause": "unknown",
                        "category": "unknown",
                        "confidence": 0.1,
                        "summary": "",
                        "evidence": [],
                        "fix": "",
                        "fixed_artifact": None,
                        "escalate": False,
                        "escalation_details": [],
                    },
                )
            ],
        )


def test_unknown_tool_returns_error_to_model(mock):
    t = Ticket("X", "x", "x", Artifact("none"))
    d = SupportAgent(BrokenToolProvider(), mock.url).run(t)
    assert d.cause == "unknown" and d.steps == 2


@pytest.mark.parametrize("path", ["tickets/T024-error-only-revoked.yaml"])
def test_error_only_ticket_has_no_repro(mock, path):
    d = SupportAgent(StubProvider(), mock.url).run(load_ticket(path))
    assert d.reproduced is None and d.cause == "auth_invalid_or_revoked_key"
