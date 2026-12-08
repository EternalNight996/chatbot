"""Personal WeChat inbound watcher.

Polls the local wechatauto bridge for new private messages and feeds them into
the existing AutoReply pipeline. No GUI automation lives here; sending is done
by WeChatBridgeAdapter through the bridge /send endpoint.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import re
from pathlib import Path
from typing import Any

from .asr import ASRClient

import httpx

logger = logging.getLogger("ccp.wechat_watcher")


class WeChatWatcher:
    def __init__(self, bots: Any, auto_reply: Any, ingest: Any = None, interval: float = 5.0, db: Any = None, antirevoke: Any = None) -> None:
        self._bots = bots
        self._auto_reply = auto_reply
        self._ingest = ingest
        self._db = db
        self._antirevoke = antirevoke
        self._queue = None
        self._asr = ASRClient()
        self._interval = max(2.0, float(interval or 5.0))
        self._task: asyncio.Task | None = None
        self._cursor: dict[str, int] = {}
        self._initialized: set[str] = set()

    def set_queue(self, queue: Any) -> None:
        self._queue = queue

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

    async def _load_state(self) -> None:
        writer = getattr(self._ingest, "_writer", None)
        if writer is None:
            return
        try:
            await writer.sql(
                "CREATE TABLE IF NOT EXISTS wechat_watch_cursor"
                " (bot_id TEXT NOT NULL, chat_key TEXT NOT NULL, ts INTEGER NOT NULL,"
                " PRIMARY KEY(bot_id, chat_key))"
            )
            rows = await self._db.query("SELECT bot_id, chat_key, ts FROM wechat_watch_cursor")
            for row in rows:
                key = f"{row['bot_id']}:{row['chat_key']}"
                self._cursor[key] = int(row["ts"] or 0)
                self._initialized.add(key)
        except Exception:
            logger.debug("wechat cursor load failed", exc_info=True)

    async def _save_cursor(self, bot_id: str, chat_key: str, ts: int) -> None:
        writer = getattr(self._ingest, "_writer", None)
        if writer is None:
            return
        try:
            await writer.sql(
                "INSERT INTO wechat_watch_cursor(bot_id, chat_key, ts) VALUES (?,?,?)"
                " ON CONFLICT(bot_id, chat_key) DO UPDATE SET ts=excluded.ts",
                [str(bot_id), str(chat_key), int(ts)],
            )
        except Exception:
            logger.debug("wechat cursor save failed", exc_info=True)

    async def _loop(self) -> None:
        await self._load_state()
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
                allowed_groups = {str(x) for x in (cfg.get("groups") or []) if str(x)}
                blocked_groups = {str(x) for x in (cfg.get("group_blacklist") or []) if str(x)}
                group_mode = str(cfg.get("groups_mode") or "whitelist")
                for session in sessions:
                    username = str(session.get("username") or "")
                    if not username:
                        continue
                    is_group = username.endswith("@chatroom")
                    if is_group and username in blocked_groups:
                        continue
                    if is_group and group_mode == "whitelist" and username not in allowed_groups:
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
                    session_key = f"{'group' if is_group else 'private'}:{username}"
                    key = f"{bot.get('id')}:{session_key}"
                    items.sort(key=lambda m: int(m.get("create_time") or 0))
                    newest = max(int(m.get("create_time") or 0) for m in items)
                    cursor = int(self._cursor.get(key) or 0)
                    if key in self._initialized:
                        for recall in items:
                            if int(recall.get("create_time") or 0) <= cursor:
                                continue
                            if "revokemsg" in str(recall.get("content") or ""):
                                await self._archive_recall(bot, session, recall)
                    # 私聊补偿：微信本地 local_id 和读游标都可能超前，不能只依赖 create_time > cursor。
                    # 每次轮询检查最近 10 分钟最后一条未产生事件的私聊，事件落库后自然不再重复。
                    if not is_group:
                        recent_cutoff = int(__import__("time").time()) - 600
                        recent_in = [
                            m for m in items
                            if not bool(m.get("is_self"))
                            and str(m.get("type") or "文本") in {"文本", "音视频通话"}
                            and int(m.get("create_time") or 0) >= recent_cutoff
                        ]
                        if recent_in:
                            msg = recent_in[-1]
                            sid = f"wechat:private:{username}"
                            if not await self._already_ingested(bot, msg, sid):
                                await self._dispatch(bot, session, msg, is_group=False)
                    if key not in self._initialized:
                        self._initialized.add(key)
                        self._cursor[key] = newest
                        # 首次启动时补处理最近 30 分钟、尚未落库的私聊；是否已处理由 messages 表判断。
                        if not is_group:
                            cutoff = int(__import__("time").time()) - 1800
                            for msg in items[-10:]:
                                if (
                                    not bool(msg.get("is_self"))
                                    and str(msg.get("type") or "文本") in {"文本", "音视频通话"}
                                    and int(msg.get("create_time") or 0) >= cutoff
                                    and not await self._already_ingested(bot, msg, f"wechat:{session_key}")
                                ):
                                    await self._dispatch(bot, session, msg, is_group=False)
                        await self._save_cursor(bot.get("id"), key.split(":", 1)[-1], self._cursor[key])
                        continue
                    fresh = [
                        m for m in items
                        if not bool(m.get("is_self"))
                        and int(m.get("create_time") or 0) > cursor
                        and str(m.get("type") or "文本") in {"文本", "图片", "语音", "音视频通话"}
                        and str(m.get("content") or "").strip()
                    ]
                    if not fresh:
                        self._cursor[key] = max(cursor, newest)
                        await self._save_cursor(bot.get("id"), key.split(":", 1)[-1], self._cursor[key])
                        continue
                    fresh = [m for m in fresh if not await self._already_ingested(bot, m, f"wechat:{session_key}")]
                    for msg in fresh:
                        if str(msg.get("type") or "") == "语音" and bool(cfg.get("voice_enabled")):
                            try:
                                local_id = int(msg.get("local_id") or 0)
                                if local_id and self._asr.available:
                                    vr = await client.get(base + "/voice", params={"chat": username, "local_id": local_id}, headers=headers)
                                    if vr.status_code == 200:
                                        text = await self._asr.transcribe(str(vr.json().get("path") or ""))
                                        if text:
                                            msg["voice_text"] = text
                            except Exception:
                                logger.debug("wechat voice asr failed", exc_info=True)
                        if bool(cfg.get("vision_enabled")) and str(msg.get("type") or "") == "图片":
                            try:
                                local_id = int(msg.get("local_id") or 0)
                                if local_id:
                                    mr = await client.get(base + "/media", params={"chat": username, "local_id": local_id}, headers=headers)
                                    if mr.status_code == 200:
                                        path = Path(str(mr.json().get("path") or ""))
                                        if path.is_file() and path.stat().st_size <= 8 * 1024 * 1024:
                                            mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
                                            msg["image_urls"] = ["data:%s;base64,%s" % (mime, base64.b64encode(path.read_bytes()).decode("ascii"))]
                            except Exception:
                                logger.debug("wechat image fetch failed", exc_info=True)
                        await self._dispatch(bot, session, msg, is_group=is_group)
                    self._cursor[key] = max(cursor, newest)
                    await self._save_cursor(bot.get("id"), key.split(":", 1)[-1], self._cursor[key])

    async def _already_ingested(self, bot: dict, msg: dict, session_id: str = "") -> bool:
        if self._db is None:
            return False
        mid = str(msg.get("local_id") or msg.get("server_id") or "")
        if not mid:
            return False
        # WeChat local_id 在不同会话里会重复，必须连同 session_id 一起判断。
        row = await self._db.query_one(
            "SELECT 1 FROM events WHERE bot_id=? AND session_id=? AND kind='message.received'"
            " AND payload LIKE ? LIMIT 1",
            [str(bot.get("id") or ""), str(session_id or ""), '%"platform_msg_id":"' + mid + '"%'],
        )
        return row is not None

    async def _archive_recall(self, bot: dict, session: dict, recall: dict) -> None:
        if self._antirevoke is None or self._db is None:
            return
        content = str(recall.get("content") or "")
        match = re.search(r'"([^"]+)"\s*撤回', content)
        sender_name = match.group(1) if match else ""
        session_id = f"wechat:{'group' if str(session.get('username','')).endswith('@chatroom') else 'private'}:{session.get('username','')}"
        row = None
        if sender_name:
            row = await self._db.query_one(
                "SELECT platform_msg_id, content, sender FROM messages WHERE bot_id=? AND session_id=? AND sender=? AND ts<?"
                " ORDER BY ts DESC LIMIT 1",
                [bot.get("id"), session_id, sender_name, int(recall.get("create_time") or 0) * 1000],
            )
        if row is None:
            row = await self._db.query_one(
                "SELECT platform_msg_id, content, sender FROM messages WHERE bot_id=? AND session_id=? AND role='user' AND ts<?"
                " ORDER BY ts DESC LIMIT 1",
                [bot.get("id"), session_id, int(recall.get("create_time") or 0) * 1000],
            )
        if row and row.get("platform_msg_id"):
            await self._antirevoke.handle_recall(
                {
                    "bot_id": bot.get("id"),
                    "platform": "wechat",
                    "session_id": session_id,
                    "payload": {"platform_msg_id": str(row["platform_msg_id"])},
                }
            )
            cfg = bot.get("config") or {}
            alert_chat = str(cfg.get("recall_alert_chat") or "").strip()
            if alert_chat and self._queue is not None:
                text = "【撤回提示】%s 撤回了：%s" % (
                    sender_name or row.get("sender") or "对方",
                    str(row.get("content") or "")[:300] or "（原文未归档）",
                )
                try:
                    await self._queue.enqueue(
                        str(bot.get("id") or ""),
                        alert_chat,
                        "text",
                        {"text": text},
                    )
                except Exception:
                    logger.debug("recall alert enqueue failed", exc_info=True)

    async def _dispatch(self, bot: dict, session: dict, msg: dict, is_group: bool = False) -> None:
        username = str(session.get("username") or "")
        nickname = str(session.get("nickname") or username)
        cfg = bot.get("config") or {}
        text = str(msg.get("content") or "").strip()
        if not text:
            return
        if str(msg.get("type") or "") == "图片":
            text = "[图片]"
        elif str(msg.get("type") or "") == "语音":
            text = "[语音] " + str(msg.get("voice_text") or "").strip()
        elif str(msg.get("type") or "") == "音视频通话":
            import re

            raw = str(msg.get("content") or "")
            hit = re.search(r"<!\[CDATA\[(.*?)\]\]>", raw, re.S)
            state = (hit.group(1) if hit else "").strip()
            if not state or not any(k in state for k in ("取消", "未接", "无应答", "超时", "拒绝")):
                return
            room = re.search(r"<room_type>(\d+)</room_type>", raw)
            kind = "视频" if (room and room.group(1) == "1") else "语音"
            text = "[未接" + kind + "通话] " + state
            msg["missed_call"] = {"kind": "video" if kind == "视频" else "voice", "state": state}
        sender = str(msg.get("sender_username") or "")
        sender_name = str(msg.get("sender_nickname") or sender or nickname)
        if is_group and sender:
            # 群消息正文通常带 "发送者wxid:\n" 前缀；去掉后再送给模型。
            prefix = sender + ":"
            if text.startswith(prefix):
                text = text[len(prefix):].lstrip("\r\n ")
        if not text:
            return
        bot_name = str(cfg.get("account") or cfg.get("nickname") or bot.get("name") or "")
        at_me = bool(
            is_group
            and (
                (bot_name and ("@" + bot_name) in text)
                or "@所有人" in text
                or "@all" in text.lower()
            )
        )
        chat_type = "group" if is_group else "private"
        session_id = f"wechat:{chat_type}:{username}"
        payload = {
            "post_type": "message",
            "message_type": chat_type,
            "self_id": str(cfg.get("wxid") or ""),
            "user": {"id": sender or username, "name": sender_name, "nickname": sender_name},
            "chat": {"id": username, "type": chat_type, "name": nickname},
            "text": text,
            "raw_message": text,
            "at_me": at_me,
            "mentions": [str(cfg.get("wxid") or "")] if at_me else [],
            "platform_msg_id": str(msg.get("local_id") or msg.get("server_id") or ""),
            "message_id": str(msg.get("local_id") or msg.get("server_id") or ""),
            "image_urls": list(msg.get("image_urls") or []),
            "time": int(msg.get("create_time") or 0),
        }
        if msg.get("missed_call"):
            payload["missed_call"] = dict(msg.get("missed_call") or {})
        event = {
            "ts": int(msg.get("create_time") or 0) * 1000 or int(__import__("time").time() * 1000),
            "bot_id": str(bot.get("id") or ""),
            "platform": "wechat",
            "kind": "message.received",
            "session_id": session_id,
            "level": "info",
            "payload": payload,
        }
        try:
            if self._ingest is not None:
                # 走 Ingest 才能落库并触发 on_message(=AutoReply.handle)，不要重复直接调用 handle。
                await self._ingest.emit([event])
            else:
                await self._auto_reply.handle(event)
        except Exception:
            logger.debug("wechat autoreply failed", exc_info=True)
