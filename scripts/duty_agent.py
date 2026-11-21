"""轮值巡检代理（MengBot 侧最小闭环）。

由「当前值班人」身份运行：巡检 → 异常自愈 → 把结果发到值班群。
通过 ccp 的 MCP（Streamable HTTP）调用，不依赖内部 Python API。

用法：
    python scripts/duty_agent.py --duty 小梦 --report-to qq:group:100000000
    python scripts/duty_agent.py --once --report-to qq:group:100000000
"""
from __future__ import annotations

import argparse
import json
import sys
import time

import httpx


class McpClient:
    def __init__(self, url: str) -> None:
        self.url = url.rstrip("/") + "/"
        self.headers = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
        self._id = 0

    def _rpc(self, method: str, params: dict | None = None):
        self._id += 1
        body = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            body["params"] = params
        resp = httpx.post(self.url, json=body, headers=self.headers, timeout=60, follow_redirects=True)
        text = resp.text
        if "data: " in text:
            payload = [ln[6:] for ln in text.splitlines() if ln.startswith("data: ")][-1]
            data = json.loads(payload)
        else:
            data = json.loads(text)
        if "error" in data:
            raise RuntimeError(json.dumps(data["error"], ensure_ascii=False))
        return data.get("result", {})

    def initialize(self) -> None:
        self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "duty-agent", "version": "0.1"}})

    def call(self, name: str, args: dict | None = None):
        result = self._rpc("tools/call", {"name": name, "arguments": args or {}})
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        content = result.get("content") or []
        if content and content[0].get("type") == "text":
            try:
                return json.loads(content[0]["text"])
            except ValueError:
                return content[0]["text"]
        return result


def summarize(gateway: dict, bots: dict, overview: dict, duty: dict) -> tuple[str, bool]:
    ready = bool((gateway or {}).get("ready"))
    items = (bots or {}).get("items") or []
    real = [b for b in items if b.get("transport") != "mock"]
    errors = int((overview or {}).get("errors_5m") or 0)
    online = int((overview or {}).get("bots_online") or 0)
    tokens = int((overview or {}).get("tokens_5m") or 0)
    duty_items = [d for d in ((duty or {}).get("items") or []) if d.get("transport") != "mock" or True]
    duty_map = {d["bot_id"]: d.get("duty") or "-" for d in duty_items}
    lines = [
        "【巡检】" + time.strftime("%H:%M:%S"),
        "驱动:" + ("就绪" if ready else "异常") + " | 员工:" + str(len(real)) + " | 在线:" + str(online),
        "5分钟 错误:" + str(errors) + " tokens:" + str(tokens),
    ]
    for b in real:
        lines.append("· " + str(b.get("name")) + " [" + str(b.get("work_state")) + "] 值班:" + str(duty_map.get(b.get("id"), "-")))
    bad = (not ready) or errors > 0
    return "\n".join(lines), bad


def run_once(client: McpClient, duty_name: str, report_to: str, force_report: bool) -> tuple[str, bool]:
    gateway = client.call("gateway_status")
    bots = client.call("fleet_list_bots")
    overview = client.call("observe_overview")
    duty = client.call("duty_status")

    if duty_name:
        for b in (duty or {}).get("items") or []:
            if b.get("transport") == "mock":
                continue
            if b.get("duty") != duty_name:
                client.call("duty_set", {"bot_id": b["bot_id"], "duty": duty_name})
        duty = client.call("duty_status")

    text, bad = summarize(gateway, bots, overview, duty)
    if bad:
        client.call("gateway_restart")
        text += "\n→ 已触发 gateway_restart"

    if report_to and (bad or force_report):
        client.call("chat_send", {"session_id": report_to, "text": text})
    return text, bad


def main() -> int:
    parser = argparse.ArgumentParser(description="ccp 轮值巡检代理")
    parser.add_argument("--url", default="http://127.0.0.1:8787/mcp/")
    parser.add_argument("--duty", default="", help="当前值班人名字，巡检时写入 duty 字段")
    parser.add_argument("--report-to", default="", help="值班群/私聊 session_id，如 qq:group:100000000")
    parser.add_argument("--interval", type=int, default=300, help="巡检间隔秒")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    client = McpClient(args.url)
    client.initialize()

    if args.once:
        text, bad = run_once(client, args.duty, args.report_to, force_report=True)
        if not args.quiet:
            print(text)
        return 1 if bad else 0

    while True:
        try:
            text, bad = run_once(client, args.duty, args.report_to, force_report=False)
            if not args.quiet:
                print(text, flush=True)
        except Exception as exc:  # 巡检失败不退出，下一轮再试
            print("[duty] error: " + repr(exc), file=sys.stderr, flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())