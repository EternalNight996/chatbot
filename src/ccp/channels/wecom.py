"""企业微信（自建应用 + 群机器人）适配器。

- 收：应用回调 URL，``msg_signature`` 验签 + AES-CBC 解密；
- 发：应用消息 ``/cgi-bin/message/send``，或群机器人 webhook；
- 图片：应用先 ``media/upload`` 换 ``media_id``，webhook 用 base64+md5；
- 可靠性：token 过期自动刷新、429/5xx 退避、MsgId 幂等。
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
import xml.etree.ElementTree as ET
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
from .security import LruDedupe, RetryPolicy, TokenBucket, b64decode_padded, request_json

_MAX_CALLBACK_BYTES = 1_000_000

# 提前 60s 刷新 access_token，和 _refresh_token 里的 0.8 TTL 系数配合。
TOKEN_REFRESH_MARGIN = 60.0


def _unpad_pkcs7(data: bytes) -> bytes:
    if not data:
        raise ChannelError("decrypt_failed", "empty plaintext")
    pad = data[-1]
    if pad < 1 or pad > 32 or pad > len(data):
        raise ChannelError("decrypt_failed", "bad padding")
    return data[:-pad]


def _query_value(query: dict[str, str] | None, name: str) -> str:
    if not query:
        return ""
    for key, value in query.items():
        if str(key).lower() == name.lower():
            return str(value or "")
    return ""


def _signature(token: str, timestamp: str, nonce: str, payload: str) -> str:
    items = sorted([token, timestamp, nonce, payload])
    return hashlib.sha1("".join(items).encode("utf-8")).hexdigest()


def decrypt_wecom(encoding_aes_key: str, encrypted: str, corp_id: str = "") -> str:
    key = b64decode_padded(encoding_aes_key)
    if len(key) != 32:
        raise ChannelError("decrypt_failed", "encoding_aes_key must be 32 bytes")
    raw = base64.b64decode(str(encrypted))
    if len(raw) < 32:
        raise ChannelError("decrypt_failed", "ciphertext too short")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).decryptor()
    plain = _unpad_pkcs7(decryptor.update(raw) + decryptor.finalize())
    if len(plain) < 20:
        raise ChannelError("decrypt_failed", "plaintext too short")
    length = int.from_bytes(plain[16:20], "big")
    if length < 0 or 20 + length > len(plain):
        raise ChannelError("decrypt_failed", "bad length prefix")
    message = plain[20:20 + length]
    receive_id = plain[20 + length:].decode("utf-8", "replace")
    if corp_id and receive_id and receive_id != corp_id:
        raise ChannelError("decrypt_failed", "receive id mismatch")
    return message.decode("utf-8", "replace")


def _parse_xml(text: str) -> dict[str, str]:
    if len(text.encode("utf-8", "replace")) > _MAX_CALLBACK_BYTES:
        raise ChannelError("payload_too_large", "callback body too large")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise ChannelError("bad_payload", "callback is not xml") from None
    out: dict[str, str] = {}
    for child in root:
        out[child.tag] = child.text or ""
    return out


class WecomAdapter(ChannelAdapter):
    platform = "wecom"
    capability: ChannelCapability = CAPABILITIES["wecom"]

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
        self._corp_id = str(self.config.get("corp_id") or "")
        self._agent_id = str(self.config.get("agent_id") or "")
        self._secret = str(self.config.get("secret") or "")
        self._webhook_url = str(self.config.get("webhook_url") or "")
        self._token = str(self.config.get("token") or "")
        self._aes_key = str(self.config.get("encoding_aes_key") or "")
        if not self._webhook_url and not (self._corp_id and self._secret):
            raise ChannelError("credential_missing", "corp_id/secret or webhook_url required")
        self._api_base = str(self.config.get("api_base") or "https://qyapi.weixin.qq.com").rstrip("/")
        self._sleep = sleep
        self._clock = clock
        self._client = client or httpx.AsyncClient(timeout=float(self.config.get("timeout") or 10.0))
        self._owns_client = client is None
        self._dedupe = LruDedupe(int(self.config.get("dedupe_maxsize") or 4096))
        self._bucket = TokenBucket(float(self.config.get("rate_per_sec") or 5.0), burst=5, clock=clock, sleep=sleep)
        self._access_token = ""
        self._token_expiry = 0.0
        self._token_loop: ReconnectLoop | None = None

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._closed = False
        self._started = True
        if self._corp_id and self._secret:
            self._token_loop = ReconnectLoop(
                self._token_keepalive,
                sleep=self._sleep,
                base_delay=1.0,
                max_delay=60.0,
                on_error=self._on_error,
            )
            self._token_loop.start(name="ccp-wecom-token")

    def _on_error(self, exc: BaseException, attempts: int) -> None:
        self._last_error = exc.code if isinstance(exc, ChannelError) else exc.__class__.__name__

    async def stop(self) -> None:
        self._closed = True
        if self._token_loop is not None:
            await self._token_loop.stop()
            self._token_loop = None
        if self._owns_client:
            await self._client.aclose()
        self._started = False

    # ------------------------------------------------------------------ token
    async def _refresh_token(self) -> None:
        payload, _status, attempts = await request_json(
            self._client,
            "GET",
            f"{self._api_base}/cgi-bin/gettoken",
            params={"corpid": self._corp_id, "corpsecret": self._secret},
            policy=RetryPolicy(max_attempts=3, base_delay=0.2),
            sleep=self._sleep,
        )
        data = payload if isinstance(payload, dict) else {}
        if int(data.get("errcode") or 0) != 0 or not data.get("access_token"):
            raise ChannelError("wecom_auth_error", detail={"errcode": data.get("errcode"), "attempts": attempts})
        self._access_token = str(data["access_token"])
        self._token_expiry = self._clock() + max(60.0, float(data.get("expires_in") or 7200) * 0.8)

    async def _ensure_token(self) -> str:
        if self._access_token and self._clock() < self._token_expiry:
            return self._access_token
        await self._refresh_token()
        return self._access_token

    async def _token_keepalive(self) -> None:
        """刷新 access_token 后睡到下一个刷新窗口，避免 ReconnectLoop 忙循环。"""
        if not self._access_token or self._clock() >= self._token_expiry - TOKEN_REFRESH_MARGIN:
            await self._refresh_token()
        delay = max(1.0, self._token_expiry - self._clock() - TOKEN_REFRESH_MARGIN)
        await self._sleep(delay)

    # ---------------------------------------------------------------- inbound
    async def verify_url(self, query: dict[str, str] | None) -> str | None:
        """GET 回调验证：验签成功返回解密后的 echostr，否则 None。"""
        echostr = _query_value(query, "echostr")
        if not echostr:
            return None
        if not self._token:
            raise ChannelError("signature_invalid", "token not configured")
        signature = _query_value(query, "msg_signature")
        timestamp = _query_value(query, "timestamp")
        nonce = _query_value(query, "nonce")
        if _signature(self._token, timestamp, nonce, echostr) != signature:
            raise ChannelError("signature_invalid", "msg_signature mismatch")
        if not self._aes_key:
            return echostr
        return decrypt_wecom(self._aes_key, echostr, self._corp_id)

    async def on_message(
        self,
        payload: dict | str,
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        raw_body: str | bytes | None = None,
    ) -> list[InboundMessage]:
        body = (
            raw_body.decode("utf-8", "replace")
            if isinstance(raw_body, (bytes, bytearray))
            else str(raw_body if raw_body is not None else (payload if isinstance(payload, str) else ""))
        )
        if not body and isinstance(payload, dict):
            body = str(payload.get("xml") or "")
        if not body:
            return []
        envelope = _parse_xml(body)
        encrypted = envelope.get("Encrypt") or ""
        signature = _query_value(query, "msg_signature")
        timestamp = _query_value(query, "timestamp")
        nonce = _query_value(query, "nonce")
        if self._token:
            if not signature:
                raise ChannelError("signature_invalid", "msg_signature missing")
            target = encrypted or _query_value(query, "echostr")
            if target:
                expected = _signature(self._token, timestamp, nonce, target)
            else:
                # 明文回调模式的签名只含 token/timestamp/nonce 三项。
                expected = hashlib.sha1(
                    "".join(sorted([self._token, timestamp, nonce])).encode("utf-8")
                ).hexdigest()
            if expected != signature:
                raise ChannelError("signature_invalid", "msg_signature mismatch")
        xml_text = decrypt_wecom(self._aes_key, encrypted, self._corp_id) if encrypted else body
        data = _parse_xml(xml_text)
        msg_type = str(data.get("MsgType") or "").lower()
        msg_id = str(data.get("MsgId") or data.get("MsgID") or "")
        if not msg_id or not self._dedupe.check_and_add(f"wc:{msg_id}"):
            return []
        from_user = str(data.get("FromUserName") or "")
        if not from_user:
            return []
        text = str(data.get("Content") or "").strip() if msg_type == "text" else ""
        images: list[str] = []
        if msg_type == "image" and data.get("PicUrl"):
            images.append(str(data["PicUrl"]))
        if not text and not images:
            return []
        return [
            InboundMessage(
                platform=self.platform,
                session_id=f"wecom:user:{from_user}",
                platform_msg_id=msg_id,
                text=text,
                user_id=from_user,
                user_name=str(data.get("FromUserName") or ""),
                chat_type="private",
                at_me=True,
                image_urls=images,
                raw={"msg_type": msg_type, "agent_id": data.get("AgentID")},
            )
        ]

    # --------------------------------------------------------------- outbound
    async def _webhook(self, body: dict) -> dict:
        payload, _status, attempts = await request_json(
            self._client,
            "POST",
            self._webhook_url,
            json=body,
            policy=RetryPolicy(max_attempts=3, base_delay=0.3),
            sleep=self._sleep,
        )
        data = payload if isinstance(payload, dict) else {}
        if int(data.get("errcode") or 0) != 0:
            raise ChannelError("wecom_api_error", detail={"errcode": data.get("errcode"), "attempts": attempts})
        return {**data, "_attempts": attempts}

    async def _app_send(self, body: dict) -> dict:
        token = await self._ensure_token()
        payload, _status, attempts = await request_json(
            self._client,
            "POST",
            f"{self._api_base}/cgi-bin/message/send",
            params={"access_token": token},
            json=body,
            policy=RetryPolicy(max_attempts=3, base_delay=0.3),
            sleep=self._sleep,
        )
        data = payload if isinstance(payload, dict) else {}
        if int(data.get("errcode") or 0) != 0:
            raise ChannelError("wecom_api_error", detail={"errcode": data.get("errcode"), "attempts": attempts})
        return {**data, "_attempts": attempts}

    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            target = chat_id_of(session_id) if session_id else ""
            await self._bucket.acquire()
            if self._webhook_url and (not target or kwargs.get("via") == "webhook"):
                data = await self._webhook({"msgtype": "text", "text": {"content": str(text)}})
                return SendResult(
                    ok=True,
                    message_id=str(data.get("msgid") or "") or None,
                    attempts=int(data.get("_attempts") or 1),
                    latency_ms=elapsed_ms(started),
                )
            if not target:
                raise ChannelError("invalid_session_id", detail={"session_id": str(session_id)[:80]})
            data = await self._app_send(
                {
                    "touser": target,
                    "msgtype": "text",
                    "agentid": int(self._agent_id or 0),
                    "text": {"content": str(text)},
                    "safe": 0,
                }
            )
            return SendResult(
                ok=True,
                message_id=str(data.get("msgid") or "") or None,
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

    def _image_bytes(self, image: str) -> bytes:
        text = str(image)
        if text.startswith("base64:"):
            return base64.b64decode(text[len("base64:"):])
        path = Path(text)
        if path.is_file():
            return path.read_bytes()
        raise ChannelError("image_source_unsupported", "expect base64: or local file")

    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult:
        if not str(image or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        started = self._clock()
        try:
            data_bytes = self._image_bytes(str(image))
            await self._bucket.acquire()
            if self._webhook_url and (not session_id or kwargs.get("via") == "webhook"):
                data = await self._webhook(
                    {
                        "msgtype": "image",
                        "image": {
                            "base64": base64.b64encode(data_bytes).decode("ascii"),
                            "md5": hashlib.md5(data_bytes).hexdigest(),
                        },
                    }
                )
                return SendResult(
                    ok=True,
                    message_id=str(data.get("msgid") or "") or None,
                    attempts=int(data.get("_attempts") or 1),
                    latency_ms=elapsed_ms(started),
                )
            target = chat_id_of(session_id)
            token = await self._ensure_token()
            payload, _status, attempts = await request_json(
                self._client,
                "POST",
                f"{self._api_base}/cgi-bin/media/upload",
                params={"access_token": token, "type": "image"},
                files={"media": ("image.png", data_bytes, "application/octet-stream")},
                policy=RetryPolicy(max_attempts=2, base_delay=0.2),
                sleep=self._sleep,
            )
            upload = payload if isinstance(payload, dict) else {}
            media_id = str(upload.get("media_id") or "")
            if int(upload.get("errcode") or 0) != 0 or not media_id:
                raise ChannelError("wecom_upload_error", detail={"errcode": upload.get("errcode"), "attempts": attempts})
            data = await self._app_send(
                {
                    "touser": target,
                    "msgtype": "image",
                    "agentid": int(self._agent_id or 0),
                    "image": {"media_id": media_id},
                }
            )
            return SendResult(
                ok=True,
                message_id=str(data.get("msgid") or "") or None,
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
        if self._webhook_url and not (self._corp_id and self._secret):
            # webhook key 无法做只读探测；不在探活时发消息。
            return {"ok": True, "platform": self.platform, "mode": "webhook", "detail": "webhook configured"}
        await self._refresh_token()
        return {
            "ok": True,
            "platform": self.platform,
            "account": {"corp_id": self._corp_id, "agent_id": self._agent_id},
            "mode": "app",
        }
