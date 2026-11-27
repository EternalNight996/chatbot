"""30 分钟 QQ 官方 WS 挂机 soak（本地假网关，不出网）。

用途：验证 websockets 15.0.1 降级后，OfficialAdapter 的长连接/心跳/重连路径
在 30 分钟内没有异常断连。假网关只监听 127.0.0.1。
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ccp.adapters.official import OfficialAdapter  # noqa: E402

SOAK_SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 1800
OUT = ROOT / "docs" / "evidence" / "v1.7.0" / "channels" / "ws-soak-30m.json"
WS_PORT = 18997
HTTP_PORT = 18996


class DummyIngest:
    async def emit(self, events):
        return None


class DummyBots:
    async def update(self, *args, **kwargs):
        return None


class DummyDB:
    async def query(self, *args, **kwargs):
        return []

    async def query_one(self, sql, params=None):
        return {
            "id": "bot_soak_official",
            "name": "soak",
            "platform": "qq",
            "transport": "official",
            "config": json.dumps({"app_id": "soak_app"}),
            "work_state": "working",
            "shift_id": "default",
            "shift_start": "",
            "shift_end": "",
            "shift_label": "",
            "shift_active": 1,
            "shift_explicit": 0,
            "created_at": 0,
        }


class FakeQQHttp(BaseHTTPRequestHandler):
    def _send(self, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length") or 0)
        if length:
            self.rfile.read(length)
        self._send({"access_token": "soak_token", "expires_in": 7200})

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/gateway"):
            self._send({"url": f"ws://127.0.0.1:{WS_PORT}"})
            return
        self._send({"username": "soak_bot", "id": "soak"})

    def log_message(self, format, *args):  # noqa: A002
        return None


async def ws_handler(ws):
    await ws.send(json.dumps({"op": 10, "d": {"heartbeat_interval": 20000}}))
    try:
        async for raw in ws:
            try:
                frame = json.loads(raw)
            except ValueError:
                continue
            if frame.get("op") == 1:
                await ws.send(json.dumps({"op": 11, "d": None}))
    except Exception:
        return


async def main() -> int:
    httpd = ThreadingHTTPServer(("127.0.0.1", HTTP_PORT), FakeQQHttp)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    adapter = OfficialAdapter(
        DummyIngest(),
        DummyDB(),
        DummyBots(),
        app_id="soak_app",
        client_secret="soak_secret",
        token_url=f"http://127.0.0.1:{HTTP_PORT}/app/getAccessToken",
        api_base=f"http://127.0.0.1:{HTTP_PORT}",
        bot_id="bot_soak_official",
    )
    # OfficialAdapter 默认把 ws:// 升级成 wss://；本机假网关是明文 ws，
    # 只在这个 soak harness 里覆写 gateway 解析，不放宽生产代码。
    async def _local_gateway_url() -> str:
        return f"ws://127.0.0.1:{WS_PORT}"

    adapter._gateway_url = _local_gateway_url  # type: ignore[method-assign]
    logging.getLogger("ccp.adapters.official").setLevel(logging.CRITICAL)
    start = time.time()
    samples: list[dict] = []
    unexpected = 0
    last_connected = False
    try:
        async with __import__("websockets").serve(
            ws_handler, "127.0.0.1", WS_PORT, ping_interval=20, ping_timeout=20
        ):
            await adapter.start()
            while time.time() - start < SOAK_SECONDS:
                await asyncio.sleep(30)
                connected = bool(adapter.connected)
                task_done = bool(adapter._task and adapter._task.done())
                if last_connected and not connected:
                    unexpected += 1
                last_connected = connected
                samples.append(
                    {
                        "t": int(time.time() - start),
                        "connected": connected,
                        "task_done": task_done,
                        "last_error": adapter._last_error if hasattr(adapter, "_last_error") else None,
                    }
                )
    finally:
        await adapter.stop()
        httpd.shutdown()
    result = {
        "duration_seconds": int(time.time() - start),
        "websockets_version": __import__("websockets").__version__,
        "samples": samples,
        "unexpected_disconnects": unexpected,
        "passed": unexpected == 0 and all(s["connected"] for s in samples[1:]),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
