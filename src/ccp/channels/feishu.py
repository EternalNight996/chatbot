"""飞书自建应用适配器。

- 收：事件订阅 v2 webhook（``X-Lark-Signature`` + ``encrypt`` AES 解密），
  以及可选的 JSON 长连接（``event_ws_url``，断线指数重连）；
- 发：租户 token + ``/open-apis/im/v1/messages`` 文本/图片；
- 图片：先 ``/open-apis/im/v1/images`` 上传拿 ``image_key`` 再发；
- 幂等：event_id / message_id。
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import json
import logging
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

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
from ..ids import new_id, now_ms
from .security import LruDedupe, RetryPolicy, TokenBucket, request_json

logger = logging.getLogger(__name__)

# 提前 60s 刷新租户 token，和 _refresh_token 里的 0.8 TTL 系数配合。
TOKEN_REFRESH_MARGIN = 60.0


def _header(headers: dict[str, str] | None, name: str) -> str:
    if not headers:
        return ""
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value or "")
    return ""


def _unpad_pkcs7(data: bytes) -> bytes:
    if not data:
        raise ChannelError("decrypt_failed", "empty ciphertext")
    pad = data[-1]
    if pad < 1 or pad > 16 or pad > len(data):
        raise ChannelError("decrypt_failed", "bad padding")
    return data[:-pad]


def decrypt_feishu(encrypt_key: str, encrypted: str) -> dict:
    key = hashlib.sha256(str(encrypt_key).encode("utf-8")).digest()
    raw = base64.b64decode(str(encrypted))
    if len(raw) < 32:
        raise ChannelError("decrypt_failed", "ciphertext too short")
    iv, body = raw[:16], raw[16:]
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    plain = _unpad_pkcs7(decryptor.update(body) + decryptor.finalize())
    try:
        data = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ChannelError("decrypt_failed", "plaintext is not json") from None
    return data if isinstance(data, dict) else {}


class FeishuRawAdapter(ChannelAdapter):
    """手写回退路径（feishu_impl=raw）：JSON 帧长连接 + webhook 验签/解密。"""

    platform = "feishu"
    capability: ChannelCapability = CAPABILITIES["feishu"]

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
        self._app_id = str(self.config.get("app_id") or "")
        self._app_secret = str(self.config.get("app_secret") or "")
        if not self._app_id or not self._app_secret:
            raise ChannelError("credential_missing", "app_id/app_secret required")
        self._verification_token = str(self.config.get("verification_token") or "")
        self._encrypt_key = str(self.config.get("encrypt_key") or "")
        self._api_base = str(self.config.get("api_base") or "https://open.feishu.cn").rstrip("/")
        self._event_ws_url = str(self.config.get("event_ws_url") or "")
        self._bot_open_id = str(self.config.get("bot_open_id") or "")
        self._sleep = sleep
        self._clock = clock
        self._client = client or httpx.AsyncClient(timeout=float(self.config.get("timeout") or 10.0))
        self._owns_client = client is None
        self._ws_factory = ws_factory or self._default_ws_factory
        self._dedupe = LruDedupe(int(self.config.get("dedupe_maxsize") or 4096))
        self._bucket = TokenBucket(float(self.config.get("rate_per_sec") or 5.0), burst=5, clock=clock, sleep=sleep)
        self._token = ""
        self._token_expiry = 0.0
        self._token_loop: ReconnectLoop | None = None
        self._ws_loop: ReconnectLoop | None = None
        self.ws_connects = 0

    @staticmethod
    def _default_ws_factory(url: str):
        import websockets

        return websockets.connect(url, ping_interval=None, max_size=2 ** 23)

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._closed = False
        self._started = True
        self._token_loop = ReconnectLoop(
            self._token_keepalive,
            sleep=self._sleep,
            base_delay=1.0,
            max_delay=60.0,
            on_error=self._on_error,
        )
        self._token_loop.start(name="ccp-feishu-token")
        if self._event_ws_url:
            self._ws_loop = ReconnectLoop(
                self._ws_once,
                sleep=self._sleep,
                base_delay=1.0,
                max_delay=60.0,
                on_error=self._on_error,
            )
            self._ws_loop.start(name="ccp-feishu-ws")

    def _on_error(self, exc: BaseException, attempts: int) -> None:
        self._last_error = exc.code if isinstance(exc, ChannelError) else exc.__class__.__name__

    async def stop(self) -> None:
        self._closed = True
        for loop in (self._token_loop, self._ws_loop):
            if loop is not None:
                await loop.stop()
        self._token_loop = None
        self._ws_loop = None
        if self._owns_client:
            await self._client.aclose()
        self._started = False

    # ------------------------------------------------------------------ token
    async def _refresh_token(self) -> None:
        payload, _status, _attempts = await request_json(
            self._client,
            "POST",
            f"{self._api_base}/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": self._app_id, "app_secret": self._app_secret},
            policy=RetryPolicy(max_attempts=3, base_delay=0.2),
            sleep=self._sleep,
        )
        data = payload if isinstance(payload, dict) else {}
        if int(data.get("code") or 0) != 0 or not data.get("tenant_access_token"):
            raise ChannelError("feishu_auth_error", detail={"code": data.get("code")})
        self._token = str(data["tenant_access_token"])
        self._token_expiry = self._clock() + max(60.0, float(data.get("expire") or 7200) * 0.8)

    async def _ensure_token(self) -> str:
        if self._token and self._clock() < self._token_expiry:
            return self._token
        await self._refresh_token()
        return self._token

    async def _token_keepalive(self) -> None:
        """刷新租户 token 后睡到下一个刷新窗口。

        ``ReconnectLoop`` 在 step 成功返回后会立即进入下一轮；token 刷新是一次性
        步骤，必须由 step 自己阻塞到 ``expiry - TOKEN_REFRESH_MARGIN``，否则
        ``start()`` 会对 token 端点忙循环（实测约 178 次/秒）。
        """
        if not self._token or self._clock() >= self._token_expiry - TOKEN_REFRESH_MARGIN:
            await self._refresh_token()
        delay = max(1.0, self._token_expiry - self._clock() - TOKEN_REFRESH_MARGIN)
        await self._sleep(delay)

    @property
    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", "content-type": "application/json"}

    # --------------------------------------------------------- long connection
    async def _ws_once(self) -> None:
        async with self._ws_factory(self._event_ws_url) as ws:
            self.ws_connects += 1
            await ws.send(json.dumps({"type": "handshake", "app_id": self._app_id}))
            async for raw in ws:
                if not raw:
                    continue
                try:
                    frame = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if not isinstance(frame, dict):
                    continue
                if frame.get("type") == "event" and isinstance(frame.get("event"), dict):
                    payload = {"schema": "2.0", "header": frame.get("header") or {}, "event": frame.get("event") or {}}
                    messages = await self.on_message(payload)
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
        if self._encrypt_key:
            body_text = (
                raw_body.decode("utf-8", "replace")
                if isinstance(raw_body, (bytes, bytearray))
                else str(raw_body or "")
            )
            timestamp = _header(headers, "x-lark-request-timestamp")
            nonce = _header(headers, "x-lark-request-nonce")
            signature = _header(headers, "x-lark-signature")
            if raw_body is not None and not signature:
                raise ChannelError("signature_invalid", "lark signature missing")
            if signature:
                expected = hashlib.sha256(
                    f"{timestamp}{nonce}{self._encrypt_key}{body_text}".encode("utf-8")
                ).hexdigest()
                if expected != signature:
                    raise ChannelError("signature_invalid", "lark signature mismatch")
        if "encrypt" in payload:
            if not self._encrypt_key:
                raise ChannelError("decrypt_failed", "encrypt_key not configured")
            payload = decrypt_feishu(self._encrypt_key, str(payload.get("encrypt") or ""))
        header = payload.get("header") or {}
        token = str(
            payload.get("token")
            or header.get("token")
            or _header(headers, "x-lark-request-token")
            or ""
        )
        if self._verification_token:
            if token != self._verification_token:
                raise ChannelError("signature_invalid", "verification token mismatch")
        elif not self._encrypt_key:
            # 既没有 token 也没有加密密钥时，任何匿名 POST 都能伪造事件。
            raise ChannelError("signature_invalid", "feishu verification not configured")

        event_type = str(header.get("event_type") or payload.get("type") or "")
        event = payload.get("event") or {}
        if event_type != "im.message.receive_v1" or not isinstance(event, dict):
            return []
        message = event.get("message") or {}
        message_id = str(message.get("message_id") or header.get("event_id") or "")
        if not message_id or not self._dedupe.check_and_add(f"fs:{message_id}"):
            return []
        chat_id = str(message.get("chat_id") or "")
        if not chat_id:
            return []
        message_type = str(message.get("message_type") or "")
        try:
            content = json.loads(message.get("content") or "{}")
        except (TypeError, ValueError):
            content = {}
        text = ""
        images: list[str] = []
        if message_type == "text":
            text = str(content.get("text") or "").strip()
        elif message_type == "post":
            text = _post_text(content)
        elif message_type == "image":
            image_key = str(content.get("image_key") or "")
            if image_key:
                images.append(image_key)
        if not text and not images:
            return []

        sender = event.get("sender") or {}
        sender_id = sender.get("sender_id") or {}
        mentions = message.get("mentions") or []
        mentioned_ids = {
            str(item.get("id", {}).get("open_id") or "")
            for item in mentions
            if isinstance(item, dict)
        }
        chat_type = "private" if str(message.get("chat_type") or "") == "p2p" else "group"
        return [
            InboundMessage(
                platform=self.platform,
                session_id=f"feishu:chat:{chat_id}",
                platform_msg_id=message_id,
                text=text,
                user_id=str(sender_id.get("open_id") or ""),
                user_name=str(sender_id.get("user_id") or sender_id.get("open_id") or ""),
                chat_type=chat_type,
                chat_name=str(message.get("chat_id") or ""),
                at_me=bool(self._bot_open_id and self._bot_open_id in mentioned_ids),
                mentions=sorted(item for item in mentioned_ids if item),
                is_bot=str(sender.get("sender_type") or "") == "bot",
                image_urls=images,
                reply_to=str(message.get("parent_id") or "") or None,
                raw={"event_id": header.get("event_id"), "message_type": message_type},
            )
        ]

    # --------------------------------------------------------------- outbound
    async def _api(self, method: str, path: str, **kwargs: Any) -> dict:
        await self._ensure_token()
        payload, _status, attempts = await request_json(
            self._client,
            method,
            f"{self._api_base}{path}",
            headers={**self._auth_headers, **(kwargs.pop("headers", {}) or {})},
            policy=RetryPolicy(max_attempts=3, base_delay=0.2),
            sleep=self._sleep,
            **kwargs,
        )
        data = payload if isinstance(payload, dict) else {}
        if int(data.get("code") or 0) != 0:
            raise ChannelError(
                "feishu_api_error",
                detail={"code": data.get("code"), "attempts": attempts},
            )
        return {**data, "_attempts": attempts}

    async def _send_message(self, chat_id: str, msg_type: str, content: dict) -> dict:
        return await self._api(
            "POST",
            "/open-apis/im/v1/messages?receive_id_type=chat_id",
            json={
                "receive_id": chat_id,
                "msg_type": msg_type,
                "content": json.dumps(content, ensure_ascii=False),
            },
        )

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            chat_id = chat_id_of(session_id)
            await self._bucket.acquire()
            data = await self._send_message(chat_id, "text", {"text": str(text)})
            message_id = ((data.get("data") or {}).get("message_id")) or None
            return SendResult(
                ok=True,
                message_id=str(message_id) if message_id else None,
                attempts=int(data.get("_attempts") or 1),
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

    async def _upload_image(self, image: str) -> str:
        data_bytes: bytes | None = None
        if str(image).startswith("img_"):
            return str(image)
        if str(image).startswith("base64:"):
            data_bytes = base64.b64decode(str(image)[len("base64:"):])
        else:
            path = Path(str(image))
            if path.is_file():
                data_bytes = path.read_bytes()
        if not data_bytes:
            raise ChannelError("image_source_unsupported", "expect image_key, base64: or local file")
        await self._ensure_token()
        payload, _status, attempts = await request_json(
            self._client,
            "POST",
            f"{self._api_base}/open-apis/im/v1/images",
            headers={"Authorization": f"Bearer {self._token}"},
            data={"image_type": "message"},
            files={"image": ("image.png", data_bytes, "application/octet-stream")},
            policy=RetryPolicy(max_attempts=2, base_delay=0.2),
            sleep=self._sleep,
        )
        data = payload if isinstance(payload, dict) else {}
        image_key = str((data.get("data") or {}).get("image_key") or "")
        if int(data.get("code") or 0) != 0 or not image_key:
            raise ChannelError("feishu_upload_error", detail={"code": data.get("code"), "attempts": attempts})
        return image_key

    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult:
        if not str(image or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            chat_id = chat_id_of(session_id)
            await self._bucket.acquire()
            image_key = await self._upload_image(str(image))
            data = await self._send_message(chat_id, "image", {"image_key": image_key})
            message_id = ((data.get("data") or {}).get("message_id")) or None
            return SendResult(
                ok=True,
                message_id=str(message_id) if message_id else None,
                attempts=int(data.get("_attempts") or 1),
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
        await self._ensure_token()
        payload, _status, attempts = await request_json(
            self._client,
            "GET",
            f"{self._api_base}/open-apis/bot/v3/info",
            headers={"Authorization": f"Bearer {self._token}"},
            policy=RetryPolicy(max_attempts=1),
            sleep=self._sleep,
        )
        data = payload if isinstance(payload, dict) else {}
        if int(data.get("code") or 0) != 0:
            raise ChannelError("feishu_api_error", detail={"code": data.get("code")})
        bot = data.get("bot") or data.get("data") or {}
        return {
            "ok": True,
            "platform": self.platform,
            "account": {
                "app_id": self._app_id,
                "name": bot.get("app_name") or bot.get("name"),
                "open_id": bot.get("open_id"),
            },
            "long_connection": bool(self._event_ws_url),
            "attempts": attempts,
        }


def _post_text(content: dict) -> str:
    """富文本 post：取所有 text 节点，保持出现顺序。"""
    parts: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("tag") == "text" and node.get("text"):
                parts.append(str(node["text"]))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(content)
    return "".join(parts).strip()

class FeishuSdkAdapter(ChannelAdapter):
    """默认路径（feishu_impl=sdk）：lark-channel-sdk 的 FeishuChannel 薄封装。

    连接层、WebSocket 心跳/重连、事件去重、卡片回流均由 SDK 负责；
    本类只做 ChannelAdapter 协议映射、入站归一化、出站限流和统一错误码。
    """

    platform = "feishu"
    capability: ChannelCapability = CAPABILITIES["feishu"]

    def __init__(
        self,
        config: dict | None = None,
        *,
        bot_id: str = "",
        channel: Any = None,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(config, bot_id=bot_id)
        self._app_id = str(self.config.get("app_id") or "")
        self._app_secret = str(self.config.get("app_secret") or "")
        if not self._app_id or not self._app_secret:
            raise ChannelError("credential_missing", "app_id/app_secret required")
        self._encrypt_key = str(self.config.get("encrypt_key") or "")
        self._verification_token = str(self.config.get("verification_token") or "")
        self._api_base = str(self.config.get("api_base") or "https://open.feishu.cn").rstrip("/")
        self._bot_open_id = str(self.config.get("bot_open_id") or "")
        transport = str(self.config.get("transport") or "ws").lower()
        self._transport = transport if transport in {"ws", "webhook"} else "ws"
        self._sleep = sleep
        self._clock = clock
        self._dedupe = LruDedupe(int(self.config.get("dedupe_maxsize") or 4096))
        self._bucket = TokenBucket(
            float(self.config.get("rate_per_sec") or 5.0), burst=5, clock=clock, sleep=sleep
        )
        self._channel: Any = channel or self._build_channel()
        self._callback_registered = False
        self._sdk_ready = False
        self._sdk_loop: asyncio.AbstractEventLoop | None = None
        self._control_loop: asyncio.AbstractEventLoop | None = None

    @staticmethod
    def _is_ready(channel: Any) -> bool:
        """Read SDK readiness without assuming property vs method.

        lark-channel-sdk 1.4.0 exposes ``is_ready`` as a property. Older
        adapters/tests used a callable. This is the single accessor used by
        start and health; do not duplicate the shape handling.
        """
        value = getattr(channel, "is_ready", False)
        return bool(value() if callable(value) else value)

    def _ensure_sdk_loop(self) -> None:
        """Give the SDK's WSClient its own loop, never the control-plane loop.

        lark-channel-sdk 1.4.0's ``ws.client`` module captures an event loop at
        import time and its synchronous ``WSClient.start`` calls
        ``run_until_complete`` on it. If imported inside the running FastAPI
        loop, that loop gets captured and ``loop.stop()`` tears down the
        control plane. Point the SDK at a dedicated, initially idle loop before
        ``start_background`` runs.
        """
        if self._sdk_loop is not None:
            return
        from lark_channel.ws import client as ws_client

        loop = asyncio.new_event_loop()
        ws_client.loop = loop
        self._sdk_loop = loop

    def _build_channel(self) -> Any:
        try:
            from lark_channel import FeishuChannel, OutboundConfig, RetryConfig, SecurityConfig
        except ImportError:  # pragma: no cover - 依赖缺失时明确报错，不静默换 raw
            raise ChannelError("sdk_unavailable", "lark-channel-sdk not installed") from None
        return FeishuChannel(
            app_id=self._app_id,
            app_secret=self._app_secret,
            encrypt_key=self._encrypt_key or None,
            verification_token=self._verification_token or None,
            domain=self._api_base,
            transport=self._transport,
            security=SecurityConfig(mode="strict"),
            # 与 raw 路径保持同一套出站重试口径：3 次、指数 200ms 起。
            outbound=OutboundConfig(retry=RetryConfig(max_attempts=3, base_delay_ms=200)),
        )

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._closed = False
        self._control_loop = asyncio.get_running_loop()
        self._register_callback()
        try:
            self._ensure_sdk_loop()
            starter = getattr(self._channel, "start_background", None)
            if starter is None:
                raise ChannelError(
                    "sdk_contract_unsupported",
                    "lark-channel-sdk 1.4.0 start_background is required",
                )
            result = starter(timeout=float(self.config.get("connect_timeout") or 30.0))
            if inspect.isawaitable(result):
                await result
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError(
                "feishu_sdk_connect_failed", detail={"error": exc.__class__.__name__}
            ) from None
        self._sdk_ready = self._is_ready(self._channel)
        if not self._sdk_ready:
            raise ChannelError("feishu_not_ready")
        self._started = True

    CHAT_ENTERED_EVENT = "im.chat.access_event.bot_p2p_chat_entered_v1"

    def _register_callback(self) -> None:
        if self._callback_registered:
            return
        self._channel.on("message", self._on_sdk_message)
        raw_subscribe = getattr(self._channel, "on_raw_event", None)
        if callable(raw_subscribe):
            raw_subscribe(self.CHAT_ENTERED_EVENT, self._on_sdk_chat_entered)
        self._callback_registered = True

    def _on_sdk_chat_entered(self, payload: Any) -> None:
        """Bridge the SDK raw event onto the control-plane loop.

        The raw subscription runs on the SDK background loop; the registry's
        ingest writer is bound to the control plane. Schedule one coroutine
        back and do not swallow failures: the future logs its exception.
        """
        loop = self._control_loop
        if loop is None or not loop.is_running():
            raise RuntimeError("feishu control loop is not running")
        future = asyncio.run_coroutine_threadsafe(
            self._handle_sdk_chat_entered(payload), loop
        )
        future.add_done_callback(self._chat_entered_done)

    @staticmethod
    def _chat_entered_done(future: Any) -> None:
        try:
            future.result()
        except Exception:
            import logging

            logging.getLogger(__name__).exception("feishu chat.entered handler failed")

    @staticmethod
    def _sdk_value(data: Any, *names: str) -> str:
        for name in names:
            value = data.get(name) if isinstance(data, dict) else getattr(data, name, None)
            if value:
                return str(value)
        return ""

    async def _handle_sdk_chat_entered(self, payload: Any) -> None:
        data = payload if isinstance(payload, dict) else {}
        event = data.get("event") if isinstance(data.get("event"), dict) else data
        operator = event.get("operator") if isinstance(event, dict) else None
        if not isinstance(operator, dict):
            operator = data.get("operator") if isinstance(data.get("operator"), dict) else {}
        operator_id = operator.get("operator_id") if isinstance(operator, dict) else {}
        if not isinstance(operator_id, dict):
            operator_id = {}
        open_id = (
            self._sdk_value(operator, "open_id")
            or self._sdk_value(operator_id, "open_id", "user_id")
            or self._sdk_value(data, "open_id")
        )
        open_chat_id = (
            self._sdk_value(event, "open_chat_id", "chat_id")
            or self._sdk_value(data, "open_chat_id", "chat_id")
            or self._sdk_value((event or {}).get("chat") if isinstance(event, dict) else None,
                               "chat_id", "open_chat_id")
        )
        if not open_id and not open_chat_id:
            return
        now = now_ms()
        session_id = (
            f"feishu:chat:{open_chat_id}" if open_chat_id
            else f"feishu:user:{open_id}"
        )
        await self.emit_event({
            "ts": now,
            "bot_id": self.bot_id,
            "platform": self.platform,
            "kind": "chat.entered",
            "session_id": session_id,
            "trace_id": new_id("tr"),
            "level": "info",
            "payload": {
                "open_id": open_id,
                "open_chat_id": open_chat_id,
                "event_type": self.CHAT_ENTERED_EVENT,
                "ts": now,
            },
        })

    async def stop(self) -> None:
        self._closed = True
        try:
            disconnect = getattr(self._channel, "disconnect", None)
            if disconnect is not None:
                await disconnect()
            else:  # pragma: no cover
                result = self._channel.stop()
                if inspect.isawaitable(result):
                    await result
        except Exception:
            pass
        self._sdk_ready = False
        self._started = False

    # ---------------------------------------------------------------- inbound
    def _on_sdk_message(self, message: Any) -> Any:
        """Bridge the SDK-loop message callback onto the control-plane loop.

        lark-channel-sdk 1.4.0 invokes ``on("message")`` handlers on its own
        background loop. ``Ingest``/``Writer``/``AutoReply`` are bound to the
        control plane, so awaiting ``emit`` here stores the raw event but the
        writer future never resolves on the control loop — the message row and
        reply pipeline silently stop. This is the same bridge already used by
        ``_on_sdk_chat_entered``.
        """
        try:
            normalized = self._normalize_sdk_message(message)
        except Exception:
            logger.exception("feishu sdk message normalize failed")
            return None
        if normalized is None:
            return None
        loop = self._control_loop
        if loop is None or not loop.is_running():
            logger.error("feishu sdk message dropped: control loop not running")
            return None
        future = asyncio.run_coroutine_threadsafe(self.emit([normalized]), loop)
        future.add_done_callback(self._sdk_message_done)
        return None

    @staticmethod
    def _sdk_message_done(future: Any) -> None:
        try:
            future.result()
        except Exception:
            logger.exception("feishu sdk message ingest failed")

    def _normalize_sdk_message(self, message: Any) -> InboundMessage | None:
        message_id = str(
            getattr(message, "message_id", None) or getattr(message, "id", "") or ""
        )
        if not message_id or not self._dedupe.check_and_add(f"fs:{message_id}"):
            return None
        conversation = getattr(message, "conversation", None)
        chat_id = str(getattr(message, "chat_id", "") or getattr(conversation, "chat_id", "") or "")
        if not chat_id:
            return None
        text = str(getattr(message, "content_text", "") or "").strip()
        images: list[str] = []
        for resource in getattr(message, "resources", None) or []:
            kind = str(getattr(resource, "type", "") or "")
            key = str(getattr(resource, "file_key", "") or "")
            if kind == "image" and key:
                images.append(key)
        if not text and not images:
            return None
        chat_type_raw = str(getattr(message, "chat_type", "") or "")
        chat_type = "private" if chat_type_raw in {"p2p", "private"} else "group"
        sender_id = str(getattr(message, "sender_id", "") or "")
        sender_name = str(getattr(message, "sender_name", "") or "")
        at_me = bool(getattr(message, "mentioned_bot", False)) or chat_type == "private"
        return InboundMessage(
            platform=self.platform,
            session_id=f"feishu:chat:{chat_id}",
            platform_msg_id=message_id,
            text=text,
            user_id=sender_id,
            user_name=sender_name,
            chat_type=chat_type,
            chat_name=chat_id,
            at_me=at_me,
            is_bot=bool(getattr(message, "sender_is_bot", False)),
            image_urls=images,
            reply_to=str(getattr(message, "reply_to_message_id", "") or "") or None,
            raw={"sdk": "lark_channel", "raw_type": getattr(message, "raw_content_type", "")},
        )

    async def on_message(
        self,
        payload: dict,
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        raw_body: str | bytes | None = None,
    ) -> list[InboundMessage]:
        """把 webhook 请求交给 SDK dispatcher；事件由 ``on("message")`` 回调入站。"""
        if raw_body is None:
            raw_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        body = raw_body.encode("utf-8") if isinstance(raw_body, str) else bytes(raw_body)
        handler = getattr(self._channel, "handle_webhook_request", None)
        if handler is None:  # pragma: no cover - 纯长连接模式没有 HTTP 回调
            return []
        status, _response = await handler(dict(headers or {}), body)
        if status in (401, 403):
            raise ChannelError("signature_invalid", "feishu webhook rejected", status=status)
        if status >= 400:
            raise ChannelError("bad_payload", "feishu webhook rejected", status=status)
        return []

    # --------------------------------------------------------------- outbound
    @staticmethod
    def _image_source(image: str) -> Any:
        if image.startswith("base64:"):
            return base64.b64decode(image[len("base64:"):])
        return image

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            chat_id = chat_id_of(session_id)
            await self._bucket.acquire()
            opts = {"reply_to": str(kwargs["reply_to"])} if kwargs.get("reply_to") else None
            result = await self._channel.send(chat_id, {"text": str(text)}, opts)
            ok = bool(getattr(result, "success", False))
            error = getattr(result, "error", None)
            if not ok:
                raise ChannelError(
                    "feishu_send_failed",
                    detail={"code": getattr(error, "code", None)} if error is not None else {},
                )
            return SendResult(
                ok=True,
                message_id=str(getattr(result, "message_id", "") or "") or None,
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
        except Exception as exc:
            return SendResult(
                ok=False,
                error_code="feishu_send_failed",
                latency_ms=elapsed_ms(started),
                detail={"error": exc.__class__.__name__},
            )

    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult:
        if not str(image or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            chat_id = chat_id_of(session_id)
            await self._bucket.acquire()
            payload: dict[str, Any] = {"image": {"source": self._image_source(str(image))}}
            if kwargs.get("caption"):
                payload["caption"] = str(kwargs["caption"])
            result = await self._channel.send(chat_id, payload, None)
            ok = bool(getattr(result, "success", False))
            error = getattr(result, "error", None)
            if not ok:
                raise ChannelError(
                    "feishu_send_failed",
                    detail={"code": getattr(error, "code", None)} if error is not None else {},
                )
            return SendResult(
                ok=True,
                message_id=str(getattr(result, "message_id", "") or "") or None,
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
        except Exception as exc:
            return SendResult(
                ok=False,
                error_code="feishu_send_failed",
                latency_ms=elapsed_ms(started),
                detail={"error": exc.__class__.__name__},
            )

    # ----------------------------------------------------------------- health
    async def health(self) -> dict:
        # Health is a read-only check. Starting the SDK here would re-enter the
        # control-plane loop and is exactly what caused the rc.5 crash.
        if not self._is_ready(self._channel):
            raise ChannelError("feishu_not_ready")
        identity = None
        getter = getattr(self._channel, "get_bot_identity", None)
        if getter is not None:
            try:
                identity = getter()
            except Exception:
                identity = None
        return {
            "ok": True,
            "platform": self.platform,
            "impl": "sdk",
            "transport": self._transport,
            "account": {
                "app_id": self._app_id,
                "name": getattr(identity, "name", None) if identity is not None else None,
                "open_id": getattr(identity, "open_id", None) if identity is not None else None,
            },
        }


class FeishuAdapter(ChannelAdapter):
    """按 ``feishu_impl`` 选择 sdk（默认）或 raw（手写回退）实现。"""

    platform = "feishu"
    capability: ChannelCapability = CAPABILITIES["feishu"]

    def __new__(cls, config: dict | None = None, **kwargs: Any) -> ChannelAdapter:
        cfg = dict(config or {})
        impl = str(cfg.get("feishu_impl") or "sdk").strip().lower()
        target = FeishuRawAdapter if impl == "raw" else FeishuSdkAdapter
        return target(config, **kwargs)
