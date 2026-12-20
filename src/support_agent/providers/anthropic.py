"""Anthropic Messages API adapter (plain httpx, no extra SDK dependency)."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from .base import AssistantTurn, ToolCall

API_URL = "https://api.anthropic.com/v1/messages"


def to_anthropic(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    """Translate OpenAI-format messages and tools into a Messages API payload."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    out: list[dict[str, Any]] = []

    def push(role: str, block: dict[str, Any]) -> None:
        if out and out[-1]["role"] == role:
            out[-1]["content"].append(block)
        else:
            out.append({"role": role, "content": [block]})

    for m in messages:
        if m["role"] == "system":
            continue
        if m["role"] == "user":
            push("user", {"type": "text", "text": m["content"]})
        elif m["role"] == "assistant":
            if m.get("content"):
                push("assistant", {"type": "text", "text": m["content"]})
            for c in m.get("tool_calls") or []:
                push(
                    "assistant",
                    {
                        "type": "tool_use",
                        "id": c["id"],
                        "name": c["function"]["name"],
                        "input": json.loads(c["function"]["arguments"] or "{}"),
                    },
                )
        elif m["role"] == "tool":
            push("user", {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]})
    anthropic_tools = [
        {
            "name": t["function"]["name"],
            "description": t["function"]["description"],
            "input_schema": t["function"]["parameters"],
        }
        for t in tools
    ]
    return {"system": system, "messages": out, "tools": anthropic_tools}


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self, model: str | None = None, api_key: str | None = None, client: httpx.Client | None = None
    ):
        self.model = model or os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
        self._key = api_key or os.environ["ANTHROPIC_API_KEY"]
        self._client = client or httpx.Client(timeout=120)

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> AssistantTurn:
        payload = {"model": self.model, "max_tokens": 4096, **to_anthropic(messages, tools)}
        resp = self._client.post(
            API_URL, json=payload, headers={"x-api-key": self._key, "anthropic-version": "2023-06-01"}
        )
        resp.raise_for_status()
        data = resp.json()
        text = "".join(b["text"] for b in data["content"] if b["type"] == "text") or None
        calls = [ToolCall(b["id"], b["name"], b["input"]) for b in data["content"] if b["type"] == "tool_use"]
        usage = data.get("usage", {})
        return AssistantTurn(
            text, calls, {"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0)}
        )
