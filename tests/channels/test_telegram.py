from __future__ import annotations

import asyncio
import time

import pytest

from ccp.channels.base import ChannelError
from ccp.channels.telegram import TelegramAdapter
from support import wait_until

TOKEN = "placeholder-telegram-token"


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


def make(server, **config):
    base = {
        "bot_token": TOKEN,
        "api_base": server.base_url,
        "mode": "webhook",
        "bot_username": "ccp_bot",
        **config,
    }
    sleeps = Sleeps()
    return TelegramAdapter(base, sleep=sleeps, clock=time.monotonic), sleeps


async def test_health_reports_account_without_token(mock_server):
    mock_server.on("GET", f"/bot{TOKEN}/getMe", json={"ok": True, "result": {"id": 7, "username": "ccp_bot", "is_bot": True}})
    adapter, _ = make(mock_server, mode="polling")
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] is True
    assert health["account"]["username"] == "ccp_bot"
    assert TOKEN not in str(health)


async def test_send_text_success(mock_server):
    mock_server.on("POST", f"/bot{TOKEN}/sendMessage", json={"ok": True, "result": {"message_id": 42}})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("telegram:chat:1001", "你好")
    finally:
        await adapter.stop()
    assert result.ok and result.message_id == "42"
    body = mock_server.last("POST", f"/bot{TOKEN}/sendMessage")["json"]
    assert body == {"chat_id": "1001", "text": "你好"}


async def test_send_text_empty_rejected_without_request(mock_server):
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("telegram:chat:1001", "   ")
    finally:
        await adapter.stop()
    assert result.ok is False and result.error_code == "empty_content"
    assert mock_server.calls() == []


async def test_send_image_success(mock_server):
    mock_server.on("POST", f"/bot{TOKEN}/sendPhoto", json={"ok": True, "result": {"message_id": 43}})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_image("telegram:chat:1001", "file_id_abc", caption="图")
    finally:
        await adapter.stop()
    assert result.ok
    assert mock_server.last("POST", f"/bot{TOKEN}/sendPhoto")["json"]["photo"] == "file_id_abc"


async def test_rate_limit_retries_with_retry_after(mock_server):
    mock_server.on(
        "POST",
        f"/bot{TOKEN}/sendMessage",
        status=429,
        json={"ok": False, "parameters": {"retry_after": 0.01}},
    )
    mock_server.on("POST", f"/bot{TOKEN}/sendMessage", json={"ok": True, "result": {"message_id": 44}})
    adapter, sleeps = make(mock_server)
    try:
        result = await adapter.send_text("telegram:chat:1001", "重试")
    finally:
        await adapter.stop()
    assert result.ok and result.attempts == 2
    assert sleeps.delays[0] == pytest.approx(0.01)


async def test_send_failure_retries_on_500_then_succeeds(mock_server):
    mock_server.on("POST", f"/bot{TOKEN}/sendMessage", status=500, json={"ok": False})
    mock_server.on("POST", f"/bot{TOKEN}/sendMessage", json={"ok": True, "result": {"message_id": 45}})
    adapter, sleeps = make(mock_server)
    try:
        result = await adapter.send_text("telegram:chat:1001", "重试")
    finally:
        await adapter.stop()
    assert result.ok and result.attempts == 2
    assert sleeps.delays == [pytest.approx(0.2)]


async def test_send_failure_exhausted_returns_stable_error(mock_server):
    mock_server.on("POST", f"/bot{TOKEN}/sendMessage", status=500, json={"ok": False}, times=3)
    adapter, sleeps = make(mock_server)
    try:
        result = await adapter.send_text("telegram:chat:1001", "失败")
    finally:
        await adapter.stop()
    assert result.ok is False
    assert result.error_code == "upstream_error"
    assert result.attempts == 3
    assert sleeps.delays == [pytest.approx(0.2), pytest.approx(0.4)]


async def test_webhook_signature_failure(mock_server):
    adapter, _ = make(mock_server, webhook_secret="s3cret")
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message(
                {"update_id": 1, "message": {"message_id": 1, "chat": {"id": 1}, "text": "hi"}},
                headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
            )
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"


async def test_webhook_signature_ok_and_normalize(mock_server):
    adapter, _ = make(mock_server, webhook_secret="s3cret")
    payload = {
        "update_id": 11,
        "message": {
            "message_id": 21,
            "text": "@ccp_bot 在吗",
            "chat": {"id": -100, "type": "supergroup", "title": "值班群"},
            "from": {"id": 9, "first_name": "阿青", "is_bot": False},
            "photo": [{"file_id": "small"}, {"file_id": "large"}],
        },
    }
    try:
        messages = await adapter.on_message(
            payload, headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"}
        )
    finally:
        await adapter.stop()
    assert len(messages) == 1
    message = messages[0]
    assert message.session_id == "telegram:chat:-100"
    assert message.chat_type == "group" and message.at_me is True
    assert message.image_urls == ["large"]


async def test_duplicate_update_is_idempotent(mock_server):
    adapter, _ = make(mock_server)
    payload = {"update_id": 5, "message": {"message_id": 6, "chat": {"id": 1}, "text": "hi"}}
    try:
        first = await adapter.on_message(payload)
        second = await adapter.on_message(payload)
    finally:
        await adapter.stop()
    assert len(first) == 1 and second == []


async def test_non_text_message_ignored(mock_server):
    adapter, _ = make(mock_server)
    try:
        messages = await adapter.on_message(
            {"update_id": 7, "message": {"message_id": 8, "chat": {"id": 1}, "sticker": {"file_id": "x"}}}
        )
    finally:
        await adapter.stop()
    assert messages == []


async def test_polling_reconnects_with_exponential_backoff(mock_server):
    adapter, sleeps = make(mock_server, mode="polling", poll_timeout=0)
    calls: list[int] = []

    async def broken_poll() -> None:
        calls.append(1)
        await asyncio.sleep(0.01)
        if len(calls) < 3:
            raise ChannelError("network_error", retryable=True)

    adapter._poll_once = broken_poll  # type: ignore[method-assign]
    await adapter.start()
    try:
        await wait_until(lambda: len(calls) >= 3, timeout=3)
    finally:
        await adapter.stop()
    assert adapter._loop is None
    assert sleeps.delays[:2] == [pytest.approx(1.0), pytest.approx(2.0)]
    assert adapter._last_error == "network_error"
