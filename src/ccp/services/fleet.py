from __future__ import annotations

import json
from collections import defaultdict

from ..db import Database
from ..ids import now_ms

BOT_SELECT = """
SELECT b.*,
       (SELECT COUNT(*) FROM events e WHERE e.bot_id = b.id AND e.ts >= ?) AS events_1m,
       (SELECT COUNT(*) FROM events e WHERE e.bot_id = b.id AND e.level = 'error' AND e.ts >= ?) AS errors_5m,
       (SELECT MAX(e.ts) FROM events e WHERE e.bot_id = b.id) AS last_event_at
FROM bots b
"""


def _shape_bot(row: dict, caps: list[dict]) -> dict:
    bot = dict(row)
    try:
        bot["tags"] = json.loads(bot.get("tags") or "[]")
    except json.JSONDecodeError:
        bot["tags"] = []
    bot["has_credential"] = bool(bot.pop("credential_ref", None))
    bot.pop("config", None)
    bot["capabilities"] = [
        {"capability": c["capability"], "supported": bool(c["supported"]), "source": c["source"]}
        for c in caps
    ]
    bot["stats"] = {
        "events_1m": bot.pop("events_1m", 0) or 0,
        "errors_5m": bot.pop("errors_5m", 0) or 0,
        "last_event_at": bot.pop("last_event_at", None),
    }
    return bot


class FleetService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def list_bots(
        self,
        platform: str | None = None,
        status: str | None = None,
        tag: str | None = None,
    ) -> list[dict]:
        now = now_ms()
        sql = BOT_SELECT
        params: list = [now - 60_000, now - 300_000]
        if platform:
            sql += " WHERE b.platform = ?"
            params.append(platform)
        elif status or tag:
            sql += " WHERE 1 = 1"
        if status:
            sql += " AND b.status = ?"
            params.append(status)
        if tag:
            sql += " AND b.tags LIKE ?"
            params.append(f'%"{tag}"%')
        sql += " ORDER BY b.name"

        rows = await self._db.query(sql, params)
        caps = await self._db.query("SELECT * FROM bot_capabilities ORDER BY capability")
        by_bot: dict[str, list[dict]] = defaultdict(list)
        for cap in caps:
            by_bot[cap["bot_id"]].append(cap)
        return [_shape_bot(row, by_bot[row["id"]]) for row in rows]

    async def get_bot(self, bot_id: str) -> dict | None:
        now = now_ms()
        row = await self._db.query_one(BOT_SELECT + " WHERE b.id = ?", [now - 60_000, now - 300_000, bot_id])
        if row is None:
            return None
        caps = await self._db.query(
            "SELECT * FROM bot_capabilities WHERE bot_id = ? ORDER BY capability", [bot_id]
        )
        return _shape_bot(row, caps)

    async def health(self, bot_id: str | None = None) -> list[dict]:
        sql = """
        SELECT b.id AS bot_id, b.status,
               h.ok, h.latency_ms, h.ts AS checked_at
        FROM bots b
        LEFT JOIN (
            SELECT bot_id, ok, latency_ms, ts,
                   ROW_NUMBER() OVER (PARTITION BY bot_id ORDER BY ts DESC) AS rn
            FROM health_checks
        ) h ON h.bot_id = b.id AND h.rn = 1
        """
        params: list = []
        if bot_id:
            sql += " WHERE b.id = ?"
            params.append(bot_id)
        sql += " ORDER BY b.name"
        rows = await self._db.query(sql, params)
        for row in rows:
            row["ok"] = None if row["ok"] is None else bool(row["ok"])
        return rows

    async def overview(self) -> dict:
        now = now_ms()
        row = await self._db.query_one(
            """
            SELECT
              (SELECT COUNT(*) FROM bots) AS bots_total,
              (SELECT COUNT(*) FROM bots WHERE status = 'online') AS bots_online,
              (SELECT COUNT(*) FROM events WHERE ts >= ?) AS events_1m,
              (SELECT COUNT(*) FROM events WHERE level = 'error' AND ts >= ?) AS errors_5m,
              (SELECT COUNT(*) FROM events WHERE kind = 'llm.call.completed' AND ts >= ?) AS llm_calls_5m,
              (SELECT AVG(json_extract(payload, '$.latency_ms')) FROM events
                 WHERE kind = 'llm.call.completed' AND ts >= ?) AS avg_latency_ms_5m,
              (SELECT COALESCE(SUM(json_extract(payload, '$.tokens_in')), 0) FROM events
                 WHERE kind = 'llm.call.completed' AND ts >= ?)
              + (SELECT COALESCE(SUM(json_extract(payload, '$.tokens_out')), 0) FROM events
                 WHERE kind = 'llm.call.completed' AND ts >= ?) AS tokens_5m
            """,
            [now - 60_000, now - 300_000, now - 300_000, now - 300_000, now - 300_000, now - 300_000],
        )
        latencies = await self._db.query(
            "SELECT json_extract(payload, '$.latency_ms') AS l FROM events"
            " WHERE kind = 'llm.call.completed' AND ts >= ? AND l IS NOT NULL LIMIT 5000",
            [now - 300_000],
        )
        values = sorted(float(r["l"]) for r in latencies if r["l"] is not None)
        p95 = values[min(len(values) - 1, int(len(values) * 0.95))] if values else None
        out = dict(row or {})
        out["p95_latency_ms_5m"] = p95
        out["server_time"] = now
        return out
