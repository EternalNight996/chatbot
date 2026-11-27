"""MCP 冒烟：无 token 401 + Bearer initialize + tools/list + 一条 tools/call。

用法：python scripts/mcp_smoke.py http://127.0.0.1:18787 <token>
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "evidence" / "v1.7.0" / "channels" / "mcp-smoke.json"
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "ccp-smoke", "version": "1.7.0"},
    },
}


async def main() -> int:
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:18787"
    token = sys.argv[2] if len(sys.argv) > 2 else ""
    url = f"{base}/mcp/"
    result: dict = {"url": url, "no_token_401": False, "tools_count": 0, "call_ok": False}
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            response = await client.post(url, json=INIT, headers={"accept": "application/json, text/event-stream"})
            result["no_token_status"] = response.status_code
            result["no_token_401"] = response.status_code == 401
        except Exception as exc:
            result["no_token_error"] = f"{type(exc).__name__}: {exc}"[:160]

    http_client = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"}, timeout=None)
    try:
        async with streamable_http_client(url, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                result["server"] = {
                    "name": getattr(init.server_info, "name", None),
                    "version": getattr(init.server_info, "version", None),
                }
                tools = await session.list_tools()
                result["tools_count"] = len(tools.tools)
                result["tool_names_sample"] = [tool.name for tool in tools.tools[:5]]
                call = await session.call_tool("fleet_list_bots", {})
                result["call_ok"] = not bool(getattr(call, "isError", False))
                result["call_content_types"] = [type(item).__name__ for item in (call.content or [])]
    except Exception as exc:
        result["mcp_error"] = f"{type(exc).__name__}: {exc}"[:300]
    finally:
        await http_client.aclose()

    result["passed"] = bool(
        result.get("no_token_401")
        and result.get("tools_count", 0) > 0
        and result.get("call_ok")
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
