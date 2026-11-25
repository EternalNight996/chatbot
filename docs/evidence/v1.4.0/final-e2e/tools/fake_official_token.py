"""v1.4.0 final E2E：假 QQ 官方 token 服务（零外联）。

- POST /app/getAppAccessToken -> 200 {"code":10004,"message":"app not found"}（无 access_token）
- 任意其他路径 -> 404 JSON
请求体只记录 appId，clientSecret 只记长度。
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1])
LOG = sys.argv[2]
_lock = threading.Lock()


def record(entry: dict) -> None:
    with _lock:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(f"[{PORT}] {entry['method']} {entry['path']} -> {entry['status']}", flush=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def _read_body(self) -> str:
        length = int(self.headers.get("content-length") or 0)
        return self.rfile.read(length).decode("utf-8", "replace") if length else ""

    def _reply(self, status: int, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = self._read_body()
        path = self.path.split("?")[0]
        try:
            payload = json.loads(body) if body else {}
        except json.JSONDecodeError:
            payload = {}
        safe = {
            "appId": payload.get("appId") or payload.get("app_id") or "",
            "clientSecretLen": len(str(payload.get("clientSecret") or payload.get("client_secret") or "")),
        }
        if path.rstrip("/").endswith("/app/getAppAccessToken"):
            status = 200
            resp = {"code": 10004, "message": "app not found"}
        else:
            status = 404
            resp = {"code": 404, "message": "not found"}
        record({"ts": __import__("datetime").datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "method": "POST", "path": path, "body": safe, "status": status, "response": resp})
        self._reply(status, resp)

    def do_GET(self):
        path = self.path.split("?")[0]
        record({"ts": __import__("datetime").datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "method": "GET", "path": path, "body": {}, "status": 404, "response": {}})
        self._reply(404, {"code": 404, "message": "not found"})


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"fake official token on 127.0.0.1:{PORT} log={LOG}", flush=True)
    srv.serve_forever()
