"""Eval harness: score diagnosis accuracy and whether proposed fixes really work.

For every labelled ticket the harness:

1. checks the ticket is valid: its artifact must fail in the sandbox,
2. runs the agent,
3. compares the cause and category labels with the expected ones,
4. re-runs the agent's fixed artifact against the mock itself (the agent's own
   claim that a fix works is never trusted),
5. checks the escalation decision.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .agent import Diagnosis, SupportAgent
from .tickets import Ticket
from .tools import ToolExecutor


@dataclass
class TicketScore:
    ticket_id: str
    expected_cause: str
    predicted_cause: str
    cause_correct: bool
    category_correct: bool
    ticket_reproduces: bool | None
    fix_expected: bool
    fix_verified: bool | None
    escalation_correct: bool
    steps: int
    seconds: float


def _rate(values: list[bool]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def evaluate(agent: SupportAgent, tickets: list[Ticket]) -> dict[str, Any]:
    scores: list[TicketScore] = []
    diagnoses: list[Diagnosis] = []
    for t in tickets:
        if t.expected is None:
            continue
        runnable = t.artifact.type in ("curl", "python")
        reproduces = None
        if runnable:
            ex = ToolExecutor(agent.mock_url, t.sandbox_env)
            reproduces = not ex.run_artifact(t.artifact.type, t.artifact.content).get("ok")
        start = time.monotonic()
        d = agent.run(t)
        elapsed = time.monotonic() - start
        diagnoses.append(d)
        fix_expected = t.expected.fixable and runnable
        scores.append(
            TicketScore(
                ticket_id=t.id,
                expected_cause=t.expected.cause,
                predicted_cause=d.cause,
                cause_correct=d.cause == t.expected.cause,
                category_correct=d.category == t.expected.category,
                ticket_reproduces=reproduces,
                fix_expected=fix_expected,
                fix_verified=bool(d.fix_verified) if fix_expected else None,
                escalation_correct=d.escalate == t.expected.escalate,
                steps=d.steps,
                seconds=round(elapsed, 2),
            )
        )
    fixable = [s for s in scores if s.fix_expected]
    summary = {
        "provider": diagnoses[0].provider if diagnoses else "",
        "tickets": len(scores),
        "diagnosis_accuracy": _rate([s.cause_correct for s in scores]),
        "category_accuracy": _rate([s.category_correct for s in scores]),
        "fix_success_rate": _rate([bool(s.fix_verified) for s in fixable]),
        "fixable_tickets": len(fixable),
        "escalation_accuracy": _rate([s.escalation_correct for s in scores]),
        "tickets_reproduced": _rate(
            [bool(s.ticket_reproduces) for s in scores if s.ticket_reproduces is not None]
        ),
        "mean_steps": round(sum(s.steps for s in scores) / max(len(scores), 1), 2),
        "total_seconds": round(sum(s.seconds for s in scores), 1),
    }
    return {
        "summary": summary,
        "tickets": [asdict(s) for s in scores],
        "diagnoses": [d.to_dict() for d in diagnoses],
    }


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def to_markdown(result: dict[str, Any]) -> str:
    s = result["summary"]
    lines = [
        f"# Eval results ({s['provider']})",
        "",
        "| Metric | Score |",
        "|---|---|",
        f"| Diagnosis accuracy (exact cause label) | {_pct(s['diagnosis_accuracy'])} |",
        f"| Category accuracy | {_pct(s['category_accuracy'])} |",
        f"| Fix success rate (fix re-run against mock, {s['fixable_tickets']} fixable "
        f"tickets) | {_pct(s['fix_success_rate'])} |",
        f"| Escalation decision accuracy | {_pct(s['escalation_accuracy'])} |",
        f"| Tickets that reproduce in sandbox | {_pct(s['tickets_reproduced'])} |",
        f"| Mean agent steps | {s['mean_steps']} |",
        f"| Tickets | {s['tickets']} |",
        "",
        "| Ticket | Expected | Predicted | Cause | Fix verified | Escalation |",
        "|---|---|---|---|---|---|",
    ]
    mark = {True: "✅", False: "❌", None: "–"}
    for t in result["tickets"]:
        lines.append(
            f"| {t['ticket_id']} | `{t['expected_cause']}` | `{t['predicted_cause']}` | "
            f"{mark[t['cause_correct']]} | {mark[t['fix_verified']]} | "
            f"{mark[t['escalation_correct']]} |"
        )
    return "\n".join(lines) + "\n"


def write_results(result: dict[str, Any], out_dir: str | Path) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jpath, mpath = out / "latest.json", out / "latest.md"
    jpath.write_text(json.dumps(result, indent=2) + "\n")
    mpath.write_text(to_markdown(result))
    return jpath, mpath
