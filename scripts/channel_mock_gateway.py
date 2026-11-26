"""本地假网关：只给渠道连接测试的 curl 证据用，不出网。

- GET  /bot<token>/getMe  : token 含 BAD -> 401，否则 200
- POST /bot<token>/sendMessage : 200
- GET  /healthz : 200
"""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


class Handler(BaseHTTPRequestHandler):
    server_version = "ChannelMockGateway/1.0"

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/healthz":
            self._send(200, {"ok": True})
            return
        if path.endswith("/getMe"):
            if "BAD" in path:
                self._send(401, {"ok": False, "description": "Unauthorized"})
                return
            self._send(
                200,
                {
                    "ok": True,
                    "result": {
                        "id": 7001,
                        "is_bot": True,
                        "first_name": "CCP",
                        "username": "ccp_evidence_bot",
                    },
                },
            )
            return
        self._send(404, {"ok": False, "description": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        length = int(self.headers.get("content-length") or 0)
        if length:
            self.rfile.read(length)
        if path.endswith("/sendMessage"):
            self._send(200, {"ok": True, "result": {"message_id": 9001}})
            return
        self._send(404, {"ok": False, "description": "not found"})

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        sys.stderr.write("mock-gateway " + (format % args) + "\n")


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18999
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"mock gateway on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
