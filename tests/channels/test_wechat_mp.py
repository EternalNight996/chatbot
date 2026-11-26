from __future__ import annotations

import asyncio
import base64
import hashlib
import time

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ccp.channels.base import ChannelError, ReconnectLoop
from ccp.channels.wechat_mp import WechatMpAdapter
from support import BlockingSleep, wait_until

APP_ID = "wx1234567890abcdef"
APP_SECRET = "placeholder-mp-secret"
TOKEN = "mp-callback-token"
AES_KEY = base64.b64encode(b"abcdef0123456789abcdef0123456789").decode().rstrip("=")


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
        "token": TOKEN,
        "encoding_aes_key": AES_KEY,
        "api_base": server.base_url,
        **config,
    }
    return WechatMpAdapter(base, sleep=Sleeps(), clock=time.monotonic), base


def sign(timestamp: str, nonce: str) -> str:
    return hashlib.sha1("".join(sorted([TOKEN, timestamp, nonce])).encode()).hexdigest()


def encrypt_xml(xml_text: str) -> str:
    key = base64.b64decode(AES_KEY + "=" * (-len(AES_KEY) % 4))
    plain = b"0123456789abcdef" + len(xml_text.encode()).to_bytes(4, "big") + xml_text.encode() + APP_ID.encode()
    pad = 32 - len(plain) % 32
    plain += bytes([pad]) * pad
    encryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).encryptor()
    return base64.b64encode(encryptor.update(plain) + encryptor.finalize()).decode()


INNER_XML = (
    "<xml><ToUserName><![CDATA[gh_test]]></ToUserName>"
    "<FromUserName><![CDATA[openid_1]]></FromUserName>"
    "<CreateTime>1795000000</CreateTime>"
    "<MsgType><![CDATA[text]]></MsgType>"
    "<Content><![CDATA[在吗]]></Content>"
    "<MsgId>9001</MsgId></xml>"
)


async def test_health_token(mock_server):
    mock_server.on("POST", "/cgi-bin/stable_token", json={"access_token": "mp-token", "expires_in": 7200})
    adapter, _ = make(mock_server)
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] and health["account"]["app_id"] == APP_ID
    assert APP_SECRET not in str(health)


async def test_send_text_success(mock_server):
    mock_server.on("POST", "/cgi-bin/stable_token", json={"access_token": "mp-token", "expires_in": 7200})
    mock_server.on("POST", "/cgi-bin/message/custom/send", json={"errcode": 0, "msgid": 123})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("wechat_mp:user:openid_1", "你好")
    finally:
        await adapter.stop()
    assert result.ok and result.message_id == "123"
    body = mock_server.last("POST", "/cgi-bin/message/custom/send")["json"]
    assert body["touser"] == "openid_1" and body["text"]["content"] == "你好"


async def test_send_text_empty_rejected(mock_server):
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("wechat_mp:user:openid_1", "  ")
    finally:
        await adapter.stop()
    assert result.error_code == "empty_content"
    assert mock_server.calls() == []


async def test_send_image_upload_then_send(mock_server):
    mock_server.on("POST", "/cgi-bin/stable_token", json={"access_token": "mp-token", "expires_in": 7200})
    mock_server.on("POST", "/cgi-bin/media/upload", json={"errcode": 0, "media_id": "media-9"})
    mock_server.on("POST", "/cgi-bin/message/custom/send", json={"errcode": 0, "msgid": 124})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_image("wechat_mp:user:openid_1", "base64:aGVsbG8=")
    finally:
        await adapter.stop()
    assert result.ok
    assert b"hello" in mock_server.last("POST", "/cgi-bin/media/upload")["raw"]
    assert mock_server.last("POST", "/cgi-bin/message/custom/send")["json"]["image"]["media_id"] == "media-9"


async def test_signature_failure(mock_server):
    adapter, _ = make(mock_server)
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message(
                {},
                query={"signature": "bad", "timestamp": "1700000000", "nonce": "n1"},
                raw_body=INNER_XML,
            )
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"


async def test_missing_signature_rejected(mock_server):
    adapter, _ = make(mock_server)
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message({}, query={}, raw_body=INNER_XML)
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"


async def test_plaintext_callback_ok(mock_server):
    adapter, _ = make(mock_server)
    query = {"signature": sign("1700000000", "n1"), "timestamp": "1700000000", "nonce": "n1"}
    try:
        messages = await adapter.on_message({}, query=query, raw_body=INNER_XML)
    finally:
        await adapter.stop()
    assert len(messages) == 1 and messages[0].text == "在吗"


async def test_encrypted_callback_ok(mock_server):
    adapter, _ = make(mock_server)
    encrypted = encrypt_xml(INNER_XML)
    body = f"<xml><Encrypt><![CDATA[{encrypted}]]></Encrypt></xml>"
    query = {
        "signature": sign("1700000001", "n2"),
        "timestamp": "1700000001",
        "nonce": "n2",
        "encrypt_type": "aes",
        "msg_signature": hashlib.sha1(
            "".join(sorted([TOKEN, "1700000001", "n2", encrypted])).encode()
        ).hexdigest(),
    }
    try:
        messages = await adapter.on_message({}, query=query, raw_body=body)
    finally:
        await adapter.stop()
    assert len(messages) == 1 and messages[0].platform_msg_id == "9001"


async def test_duplicate_msg_idempotent(mock_server):
    adapter, _ = make(mock_server)
    query = {"signature": sign("1700000000", "n1"), "timestamp": "1700000000", "nonce": "n1"}
    try:
        first = await adapter.on_message({}, query=query, raw_body=INNER_XML)
        second = await adapter.on_message({}, query=query, raw_body=INNER_XML)
    finally:
        await adapter.stop()
    assert len(first) == 1 and second == []


async def test_get_verify_echo(mock_server):
    adapter, _ = make(mock_server)
    try:
        echo = await adapter.verify_url(
            {"signature": sign("1700000002", "n3"), "timestamp": "1700000002", "nonce": "n3", "echostr": "hello"}
        )
    finally:
        await adapter.stop()
    assert echo == "hello"


async def test_event_message_ignored(mock_server):
    adapter, _ = make(mock_server)
    xml = INNER_XML.replace("<MsgType><![CDATA[text]]></MsgType>", "<MsgType><![CDATA[event]]></MsgType>")
    query = {"signature": sign("1700000003", "n4"), "timestamp": "1700000003", "nonce": "n4"}
    try:
        messages = await adapter.on_message({}, query=query, raw_body=xml)
    finally:
        await adapter.stop()
    assert messages == []


async def test_token_retries_429(mock_server):
    mock_server.on("POST", "/cgi-bin/stable_token", status=429, json={"errcode": -1, "retry_after": 0.01})
    mock_server.on("POST", "/cgi-bin/stable_token", json={"access_token": "mp-token", "expires_in": 7200})
    adapter, _ = make(mock_server)
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"]
    assert len(mock_server.calls("POST", "/cgi-bin/stable_token")) == 2


async def test_send_auth_failure_unauthorized(mock_server):
    mock_server.on("POST", "/cgi-bin/stable_token", status=401, json={"errcode": 40001})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("wechat_mp:user:openid_1", "hi")
    finally:
        await adapter.stop()
    assert result.ok is False and result.error_code == "unauthorized"

async def test_token_loop_reconnects_with_backoff(mock_server):
    adapter, _ = make(mock_server)
    calls: list[int] = []

    async def broken_refresh() -> None:
        calls.append(1)
        await asyncio.sleep(0.01)
        if len(calls) < 3:
            raise ConnectionError("stable_token down")

    adapter._refresh_token = broken_refresh  # type: ignore[method-assign]
    adapter._token_loop = ReconnectLoop(
        broken_refresh, sleep=Sleeps(), base_delay=1.0, on_error=adapter._on_error
    )
    adapter._token_loop.start(name="test-wechat-mp-token-reconnect")
    try:
        await wait_until(lambda: len(calls) >= 3, timeout=3)
    finally:
        await adapter._token_loop.stop()
        await adapter.stop()
    assert adapter._last_error == "ConnectionError"


async def test_start_refreshes_token_once_and_idles(mock_server):
    """回归：token 刷新是一次性步骤，start() 后不得反复打 stable_token。"""
    mock_server.on("POST", "/cgi-bin/stable_token", json={"errcode": 0, "access_token": "t", "expires_in": 7200}, times=1000)
    sleeper = BlockingSleep()
    adapter = WechatMpAdapter(
        {"app_id": APP_ID, "app_secret": APP_SECRET, "token": TOKEN, "api_base": mock_server.base_url},
        sleep=sleeper,
        clock=time.monotonic,
    )
    try:
        await adapter.start()
        await wait_until(lambda: len(mock_server.calls("POST", "/cgi-bin/stable_token")) >= 1, timeout=3)
        await asyncio.sleep(0.2)
        assert len(mock_server.calls("POST", "/cgi-bin/stable_token")) == 1
        assert sleeper.delays and sleeper.delays[0] > 3000
    finally:
        sleeper.release()
        await adapter.stop()


async def test_token_keepalive_refreshes_at_expiry_window(mock_server):
    mock_server.on("POST", "/cgi-bin/stable_token", json={"errcode": 0, "access_token": "t1", "expires_in": 7200})
    mock_server.on("POST", "/cgi-bin/stable_token", json={"errcode": 0, "access_token": "t2", "expires_in": 7200})
    now = [0.0]
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        now[0] += delay

    adapter = WechatMpAdapter(
        {"app_id": APP_ID, "app_secret": APP_SECRET, "token": TOKEN, "api_base": mock_server.base_url},
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    try:
        await adapter._token_keepalive()
        assert adapter._access_token == "t1"
        await adapter._token_keepalive()
        assert adapter._access_token == "t2"
    finally:
        await adapter.stop()
    assert len(mock_server.calls("POST", "/cgi-bin/stable_token")) == 2
    assert len(delays) == 2 and all(delay > 3000 for delay in delays)
