"""企业微信智能机器人（AI Bot）长连接适配器。

官方 WebSocket 长连接，不需要公网回调地址：
    wss://openws.work.weixin.qq.com

凭证：企业微信后台智能机器人 API 模式 → 长连接 → BotID / Secret。
扫码流程走 work.weixin.qq.com/ai/qc/*，见 api/channel_routes.py。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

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

try:
    from aibot import WSClient, WSClientOptions
except Exception:  # pragma: no cover - 依赖缺失时由 health 报错
    WSClient = None  # type: ignore
    WSClientOptions = None  # type: ignore


class WecomAibotAdapter(ChannelAdapter):
    platform = "wecom_aibot"
    capability: ChannelCapability = CAPABILITIES["wecom_aibot"]

    def __init__(self, config: dict | None = None, *, bot_id: str = "") -> None:
        super().__init__(config, bot_id=bot_id)
        self._bot_id = str(self.config.get("bot_id") or "")
        self._secret = str(self.config.get("secret") or "")
        self._client: Any = None
        self._connected = False
        self._last_error: str | None = None
        self._started_at = 0.0
        if WSClient is None:
            raise ChannelError("credential_missing", "wecom-aibot-python-sdk is not installed")
        if not self._bot_id or not self._secret:
            raise ChannelError("credential_missing", "bot_id/secret required")

    async def start(self) -> None:
        options = WSClientOptions(
            bot_id=self._bot_id,
            secret=self._secret,
            reconnect_interval=1000,
            max_reconnect_attempts=10,
            heartbeat_interval=30000,
            request_timeout=20000,
        )
        self._client = WSClient(options)

        @self._client.on("connected")
        def _connected() -> None:
            self._connected = True
            self._started_at = time.monotonic()

        @self._client.on("disconnected")
        def _disconnected(reason: Any = "") -> None:
            self._connected = False
            self._last_error = str(reason or "")[:200]

        @self._client.on("error")
        def _error(exc: Any = "") -> None:
            self._last_error = str(exc or "")[:200]

        for event in ("message.text", "message.image", "message.mixed", "message.voice", "message.file"):
            @self._client.on(event)
            def _on_message(frame: dict, _event: str = event) -> None:
                asyncio.create_task(self._handle_frame(frame))

        await self._client.connect()
        self._started = True

    async def stop(self) -> None:
        self._started = False
        self._connected = False
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None

    async def _handle_frame(self, frame: dict) -> None:
        try:
            body = dict((frame or {}).get("body") or {})
            if not body:
                return
            chattype = str(body.get("chattype") or "single")
            is_group = chattype == "group"
            sender = str((body.get("from") or {}).get("userid") or "")
            chatid = str(body.get("chatid") or sender)
            if not chatid:
                return
            text = ""
            msgtype = str(body.get("msgtype") or "text")
            if msgtype == "text":
                text = str((body.get("text") or {}).get("content") or "").strip()
            elif msgtype == "mixed":
                parts = []
                for item in (body.get("mixed") or {}).get("msg_item") or []:
                    if isinstance(item, dict) and item.get("msgtype") == "text":
                        parts.append(str((item.get("text") or {}).get("content") or ""))
                text = "\n".join(parts).strip()
            elif msgtype == "image":
                text = "[图片]"
            elif msgtype == "voice":
                text = "[语音]"
            elif msgtype == "file":
                text = "[文件]"
            if not text:
                return
            session_id = f"wecom_aibot:{'group' if is_group else 'private'}:{chatid}"
            message = InboundMessage(
                platform="wecom_aibot",
                session_id=session_id,
                platform_msg_id=str(body.get("msgid") or ""),
                text=text,
                user_id=sender,
                user_name=sender,
                chat_type="group" if is_group else "private",
                chat_name=chatid,
                at_me=is_group,
                mentions=[],
                raw=body,
            )
            await self.emit([message])
        except Exception as exc:
            self._last_error = str(exc)[:200]

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        started = time.monotonic()
        if not text.strip():
            raise ChannelError("empty_text", "text required")
        if self._client is None or not self._connected:
            raise ChannelError("wecom_aibot_not_connected", "long connection is not ready", retryable=True)
        chatid = chat_id_of(session_id)
        chat_type = 1 if ":private:" in session_id else 2
        body = {"chatid": chatid, "chat_type": chat_type, "msgtype": "markdown", "markdown": {"content": text}}
        try:
            data = await self._client.send_message(chatid, body)
            errcode = int((data or {}).get("errcode") or 0)
            if errcode:
                raise ChannelError("wecom_aibot_api_error", str((data or {}).get("errmsg") or errcode))
            return SendResult(ok=True, message_id=str((data or {}).get("msgid") or ""), latency_ms=elapsed_ms(started))
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError("wecom_aibot_api_error", str(exc), retryable=True) from exc

    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult:
        raise ChannelError("not_supported", "wecom_aibot image send is not implemented yet")

    async def on_message(self, payload: dict, *, headers: dict[str, str] | None = None, query: dict[str, str] | None = None) -> list[InboundMessage]:
        return []

    async def health(self) -> dict:
        return {
            "ok": bool(self._connected),
            "platform": self.platform,
            "mode": "websocket",
            "connected": bool(self._connected),
            "last_error": self._last_error or "",
            "uptime": int(time.monotonic() - self._started_at) if self._started_at else 0,
        }
