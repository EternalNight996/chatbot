from __future__ import annotations

import json

from ..db import Database
from ..ids import now_ms

MAX_LATENCY_SAMPLE = 5000


def _parse_event(row: dict) -> dict:
    event = dict(row)
    try:
        event["payload"] = json.loads(event.get("payload") or "{}")
    except json.JSONDecodeError:
        event["payload"] = {"_raw": event.get("payload")}
    return event


class ObserveService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def events(
        self,
        *,
        bot_id: str | None = None,
        kinds: list[str] | None = None,
        level: str | None = None,
        since_id: int | None = None,
        session_id: str | None = None,
        limit: int = 200,
    ) -> tuple[list[dict], int]:
        where: list[str] = []
        params: list = []
        if bot_id:
            where.append("bot_id = ?")
            params.append(bot_id)
        if kinds:
            where.append("(" + " OR ".join("kind LIKE ?" for _ in kinds) + ")")
            params.extend(f"{k}%" for k in kinds)
        if level:
            where.append("level = ?")
            params.append(level)
        if since_id is not None:
            where.append("id > ?")
            params.append(since_id)
        if session_id:
            where.append("session_id = ?")
            params.append(session_id)

        clause = (" WHERE " + " AND ".join(where)) if where else ""
        if since_id is not None:
            sql = f"SELECT * FROM events{clause} ORDER BY id ASC LIMIT ?"
            rows = await self._db.query(sql, [*params, limit])
        else:
            sql = f"SELECT * FROM events{clause} ORDER BY id DESC LIMIT ?"
            rows = await self._db.query(sql, [*params, limit])
            rows.reverse()
        items = [_parse_event(r) for r in rows]
        cursor = items[-1]["id"] if items else (since_id or 0)
        return items, cursor

    async def trace(self, trace_id: str) -> list[dict]:
        rows = await self._db.query(
            "SELECT * FROM events WHERE trace_id = ? ORDER BY id ASC LIMIT 500", [trace_id]
        )
        return [_parse_event(r) for r in rows]

    async def metrics(self, window_min: int = 15, bucket_min: int = 1) -> dict:
        window_min = max(1, min(window_min, 24 * 60))
        bucket_min = max(1, min(bucket_min, window_min))
        now = now_ms()
        bucket_ms = bucket_min * 60_000
        start = now - window_min * 60_000
        rows = await self._db.query(
            """
            SELECT (ts / ?) * ? AS bucket,
                   COUNT(*) AS events,
                   SUM(CASE WHEN level = 'error' THEN 1 ELSE 0 END) AS errors,
                   SUM(CASE WHEN kind = 'llm.call.completed' THEN 1 ELSE 0 END) AS llm_calls,
                   AVG(CASE WHEN kind = 'llm.call.completed'
                            THEN json_extract(payload, '$.latency_ms') END) AS avg_latency_ms,
                   SUM(CASE WHEN kind = 'llm.call.completed'
                            THEN COALESCE(json_extract(payload, '$.tokens_in'), 0) ELSE 0 END) AS tokens_in,
                   SUM(CASE WHEN kind = 'llm.call.completed'
                            THEN COALESCE(json_extract(payload, '$.tokens_out'), 0) ELSE 0 END) AS tokens_out
            FROM events
            WHERE ts >= ?
            GROUP BY bucket
            ORDER BY bucket
            """,
            [bucket_ms, bucket_ms, start],
        )
        found = {int(r["bucket"]): r for r in rows}
        aligned_start = (start // bucket_ms) * bucket_ms
        points = []
        ts = aligned_start
        while ts <= now:
            row = found.get(ts)
            points.append(
                {
                    "ts": ts,
                    "events": int(row["events"]) if row else 0,
                    "errors": int(row["errors"] or 0) if row else 0,
                    "llm_calls": int(row["llm_calls"] or 0) if row else 0,
                    "avg_latency_ms": row["avg_latency_ms"] if row else None,
                    "tokens_in": int(row["tokens_in"] or 0) if row else 0,
                    "tokens_out": int(row["tokens_out"] or 0) if row else 0,
                }
            )
            ts += bucket_ms
        return {
            "window_min": window_min,
            "bucket_ms": bucket_ms,
            "points": points,
            "overview": await self._overview(start, now),
        }

    async def _overview(self, start: int, now: int) -> dict:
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
              (SELECT COALESCE(SUM(json_extract(payload, '$.tokens_in')), 0)
                 + COALESCE(SUM(json_extract(payload, '$.tokens_out')), 0)
               FROM events WHERE kind = 'llm.call.completed' AND ts >= ?) AS tokens_5m
            """,
            [now - 60_000, now - 300_000, now - 300_000, now - 300_000, now - 300_000],
        )
        latencies = await self._db.query(
            "SELECT json_extract(payload, '$.latency_ms') AS l FROM events"
            " WHERE kind = 'llm.call.completed' AND ts >= ? AND l IS NOT NULL LIMIT ?",
            [now - 300_000, MAX_LATENCY_SAMPLE],
        )
        values = sorted(float(r["l"]) for r in latencies if r["l"] is not None)
        p95 = values[min(len(values) - 1, int(len(values) * 0.95))] if values else None
        out = dict(row or {})
        out["p95_latency_ms_5m"] = p95
        out["server_time"] = now
        return out
