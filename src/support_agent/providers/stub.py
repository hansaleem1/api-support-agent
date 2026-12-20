"""Deterministic offline provider: a scripted support engineer.

It drives the *same* tool loop as a real model (reproduce -> look up the
runbook -> propose a fix -> verify it -> submit) but picks each step with the
rules in :mod:`support_agent.rules` and the fixers in
:mod:`support_agent.fixers`. It is a pure function of the conversation so far,
which makes runs reproducible and lets CI exercise the whole agent without a key.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .. import knowledge
from ..fixers import propose_fix
from ..rules import Observation, classify, observation_from_result
from .base import AssistantTurn, ToolCall

MAX_FIX_ROUNDS = 3


def parse_ticket_block(messages: list[dict[str, Any]]) -> dict[str, Any]:
    for m in messages:
        if m["role"] == "user":
            match = re.search(r"<ticket>\s*(\{.*\})\s*</ticket>", m["content"], re.S)
            if match:
                return json.loads(match.group(1))
    raise ValueError("stub provider: no <ticket> block in the conversation")


def tool_history(messages: list[dict[str, Any]]) -> list[tuple[str, dict, dict]]:
    results = {m["tool_call_id"]: m["content"] for m in messages if m["role"] == "tool"}
    history = []
    for m in messages:
        for c in m.get("tool_calls") or []:
            if c["id"] in results:
                history.append(
                    (
                        c["function"]["name"],
                        json.loads(c["function"]["arguments"]),
                        json.loads(results[c["id"]]),
                    )
                )
    return history


class StubProvider:
    name = "stub"
    model = "rules-v1"

    def __init__(self) -> None:
        self._n = 0

    def _call(self, name: str, **args: Any) -> AssistantTurn:
        self._n += 1
        return AssistantTurn(None, [ToolCall(f"call_stub_{self._n:03d}", name, args)])

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> AssistantTurn:
        ticket = parse_ticket_block(messages)
        kind, artifact = ticket["artifact_type"], ticket["artifact"]
        customer = ticket.get("customer_message", "")
        hist = tool_history(messages)
        names = [h[0] for h in hist]
        runnable = kind in ("curl", "python")

        # 1. reproduce
        if runnable and not any(n in ("replay_http", "run_python") for n in names):
            if kind == "curl":
                return self._call("replay_http", curl=artifact)
            return self._call("run_python", code=artifact)

        if runnable:
            repro = next(r for n, _, r in hist if n in ("replay_http", "run_python"))
            obs = observation_from_result(kind, artifact, repro, customer)
        else:
            repro = None
            obs = Observation(kind, artifact, customer_text=customer)
        label, confidence, evidence = classify(obs)

        # 2. consult the runbook with the observed error
        if "lookup_error_catalog" not in names:
            query = obs.haystack[:500] or customer[:500]
            return self._call("lookup_error_catalog", query=query)

        if repro is not None and repro.get("ok"):
            return self._submit(
                ticket,
                "unknown",
                0.2,
                ["The request succeeded in the sandbox: could not reproduce."],
                None,
                None,
                hist,
            )

        # 3. evidence for model errors: what models exist?
        if label == "model_not_found" and "list_models" not in names:
            return self._call("list_models")

        # 4. propose and verify fixes, one cause at a time
        verifies = [(a, r) for n, a, r in hist if n == "verify_fix"]
        if runnable:
            if not verifies:
                fixed = propose_fix(label, kind, artifact)
                if fixed:
                    return self._call("verify_fix", artifact_type=kind, fixed_artifact=fixed)
            else:
                last_args, last = verifies[-1]
                if not last.get("fixed_ok") and len(verifies) < MAX_FIX_ROUNDS:
                    next_obs = observation_from_result(
                        kind, last_args["fixed_artifact"], last["fixed_result"], customer
                    )
                    next_label, _, _ = classify(next_obs)
                    fixed = propose_fix(next_label, kind, last_args["fixed_artifact"])
                    if fixed and fixed != last_args["fixed_artifact"]:
                        return self._call("verify_fix", artifact_type=kind, fixed_artifact=fixed)

        fixed_artifact = None
        verified = None
        if verifies:
            last_args, last = verifies[-1]
            fixed_artifact = last_args["fixed_artifact"]
            verified = bool(last.get("fixed_ok"))
            evidence = evidence + [
                f"Sandbox before fix: {last.get('original_outcome')}",
                f"Sandbox after fix: {last.get('fixed_outcome')}",
            ]
        return self._submit(ticket, label, confidence, evidence, fixed_artifact, verified, hist)

    def _submit(
        self,
        ticket: dict,
        label: str,
        confidence: float,
        evidence: list[str],
        fixed_artifact: str | None,
        verified: bool | None,
        hist: list,
    ) -> AssistantTurn:
        cause = knowledge.CAUSES.get(label)
        rid = next(
            (r.get("request_id") for n, _, r in hist if n == "replay_http" and r.get("request_id")), None
        )
        if rid:
            evidence = evidence + [f"Mock x-request-id: {rid}"]
        if cause is None:
            summary = "I could not match this to a known cause from the information given."
            fix = (
                "Please share the full request (curl or code with the key removed), the "
                "exact error body and the x-request-id header."
            )
            escalate, details, category = False, [], "unknown"
        else:
            summary = f"{cause.title}."
            fix = cause.fix
            if fixed_artifact and verified is False:
                fix += " (A candidate fix is below, but it did not pass in the sandbox.)"
                confidence = min(confidence, 0.5)
            escalate, details, category = cause.escalate, list(cause.escalation_details), cause.category
        return self._call(
            "submit_diagnosis",
            cause=label,
            category=category,
            confidence=round(confidence, 2),
            summary=summary,
            evidence=evidence,
            fix=fix,
            fixed_artifact=fixed_artifact if verified else None,
            escalate=escalate,
            escalation_details=details,
        )
