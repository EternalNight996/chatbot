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
import html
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
    # 真实网关会保存昵称/群名片/消息，读接口必须能读回原文；
    # 假网关不能只回显请求体，否则中文编码问题会被“假读回”掩盖。
    "profile": {"nickname": "FakeOneBot"},
    "cards": {},
    "messages": {},
    # 群公告：每个群只保留当前一条（v1.1.2 换班覆盖公告）。
    "notices": {},
    "notice_seq": 70000,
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
        except UnicodeDecodeError:
            # 明确拒绝非 UTF-8 字节体，避免中文被静默替换成 '?'。
            return {"__encoding_error__": "invalid_utf8"}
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
        if body.get("__encoding_error__"):
            self._send(400, {"status": "failed", "retcode": 1400, "wording": "invalid_utf8"})
            return

        if path in {"/set_qq_profile", "/set_group_card"}:
            if not self._authed():
                self._send(401, {"status": "failed", "retcode": 1403, "wording": "invalid_token"})
                return
            with LOCK:
                if path == "/set_qq_profile" and "nickname" in body:
                    STATE["profile"]["nickname"] = str(body.get("nickname") or "")
                if path == "/set_group_card":
                    group_key = str(body.get("group_id") or "")
                    if group_key:
                        STATE["cards"][group_key] = str(body.get("card") or "")
                STATE["order"] += 1
                order = STATE["order"]
                STATE["calls"].append(
                    {"ts": int(time.time() * 1000), "order": order, "action": path, "payload": body}
                )
            print(f"[onebot] CALL {path}: {json.dumps(body, ensure_ascii=False)}", flush=True)
            self._send(200, {"status": "ok", "retcode": 0, "data": {}})
            return

        if path == "/_send_group_notice":
            if not self._authed():
                self._send(401, {"status": "failed", "retcode": 1403, "wording": "invalid_token"})
                return
            group_key = str(body.get("group_id") or "")
            content = body.get("content")
            if not group_key or not isinstance(content, str) or not content:
                self._send(400, {"status": "failed", "retcode": 1400, "wording": "group_id_and_content_required"})
                return
            with LOCK:
                STATE["notice_seq"] += 1
                # SnowLuma 2.4.2 的 notice_id 是 16 字节（32 位）十六进制字符串。
                notice_id = f"{STATE['notice_seq']:032x}"
                STATE["order"] += 1
                order = STATE["order"]
                notice = {
                    "notice_id": notice_id,
                    "sender_id": STATE["self_id"],
                    "publish_time": int(time.time()),
                    "content": content,
                    "type": 6,
                    "pinned": int(body.get("pinned") or 1),
                }
                STATE["notices"][group_key] = notice
                STATE["calls"].append(
                    {"ts": int(time.time() * 1000), "order": order, "action": path, "payload": body}
                )
            print(f"[onebot] NOTICE group={group_key} len={len(content)}", flush=True)
            self._send(200, {"status": "ok", "retcode": 0, "data": {"notice_id": notice_id}})
            return

        if path == "/_get_group_notice":
            if not self._authed():
                self._send(401, {"status": "failed", "retcode": 1403, "wording": "invalid_token"})
                return
            group_key = str(body.get("group_id") or "")
            with LOCK:
                notice = STATE["notices"].get(group_key)
                items = [] if notice is None else [
                    {
                        "notice_id": notice["notice_id"],
                        "sender_id": notice.get("sender_id"),
                        "publish_time": notice.get("publish_time"),
                        "message": {
                            "text": html.escape(str(notice.get("content") or ""), quote=False)
                            .replace(" ", "&nbsp;")
                            .replace("\r\n", "\n")
                            .replace("\n", "&#10;")
                        },
                        "type": 6,
                        "pinned": notice.get("pinned") or 1,
                    }
                ]
                STATE["order"] += 1
                order = STATE["order"]
                STATE["calls"].append(
                    {"ts": int(time.time() * 1000), "order": order, "action": path, "payload": body}
                )
            # 真实 SnowLuma 只返回 message.text，不返回明文 content。
            self._send(200, {"status": "ok", "retcode": 0, "data": items})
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
                STATE["messages"][str(message_id)] = {
                    "group_id": body.get("group_id"),
                    "user_id": body.get("user_id"),
                    "message": body.get("message"),
                    "raw_message": body.get("raw_message") or "",
                }
            target = body.get("group_id") or body.get("user_id")
            print(f"[onebot] OUT {path} -> {target}: {json.dumps(body.get('message'), ensure_ascii=False)}", flush=True)
            self._send(200, {"status": "ok", "retcode": 0, "data": {"message_id": message_id}})
            return

        if path == "/get_login_info":
            with LOCK:
                nickname = STATE["profile"]["nickname"]
            self._send(
                200,
                {
                    "status": "ok",
                    "retcode": 0,
                    "data": {"user_id": STATE["self_id"], "nickname": nickname},
                },
            )
            return

        if path == "/get_group_member_info":
            group_id = body.get("group_id")
            user_id = body.get("user_id")
            with LOCK:
                card = STATE["cards"].get(str(group_id), "")
                nickname = (
                    STATE["profile"]["nickname"]
                    if str(user_id) == str(STATE["self_id"])
                    else "成员%s" % user_id
                )
            self._send(
                200,
                {
                    "status": "ok",
                    "retcode": 0,
                    "data": {
                        "group_id": group_id,
                        "user_id": user_id,
                        "nickname": nickname,
                        "card": card,
                    },
                },
            )
            return

        if path == "/get_msg":
            mid = str(body.get("message_id"))
            with LOCK:
                message = STATE["messages"].get(mid)
            if message is None:
                self._send(200, {"status": "failed", "retcode": 1404, "wording": "msg_not_found"})
                return
            self._send(
                200,
                {
                    "status": "ok",
                    "retcode": 0,
                    "data": {
                        "message_id": int(mid) if mid.isdigit() else mid,
                        "group_id": message.get("group_id"),
                        "user_id": message.get("user_id"),
                        "message": message.get("message"),
                        "raw_message": message.get("raw_message") or "",
                    },
                },
            )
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
        if path == "/_notices":
            with LOCK:
                self._send(200, {"items": STATE["notices"]})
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
