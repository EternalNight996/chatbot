from __future__ import annotations

import asyncio
import inspect
import threading
from types import SimpleNamespace

import pytest

from ccp.channels.base import ChannelError
from ccp.channels.feishu import FeishuAdapter, FeishuRawAdapter, FeishuSdkAdapter

APP_ID = "cli_sdk_test"
APP_SECRET = "placeholder-sdk-secret"


class FakeSendError:
    def __init__(self, code: str = "fake_error") -> None:
        self.code = code


class FakeSendResult:
    def __init__(self, success: bool = True, message_id: str = "om_sent", code: str = "fake_error") -> None:
        self.success = success
        self.message_id = message_id if success else None
        self.error = None if success else FakeSendError(code)


class FakeInbound:
    def __init__(self, message_id: str = "om_1", text: str = "在吗") -> None:
        self.message_id = message_id
        self.chat_id = "oc_1"
        self.chat_type = "group"
        self.content_text = text
        self.sender_id = "ou_user"
        self.sender_name = "阿青"
        self.sender_is_bot = False
        self.mentioned_bot = True
        self.reply_to_message_id = "om_parent"
        self.resources = [SimpleNamespace(type="image", file_key="file_img_1")]
        self.raw_content_type = "text"


class FakeChannel:
    def __init__(self) -> None:
        self.handlers: dict[str, object] = {}
        self.raw_handlers: dict[str, object] = {}
        self.sent: list[dict] = []
        self.started = 0
        self.stopped = 0
        self.ready = False
        self.webhook_calls: list[dict] = []
        self.send_result: FakeSendResult = FakeSendResult()
        self.webhook_status = 200

    def on(self, event: str, handler) -> None:
        self.handlers[event] = handler

    def on_raw_event(self, event: str, handler) -> None:
        self.raw_handlers[event] = handler

    async def start_background(self, timeout: float = 30.0) -> None:
        self.started += 1
        self.ready = True

    async def disconnect(self) -> None:
        self.stopped += 1
        self.ready = False

    @property
    def is_ready(self) -> bool:
        return self.ready

    def get_bot_identity(self):
        return SimpleNamespace(name="CCP", open_id="ou_bot")

    async def send(self, to, message, opts=None):
        self.sent.append({"to": to, "message": message, "opts": opts})
        return self.send_result

    async def handle_webhook_request(self, headers, body):
        self.webhook_calls.append({"headers": headers, "body": body})
        if self.webhook_status == 200 and "message" in self.handlers:
            result = self.handlers["message"](FakeInbound())
            if inspect.isawaitable(result):
                await result
        return self.webhook_status, b"ok"


def make(channel: FakeChannel | None = None, **config):
    fake = channel or FakeChannel()
    base = {
        "app_id": APP_ID,
        "app_secret": APP_SECRET,
        "api_base": "http://127.0.0.1:1",
        "feishu_impl": "sdk",
        **config,
    }
    return FeishuAdapter(base, channel=fake), fake


async def dispatch(adapter: FeishuAdapter, inbound: object):
    """Drive the SDK-loop callback as the real SDK does, then wait its bridge."""
    adapter._control_loop = asyncio.get_running_loop()
    adapter._on_sdk_message(inbound)
    await asyncio.sleep(0.05)


def test_selector_defaults_to_sdk_and_raw_falls_back():
    sdk, _ = make()
    raw = FeishuAdapter(
        {"app_id": APP_ID, "app_secret": APP_SECRET, "feishu_impl": "raw", "api_base": "http://127.0.0.1:1"}
    )
    assert isinstance(sdk, FeishuSdkAdapter)
    assert isinstance(raw, FeishuRawAdapter)


async def test_start_registers_callback_and_stop_disconnects():
    adapter, fake = make()
    await adapter.start()
    try:
        assert "message" in fake.handlers
        assert fake.started == 1
        assert fake.ready is True
    finally:
        await adapter.stop()
    assert fake.stopped == 1


async def test_sdk_message_normalizes_text_and_image():
    adapter, fake = make()
    received = []

    async def sink(messages):
        received.extend(messages)

    adapter.on_inbound = sink
    await dispatch(adapter, FakeInbound())
    assert len(received) == 1
    message = received[0]
    assert message.session_id == "feishu:chat:oc_1"
    assert message.text == "在吗"
    assert message.image_urls == ["file_img_1"]
    assert message.at_me is True
    assert message.reply_to == "om_parent"


async def test_sdk_duplicate_message_idempotent():
    adapter, _ = make()
    received = []

    async def sink(messages):
        received.extend(messages)

    adapter.on_inbound = sink
    await dispatch(adapter, FakeInbound())
    await dispatch(adapter, FakeInbound())
    assert len(received) == 1


async def test_sdk_empty_content_skipped():
    adapter, _ = make()
    received = []

    async def sink(messages):
        received.extend(messages)

    adapter.on_inbound = sink
    inbound = FakeInbound()
    inbound.content_text = "   "
    inbound.resources = []
    await dispatch(adapter, inbound)
    assert received == []


async def test_sdk_send_text_shape_and_reply():
    adapter, fake = make()
    try:
        result = await adapter.send_text("feishu:chat:oc_1", "你好", reply_to="om_0")
    finally:
        await adapter.stop()
    assert result.ok and result.message_id == "om_sent"
    assert fake.sent[-1] == {
        "to": "oc_1",
        "message": {"text": "你好"},
        "opts": {"reply_to": "om_0"},
    }


async def test_sdk_send_text_empty_rejected():
    adapter, fake = make()
    try:
        result = await adapter.send_text("feishu:chat:oc_1", "  ")
    finally:
        await adapter.stop()
    assert result.error_code == "empty_content"
    assert fake.sent == []


async def test_sdk_send_image_key_shape():
    adapter, fake = make()
    try:
        result = await adapter.send_image("feishu:chat:oc_1", "img_abc", caption="图")
    finally:
        await adapter.stop()
    assert result.ok
    assert fake.sent[-1]["message"] == {"image": {"source": "img_abc"}, "caption": "图"}


async def test_sdk_send_failure_maps_error():
    adapter, fake = make()
    fake.send_result = FakeSendResult(success=False, code="frequency_limit")
    try:
        result = await adapter.send_text("feishu:chat:oc_1", "你好")
    finally:
        await adapter.stop()
    assert result.ok is False
    assert result.error_code == "feishu_send_failed"
    assert result.detail["code"] == "frequency_limit"


async def test_sdk_webhook_delegates_to_sdk_and_rejects_bad_status():
    adapter, fake = make()
    received = []

    async def sink(messages):
        received.extend(messages)

    adapter.on_inbound = sink
    await adapter.start()
    try:
        messages = await adapter.on_message(
            {}, headers={"X-Lark-Signature": "x"}, raw_body=b"{}"
        )
        assert messages == []
        assert fake.webhook_calls
        for _ in range(50):
            if received:
                break
            await asyncio.sleep(0.01)
        assert len(received) == 1
        fake.webhook_status = 401
        with pytest.raises(ChannelError) as caught:
            await adapter.on_message({}, headers={}, raw_body=b"{}")
        assert caught.value.code == "signature_invalid"
    finally:
        await adapter.stop()


async def test_sdk_p2p_chat_entered_emits_chat_entered_event():
    adapter, fake = make()
    seen: list[dict] = []

    async def sink(event: dict) -> None:
        seen.append(event)

    adapter.on_event = sink
    try:
        await adapter.start()
        handler = fake.raw_handlers[adapter.CHAT_ENTERED_EVENT]
        handler(
            {
                "operator": {"open_id": "ou_operator"},
                "chat_id": "oc_p2p",
                "event_type": adapter.CHAT_ENTERED_EVENT,
            }
        )
        for _ in range(50):
            if seen:
                break
            await asyncio.sleep(0.01)
    finally:
        await adapter.stop()
    assert len(seen) == 1
    event = seen[0]
    assert event["kind"] == "chat.entered"
    assert event["payload"]["open_id"] == "ou_operator"
    assert event["payload"]["open_chat_id"] == "oc_p2p"
    assert event["payload"]["event_type"] == adapter.CHAT_ENTERED_EVENT


async def test_sdk_health_reports_identity():
    adapter, fake = make()
    try:
        await adapter.start()
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] is True
    assert health["impl"] == "sdk"
    assert health["account"]["name"] == "CCP"
    assert fake.started == 1

def test_real_sdk_channel_constructs_without_network():
    adapter = FeishuAdapter(
        {
            "app_id": "cli_construct_only",
            "app_secret": "placeholder-construct",
            "api_base": "https://open.feishu.cn",
        }
    )
    assert isinstance(adapter, FeishuSdkAdapter)
    assert adapter._channel.__class__.__name__ == "FeishuChannel"
    assert adapter._transport == "ws"
    assert adapter._channel.config.security.mode == "strict"

async def test_sdk_send_exception_maps_error():
    adapter, fake = make()

    async def boom(*args, **kwargs):
        raise RuntimeError("boom")

    fake.send = boom  # type: ignore[method-assign]
    try:
        result = await adapter.send_text("feishu:chat:oc_1", "你好")
    finally:
        await adapter.stop()
    assert result.ok is False
    assert result.error_code == "feishu_send_failed"
    assert result.detail["error"] == "RuntimeError"


def test_sdk_message_callback_bridges_from_sdk_thread():
    """SDK message callbacks run on the SDK loop; ingest must run on control loop.

    Regression: ``_on_sdk_message`` used to be async and awaited ``emit`` on
    the SDK background loop. The event was persisted but the writer future
    never resolved on the control loop, so the message row and reply pipeline
    stalled silently (live 8788: group @ arrived, no reply, no messages row).
    """

    async def main() -> None:
        adapter, _fake = make()
        adapter._control_loop = asyncio.get_running_loop()
        seen: list = []
        done = asyncio.Event()

        async def sink(messages):
            seen.extend(messages)
            done.set()

        adapter.on_inbound = sink
        thread = threading.Thread(
            target=adapter._on_sdk_message, args=(FakeInbound(),), daemon=True
        )
        thread.start()
        thread.join(timeout=2)
        assert not thread.is_alive()
        await asyncio.wait_for(done.wait(), timeout=2)
        assert len(seen) == 1
        assert seen[0].session_id == "feishu:chat:oc_1"

    asyncio.run(main())


def test_sdk_p2p_message_normalizes_private_and_at_me():
    """p2p 消息在飞书 SDK 里 chat_type=p2p，且不会带 @；仍应进入私聊回复链路。"""

    async def main() -> None:
        adapter, _fake = make()
        seen: list = []

        async def sink(messages):
            seen.extend(messages)

        adapter.on_inbound = sink
        inbound = FakeInbound(message_id="om_p2p_1", text="你好")
        inbound.chat_type = "p2p"
        inbound.mentioned_bot = False
        await dispatch(adapter, inbound)
        assert len(seen) == 1
        message = seen[0]
        assert message.chat_type == "private"
        assert message.session_id == "feishu:chat:oc_1"
        assert message.at_me is True

    asyncio.run(main())

