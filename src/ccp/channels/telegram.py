"""Telegram Bot 适配器。

- 收：默认 ``getUpdates`` 长轮询（可切 webhook）；
- 发：``sendMessage`` / ``sendPhoto``；
- 验签：webhook 模式校验 ``X-Telegram-Bot-Api-Secret-Token``；
- 可靠性：429 按 ``retry_after`` 退避、5xx 指数退避、update_id 幂等、
  轮询断线指数重连。
"""
from __future__ import annotations

import asyncio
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


def _header(headers: dict[str, str] | None, name: str) -> str:
    if not headers:
        return ""
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value or "")
    return ""


class TelegramAdapter(ChannelAdapter):
    platform = "telegram"
    capability: ChannelCapability = CAPABILITIES["telegram"]

    def __init__(
        self,
        config: dict | None = None,
        *,
        bot_id: str = "",
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(config, bot_id=bot_id)
        token = str(self.config.get("bot_token") or "")
        if not token:
            raise ChannelError("credential_missing", "bot_token required")
        self._token = token
        self._api_base = str(self.config.get("api_base") or "https://api.telegram.org").rstrip("/")
        self._mode = str(self.config.get("mode") or "polling").lower()
        self._webhook_secret = str(self.config.get("webhook_secret") or "")
        self._bot_username = str(self.config.get("bot_username") or "").lstrip("@")
        self._poll_timeout = int(self.config.get("poll_timeout") or 25)
        self._sleep = sleep
        self._clock = clock
        self._client = client or httpx.AsyncClient(timeout=float(self.config.get("timeout") or 10.0))
        self._owns_client = client is None
        self._dedupe = LruDedupe(int(self.config.get("dedupe_maxsize") or 4096))
        self._offset: int | None = None
        self._bucket = TokenBucket(float(self.config.get("rate_per_sec") or 5.0), burst=5, clock=clock, sleep=sleep)
        self._loop: ReconnectLoop | None = None
        self._polling = False
        self.poll_cycles = 0

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._closed = False
        self._started = True
        if self._mode != "polling":
            return
        self._polling = True
        self._loop = ReconnectLoop(
            self._poll_once,
            sleep=self._sleep,
            base_delay=1.0,
            max_delay=30.0,
            on_error=self._on_error,
        )
        self._loop.start(name="ccp-telegram-poll")

    def _on_error(self, exc: BaseException, attempts: int) -> None:
        self._last_error = exc.code if isinstance(exc, ChannelError) else exc.__class__.__name__

    async def stop(self) -> None:
        self._closed = True
        self._polling = False
        if self._loop is not None:
            await self._loop.stop()
            self._loop = None
        if self._owns_client:
            await self._client.aclose()
        self._started = False

    # --------------------------------------------------------------- polling
    async def _poll_once(self) -> None:
        params: dict[str, Any] = {
            "timeout": self._poll_timeout,
            "allowed_updates": ["message", "edited_message"],
        }
        if self._offset is not None:
            params["offset"] = self._offset
        payload, _status, _attempts = await request_json(
            self._client,
            "GET",
            f"{self._api_base}/bot{self._token}/getUpdates",
            params=params,
            policy=RetryPolicy(max_attempts=3, base_delay=0.2),
            sleep=self._sleep,
        )
        self.poll_cycles += 1
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise ChannelError("telegram_api_error", detail={"phase": "getUpdates"})
        updates = payload.get("result") or []
        first = True
        for update in updates:
            if not isinstance(update, dict):
                continue
            if first:
                update_id = update.get("update_id")
                if isinstance(update_id, int):
                    self._offset = update_id + 1
                    first = False
            messages = await self.on_message(update)
            await self.emit(messages)
        if not updates:
            # 单元测试用 timeout=0，避免空转；生产长轮询本身会阻塞。
            await self._sleep(0.05)

    # ---------------------------------------------------------------- inbound
    async def on_message(
        self,
        payload: dict,
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        raw_body: str | bytes | None = None,
    ) -> list[InboundMessage]:
        if self._webhook_secret:
            supplied = _header(headers, "x-telegram-bot-api-secret-token")
            if supplied != self._webhook_secret:
                raise ChannelError("signature_invalid", "webhook secret mismatch")
        if not isinstance(payload, dict):
            return []
        update_id = payload.get("update_id")
        message = payload.get("message") or payload.get("edited_message") or {}
        if not isinstance(message, dict) or not message:
            return []
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None:
            return []
        key = f"tg:{update_id}" if update_id is not None else f"tg:{message.get('message_id')}"
        if not self._dedupe.check_and_add(key):
            return []
        text = str(message.get("text") or message.get("caption") or "").strip()
        images: list[str] = []
        photos = message.get("photo")
        if isinstance(photos, list) and photos:
            largest = photos[-1] if isinstance(photos[-1], dict) else {}
            if largest.get("file_id"):
                images.append(str(largest["file_id"]))
        document = message.get("document") or {}
        if not images and str(document.get("mime_type") or "").startswith("image/"):
            if document.get("file_id"):
                images.append(str(document["file_id"]))
        if not text and not images:
            return []

        sender = message.get("from") or {}
        chat_type_raw = str(chat.get("type") or "private")
        chat_type = "group" if chat_type_raw in {"group", "supergroup"} else (
            "channel" if chat_type_raw == "channel" else "private"
        )
        at_me = chat_type == "private" or (
            bool(self._bot_username) and f"@{self._bot_username}".lower() in text.lower()
        )
        reply = message.get("reply_to_message") or {}
        return [
            InboundMessage(
                platform=self.platform,
                session_id=f"telegram:chat:{chat_id}",
                platform_msg_id=str(message.get("message_id") or update_id or ""),
                text=text,
                user_id=str(sender.get("id") or ""),
                user_name=str(
                    " ".join(
                        part
                        for part in (sender.get("first_name"), sender.get("last_name"))
                        if part
                    )
                    or sender.get("username")
                    or ""
                ),
                chat_type=chat_type,
                chat_name=str(chat.get("title") or ""),
                at_me=at_me,
                is_bot=bool(sender.get("is_bot")),
                image_urls=images,
                reply_to=str(reply.get("message_id") or "") or None,
                raw={"update_id": update_id, "message_id": message.get("message_id")},
            )
        ]

    # --------------------------------------------------------------- outbound
    async def _call(self, method: str, body: dict) -> tuple[dict, int, int]:
        payload, _status, attempts = await request_json(
            self._client,
            "POST",
            f"{self._api_base}/bot{self._token}/{method}",
            json=body,
            policy=RetryPolicy(max_attempts=3, base_delay=0.2),
            sleep=self._sleep,
        )
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            description = str((payload or {}).get("description") or "telegram_error")
            raise ChannelError(
                "telegram_api_error",
                detail={"description": description[:120], "attempts": attempts},
            )
        return payload, 0, attempts

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            chat_id = chat_id_of(session_id)
            await self._bucket.acquire()
            body: dict[str, Any] = {"chat_id": chat_id, "text": str(text)}
            if kwargs.get("reply_to"):
                body["reply_to_message_id"] = int(kwargs["reply_to"])
            payload, _latency, attempts = await self._call("sendMessage", body)
            result = payload.get("result") or {}
            return SendResult(
                ok=True,
                message_id=str(result.get("message_id") or "") or None,
                attempts=attempts,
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
            chat_id = chat_id_of(session_id)
            await self._bucket.acquire()
            payload, _latency, attempts = await self._call(
                "sendPhoto",
                {"chat_id": chat_id, "photo": str(image), "caption": str(kwargs.get("caption") or "")},
            )
            result = payload.get("result") or {}
            return SendResult(
                ok=True,
                message_id=str(result.get("message_id") or "") or None,
                attempts=attempts,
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
            f"{self._api_base}/bot{self._token}/getMe",
            policy=RetryPolicy(max_attempts=1),
            sleep=self._sleep,
        )
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise ChannelError("telegram_api_error", detail={"phase": "getMe"})
        result = payload.get("result") or {}
        return {
            "ok": True,
            "platform": self.platform,
            "account": {
                "id": result.get("id"),
                "username": result.get("username"),
                "is_bot": bool(result.get("is_bot")),
            },
            "mode": self._mode,
            "attempts": attempts,
        }
