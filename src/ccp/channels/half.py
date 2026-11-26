"""半适配器公共基类：代码 + 凭证位 + 回放夹具，默认不发真实请求。

``live=False`` 时不构造任何出站请求，``send_*`` 一律返回
``requires_approval``；即便显式 ``approved=True``，也必须同时 ``live=True``
才会走 ``_deliver``（平台资质审核通过后再打开），避免误发。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable

import httpx

from .base import (
    ChannelAdapter,
    ChannelCapability,
    ChannelError,
    InboundMessage,
    SendResult,
    elapsed_ms,
)
from .security import LruDedupe, RetryPolicy, request_json


class HalfAdapter(ChannelAdapter):
    capability: ChannelCapability
    default_base: str = ""
    send_text_path: str = ""
    send_image_path: str = ""

    def __init__(
        self,
        config: dict | None = None,
        *,
        bot_id: str = "",
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], asyncio.Future] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(config, bot_id=bot_id)
        self._base = str(self.config.get("api_base") or self.default_base).rstrip("/")
        self._client = client
        self._owns_client = client is None
        self._sleep = sleep or asyncio.sleep
        self._clock = clock
        self._dedupe = LruDedupe(int(self.config.get("dedupe_maxsize") or 4096))
        self.live = bool(self.config.get("live", False))
        self.approved = bool(self.config.get("approved", False))

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        # 半适配器不建立连接、不轮询，等平台资质与 live=True。
        self._closed = False
        self._started = True

    async def stop(self) -> None:
        self._closed = True
        if self._owns_client and self._client is not None:
            await self._client.aclose()
        self._client = None
        self._started = False

    def _headers(self) -> dict[str, str]:
        token = str(self.config.get("access_token") or self.config.get("client_token") or "")
        return {"content-type": "application/json", "authorization": f"Bearer {token}"}

    def build_request(self, operation: str, payload: dict) -> dict:
        """只构造请求（给后台/夹具联调用），绝不执行。"""
        path = self.send_text_path if operation == "send_text" else self.send_image_path
        return {
            "method": "POST",
            "url": f"{self._base}{path}" if path else "",
            "headers": self._headers(),
            "json": dict(payload or {}),
            "executed": False,
            "live": self.live,
            "approved": self.approved,
        }

    async def _deliver(self, operation: str, payload: dict) -> SendResult:
        if not self.live or not self.approved:
            return SendResult(ok=False, error_code="requires_approval", retryable=False)
        request = self.build_request(operation, payload)
        if not request["url"]:
            return SendResult(ok=False, error_code="not_supported")
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=float(self.config.get("timeout") or 10.0))
        started = self._clock()
        try:
            data, _status, attempts = await request_json(
                self._client,
                "POST",
                request["url"],
                headers=request["headers"],
                json=request["json"],
                policy=RetryPolicy(max_attempts=3, base_delay=0.3),
                sleep=self._sleep,
            )
            body = data if isinstance(data, dict) else {}
            return SendResult(
                ok=True,
                message_id=str(body.get("msg_id") or body.get("data", {}).get("msg_id") or "") or None,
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

    # --------------------------------------------------------------- outbound
    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        return await self._deliver("send_text", {"to_user": session_id, "content": str(text)})

    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult:
        if not str(image or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        return await self._deliver("send_image", {"to_user": session_id, "image": str(image)})

    # ----------------------------------------------------------------- health
    async def health(self) -> dict:
        return {
            "ok": False,
            "platform": self.platform,
            "error_code": "requires_approval",
            "detail": {
                "live": self.live,
                "approved": self.approved,
                "reason": self.capability.notes,
            },
        }

    # ---------------------------------------------------------------- helpers
    def _remember(self, key: str) -> bool:
        return self._dedupe.check_and_add(f"{self.platform}:{key}")
