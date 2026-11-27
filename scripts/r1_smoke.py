"""R1 隔离冒烟：健康、群授权、MCP、OneBot 假网关、memory-eternal 隔离。

前置：8790 控制面、13003 假网关、8792 memory-eternal 已启动。
用法：
  python scripts/r1_smoke.py --base http://127.0.0.1:8790 --fake http://127.0.0.1:13003 \
      --db D:\\Chatbot\\worktrees\\r1\\data\\ccp.db
"""
from __future__ import annotations

import argparse
import json
import sqlite3

import httpx


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + ((" · " + detail) if detail else ""))
    if not ok:
        raise SystemExit(1)


def mcp(base: str, token: str) -> int:
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    client = httpx.Client(timeout=15)

    def post(payload):
        resp = client.post(base + "/mcp/", json=payload, headers=headers)
        text = resp.text
        if text.startswith("event:"):
            for line in text.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:].strip())
        return json.loads(text or "{}")

    init = post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "r1-smoke", "version": "1"}}})
    check("mcp initialize", bool(init.get("result", {}).get("serverInfo")))
    tools = post({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = [t["name"] for t in tools.get("result", {}).get("tools", [])]
    check("mcp tools/list", len(names) >= 81, "%d tools" % len(names))
    call = post({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "qq_groups", "arguments": {}}})
    check("mcp tools/call", "result" in call, "qq_groups")
    client.close()
    return len(names)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8790")
    ap.add_argument("--fake", default="http://127.0.0.1:13003")
    ap.add_argument("--db", default="")
    ap.add_argument("--mcp-token", default="r1-staging-token")
    args = ap.parse_args()
    c = httpx.Client(timeout=20)

    info = c.get(args.base + "/api/system/info")
    check("health /api/system/info", info.status_code == 200, info.json().get("version", ""))

    groups = c.get(args.base + "/api/groups").json()["items"]
    check("group_channels migrated", bool(groups), "%d groups" % len(groups))
    gid = int(groups[0]["group_id"])
    bot_id = groups[0]["bot_id"]

    mcp(args.base, args.mcp_token)

    before = len(c.get(args.fake + "/_sent").json()["items"])
    inj = c.post(args.fake + "/_inject_group_message", json={
        "group_id": gid, "user_id": 30001, "text": "R1 冒烟提问：这个怎么配置？", "at_self": True})
    check("onebot inbound inject", inj.status_code == 200)
    sent = c.post(args.base + "/api/chat/send", json={
        "bot_id": bot_id, "session_id": "qq:group:%d" % gid, "text": "R1 冒烟：收到"})
    check("onebot send_group", sent.status_code == 200)
    after = c.get(args.fake + "/_sent").json()["items"]
    check("fake gateway /_sent", len(after) > before, "delta=%d" % (len(after) - before))
    denied = c.post(args.base + "/api/chat/send", json={
        "bot_id": bot_id, "session_id": "qq:group:999999", "text": "未授权"})
    check("unauthorized group denied", denied.status_code == 403, str(denied.status_code))

    if args.db:
        con = sqlite3.connect(args.db)
        row = con.execute(
            "SELECT content FROM messages WHERE session_id=? ORDER BY ts DESC LIMIT 1",
            ("qq:group:%d" % gid,),
        ).fetchone()
        con.close()
        check("inbound stored", bool(row and row[0]), "db")

    health = c.get(args.base + "/api/memory/eternal/health").json()
    check("memory-eternal health", bool(health.get("ok")), "v" + str(health.get("version")))
    check("memory-eternal isolated db", str(health.get("db_name")) == "memory-eternal-r1.db")

    bots = c.get(args.base + "/api/fleet/bots").json()["items"]
    if len(bots) >= 2:
        a, b = bots[0]["id"], bots[1]["id"]
        for host, text in ((a, "冒烟：A 的日常偏好"), (b, "冒烟：B 的日常偏好")):
            c.post(args.base + "/api/memory/eternal/cards", json={
                "host": host, "text": text, "memtype": "daily"})
        ra = c.post(args.base + "/api/memory/eternal/search", json={
            "query": "日常偏好", "host": a}).json()["items"]
        rb = c.post(args.base + "/api/memory/eternal/search", json={
            "query": "日常偏好", "host": b}).json()["items"]
        check("daily isolated for A", all(x["host"] == a for x in ra if x["memtype"] == "daily"))
        check("daily isolated for B", all(x["host"] == b for x in rb if x["memtype"] == "daily"))

    c.close()
    print("R1_SMOKE_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
