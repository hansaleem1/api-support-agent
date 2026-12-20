"""Deterministic diagnosis rules: map observed evidence to a cause label.

Used by the offline stub provider and as a cross-check in the eval. The rules
read what the sandbox *observed* (status, error body, stderr) first and fall
back to the pasted text, the same order a support engineer would use.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Observation:
    artifact_type: str
    artifact: str
    status: int | None = None
    error_code: str | None = None
    error_message: str = ""
    stderr: str = ""
    request: dict[str, Any] = field(default_factory=dict)
    customer_text: str = ""

    @property
    def haystack(self) -> str:
        parts = [self.error_message, self.stderr]
        if self.artifact_type == "error":
            parts.append(self.artifact)
        if self.status is None and self.artifact_type in ("error", "none"):
            parts.append(self.customer_text)
        return "\n".join(p for p in parts if p)

    @property
    def http_status(self) -> int | None:
        if self.status is not None:
            return self.status
        m = re.search(
            r"(?:Error code|HTTP(?:/[\d.]+)?|status(?: code)?|error)[: ']+(\d{3})\b", self.haystack, re.I
        )
        return int(m.group(1)) if m else None


def observation_from_result(
    artifact_type: str, artifact: str, result: dict[str, Any], customer_text: str = ""
) -> Observation:
    """Build an Observation from a replay/run tool result dict."""
    body = result.get("body")
    err = body.get("error") if isinstance(body, dict) else None
    return Observation(
        artifact_type=artifact_type,
        artifact=artifact,
        status=result.get("status"),
        error_code=(err.get("code") or err.get("type")) if err else None,
        error_message=err.get("message", "") if err else (result.get("error") or ""),
        stderr=result.get("stderr", ""),
        request=result.get("request") or {},
        customer_text=customer_text,
    )


def _has(h: str, *needles: str) -> bool:
    low = h.lower()
    return any(n.lower() in low for n in needles)


def classify(obs: Observation) -> tuple[str, float, list[str]]:
    """Return ``(cause_label, confidence, evidence)``."""
    h = obs.haystack
    status = obs.http_status
    ev: list[str] = []
    if status:
        ev.append(f"HTTP status {status}" + (f" ({obs.error_code})" if obs.error_code else ""))
    if obs.error_message:
        ev.append(f"Error message: {obs.error_message[:300]}")
    elif obs.stderr:
        last = [ln for ln in obs.stderr.strip().splitlines() if ln.strip()]
        if last:
            ev.append(f"Last line of traceback: {last[-1][:300]}")

    def done(label: str, conf: float, *extra: str) -> tuple[str, float, list[str]]:
        return label, conf, ev + [e for e in extra if e]

    if _has(h, "APIRemovedInV1", "openai.ChatCompletion", "no longer supported in openai>=1"):
        return done("sdk_version_mismatch", 0.95, "Code uses the pre-1.0 module API (openai.ChatCompletion).")
    if _has(h, "JSONDecodeError", "Expecting value") and _has(obs.artifact + h, "stream"):
        return done("stream_parsing_error", 0.85, "JSON decoding failed while reading a streamed response.")
    if _has(h, "ReadTimeout", "APITimeoutError", "timed out", "curl: (28)", "TimeoutException"):
        return done("client_timeout_too_low", 0.85, "The client gave up before the response.")
    if _has(h, "No such organization", "invalid_organization"):
        return done("invalid_organization", 0.9)
    if status == 401 or _has(h, "Incorrect API key", "didn't provide an API key"):
        unexpanded = obs.request.get("unexpanded_vars") or []
        if unexpanded or re.search(r"Incorrect API key provided: \$", h):
            literal = unexpanded[0] if unexpanded else "$..."
            return done(
                "auth_env_var_not_expanded",
                0.95,
                f"The key reached the API as the literal text {literal}; the shell did "
                "not expand it because it was in single quotes.",
            )
        bare_header = re.search(
            r"""Authorization["']?\s*[:=]\s*(?!["']?\s*(?:f["'])?Bearer)""", obs.artifact, re.I
        )
        if _has(h, "didn't provide an API key") or bare_header:
            return done(
                "auth_missing_bearer_prefix",
                0.85,
                "The Authorization header is not in the form 'Bearer <key>'.",
            )
        return done("auth_invalid_or_revoked_key", 0.8)
    if _has(h, "insufficient_quota", "exceeded your current quota"):
        return done("insufficient_quota", 0.95)
    if status == 429 or _has(h, "rate_limit_exceeded", "Rate limit reached"):
        return done("rate_limit_no_backoff", 0.85)
    if _has(h, "could not parse the JSON body"):
        if _has(h, "x-www-form-urlencoded", "Content-Type: none"):
            return done("missing_content_type", 0.9, "Body was sent as application/x-www-form-urlencoded.")
        return done("malformed_json_body", 0.9)
    if _has(h, "unsupported_parameter", "Unsupported parameter"):
        return done("unsupported_parameter", 0.9)
    if _has(h, "decimal_above_max_value", "Expected a value <=", "Invalid 'temperature'"):
        return done("invalid_parameter_value", 0.9)
    if _has(h, "context_length_exceeded", "maximum context length"):
        return done("context_length_exceeded", 0.95)
    if _has(h, "must contain the word 'json'"):
        return done("json_mode_missing_json_word", 0.95)
    if _has(h, "role 'tool' must be a response", "not found in 'tool_calls'"):
        return done("tool_message_without_tool_call", 0.9)
    if _has(h, "must not be an empty string"):
        return done("embeddings_empty_input", 0.9)
    if _has(h, "Supported values are: 'system'"):
        return done("invalid_message_role", 0.9)
    if _has(h, "model_not_found", "does not exist or you do not have access"):
        return done("model_not_found", 0.9)
    if _has(h, "Invalid URL"):
        return done("wrong_base_url", 0.9, "The request path is not a valid API route.")
    if (status and status >= 500) or _has(h, "overloaded", "server_error", "Bad gateway"):
        return done("server_overloaded", 0.75)
    return done("unknown", 0.2)
