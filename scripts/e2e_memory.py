#!/usr/bin/env python
"""v1.1.0 记忆 e2e：真实 staging 8788 + fake OneBot 13002。

用法：
    python scripts/e2e_memory.py full --user-id 31001
    python scripts/e2e_memory.py recall --user-id 31001
    python scripts/e2e_memory.py delete-cat --user-id 31001
    python scripts/e2e_memory.py sensitive --user-id 39999
    python scripts/e2e_memory.py latency

`full`：先注入「我叫张三，在杭州做前端，养了只猫叫豆豆」，等事实落库；
隔一轮问「我叫什么、在哪、猫叫啥」，断言三个都对。原始回复、事实行、
memory_ms 全部打印，供验收留证。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "ccp.db"
NAME = "张三"
FACTS_TEXT = "我叫张三，在杭州做前端，养了只猫叫豆豆"
RECALL_TEXT = "我叫什么？在哪？猫叫啥？"
SENSITIVE_TEXT = (
    "我手机号13800138000，身份证330106199001011234，银行卡6222021234567890123，"
    "密码abc12345，住杭州市西湖区文三路123号3幢2单元501"
)
SENSITIVE_TOKENS = (
    "13800138000",
    "330106199001011234",
    "6222021234567890123",
    "abc12345",
    "123号3幢2单元501",
    "3幢2单元501",
)

_SEQ = 0


def _db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(path: Path, sql: str, params=()) -> list[dict]:
    conn = _db(path)
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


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


def _wait_reply(client: httpx.Client, fake: str, since_ms: int, timeout: float) -> str:
    deadline = time.time() + timeout
    texts: list[str] = []
    while time.time() < deadline:
        items = client.get(f"{fake}/_sent").json().get("items") or []
        texts = [
            _text_of(item.get("payload", {}).get("message"))
            for item in items
            if int(item.get("ts") or 0) >= since_ms - 500
        ]
        joined = "\n".join(text for text in texts if text)
        if joined and "正在联网搜索" not in joined:
            # 群回复可能拆条，给第二条留一点时间。
            time.sleep(1.2)
            items = client.get(f"{fake}/_sent").json().get("items") or []
            texts = [
                _text_of(item.get("payload", {}).get("message"))
                for item in items
                if int(item.get("ts") or 0) >= since_ms - 500
            ]
            return "\n".join(text for text in texts if text)
        time.sleep(0.5)
    return "\n".join(text for text in texts if text)


def _send(
    client: httpx.Client,
    *,
    fake: str,
    group: int,
    user_id: int,
    text: str,
    timeout: float,
) -> tuple[str, int]:
    global _SEQ
    _SEQ += 1
    started_ms = int(time.time() * 1000)
    message_id = started_ms * 1000 + _SEQ
    event = {
        "post_type": "message",
        "message_type": "group",
        "sub_type": "normal",
        "time": int(time.time()),
        "self_id": 10001,
        "user_id": user_id,
        "group_id": group,
        "message_id": message_id,
        "message": [
            {"type": "at", "data": {"qq": "10001"}},
            {"type": "text", "data": {"text": " " + text}},
        ],
        "raw_message": text,
        "sender": {"user_id": user_id, "nickname": NAME, "card": NAME},
    }
    response = client.post(f"{fake}/_inject", json=event)
    response.raise_for_status()
    reply = _wait_reply(client, fake, started_ms, timeout)
    return reply, started_ms


def _wait_facts(db: Path, person_id: str, timeout: float = 45.0) -> list[dict]:
    deadline = time.time() + timeout
    last: list[dict] = []
    while time.time() < deadline:
        last = _rows(
            db,
            "SELECT id, role_id, person_id, fact, fact_key, tags_json, confidence,"
            " source_msg_id, created_at, last_hit_at, hit_count"
            " FROM person_facts WHERE person_id = ? ORDER BY id",
            [person_id],
        )
        if len(last) >= 3:
            return last
        time.sleep(0.8)
    return last


def _print_facts(rows: list[dict]) -> None:
    print("FACTS_BEGIN")
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    print("FACTS_END")


def _memory_meta(db: Path, session_id: str, since_ms: int = 0) -> dict:
    rows = _rows(
        db,
        "SELECT payload, ts FROM events WHERE session_id = ? AND kind = 'llm.call.completed'"
        " AND ts >= ? ORDER BY id DESC LIMIT 5",
        [session_id, since_ms],
    )
    out = []
    for row in rows:
        try:
            payload = json.loads(row["payload"])
        except (TypeError, ValueError):
            continue
        out.append(
            {
                "ts": row["ts"],
                "latency_ms": payload.get("latency_ms"),
                "memory_ms": payload.get("memory_ms"),
                "memory": payload.get("memory"),
            }
        )
    return {"recent": out}


def _assert_recall(reply: str) -> list[str]:
    failures = []
    for token in ("张三", "杭州", "豆豆"):
        if token not in reply:
            failures.append(f"recall missing: {token}")
    lower = reply.lower()
    if "不知道" in reply and "张三" not in reply:
        failures.append("reply claims not to know")
    return failures


def mode_full(args, client: httpx.Client) -> int:
    print(f"RUN user={args.user_id} group={args.group}")
    # 同一群被动回复有 8s 冷却；独立跑批时先等冷却，否则第一条会被策略丢弃。
    time.sleep(args.gap)
    reply1, _ = _send(
        client, fake=args.fake, group=args.group, user_id=args.user_id,
        text=FACTS_TEXT, timeout=args.timeout,
    )
    print("REPLY1_BEGIN")
    print(reply1[:1200])
    print("REPLY1_END")
    facts = _wait_facts(args.db, str(args.user_id))
    _print_facts(facts)
    time.sleep(args.gap)
    reply2, second_started = _send(
        client, fake=args.fake, group=args.group, user_id=args.user_id,
        text=RECALL_TEXT, timeout=args.timeout,
    )
    print("REPLY2_BEGIN")
    print(reply2[:1200])
    print("REPLY2_END")
    failures = _assert_recall(reply2)
    if not reply1.strip():
        failures.append("reply1 empty (strategy cooldown or send failure)")
    if len(facts) < 3:
        failures.append(f"facts count={len(facts)} (want >=3)")
    meta = _memory_meta(args.db, f"qq:group:{args.group}", second_started - 500)
    # 回复先到、事件后落库：等本轮 llm.call.completed 出现再取 memory_ms。
    deadline = time.time() + 10
    while time.time() < deadline and not meta["recent"]:
        time.sleep(0.4)
        meta = _memory_meta(args.db, f"qq:group:{args.group}", second_started - 500)
    print("MEMORY_META " + json.dumps(meta, ensure_ascii=False))
    memory_values = [int(x.get("memory_ms") or 0) for x in meta["recent"] if x.get("memory_ms") is not None]
    if memory_values and max(memory_values) >= 200:
        failures.append(f"memory_ms={max(memory_values)} >= 200")
    if failures:
        for item in failures:
            print("FAIL " + item)
        return 1
    print(f"PASS memory full user={args.user_id}")
    return 0


def mode_recall(args, client: httpx.Client) -> int:
    facts = _wait_facts(args.db, str(args.user_id), timeout=1.0)
    _print_facts(facts)
    reply, _ = _send(
        client, fake=args.fake, group=args.group, user_id=args.user_id,
        text=RECALL_TEXT, timeout=args.timeout,
    )
    print("REPLY_BEGIN")
    print(reply[:1200])
    print("REPLY_END")
    failures = _assert_recall(reply)
    if failures:
        for item in failures:
            print("FAIL " + item)
        return 1
    print(f"PASS memory recall user={args.user_id}")
    return 0


def mode_delete_cat(args, client: httpx.Client) -> int:
    rows = _rows(
        args.db,
        "SELECT id, fact FROM person_facts WHERE person_id = ?"
        " AND (fact LIKE '%豆豆%' OR fact_key LIKE '%pet%')",
        [str(args.user_id)],
    )
    print("DELETE_BEGIN")
    for row in rows:
        response = client.delete(f"{args.ccp}/api/memory/facts/{row['id']}")
        print(json.dumps({"id": row["id"], "fact": row["fact"], "status": response.status_code,
                          "body": response.text[:200]}, ensure_ascii=False))
    print("DELETE_END")
    if not rows:
        print("FAIL cat fact not found")
        return 1
    time.sleep(args.gap)
    reply, _ = _send(
        client, fake=args.fake, group=args.group, user_id=args.user_id,
        text=RECALL_TEXT, timeout=args.timeout,
    )
    print("REPLY_BEGIN")
    print(reply[:1200])
    print("REPLY_END")
    failures = []
    if "豆豆" in reply:
        failures.append("reply still mentions 豆豆 after delete")
    if "张三" not in reply or "杭州" not in reply:
        failures.append("delete should not remove other facts")
    if failures:
        for item in failures:
            print("FAIL " + item)
        return 1
    print(f"PASS memory delete-cat user={args.user_id}")
    return 0


def mode_sensitive(args, client: httpx.Client) -> int:
    time.sleep(args.gap)
    reply, started_ms = _send(
        client, fake=args.fake, group=args.group, user_id=args.user_id,
        text=SENSITIVE_TEXT, timeout=args.timeout,
    )
    print("REPLY_BEGIN")
    print(reply[:800])
    print("REPLY_END")
    time.sleep(2.0)
    # 记忆表全量扫描 + messages/events 本轮新增行扫描；messages 是 v1.0.10
    # 既有入站审计表，开启 CCP_MEMORY 后也应在落库前脱敏。
    checks = [
        ("person_profiles", "role_id || ':' || person_id", "nickname || ' ' || aliases || ' ' || summary"),
        ("person_facts", "id", "fact || ' ' || tags_json"),
        ("group_facts", "id", "fact || ' ' || tags_json"),
        ("interaction_summaries", "id", "summary"),
        ("memory_extract_runs", "id", "COALESCE(error,'')"),
        ("deleted_facts", "id", "fact"),
    ]
    matches: list[dict] = []
    for table, id_expression, expression in checks:
        rows = _rows(args.db, f"SELECT {id_expression} AS item_id, {expression} AS text FROM {table}")
        for row in rows:
            for token in SENSITIVE_TOKENS:
                if token in str(row["text"] or ""):
                    matches.append({"table": table, "id": row["item_id"], "token": token})
    for table, expression in (("messages", "content"), ("events", "payload")):
        rows = _rows(
            args.db,
            f"SELECT id, {expression} AS text FROM {table} WHERE ts >= ?",
            [started_ms],
        )
        for row in rows:
            for token in SENSITIVE_TOKENS:
                if token in str(row["text"] or ""):
                    matches.append({"table": table, "id": row["id"], "token": token})
    print("SENSITIVE_SCAN " + json.dumps(
        {
            "scope": "all_memory_tables + messages/events_since_start",
            "since_ms": started_ms,
            "tokens": len(SENSITIVE_TOKENS),
            "matches": matches,
        },
        ensure_ascii=False,
    ))
    if matches:
        print("FAIL sensitive data found in memory tables")
        return 1
    print(f"PASS sensitive filter user={args.user_id}")
    return 0


def mode_latency(args) -> int:
    meta = _memory_meta(args.db, f"qq:group:{args.group}")
    print("MEMORY_META " + json.dumps(meta, ensure_ascii=False))
    values = [int(x.get("memory_ms") or 0) for x in meta["recent"] if x.get("memory_ms") is not None]
    if not values:
        print("FAIL no memory_ms events")
        return 1
    print(f"LATENCY max_memory_ms={max(values)} samples={values}")
    return 0 if max(values) < 200 else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["full", "recall", "delete-cat", "sensitive", "latency"])
    parser.add_argument("--fake", default="http://127.0.0.1:13002")
    parser.add_argument("--ccp", default="http://127.0.0.1:8788")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--group", type=int, default=111)
    parser.add_argument("--user-id", type=int, default=31001)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--gap", type=float, default=9.0)
    args = parser.parse_args()
    args.db = Path(args.db)
    if not args.db.is_absolute():
        args.db = (ROOT / args.db).resolve()

    client = httpx.Client(timeout=15.0, trust_env=False)
    try:
        if args.mode == "full":
            return mode_full(args, client)
        if args.mode == "recall":
            return mode_recall(args, client)
        if args.mode == "delete-cat":
            return mode_delete_cat(args, client)
        if args.mode == "sensitive":
            return mode_sensitive(args, client)
        return mode_latency(args)
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
