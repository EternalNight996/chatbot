from __future__ import annotations

import json

from ..db import Database
from ..ids import new_id, now_ms
from ..writer import Writer


class RevisionConflict(Exception):
    def __init__(self, current: int) -> None:
        super().__init__(f"revision_conflict: current={current}")
        self.current = current


def _content(raw: str) -> dict:
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {"value": value}
    except json.JSONDecodeError:
        return {"text": raw}


class MemoryService:
    """Scoped, versioned memory.

    Every write appends an immutable revision; the pointer moves forward.
    Concurrent writers are rejected by UNIQUE(memory_id, revision) and a
    caller-supplied base_revision.
    """

    def __init__(self, db: Database, writer: Writer) -> None:
        self._db = db
        self._writer = writer

    async def get(self, bot_id: str, kind: str, key: str, *, scope_type: str = "bot", scope_key: str = "") -> dict | None:
        row = await self._db.query_one(
            """
            SELECT m.id, m.current_revision, r.content, r.created_at
            FROM memories m
            LEFT JOIN memory_revisions r ON r.memory_id = m.id AND r.revision = m.current_revision
            WHERE m.bot_id = ? AND m.scope_type = ? AND m.scope_key = ? AND m.kind = ? AND m.key = ?
            """,
            [bot_id, scope_type, scope_key, kind, key],
        )
        if row is None:
            return None
        return {
            "revision": row["current_revision"],
            "content": _content(row["content"] or "{}"),
            "updated_at": row["created_at"],
        }

    async def set(
        self,
        bot_id: str,
        kind: str,
        key: str,
        content: dict,
        *,
        scope_type: str = "bot",
        scope_key: str = "",
        op: str = "replace",
        base_revision: int | None = None,
        source: str = "human",
        author: str | None = None,
        comment: str | None = None,
    ) -> dict:
        now = now_ms()
        current = await self.get(bot_id, kind, key, scope_type=scope_type, scope_key=scope_key)
        revision = 0 if current is None else int(current["revision"] or 0)
        if base_revision is not None and base_revision != revision:
            raise RevisionConflict(revision)

        memory_id = f"mem_{bot_id}_{kind}_{key}"
        next_revision = revision + 1
        await self._writer.sql(
            """
            INSERT OR IGNORE INTO memories
              (id, bot_id, scope_type, scope_key, kind, key, current_revision, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            [memory_id, bot_id, scope_type, scope_key, kind, key, now, now],
        )
        try:
            await self._writer.sql(
                """
                INSERT INTO memory_revisions
                  (id, memory_id, revision, op, content, base_revision, source, author, comment, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    new_id("rev"),
                    memory_id,
                    next_revision,
                    op,
                    json.dumps(content, ensure_ascii=False, separators=(",", ":")),
                    revision,
                    source,
                    author,
                    comment,
                    now,
                ],
            )
        except Exception as exc:  # UNIQUE(memory_id, revision) -> lost race
            latest = await self.get(bot_id, kind, key, scope_type=scope_type, scope_key=scope_key)
            raise RevisionConflict(int(latest["revision"]) if latest else 0) from exc

        await self._writer.sql(
            "UPDATE memories SET current_revision = ?, updated_at = ? WHERE id = ?",
            [next_revision, now, memory_id],
        )
        return {"revision": next_revision, "content": content, "updated_at": now}

    async def history(self, bot_id: str, kind: str, key: str, limit: int = 20) -> list[dict]:
        rows = await self._db.query(
            """
            SELECT r.revision, r.op, r.content, r.source, r.author, r.created_at
            FROM memory_revisions r
            JOIN memories m ON m.id = r.memory_id
            WHERE m.bot_id = ? AND m.kind = ? AND m.key = ?
            ORDER BY r.revision DESC LIMIT ?
            """,
            [bot_id, kind, key, limit],
        )
        for row in rows:
            row["content"] = _content(row["content"])
        return rows
