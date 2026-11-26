from __future__ import annotations

import asyncio
import base64
import hashlib
import time
import xml.etree.ElementTree as ET

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ccp.channels.base import ChannelError, ReconnectLoop
from ccp.channels.wecom import WecomAdapter
from support import BlockingSleep, wait_until

TOKEN = "wecom-callback-token"
AES_KEY = base64.b64encode(b"0123456789abcdef0123456789abcdef").decode().rstrip("=")
CORP = "ww_corp_test"
AGENT = "1000002"


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)
        await asyncio.sleep(0)


def make(server, **config):
    base = {
        "corp_id": CORP,
        "agent_id": AGENT,
        "secret": "placeholder-wecom-secret",
        "token": TOKEN,
        "encoding_aes_key": AES_KEY,
        "api_base": server.base_url,
        **config,
    }
    return WecomAdapter(base, sleep=Sleeps(), clock=time.monotonic), base


def sign(payload: str, timestamp: str, nonce: str) -> str:
    return hashlib.sha1("".join(sorted([TOKEN, timestamp, nonce, payload])).encode()).hexdigest()


def sign_plain(timestamp: str, nonce: str) -> str:
    return hashlib.sha1("".join(sorted([TOKEN, timestamp, nonce])).encode()).hexdigest()


def encrypt_xml(xml_text: str) -> str:
    key = base64.b64decode(AES_KEY + "=" * (-len(AES_KEY) % 4))
    plain = b"0123456789abcdef" + len(xml_text.encode()).to_bytes(4, "big") + xml_text.encode() + CORP.encode()
    pad = 32 - len(plain) % 32
    plain += bytes([pad]) * pad
    encryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).encryptor()
    return base64.b64encode(encryptor.update(plain) + encryptor.finalize()).decode()


INNER_XML = (
    "<xml><ToUserName><![CDATA[ww_corp_test]]></ToUserName>"
    "<FromUserName><![CDATA[zhangsan]]></FromUserName>"
    "<CreateTime>1795000000</CreateTime>"
    "<MsgType><![CDATA[text]]></MsgType>"
    "<Content><![CDATA[在吗]]></Content>"
    "<MsgId>7001</MsgId><AgentID>1000002</AgentID></xml>"
)


async def test_health_app_mode(mock_server):
    mock_server.on("GET", "/cgi-bin/gettoken", json={"errcode": 0, "access_token": "wx-token", "expires_in": 7200})
    adapter, _ = make(mock_server)
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] and health["mode"] == "app"
    assert "placeholder-wecom-secret" not in str(health)


async def test_health_webhook_mode_no_request(mock_server):
    adapter = WecomAdapter(
        {"webhook_url": mock_server.url("/cgi-bin/webhook/send?key=k")}, sleep=Sleeps(), clock=time.monotonic
    )
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] and health["mode"] == "webhook"
    assert mock_server.calls() == []


async def test_send_text_app(mock_server):
    mock_server.on("GET", "/cgi-bin/gettoken", json={"errcode": 0, "access_token": "wx-token", "expires_in": 7200})
    mock_server.on("POST", "/cgi-bin/message/send", json={"errcode": 0, "msgid": "wx-msg-1"})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("wecom:user:zhangsan", "你好")
    finally:
        await adapter.stop()
    assert result.ok and result.message_id == "wx-msg-1"
    body = mock_server.last("POST", "/cgi-bin/message/send")["json"]
    assert body["touser"] == "zhangsan" and body["agentid"] == int(AGENT)
    assert body["text"]["content"] == "你好"


async def test_send_text_webhook(mock_server):
    mock_server.on("POST", "/cgi-bin/webhook/send", json={"errcode": 0, "msgid": "wx-msg-2"})
    adapter = WecomAdapter(
        {"webhook_url": mock_server.url("/cgi-bin/webhook/send?key=k")}, sleep=Sleeps(), clock=time.monotonic
    )
    try:
        result = await adapter.send_text("", "群公告")
    finally:
        await adapter.stop()
    assert result.ok
    body = mock_server.last("POST", "/cgi-bin/webhook/send")["json"]
    assert body == {"msgtype": "text", "text": {"content": "群公告"}}


async def test_send_text_empty_rejected(mock_server):
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("wecom:user:zhangsan", "   ")
    finally:
        await adapter.stop()
    assert result.error_code == "empty_content"
    assert mock_server.calls() == []


async def test_send_image_app_upload_then_send(mock_server):
    mock_server.on("GET", "/cgi-bin/gettoken", json={"errcode": 0, "access_token": "wx-token", "expires_in": 7200})
    mock_server.on("POST", "/cgi-bin/media/upload", json={"errcode": 0, "media_id": "media-1"})
    mock_server.on("POST", "/cgi-bin/message/send", json={"errcode": 0, "msgid": "wx-msg-3"})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_image("wecom:user:zhangsan", "base64:aGVsbG8=")
    finally:
        await adapter.stop()
    assert result.ok
    assert b"hello" in mock_server.last("POST", "/cgi-bin/media/upload")["raw"]
    assert mock_server.last("POST", "/cgi-bin/message/send")["json"]["image"]["media_id"] == "media-1"


async def test_signature_failure(mock_server):
    adapter, _ = make(mock_server)
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message(
                {},
                query={"msg_signature": "bad", "timestamp": "1700000000", "nonce": "n1"},
                raw_body=f"<xml><Encrypt><![CDATA[{encrypt_xml(INNER_XML)}]]></Encrypt></xml>",
            )
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"


async def test_encrypted_callback_ok(mock_server):
    adapter, _ = make(mock_server)
    encrypted = encrypt_xml(INNER_XML)
    body = f"<xml><Encrypt><![CDATA[{encrypted}]]></Encrypt></xml>"
    query = {"msg_signature": sign(encrypted, "1700000000", "n1"), "timestamp": "1700000000", "nonce": "n1"}
    try:
        messages = await adapter.on_message({}, query=query, raw_body=body)
    finally:
        await adapter.stop()
    assert len(messages) == 1
    message = messages[0]
    assert message.session_id == "wecom:user:zhangsan"
    assert message.text == "在吗" and message.platform_msg_id == "7001"


async def test_plaintext_callback_ok(mock_server):
    adapter, _ = make(mock_server)
    query = {"msg_signature": sign_plain("1700000002", "n2"), "timestamp": "1700000002", "nonce": "n2"}
    try:
        messages = await adapter.on_message({}, query=query, raw_body=INNER_XML)
    finally:
        await adapter.stop()
    assert len(messages) == 1 and messages[0].text == "在吗"


async def test_duplicate_msg_idempotent(mock_server):
    adapter, _ = make(mock_server)
    encrypted = encrypt_xml(INNER_XML)
    body = f"<xml><Encrypt><![CDATA[{encrypted}]]></Encrypt></xml>"
    query = {"msg_signature": sign(encrypted, "1700000000", "n1"), "timestamp": "1700000000", "nonce": "n1"}
    try:
        first = await adapter.on_message({}, query=query, raw_body=body)
        second = await adapter.on_message({}, query=query, raw_body=body)
    finally:
        await adapter.stop()
    assert len(first) == 1 and second == []


async def test_send_retries_429(mock_server):
    mock_server.on("GET", "/cgi-bin/gettoken", json={"errcode": 0, "access_token": "wx-token", "expires_in": 7200})
    mock_server.on("POST", "/cgi-bin/message/send", status=429, json={"errcode": 45009, "retry_after": 0.01})
    mock_server.on("POST", "/cgi-bin/message/send", json={"errcode": 0, "msgid": "wx-msg-4"})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("wecom:user:zhangsan", "重试")
    finally:
        await adapter.stop()
    assert result.ok and result.attempts == 2
    assert len(mock_server.calls("POST", "/cgi-bin/message/send")) == 2


async def test_get_verify_echo(mock_server):
    adapter, _ = make(mock_server)
    echo = encrypt_xml("echo-plain")
    query = {"msg_signature": sign(echo, "1700000003", "n3"), "timestamp": "1700000003", "nonce": "n3", "echostr": echo}
    try:
        value = await adapter.verify_url(query)
    finally:
        await adapter.stop()
    assert value == "echo-plain"


async def test_get_verify_bad_signature(mock_server):
    adapter, _ = make(mock_server)
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.verify_url({"echostr": "x", "msg_signature": "bad", "timestamp": "1", "nonce": "n"})
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"

async def test_token_loop_reconnects_with_backoff(mock_server):
    adapter, _ = make(mock_server)
    calls: list[int] = []

    async def broken_refresh() -> None:
        calls.append(1)
        await asyncio.sleep(0.01)
        if len(calls) < 3:
            raise ConnectionError("token endpoint down")

    adapter._refresh_token = broken_refresh  # type: ignore[method-assign]
    adapter._token_loop = ReconnectLoop(
        broken_refresh, sleep=Sleeps(), base_delay=1.0, on_error=adapter._on_error
    )
    adapter._token_loop.start(name="test-wecom-token-reconnect")
    try:
        await wait_until(lambda: len(calls) >= 3, timeout=3)
    finally:
        await adapter._token_loop.stop()
        await adapter.stop()
    assert adapter._last_error == "ConnectionError"


async def test_start_refreshes_token_once_and_idles(mock_server):
    """回归：token 刷新是一次性步骤，start() 后不得反复打 gettoken。"""
    mock_server.on("GET", "/cgi-bin/gettoken", json={"errcode": 0, "access_token": "t", "expires_in": 7200}, times=1000)
    sleeper = BlockingSleep()
    adapter = WecomAdapter(
        {"corp_id": CORP, "agent_id": AGENT, "secret": "placeholder-wecom-secret", "api_base": mock_server.base_url},
        sleep=sleeper,
        clock=time.monotonic,
    )
    try:
        await adapter.start()
        await wait_until(lambda: len(mock_server.calls("GET", "/cgi-bin/gettoken")) >= 1, timeout=3)
        await asyncio.sleep(0.2)
        assert len(mock_server.calls("GET", "/cgi-bin/gettoken")) == 1
        assert sleeper.delays and sleeper.delays[0] > 3000
    finally:
        sleeper.release()
        await adapter.stop()


async def test_token_keepalive_refreshes_at_expiry_window(mock_server):
    mock_server.on("GET", "/cgi-bin/gettoken", json={"errcode": 0, "access_token": "t1", "expires_in": 7200})
    mock_server.on("GET", "/cgi-bin/gettoken", json={"errcode": 0, "access_token": "t2", "expires_in": 7200})
    now = [0.0]
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        now[0] += delay

    adapter = WecomAdapter(
        {"corp_id": CORP, "agent_id": AGENT, "secret": "placeholder-wecom-secret", "api_base": mock_server.base_url},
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
    assert len(mock_server.calls("GET", "/cgi-bin/gettoken")) == 2
    assert len(delays) == 2 and all(delay > 3000 for delay in delays)
