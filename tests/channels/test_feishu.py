from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ccp.channels.base import ChannelError, ReconnectLoop
from ccp.channels.feishu import FeishuAdapter
from support import FakeWsFactory, wait_until

APP_ID = "cli_test_app"
APP_SECRET = "placeholder-feishu-secret"
ENCRYPT_KEY = "feishu-encrypt-key"
TOKEN_PATH = "/open-apis/auth/v3/tenant_access_token/internal"


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)
        await asyncio.sleep(0)


def make(server, **config):
    base = {
        "app_id": APP_ID,
        "app_secret": APP_SECRET,
        "api_base": server.base_url,
        "verification_token": "placeholder-verify-token",
        **config,
    }
    return FeishuAdapter(base, sleep=Sleeps(), clock=time.monotonic), base


def token_response(token: str = "tenant-token"):
    return {"code": 0, "tenant_access_token": token, "expire": 7200}


def encrypt(key_text: str, data: dict) -> str:
    key = hashlib.sha256(key_text.encode()).digest()
    iv = b"0123456789abcdef"
    plain = json.dumps(data, ensure_ascii=False).encode()
    pad = 16 - len(plain) % 16
    plain += bytes([pad]) * pad
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return base64.b64encode(iv + encryptor.update(plain) + encryptor.finalize()).decode()


def sign(key_text: str, timestamp: str, nonce: str, raw: str) -> str:
    return hashlib.sha256(f"{timestamp}{nonce}{key_text}{raw}".encode()).hexdigest()


EVENT = {
    "schema": "2.0",
    "header": {
        "event_id": "ev-1",
        "event_type": "im.message.receive_v1",
        "token": "placeholder-verify-token",
    },
    "event": {
        "sender": {"sender_id": {"open_id": "ou_user"}, "sender_type": "user"},
        "message": {
            "message_id": "om-1",
            "chat_id": "oc-1",
            "chat_type": "group",
            "message_type": "text",
            "content": json.dumps({"text": "在吗"}, ensure_ascii=False),
            "mentions": [{"id": {"open_id": "ou_bot"}}],
        },
    },
}


async def test_health_ok(mock_server):
    mock_server.on("POST", TOKEN_PATH, json=token_response())
    mock_server.on("GET", "/open-apis/bot/v3/info", json={"code": 0, "bot": {"app_name": "CCP", "open_id": "ou_bot"}})
    adapter, _ = make(mock_server, bot_open_id="ou_bot")
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] and health["account"]["name"] == "CCP"
    assert APP_SECRET not in str(health)


async def test_send_text_success(mock_server):
    mock_server.on("POST", TOKEN_PATH, json=token_response())
    mock_server.on("POST", "/open-apis/im/v1/messages", json={"code": 0, "data": {"message_id": "om-sent"}})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("feishu:chat:oc-1", "你好")
    finally:
        await adapter.stop()
    assert result.ok and result.message_id == "om-sent"
    body = mock_server.last("POST", "/open-apis/im/v1/messages")["json"]
    assert body["receive_id"] == "oc-1"
    assert json.loads(body["content"]) == {"text": "你好"}


async def test_send_text_empty_rejected(mock_server):
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("feishu:chat:oc-1", "   ")
    finally:
        await adapter.stop()
    assert result.error_code == "empty_content"
    assert mock_server.calls() == []


async def test_send_image_uploads_then_sends(mock_server):
    mock_server.on("POST", TOKEN_PATH, json=token_response())
    mock_server.on("POST", "/open-apis/im/v1/images", json={"code": 0, "data": {"image_key": "img_1"}})
    mock_server.on("POST", "/open-apis/im/v1/messages", json={"code": 0, "data": {"message_id": "om-img"}})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_image("feishu:chat:oc-1", "base64:aGVsbG8=")
    finally:
        await adapter.stop()
    assert result.ok
    upload = mock_server.last("POST", "/open-apis/im/v1/images")
    assert b"hello" in upload["raw"]
    sent = mock_server.last("POST", "/open-apis/im/v1/messages")["json"]
    assert json.loads(sent["content"]) == {"image_key": "img_1"}


async def test_signature_failure(mock_server):
    adapter, _ = make(mock_server, encrypt_key=ENCRYPT_KEY)
    raw = json.dumps(EVENT, ensure_ascii=False)
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message(
                EVENT,
                headers={"X-Lark-Signature": "bad", "X-Lark-Request-Timestamp": "1", "X-Lark-Request-Nonce": "n"},
                raw_body=raw,
            )
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"


async def test_missing_signature_rejected(mock_server):
    adapter, _ = make(mock_server, encrypt_key=ENCRYPT_KEY)
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message(EVENT, headers={}, raw_body=json.dumps(EVENT))
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"


async def test_signature_ok_and_normalize(mock_server):
    adapter, _ = make(mock_server, encrypt_key=ENCRYPT_KEY, bot_open_id="ou_bot")
    raw = json.dumps(EVENT, ensure_ascii=False)
    headers = {
        "X-Lark-Signature": sign(ENCRYPT_KEY, "1700000000", "n1", raw),
        "X-Lark-Request-Timestamp": "1700000000",
        "X-Lark-Request-Nonce": "n1",
    }
    try:
        messages = await adapter.on_message(EVENT, headers=headers, raw_body=raw)
    finally:
        await adapter.stop()
    assert len(messages) == 1
    message = messages[0]
    assert message.session_id == "feishu:chat:oc-1"
    assert message.text == "在吗" and message.at_me is True


async def test_encrypted_event_decrypts(mock_server):
    adapter, _ = make(mock_server, encrypt_key=ENCRYPT_KEY, bot_open_id="ou_bot")
    inner = {**EVENT, "token": "placeholder-verify-token"}
    payload = {"encrypt": encrypt(ENCRYPT_KEY, inner)}
    raw = json.dumps(payload)
    headers = {
        "X-Lark-Signature": sign(ENCRYPT_KEY, "1700000001", "n2", raw),
        "X-Lark-Request-Timestamp": "1700000001",
        "X-Lark-Request-Nonce": "n2",
    }
    try:
        messages = await adapter.on_message(payload, headers=headers, raw_body=raw)
    finally:
        await adapter.stop()
    assert len(messages) == 1 and messages[0].platform_msg_id == "om-1"


async def test_duplicate_event_idempotent(mock_server):
    adapter, _ = make(mock_server)
    try:
        first = await adapter.on_message(EVENT)
        second = await adapter.on_message(EVENT)
    finally:
        await adapter.stop()
    assert len(first) == 1 and second == []


async def test_verification_token_mismatch(mock_server):
    adapter, _ = make(mock_server)
    payload = {**EVENT, "token": "wrong"}
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message(payload)
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"


async def test_health_retries_429(mock_server):
    mock_server.on("POST", TOKEN_PATH, status=429, json={"code": 99991663, "retry_after": 0.01})
    mock_server.on("POST", TOKEN_PATH, json=token_response())
    mock_server.on("GET", "/open-apis/bot/v3/info", json={"code": 0, "bot": {"app_name": "CCP"}})
    adapter, _ = make(mock_server)
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"]
    assert len(mock_server.calls("POST", TOKEN_PATH)) == 2


async def test_send_auth_failure_unauthorized(mock_server):
    mock_server.on("POST", TOKEN_PATH, status=401, json={"code": 99991661})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("feishu:chat:oc-1", "hi")
    finally:
        await adapter.stop()
    assert result.ok is False and result.error_code == "unauthorized"


class BlockingSleep:
    """首次 sleep 就挂住，模拟「token 刷新后进入长时间空闲」。"""

    def __init__(self) -> None:
        self.delays: list[float] = []
        self._release = asyncio.Event()

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)
        await self._release.wait()

    def release(self) -> None:
        self._release.set()


async def test_start_refreshes_token_once_and_idles(mock_server):
    """回归：token 刷新是一次性步骤，start() 后 10 秒内不得反复打 token 端点。"""
    mock_server.on("POST", TOKEN_PATH, json=token_response(), times=1000)
    sleeper = BlockingSleep()
    adapter = FeishuAdapter(
        {"app_id": APP_ID, "app_secret": APP_SECRET, "api_base": mock_server.base_url},
        sleep=sleeper,
        clock=time.monotonic,
    )
    try:
        await adapter.start()
        await wait_until(lambda: len(mock_server.calls("POST", TOKEN_PATH)) >= 1, timeout=3)
        await asyncio.sleep(0.2)
        assert len(mock_server.calls("POST", TOKEN_PATH)) == 1
        assert sleeper.delays and sleeper.delays[0] > 3000
    finally:
        sleeper.release()
        await adapter.stop()


async def test_token_keepalive_refreshes_at_expiry_window(mock_server):
    """token 在 expiry-60s 窗口刷新一次，再睡到下一个窗口，而不是每次空转。"""
    mock_server.on("POST", TOKEN_PATH, json=token_response("t1"))
    mock_server.on("POST", TOKEN_PATH, json=token_response("t2"))
    now = [0.0]
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        now[0] += delay

    adapter = FeishuAdapter(
        {"app_id": APP_ID, "app_secret": APP_SECRET, "api_base": mock_server.base_url},
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    try:
        await adapter._token_keepalive()
        assert adapter._token == "t1"
        await adapter._token_keepalive()
        assert adapter._token == "t2"
    finally:
        await adapter.stop()
    assert len(mock_server.calls("POST", TOKEN_PATH)) == 2
    assert len(delays) == 2 and all(delay > 3000 for delay in delays)


async def test_long_connection_frame_and_reconnect(mock_server):
    frame = json.dumps({"type": "event", "header": EVENT["header"], "event": EVENT["event"]})
    hello = json.dumps({"type": "hello"})
    factory = FakeWsFactory([[hello, frame]])
    adapter = FeishuAdapter(
        {
            "app_id": APP_ID,
            "app_secret": APP_SECRET,
            "api_base": mock_server.base_url,
            "event_ws_url": "ws://127.0.0.1:1/ws",
            "verification_token": "placeholder-verify-token",
        },
        ws_factory=factory,
        sleep=Sleeps(),
        clock=time.monotonic,
    )
    received = []

    async def sink(messages):
        received.extend(messages)

    adapter.on_inbound = sink
    await adapter._ws_once()
    assert adapter.ws_connects == 1 and len(received) == 1
    await adapter.stop()

    calls: list[int] = []

    async def broken_ws() -> None:
        calls.append(1)
        await asyncio.sleep(0.01)
        if len(calls) < 3:
            raise ConnectionError("ws down")

    adapter._ws_once = broken_ws  # type: ignore[method-assign]
    adapter._ws_loop = ReconnectLoop(
        broken_ws, sleep=Sleeps(), base_delay=1.0, on_error=adapter._on_error
    )
    adapter._ws_loop.start(name="test-feishu-reconnect")
    try:
        await wait_until(lambda: len(calls) >= 3, timeout=3)
    finally:
        await adapter._ws_loop.stop()
        await adapter.stop()
    assert adapter._last_error == "ConnectionError"
