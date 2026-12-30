"""渠道适配器单测骨架：12 条，全部打本机 mock server，不出网。

复制到 tests/channels/test_<platform>.py。
mock_server / sleeps 夹具见 tests/channels/conftest.py、tests/support.py（wait_until）。

基线（telegram 12 条 / discord 16 / feishu 15+13 / wecom 16 / wechat_mp 16）：
channel_wiring_check C12 要求 >= 12 条。
"""
from __future__ import annotations

import asyncio
import time

import pytest

from ccp.channels.base import ChannelError
from ccp.channels.todo_platform import TodoAdapter   # TODO: 换成你的模块与类名

TOKEN = "placeholder-token"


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
        **config,
    }
    sleeps = Sleeps()
    return TodoAdapter(base, sleep=sleeps, clock=time.monotonic), sleeps


# 1. 健康检查成功，且响应里没有 token
async def test_health_reports_account_without_token(mock_server):
    mock_server.on("GET", "/todo_getme", json={"ok": True, "result": {"id": 7}})
    adapter, _ = make(mock_server, mode="polling")
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] is True
    assert TOKEN not in str(health)


# 2. 发文本成功：路径、请求体、回执 id
async def test_send_text_success(mock_server):
    mock_server.on("POST", "/todo_sendtext", json={"ok": True, "result": {"message_id": 42}})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("todo_platform:chat:1001", "你好")
    finally:
        await adapter.stop()
    assert result.ok and result.message_id == "42"
    assert mock_server.last("POST", "/todo_sendtext")["json"] == {"chat_id": "1001", "text": "你好"}


# 3. 空内容拒绝，且一个请求都不发
async def test_send_text_empty_rejected_without_request(mock_server):
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_text("todo_platform:chat:1001", "   ")
    finally:
        await adapter.stop()
    assert result.ok is False and result.error_code == "empty_content"
    assert mock_server.calls() == []


# 4. 发图片成功
async def test_send_image_success(mock_server):
    mock_server.on("POST", "/todo_sendimage", json={"ok": True, "result": {"message_id": 43}})
    adapter, _ = make(mock_server)
    try:
        result = await adapter.send_image("todo_platform:chat:1001", "img_key", caption="图")
    finally:
        await adapter.stop()
    assert result.ok


# 5. 429 按 Retry-After 退避后成功
async def test_rate_limit_retries_with_retry_after(mock_server):
    mock_server.on("POST", "/todo_sendtext", status=429, json={"parameters": {"retry_after": 0.01}})
    mock_server.on("POST", "/todo_sendtext", json={"ok": True, "result": {"message_id": 44}})
    adapter, sleeps = make(mock_server)
    try:
        result = await adapter.send_text("todo_platform:chat:1001", "重试")
    finally:
        await adapter.stop()
    assert result.ok and result.attempts == 2
    assert sleeps.delays[0] == pytest.approx(0.01)


# 6. 5xx 退避后成功（断言退避序列）
async def test_send_failure_retries_on_500_then_succeeds(mock_server):
    mock_server.on("POST", "/todo_sendtext", status=500, json={"ok": False})
    mock_server.on("POST", "/todo_sendtext", json={"ok": True, "result": {"message_id": 45}})
    adapter, sleeps = make(mock_server)
    try:
        result = await adapter.send_text("todo_platform:chat:1001", "重试")
    finally:
        await adapter.stop()
    assert result.ok and result.attempts == 2
    assert sleeps.delays == [pytest.approx(0.2)]


# 7. 重试耗尽返回稳定错误码（不是裸异常）
async def test_send_failure_exhausted_returns_stable_error(mock_server):
    mock_server.on("POST", "/todo_sendtext", status=500, json={"ok": False}, times=3)
    adapter, sleeps = make(mock_server)
    try:
        result = await adapter.send_text("todo_platform:chat:1001", "失败")
    finally:
        await adapter.stop()
    assert result.ok is False
    assert result.error_code == "upstream_error"
    assert result.attempts == 3


# 8. 验签失败 → signature_invalid（401 映射）
async def test_webhook_signature_failure(mock_server):
    adapter, _ = make(mock_server, webhook_secret="s3cret")
    try:
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message({"message": {"message_id": 1, "chat_id": 1, "text": "hi"}},
                                     headers={"X-Signature": "wrong"})
    finally:
        await adapter.stop()
    assert caught.value.code == "signature_invalid"


# 9. 验签通过 + 归一化（session_id / chat_type / at_me）
async def test_webhook_signature_ok_and_normalize(mock_server):
    adapter, _ = make(mock_server, webhook_secret="s3cret")
    payload = {
        "event_id": 11,
        "chat_type": "supergroup",
        "chat_name": "值班群",
        "message": {"message_id": 21, "text": "在吗", "chat_id": -100,
                    "from": {"id": 9, "name": "阿青", "is_bot": False}},
        "at_me": True,
    }
    try:
        messages = await adapter.on_message(payload, headers={"X-Signature": "s3cret"})
    finally:
        await adapter.stop()
    assert len(messages) == 1
    message = messages[0]
    assert message.session_id == "todo_platform:chat:-100"
    assert message.chat_type == "group" and message.at_me is True


# 10. 重复事件幂等（第二次返回空）
async def test_duplicate_event_is_idempotent(mock_server):
    adapter, _ = make(mock_server)
    payload = {"event_id": 5, "message": {"message_id": 6, "chat_id": 1, "text": "hi"}}
    try:
        first = await adapter.on_message(payload)
        second = await adapter.on_message(payload)
    finally:
        await adapter.stop()
    assert len(first) == 1 and second == []


# 11. 非文本消息忽略（不落空消息）
async def test_non_text_message_ignored(mock_server):
    adapter, _ = make(mock_server)
    try:
        messages = await adapter.on_message({"event_id": 7, "message": {"message_id": 8, "chat_id": 1}})
    finally:
        await adapter.stop()
    assert messages == []


# 12. 轮询断线指数重连（1s → 2s）
async def test_polling_reconnects_with_exponential_backoff(mock_server):
    from support import wait_until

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
