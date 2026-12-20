"""Provider selection: ``SUPPORT_AGENT_PROVIDER`` = openai (default) | mistral | anthropic | stub."""

from __future__ import annotations

import os
import sys

from .base import AssistantTurn, Provider, ToolCall
from .stub import StubProvider

KEY_VARS = {"openai": "OPENAI_API_KEY", "mistral": "MISTRAL_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}


def get_provider(name: str | None = None, model: str | None = None, allow_fallback: bool = True) -> Provider:
    """Build a provider by name.

    If the chosen provider has no API key in the environment and
    ``allow_fallback`` is true, fall back to the offline stub with a notice,
    so the CLI works out of the box with no key.
    """
    name = (name or os.environ.get("SUPPORT_AGENT_PROVIDER") or "openai").lower()
    if name == "stub":
        return StubProvider()
    if name not in KEY_VARS:
        raise ValueError(f"unknown provider {name!r}; use openai, mistral, anthropic or stub")
    if not os.environ.get(KEY_VARS[name]):
        if allow_fallback:
            print(
                f"[support-agent] {KEY_VARS[name]} is not set: using the offline stub provider.",
                file=sys.stderr,
            )
            return StubProvider()
        raise RuntimeError(f"{KEY_VARS[name]} is not set")
    if name == "openai":
        from .openai_compat import openai_provider

        return openai_provider(model)
    if name == "mistral":
        from .openai_compat import mistral_provider

        return mistral_provider(model)
    from .anthropic import AnthropicProvider

    return AnthropicProvider(model)


__all__ = ["AssistantTurn", "Provider", "StubProvider", "ToolCall", "get_provider"]
