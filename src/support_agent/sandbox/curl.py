"""A small curl command parser with POSIX-shell quoting and ``$VAR`` expansion.

It understands the subset of curl that shows up in support tickets: ``-X``,
``-H``, ``-d/--data/--data-raw/--json``, ``--url``, ``-m/--max-time`` and
``--retry``. Environment variables are expanded the way a shell would: inside
double quotes and unquoted, but *not* inside single quotes. That difference is
the root cause of a surprising number of 401 tickets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_VAR_RE = re.compile(r"\$(\{(\w+)\}|(\w+))")


class CurlParseError(ValueError):
    pass


@dataclass
class CurlRequest:
    method: str = "GET"
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    body: str | None = None
    max_time: float | None = None
    retries: int = 0
    unexpanded_vars: list[str] = field(default_factory=list)

    def header(self, name: str) -> str | None:
        for k, v in self.headers.items():
            if k.lower() == name.lower():
                return v
        return None


def _expand(text: str, env: dict[str, str]) -> str:
    return _VAR_RE.sub(lambda m: env.get(m.group(2) or m.group(3), ""), text)


def tokenize(command: str, env: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """Split a shell command into words.

    Returns ``(words, single_quoted_vars)`` where the second list holds any
    ``$VAR`` references that were left unexpanded because they sat inside
    single quotes.
    """
    env = env or {}
    words: list[str] = []
    literal_vars: list[str] = []
    cur: list[str] = []
    in_word = False
    i = 0
    s = command.replace("\\\r\n", " ").replace("\\\n", " ")
    while i < len(s):
        c = s[i]
        if c in " \t\n\r":
            if in_word:
                words.append("".join(cur))
                cur, in_word = [], False
            i += 1
        elif c == "'":
            end = s.find("'", i + 1)
            if end == -1:
                raise CurlParseError("unterminated single quote")
            chunk = s[i + 1 : end]
            literal_vars += [m.group(0) for m in _VAR_RE.finditer(chunk)]
            cur.append(chunk)
            in_word = True
            i = end + 1
        elif c == '"':
            j = i + 1
            buf: list[str] = []
            while j < len(s) and s[j] != '"':
                if s[j] == "\\" and j + 1 < len(s) and s[j + 1] in '"\\$`':
                    buf.append(s[j + 1])
                    j += 2
                else:
                    buf.append(s[j])
                    j += 1
            if j >= len(s):
                raise CurlParseError("unterminated double quote")
            cur.append(_expand("".join(buf), env))
            in_word = True
            i = j + 1
        elif c == "\\" and i + 1 < len(s):
            cur.append(s[i + 1])
            in_word = True
            i += 2
        else:
            j = i
            while j < len(s) and s[j] not in " \t\n\r'\"\\":
                j += 1
            cur.append(_expand(s[i:j], env))
            in_word = True
            i = j
    if in_word:
        words.append("".join(cur))
    return words, literal_vars


def parse_curl(command: str, env: dict[str, str] | None = None) -> CurlRequest:
    words, literal_vars = tokenize(command.strip(), env)
    if not words or words[0] != "curl":
        raise CurlParseError("not a curl command")
    req = CurlRequest(unexpanded_vars=literal_vars)
    explicit_method = False
    it = iter(words[1:])
    for w in it:
        if w in ("-X", "--request"):
            req.method = next(it).upper()
            explicit_method = True
        elif w in ("-H", "--header"):
            name, _, value = next(it).partition(":")
            req.headers[name.strip()] = value.strip()
        elif w in ("-d", "--data", "--data-raw", "--data-binary"):
            req.body = next(it)
        elif w == "--json":
            req.body = next(it)
            req.headers.setdefault("Content-Type", "application/json")
            req.headers.setdefault("Accept", "application/json")
        elif w == "--url":
            req.url = next(it)
        elif w in ("-m", "--max-time"):
            req.max_time = float(next(it))
        elif w == "--retry":
            req.retries = int(next(it))
        elif w in ("-u", "--user", "-o", "--output", "-w", "--write-out", "--connect-timeout"):
            next(it)
        elif w.startswith("-"):
            continue  # flags without values: -s, -S, -v, -i, -N, --retry-all-errors ...
        elif not req.url:
            req.url = w
    if not req.url:
        raise CurlParseError("no URL found in curl command")
    if req.body is not None:
        if not explicit_method:
            req.method = "POST"
        # curl -d defaults to form encoding unless the caller set a content type
        if req.header("Content-Type") is None:
            req.headers["Content-Type"] = "application/x-www-form-urlencoded"
    return req
