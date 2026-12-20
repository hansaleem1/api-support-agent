"""Batch mode: turn a pile of tickets into a recurring-issues report for Product."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from . import knowledge
from .agent import Diagnosis, SupportAgent
from .tickets import Ticket


@dataclass
class Cluster:
    cause: str
    category: str
    title: str
    tickets: list[tuple[Ticket, Diagnosis]] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.tickets)


def run_batch(agent: SupportAgent, tickets: list[Ticket], progress: Any = None) -> list[Cluster]:
    groups: dict[str, Cluster] = {}
    for i, t in enumerate(tickets, 1):
        d = agent.run(t)
        if progress:
            progress(i, len(tickets), t, d)
        if d.cause not in groups:
            c = knowledge.CAUSES.get(d.cause)
            groups[d.cause] = Cluster(
                d.cause, c.category if c else "unknown", c.title if c else "Needs human triage"
            )
        groups[d.cause].tickets.append((t, d))
    return sorted(groups.values(), key=lambda c: (c.cause == "unknown", -c.count, c.cause))


def _snippet(text: str, n: int = 110) -> str:
    one = " ".join(text.split())
    return one if len(one) <= n else one[: n - 1] + "…"


def to_markdown(clusters: list[Cluster], source: str = "") -> str:
    total = sum(c.count for c in clusters) or 1
    by_category: dict[str, int] = defaultdict(int)
    for c in clusters:
        by_category[c.category] += c.count
    known = [c for c in clusters if c.cause != "unknown"]
    lines = [
        "# Recurring issues report",
        "",
        f"Source: `{source}` · {total} tickets · {len(known)} distinct causes",
        "",
        "## Summary",
        "",
        "| # | Cause | Category | Tickets | Share | Fix verified | Escalated |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, c in enumerate(clusters, 1):
        verified = sum(1 for _, d in c.tickets if d.fix_verified)
        runnable = sum(1 for t, _ in c.tickets if t.artifact.type in ("curl", "python"))
        esc = sum(1 for _, d in c.tickets if d.escalate)
        lines.append(
            f"| {i} | {c.title} | {c.category} | {c.count} | "
            f"{c.count / total:.0%} | {verified}/{runnable} | {esc} |"
        )
    lines += ["", "## By category", "", "| Category | Tickets |", "|---|---|"]
    for cat, n in sorted(by_category.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {cat} | {n} |")
    lines += ["", "## Clusters", ""]
    for c in clusters:
        cause = knowledge.CAUSES.get(c.cause)
        lines += [
            f"### {c.title} — {c.count} ticket{'s' if c.count != 1 else ''}",
            "",
            f"Label `{c.cause}` · category `{c.category}`",
            "",
            "Examples:",
            "",
        ]
        for t, _ in c.tickets[:3]:
            lines.append(f"- **{t.id}** {t.title}: “{_snippet(t.customer_message)}”")
        if cause:
            lines += [
                "",
                f"- **Suggested docs fix:** {cause.docs_fix}",
                f"- **Suggested product fix:** {cause.product_fix}",
            ]
        else:
            lines += [
                "",
                "- These tickets lack a reproducible artifact or match no known "
                "cause. Ask for the request, error body and x-request-id, then re-run.",
            ]
        lines.append("")
    return "\n".join(lines)


def to_json(clusters: list[Cluster]) -> list[dict[str, Any]]:
    out = []
    for c in clusters:
        cause = knowledge.CAUSES.get(c.cause)
        out.append(
            {
                "cause": c.cause,
                "category": c.category,
                "title": c.title,
                "count": c.count,
                "tickets": [t.id for t, _ in c.tickets],
                "fix_verified": sum(1 for _, d in c.tickets if d.fix_verified),
                "escalated": sum(1 for _, d in c.tickets if d.escalate),
                "docs_fix": cause.docs_fix if cause else None,
                "product_fix": cause.product_fix if cause else None,
            }
        )
    return out
