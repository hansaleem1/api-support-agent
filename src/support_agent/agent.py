"""The support agent: a tool-calling loop over a sandboxed reproduction environment."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from . import knowledge
from .providers import Provider
from .tickets import Ticket
from .tools import TOOL_SPECS, ToolExecutor, tool_result_text

SYSTEM_PROMPT = """\
You are a senior API support engineer for an LLM API platform. A developer has sent a
ticket with a failing request, code snippet or error. Work like a support engineer:

1. Reproduce first. Use replay_http for curl commands and run_python for code. The
   sandbox redirects real API hosts to a local mock that behaves like the real API and
   provides a test API key in OPENAI_API_KEY. Never ask for or print real keys.
2. Form a hypothesis and test it. Use lookup_error_catalog for known causes and
   list_models when a model name may be wrong.
3. Fix it: write the smallest corrected curl or code and prove it with verify_fix.
   Fix one cause at a time; a request can fail for more than one reason.
4. If the customer cannot fix it (platform errors, billing, revoked keys), say what they
   should do and, for platform errors, set escalate=true with the details engineering
   needs (request IDs, timestamps, model, error rate, org/project ID, never the key).
5. Finish by calling submit_diagnosis exactly once. Pick the cause label for the FIRST
   error the request hits. Cite evidence you observed, not guesses.
"""


@dataclass
class Diagnosis:
    ticket_id: str
    cause: str
    category: str
    confidence: float
    summary: str
    evidence: list[str]
    fix: str
    fixed_artifact: str | None
    escalate: bool
    escalation_details: list[str]
    reproduced: bool | None = None
    fix_verified: bool | None = None
    steps: int = 0
    tool_calls: list[str] = field(default_factory=list)
    provider: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def ticket_prompt(ticket: Ticket) -> str:
    block = {
        "id": ticket.id,
        "title": ticket.title,
        "customer_message": ticket.customer_message,
        "artifact_type": ticket.artifact.type,
        "artifact": ticket.artifact.content,
    }
    return (
        "New support ticket. The artifact (curl, code or error text) is what the customer "
        "pasted.\n\n<ticket>\n" + json.dumps(block, indent=2) + "\n</ticket>"
    )


class SupportAgent:
    def __init__(self, provider: Provider, mock_url: str, max_steps: int = 12):
        self.provider = provider
        self.mock_url = mock_url
        self.max_steps = max_steps

    def run(self, ticket: Ticket) -> Diagnosis:
        executor = ToolExecutor(
            self.mock_url, ticket.sandbox_env, ticket.artifact.type, ticket.artifact.content
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": ticket_prompt(ticket)},
        ]
        submitted: dict[str, Any] | None = None
        steps = 0
        for steps in range(1, self.max_steps + 1):  # noqa: B007 (used after the loop)
            turn = self.provider.complete(messages, TOOL_SPECS)
            if not turn.tool_calls:
                messages.append({"role": "assistant", "content": turn.content or ""})
                messages.append(
                    {"role": "user", "content": "Please continue: use the tools, then call submit_diagnosis."}
                )
                continue
            messages.append(
                {
                    "role": "assistant",
                    "content": turn.content,
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                        }
                        for c in turn.tool_calls
                    ],
                }
            )
            for call in turn.tool_calls:
                result = executor.execute(call.name, call.arguments)
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": tool_result_text(result)}
                )
                if call.name == "submit_diagnosis":
                    submitted = call.arguments
            if submitted:
                break

        return self._finalise(ticket, submitted, executor, steps)

    def _finalise(
        self, ticket: Ticket, sub: dict[str, Any] | None, ex: ToolExecutor, steps: int
    ) -> Diagnosis:
        if sub is None:
            sub = {
                "cause": "unknown",
                "category": "unknown",
                "confidence": 0.0,
                "summary": "The agent ran out of steps before reaching a diagnosis.",
                "evidence": [],
                "fix": "Escalate to a human support engineer.",
                "fixed_artifact": None,
                "escalate": True,
                "escalation_details": [],
            }
        repro = next((e["result"] for e in ex.log if e["tool"] in ("replay_http", "run_python")), None)
        fixed = sub.get("fixed_artifact") or None
        verified = None
        if fixed and ticket.artifact.type in ("curl", "python"):
            # Never trust the model's claim: re-run the fix independently.
            verified = bool(ex.run_artifact(ticket.artifact.type, fixed).get("ok"))
        cause = sub.get("cause", "unknown")
        category = sub.get("category") or (
            knowledge.CAUSES[cause].category if cause in knowledge.CAUSES else "unknown"
        )
        return Diagnosis(
            ticket_id=ticket.id,
            cause=cause,
            category=category,
            confidence=float(sub.get("confidence") or 0),
            summary=sub.get("summary", ""),
            evidence=list(sub.get("evidence") or []),
            fix=sub.get("fix", ""),
            fixed_artifact=fixed,
            escalate=bool(sub.get("escalate")),
            escalation_details=list(sub.get("escalation_details") or []),
            reproduced=(not repro.get("ok")) if repro is not None else None,
            fix_verified=verified,
            steps=steps,
            tool_calls=[e["tool"] for e in ex.log],
            provider=f"{self.provider.name}:{self.provider.model}",
        )


def render_reply(ticket: Ticket, d: Diagnosis) -> str:
    """Format a diagnosis as the reply a support engineer would send."""
    lang = {"curl": "bash", "python": "python"}.get(ticket.artifact.type, "")
    lines = [
        f"**Ticket {ticket.id}: {ticket.title}**",
        "",
        "Hi there,",
        "",
        "Thanks for the details. I reproduced the request in our sandbox, and here is what I found."
        if d.reproduced
        else "Thanks for the details. Here is what I found.",
        "",
        "**Likely cause**",
        "",
        d.summary,
        "",
        "**Evidence**",
        "",
    ]
    lines += [f"- {e}" for e in d.evidence] or ["- (none collected)"]
    lines += ["", "**Fix**", "", d.fix]
    if d.fixed_artifact:
        status = (
            "verified: this version succeeds in the sandbox"
            if d.fix_verified
            else "not verified in the sandbox"
        )
        lines += ["", f"Corrected version ({status}):", "", f"```{lang}", d.fixed_artifact, "```"]
    if d.escalate:
        lines += [
            "",
            "**Escalation**",
            "",
            "This looks like a platform-side problem, so I am escalating it to "
            "engineering. To speed that up, please send:",
            "",
        ]
        lines += [f"- {x}" for x in d.escalation_details]
    lines += [
        "",
        f"_Cause label: `{d.cause}` · category: `{d.category}` · confidence "
        f"{d.confidence:.0%} · {d.steps} agent steps ({', '.join(d.tool_calls)})_",
    ]
    return "\n".join(lines)
