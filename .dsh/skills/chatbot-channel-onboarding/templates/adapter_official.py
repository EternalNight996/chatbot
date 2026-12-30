"""官方 API 型适配器骨架（HTTP / 长轮询 / webhook / WS 都能套）。

照 telegram.py 的形状抄：只做协议翻译，不写库，验签/去重/限速/重连都在本类内。
复制到 src/ccp/channels/<platform>.py，替换 todo_todo 处，然后按 SKILL.md 第 3 步登记 5 处表。

必测（templates/test_channel.py）：验签失败 / 幂等 / 429 退避 / 5xx 重试 /
断线重连 / 空内容拒绝 / health 不含 token。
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

PLATFORM = "todo_platform"          # 与 capabilities.CAPABILITIES 的键一致
SESSION_KIND = "chat"                # session_id = f"{PLATFORM}:{SESSION_KIND}:{chat_id}"


def _header(headers: dict[str, str] | None, name: str) -> str:
    if not headers:
        return ""
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value or "")
    return ""


class TodoAdapter(ChannelAdapter):
    platform = PLATFORM
    capability: ChannelCapability = CAPABILITIES[PLATFORM]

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
        # 每个 config.get 的键都必须在 registry.PUBLIC_FIELDS 或 SECRET_FIELDS[PLATFORM] 里，
        # 否则 configure() 静默丢弃（channel_wiring_check C7/C7b 会抓）。
        token = str(self.config.get("bot_token") or "")   # todo_todo
        if not token:
            raise ChannelError("credential_missing", "bot_token required")
        self._token = token
        self._api_base = str(self.config.get("api_base") or "todo_https_api_example_com").rstrip("/")
        self._mode = str(self.config.get("mode") or "polling").lower()   # polling | webhook
        self._webhook_secret = str(self.config.get("webhook_secret") or "")
        self._poll_timeout = int(self.config.get("poll_timeout") or 25)
        self._sleep = sleep
        self._clock = clock
        self._client = client or httpx.AsyncClient(timeout=float(self.config.get("timeout") or 10.0))
        self._owns_client = client is None
        self._dedupe = LruDedupe(int(self.config.get("dedupe_maxsize") or 4096))
        self._offset: str | int | None = None
        self._bucket = TokenBucket(
            float(self.config.get("rate_per_sec") or 5.0), burst=5, clock=clock, sleep=sleep
        )
        self._loop: ReconnectLoop | None = None
        self.poll_cycles = 0

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._closed = False
        self._started = True
        if self._mode != "polling":
            return
        self._loop = ReconnectLoop(
            self._poll_once, sleep=self._sleep, base_delay=1.0, max_delay=30.0,
            on_error=self._on_error,
        )
        self._loop.start(name=f"ccp-{PLATFORM}-poll")

    def _on_error(self, exc: BaseException, attempts: int) -> None:
        self._last_error = exc.code if isinstance(exc, ChannelError) else exc.__class__.__name__

    async def stop(self) -> None:
        self._closed = True
        if self._loop is not None:
            await self._loop.stop()
            self._loop = None
        if self._owns_client:
            await self._client.aclose()
        self._started = False

    # --------------------------------------------------------------- polling
    async def _poll_once(self) -> None:
        params: dict[str, Any] = {"timeout": self._poll_timeout}
        if self._offset is not None:
            params["offset"] = self._offset
        payload, _status, _attempts = await request_json(
            self._client, "GET", f"{self._api_base}/todo_updates",
            params=params, policy=RetryPolicy(max_attempts=3, base_delay=0.2), sleep=self._sleep,
        )
        self.poll_cycles += 1
        if not isinstance(payload, dict):
            raise ChannelError("todo_api_error", detail={"phase": "poll"})
        for update in payload.get("result") or []:
            if not isinstance(update, dict):
                continue
            messages = await self.on_message(update)
            await self.emit(messages)
        if not payload.get("result"):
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
        # 1) 验签：webhook 模式必须校验，失败抛 signature_invalid（401）
        if self._webhook_secret:
            if _header(headers, "todo_x_signature_header") != self._webhook_secret:
                raise ChannelError("signature_invalid", "signature mismatch")
        if not isinstance(payload, dict):
            return []
        # 2) 取宿主要字段（ID / 文本 / 发送者 / 群）
        msg = payload.get("message") or {}
        chat_id = msg.get("chat_id") or payload.get("chat_id")
        if chat_id is None:
            return []
        # 3) 幂等：平台事件 id 优先，退化用消息 id
        key = f"{PLATFORM}:{payload.get('event_id') or msg.get('message_id')}"
        if not self._dedupe.check_and_add(key):
            return []
        text = str(msg.get("text") or "").strip()
        if not text:
            return []   # 空内容不入站，避免下游空回复
        sender = msg.get("from") or {}
        chat_type = "group" if str(payload.get("chat_type") or "") in {"group", "supergroup"} else "private"
        return [
            InboundMessage(
                platform=self.platform,
                session_id=f"{PLATFORM}:{SESSION_KIND}:{chat_id}",
                platform_msg_id=str(msg.get("message_id") or ""),
                text=text,
                user_id=str(sender.get("id") or ""),
                user_name=str(sender.get("name") or ""),
                chat_type=chat_type,
                chat_name=str(payload.get("chat_name") or ""),
                at_me=chat_type == "private" or bool(payload.get("at_me")),
                is_bot=bool(sender.get("is_bot")),
                reply_to=str(msg.get("reply_to") or "") or None,
                raw={"event_id": payload.get("event_id")},
            )
        ]

    # --------------------------------------------------------------- outbound
    async def _call(self, method: str, body: dict) -> tuple[dict, int]:
        payload, _status, attempts = await request_json(
            self._client, "POST", f"{self._api_base}/{method}",
            json=body, policy=RetryPolicy(max_attempts=3, base_delay=0.2), sleep=self._sleep,
        )
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise ChannelError("todo_api_error", detail={"phase": method, "attempts": attempts})
        return payload, attempts

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")   # 空内容不发请求
        started = self._clock()
        try:
            chat_id = chat_id_of(session_id)
            await self._bucket.acquire()
            payload, attempts = await self._call("todo_sendtext", {"chat_id": chat_id, "text": str(text)})
            result = payload.get("result") or {}
            return SendResult(
                ok=True, message_id=str(result.get("message_id") or "") or None,
                attempts=attempts, latency_ms=elapsed_ms(started),
            )
        except ChannelError as exc:
            return SendResult(
                ok=False, error_code=exc.code, retryable=exc.retryable,
                attempts=int(exc.detail.get("attempts") or 1),
                latency_ms=elapsed_ms(started), detail=exc.detail,
            )

    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult:
        if not str(image or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            chat_id = chat_id_of(session_id)
            await self._bucket.acquire()
            payload, attempts = await self._call(
                "todo_sendimage",
                {"chat_id": chat_id, "image": str(image), "caption": str(kwargs.get("caption") or "")},
            )
            result = payload.get("result") or {}
            return SendResult(
                ok=True, message_id=str(result.get("message_id") or "") or None,
                attempts=attempts, latency_ms=elapsed_ms(started),
            )
        except ChannelError as exc:
            return SendResult(
                ok=False, error_code=exc.code, retryable=exc.retryable,
                attempts=int(exc.detail.get("attempts") or 1),
                latency_ms=elapsed_ms(started), detail=exc.detail,
            )

    # ----------------------------------------------------------------- health
    async def health(self) -> dict:
        """只读探活。返回体里绝不出现 token；registry._sanitize_detail 会再兜一层。"""
        payload, _status, attempts = await request_json(
            self._client, "GET", f"{self._api_base}/todo_getme",
            policy=RetryPolicy(max_attempts=1), sleep=self._sleep,
        )
        if not isinstance(payload, dict):
            raise ChannelError("todo_api_error", detail={"phase": "health"})
        return {
            "ok": True,
            "platform": self.platform,
            "account": {"id": (payload.get("result") or {}).get("id")},
            "mode": self._mode,
            "attempts": attempts,
        }
