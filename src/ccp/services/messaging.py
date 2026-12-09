"""统一发送入口：REST 与 MCP 都走这里，保证消息落库 + 事件可见。"""
from __future__ import annotations

import json

from ..ids import new_id, now_ms


async def send_text(ctx, bot: dict, session_id: str, text: str) -> dict:
    transport = str(bot.get("transport") or "")
    if ctx.onebot is None and transport not in {"wechat", "channel"}:
        raise ValueError("onebot_not_configured")
    # QQ/微信的群白名单是硬控制；渠道机器人（企业微信智能机器人）由平台可见范围控制。
    if transport != "channel" and ":group:" in str(session_id):
        from .groups import effective_policy

        group_id = str(session_id).rsplit(":", 1)[-1]
        if await effective_policy(getattr(ctx, "groups", None), bot, group_id) is None:
            raise ValueError("group_not_allowed")
    if transport == "channel":
        registry = getattr(ctx, "channels", None)
        adapter = registry.adapter_for(bot) if registry is not None else None
        if adapter is None:
            raise ValueError("channel_adapter_unavailable")
        result = await adapter.send_text(session_id, text)
        if not getattr(result, "ok", False):
            raise ValueError(getattr(result, "error_code", None) or "channel_send_failed")
        ack = result.as_dict() if hasattr(result, "as_dict") else {"ok": True}
    elif transport == "wechat":
        queue = getattr(ctx, "wechat_queue", None)
        if queue is not None:
            item = await queue.enqueue(str(bot.get("id") or ""), str(session_id).rsplit(":", 1)[-1], "text", {"text": text})
            ack = {"queued": True, "queue_id": item.get("id")}
        else:
            from ..adapters.wechat import WeChatBridgeAdapter

            cfg = bot.get("config") or {}
            adapter = WeChatBridgeAdapter(
                str(cfg.get("bridge_url") or f"http://127.0.0.1:{cfg.get('bridge_port') or 19501}"),
                str(cfg.get("bridge_token") or "local-only"),
            )
            ack = await adapter.invoke("message.send", bot, {"text": text, "session_id": session_id})
    else:
        ack = await ctx.onebot.invoke("message.send", bot, {"text": text, "session_id": session_id})
    try:
        await ctx.ingest._writer.sql(
            """
            INSERT INTO messages
              (bot_id, session_id, platform_msg_id, role, sender, content, content_type, ts, meta)
            VALUES (?, ?, ?, 'assistant', ?, ?, 'text', ?, ?)
            """,
            [
                bot["id"],
                session_id,
                new_id("ui"),
                bot.get("name"),
                text,
                now_ms(),
                json.dumps({"source": "ui"}, ensure_ascii=False),
            ],
        )
    except Exception:
        pass
    chat_type = "group" if ":group:" in session_id else "private"
    await ctx.ingest.emit(
        [
            {
                "ts": now_ms(),
                "bot_id": bot["id"],
                "platform": bot.get("platform") or "qq",
                "kind": "message.sent",
                "session_id": session_id,
                "trace_id": new_id("tr"),
                "level": "info",
                "payload": {"text": text, "chat": {"type": chat_type}},
            }
        ]
    )
    return {"ok": True, "ack": ack}
