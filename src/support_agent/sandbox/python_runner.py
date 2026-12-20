"""Run a Python snippet in a confined subprocess.

Confinement (best effort, not a security boundary):

* a fresh temp directory as the working directory and ``HOME``
* a minimal environment: no inherited API keys, only the sandbox's test values
* a wall-clock timeout that kills the whole process group
* CPU and memory rlimits where the OS supports them
* a socket guard, loaded before the snippet, that refuses any connection or DNS
  lookup that is not loopback, so a snippet can reach the mock API and nothing else
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .rewrite import rewrite_hosts

GUARD = r"""
import ipaddress as _ip, socket as _socket

_LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}

def _check(addr):
    host = addr[0] if isinstance(addr, tuple) else addr
    if not isinstance(host, str):
        return
    try:
        ok = _ip.ip_address(host).is_loopback
    except ValueError:
        ok = host in _LOCAL_NAMES
    if not ok:
        raise PermissionError(f"sandbox: network access to {host} is blocked")

_orig_connect, _orig_connect_ex = _socket.socket.connect, _socket.socket.connect_ex

def _connect(self, addr):
    if self.family in (_socket.AF_INET, _socket.AF_INET6):
        _check(addr)
    return _orig_connect(self, addr)

def _connect_ex(self, addr):
    if self.family in (_socket.AF_INET, _socket.AF_INET6):
        _check(addr)
    return _orig_connect_ex(self, addr)

_orig_gai = _socket.getaddrinfo

def _getaddrinfo(host, *args, **kwargs):
    if host is not None:
        h = host.decode() if isinstance(host, bytes) else str(host)
        try:
            local = _ip.ip_address(h).is_loopback
        except ValueError:
            local = h in _LOCAL_NAMES
        if not local:
            raise _socket.gaierror(f"sandbox: DNS lookup for {h!r} is blocked")
    return _orig_gai(host, *args, **kwargs)

_socket.socket.connect = _connect
_socket.socket.connect_ex = _connect_ex
_socket.getaddrinfo = _getaddrinfo
del _connect, _connect_ex, _getaddrinfo
"""

LAUNCHER = (
    "import runpy, sys; exec(open('_sandbox_guard.py').read()); "
    "sys.argv = ['snippet.py']; runpy.run_path('snippet.py', run_name='__main__')"
)


@dataclass
class RunResult:
    ok: bool
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    elapsed_s: float

    @property
    def last_error_line(self) -> str:
        lines = [ln for ln in self.stderr.strip().splitlines() if ln.strip()]
        return lines[-1] if lines else ""

    def summary(self, limit: int = 3000) -> dict:
        d = asdict(self)
        for k in ("stdout", "stderr"):
            if len(d[k]) > limit:
                d[k] = "...[truncated]\n" + d[k][-limit:]
        d["last_error_line"] = self.last_error_line
        return d


def _limits() -> None:  # runs in the child before exec
    os.setsid()
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
        if sys.platform.startswith("linux"):
            resource.setrlimit(resource.RLIMIT_AS, (1 << 31, 1 << 31))
    except (ImportError, ValueError, OSError):
        pass


def run_python(
    code: str,
    mock_url: str,
    env: dict[str, str] | None = None,
    timeout_s: float = 20.0,
) -> RunResult:
    code = rewrite_hosts(code, mock_url)
    with tempfile.TemporaryDirectory(prefix="support-sandbox-") as tmp:
        Path(tmp, "snippet.py").write_text(code)
        Path(tmp, "_sandbox_guard.py").write_text(GUARD)
        child_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": tmp,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
            "OPENAI_BASE_URL": mock_url.rstrip("/") + "/v1",
            "MISTRAL_BASE_URL": mock_url.rstrip("/") + "/v1",
            "NO_PROXY": "*",
        }
        child_env.update(env or {})
        start = time.monotonic()
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", LAUNCHER],
            cwd=tmp,
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            preexec_fn=_limits if os.name == "posix" else None,
        )
        try:
            out, err = proc.communicate(timeout=timeout_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, AttributeError):
                proc.kill()
            out, err = proc.communicate()
            timed_out = True
            err += f"\nsandbox: killed after {timeout_s:g}s wall-clock timeout"
        elapsed = round(time.monotonic() - start, 3)
    err = err.replace(tmp + "/", "")
    return RunResult(
        ok=proc.returncode == 0 and not timed_out,
        exit_code=proc.returncode,
        stdout=out,
        stderr=err,
        timed_out=timed_out,
        elapsed_s=elapsed,
    )
