"""QQ 官方机器人（开放平台 v2）适配器。

- 鉴权：POST /app/getAppAccessToken（bots.qq.com）
- 收：WebSocket（op10 hello → op2 identify → op0 dispatch）
- 发：POST /v2/groups/{group_openid}/messages 或 /v2/users/{openid}/messages

会话键：
    qq:group:<group_openid>   群
    qq:user:<user_openid>     私聊
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Callable

import httpx

from ..db import Database
from ..ids import new_id, now_ms
from ..ingest import Ingest
from ..services.bots import BotService
from ..services.shift_v2 import select_active_bot
from .base import Adapter

logger = logging.getLogger(__name__)

INTENT_GROUP_AT = 1 << 25  # GROUP_AT_MESSAGE_CREATE
INTENT_C2C = 1 << 25


def _config_of(row: dict) -> dict:
    raw = (row or {}).get("config")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw or "{}")
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


class OfficialAdapter(Adapter):
    name = "official"

    def __init__(
        self,
        ingest: Ingest,
        db: Database,
        bots: BotService,
        *,
        app_id: str,
        client_secret: str,
        sandbox: bool = False,
        token_url: str = "https://bots.qq.com/app/getAppAccessToken",
        api_base: str = "https://api.sgroup.qq.com",
        timeout: float = 10.0,
        bot_id: str | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._ingest = ingest
        self._db = db
        self._bots = bots
        self._bot_id = str(bot_id or "") or None
        self._now_fn = now_fn or datetime.now
        self._app_id = app_id
        self._secret = client_secret
        self._sandbox = sandbox
        self._token_url = token_url
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout
        self._token: str = ""
        self._token_expiry: float = 0.0
        self._ws = None
        self._task: asyncio.Task | None = None
        self._hb_task: asyncio.Task | None = None
        self._seq: int | None = None
        self._connected = False
        self._client: httpx.AsyncClient | None = None

    # ------------------------------------------------------------------ auth
    @property
    def configured(self) -> bool:
        return bool(self._app_id and self._secret)

    @property
    def app_id(self) -> str:
        return self._app_id

    @property
    def bot_id(self) -> str | None:
        return self._bot_id

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def sandbox(self) -> bool:
        return self._sandbox

    def status(self) -> dict:
        return {
            "configured": self.configured,
            "app_id": self._app_id[:5] + "***" if self._app_id else "",
            "connected": self._connected,
            "sandbox": self._sandbox,
        }

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def _refresh_token(self) -> bool:
        if not self.configured:
            return False
        client = await self._get_client()
        try:
            resp = await client.post(
                self._token_url,
                json={"appId": self._app_id, "clientSecret": self._secret},
                headers={"content-type": "application/json"},
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            logger.exception("official: get token failed")
            return False
        token = str(data.get("access_token") or "")
        if not token:
            logger.warning("official: token response missing access_token: %s", data)
            return False
        self._token = token
        self._token_expiry = now_ms() / 1000 + float(data.get("expires_in") or 7200) * 0.8
        return True

    async def _ensure_token(self) -> bool:
        if self._token and now_ms() / 1000 < self._token_expiry:
            return True
        return await self._refresh_token()

    def _headers(self) -> dict:
        return {"authorization": f"QQBot {self._token}", "content-type": "application/json"}

    # --------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        if not self.configured:
            logger.info("official: not configured (app_id/client_secret missing)")
            return
        if not await self._ensure_token():
            return
        await self._sync_bot()
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="ccp-official-ws")

    async def stop(self) -> None:
        if self._hb_task:
            self._hb_task.cancel()
            self._hb_task = None
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._connected = False

    # ------------------------------------------------------------- bot record
    async def _sync_bot(self) -> None:
        """把官方机器人账号同步成员工（名字取官方 username）。

        绑定 ``bot_id`` 时 bot 记录由 registry 负责，适配器不再改写它：
        避免旧实例的重连协程覆盖刚保存的新 app_id / secret。
        """
        if self._bot_id:
            return

        client = await self._get_client()
        name = "官方机器人"
        try:
            resp = await client.get(f"{self._api_base}/users/@me", headers=self._headers())
            if resp.status_code < 300:
                data = resp.json() or {}
                name = str(data.get("username") or data.get("nick") or name)
        except Exception:
            logger.debug("official: /users/@me failed", exc_info=True)

        rows = await self._db.query("SELECT id, name, config FROM bots WHERE transport = 'official'")
        target = None
        fallback = None
        for row in rows:
            try:
                cfg = json.loads(row.get("config") or "{}")
            except json.JSONDecodeError:
                cfg = {}
            app = str(cfg.get("app_id") or "")
            if app == self._app_id:
                target = row
                break
            if not app:
                fallback = fallback or row
        if target is None:
            target = fallback
        cfg = {"app_id": self._app_id, "username": name, "sandbox": self._sandbox, "auto": True}
        if target is None:
            await self._bots.create(
                platform="qq",
                name=name,
                title="QQ 官方机器人",
                persona="你是 QQ 官方机器人，回答简洁，先给结论。",
                transport="official",
                endpoint="official",
                config=cfg,
                mode="official",
            )
            logger.info("official: created bot %s", name)
        else:
            updates = {"config": cfg}
            # 已经是用户命名的机器人（扫码后改过名）不要被平台 username 覆盖。
            if not target.get("name") or str(target.get("name")) in {"官方机器人", "QQ 官方机器人", "official"}:
                updates["name"] = name
            await self._bots.update(target["id"], updates)

    # ------------------------------------------------------------------ ws
    async def _gateway_url(self) -> str | None:
        client = await self._get_client()
        try:
            resp = await client.get(f"{self._api_base}/gateway", headers=self._headers())
            resp.raise_for_status()
            url = resp.json().get("url")
        except Exception:
            logger.exception("official: gateway lookup failed")
            return None
        if not url:
            return None
        return url.replace("ws://", "wss://") if url.startswith("ws://") else url

    async def _run(self) -> None:
        import websockets

        backoff = 2.0
        while True:
            try:
                if not await self._ensure_token():
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 60)
                    continue
                url = await self._gateway_url()
                if not url:
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 60)
                    continue
                async with websockets.connect(url, ping_interval=None, max_size=2 ** 23) as ws:
                    self._ws = ws
                    self._connected = True
                    backoff = 2.0
                    logger.info("official: websocket connected")
                    async for raw in ws:
                        await self._on_payload(ws, raw)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("official: websocket error, reconnecting", exc_info=True)
            finally:
                self._connected = False
                self._ws = None
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)

    async def _on_payload(self, ws, raw: str) -> None:
        try:
            data = json.loads(raw)
        except ValueError:
            return
        op = data.get("op")
        if data.get("s") is not None:
            self._seq = data["s"]
        if op == 10:  # hello
            interval = float((data.get("d") or {}).get("heartbeat_interval") or 30000) / 1000
            await self._identify(ws)
            if self._hb_task is None or self._hb_task.done():
                self._hb_task = asyncio.create_task(self._heartbeat(ws, interval), name="ccp-official-hb")
        elif op == 11:  # heartbeat ack
            return
        elif op == 0:  # dispatch
            await self._dispatch(str(data.get("t") or ""), data.get("d") or {})
        elif op in (7, 9):  # reconnect / invalid session
            try:
                await ws.close()
            except Exception:
                pass

    async def _identify(self, ws) -> None:
        intents = INTENT_GROUP_AT | INTENT_C2C
        await ws.send(
            json.dumps(
                {
                    "op": 2,
                    "d": {
                        "token": f"QQBot {self._token}",
                        "intents": intents,
                        "shard": [0, 1],
                        "properties": {"$os": "linux", "$browser": "ccp", "$device": "ccp"},
                    },
                }
            )
        )

    async def _heartbeat(self, ws, interval: float) -> None:
        try:
            while True:
                await asyncio.sleep(interval)
                await ws.send(json.dumps({"op": 1, "d": self._seq}))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("official: heartbeat stopped", exc_info=True)

    # -------------------------------------------------------------- dispatch
    async def _bot_for_event(self) -> tuple[dict | None, str]:
        if self._bot_id:
            # 绑定实例只认自己的 bot；查不到就丢弃，绝不回落到别的 AppID。
            row = await self._db.query_one(
                "SELECT * FROM bots WHERE id = ? AND transport = 'official'", [self._bot_id]
            )
            if row is None:
                return None, "off_shift"
            return select_active_bot([row], self._now_fn())
        rows = await self._db.query(
            "SELECT * FROM bots WHERE transport = 'official' ORDER BY created_at ASC, id ASC"
        )
        same_app = [
            row for row in rows if str(_config_of(row).get("app_id") or "") == self._app_id
        ]
        return select_active_bot(same_app, self._now_fn())

    async def _dispatch(self, event_type: str, d: dict) -> None:
        if event_type not in ("GROUP_AT_MESSAGE_CREATE", "C2C_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE"):
            return
        bot, shift_state = await self._bot_for_event()
        if bot is None:
            return
        author = d.get("author") or {}
        text = str(d.get("content") or "").strip()
        msg_id = str(d.get("id") or "")
        is_group = event_type.startswith("GROUP")
        group_openid = str(d.get("group_openid") or "")
        user_openid = str(author.get("user_openid") or author.get("member_openid") or author.get("id") or "")
        session_id = f"qq:group:{group_openid}" if is_group else f"qq:user:{user_openid}"
        mentioned = event_type == "GROUP_AT_MESSAGE_CREATE" or "@" in text
        payload = {
            "text": text,
            "platform_msg_id": msg_id,
            "at_me": mentioned,
            "mentions": [mentioned],
            "user": {"id": user_openid, "name": author.get("username") or author.get("nick") or ""},
            "chat": {"type": "group" if is_group else "private"},
            "reply_to": {"message_id": msg_id, "msg_seq": 1},
        }
        if shift_state == "off_shift":
            payload["skipped"] = "off_shift"
        await self._ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": bot["id"],
                    "platform": "qq",
                    "kind": "message.received",
                    "session_id": session_id,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": payload,
                }
            ]
        )

    # ---------------------------------------------------------------- invoke
    async def invoke(self, action: str, bot: dict, args: dict, *, command_id: str | None = None) -> dict:
        if action not in ("message.send", "news.publish"):
            raise ValueError(f"unsupported_action: {action}")
        if not await self._ensure_token():
            raise RuntimeError("official_token_unavailable")
        text = str(args.get("text") or "")
        session_id = str(args.get("session_id") or "")
        reply_to = args.get("reply_to") or {}
        msg_id = str(reply_to.get("message_id") or args.get("msg_id") or "")
        msg_seq = int(reply_to.get("msg_seq") or args.get("msg_seq") or 1)
        client = await self._get_client()

        targets: list[tuple[str, str]] = []
        if session_id.startswith("qq:group:"):
            targets.append(("group", session_id.split(":", 2)[-1]))
        elif session_id.startswith("qq:user:"):
            targets.append(("user", session_id.split(":", 2)[-1]))
        elif session_id.startswith("qq:private:"):
            targets.append(("user", session_id.split(":", 2)[-1]))
        else:
            raise ValueError("official_requires_session_id")

        receipts = []
        for kind, openid in targets:
            url = f"{self._api_base}/v2/groups/{openid}/messages" if kind == "group" else f"{self._api_base}/v2/users/{openid}/messages"
            body: dict[str, Any] = {"content": text, "msg_type": 0}
            if msg_id:
                body["msg_id"] = msg_id
                body["msg_seq"] = msg_seq
            resp = await client.post(url, headers=self._headers(), json=body)
            if resp.status_code >= 300:
                raise RuntimeError(f"official_send_failed: {resp.status_code} {resp.text[:200]}")
            data = resp.json() if resp.content else {}
            receipts.append({"chat": kind + ":" + openid, "message_id": data.get("id")})
        return {"ok": True, "sent": len(receipts), "chats": [r["chat"] for r in receipts], "receipts": receipts}