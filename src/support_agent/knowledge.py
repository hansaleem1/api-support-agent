"""Catalog of known integration failure causes.

Each entry is what a support engineer keeps in their head (or their runbook):
what the error looks like, what usually causes it, how to fix it, what to
escalate with, and what Product or Docs could change so the ticket never gets
filed. The agent's ``lookup_error_catalog`` tool searches this catalog, and the
batch report uses it for docs and product suggestions.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Cause:
    label: str
    category: str
    title: str
    signals: tuple[str, ...]
    fix: str
    fixable: bool = True
    escalate: bool = False
    escalation_details: tuple[str, ...] = ()
    docs_fix: str = ""
    product_fix: str = ""
    keywords: tuple[str, ...] = field(default=())


CAUSES: dict[str, Cause] = {
    c.label: c
    for c in [
        Cause(
            "auth_env_var_not_expanded",
            "authentication",
            "API key env var sent literally (single-quoted in the shell)",
            ("401", "Incorrect API key provided: $OPENAI", "single quotes around $VAR"),
            "Use double quotes around the Authorization header so the shell expands "
            "$OPENAI_API_KEY, or export the variable first and check with `echo`.",
            docs_fix="Show the curl quickstart with double quotes and a callout that "
            "single quotes stop $VAR expansion.",
            product_fix="Detect keys that start with '$' and return a specific hint in the 401 message.",
            keywords=("401", "unauthorized", "api key", "quote", "env", "$openai_api_key"),
        ),
        Cause(
            "auth_missing_bearer_prefix",
            "authentication",
            "Authorization header without the 'Bearer ' scheme",
            ("401", "You didn't provide an API key", "Authorization: sk-"),
            "Send `Authorization: Bearer <key>`; the scheme word is required.",
            docs_fix="Put a raw HTTP example (not only SDK code) in the auth docs.",
            product_fix="When the header holds a bare 'sk-' value, say 'missing Bearer "
            "prefix' instead of 'you didn't provide an API key'.",
            keywords=("401", "bearer", "authorization header", "didn't provide"),
        ),
        Cause(
            "auth_invalid_or_revoked_key",
            "authentication",
            "Key is wrong, revoked or from another project",
            ("401", "invalid_api_key", "revoked or deleted"),
            "Create a new key in the dashboard, check it belongs to the right project, "
            "and reload it in the app's secret store.",
            fixable=False,
            docs_fix="Explain key scoping (project keys vs user keys) next to the 401 error reference.",
            product_fix="Return which project or state (revoked, expired) the key is in "
            "when it is safe to do so.",
            keywords=("401", "revoked", "incorrect api key", "invalid_api_key", "rotated"),
        ),
        Cause(
            "rate_limit_no_backoff",
            "rate_limits",
            "Rate limit hit and the client does not retry with backoff",
            ("429", "rate_limit_exceeded", "Rate limit reached", "retry-after"),
            "Retry 429s with exponential backoff and jitter, honour `retry-after`, and "
            "keep SDK retries on (`max_retries`). For curl use `--retry 5`.",
            docs_fix="Link the backoff cookbook from the 429 error page and show the SDK's "
            "built-in retry setting.",
            product_fix="Default SDK retries can be silently turned off; warn when "
            "max_retries=0 is combined with high request rates.",
            keywords=("429", "rate limit", "too many requests", "rpm", "tpm", "backoff"),
        ),
        Cause(
            "insufficient_quota",
            "billing",
            "Account or project out of quota / credits",
            ("429", "insufficient_quota", "exceeded your current quota"),
            "This is billing, not rate limiting: add credits or raise the project's "
            "budget, then wait a few minutes. Retrying will not help.",
            fixable=False,
            escalate=False,
            docs_fix="Split the 429 docs into 'rate limited' and 'out of quota' with a decision table.",
            product_fix="Use a status code other than 429 (e.g. 402) for quota, so "
            "retry logic does not hammer it.",
            keywords=("quota", "billing", "credits", "insufficient_quota", "plan"),
        ),
        Cause(
            "malformed_json_body",
            "request_format",
            "Request body is not valid JSON",
            ("400", "could not parse the JSON body", "Parser error"),
            "Send strict JSON: double-quoted keys and strings, no trailing commas. Build "
            "the body with a JSON library rather than string formatting.",
            docs_fix="Add a 'common JSON mistakes' box to the API reference.",
            product_fix="Include the parser position (line/column) in the 400 message.",
            keywords=("400", "json", "parse", "trailing comma", "invalid json"),
        ),
        Cause(
            "missing_content_type",
            "request_format",
            "JSON body sent without Content-Type: application/json",
            ("400", "could not parse the JSON body", "x-www-form-urlencoded"),
            'Add `-H "Content-Type: application/json"` (curl -d defaults to form '
            "encoding) or use `curl --json`.",
            docs_fix="Use `curl --json` in examples, which sets the header itself.",
            product_fix="Accept JSON bodies sent with a form content type, or say "
            "'wrong Content-Type' in the error.",
            keywords=("400", "content-type", "form", "urlencoded", "header"),
        ),
        Cause(
            "model_not_found",
            "models",
            "Model name misspelt, retired or not available to this project",
            ("404", "model_not_found", "does not exist or you do not have access"),
            "Use an exact model ID from GET /v1/models; check spelling and whether the project has access.",
            docs_fix="Show model IDs in a copyable table with aliases and retirement dates.",
            product_fix="Suggest the closest valid model ID in the 404 message.",
            keywords=("404", "model", "does not exist", "model_not_found", "access"),
        ),
        Cause(
            "unsupported_parameter",
            "parameters",
            "Parameter not supported by this model (e.g. max_tokens on reasoning models)",
            ("400", "unsupported_parameter", "Use 'max_completion_tokens'"),
            "Use `max_completion_tokens` with reasoning models; drop parameters the model does not support.",
            docs_fix="Per-model parameter support matrix.",
            product_fix="Accept max_tokens as an alias on reasoning models.",
            keywords=("400", "unsupported", "max_tokens", "max_completion_tokens", "o3"),
        ),
        Cause(
            "invalid_parameter_value",
            "parameters",
            "Parameter value outside the allowed range",
            ("400", "decimal_above_max_value", "Expected a value <="),
            "Keep values in range (temperature 0–2, top_p 0–1).",
            docs_fix="State ranges next to every numeric parameter.",
            product_fix="Clamp out-of-range sampling values with a warning header.",
            keywords=("400", "temperature", "range", "maximum value", "invalid value"),
        ),
        Cause(
            "context_length_exceeded",
            "limits",
            "Prompt plus requested output is larger than the context window",
            ("400", "context_length_exceeded", "maximum context length"),
            "Count tokens before sending; truncate, chunk and summarise, or use a model "
            "with a larger context window. Lower max_tokens if output is the problem.",
            docs_fix="Token counting guide with a worked chunking example.",
            product_fix="Optional server-side truncation strategy ('auto').",
            keywords=("context", "tokens", "too long", "maximum context length"),
        ),
        Cause(
            "client_timeout_too_low",
            "timeouts",
            "Client timeout shorter than generation time",
            ("ReadTimeout", "APITimeoutError", "timed out", "curl: (28)"),
            "Raise the client timeout for long outputs (60s+), or stream the response so "
            "tokens arrive before the timeout.",
            docs_fix="Document expected latency per output size and recommend streaming.",
            product_fix="Send keep-alive bytes or headers early on long non-streaming requests.",
            keywords=("timeout", "timed out", "hang", "slow", "readtimeout"),
        ),
        Cause(
            "stream_parsing_error",
            "streaming",
            "Client parses SSE lines as JSON without the 'data: ' prefix or [DONE]",
            ("JSONDecodeError", "stream", "data: [DONE]"),
            "Strip the `data: ` prefix, skip blank lines and stop at `data: [DONE]`, or "
            "let the SDK iterate the stream for you.",
            docs_fix="Raw SSE example with prefix handling and the [DONE] sentinel.",
            product_fix="Ship a tiny SSE helper for users who cannot use the SDK.",
            keywords=("stream", "sse", "jsondecodeerror", "[done]", "chunk"),
        ),
        Cause(
            "wrong_base_url",
            "configuration",
            "Base URL missing or duplicating /v1, or pointing at the wrong host",
            ("404", "Invalid URL", "/v1/v1"),
            "Base URL must be `https://api.openai.com/v1` (SDKs append the endpoint path).",
            docs_fix="One canonical base URL line in every SDK quickstart, and the same "
            "for OpenAI-compatible providers.",
            product_fix="Redirect or explain requests that miss /v1.",
            keywords=("404", "invalid url", "base_url", "endpoint", "/v1"),
        ),
        Cause(
            "sdk_version_mismatch",
            "sdk",
            "Pre-1.0 SDK code (openai.ChatCompletion) running on SDK >= 1.0",
            ("APIRemovedInV1", "openai.ChatCompletion", "no longer supported"),
            "Migrate to the client interface: `client = OpenAI()` then "
            "`client.chat.completions.create(...)`, and read attributes "
            "(`resp.choices[0].message.content`). Or pin `openai<1` short-term.",
            docs_fix="Keep the migration guide linked from old tutorials that still rank in search.",
            product_fix="`openai migrate` already exists; surface it in the exception.",
            keywords=("chatcompletion", "apiremovedinv1", "sdk", "upgrade", "version"),
        ),
        Cause(
            "json_mode_missing_json_word",
            "parameters",
            "JSON mode used without asking for JSON in the messages",
            ("400", "must contain the word 'json'"),
            "Tell the model to answer in JSON in a system or user message when using "
            '`response_format={"type": "json_object"}`; or use structured outputs.',
            docs_fix="Call out the 'json' word requirement at the top of the JSON mode docs.",
            product_fix="Inject the instruction automatically instead of returning 400.",
            keywords=("json mode", "response_format", "json_object", "word 'json'"),
        ),
        Cause(
            "tool_message_without_tool_call",
            "tool_calling",
            "Tool result sent without the assistant message that requested it",
            ("400", "role 'tool' must be a response", "tool_call_id"),
            "Append the assistant message that holds `tool_calls` to the history before "
            "the `role: tool` results, and echo each `tool_call_id`.",
            docs_fix="Function-calling guide: show the full message list after one round.",
            product_fix="Name the missing tool_call_id and the expected message order.",
            keywords=("tool", "function calling", "tool_calls", "tool_call_id"),
        ),
        Cause(
            "embeddings_empty_input",
            "request_format",
            "Empty string in an embeddings batch",
            ("400", "input", "must not be an empty string"),
            "Filter out empty or whitespace-only strings before calling embeddings, and "
            "keep track of indexes.",
            docs_fix="Mention empty-string rejection in the embeddings reference.",
            product_fix="Return a zero vector or skip empty items with a warning.",
            keywords=("embedding", "empty", "input", "batch"),
        ),
        Cause(
            "invalid_message_role",
            "request_format",
            "Unknown message role (e.g. 'bot', 'human')",
            ("400", "Supported values are: 'system', 'assistant'"),
            "Use one of system, developer, user, assistant or tool; map roles from other "
            "frameworks before sending.",
            docs_fix="Role mapping table for people porting from other chat APIs.",
            product_fix="Accept common aliases ('bot', 'human') with a deprecation header.",
            keywords=("role", "bot", "human", "invalid value"),
        ),
        Cause(
            "server_overloaded",
            "platform",
            "Provider-side 5xx / overload",
            ("503", "500", "server_overloaded", "overloaded"),
            "Retry with backoff; if errors continue past a few minutes, escalate with "
            "request IDs and timestamps.",
            fixable=False,
            escalate=True,
            escalation_details=(
                "x-request-id values of failing calls",
                "UTC timestamps and time window",
                "model and endpoint",
                "error rate (failed / total) and whether retries succeed",
                "organization / project ID (not the key)",
                "region or network path if known",
            ),
            docs_fix="Status page link and retry guidance on the 5xx error page.",
            product_fix="Return a retry-after header on 503.",
            keywords=("500", "503", "overloaded", "server error", "outage", "5xx"),
        ),
        Cause(
            "invalid_organization",
            "authentication",
            "OpenAI-Organization header names an org the key does not belong to",
            ("401", "No such organization", "invalid_organization"),
            "Remove the organization header or set it to an org the key belongs to.",
            docs_fix="Explain when the org header is needed (and when it is not).",
            product_fix="Say 'key not a member of org X' instead of 'no such organization'.",
            keywords=("organization", "org", "401", "openai-organization"),
        ),
    ]
}

CATEGORIES = sorted({c.category for c in CAUSES.values()})


def search(query: str, limit: int = 3) -> list[Cause]:
    """Rank catalog entries by keyword and signal overlap with ``query``."""
    q = query.lower()
    scored: list[tuple[int, str, Cause]] = []
    for cause in CAUSES.values():
        score = sum(3 for s in cause.signals if s.lower() in q)
        score += sum(1 for k in cause.keywords if k in q)
        if score:
            scored.append((score, cause.label, cause))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [c for _, _, c in scored[:limit]]
