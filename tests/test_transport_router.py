from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from ccp.adapters.router import TransportRouter


class FakeChannelAdapter:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def send_text(self, session_id: str, text: str, **kwargs):
        self.calls.append((session_id, text, kwargs))
        return SimpleNamespace(ok=True, message_id="om_sent", error_code=None)


class FakeChannelRegistry:
    def __init__(self, adapter) -> None:
        self._adapter = adapter

    def adapter_for(self, bot: dict):
        return self._adapter


class FakeOneBot:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def invoke(self, action: str, bot: dict, args: dict, *, command_id=None):
        self.calls.append((action, bot, args))
        return {"sent": True, "ack": "onebot"}


def test_channel_bot_routes_to_channel_adapter():
    async def main() -> None:
        channel = FakeChannelAdapter()
        onebot = FakeOneBot()
        router = TransportRouter(onebot, lambda: FakeChannelRegistry(channel))
        out = await router.invoke(
            "message.send",
            {"id": "bot_fs", "transport": "channel", "platform": "feishu"},
            {"session_id": "feishu:chat:oc_1", "text": "你好"},
        )
        assert out == {"sent": True, "message_id": "om_sent"}
        assert channel.calls[0][0] == "feishu:chat:oc_1"
        assert channel.calls[0][1] == "你好"
        assert onebot.calls == []

    asyncio.run(main())


def test_onebot_bot_routes_to_onebot_adapter():
    async def main() -> None:
        channel = FakeChannelAdapter()
        onebot = FakeOneBot()
        router = TransportRouter(onebot, lambda: FakeChannelRegistry(channel))
        out = await router.invoke(
            "message.send",
            {"id": "bot_qq", "transport": "onebot", "platform": "qq"},
            {"session_id": "qq:group:123", "text": "在吗"},
        )
        assert out["ack"] == "onebot"
        assert channel.calls == []
        assert onebot.calls[0][0] == "message.send"

    asyncio.run(main())


def test_channel_send_failure_raises():
    class Failing(FakeChannelAdapter):
        async def send_text(self, session_id: str, text: str, **kwargs):
            return SimpleNamespace(ok=False, message_id=None, error_code="frequency_limit")

    async def main() -> None:
        router = TransportRouter(FakeOneBot(), lambda: FakeChannelRegistry(Failing()))
        with pytest.raises(RuntimeError, match="channel_send_failed:frequency_limit"):
            await router.invoke(
                "message.send",
                {"id": "bot_fs", "transport": "channel"},
                {"session_id": "feishu:chat:oc_1", "text": "你好"},
            )

    asyncio.run(main())
