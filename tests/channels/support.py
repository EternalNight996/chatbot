"""本机 mock server：所有渠道单测只打 127.0.0.1，绝不出网。

支持按 (method, path) 排队响应，便于验证 429/5xx 重试与退避；
记录每个请求的方法、路径、查询串、头、原始 body，供断言「发了什么」。
"""
from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(platform: str, name: str) -> dict:
    path = FIXTURES / platform / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def fixture_bytes(platform: str, name: str) -> bytes:
    return (FIXTURES / platform / f"{name}.json").read_bytes()


class MockChannelServer:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self._routes: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.owner = self  # type: ignore[attr-defined]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    # ------------------------------------------------------------- lifecycle
    def start(self) -> "MockChannelServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    # ---------------------------------------------------------------- routes
    def on(
        self,
        method: str,
        path: str,
        *,
        status: int = 200,
        json: Any = None,
        body: bytes | str | None = None,
        headers: dict[str, str] | None = None,
        times: int = 1,
    ) -> "MockChannelServer":
        if body is None:
            payload = b"" if json is None else __import__("json").dumps(json).encode("utf-8")
            content_type = "application/json"
        elif isinstance(body, str):
            payload = body.encode("utf-8")
            content_type = "text/plain; charset=utf-8"
        else:
            payload = body
            content_type = "application/octet-stream"
        spec = {
            "status": int(status),
            "body": payload,
            "headers": {"content-type": content_type, **(headers or {})},
        }
        with self._lock:
            bucket = self._routes.setdefault((method.upper(), path), [])
            for _ in range(max(1, int(times))):
                bucket.append(spec)
        return self

    def reset_routes(self) -> None:
        with self._lock:
            self._routes.clear()
        self.requests.clear()

    # -------------------------------------------------------------- records
    def calls(self, method: str | None = None, path: str | None = None) -> list[dict[str, Any]]:
        items = list(self.requests)
        if method:
            items = [item for item in items if item["method"] == method.upper()]
        if path:
            items = [item for item in items if item["path"] == path]
        return items

    def last(self, method: str | None = None, path: str | None = None) -> dict[str, Any]:
        items = self.calls(method, path)
        assert items, f"no request recorded for {method} {path}"
        return items[-1]

    # -------------------------------------------------------------- dispatch
    def _dispatch(self, handler: BaseHTTPRequestHandler) -> None:
        parsed = urlparse(handler.path)
        length = int(handler.headers.get("content-length") or 0)
        raw = handler.rfile.read(length) if length else b""
        record = {
            "method": handler.command,
            "path": parsed.path,
            "query": parse_qs(parsed.query),
            "headers": {k.lower(): v for k, v in handler.headers.items()},
            "raw": raw,
        }
        try:
            record["json"] = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            record["json"] = None
        with self._lock:
            self.requests.append(record)
            bucket = self._routes.get((handler.command, parsed.path))
            if bucket:
                spec = bucket.pop(0)
            else:
                spec = {
                    "status": 200,
                    "body": b'{"ok":true}',
                    "headers": {"content-type": "application/json"},
                }
        handler.send_response(spec["status"])
        for key, value in spec["headers"].items():
            handler.send_header(key, value)
        handler.send_header("content-length", str(len(spec["body"])))
        handler.end_headers()
        handler.wfile.write(spec["body"])


class BlockingSleep:
    """首次 sleep 就挂住，模拟「token 刷新后进入长时间空闲」。"""

    def __init__(self) -> None:
        self.delays: list[float] = []
        self._release = asyncio.Event()

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)
        await self._release.wait()

    def release(self) -> None:
        self._release.set()


class FakeWebSocket:
    """最小 WebSocket 替身：先回放 incoming，再结束异步迭代。"""

    def __init__(self, incoming: list[Any] | None = None, *, enter_error: BaseException | None = None) -> None:
        self.incoming = list(incoming or [])
        self.sent: list[str] = []
        self.enter_error = enter_error
        self.closed = False

    async def recv(self) -> Any:
        if self.enter_error is not None:
            raise self.enter_error
        if not self.incoming:
            raise ConnectionError("fake ws closed")
        return self.incoming.pop(0)

    async def send(self, data: str) -> None:
        self.sent.append(data)

    async def close(self) -> None:
        self.closed = True

    def __aiter__(self) -> "FakeWebSocket":
        return self

    async def __anext__(self) -> Any:
        if not self.incoming:
            raise StopAsyncIteration
        return self.incoming.pop(0)


class FakeWsFactory:
    """按顺序给每次连接一组帧；列表项可以是 FakeWebSocket、帧列表或异常。"""

    def __init__(self, sessions: list[Any]) -> None:
        self._sessions = list(sessions)
        self.urls: list[str] = []
        self.connects: list[FakeWebSocket] = []

    def __call__(self, url: str) -> "FakeWsFactory":
        self.urls.append(url)
        return self

    async def __aenter__(self) -> FakeWebSocket:
        session = self._sessions.pop(0) if self._sessions else []
        if isinstance(session, BaseException):
            raise session
        if isinstance(session, FakeWebSocket):
            ws = session
        else:
            ws = FakeWebSocket(list(session))
        self.connects.append(ws)
        return ws

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


async def wait_until(predicate, timeout: float = 3.0, interval: float = 0.01) -> None:
    import asyncio
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(interval)
    raise AssertionError("condition not met before timeout")


class _Handler(BaseHTTPRequestHandler):
    server_version = "MockChannel/1.0"

    def do_GET(self) -> None:  # noqa: N802
        self.server.owner._dispatch(self)  # type: ignore[attr-defined]

    def do_POST(self) -> None:  # noqa: N802
        self.server.owner._dispatch(self)  # type: ignore[attr-defined]

    def do_PUT(self) -> None:  # noqa: N802
        self.server.owner._dispatch(self)  # type: ignore[attr-defined]

    def do_DELETE(self) -> None:  # noqa: N802
        self.server.owner._dispatch(self)  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return None
