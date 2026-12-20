"""Tools the agent can call, their JSON schemas, and the executor that runs them."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

from . import knowledge
from .fixers import unified_diff
from .sandbox import replay, run_python

CAUSE_LABELS = sorted(knowledge.CAUSES) + ["unknown"]


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


TOOL_SPECS: list[dict[str, Any]] = [
    _fn(
        "replay_http",
        "Replay a curl command against the sandboxed mock of the LLM API (real API hosts are "
        "redirected to the mock; the path is kept). Returns status, x-request-id, error body.",
        {"curl": {"type": "string", "description": "The full curl command."}},
        ["curl"],
    ),
    _fn(
        "run_python",
        "Run a Python snippet in a confined subprocess (temp dir, timeout, localhost-only "
        "network). The openai SDK and httpx are installed; OPENAI_BASE_URL points at the mock.",
        {
            "code": {"type": "string"},
            "timeout_s": {"type": "number", "description": "Wall-clock limit, default 20."},
        },
        ["code"],
    ),
    _fn("list_models", "List the model IDs the (mock) API serves, as GET /v1/models would.", {}, []),
    _fn(
        "lookup_error_catalog",
        "Search the support runbook of known causes by error text or keywords.",
        {"query": {"type": "string"}},
        ["query"],
    ),
    _fn(
        "verify_fix",
        "Run the original and a fixed artifact in the sandbox and compare outcomes.",
        {
            "artifact_type": {"type": "string", "enum": ["curl", "python"]},
            "fixed_artifact": {"type": "string"},
        },
        ["artifact_type", "fixed_artifact"],
    ),
    _fn(
        "submit_diagnosis",
        "Submit the final diagnosis. Call exactly once, at the end.",
        {
            "cause": {"type": "string", "enum": CAUSE_LABELS},
            "category": {"type": "string", "enum": knowledge.CATEGORIES + ["unknown"]},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "summary": {"type": "string", "description": "One or two sentences: likely cause."},
            "evidence": {"type": "array", "items": {"type": "string"}},
            "fix": {"type": "string", "description": "What to change and why."},
            "fixed_artifact": {"type": ["string", "null"], "description": "Corrected curl or code, or null."},
            "escalate": {"type": "boolean"},
            "escalation_details": {
                "type": "array",
                "items": {"type": "string"},
                "description": "What to collect for engineering if escalated.",
            },
        },
        [
            "cause",
            "category",
            "confidence",
            "summary",
            "evidence",
            "fix",
            "fixed_artifact",
            "escalate",
            "escalation_details",
        ],
    ),
]


@dataclass
class ToolExecutor:
    """Runs tool calls for one ticket against a running mock API."""

    mock_url: str
    env: dict[str, str]
    original_type: str = "none"
    original_artifact: str = ""
    log: list[dict[str, Any]] = field(default_factory=list)

    def _reset_mock(self) -> None:
        httpx.post(self.mock_url + "/_mock/reset", timeout=5)

    def run_artifact(self, kind: str, content: str) -> dict[str, Any]:
        self._reset_mock()
        if kind == "curl":
            return replay(content, self.mock_url, self.env).summary()
        if kind == "python":
            return run_python(content, self.mock_url, self.env).summary()
        return {"ok": False, "error": f"cannot run artifact of type {kind!r}"}

    @staticmethod
    def outcome(result: dict[str, Any]) -> str:
        if result.get("ok"):
            return f"success (status {result.get('status', 0)})" if "status" in result else "success (exit 0)"
        if result.get("status"):
            body = result.get("body")
            msg = body.get("error", {}).get("message", "") if isinstance(body, dict) else ""
            return f"HTTP {result['status']}: {msg[:160]}"
        return result.get("last_error_line") or result.get("error") or "failed"

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            result = self._dispatch(name, args)
        except Exception as exc:  # tools must never crash the agent loop
            result = {"error": f"{type(exc).__name__}: {exc}"}
        self.log.append({"tool": name, "args": args, "result": result})
        return result

    def _dispatch(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "replay_http":
            return self.run_artifact("curl", args["curl"])
        if name == "run_python":
            self._reset_mock()
            return run_python(
                args["code"], self.mock_url, self.env, timeout_s=float(args.get("timeout_s") or 20)
            ).summary()
        if name == "list_models":
            r = httpx.get(
                self.mock_url + "/v1/models",
                headers={"Authorization": "Bearer sk-test-valid-models"},
                timeout=5,
            )
            return {"models": [m["id"] for m in r.json()["data"]]}
        if name == "lookup_error_catalog":
            hits = knowledge.search(args.get("query", ""))
            return {
                "matches": [
                    {
                        "cause": c.label,
                        "category": c.category,
                        "title": c.title,
                        "fix": c.fix,
                        "fixable_by_customer": c.fixable,
                        "escalate": c.escalate,
                        "escalation_details": list(c.escalation_details),
                    }
                    for c in hits
                ]
            }
        if name == "verify_fix":
            kind = args["artifact_type"]
            fixed = args["fixed_artifact"]
            before = (
                self.run_artifact(self.original_type, self.original_artifact)
                if self.original_type in ("curl", "python")
                else {"ok": False}
            )
            after = self.run_artifact(kind, fixed)
            return {
                "original_outcome": self.outcome(before),
                "fixed_outcome": self.outcome(after),
                "fixed_ok": bool(after.get("ok")),
                "fixed_result": after,
                "artifact_diff": unified_diff(self.original_artifact, fixed),
            }
        if name == "submit_diagnosis":
            return {"accepted": True}
        return {"error": f"unknown tool {name}"}


def tool_result_text(result: dict[str, Any], limit: int = 6000) -> str:
    text = json.dumps(result, default=str)
    return text if len(text) <= limit else text[:limit] + '..."[truncated]"'
