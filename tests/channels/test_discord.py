from __future__ import annotations

import asyncio
import json
import time

import pytest

from ccp.channels.base import ChannelError
from ccp.channels.discord import DiscordAdapter
from support import FakeWsFactory, wait_until

TOKEN = "placeholder-discord-token"


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)
        await asyncio.sleep(0)


def make(server, **config):
    base = {
        "bot_token": TOKEN,
        "api_base": server.base_url,
        "gateway_url": "ws://127.0.0.1:1/gateway",
        "user_id": "bot-user-1",
        **config,
    }
    return DiscordAdapter(base, sleep=Sleeps(), clock=time.monotonic), base


MESSAGE = {
    "id": "m-1",
    "channel_id": "c-1",
    "guild_id": "g-1",
    "content": "hello",
    "author": {"id": "u-1", "username": "阿青", "bot": False},
    "mentions": [{"id": "bot-user-1"}],
}


async def test_health_reports_account(mock_server):
    mock_server.on("GET", "/users/@me", json={"id": "bot-user-1", "username": "ccp", "bot": True})
    adapter, _ = make(mock_server)
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] and health["account"]["username"] == "ccp"
    assert TOKEN not in str(health)


async def test_health_unauthorized_on_bad_token(mock_server):
    mock_server.on("GET", "/users/@me", status=401, json={"message": "401: Unauthorized"})
    adapter, _ = make(mock_server)
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.health()
    finally:
        await adapter.stop()
    assert caught.value.code == "unauthorized"


async def test_send_text_success_and_auth_header(mock_server):
    mock_server.on("POST", "/channels/c-1/messages", json={"id": "sent-1"})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("discord:channel:c-1", "你好")
    finally:
        await adapter.stop()
    assert result.ok and result.message_id == "sent-1"
    request = mock_server.last("POST", "/channels/c-1/messages")
    assert request["headers"]["authorization"] == f"Bot {TOKEN}"
    assert request["json"]["content"] == "你好"


async def test_send_text_empty_rejected(mock_server):
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("discord:channel:c-1", "  ")
    finally:
        await adapter.stop()
    assert result.error_code == "empty_content"
    assert mock_server.calls() == []


async def test_send_image_uses_embed(mock_server):
    mock_server.on("POST", "/channels/c-1/messages", json={"id": "sent-2"})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_image("discord:channel:c-1", "https://img.example/a.png", caption="图")
    finally:
        await adapter.stop()
    assert result.ok
    body = mock_server.last("POST", "/channels/c-1/messages")["json"]
    assert body["embeds"][0]["image"]["url"].endswith("a.png")


async def test_rate_limit_retries(mock_server):
    mock_server.on("POST", "/channels/c-1/messages", status=429, json={"retry_after": 0.01, "message": "slow down"})
    mock_server.on("POST", "/channels/c-1/messages", json={"id": "sent-3"})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("discord:channel:c-1", "重试")
    finally:
        await adapter.stop()
    assert result.ok and result.attempts == 2


async def test_send_failure_retries_5xx(mock_server):
    mock_server.on("POST", "/channels/c-1/messages", status=502, json={})
    mock_server.on("POST", "/channels/c-1/messages", json={"id": "sent-4"})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("discord:channel:c-1", "重试")
    finally:
        await adapter.stop()
    assert result.ok and result.attempts == 2


async def test_send_auth_failure_returns_unauthorized(mock_server):
    mock_server.on("POST", "/channels/c-1/messages", status=401, json={"message": "401"})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("discord:channel:c-1", "失败")
    finally:
        await adapter.stop()
    assert result.ok is False and result.error_code == "unauthorized"


async def test_duplicate_message_idempotent(mock_server):
    adapter, _ = make(mock_server)
    try:
        first = await adapter.on_message({"t": "MESSAGE_CREATE", "d": MESSAGE})
        second = await adapter.on_message({"t": "MESSAGE_CREATE", "d": MESSAGE})
    finally:
        await adapter.stop()
    assert len(first) == 1 and second == []
    assert first[0].at_me is True and first[0].chat_type == "group"


async def test_bot_author_and_empty_content_ignored(mock_server):
    adapter, _ = make(mock_server)
    try:
        bot_message = {**MESSAGE, "id": "m-2", "author": {"id": "b", "bot": True}}
        empty = {**MESSAGE, "id": "m-3", "content": "", "attachments": []}
        assert await adapter.on_message({"t": "MESSAGE_CREATE", "d": bot_message}) == []
        assert await adapter.on_message({"t": "MESSAGE_CREATE", "d": empty}) == []
    finally:
        await adapter.stop()


async def test_gateway_frame_emits_inbound(mock_server):
    adapter, _ = make(mock_server)
    received = []

    async def sink(messages):
        received.extend(messages)

    adapter.on_inbound = sink
    try:
        await adapter._handle_frame(json.dumps({"op": 0, "t": "MESSAGE_CREATE", "s": 1, "d": MESSAGE}))
    finally:
        await adapter.stop()
    assert len(received) == 1 and received[0].platform_msg_id == "m-1"


async def test_gateway_identify_and_reconnect(mock_server):
    hello = json.dumps({"op": 10, "d": {"heartbeat_interval": 60000}})
    factory = FakeWsFactory([[hello]])
    adapter = DiscordAdapter(
        {"bot_token": TOKEN, "api_base": mock_server.base_url, "gateway_url": "ws://127.0.0.1:1/gateway"},
        ws_factory=factory,
        sleep=Sleeps(),
        clock=time.monotonic,
    )
    await adapter._gateway_once()
    identify = json.loads(factory.connects[0].sent[0])
    assert identify["op"] == 2 and identify["d"]["token"] == TOKEN
    await adapter.stop()

    calls: list[int] = []

    async def broken_gateway() -> None:
        calls.append(1)
        await asyncio.sleep(0.01)
        if len(calls) < 3:
            raise ConnectionError("gateway down")

    adapter._gateway_once = broken_gateway  # type: ignore[method-assign]
    adapter._ws_factory = FakeWsFactory([])
    adapter._loop = None
    await adapter.start()
    try:
        await wait_until(lambda: len(calls) >= 3, timeout=3)
    finally:
        await adapter.stop()
    assert adapter._last_error == "ConnectionError"
