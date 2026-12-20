"""Ticket model, loaders (YAML folder or CSV) and artifact extraction from free text."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_ENV = {
    "OPENAI_API_KEY": "sk-test-valid-0001",
    "MISTRAL_API_KEY": "sk-test-valid-0002",
}


@dataclass
class Artifact:
    type: str  # curl | python | error | none
    content: str = ""


@dataclass
class Expected:
    cause: str
    category: str
    fixable: bool = True
    escalate: bool = False


@dataclass
class Ticket:
    id: str
    title: str
    customer_message: str
    artifact: Artifact
    sandbox_env: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ENV))
    expected: Expected | None = None
    source: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any], source: str = "") -> Ticket:
        art = d.get("artifact") or {}
        env = dict(DEFAULT_ENV)
        env.update({k: str(v) for k, v in (d.get("sandbox_env") or {}).items()})
        exp = d.get("expected")
        return cls(
            id=str(d["id"]),
            title=d.get("title", ""),
            customer_message=(d.get("customer_message") or "").strip(),
            artifact=Artifact(art.get("type", "none"), (art.get("content") or "").strip()),
            sandbox_env=env,
            expected=Expected(**exp) if exp else None,
            source=source,
        )


def load_ticket(path: str | Path) -> Ticket:
    path = Path(path)
    return Ticket.from_dict(yaml.safe_load(path.read_text()), source=str(path))


def load_tickets(path: str | Path) -> list[Ticket]:
    """Load a folder of ``*.yaml`` tickets, a single YAML ticket, or a CSV export."""
    path = Path(path)
    if path.is_dir():
        return [load_ticket(p) for p in sorted(path.glob("*.y*ml"))]
    if path.suffix.lower() == ".csv":
        return load_csv(path)
    return [load_ticket(path)]


def load_csv(path: str | Path) -> list[Ticket]:
    """CSV columns: ``id``, ``subject``, ``body`` and optionally ``artifact``.

    When ``artifact`` is empty the artifact is extracted from the body text.
    """
    tickets = []
    with open(path, newline="") as fh:
        for i, row in enumerate(csv.DictReader(fh), start=1):
            body = row.get("body", "")
            raw_artifact = row.get("artifact") or ""
            art = extract_artifact(raw_artifact or body)
            tickets.append(
                Ticket(
                    id=row.get("id") or f"row-{i}",
                    title=row.get("subject", ""),
                    customer_message=body.strip(),
                    artifact=art,
                    source=str(path),
                )
            )
    return tickets


_FENCE = re.compile(r"```[\w-]*\n(.*?)```", re.S)
_CURL = re.compile(r"(curl\s.+?)(?:\n\s*\n|\Z)", re.S)
_PY_HINTS = ("import ", "from openai", "client.", "def ", "print(")
_ERR_HINTS = ("Error", "error", "Traceback", "HTTP 4", "HTTP 5", "429", "401", "404", "400")


def extract_artifact(text: str) -> Artifact:
    """Find the most useful artifact in a pasted ticket: curl, Python, or an error."""
    text = text.strip()
    blocks = _FENCE.findall(text) or [text]
    for block in blocks:
        b = block.strip()
        if b.startswith("curl "):
            return Artifact("curl", b)
    for block in blocks:
        if sum(h in block for h in _PY_HINTS) >= 2 and "Traceback" not in block:
            return Artifact("python", block.strip())
    m = _CURL.search(text)
    if m:
        return Artifact("curl", m.group(1).strip())
    if any(h in text for h in _ERR_HINTS):
        return Artifact("error", text)
    return Artifact("none", "")
