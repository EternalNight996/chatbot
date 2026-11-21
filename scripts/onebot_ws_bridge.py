"""OneBot v11 双向桥：WS(Lagrange ReverseWebSocket) ↔ HTTP(总控台)。

这条桥解决两件事：
  1. Lagrange 只支持 ReverseWebSocket（它主动连过来），而总控台的 OneBot 适配器要 HTTP + webhook；
  2. 把 WS 上的事件转成总控台的 POST /api/onebot/event，把总控台的 HTTP 动作转成 WS 动作请求。

用法：
  python scripts/onebot_ws_bridge.py --ws-port 8081 --http-port 3000 \
      --ccp http://127.0.0.1:8787/api/onebot/event --ccp-token ""
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import uuid

import aiohttp
from aiohttp import web

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
LOG = logging.getLogger("bridge")


class Bridge:
    def __init__(self, ccp_url: str, ccp_token: str) -> None:
        self.ccp_url = ccp_url
        self.ccp_token = ccp_token
        self.ws: web.WebSocketResponse | None = None
        self.pending: dict[str, asyncio.Future] = {}
        self.self_id = None
        self.http: aiohttp.ClientSession | None = None

    async def on_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self.ws = ws
        LOG.info("Lagrange connected from %s", request.remote)
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    await self._handle_text(msg.data)
                elif msg.type == WSMsgType.ERROR:
                    LOG.warning("ws error: %s", ws.exception())
        finally:
            LOG.info("Lagrange disconnected")
            if self.ws is ws:
                self.ws = None
        return ws

    async def _handle_text(self, raw: str) -> None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            LOG.warning("non-json frame: %.120s", raw)
            return
        echo = payload.get("echo")
        if echo is not None and echo in self.pending:
            fut = self.pending.pop(echo)
            if not fut.done():
                fut.set_result(payload)
            return
        if "post_type" in payload:
            if payload.get("post_type") == "meta_event" and payload.get("meta_event_type") == "lifecycle":
                self.self_id = payload.get("self_id")
                LOG.info("lifecycle self_id=%s", self.self_id)
            await self._forward_event(payload)
            return
        LOG.info("frame: %.160s", raw)

    async def _forward_event(self, payload: dict) -> None:
        assert self.http is not None
        headers = {"content-type": "application/json"}
        if self.ccp_token:
            headers["x-onebot-token"] = self.ccp_token
        try:
            async with self.http.post(self.ccp_url, json=payload, headers=headers, timeout=10) as resp:
                body = await resp.text()
                LOG.info("event %s -> ccp %s %s", payload.get("post_type"), resp.status, body[:120])
        except Exception as exc:  # pragma: no cover
            LOG.warning("forward failed: %r", exc)

    async def on_action(self, request: web.Request) -> web.Response:
        action = request.match_info["tail"].strip("/")
        if not action:
            return web.json_response({"status": "ok", "retcode": 0, "data": {"bridge": "onebot-ws"}})
        if self.ws is None:
            return web.json_response({"status": "failed", "retcode": 1404, "wording": "lagrange_not_connected"}, status=503)
        try:
            params = await request.json() if request.can_read_body else {}
        except Exception:
            params = {}
        echo = uuid.uuid4().hex
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.pending[echo] = fut
        await self.ws.send_str(json.dumps({"action": action, "params": params, "echo": echo}, ensure_ascii=False))
        try:
            result = await asyncio.wait_for(fut, timeout=20)
        except asyncio.TimeoutError:
            self.pending.pop(echo, None)
            return web.json_response({"status": "failed", "retcode": 1405, "wording": "action_timeout"}, status=504)
        LOG.info("action %s -> %s", action, json.dumps(result, ensure_ascii=False)[:160])
        return web.json_response(result)

    async def on_health(self, request: web.Request) -> web.Response:
        return web.json_response({
            "connected": self.ws is not None,
            "self_id": self.self_id,
            "pending": len(self.pending),
        })


async def main() -> None:
    parser = argparse.ArgumentParser(description="OneBot v11 WS<->HTTP 桥")
    parser.add_argument("--ws-port", type=int, default=8081)
    parser.add_argument("--http-port", type=int, default=3000)
    parser.add_argument("--ccp", default="http://127.0.0.1:8787/api/onebot/event")
    parser.add_argument("--ccp-token", default="")
    args = parser.parse_args()

    bridge = Bridge(args.ccp, args.ccp_token)
    bridge.http = aiohttp.ClientSession()

    app = web.Application()
    app.router.add_get("/onebot/v11/ws", bridge.on_ws)
    app.router.add_get("/health", bridge.on_health)
    app.router.add_post("/{tail:.*}", bridge.on_action)
    app.router.add_get("/{tail:.*}", bridge.on_action)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", args.http_port)
    ws_site = web.TCPSite(runner, "0.0.0.0", args.ws_port)
    LOG.info("bridge http :%s  ws :%s  ccp=%s", args.http_port, args.ws_port, args.ccp)
    await ws_site.start()
    await site.start()
    try:
        await asyncio.Event().wait()
    finally:
        await bridge.http.close()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
