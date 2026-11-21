"""Read-only probes for the Chatbot smoke gate.

Prints one JSON object with status codes and counts only. It never prints
tokens, UINs, group ids, message content, or database rows.

Usage:
    python scripts/smoke_probe.py [--since-minutes 60]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import httpx

CFG = Path(r"D:\Chatbot\config\ccp.env")
MCP_URL = "http://127.0.0.1:8787/mcp/"
ONEBOT_URL = "http://127.0.0.1:3000"
DEFAULT_DB = Path(r"D:\Chatbot\data\ccp.db")


def read_cfg() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in CFG.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                out[key.strip()] = value.strip()
    except OSError:
        pass
    return out


def mcp_call(payload: dict, token: str | None, session: str | None = None):
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    if session:
        headers["Mcp-Session-Id"] = session
    return httpx.post(
        MCP_URL,
        headers=headers,
        json=payload,
        timeout=8.0,
        trust_env=False,
    )


def result_from(response: httpx.Response):
    ctype = response.headers.get("content-type", "")
    if "application/json" in ctype:
        return response.json()
    for line in response.text.splitlines():
        if line.startswith("data:"):
            try:
                return json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
    return None


def probe_mcp(token: str) -> dict:
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "smoke-probe", "version": "1"},
        },
    }
    out = {"mcp_noauth": None, "mcp_init": None, "mcp_tools": 0}
    try:
        out["mcp_noauth"] = mcp_call(init, None).status_code
    except Exception:
        pass
    try:
        r = mcp_call(init, token or None)
        out["mcp_init"] = r.status_code
        if r.status_code != 200:
            return out
        sid = r.headers.get("mcp-session-id")
        if sid:
            try:
                mcp_call(
                    {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                    token or None,
                    sid,
                )
            except Exception:
                pass
        tr = mcp_call(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            token or None,
            sid,
        )
        data = result_from(tr)
        tools = ((data or {}).get("result") or {}).get("tools") or []
        out["mcp_tools"] = len(tools)
    except Exception:
        pass
    return out


def probe_driver(token: str) -> dict:
    out = {"driver_retcode": None, "driver_login": False}
    try:
        r = httpx.post(
            ONEBOT_URL + "/get_login_info",
            headers={"Authorization": "Bearer " + (token or "")},
            json={},
            timeout=8.0,
            trust_env=False,
        )
        data = r.json()
        out["driver_retcode"] = data.get("retcode")
        out["driver_login"] = bool((data.get("data") or {}).get("user_id"))
    except Exception:
        pass
    return out


def probe_driver_groups(token: str) -> dict:
    """只读：拉一次群列表，证明真实群侧链路可读，不发任何消息。"""
    out = {"driver_groups_ok": False, "driver_groups": None}
    try:
        r = httpx.post(
            ONEBOT_URL + "/get_group_list",
            headers={"Authorization": "Bearer " + (token or "")},
            json={},
            timeout=8.0,
            trust_env=False,
        )
        data = r.json()
        groups = data.get("data") or []
        out["driver_groups_ok"] = r.status_code == 200 and data.get("retcode") == 0 and isinstance(groups, list)
        out["driver_groups"] = len(groups)
    except Exception:
        pass
    return out


def probe_group_messages(db: Path, since_minutes: int) -> dict:
    out = {"db_readable": False, "group_recent": None}
    if not db.exists():
        return out
    try:
        uri = "file:" + str(db).replace("\\", "/") + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            out["db_readable"] = True
            since_ms = int(__import__("time").time() * 1000) - since_minutes * 60 * 1000
            row = conn.execute(
                "SELECT COUNT(*) FROM messages "
                "WHERE session_id LIKE 'qq:group:%' AND ts >= ?",
                (since_ms,),
            ).fetchone()
            out["group_recent"] = int(row[0] or 0)
        finally:
            conn.close()
    except Exception:
        pass
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since-minutes", type=int, default=60)
    parser.add_argument("--db", default=str(DEFAULT_DB))
    args = parser.parse_args()

    cfg = read_cfg()
    out: dict = {}
    out.update(probe_mcp(cfg.get("CCP_MCP_TOKEN", "")))
    out.update(probe_driver(cfg.get("CCP_ONEBOT_TOKEN", "")))
    out.update(probe_driver_groups(cfg.get("CCP_ONEBOT_TOKEN", "")))
    out.update(probe_group_messages(Path(args.db), args.since_minutes))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
