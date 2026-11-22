#!/usr/bin/env python
"""本地假 OneBot v11 网关（无 QQ 账号时打通整条链路）。

它同时扮演两个角色：
  1. 出站服务端：总控台 POST /send_group_msg、/send_private_msg 过来，它记录并回执；
  2. 事件注入器：把模拟的群消息 / 撤回事件转发给总控台的 /api/onebot/event。

用法：
  python scripts/fake_onebot.py serve --port 3000 --token demo-token \
      --ccp http://127.0.0.1:8787/api/onebot/event --ccp-token demo-token

  # 另开一个窗口，模拟群里有人 @ 机器人
  curl -X POST http://127.0.0.1:3000/_inject_group_message -d '{"group_id":111,"text":"这单能改地址吗"}'

真正接 QQ 时，把总控台的 CCP_ONEBOT_URL 指到 NapCat(默认 3000) 即可，
本脚本与 NapCat 在同一端口上接口兼容（只实现用到的几个 action）。
"""
from __future__ import annotations

import argparse
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {
    "self_id": 10001,
    "sent": [],
    "calls": [],
    "order": 0,
    "seq": 10000,
    "token": "",
    "ccp": "",
    "ccp_token": "",
}
LOCK = threading.Lock()


def _post(url: str, body: dict, token: str = "") -> tuple[int, dict]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"content-type": "application/json"}
    if token:
        headers["x-onebot-token"] = token
    request = urllib.request.Request(url, data=data, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read().decode("utf-8")
            return response.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        return exc.code, {"detail": exc.read().decode("utf-8", "replace")}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # 安静一点
        print("[onebot] " + fmt % args, flush=True)

    # ------------------------------------------------------------- helpers
    def _body(self) -> dict:
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _send(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authed(self) -> bool:
        token = STATE["token"]
        if not token:
            return True
        auth = self.headers.get("authorization") or ""
        supplied = auth[7:] if auth.lower().startswith("bearer ") else ""
        supplied = supplied or self.headers.get("x-onebot-token") or ""
        return supplied == token

    # ---------------------------------------------------------------- POST
    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        body = self._body()

        if path in {"/set_qq_profile", "/set_group_card"}:
            if not self._authed():
                self._send(401, {"status": "failed", "retcode": 1403, "wording": "invalid_token"})
                return
            with LOCK:
                STATE["order"] += 1
                order = STATE["order"]
                STATE["calls"].append(
                    {"ts": int(time.time() * 1000), "order": order, "action": path, "payload": body}
                )
            print(f"[onebot] CALL {path}: {json.dumps(body, ensure_ascii=False)}", flush=True)
            self._send(200, {"status": "ok", "retcode": 0, "data": {}})
            return

        if path in {"/send_group_msg", "/send_private_msg"}:
            if not self._authed():
                self._send(401, {"status": "failed", "retcode": 1403, "wording": "invalid_token"})
                return
            with LOCK:
                STATE["seq"] += 1
                message_id = STATE["seq"]
                STATE["order"] += 1
                order = STATE["order"]
                STATE["sent"].append(
                    {
                        "ts": int(time.time() * 1000),
                        "order": order,
                        "action": path,
                        "message_id": message_id,
                        "payload": body,
                    }
                )
            target = body.get("group_id") or body.get("user_id")
            print(f"[onebot] OUT {path} -> {target}: {json.dumps(body.get('message'), ensure_ascii=False)}", flush=True)
            self._send(200, {"status": "ok", "retcode": 0, "data": {"message_id": message_id}})
            return

        if path == "/get_login_info":
            self._send(200, {"status": "ok", "retcode": 0, "data": {"user_id": STATE["self_id"], "nickname": "FakeOneBot"}})
            return

        if path == "/_inject":
            code, resp = _post(STATE["ccp"], body, STATE["ccp_token"])
            self._send(code, resp)
            return

        if path == "/_inject_group_message":
            group_id = int(body.get("group_id") or 111)
            text = str(body.get("text") or "这单能改地址吗")
            user_id = int(body.get("user_id") or 20002)
            at_self = bool(body.get("at_self", True))
            segments = []
            if at_self:
                segments.append({"type": "at", "data": {"qq": str(STATE["self_id"])}})
            segments.append({"type": "text", "data": {"text": " " + text}})
            with LOCK:
                STATE["seq"] += 1
                message_id = STATE["seq"]
            event = {
                "post_type": "message",
                "message_type": "group",
                "sub_type": "normal",
                "time": int(time.time()),
                "self_id": STATE["self_id"],
                "user_id": user_id,
                "group_id": group_id,
                "message_id": message_id,
                "message": segments,
                "raw_message": (f"[CQ:at,qq={STATE['self_id']}] " if at_self else "") + text,
                "sender": {"user_id": user_id, "nickname": "阿明", "card": "阿明"},
            }
            code, resp = _post(STATE["ccp"], event, STATE["ccp_token"])
            resp = dict(resp or {})
            resp["injected"] = {"group_id": group_id, "message_id": message_id, "text": text, "at_self": at_self}
            self._send(code, resp)
            return

        if path == "/_inject_recall":
            group_id = int(body.get("group_id") or 111)
            message_id = body.get("message_id")
            event = {
                "post_type": "notice",
                "notice_type": "group_recall",
                "time": int(time.time()),
                "self_id": STATE["self_id"],
                "group_id": group_id,
                "user_id": int(body.get("user_id") or 20002),
                "message_id": message_id,
                "sender": {"user_id": int(body.get("user_id") or 20002), "nickname": "阿明", "card": "阿明"},
            }
            code, resp = _post(STATE["ccp"], event, STATE["ccp_token"])
            self._send(code, resp)
            return

        self._send(404, {"status": "failed", "retcode": 404, "wording": "unknown_action"})

    # ----------------------------------------------------------------- GET
    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/_health":
            with LOCK:
                self._send(200, {"ok": True, "self_id": STATE["self_id"], "sent": len(STATE["sent"]), "ccp": STATE["ccp"]})
            return
        if path == "/_sent":
            with LOCK:
                self._send(200, {"items": STATE["sent"]})
            return
        if path == "/_calls":
            with LOCK:
                self._send(200, {"items": STATE["calls"]})
            return
        if path in {"/", "/_"}:
            self._send(200, {"ok": True, "hint": "POST /_inject_group_message | GET /_sent | POST /send_group_msg"})
            return
        self._send(404, {"status": "failed", "retcode": 404})


def main() -> None:
    parser = argparse.ArgumentParser(description="假 OneBot v11 网关（本地联调用）")
    parser.add_argument("command", nargs="?", default="serve", choices=["serve"])
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--token", default="demo-token", help="与 CCP_ONEBOT_TOKEN 一致")
    parser.add_argument("--ccp", default="http://127.0.0.1:8787/api/onebot/event")
    parser.add_argument("--ccp-token", default="", help="默认与 --token 相同")
    parser.add_argument("--self-id", type=int, default=10001)
    args = parser.parse_args()

    STATE["token"] = args.token
    STATE["ccp"] = args.ccp
    STATE["ccp_token"] = args.ccp_token or args.token
    STATE["self_id"] = args.self_id

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"[onebot] fake gateway on http://127.0.0.1:{args.port}  self_id={args.self_id}  ccp={args.ccp}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
