"""Run the mock API in a background thread on a free localhost port."""

from __future__ import annotations

import asyncio
import socket
import threading
import time

import httpx
import uvicorn

from .server import app


class MockServer:
    """Context manager that serves the mock API on ``127.0.0.1:<free port>``.

    >>> with MockServer() as mock:
    ...     httpx.get(mock.url + "/_mock/health").json()
    {'status': 'ok'}
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self.host = host
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self.port = self._sock.getsockname()[1]
        config = uvicorn.Config(app, log_level="warning", access_log=False, lifespan="off")
        self._server = uvicorn.Server(config)
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> MockServer:
        def _run() -> None:
            asyncio.run(self._server.serve(sockets=[self._sock]))

        self._thread = threading.Thread(target=_run, name="mock-llm-api", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self._server.started:
                return self
            time.sleep(0.02)
        raise RuntimeError("mock API server did not start within 10s")

    def reset(self) -> None:
        httpx.post(self.url + "/_mock/reset", timeout=5)

    def stop(self) -> None:
        self._server.should_exit = True
        if self._thread:
            self._thread.join(timeout=5)
        self._sock.close()

    def __enter__(self) -> MockServer:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()
