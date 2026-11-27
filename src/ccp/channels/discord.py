"""Discord Bot 适配器（Gateway + REST）。

- 收：Gateway WebSocket（op10 hello → op2 identify → op0 MESSAGE_CREATE）；
- 发：``POST /channels/{id}/messages``（``Authorization: Bot <token>``）；
- 可靠性：心跳、断线指数重连、429 ``retry_after`` 退避、消息 id 幂等；
- 验签口径：Discord REST 无回调签名，凭证失败以 401/403 稳定报
  ``unauthorized``（单测覆盖）。
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Awaitable, Callable

import httpx

from .base import (
    ChannelAdapter,
    ChannelCapability,
    ChannelError,
    InboundMessage,
    ReconnectLoop,
    SendResult,
    chat_id_of,
    elapsed_ms,
)
from .capabilities import CAPABILITIES
from .security import LruDedupe, RetryPolicy, TokenBucket, request_json

INTENT_GUILDS = 1 << 0
INTENT_GUILD_MESSAGES = 1 << 9
INTENT_DIRECT_MESSAGES = 1 << 12
INTENT_MESSAGE_CONTENT = 1 << 15
DEFAULT_INTENTS = INTENT_GUILDS | INTENT_GUILD_MESSAGES | INTENT_DIRECT_MESSAGES | INTENT_MESSAGE_CONTENT


class _NullHeartbeat:
    def cancel(self) -> None:
        return None


class DiscordAdapter(ChannelAdapter):
    platform = "discord"
    capability: ChannelCapability = CAPABILITIES["discord"]

    def __init__(
        self,
        config: dict | None = None,
        *,
        bot_id: str = "",
        client: httpx.AsyncClient | None = None,
        ws_factory: Callable[[str], Any] | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(config, bot_id=bot_id)
        token = str(self.config.get("bot_token") or "")
        if not token:
            raise ChannelError("credential_missing", "bot_token required")
        self._token = token
        self._api_base = str(self.config.get("api_base") or "https://discord.com/api/v10").rstrip("/")
        self._gateway_override = str(self.config.get("gateway_url") or "")
        self._intents = int(self.config.get("intents") or DEFAULT_INTENTS)
        self._self_user_id = str(self.config.get("user_id") or "")
        self._sleep = sleep
        self._clock = clock
        self._client = client or httpx.AsyncClient(timeout=float(self.config.get("timeout") or 10.0))
        self._owns_client = client is None
        self._ws_factory = ws_factory or self._default_ws_factory
        self._dedupe = LruDedupe(int(self.config.get("dedupe_maxsize") or 4096))
        self._bucket = TokenBucket(float(self.config.get("rate_per_sec") or 5.0), burst=5, clock=clock, sleep=sleep)
        self._loop: ReconnectLoop | None = None
        self._heartbeat: Any = None
        self._seq: int | None = None
        self.ws_connects = 0

    @staticmethod
    def _default_ws_factory(url: str):
        import websockets

        return websockets.connect(url, ping_interval=None, max_size=2 ** 23)

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bot {self._token}", "content-type": "application/json"}

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._closed = False
        self._started = True
        self._loop = ReconnectLoop(
            self._gateway_once,
            sleep=self._sleep,
            base_delay=1.0,
            max_delay=60.0,
            on_error=self._on_error,
        )
        self._loop.start(name="ccp-discord-gateway")

    def _on_error(self, exc: BaseException, attempts: int) -> None:
        self._last_error = exc.code if isinstance(exc, ChannelError) else exc.__class__.__name__

    async def stop(self) -> None:
        self._closed = True
        if self._heartbeat is not None:
            self._heartbeat.cancel()
            self._heartbeat = None
        if self._loop is not None:
            await self._loop.stop()
            self._loop = None
        if self._owns_client:
            await self._client.aclose()
        self._started = False

    # --------------------------------------------------------------- gateway
    async def _gateway_url(self) -> str:
        if self._gateway_override:
            return self._gateway_override
        payload, _status, _attempts = await request_json(
            self._client,
            "GET",
            f"{self._api_base}/gateway/bot",
            headers=self._headers,
            policy=RetryPolicy(max_attempts=3, base_delay=0.2),
            sleep=self._sleep,
        )
        url = str((payload or {}).get("url") or "")
        if not url:
            raise ChannelError("discord_gateway_error", detail={"phase": "gateway"})
        return url

    async def _gateway_once(self) -> None:
        url = await self._gateway_url()
        ws_url = f"{url}?v=10&encoding=json"
        async with self._ws_factory(ws_url) as ws:
            self.ws_connects += 1
            raw = await ws.recv()
            hello = json.loads(raw) if raw else {}
            if int(hello.get("op") or -1) != 10:
                raise ChannelError("discord_gateway_error", detail={"phase": "hello"})
            interval = float((hello.get("d") or {}).get("heartbeat_interval") or 41250) / 1000
            await ws.send(json.dumps({"op": 2, "d": {
                "token": self._token,
                "intents": self._intents,
                "properties": {"os": "linux", "browser": "ccp", "device": "ccp"},
            }}))
            self._heartbeat = asyncio.create_task(self._heartbeat_loop(ws, interval))
            try:
                async for raw in ws:
                    if raw:
                        await self._handle_frame(raw)
            finally:
                self._heartbeat.cancel()
                self._heartbeat = None

    async def _heartbeat_loop(self, ws, interval: float) -> None:
        try:
            while True:
                await self._sleep(max(0.01, interval))
                await ws.send(json.dumps({"op": 1, "d": self._seq}))
        except asyncio.CancelledError:
            raise
        except Exception:
            return

    async def _handle_frame(self, raw: str | bytes) -> None:
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if data.get("s") is not None:
            self._seq = data.get("s")
        op = data.get("op")
        if op in (7, 9):
            raise ChannelError("discord_reconnect", retryable=True)
        if op != 0:
            return
        event_type = str(data.get("t") or "")
        d = data.get("d") or {}
        if event_type == "MESSAGE_CREATE":
            messages = await self.on_message({"t": event_type, "d": d})
            await self.emit(messages)

    # ---------------------------------------------------------------- inbound
    async def on_message(
        self,
        payload: dict,
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        raw_body: str | bytes | None = None,
    ) -> list[InboundMessage]:
        if not isinstance(payload, dict):
            return []
        d = payload.get("d") if isinstance(payload.get("d"), dict) else payload
        author = d.get("author") or {}
        if author.get("bot") or author.get("system"):
            return []
        channel_id = d.get("channel_id")
        message_id = d.get("id")
        if channel_id is None or message_id is None:
            return []
        if not self._dedupe.check_and_add(f"dc:{message_id}"):
            return []
        text = str(d.get("content") or "").strip()
        images = [
            str(item.get("url") or "")
            for item in (d.get("attachments") or [])
            if isinstance(item, dict) and str(item.get("content_type") or "").startswith("image/")
        ]
        if not text and not images:
            return []
        mentions = d.get("mentions") or []
        mentioned_ids = {
            str(item.get("id"))
            for item in mentions
            if isinstance(item, dict) and item.get("id") is not None
        }
        is_dm = not d.get("guild_id")
        at_me = is_dm or (bool(self._self_user_id) and self._self_user_id in mentioned_ids)
        reference = d.get("referenced_message") or {}
        return [
            InboundMessage(
                platform=self.platform,
                session_id=f"discord:channel:{channel_id}",
                platform_msg_id=str(message_id),
                text=text,
                user_id=str(author.get("id") or ""),
                user_name=str(author.get("global_name") or author.get("username") or ""),
                chat_type="private" if is_dm else "group",
                chat_name=str(d.get("guild_id") or ""),
                at_me=at_me,
                mentions=sorted(mentioned_ids),
                is_bot=bool(author.get("bot")),
                image_urls=images,
                reply_to=str(reference.get("id") or "") or None,
                raw={"guild_id": d.get("guild_id"), "channel_id": channel_id},
            )
        ]

    # --------------------------------------------------------------- outbound
    async def _send_message(self, channel_id: str, body: dict) -> tuple[dict, int]:
        payload, _status, attempts = await request_json(
            self._client,
            "POST",
            f"{self._api_base}/channels/{channel_id}/messages",
            headers=self._headers,
            json=body,
            policy=RetryPolicy(max_attempts=3, base_delay=0.5),
            sleep=self._sleep,
        )
        if not isinstance(payload, dict):
            raise ChannelError("discord_api_error", detail={"attempts": attempts})
        return {**payload, "_attempts": attempts}, 0

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            channel_id = chat_id_of(session_id)
            await self._bucket.acquire()
            body: dict[str, Any] = {"content": str(text)}
            if kwargs.get("reply_to"):
                body["message_reference"] = {"message_id": str(kwargs["reply_to"])}
            payload, _latency = await self._send_message(channel_id, body)
            return SendResult(
                ok=True,
                message_id=str(payload.get("id") or "") or None,
                attempts=int(payload.get("_attempts") or 1),
                latency_ms=elapsed_ms(started),
            )
        except ChannelError as exc:
            return SendResult(
                ok=False,
                error_code=exc.code,
                retryable=exc.retryable,
                attempts=int(exc.detail.get("attempts") or 1),
                latency_ms=elapsed_ms(started),
                detail=exc.detail,
            )

    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult:
        if not str(image or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            channel_id = chat_id_of(session_id)
            await self._bucket.acquire()
            payload, _latency = await self._send_message(
                channel_id,
                {
                    "content": str(kwargs.get("caption") or ""),
                    "embeds": [{"image": {"url": str(image)}}],
                },
            )
            return SendResult(
                ok=True,
                message_id=str(payload.get("id") or "") or None,
                attempts=int(payload.get("_attempts") or 1),
                latency_ms=elapsed_ms(started),
            )
        except ChannelError as exc:
            return SendResult(
                ok=False,
                error_code=exc.code,
                retryable=exc.retryable,
                attempts=int(exc.detail.get("attempts") or 1),
                latency_ms=elapsed_ms(started),
                detail=exc.detail,
            )

    # ----------------------------------------------------------------- health
    async def health(self) -> dict:
        payload, _status, attempts = await request_json(
            self._client,
            "GET",
            f"{self._api_base}/users/@me",
            headers=self._headers,
            policy=RetryPolicy(max_attempts=1),
            sleep=self._sleep,
        )
        data = payload if isinstance(payload, dict) else {}
        if not data.get("id"):
            raise ChannelError("discord_api_error", detail={"phase": "users@me"})
        return {
            "ok": True,
            "platform": self.platform,
            "account": {
                "id": str(data.get("id")),
                "username": data.get("username"),
                "bot": bool(data.get("bot")),
            },
            "intents": self._intents,
            "attempts": attempts,
        }
