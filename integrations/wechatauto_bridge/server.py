"""wechatauto 本地桥（P0 只读）。

依赖 wechatauto-replica：
    pip install -e <path-to-wechatauto-replica>
    pip install winsdk pypinyin

只监听 127.0.0.1；只读数据库，不驱动微信窗口。
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOST = os.environ.get("WECHAT_BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("WECHAT_BRIDGE_PORT", "19501"))
TOKEN = os.environ.get("WECHAT_BRIDGE_TOKEN", "local-only")
READ_ONLY = os.environ.get("WECHAT_BRIDGE_READONLY", "1") not in {"0", "false", "False"}
ACCOUNT = os.environ.get("WECHAT_ACCOUNT", "").strip()
HWND = os.environ.get("WECHAT_HWND", "").strip()


def _db():
    from wechatauto import WeChatDB

    return WeChatDB(account=ACCOUNT) if ACCOUNT else WeChatDB()


def _account_info(db) -> dict:
    info = dict(db.get_self_info() or {})
    info["wxid"] = info.get("wxid") or info.get("username") or ""
    info["nickname"] = info.get("nickname") or info.get("nick_name") or ""
    return info


class Handler(BaseHTTPRequestHandler):
    server_version = "wechatauto-bridge/0.1"

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self) -> bool:
        supplied = self.headers.get("X-Bridge-Token") or ""
        if supplied != TOKEN:
            self._send(401, {"ok": False, "error": "unauthorized"})
            return False
        return True

    def do_GET(self):
        if not self._auth():
            return
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        try:
            if parsed.path == "/health":
                db = _db()
                info = _account_info(db)
                self._send(200, {"ok": True, "account": info, "read_only": READ_ONLY})
                return
            if parsed.path == "/account":
                db = _db()
                self._send(200, {"ok": True, "account": _account_info(db)})
                return
            if parsed.path == "/sessions":
                limit = int(qs.get("limit", ["20"])[0])
                self._send(200, {"ok": True, "items": _db().get_sessions(limit=limit)})
                return
            if parsed.path == "/messages":
                chat = (qs.get("chat") or [""])[0].strip()
                if not chat:
                    self._send(400, {"ok": False, "error": "chat_required"})
                    return
                limit = int(qs.get("limit", ["20"])[0])
                self._send(200, {"ok": True, "items": _db().get_messages(chat, limit=limit)})
                return
            self._send(404, {"ok": False, "error": "not_found"})
        except Exception as exc:
            self._send(500, {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:300]})

    def do_POST(self):
        if not self._auth():
            return
        if urlparse(self.path).path == "/send":
            if READ_ONLY:
                self._send(501, {"ok": False, "error": "read_only", "detail": "P0 bridge does not send"})
                return
            self._send(501, {"ok": False, "error": "send_not_implemented_in_p0"})
            return
        self._send(404, {"ok": False, "error": "not_found"})


def main() -> None:
    print(f"wechatauto bridge on http://{HOST}:{PORT} read_only={READ_ONLY}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
