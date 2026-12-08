from __future__ import annotations

import json
from typing import Awaitable, Callable

from .bus import EventBus
from .writer import Writer

RecallHandler = Callable[[dict], Awaitable[None]]
MessageHandler = Callable[[dict], Awaitable[None]]


class Ingest:
    """Normalizes adapter output, persists it, then publishes after commit.

    Also keeps the raw message rows needed by anti-revoke: a recall event is
    only useful if we still have the text that was recalled.
    """

    def __init__(self, writer: Writer, bus: EventBus) -> None:
        self._writer = writer
        self._bus = bus
        self.on_recall: RecallHandler | None = None
        self.on_message: MessageHandler | None = None
        # CCP_MEMORY=1 时由 app 注入敏感脱敏函数，入站落库前替换手机号/证件/密码等。
        self.redactor: Callable[[str], str] | None = None

    async def emit(self, events: list[dict]) -> list[dict]:
        events = self._redact(events)
        events = await self._drop_duplicates(events)
        stored = await self._writer.events(events, on_commit=self._publish)
        for event in stored:
            if event["kind"] == "message.received":
                await self._persist_message(event)
        if self.on_message is not None:
            for event in stored:
                if event["kind"] == "message.received":
                    await self.on_message(event)
        if self.on_recall is not None:
            for event in stored:
                if event["kind"] == "message.recalled":
                    await self.on_recall(event)
        return stored

    def _redact(self, events: list[dict]) -> list[dict]:
        if self.redactor is None:
            return events
        out: list[dict] = []
        for event in events:
            if event.get("kind") != "message.received":
                out.append(event)
                continue
            payload = dict(event.get("payload") or {})
            text = str(payload.get("text") or "")
            if not text:
                out.append(event)
                continue
            cleaned = self.redactor(text)
            if cleaned == text:
                out.append(event)
                continue
            payload["text"] = cleaned
            payload["redacted"] = True
            out.append({**event, "payload": payload})
        return out

    async def _drop_duplicates(self, events: list[dict]) -> list[dict]:
        """按 (bot_id, platform_msg_id) 丢弃重复入站消息（协议端重连会重发）。"""
        db = getattr(self._writer, "_db", None)
        if db is None:
            return events
        out: list[dict] = []
        for event in events:
            if event.get("kind") != "message.received":
                out.append(event)
                continue
            payload = event.get("payload") or {}
            pmid = payload.get("platform_msg_id")
            bot_id = event.get("bot_id")
            if not pmid or not bot_id:
                out.append(event)
                continue
            # WeChat local_id 按会话独立编号，跨会话会重复；必须带 session_id。
            row = await db.query_one(
                "SELECT 1 FROM messages WHERE bot_id = ? AND session_id = ? AND platform_msg_id = ?",
                [bot_id, str(event.get("session_id") or ""), str(pmid)],
            )
            if row:
                continue
            out.append(event)
        return out

    def _publish(self, stored: list[dict]) -> None:
        for event in stored:
            self._bus.publish(event)

    async def _persist_message(self, event: dict) -> None:
        payload = event.get("payload") or {}
        platform_msg_id = payload.get("platform_msg_id")
        if not platform_msg_id or not event.get("bot_id"):
            return
        user = payload.get("user") or {}
        meta = {"chat": payload.get("chat", {})}
        if self.redactor is not None:
            # 只有记忆开启时才写入 user_id，关闭时 meta 结构与 v1.0.10 一致。
            meta["user_id"] = str(user.get("id") or "")
        await self._writer.sql(
            """
            INSERT OR IGNORE INTO messages
              (bot_id, session_id, platform_msg_id, role, sender, content, content_type, ts, meta)
            VALUES (?, ?, ?, 'user', ?, ?, 'text', ?, ?)
            """,
            [
                event["bot_id"],
                event.get("session_id"),
                platform_msg_id,
                user.get("name"),
                payload.get("text", ""),
                event["ts"],
                json.dumps(meta, ensure_ascii=False),
            ],
        )