"""协议端型适配器骨架（个人 QQ / 个人微信 / 任何「本机守护进程推事件」的接入）。

和官方 API 型的区别：
1. 事件由本机协议端 POST 进控制面（`/api/channels/<platform>/event`），不是我们去轮询；
2. 协议端有自己的登录态（扫码 / 客户端登录），`health()` 要回答「协议端连上没有、登的是哪个号」；
3. 出站可能根本没实现（个人微信桥 P0 只读）——此时 `send_*` 返回稳定错误码，不要假装成功。

复制到 src/ccp/channels/<platform>.py。协议端侧的动作（装 NapCat/挂桥/扫码）写进 docs/<平台>接入.md，
不要塞进适配器——适配器只认「已经连上的协议端」。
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
    SendResult,
    chat_id_of,
    elapsed_ms,
)
from .capabilities import CAPABILITIES
from .security import LruDedupe, RetryPolicy, request_json

PLATFORM = "todo_platform"
BRIDGE_TOKEN_HEADER = "x-bridge-token"     # 个人微信桥用 X-Bridge-Token；OneBot 用 X-OneBot-Token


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
        self._bridge_token = str(self.config.get("bridge_token") or "")     # 必须进 SECRET_FIELDS
        self._bridge_url = str(self.config.get("bridge_url") or "http://127.0.0.1:todo_port").rstrip("/")
        self._self_id = str(self.config.get("self_id") or "")               # 协议端登录的账号
        self._read_only = bool(self.config.get("read_only", True))          # P0 默认只读
        self._sleep = sleep
        self._clock = clock
        self._client = client or httpx.AsyncClient(timeout=float(self.config.get("timeout") or 10.0))
        self._owns_client = client is None
        self._dedupe = LruDedupe(int(self.config.get("dedupe_maxsize") or 4096))
        self._connected = False
        self._last_seen: dict = {}

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        """协议端由用户在外部启动；这里只做一次探活，连不上不算启动失败（等它上线）。"""
        self._closed = False
        self._started = True
        try:
            await self.health()
        except ChannelError:
            pass

    async def stop(self) -> None:
        self._closed = True
        if self._owns_client:
            await self._client.aclose()
        self._started = False

    # ---------------------------------------------------------------- inbound
    async def on_message(
        self,
        payload: dict,
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        raw_body: str | bytes | None = None,
    ) -> list[InboundMessage]:
        # 1) 桥鉴权：token 必须配，否则 401（和 OneBot 一样，空 token 等于无鉴权）
        if self._bridge_token:
            supplied = _header(headers, BRIDGE_TOKEN_HEADER) or _header(headers, "authorization")
            if supplied.startswith("Bearer "):
                supplied = supplied[7:]
            if supplied != self._bridge_token:
                raise ChannelError("signature_invalid", "bridge token mismatch")
        if not isinstance(payload, dict):
            return []
        # 2) 归属校验：协议端可能同时登多个号，self_id 不符就丢弃（多开会串号）
        self_id = str(payload.get("self_id") or "")
        if self._self_id and self_id and self_id != self._self_id:
            return []
        msg_id = payload.get("message_id") or payload.get("msg_id")
        if msg_id is None:
            return []
        if not self._dedupe.check_and_add(f"{PLATFORM}:{self_id}:{msg_id}"):
            return []
        text = str(payload.get("text") or payload.get("content") or "").strip()
        if not text:
            return []
        chat = payload.get("chat") or {}
        chat_id = chat.get("id") or payload.get("chat_id") or payload.get("group_id") or payload.get("user_id")
        if chat_id is None:
            return []
        chat_type = "group" if str(chat.get("type") or payload.get("chat_type") or "") in {"group", "room"} else "private"
        return [
            InboundMessage(
                platform=self.platform,
                session_id=f"{PLATFORM}:{chat_type if chat_type == 'group' else 'private'}:{chat_id}",
                platform_msg_id=str(msg_id),
                text=text,
                user_id=str((payload.get("sender") or {}).get("id") or payload.get("user_id") or ""),
                user_name=str((payload.get("sender") or {}).get("name") or payload.get("sender_name") or ""),
                chat_type=chat_type,
                chat_name=str(chat.get("name") or ""),
                at_me=bool(payload.get("at_me")) or chat_type == "private",
                is_bot=bool(payload.get("is_bot")),
                image_urls=list(payload.get("images") or []),
                reply_to=str(payload.get("reply_to") or "") or None,
                raw={"self_id": self_id},
            )
        ]

    # --------------------------------------------------------------- outbound
    def _headers(self) -> dict[str, str]:
        out = {"content-type": "application/json"}
        if self._bridge_token:
            out[BRIDGE_TOKEN_HEADER] = self._bridge_token
        return out

    async def _post(self, path: str, body: dict) -> dict:
        payload, _status, attempts = await request_json(
            self._client, "POST", f"{self._bridge_url}{path}",
            headers=self._headers(), json=body,
            policy=RetryPolicy(max_attempts=2, base_delay=0.3), sleep=self._sleep,
        )
        if isinstance(payload, dict) and payload.get("ok") is False:
            raise ChannelError(
                str(payload.get("error") or "todo_bridge_error"),
                detail={"attempts": attempts},
            )
        return payload if isinstance(payload, dict) else {}

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        if self._read_only:
            # 桥 P0 的 /send 就是 501 read_only；如实返回，不要伪装成功
            return SendResult(ok=False, error_code="not_supported", detail={"reason": "bridge_read_only"})
        started = self._clock()
        try:
            chat_id = chat_id_of(session_id)
            payload = await self._post("/send", {"chat_id": chat_id, "text": str(text)})
            return SendResult(
                ok=True, message_id=str(payload.get("message_id") or "") or None,
                latency_ms=elapsed_ms(started),
            )
        except ChannelError as exc:
            return SendResult(ok=False, error_code=exc.code, retryable=exc.retryable,
                              latency_ms=elapsed_ms(started), detail=exc.detail)

    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult:
        if self._read_only:
            return SendResult(ok=False, error_code="not_supported", detail={"reason": "bridge_read_only"})
        return SendResult(ok=False, error_code="not_implemented")

    # ----------------------------------------------------------------- health
    async def health(self) -> dict:
        """/health 由协议端提供；回答「连上没有 + 登的哪个号」，绝不回 token。"""
        payload, _status, attempts = await request_json(
            self._client, "GET", f"{self._bridge_url}/health",
            headers=self._headers(), policy=RetryPolicy(max_attempts=1), sleep=self._sleep,
        )
        body = payload if isinstance(payload, dict) else {}
        self._connected = bool(body.get("ok"))
        self._last_seen = body
        if not self._connected:
            raise ChannelError(
                "todo_bridge_not_connected",
                detail={"status": body.get("status"), "reason": body.get("detail")},
            )
        return {
            "ok": True,
            "platform": self.platform,
            "account": {"self_id": body.get("self_id") or self._self_id, "nickname": body.get("nickname")},
            "read_only": self._read_only,
            "attempts": attempts,
        }
