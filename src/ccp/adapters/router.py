"""Transport-aware adapter router for AutoReply sends.

``AutoReply`` historically received the OneBot adapter as its single
``adapter_getter``. That is correct for QQ bots, but channel bots (Feishu,
Telegram, Discord, WeCom, 公众号) live in ``ChannelRegistry`` and their send
path is ``ChannelAdapter.send_text``. Sending a ``feishu:chat:oc_...``
session through OneBot tries to parse the ``oc_`` id as a QQ group number and
fails with ``invalid literal for int()``.

This router keeps the existing ``invoke('message.send', bot, args)`` contract
and dispatches by ``bot['transport']``.
"""
from __future__ import annotations

from typing import Any, Callable


class TransportRouter:
    def __init__(self, onebot: Any, channels_provider: Callable[[], Any], wechat_queue: Any = None) -> None:
        self._onebot = onebot
        self._channels_provider = channels_provider
        self.wechat_queue = wechat_queue

    async def invoke(
        self, action: str, bot: dict, args: dict, *, command_id: str | None = None
    ) -> dict:
        if str((bot or {}).get("transport") or "") == "wechat":
            from .wechat import WeChatBridgeAdapter

            cfg = (bot or {}).get("config") or {}
            if self.wechat_queue is not None and action == "message.send":
                chat = str((args or {}).get("session_id") or "")
                if ":" in chat:
                    chat = chat.rsplit(":", 1)[-1]
                item = await self.wechat_queue.enqueue(
                    str((bot or {}).get("id") or ""),
                    chat,
                    "text",
                    {"text": str((args or {}).get("text") or "")},
                )
                return {"sent": True, "queued": True, "queue_id": item.get("id")}
            adapter = WeChatBridgeAdapter(
                str(cfg.get("bridge_url") or f"http://127.0.0.1:{cfg.get('bridge_port') or 19501}"),
                str(cfg.get("bridge_token") or "local-only"),
            )
            return await adapter.invoke(action, bot, args, command_id=command_id)
        if str((bot or {}).get("transport") or "") == "channel":
            registry = self._channels_provider()
            adapter = registry.adapter_for(bot) if registry is not None else None
            if adapter is None:
                raise RuntimeError("channel_adapter_unavailable")
            if action not in {"message.send", "news.publish"}:
                raise RuntimeError(f"unsupported_channel_action:{action}")
            session_id = str(args.get("session_id") or "")
            text = str(args.get("text") or "")
            reply_to = str(args.get("reply_to") or "") or None
            result = await adapter.send_text(session_id, text, reply_to=reply_to)
            if not getattr(result, "ok", False):
                raise RuntimeError(
                    f"channel_send_failed:{getattr(result, 'error_code', '')}"
                )
            return {
                "sent": True,
                "message_id": getattr(result, "message_id", None),
            }
        return await self._onebot.invoke(action, bot, args, command_id=command_id)
