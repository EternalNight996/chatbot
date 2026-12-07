"""Personal WeChat inbound watcher.

Polls the local wechatauto bridge for new private messages and feeds them into
the existing AutoReply pipeline. No GUI automation lives here; sending is done
by WeChatBridgeAdapter through the bridge /send endpoint.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

logger = logging.getLogger("ccp.wechat_watcher")


class WeChatWatcher:
    def __init__(self, bots: Any, auto_reply: Any, interval: float = 5.0) -> None:
        self._bots = bots
        self._auto_reply = auto_reply
        self._interval = max(2.0, float(interval or 5.0))
        self._task: asyncio.Task | None = None
        self._cursor: dict[str, int] = {}
        self._initialized: set[str] = set()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="ccp-wechat-watch")

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except BaseException:
                pass

    async def _loop(self) -> None:
        await asyncio.sleep(6)
        while True:
            try:
                await self._poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug("wechat poll failed", exc_info=True)
            await asyncio.sleep(self._interval)

    async def _poll_once(self) -> None:
        bots = [b for b in await self._bots.list() if str(b.get("transport") or "") == "wechat"]
        for bot in bots:
            cfg = bot.get("config") or {}
            if cfg.get("auto") is not True:
                continue
            if str(cfg.get("send_mode") or "readonly") != "send":
                continue
            base = str(cfg.get("bridge_url") or f"http://127.0.0.1:{cfg.get('bridge_port') or 19501}").rstrip("/")
            token = str(cfg.get("bridge_token") or "local-only")
            headers = {"X-Bridge-Token": token}
            async with httpx.AsyncClient(timeout=20.0) as client:
                try:
                    resp = await client.get(base + "/sessions", params={"limit": 30}, headers=headers)
                    if resp.status_code != 200:
                        continue
                    sessions = list((resp.json() or {}).get("items") or [])
                except Exception:
                    continue
                for session in sessions:
                    username = str(session.get("username") or "")
                    if not username or username.endswith("@chatroom"):
                        continue
                    try:
                        mresp = await client.get(
                            base + "/messages", params={"chat": username, "limit": 20}, headers=headers
                        )
                        if mresp.status_code != 200:
                            continue
                        items = list((mresp.json() or {}).get("items") or [])
                    except Exception:
                        continue
                    if not items:
                        continue
                    key = f"{bot.get('id')}:{username}"
                    items.sort(key=lambda m: int(m.get("create_time") or 0))
                    newest = max(int(m.get("create_time") or 0) for m in items)
                    if key not in self._initialized:
                        self._initialized.add(key)
                        self._cursor[key] = newest
                        continue
                    cursor = int(self._cursor.get(key) or 0)
                    fresh = [
                        m for m in items
                        if not bool(m.get("is_self"))
                        and int(m.get("create_time") or 0) > cursor
                        and str(m.get("content") or "").strip()
                    ]
                    if not fresh:
                        self._cursor[key] = max(cursor, newest)
                        continue
                    for msg in fresh:
                        await self._dispatch(bot, session, msg)
                    self._cursor[key] = max(cursor, newest)

    async def _dispatch(self, bot: dict, session: dict, msg: dict) -> None:
        username = str(session.get("username") or "")
        nickname = str(session.get("nickname") or username)
        text = str(msg.get("content") or "").strip()
        if not text:
            return
        event = {
            "bot_id": str(bot.get("id") or ""),
            "session_id": f"wechat:private:{username}",
            "payload": {
                "post_type": "message",
                "message_type": "private",
                "self_id": str((bot.get("config") or {}).get("wxid") or ""),
                "user": {"id": username, "nickname": nickname},
                "chat": {"id": username, "type": "private", "name": nickname},
                "text": text,
                "raw_message": text,
                "message_id": str(msg.get("local_id") or msg.get("server_id") or ""),
                "time": int(msg.get("create_time") or 0),
            },
        }
        try:
            await self._auto_reply.handle(event)
        except Exception:
            logger.debug("wechat autoreply failed", exc_info=True)
