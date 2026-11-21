from __future__ import annotations

import json

from ..db import Database
from ..ids import new_id, now_ms
from ..ingest import Ingest
from ..writer import Writer


class AntirevokeService:
    """Keeps the original text when a bot reports a message recall."""

    def __init__(self, db: Database, writer: Writer, ingest: Ingest) -> None:
        self._db = db
        self._writer = writer
        self._ingest = ingest

    async def handle_recall(self, event: dict) -> None:
        payload = event.get("payload") or {}
        bot_id = event.get("bot_id")
        platform_msg_id = payload.get("platform_msg_id")
        if not bot_id or not platform_msg_id:
            return

        message = await self._db.query_one(
            "SELECT * FROM messages WHERE bot_id = ? AND platform_msg_id = ?",
            [bot_id, platform_msg_id],
        )
        if message is None:
            return
        bot = await self._db.query_one(
            "SELECT antirevoke_enabled FROM bots WHERE id = ?", [bot_id]
        )
        enabled = bool(bot and bot["antirevoke_enabled"])
        status = "archived" if enabled else "ignored"
        now = now_ms()
        await self._writer.sql(
            """
            INSERT OR IGNORE INTO recall_archive
              (ts, bot_id, session_id, platform_msg_id, sender, content, recalled_at, status, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}')
            """,
            [
                message["ts"],
                bot_id,
                message["session_id"],
                platform_msg_id,
                message["sender"],
                message["content"],
                now,
                status,
            ],
        )
        await self._writer.sql(
            "UPDATE messages SET recalled_at = ? WHERE id = ?", [now, message["id"]]
        )
        if enabled:
            await self._ingest.emit(
                [
                    {
                        "ts": now_ms(),
                        "bot_id": bot_id,
                        "platform": event.get("platform"),
                        "kind": "recall.archived",
                        "session_id": message["session_id"],
                        "trace_id": new_id("tr"),
                        "level": "warn",
                        "payload": {
                            "platform_msg_id": platform_msg_id,
                            "sender": message["sender"],
                            "content": message["content"],
                        },
                    }
                ]
            )

    async def list(self, limit: int = 100, bot_id: str | None = None) -> list[dict]:
        sql = """
        SELECT r.*, b.name, b.platform, b.avatar_color
        FROM recall_archive r LEFT JOIN bots b ON b.id = r.bot_id
        """
        params: list = []
        if bot_id:
            sql += " WHERE r.bot_id = ?"
            params.append(bot_id)
        sql += " ORDER BY r.recalled_at DESC LIMIT ?"
        params.append(limit)
        rows = await self._db.query(sql, params)
        for row in rows:
            row["detail"] = json.loads(row["detail"] or "{}")
        return rows

    async def stats(self) -> dict:
        row = await self._db.query_one(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status = 'archived' THEN 1 ELSE 0 END) AS archived,
                   SUM(CASE WHEN status = 'ignored' THEN 1 ELSE 0 END) AS ignored
            FROM recall_archive
            """
        )
        return {
            "total": int(row["total"] or 0) if row else 0,
            "archived": int(row["archived"] or 0) if row else 0,
            "ignored": int(row["ignored"] or 0) if row else 0,
        }
