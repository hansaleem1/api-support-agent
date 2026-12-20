"""A local mock of an OpenAI-compatible LLM API that fails the way real APIs fail.

The mock is deterministic: the failure you get depends only on the request
(the API key, the path, the JSON body, the headers) and a per-key request
counter that can be reset with ``POST /_mock/reset``. It never calls out to
the internet.

Test API keys (anything else gets a 401):

========================  ==================================================
``sk-test-valid...``      normal behaviour
``sk-test-burst...``      429 ``rate_limit_exceeded`` on 2 of every 3 calls
``sk-test-noquota...``    429 ``insufficient_quota`` on every call
``sk-test-overloaded...`` 503 ``server is overloaded`` on every call
========================  ==================================================
"""

from __future__ import annotations

import asyncio
import itertools
import json
import time
import uuid
from collections import defaultdict
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

# Model name -> context window (tokens). Values mirror public docs closely enough
# for realistic "context length exceeded" behaviour.
CHAT_MODELS: dict[str, int] = {
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
    "gpt-4.1": 1_047_576,
    "gpt-4.1-mini": 1_047_576,
    "o3-mini": 200_000,
    "o4-mini": 200_000,
    "mistral-large-latest": 128_000,
    "mistral-small-latest": 32_000,
    "ministral-8b-latest": 128_000,
}
REASONING_MODELS = {"o3-mini", "o4-mini"}
EMBEDDING_MODELS = {"text-embedding-3-small", "text-embedding-3-large", "mistral-embed"}
VALID_ROLES = {"system", "developer", "user", "assistant", "tool"}

_counters: dict[str, int] = defaultdict(int)
_ids = itertools.count(1)

app = FastAPI(title="Mock LLM API", version="1.0", docs_url=None, redoc_url=None)


class APIError(Exception):
    def __init__(
        self,
        status: int,
        message: str,
        type_: str = "invalid_request_error",
        code: str | None = None,
        param: str | None = None,
        headers: dict[str, str] | None = None,
    ):
        self.status, self.message, self.type, self.code, self.param = (
            status,
            message,
            type_,
            code,
            param,
        )
        self.headers = headers or {}


def _request_id() -> str:
    return f"req_mock_{next(_ids):06d}"


@app.exception_handler(APIError)
async def _api_error(_: Request, exc: APIError) -> JSONResponse:
    body = {
        "error": {
            "message": exc.message,
            "type": exc.type,
            "param": exc.param,
            "code": exc.code,
        }
    }
    return JSONResponse(body, status_code=exc.status, headers={"x-request-id": _request_id(), **exc.headers})


# --------------------------------------------------------------------------- auth


def _authenticate(request: Request) -> str:
    auth = request.headers.get("authorization")
    if not auth:
        raise APIError(
            401,
            "You didn't provide an API key. You need to provide your API key in an "
            "Authorization header using Bearer auth (i.e. Authorization: Bearer YOUR_KEY).",
            code=None,
        )
    if not auth.lower().startswith("bearer "):
        raise APIError(
            401,
            "You didn't provide an API key. You need to provide your API key in an "
            "Authorization header using Bearer auth (i.e. Authorization: Bearer YOUR_KEY).",
        )
    key = auth[7:].strip()
    if not key.startswith("sk-test-"):
        masked = key[:8] + "*" * 8 + key[-4:] if len(key) > 12 else key[:3] + "****"
        raise APIError(
            401,
            f"Incorrect API key provided: {masked}. You can find your API key at "
            "https://platform.openai.com/account/api-keys.",
            code="invalid_api_key",
        )
    org = request.headers.get("openai-organization")
    if org is not None and not org.startswith("org-test"):
        raise APIError(
            401,
            f"No such organization: {org}.",
            code="invalid_organization",
        )
    return key


def _apply_key_policy(key: str) -> None:
    _counters[key] += 1
    n = _counters[key]
    if key.startswith("sk-test-noquota"):
        raise APIError(
            429,
            "You exceeded your current quota, please check your plan and billing details.",
            type_="insufficient_quota",
            code="insufficient_quota",
        )
    if key.startswith("sk-test-overloaded"):
        raise APIError(
            503,
            "The server is overloaded or not ready yet.",
            type_="server_error",
            code="server_overloaded",
        )
    if key.startswith("sk-test-burst") and n % 3 != 0:
        raise APIError(
            429,
            "Rate limit reached for gpt-4o-mini in organization org-test on requests per "
            "min (RPM): Limit 3, Used 3, Requested 1. Please try again in 20ms.",
            type_="requests",
            code="rate_limit_exceeded",
            headers={"retry-after-ms": "20", "retry-after": "1"},
        )
    if not key.startswith(("sk-test-valid", "sk-test-burst")):
        raise APIError(
            401,
            "Incorrect API key provided: sk-test-****. The key has been revoked or deleted.",
            code="invalid_api_key",
        )


async def _json_body(request: Request) -> dict[str, Any]:
    raw = await request.body()
    ctype = request.headers.get("content-type", "")
    hint = (
        "We could not parse the JSON body of your request. (HINT: This likely means you "
        "aren't using your HTTP library correctly. The API expects a JSON payload, but "
        "what was sent was not valid JSON."
    )
    if "application/json" not in ctype.lower():
        raise APIError(
            400,
            hint + f" Received Content-Type: {ctype or 'none'}; expected application/json.)",
        )
    try:
        body = json.loads(raw or b"")
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise APIError(400, hint + f" Parser error: {exc}.)") from None
    if not isinstance(body, dict):
        raise APIError(400, "The request body must be a JSON object.")
    return body


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


# --------------------------------------------------------------------------- routes


@app.post("/_mock/reset")
async def reset() -> dict[str, str]:
    _counters.clear()
    return {"status": "reset"}


@app.get("/_mock/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/models")
async def list_models(request: Request) -> JSONResponse:
    _authenticate(request)
    data = [
        {"id": m, "object": "model", "owned_by": "mock"}
        for m in sorted(CHAT_MODELS) + sorted(EMBEDDING_MODELS)
    ]
    return JSONResponse({"object": "list", "data": data}, headers={"x-request-id": _request_id()})


def _validate_model(body: dict[str, Any], kinds: set[str]) -> str:
    model = body.get("model")
    if not model:
        raise APIError(400, "you must provide a model parameter", param="model")
    if model not in CHAT_MODELS and model not in EMBEDDING_MODELS:
        raise APIError(
            404,
            f"The model `{model}` does not exist or you do not have access to it.",
            code="model_not_found",
            param="model",
        )
    if model not in kinds:
        raise APIError(
            400,
            f"The model `{model}` is not supported on this endpoint.",
            code="model_not_supported",
            param="model",
        )
    return model


def _validate_messages(body: dict[str, Any]) -> list[dict[str, Any]]:
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise APIError(400, "'messages' must be a non-empty array.", param="messages")
    for i, msg in enumerate(messages):
        if not isinstance(msg, dict) or "role" not in msg:
            raise APIError(
                400,
                f"Invalid value for 'messages[{i}]': expected an object with a role.",
                param=f"messages[{i}]",
            )
        role = msg["role"]
        if role not in VALID_ROLES:
            raise APIError(
                400,
                f"Invalid value: '{role}'. Supported values are: 'system', 'assistant', "
                "'user', 'tool', and 'developer'.",
                code="invalid_value",
                param=f"messages[{i}].role",
            )
        if role == "tool":
            prev = messages[i - 1] if i > 0 else {}
            # walk back over consecutive tool messages to the assistant turn
            j = i - 1
            while j >= 0 and messages[j].get("role") == "tool":
                j -= 1
            prev = messages[j] if j >= 0 else {}
            call_ids = {c.get("id") for c in (prev.get("tool_calls") or [])}
            if prev.get("role") != "assistant" or not call_ids:
                raise APIError(
                    400,
                    "Invalid parameter: messages with role 'tool' must be a response to a "
                    "preceeding message with 'tool_calls'.",
                    param=f"messages.[{i}].role",
                )
            if msg.get("tool_call_id") not in call_ids:
                raise APIError(
                    400,
                    f"Invalid parameter: 'tool_call_id' of '{msg.get('tool_call_id')}' not "
                    "found in 'tool_calls' of previous message.",
                    param=f"messages.[{i}].tool_call_id",
                )
    return messages


def _content_text(msg: dict[str, Any]) -> str:
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return ""


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    key = _authenticate(request)
    body = await _json_body(request)
    _apply_key_policy(key)
    model = _validate_model(body, set(CHAT_MODELS))
    messages = _validate_messages(body)

    if model in REASONING_MODELS and "max_tokens" in body:
        raise APIError(
            400,
            "Unsupported parameter: 'max_tokens' is not supported with this model. Use "
            "'max_completion_tokens' instead.",
            code="unsupported_parameter",
            param="max_tokens",
        )
    temperature = body.get("temperature")
    if temperature is not None and (not isinstance(temperature, (int, float)) or not 0 <= temperature <= 2):
        raise APIError(
            400,
            f"Invalid 'temperature': decimal above maximum value. Expected a value <= 2, "
            f"but got {temperature} instead.",
            code="decimal_above_max_value",
            param="temperature",
        )
    response_format = body.get("response_format") or {}
    if response_format.get("type") == "json_object":
        if not any("json" in _content_text(m).lower() for m in messages):
            raise APIError(
                400,
                "'messages' must contain the word 'json' in some form, to use "
                "'response_format' of type 'json_object'.",
                param="messages",
            )

    max_out = body.get("max_completion_tokens") or body.get("max_tokens") or 256
    prompt_tokens = sum(_estimate_tokens(_content_text(m)) for m in messages)
    limit = CHAT_MODELS[model]
    if prompt_tokens + max_out > limit:
        raise APIError(
            400,
            f"This model's maximum context length is {limit} tokens. However, you "
            f"requested {prompt_tokens + max_out} tokens ({prompt_tokens} in the messages, "
            f"{max_out} in the completion). Please reduce the length of the messages or "
            "completion.",
            code="context_length_exceeded",
            param="messages",
        )

    tools = body.get("tools") or []
    created = int(time.time())
    completion_id = f"chatcmpl-mock{uuid.uuid4().hex[:12]}"
    wants_tool = bool(tools) and messages[-1].get("role") == "user"
    if wants_tool:
        fn = tools[0].get("function", {}).get("name", "tool")
        message: dict[str, Any] = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"call_{uuid.uuid4().hex[:8]}",
                    "type": "function",
                    "function": {"name": fn, "arguments": "{}"},
                }
            ],
        }
        finish = "tool_calls"
    else:
        text = (
            '{"answer": "ok"}'
            if response_format.get("type") == "json_object"
            else ("This is a mock completion.")
        )
        message = {"role": "assistant", "content": text}
        finish = "stop"

    # Latency grows with the requested output size, so short client timeouts trip.
    delay = min(max_out / 2000, 5.0)
    headers = {"x-request-id": _request_id(), "openai-model": model}

    if body.get("stream"):

        async def events():
            words = (message.get("content") or "").split(" ")
            for i, word in enumerate(words):
                chunk = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"content": (" " if i else "") + word},
                            "finish_reason": None,
                        }
                    ],
                }
                yield f"data: {json.dumps(chunk)}\n\n"
                await asyncio.sleep(0)
            end = {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
            }
            yield f"data: {json.dumps(end)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream", headers=headers)

    await asyncio.sleep(delay)
    completion_tokens = _estimate_tokens(message.get("content") or "")
    return JSONResponse(
        {
            "id": completion_id,
            "object": "chat.completion",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        },
        headers=headers,
    )


@app.post("/v1/embeddings")
async def embeddings(request: Request) -> JSONResponse:
    key = _authenticate(request)
    body = await _json_body(request)
    _apply_key_policy(key)
    _validate_model(body, EMBEDDING_MODELS)
    inputs = body.get("input")
    if isinstance(inputs, str):
        inputs = [inputs]
    if not isinstance(inputs, list) or not inputs:
        raise APIError(400, "'input' must be a non-empty string or array.", param="input")
    if len(inputs) > 2048:
        raise APIError(
            400,
            f"Too many inputs: {len(inputs)}. The maximum is 2048 per request.",
            param="input",
        )
    for i, item in enumerate(inputs):
        if not isinstance(item, str) or not item.strip():
            raise APIError(
                400,
                f"'$.input[{i}]' is invalid. Please check the API reference: the input "
                "must not be an empty string.",
                param="input",
            )
    data = [
        {"object": "embedding", "index": i, "embedding": [0.0, 0.1, 0.2, 0.3]} for i in range(len(inputs))
    ]
    tokens = sum(_estimate_tokens(s) for s in inputs)
    return JSONResponse(
        {
            "object": "list",
            "data": data,
            "model": body["model"],
            "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
        },
        headers={"x-request-id": _request_id()},
    )


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"], include_in_schema=False)
async def unknown_route(path: str, request: Request) -> JSONResponse:
    raise APIError(
        404,
        f"Invalid URL ({request.method} /{path})",
        code=None,
    )
