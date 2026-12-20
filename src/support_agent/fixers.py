"""Rule-based fixers: turn a broken artifact into a candidate fix for one cause.

Each fixer is a small, readable text transformation that a support engineer
would make by hand. They return ``None`` when they cannot produce a fix, so the
caller can fall back to written guidance. A fix is only reported as working
after it has been replayed against the mock API.
"""

from __future__ import annotations

import ast
import difflib
import json
import re
from collections.abc import Callable
from urllib.parse import urlsplit, urlunsplit

from .mock_api.server import CHAT_MODELS, EMBEDDING_MODELS

Fixer = Callable[[str, str], "str | None"]  # (artifact_type, content) -> fixed content

_ROLE_MAP = {"bot": "assistant", "ai": "assistant", "model": "assistant", "human": "user", "customer": "user"}


def _curl_body_span(content: str) -> tuple[int, int, str, str] | None:
    """Locate the -d/--data body: returns (start, end, quote, body)."""
    m = re.search(r"(?:-d|--data(?:-raw)?|--json)\s+(['\"])(.*?)(?<!\\)\1", content, re.S)
    if not m:
        return None
    return m.start(2), m.end(2), m.group(1), m.group(2)


def _repair_json(text: str) -> str | None:
    try:
        return json.dumps(json.loads(text))
    except json.JSONDecodeError:
        pass
    py = re.sub(r"\btrue\b", "True", text)
    py = re.sub(r"\bfalse\b", "False", py)
    py = re.sub(r"\bnull\b", "None", py)
    try:
        return json.dumps(ast.literal_eval(py))
    except (ValueError, SyntaxError):
        return None


def fix_env_var_quotes(kind: str, content: str) -> str | None:
    if kind != "curl":
        return None
    new = re.sub(r"(-H|--header)\s+'([^']*\$\{?\w+\}?[^']*)'", r'\1 "\2"', content)
    return new if new != content else None


def fix_bearer_prefix(kind: str, content: str) -> str | None:
    if kind == "curl":
        new = re.sub(r"(Authorization:\s*)(?!Bearer\s)", r"\1Bearer ", content, count=1, flags=re.I)
        return new if new != content else None
    if kind == "python":
        new = re.sub(r"""(["']Authorization["']\s*:\s*f?["'])(?!Bearer )""", r"\1Bearer ", content)
        new = re.sub(
            r"""(["']Authorization["']\s*:\s*)([A-Za-z_][\w.\[\]"']*)(\s*[,}])""",
            lambda m: f'{m.group(1)}f"Bearer {{{m.group(2)}}}"{m.group(3)}',
            new,
        )
        return new if new != content else None
    return None


def fix_rate_limit(kind: str, content: str) -> str | None:
    if kind == "curl":
        if "--retry" in content:
            return None
        return content.replace("curl ", "curl --retry 5 ", 1)
    if kind == "python":
        if re.search(r"max_retries\s*=\s*\d+", content):
            new = re.sub(r"max_retries\s*=\s*\d+", "max_retries=5", content)
        else:
            new = re.sub(r"OpenAI\(\s*\)", "OpenAI(max_retries=5)", content)
            new = re.sub(r"OpenAI\((?!\s*\))", "OpenAI(max_retries=5, ", new) if new == content else new
        return new if new != content else None
    return None


def fix_malformed_json(kind: str, content: str) -> str | None:
    if kind != "curl":
        return None
    span = _curl_body_span(content)
    if not span:
        return None
    start, end, _quote, body = span
    repaired = _repair_json(body.replace('\\"', '"'))
    if repaired is None or repaired == body:
        return None
    # re-quote with single quotes, which never need escaping for JSON
    q_start = start - 1
    q_end = end + 1
    return content[:q_start] + "'" + repaired + "'" + content[q_end:]


def fix_content_type(kind: str, content: str) -> str | None:
    if kind != "curl" or re.search(r"content-type", content, re.I):
        return None
    return content.replace("curl ", 'curl -H "Content-Type: application/json" ', 1)


_MODEL_RE = re.compile(r"""((?:["']model["']\s*:\s*|model\s*=\s*)["'])([^"']+)(["'])""")


def closest_model(name: str) -> str | None:
    known = sorted(CHAT_MODELS) + sorted(EMBEDDING_MODELS)
    if name + "-latest" in known:
        return name + "-latest"
    matches = difflib.get_close_matches(name, known, n=1, cutoff=0.6)
    return matches[0] if matches else None


def fix_model_name(kind: str, content: str) -> str | None:
    def repl(m: re.Match) -> str:
        name = m.group(2)
        if name in CHAT_MODELS or name in EMBEDDING_MODELS:
            return m.group(0)
        best = closest_model(name)
        return f"{m.group(1)}{best}{m.group(3)}" if best else m.group(0)

    new = _MODEL_RE.sub(repl, content)
    return new if new != content else None


def fix_unsupported_param(kind: str, content: str) -> str | None:
    new = re.sub(r"\bmax_tokens\b", "max_completion_tokens", content)
    return new if new != content else None


def fix_param_range(kind: str, content: str) -> str | None:
    new = re.sub(
        r"""(["']?temperature["']?\s*[:=]\s*)(\d+(?:\.\d+)?)""",
        lambda m: m.group(1) + ("1.0" if float(m.group(2)) > 2 else m.group(2)),
        content,
    )
    return new if new != content else None


def fix_context_length(kind: str, content: str) -> str | None:
    if kind != "python":
        return None
    lines = content.splitlines()
    assigned = {m.group(1) for m in re.finditer(r"^\s*(\w+)\s*=", content, re.M)}
    m = re.search(r"""["']content["']\s*:\s*([^}\]]+)""", content)
    if not m:
        return None
    candidates = [v for v in re.findall(r"[A-Za-z_]\w*", m.group(1)) if v in assigned]
    if not candidates:
        return None
    var = candidates[-1]
    for i, line in enumerate(lines):
        if ".create(" in line:
            indent = re.match(r"\s*", line).group(0)
            lines.insert(
                i,
                f"{indent}{var} = {var}[:200_000]  # ~50k tokens: fits the "
                "context window (better: chunk + summarise)",
            )
            return "\n".join(lines)
    return None


def fix_timeout(kind: str, content: str) -> str | None:
    if kind == "curl":
        new = re.sub(r"(-m|--max-time)\s+\d+(\.\d+)?", r"\1 120", content)
    else:
        new = re.sub(r"\btimeout\s*=\s*\d+(\.\d+)?", "timeout=60", content)
    return new if new != content else None


def fix_stream_parsing(kind: str, content: str) -> str | None:
    if kind != "python":
        return None
    lines = content.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"(\s*)(\w+)\s*=\s*json\.loads\((\w+)\)", line)
        if m:
            ind, _, src = m.groups()
            lines[i:i] = [
                f'{ind}{src} = {src}.removeprefix("data: ")  # SSE lines start with "data: "',
                f'{ind}if {src} == "[DONE]":  # end-of-stream sentinel, not JSON',
                f"{ind}    break",
            ]
            return "\n".join(lines)
    return None


def _normalise_url(url: str, is_base: bool) -> str:
    parts = urlsplit(url)
    path = re.sub(r"(/v1)+", "/v1", parts.path)
    if is_base:
        path = re.sub(r"/(chat/completions|completions|embeddings)/?$", "", path)
        if not path.rstrip("/").endswith("/v1"):
            path = path.rstrip("/") + "/v1"
    elif not path.startswith("/v1/"):
        path = "/v1" + (path if path.startswith("/") else "/" + path)
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def fix_base_url(kind: str, content: str) -> str | None:
    new = re.sub(
        r"""(base_url\s*=\s*["'])([^"']+)(["'])""",
        lambda m: m.group(1) + _normalise_url(m.group(2), True) + m.group(3),
        content,
    )
    new = (
        re.sub(
            r"""(?<![\w=])(https?://api\.(?:openai\.com|mistral\.ai)[^\s"']*)""",
            lambda m: _normalise_url(m.group(1), False),
            new,
        )
        if new == content
        else new
    )
    return new if new != content else None


def fix_sdk_v1(kind: str, content: str) -> str | None:
    if kind != "python":
        return None
    new = content.replace("openai.ChatCompletion.create(", "openai.chat.completions.create(")
    new = new.replace("openai.Embedding.create(", "openai.embeddings.create(")
    resp_vars = set(re.findall(r"(\w+)\s*=\s*openai\.(?:chat\.completions|embeddings)\.create", new))
    for var in resp_vars:

        def subscripts(m: re.Match) -> str:
            out = m.group(1)
            for key in re.findall(r"\[(?:\"(\w+)\"|'(\w+)'|(\d+))\]", m.group(2)):
                name = key[0] or key[1]
                out += f".{name}" if name else f"[{key[2]}]"
            return out

        new = re.sub(rf"\b({var})((?:\[(?:\"\w+\"|'\w+'|\d+)\])+)", subscripts, new)
    return new if new != content else None


def fix_json_mode(kind: str, content: str) -> str | None:
    system = '{"role": "system", "content": "Reply with a JSON object."}'
    if kind == "curl":
        span = _curl_body_span(content)
        if not span:
            return None
        start, end, _q, body = span
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            return None
        data["messages"].insert(0, json.loads(system))
        return content[: start - 1] + "'" + json.dumps(data) + "'" + content[end + 1 :]
    new = re.sub(
        r"""((?:["']messages["']\s*:\s*|messages\s*=\s*)\[)""",
        lambda m: m.group(1) + system + ", ",
        content,
        count=1,
    )
    return new if new != content else None


def fix_tool_history(kind: str, content: str) -> str | None:
    if kind != "python":
        return None
    m = re.search(r"(\w+)\.choices\[0\]\.message\.tool_calls", content)
    if not m:
        return None
    resp = m.group(1)
    lines = content.splitlines()
    for i, line in enumerate(lines):
        if re.search(r"""\.append\(\s*\{\s*["']role["']\s*:\s*["']tool["']""", line):
            indent = re.match(r"\s*", line).group(0)
            # put it before the loop over tool calls if the append sits in one
            j = i
            while (
                j > 0
                and re.match(r"\s*for\s", lines[j - 1])
                and len(re.match(r"\s*", lines[j - 1]).group(0)) < len(indent)
            ):
                j -= 1
                indent = re.match(r"\s*", lines[j]).group(0)
            lines.insert(
                j,
                f"{indent}messages.append({resp}.choices[0].message)  "
                "# the assistant turn that holds tool_calls",
            )
            return "\n".join(lines)
    return None


def fix_empty_embeddings(kind: str, content: str) -> str | None:
    new = re.sub(r"\binput\s*=\s*(\w+)\b(?!\s*\[)", r"input=[t for t in \1 if t.strip()]", content)
    return new if new != content else None


def fix_roles(kind: str, content: str) -> str | None:
    new = re.sub(
        r"""(["']role["']\s*:\s*["'])(\w+)(["'])""",
        lambda m: m.group(1) + _ROLE_MAP.get(m.group(2), m.group(2)) + m.group(3),
        content,
    )
    return new if new != content else None


def fix_org_header(kind: str, content: str) -> str | None:
    new = re.sub(r"""\s*-H\s+["']OpenAI-Organization:[^"']*["']""", "", content)
    new = re.sub(r"""\s*organization\s*=\s*["'][^"']*["'],?""", "", new)
    return new if new != content else None


FIXERS: dict[str, Fixer] = {
    "auth_env_var_not_expanded": fix_env_var_quotes,
    "auth_missing_bearer_prefix": fix_bearer_prefix,
    "rate_limit_no_backoff": fix_rate_limit,
    "malformed_json_body": fix_malformed_json,
    "missing_content_type": fix_content_type,
    "model_not_found": fix_model_name,
    "unsupported_parameter": fix_unsupported_param,
    "invalid_parameter_value": fix_param_range,
    "context_length_exceeded": fix_context_length,
    "client_timeout_too_low": fix_timeout,
    "stream_parsing_error": fix_stream_parsing,
    "wrong_base_url": fix_base_url,
    "sdk_version_mismatch": fix_sdk_v1,
    "json_mode_missing_json_word": fix_json_mode,
    "tool_message_without_tool_call": fix_tool_history,
    "embeddings_empty_input": fix_empty_embeddings,
    "invalid_message_role": fix_roles,
    "invalid_organization": fix_org_header,
}


def propose_fix(label: str, kind: str, content: str) -> str | None:
    fixer = FIXERS.get(label)
    return fixer(kind, content) if fixer else None


def unified_diff(before: str, after: str) -> str:
    return "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile="original",
            tofile="fixed",
        )
    )
