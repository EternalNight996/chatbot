"""效果看板：从事件与消息表聚合近 N 天数据。"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict


def _parse(payload) -> dict:
    if isinstance(payload, dict):
        return payload
    try:
        return json.loads(payload or "{}")
    except (TypeError, ValueError):
        return {}


async def build(db, days: int = 7) -> dict:
    now = time.time()
    since_ms = int((now - days * 86400) * 1000)
    rows = await db.query(
        "SELECT ts, kind, session_id, payload FROM events WHERE ts >= ? ORDER BY ts DESC LIMIT 20000",
        [since_ms],
    )
    by_day = defaultdict(lambda: Counter())
    strategies = Counter()
    models = Counter()
    latency = []
    sessions = Counter()
    total = Counter()

    for row in rows:
        kind = str(row.get("kind") or "")
        ts = int(row.get("ts") or 0)
        day = time.strftime("%m-%d", time.localtime(ts / 1000))
        payload = _parse(row.get("payload"))
        total[kind] += 1
        if kind == "message.received":
            by_day[day]["in"] += 1
            sid = str(row.get("session_id") or "")
            if sid:
                sessions[sid] += 1
        elif kind == "message.sent":
            by_day[day]["out"] += 1
        elif kind == "strategy.hit":
            strategies[str(payload.get("strategy") or "?")] += 1
        elif kind == "llm.call.completed":
            meta = payload.get("meta") or {}
            models[str(meta.get("response_model") or payload.get("model") or "?")] += 1
            try:
                latency.append(int(payload.get("latency_ms") or 0))
            except (TypeError, ValueError):
                pass
        elif kind == "announce.sent":
            by_day[day]["announce"] += 1

    days_sorted = sorted(by_day.keys())
    return {
        "days": days,
        "totals": {
            "received": total.get("message.received", 0),
            "sent": total.get("message.sent", 0),
            "llm_calls": total.get("llm.call.completed", 0),
            "strategy_hits": total.get("strategy.hit", 0),
            "announcements": total.get("announce.sent", 0),
            "avg_latency_ms": int(sum(latency) / len(latency)) if latency else 0,
        },
        "daily": [
            {"day": d, "in": by_day[d]["in"], "out": by_day[d]["out"], "announce": by_day[d]["announce"]}
            for d in days_sorted
        ],
        "strategies": [{"id": k, "count": v} for k, v in strategies.most_common(8)],
        "models": [{"model": k, "count": v} for k, v in models.most_common(6)],
        "top_sessions": [{"session_id": k, "count": v} for k, v in sessions.most_common(5)],
    }
