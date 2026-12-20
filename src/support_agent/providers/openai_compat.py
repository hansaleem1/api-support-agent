"""OpenAI and Mistral adapters (Mistral's chat API is OpenAI-compatible, tools included)."""

from __future__ import annotations

import json
import os
from typing import Any

from .base import AssistantTurn, ToolCall


class OpenAICompatProvider:
    def __init__(self, name: str, model: str, api_key: str, base_url: str | None = None, client: Any = None):
        self.name = name
        self.model = model
        if client is None:
            from openai import OpenAI

            client = OpenAI(api_key=api_key, base_url=base_url, max_retries=3, timeout=120)
        self._client = client

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> AssistantTurn:
        resp = self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            temperature=0,
        )
        msg = resp.choices[0].message
        calls = []
        for c in msg.tool_calls or []:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_raw": c.function.arguments}
            calls.append(ToolCall(c.id, c.function.name, args))
        usage = {}
        if getattr(resp, "usage", None):
            usage = {"input": resp.usage.prompt_tokens, "output": resp.usage.completion_tokens}
        return AssistantTurn(msg.content, calls, usage)


def openai_provider(model: str | None = None) -> OpenAICompatProvider:
    return OpenAICompatProvider(
        "openai",
        model or os.environ.get("OPENAI_MODEL", "gpt-4.1-mini"),
        os.environ["OPENAI_API_KEY"],
        os.environ.get("OPENAI_BASE_URL"),
    )


def mistral_provider(model: str | None = None) -> OpenAICompatProvider:
    return OpenAICompatProvider(
        "mistral",
        model or os.environ.get("MISTRAL_MODEL", "mistral-large-latest"),
        os.environ["MISTRAL_API_KEY"],
        os.environ.get("MISTRAL_BASE_URL", "https://api.mistral.ai/v1"),
    )
