"""Replay a parsed curl request against the mock API."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

from .curl import CurlParseError, CurlRequest, parse_curl
from .rewrite import rewrite_hosts

RETRYABLE = {408, 429, 500, 502, 503, 504}  # the statuses curl --retry retries on


@dataclass
class ReplayResult:
    ok: bool
    status: int | None
    request_id: str | None
    body: Any
    error: str | None = None
    attempts: int = 1
    elapsed_s: float = 0.0
    request: dict[str, Any] = field(default_factory=dict)

    @property
    def error_code(self) -> str | None:
        if isinstance(self.body, dict) and isinstance(self.body.get("error"), dict):
            return self.body["error"].get("code") or self.body["error"].get("type")
        return None

    @property
    def error_message(self) -> str:
        if isinstance(self.body, dict) and isinstance(self.body.get("error"), dict):
            return str(self.body["error"].get("message", ""))
        return self.error or ""

    def summary(self) -> dict[str, Any]:
        d = asdict(self)
        if isinstance(d["body"], str) and len(d["body"]) > 2000:
            d["body"] = d["body"][:2000] + "...[truncated]"
        return d


def replay(
    curl_command: str,
    mock_url: str,
    env: dict[str, str] | None = None,
    default_timeout: float = 30.0,
) -> ReplayResult:
    try:
        req: CurlRequest = parse_curl(rewrite_hosts(curl_command, mock_url), env)
    except (CurlParseError, StopIteration, ValueError) as exc:
        return ReplayResult(False, None, None, None, error=f"could not parse curl: {exc}")

    if not req.url.startswith(mock_url):
        return ReplayResult(
            False,
            None,
            None,
            None,
            error=f"sandbox only replays requests to known LLM API hosts; got {req.url}",
        )
    redacted = {
        k: ("Bearer ***" if k.lower() == "authorization" and v.lower().startswith("bearer ") else v)
        for k, v in req.headers.items()
    }
    info = {
        "method": req.method,
        "url": req.url,
        "headers": redacted,
        "body_bytes": len(req.body or ""),
        "unexpanded_vars": req.unexpanded_vars,
    }

    timeout = req.max_time or default_timeout
    start = time.monotonic()
    attempts = 0
    while True:
        attempts += 1
        try:
            resp = httpx.request(
                req.method,
                req.url,
                headers=req.headers,
                content=req.body.encode() if req.body is not None else None,
                timeout=timeout,
            )
        except httpx.TimeoutException:
            return ReplayResult(
                False,
                None,
                None,
                None,
                error=f"Operation timed out after {timeout:g} seconds (curl: (28))",
                attempts=attempts,
                elapsed_s=time.monotonic() - start,
                request=info,
            )
        except httpx.HTTPError as exc:
            return ReplayResult(
                False,
                None,
                None,
                None,
                error=f"connection error: {exc}",
                attempts=attempts,
                elapsed_s=time.monotonic() - start,
                request=info,
            )
        if resp.status_code in RETRYABLE and attempts <= req.retries:
            time.sleep(min(0.05 * 2 ** (attempts - 1), 1.0))
            continue
        break
    try:
        body: Any = resp.json()
    except json.JSONDecodeError:
        body = resp.text
    return ReplayResult(
        ok=resp.is_success,
        status=resp.status_code,
        request_id=resp.headers.get("x-request-id"),
        body=body,
        attempts=attempts,
        elapsed_s=round(time.monotonic() - start, 3),
        request=info,
    )
