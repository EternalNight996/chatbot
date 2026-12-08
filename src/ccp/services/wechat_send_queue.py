"""Durable outbound queue for personal WeChat.

WeChat sends are UI-bound and frequently fail when the desktop is locked or the
main window is missing.  This queue keeps those sends durable and retries with
backoff instead of losing them at the HTTP layer.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import httpx

from ..ids import new_id

logger = logging.getLogger("ccp.wechat_queue")


class WeChatSendQueue:
    def __init__(self, db: Any, writer: Any, bots: Any, interval: float = 2.0) -> None:
        self._db = db
        self._writer = writer
        self._bots = bots
        self._interval = max(1.0, float(interval or 2.0))
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        await self._writer.sql(
            """
            CREATE TABLE IF NOT EXISTS wechat_send_queue (
              id TEXT PRIMARY KEY,
              bot_id TEXT NOT NULL,
              chat TEXT NOT NULL,
              kind TEXT NOT NULL,
              payload TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'pending',
              attempts INTEGER NOT NULL DEFAULT 0,
              next_try_at INTEGER NOT NULL DEFAULT 0,
              last_error TEXT DEFAULT '',
              dedupe_key TEXT UNIQUE,
              created_at INTEGER NOT NULL,
              updated_at INTEGER NOT NULL
            )
            """
        )
        # 上次进程崩溃/退出时可能留下 sending 状态，启动后回收。
        await self._writer.sql(
            "UPDATE wechat_send_queue SET status='retry', next_try_at=?, updated_at=?"
            " WHERE status='sending' AND updated_at < ?",
            [int(time.time() * 1000), int(time.time() * 1000), int(time.time() * 1000) - 120000],
        )
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="ccp-wechat-send-queue")

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except BaseException:
                pass

    async def enqueue(
        self,
        bot_id: str,
        chat: str,
        kind: str,
        payload: dict,
        *,
        dedupe_key: str = "",
    ) -> dict:
        now = int(time.time() * 1000)
        qid = new_id("wxq")
        try:
            await self._writer.sql(
                "INSERT INTO wechat_send_queue"
                " (id,bot_id,chat,kind,payload,status,attempts,next_try_at,dedupe_key,created_at,updated_at)"
                " VALUES (?,?,?,?,?,'pending',0,?,?,?,?)",
                [
                    qid,
                    str(bot_id),
                    str(chat),
                    str(kind or "text"),
                    json.dumps(payload or {}, ensure_ascii=False),
                    now,
                    str(dedupe_key or "") or None,
                    now,
                    now,
                ],
            )
        except Exception:
            # dedupe_key 冲突时返回已有任务
            if dedupe_key:
                row = await self._db.query_one(
                    "SELECT * FROM wechat_send_queue WHERE dedupe_key=?",
                    [str(dedupe_key)],
                )
                if row:
                    return self._view(row)
            raise
        row = await self._db.query_one("SELECT * FROM wechat_send_queue WHERE id=?", [qid])
        return self._view(row or {})

    async def list(self, limit: int = 50) -> list[dict]:
        rows = await self._db.query(
            "SELECT * FROM wechat_send_queue ORDER BY created_at DESC LIMIT ?", [int(limit)]
        )
        return [self._view(x) for x in rows]

    @staticmethod
    def _view(row: dict) -> dict:
        try:
            payload = json.loads(row.get("payload") or "{}")
        except Exception:
            payload = {}
        return {
            "id": row.get("id"),
            "bot_id": row.get("bot_id"),
            "chat": row.get("chat"),
            "kind": row.get("kind"),
            "status": row.get("status"),
            "attempts": int(row.get("attempts") or 0),
            "last_error": row.get("last_error") or "",
            "created_at": int(row.get("created_at") or 0),
            "payload": payload,
        }

    async def _loop(self) -> None:
        await asyncio.sleep(2)
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug("wechat queue tick failed", exc_info=True)
            await asyncio.sleep(self._interval)

    async def _tick(self) -> None:
        now = int(time.time() * 1000)
        # UIA 卡死时 httpx 可能长时间不返回；超过 2 分钟的 sending 强制回收。
        await self._writer.sql(
            "UPDATE wechat_send_queue SET status='retry', next_try_at=?, updated_at=?"
            " WHERE status='sending' AND updated_at < ?",
            [now, now, now - 120000],
        )
        rows = await self._db.query(
            "SELECT * FROM wechat_send_queue"
            " WHERE status IN ('pending','retry') AND next_try_at <= ?"
            " ORDER BY created_at ASC LIMIT 5",
            [now],
        )
        for row in rows:
            qid = str(row.get("id") or "")
            await self._writer.sql(
                "UPDATE wechat_send_queue SET status='sending', updated_at=? WHERE id=?",
                [int(time.time() * 1000), qid],
            )
            ok, error = await self._deliver(dict(row))
            attempts = int(row.get("attempts") or 0) + 1
            if ok:
                await self._writer.sql(
                    "UPDATE wechat_send_queue SET status='sent', attempts=?, updated_at=?, last_error='' WHERE id=?",
                    [attempts, int(time.time() * 1000), qid],
                )
                continue
            read_only = "read_only" in str(error)
            if read_only or attempts >= 5:
                await self._writer.sql(
                    "UPDATE wechat_send_queue SET status='failed', attempts=?, last_error=?, updated_at=? WHERE id=?",
                    [attempts, str(error)[:500], int(time.time() * 1000), qid],
                )
            else:
                delay = min(60, 2 ** attempts) * 1000
                await self._writer.sql(
                    "UPDATE wechat_send_queue SET status='retry', attempts=?, next_try_at=?, last_error=?, updated_at=? WHERE id=?",
                    [attempts, int(time.time() * 1000) + delay, str(error)[:500], int(time.time() * 1000), qid],
                )

    async def _deliver(self, row: dict) -> tuple[bool, str]:
        bot = await self._bots.get(str(row.get("bot_id") or ""))
        if bot is None:
            return False, "bot_not_found"
        cfg = bot.get("config") or {}
        if str(cfg.get("send_mode") or "readonly") != "send":
            return False, "read_only"
        base = str(cfg.get("bridge_url") or f"http://127.0.0.1:{cfg.get('bridge_port') or 19501}").rstrip("/")
        token = str(cfg.get("bridge_token") or "local-only")
        try:
            payload = json.loads(row.get("payload") or "{}")
        except Exception:
            payload = {}
        kind = str(row.get("kind") or "text")
        endpoint = "/send-file" if kind == "file" else "/send"
        body = {"chat": str(row.get("chat") or "")}
        if kind == "file":
            body["path"] = str(payload.get("path") or "")
        else:
            body["text"] = str(payload.get("text") or "")
        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                resp = await client.post(base + endpoint, json=body, headers={"X-Bridge-Token": token})
                if resp.status_code == 200:
                    return True, ""
                try:
                    data = resp.json()
                except Exception:
                    data = {}
                return False, str(data.get("detail") or data.get("error") or f"HTTP {resp.status_code}")
        except Exception as exc:
            return False, f"{type(exc).__name__}: {str(exc)[:200]}"
