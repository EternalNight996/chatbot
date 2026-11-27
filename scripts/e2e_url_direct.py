#!/usr/bin/env python
"""URL 直读 e2e：假 OneBot 注入生产原话，断言回复、来源与事件证据。

前置：staging 8788 与 fake_onebot 13002 已启动，CCP_ONEBOT_TOKEN 指向同一 token。

    python scripts/e2e_url_direct.py
    python scripts/e2e_url_direct.py --db data/ccp.db --group 984074316
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import httpx

TARGET = "https://github.com/EternalNight996/autokill-purge/releases/tag/v1.2.0"
TEXT = TARGET + " @小梦"
REPO = "github.com/EternalNight996/autokill-purge"
BAD = ("ok-wuthering-waves", "bilibili")


def _text_of(message) -> str:
    if isinstance(message, str):
        return message
    if isinstance(message, list):
        return "".join(
            str((segment.get("data") or {}).get("text") or "")
            for segment in message
            if isinstance(segment, dict) and segment.get("type") == "text"
        )
    return ""


def _events(db: Path, session_id: str, since_ms: int) -> list[dict]:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            "SELECT kind, payload, ts FROM events WHERE session_id = ? AND ts >= ? ORDER BY rowid ASC",
            [session_id, since_ms],
        ).fetchall()
    finally:
        con.close()
    return [
        {"kind": row["kind"], "ts": row["ts"], "payload": json.loads(row["payload"])}
        for row in rows
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fake", default="http://127.0.0.1:13002")
    parser.add_argument("--ccp", default="http://127.0.0.1:8788")
    parser.add_argument("--db", default=os.environ.get("CCP_DB", "data/ccp.db"))
    parser.add_argument("--group", type=int, default=984074316)
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args()

    token = os.environ.get("CCP_ONEBOT_TOKEN", "")
    if not token:
        print("FAIL: CCP_ONEBOT_TOKEN not set", file=sys.stderr)
        return 2
    db = Path(args.db)
    if not db.is_absolute():
        db = Path(__file__).resolve().parents[1] / db
    started_ms = int(time.time() * 1000)
    message_id = started_ms
    event = {
        "post_type": "message",
        "message_type": "group",
        "sub_type": "normal",
        "time": int(time.time()),
        "self_id": 10001,
        "user_id": 20002,
        "group_id": args.group,
        "message_id": message_id,
        "message": [{"type": "text", "data": {"text": TEXT}}],
        "raw_message": TEXT,
        "sender": {"user_id": 20002, "nickname": "阿明", "card": "阿明"},
    }
    client = httpx.Client(timeout=10.0, trust_env=False)
    injected = client.post(f"{args.fake}/_inject", json=event)
    injected.raise_for_status()
    print(f"INJECT {injected.status_code} message_id={message_id}")

    texts: list[str] = []
    deadline = time.time() + args.timeout
    matched_at: float | None = None
    while time.time() < deadline:
        items = client.get(f"{args.fake}/_sent").json().get("items") or []
        texts = [
            _text_of(item.get("payload", {}).get("message"))
            for item in items
            if int(item.get("ts") or 0) >= started_ms - 1000
        ]
        joined = "\n".join(texts)
        if joined and "正在联网搜索" not in joined and any(
            key in joined for key in ("autokill-purge", "梦神", "抓不到")
        ):
            if matched_at is None:
                matched_at = time.time()
            # 回复可能拆成两条：等第二条（来源行）和事件落库。
            if time.time() - matched_at >= 2.5:
                break
        time.sleep(0.4)
    joined = "\n".join(texts).strip()
    print("REPLY_BEGIN")
    print(joined[:2500])
    print("REPLY_END")

    failures: list[str] = []
    events: list[dict] = []
    for _ in range(20):
        events = _events(db, f"qq:group:{args.group}", started_ms - 1000)
        if any(e["kind"] == "llm.call.completed" for e in events):
            break
        time.sleep(0.25)
    received = [e for e in events if e["kind"] == "message.received"]
    web = [e for e in events if e["kind"] == "web.search"]
    tools = [e for e in events if e["kind"] == "web.tool"]
    completed = [e for e in events if e["kind"] == "llm.call.completed"]
    if not received:
        failures.append("no message.received")
    else:
        payload = received[-1]["payload"]
        if payload.get("platform_msg_id") != str(message_id):
            failures.append("message_id mismatch")
        if payload.get("at_me") is not True:
            failures.append("at_me is not true")
        if "10001" not in (payload.get("mentions") or []):
            failures.append("mentions does not include self_id")
    if not web:
        failures.append("no web.search event")
    else:
        payload = web[-1]["payload"]
        if not payload.get("ok"):
            failures.append("web.search ok is false")
        if payload.get("sources") != 1:
            failures.append(f"web.search sources={payload.get('sources')} (want 1)")
        if payload.get("engine") not in {"direct_http", "deepseek_fetch"}:
            failures.append(f"web.search engine={payload.get('engine')} (want direct_http/deepseek_fetch)")
        if not payload.get("direct_read"):
            failures.append("web.search direct_read is false")
        if int(payload.get("elapsed_ms") or 0) > 15000:
            failures.append(f"elapsed_ms={payload.get('elapsed_ms')} > 15000")
        query = str(payload.get("query") or "")
        if "http" in query or "@" in query:
            failures.append(f"query not cleaned: {query}")
        if not query.startswith("EternalNight996/autokill-purge"):
            failures.append(f"query does not lead with repo: {query}")
    if not tools or tools[-1]["payload"].get("kind") != "read_link" or tools[-1]["payload"].get("status") != "completed":
        failures.append("no completed read_link tool event")

    lower = joined.lower()
    if not any(
        key in joined
        for key in ("autokill-purge", "梦神破甲", "三宿主", "补丁", "一键装", "一键注入")
    ):
        failures.append("reply does not identify autokill-purge / 梦神破甲 / 三宿主 / 补丁 / 一键装卸")
    for bad in BAD:
        if bad in lower:
            failures.append(f"reply mentions forbidden term: {bad}")

    source_pos = max(joined.rfind("来源："), joined.rfind("来源:"))
    if source_pos < 0:
        failures.append("reply has no 来源 marker")
    else:
        source_text = joined[source_pos:]
        urls = re.findall(r"https?://[^\s<>\"']+", source_text)
        if not urls:
            failures.append("来源 marker has no URL")
        for url in urls:
            if REPO not in url:
                failures.append(f"来源 contains non-target URL: {url}")
    if not completed:
        failures.append("no llm.call.completed event")
    else:
        latency = int(completed[-1]["payload"].get("latency_ms") or 0)
        if latency > 15000:
            failures.append(f"llm latency_ms={latency} > 15000")

    summary = {
        "message_id": message_id,
        "at_me": (received[-1]["payload"].get("at_me") if received else None),
        "mentions": (received[-1]["payload"].get("mentions") if received else None),
        "engine": (web[-1]["payload"].get("engine") if web else None),
        "elapsed_ms": (web[-1]["payload"].get("elapsed_ms") if web else None),
        "sources": (web[-1]["payload"].get("sources") if web else None),
        "direct_read": (web[-1]["payload"].get("direct_read") if web else None),
        "query": (web[-1]["payload"].get("query") if web else None),
        "tool": (tools[-1]["payload"].get("tool") if tools else None),
        "tool_status": (tools[-1]["payload"].get("status") if tools else None),
    }
    print("EVIDENCE " + json.dumps(summary, ensure_ascii=False))
    if failures:
        for failure in failures:
            print("FAIL " + failure)
        return 1
    print("PASS url-direct e2e")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
