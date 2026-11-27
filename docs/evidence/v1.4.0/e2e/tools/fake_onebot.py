"""v1.4.0 E2E：假 OneBot HTTP 服务（只记录请求，不发群）。

用法: python fake_onebot.py <port> <uin> <logfile>
每个请求体按 JSONL 写入 logfile，同时打印一行摘要。
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1])
UIN = str(sys.argv[2])
LOG = sys.argv[3]
_lock = threading.Lock()
_seq = {"n": 0}


def record(entry: dict) -> None:
    line = json.dumps(entry, ensure_ascii=False)
    with _lock:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    print(f"[{PORT}] {entry['method']} {entry['path']} -> {entry['status']}", flush=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 静默默认访问日志，避免与结构化日志重复
        return

    def _read_body(self) -> str:
        length = int(self.headers.get("content-length") or 0)
        if not length:
            return ""
        return self.rfile.read(length).decode("utf-8", "replace")

    def _reply(self, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._handle("GET", "")

    def do_POST(self):
        self._handle("POST", self._read_body())

    def _handle(self, method: str, body: str) -> None:
        path = self.path.split("?")[0]
        action = path.rstrip("/").rsplit("/", 1)[-1] or "root"
        payload = {}
        if body:
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                payload = {"_raw": body}
        _seq["n"] += 1
        mid = _seq["n"]
        status = 200
        if action == "get_login_info":
            data = {"user_id": int(UIN), "nickname": f"E2E-{UIN}"}
            resp = {"status": "ok", "retcode": 0, "data": data}
        elif action in {"get_status"}:
            resp = {"status": "ok", "retcode": 0, "data": {"online": True, "good": True}}
        elif action in {"get_group_list", "get_friend_list"}:
            resp = {"status": "ok", "retcode": 0, "data": []}
        elif action in {"get_version_info"}:
            resp = {"status": "ok", "retcode": 0, "data": {"app_name": "fake-onebot", "app_version": "0.0.1", "protocol_version": "v11"}}
        elif action.startswith("send_"):
            resp = {"status": "ok", "retcode": 0, "data": {"message_id": mid}}
        else:
            resp = {"status": "ok", "retcode": 0, "data": {}}
        record(
            {
                "ts": __import__("datetime").datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "port": PORT,
                "uin": UIN,
                "method": method,
                "path": path,
                "action": action,
                "auth_header": bool(self.headers.get("authorization")),
                "body": payload,
                "status": status,
                "response": resp,
            }
        )
        self._reply(resp)


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"fake onebot on 127.0.0.1:{PORT} uin={UIN} log={LOG}", flush=True)
    srv.serve_forever()
