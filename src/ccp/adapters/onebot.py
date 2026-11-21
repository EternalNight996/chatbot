from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from ..db import Database
from ..ids import new_id, now_ms
from ..ingest import Ingest
from ..services.bots import BotService
from .base import Adapter

logger = logging.getLogger(__name__)


def _message_id(data: Any) -> Any:
    """OneBot 回执里的 message_id，兼容 data 包一层或平铺两种返回。"""
    if not isinstance(data, dict):
        return None
    inner = data.get("data")
    if isinstance(inner, dict) and inner.get("message_id") is not None:
        return inner.get("message_id")
    if data.get("message_id") is not None:
        return data.get("message_id")
    return None


def _mentions(message: Any) -> list[str]:
    if not isinstance(message, list):
        return []
    found: list[str] = []
    for segment in message:
        if isinstance(segment, dict) and segment.get("type") == "at":
            qq = str((segment.get("data") or {}).get("qq") or "")
            if qq:
                found.append(qq)
    return found


def _text_of(message: Any) -> str:
    if isinstance(message, str):
        return message
    if isinstance(message, list):
        parts = []
        for segment in message:
            if not isinstance(segment, dict):
                continue
            if segment.get("type") == "text":
                data = segment.get("data") or {}
                parts.append(str(data.get("text") or ""))
        return "".join(parts)
    return ""


class OneBotAdapter(Adapter):
    """OneBot v11 (NapCat / Lagrange / LLOneBot) HTTP adapter.

    Inbound: an OneBot implementation POSTs events to /api/onebot/event.
    Outbound: this adapter calls {base_url}/send_group_msg and /send_private_msg.
    """

    name = "onebot"

    def __init__(
        self,
        ingest: Ingest,
        db: Database,
        bots: BotService,
        base_url: str,
        token: str = "",
        *,
        timeout: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._ingest = ingest
        self._db = db
        self._bots = bots
        self._base = base_url.rstrip("/")
        self._token = token
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def start(self) -> None:
        logger.info("onebot adapter ready (base=%s)", self._base)

    async def stop(self) -> None:
        try:
            await self._client.aclose()
        except Exception:  # pragma: no cover - defensive
            pass

    # ------------------------------------------------------------- inbound
    async def _resolve_bot(self, self_id: Any) -> dict | None:
        rows = await self._db.query(
            "SELECT id, name, platform, transport, config, work_state FROM bots WHERE transport = 'onebot'"
        )
        for row in rows:
            try:
                config = json.loads(row.get("config") or "{}")
            except json.JSONDecodeError:
                config = {}
            if str(config.get("self_id") or "") == str(self_id):
                return row
        return rows[0] if rows else None

    async def handle_event(self, payload: dict) -> dict:
        post_type = payload.get("post_type")
        self_id = payload.get("self_id")
        bot = await self._resolve_bot(self_id)
        if bot is None:
            return {"ok": False, "reason": "no_onebot_bot"}

        if post_type == "message" and payload.get("message_type") in {"group", "private"}:
            if (bot.get("work_state") or "working") == "paused":
                return {"ok": True, "skipped": "paused"}
            text = _text_of(payload.get("message")) or str(payload.get("raw_message") or "")
            if not text.strip():
                return {"ok": True, "skipped": "non_text"}
            message_type = payload["message_type"]
            sender = payload.get("sender") or {}
            user_id = payload.get("user_id")
            mentions = _mentions(payload.get("message"))
            at_me = str(self_id) in mentions
            if message_type == "group":
                group_id = payload.get("group_id")
                session_id = f"qq:group:{group_id}"
                chat = {"type": "group", "name": str(group_id)}
            else:
                session_id = f"qq:private:{user_id}"
                chat = {"type": "private"}
            await self._ingest.emit(
                [
                    {
                        "ts": int(payload.get("time") or 0) * 1000 or now_ms(),
                        "bot_id": bot["id"],
                        "platform": "qq",
                        "kind": "message.received",
                        "session_id": session_id,
                        "trace_id": new_id("tr"),
                        "level": "info",
                        "payload": {
                            "text": text,
                            "platform_msg_id": str(payload.get("message_id")),
                            "at_me": at_me,
                            "mentions": mentions,
                            "user": {
                                "id": str(user_id),
                                "name": sender.get("card") or sender.get("nickname") or str(user_id),
                            },
                            "chat": chat,
                        },
                    }
                ]
            )
            return {"ok": True, "event": "message.received"}

        if post_type == "notice" and payload.get("notice_type") in {"group_recall", "friend_recall"}:
            sender = payload.get("sender") or {}
            await self._ingest.emit(
                [
                    {
                        "ts": now_ms(),
                        "bot_id": bot["id"],
                        "platform": "qq",
                        "kind": "message.recalled",
                        "session_id": (
                            f"qq:group:{payload.get('group_id')}"
                            if payload.get("group_id")
                            else f"qq:private:{payload.get('user_id')}"
                        ),
                        "trace_id": new_id("tr"),
                        "level": "warn",
                        "payload": {
                            "platform_msg_id": str(payload.get("message_id")),
                            "user": {
                                "id": str(payload.get("user_id")),
                                "name": sender.get("card") or sender.get("nickname") or str(payload.get("user_id")),
                            },
                        },
                    }
                ]
            )
            return {"ok": True, "event": "message.recalled"}

        return {"ok": True, "ignored": str(post_type)}

    # ------------------------------------------------------------ outbound
    async def _post(self, action: str, payload: dict) -> dict:
        headers = {"content-type": "application/json"}
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"
        response = await self._client.post(f"{self._base}/{action}", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict) and data.get("status") == "failed":
            raise RuntimeError(str(data.get("wording") or data.get("message") or "onebot_action_failed"))
        return data

    async def _bot_config(self, bot_id: str) -> dict:
        row = await self._db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        try:
            return json.loads((row or {}).get("config") or "{}")
        except json.JSONDecodeError:
            return {}

    async def invoke(self, action: str, bot: dict, args: dict, *, command_id: str | None = None) -> dict:
        if action in {"message.send", "news.publish"}:
            config = await self._bot_config(bot["id"])
            text = (
                f"【今日新闻】{args.get('headline')}"
                if action == "news.publish"
                else str(args.get("text") or "")
            )
            segments = args.get("segments")
            if isinstance(segments, list) and segments:
                payload_message = segments
            else:
                payload_message = [{"type": "text", "data": {"text": text}}]
            session_id = str(args.get("session_id") or "")
            groups = list(args.get("group_ids") or config.get("groups") or [])
            users = list(args.get("user_ids") or config.get("users") or [])
            if session_id.startswith("qq:group:"):
                groups = [int(session_id.rsplit(":", 1)[-1])]
                users = []
            elif session_id.startswith("qq:private:"):
                users = [int(session_id.rsplit(":", 1)[-1])]
                groups = []
            if not groups and not users:
                raise ValueError("onebot_no_target")
            sent = 0
            chats: list[str] = []
            receipts: list[dict] = []
            for group_id in groups[:5]:
                data = await self._post(
                    "send_group_msg",
                    {"group_id": int(group_id), "message": payload_message},
                )
                sent += 1
                chats.append(f"group:{group_id}")
                receipts.append({"chat": f"group:{group_id}", "message_id": _message_id(data)})
            for user_id in users[:5]:
                data = await self._post(
                    "send_private_msg",
                    {"user_id": int(user_id), "message": payload_message},
                )
                sent += 1
                chats.append(f"private:{user_id}")
                receipts.append({"chat": f"private:{user_id}", "message_id": _message_id(data)})
            return {"ok": True, "sent": sent, "chats": chats, "receipts": receipts, "text": text[:80]}

        if action in {"bot.enable", "bot.disable"}:
            enabled = action == "bot.enable"
            await self._bots.set_work(bot["id"], enabled, source="command")
            return {"ok": True, "work_state": "working" if enabled else "paused"}

        if action == "persona.update":
            result = await self._bots.set_persona(bot["id"], str(args.get("text") or ""), source="command")
            return {"ok": True, "revision": result["revision"]}

        if action == "antirevoke.toggle":
            enabled = bool(args.get("enabled", True))
            await self._bots.set_antirevoke(bot["id"], enabled)
            return {"ok": True, "antirevoke_enabled": enabled}

        if action in {"get_friend_list", "get_group_list", "get_group_member_list", "get_group_info", "get_stranger_info"}:
            return await self._post(action, args)

        if action == "bot.restart":
            return {"ok": True, "restarted": False, "reason": "onebot_restart_not_supported"}

        return {"ok": True, "action": action}