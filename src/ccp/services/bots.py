from __future__ import annotations

import json

from ..db import Database
from ..ids import new_id, now_ms
from ..ingest import Ingest
from ..writer import Writer
from .memory import MemoryService, RevisionConflict

PLATFORM_META = {
    "qq": {"name": "QQ", "color": "#12B7F5"},
    "wechat": {"name": "微信", "color": "#07C160"},
    "wecom": {"name": "企业微信", "color": "#2F7DFF"},
    "feishu": {"name": "飞书", "color": "#3370FF"},
    "telegram": {"name": "Telegram", "color": "#229ED9"},
    "discord": {"name": "Discord", "color": "#5865F2"},
}

ALL_CAPABILITIES = [
    "message.send",
    "session.read",
    "config.update",
    "memory.read",
    "memory.write",
    "task.schedule",
    "prompt.set",
    "bot.reload",
]

PERSONA_KIND = "persona"
PERSONA_KEY = "persona"

# 官方通道密钥只落库，绝不随 BotOut 返回（日志同样不打印）。
_SECRET_CONFIG_KEYS = ("app_secret", "client_secret")


def _public_config(row: dict) -> dict:
    raw = (row or {}).get("config") or "{}"
    try:
        cfg = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    redacted = False
    for key in _SECRET_CONFIG_KEYS:
        if key in cfg:
            cfg.pop(key)
            redacted = True
    if (row or {}).get("transport") == "official" and "secret" in cfg:
        cfg.pop("secret")
        redacted = True
    if redacted:
        cfg["has_secret"] = True
    return cfg


class BotService:
    def __init__(self, db: Database, writer: Writer, ingest: Ingest, memory: MemoryService) -> None:
        self._db = db
        self._writer = writer
        self._ingest = ingest
        self._memory = memory

    async def create(
        self,
        *,
        platform: str,
        name: str,
        title: str = "",
        persona: str = "",
        tags: list[str] | None = None,
        antirevoke_enabled: bool = True,
        work_state: str = "working",
        transport: str = "mock",
        endpoint: str | None = None,
        config: dict | None = None,
        mode: str = "official",
        actor: str = "human",
    ) -> dict:
        if platform not in PLATFORM_META:
            raise ValueError(f"unsupported_platform: {platform}")
        name = name.strip()
        if not name:
            raise ValueError("name_required")

        bot_id = new_id("bot")
        now = now_ms()
        color = PLATFORM_META[platform]["color"]
        adapter_name = {"onebot": "onebot", "official": "official"}.get(transport, "mock")
        await self._writer.sql(
            """
            INSERT INTO bots
              (id, name, platform, adapter, transport, endpoint, status, title, work_state,
               antirevoke_enabled, avatar_color, tags, config, description, last_seen_at, created_at, updated_at, mode)
            VALUES (?, ?, ?, ?, ?, ?, 'online', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                bot_id,
                name,
                platform,
                adapter_name,
                transport,
                endpoint,
                title,
                work_state,
                1 if antirevoke_enabled else 0,
                color,
                json.dumps(tags or [], ensure_ascii=False),
                json.dumps(config or {}, ensure_ascii=False),
                persona,
                now,
                now,
                now,
                mode,
            ],
        )
        for capability in ALL_CAPABILITIES:
            await self._writer.sql(
                "INSERT OR IGNORE INTO bot_capabilities (bot_id, capability, supported, source, detail, probed_at)"
                " VALUES (?, ?, 1, 'probe', '{}', ?)",
                [bot_id, capability, now],
            )
        await self._writer.sql(
            "INSERT INTO health_checks (bot_id, ts, ok, latency_ms, detail) VALUES (?, ?, 1, 18, '{}')",
            [bot_id, now],
        )

        if persona:
            await self._memory.set(
                bot_id,
                PERSONA_KIND,
                PERSONA_KEY,
                {"text": persona},
                source="human",
                author=actor,
                comment="initial persona",
            )

        await self._ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": bot_id,
                    "platform": platform,
                    "kind": "bot.created",
                    "session_id": None,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {"name": name, "title": title, "platform": platform},
                }
            ]
        )
        bot = await self.get(bot_id)
        assert bot is not None
        return bot

    async def get(self, bot_id: str) -> dict | None:
        row = await self._db.query_one("SELECT * FROM bots WHERE id = ?", [bot_id])
        if row is None:
            return None
        persona = await self._memory.get(bot_id, PERSONA_KIND, PERSONA_KEY)
        return await self._shape(row, persona)

    async def list(self) -> list[dict]:
        rows = await self._db.query("SELECT * FROM bots ORDER BY created_at ASC, name ASC")
        out = []
        for row in rows:
            persona = await self._memory.get(row["id"], PERSONA_KIND, PERSONA_KEY)
            out.append(await self._shape(row, persona))
        return out

    async def _shape(self, row: dict, persona: dict | None) -> dict:
        caps = await self._db.query(
            "SELECT capability, supported, source FROM bot_capabilities WHERE bot_id = ? ORDER BY capability",
            [row["id"]],
        )
        now = now_ms()
        stats = await self._db.query_one(
            """
            SELECT
              (SELECT COUNT(*) FROM events WHERE bot_id = ? AND ts >= ?) AS events_1m,
              (SELECT COUNT(*) FROM events WHERE bot_id = ? AND level = 'error' AND ts >= ?) AS errors_5m,
              (SELECT MAX(ts) FROM events WHERE bot_id = ?) AS last_event_at
            """,
            [row["id"], now - 60_000, row["id"], now - 300_000, row["id"]],
        ) or {}
        tags = row.get("tags") or "[]"
        try:
            row["tags"] = json.loads(tags)
        except json.JSONDecodeError:
            row["tags"] = []
        return {
            "id": row["id"],
            "name": row["name"],
            "platform": row["platform"],
            "platform_name": PLATFORM_META.get(row["platform"], {}).get("name", row["platform"]),
            "adapter": row["adapter"],
            "transport": row["transport"],
            "status": row["status"],
            "title": row["title"] or "",
            "work_state": row["work_state"] or "working",
            "antirevoke_enabled": bool(row["antirevoke_enabled"]),
            "avatar_color": row["avatar_color"] or PLATFORM_META.get(row["platform"], {}).get("color", "#666"),
            "tags": row["tags"],
            "config": _public_config(row),
            "description": row["description"] or "",
            "duty": row["duty"] or "",
            "duty_since": row["duty_since"],
            "mode": row["mode"] or "official",
            "last_seen_at": row["last_seen_at"],
            "created_at": row["created_at"],
            "persona": (persona or {}).get("content", {}).get("text", ""),
            "persona_revision": (persona or {}).get("revision", 0),
            "capabilities": [
                {"capability": c["capability"], "supported": bool(c["supported"]), "source": c["source"]}
                for c in caps
            ],
            "stats": {
                "events_1m": int(stats.get("events_1m") or 0),
                "errors_5m": int(stats.get("errors_5m") or 0),
                "last_event_at": stats.get("last_event_at"),
            },
        }

    async def update(self, bot_id: str, patch: dict) -> dict:
        bot = await self.get(bot_id)
        if bot is None:
            raise KeyError("bot_not_found")
        fields: list[str] = []
        params: list = []
        if "name" in patch and patch["name"]:
            fields.append("name = ?")
            params.append(str(patch["name"]).strip())
        if "title" in patch:
            fields.append("title = ?")
            params.append(str(patch["title"]).strip())
        if "tags" in patch:
            import json as _json
            fields.append("tags = ?")
            params.append(_json.dumps(patch["tags"] or [], ensure_ascii=False))
        if "antirevoke_enabled" in patch:
            fields.append("antirevoke_enabled = ?")
            params.append(1 if patch["antirevoke_enabled"] else 0)
        if "mode" in patch and patch["mode"]:
            fields.append("mode = ?")
            params.append(str(patch["mode"]))
        if "duty" in patch:
            fields.append("duty = ?")
            params.append(str(patch["duty"] or "").strip())
            fields.append("duty_since = ?")
            params.append(patch.get("duty_since") or now_ms())
        if "mode" in patch:
            fields.append("mode = ?")
            params.append(str(patch["mode"]))
        if "config" in patch and isinstance(patch["config"], dict):
            import json as _json2

            incoming = dict(patch["config"])
            incoming.pop("has_secret", None)
            raw_row = await self._db.query_one(
                "SELECT config, transport FROM bots WHERE id = ?", [bot_id]
            )
            try:
                existing = json.loads((raw_row or {}).get("config") or "{}")
            except json.JSONDecodeError:
                existing = {}
            if not isinstance(existing, dict):
                existing = {}
            transport = str((raw_row or {}).get("transport") or bot.get("transport") or "")
            if transport == "official" and not incoming.get("app_id") and existing.get("app_id"):
                # UI 拿到的是脱敏 config；回写时不能把 app_id 丢掉。
                incoming["app_id"] = existing["app_id"]
            for key in (*_SECRET_CONFIG_KEYS, "secret"):
                if str(incoming.get(key) or "").strip() or not existing.get(key):
                    continue
                if transport == "official" or key in _SECRET_CONFIG_KEYS:
                    incoming[key] = existing[key]
            fields.append("config = ?")
            params.append(_json2.dumps(incoming, ensure_ascii=False))
        if fields:
            params.extend([now_ms(), bot_id])
            await self._writer.sql(
                f"UPDATE bots SET {', '.join(fields)}, updated_at = ? WHERE id = ?", params
            )
        updated = await self.get(bot_id)
        assert updated is not None
        return updated

    async def delete(self, bot_id: str) -> None:
        """删除员工（级联清理能力/消息/健康检查）。"""
        bot = await self.get(bot_id)
        if bot is None:
            raise KeyError("bot_not_found")
        await self._writer.sql("DELETE FROM bots WHERE id = ?", [bot_id])
        await self._ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": bot_id,
                    "platform": bot.get("platform") or "system",
                    "kind": "bot.deleted",
                    "session_id": None,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {"name": bot.get("name")},
                }
            ]
        )

    async def count_dream(self) -> int:
        row = await self._db.query_one("SELECT COUNT(*) AS n FROM bots WHERE mode = 'dream'")
        return int((row or {}).get("n") or 0)

    async def touch(self, bot_id: str, status: str | None = None, *, source: str = "onebot") -> None:
        """Update last_seen_at and optionally flip online/offline, emitting only on change."""
        row = await self._db.query_one("SELECT status FROM bots WHERE id = ?", [bot_id])
        if row is None:
            return
        now = now_ms()
        next_status = status or row["status"]
        await self._writer.sql(
            "UPDATE bots SET last_seen_at = ?, status = ?, updated_at = ? WHERE id = ?",
            [now, next_status, now, bot_id],
        )
        if status is not None and status != row["status"]:
            await self._ingest.emit(
                [
                    {
                        "ts": now,
                        "bot_id": bot_id,
                        "platform": "qq",
                        "kind": "bot.status",
                        "session_id": None,
                        "trace_id": new_id("tr"),
                        "level": "info",
                        "payload": {"from": row["status"], "to": status, "source": source},
                    }
                ]
            )

    async def set_work(self, bot_id: str, enabled: bool, *, source: str = "human") -> dict:
        bot = await self.get(bot_id)
        if bot is None:
            raise KeyError("bot_not_found")
        state = "working" if enabled else "paused"
        await self._writer.sql(
            "UPDATE bots SET work_state = ?, updated_at = ? WHERE id = ?",
            [state, now_ms(), bot_id],
        )
        await self._ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": bot_id,
                    "platform": bot["platform"],
                    "kind": "bot.work_state",
                    "session_id": None,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {"work_state": state, "source": source},
                }
            ]
        )
        updated = await self.get(bot_id)
        assert updated is not None
        return updated

    async def set_persona(self, bot_id: str, text: str, *, base_revision: int | None = None, source: str = "human") -> dict:
        bot = await self.get(bot_id)
        if bot is None:
            raise KeyError("bot_not_found")
        result = await self._memory.set(
            bot_id,
            PERSONA_KIND,
            PERSONA_KEY,
            {"text": text},
            base_revision=base_revision,
            source=source,
            comment="persona update",
        )
        await self._writer.sql(
            "UPDATE bots SET updated_at = ? WHERE id = ?", [now_ms(), bot_id]
        )
        await self._ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": bot_id,
                    "platform": bot["platform"],
                    "kind": "memory.written",
                    "session_id": None,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {"kind": PERSONA_KIND, "key": PERSONA_KEY, "revision": result["revision"], "source": source},
                }
            ]
        )
        return result

    async def set_antirevoke(self, bot_id: str, enabled: bool) -> dict:
        bot = await self.get(bot_id)
        if bot is None:
            raise KeyError("bot_not_found")
        await self._writer.sql(
            "UPDATE bots SET antirevoke_enabled = ?, updated_at = ? WHERE id = ?",
            [1 if enabled else 0, now_ms(), bot_id],
        )
        updated = await self.get(bot_id)
        assert updated is not None
        return updated