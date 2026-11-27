"""Feishu SDK 1.4.0 shape/loop regressions (no network)."""
from __future__ import annotations

import asyncio
import inspect

import pytest
from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.channels.base import ChannelError
from ccp.channels.feishu import FeishuSdkAdapter
from ccp.config import Settings


class FakeSdkChannel:
    """Same public shape as lark_channel.FeishuChannel 1.4.0."""

    def __init__(self, *, ready: bool = False) -> None:
        self._ready = ready
        self.start_calls = 0
        self.on_calls: list[tuple[str, object]] = []

    @property
    def is_ready(self) -> bool:
        return self._ready

    async def start_background(self, *, timeout: float = 30.0) -> None:
        self.start_calls += 1
        self._ready = True

    async def disconnect(self) -> None:
        self._ready = False

    def on(self, event: str, callback: object) -> None:
        self.on_calls.append((event, callback))

    async def send(self, chat_id: str, payload: dict, opts=None):
        raise AssertionError("not used")


def make_adapter(channel: FakeSdkChannel) -> FeishuSdkAdapter:
    return FeishuSdkAdapter(
        {"app_id": "cli_test", "app_secret": "placeholder-sdk-secret", "feishu_impl": "sdk"},
        channel=channel,
    )


def test_health_reads_is_ready_property_and_returns_not_ready():
    async def run() -> None:
        channel = FakeSdkChannel(ready=False)
        adapter = make_adapter(channel)
        with pytest.raises(ChannelError) as exc:
            await adapter.health()
        assert exc.value.code == "feishu_not_ready"
        # health is a read/check operation; it must not try to start the SDK.
        assert channel.start_calls == 0

    asyncio.run(run())


def test_health_accepts_ready_property_without_calling_it():
    async def run() -> None:
        channel = FakeSdkChannel(ready=True)
        adapter = make_adapter(channel)
        result = await adapter.health()
        assert result["ok"] is True
        assert result["impl"] == "sdk"

    asyncio.run(run())


def test_start_awaits_background_once_and_keeps_main_loop_alive():
    async def run() -> None:
        channel = FakeSdkChannel(ready=False)
        adapter = make_adapter(channel)
        await adapter.start()
        assert channel.start_calls == 1
        assert adapter._started is True
        # If a previous implementation called is_ready() as a function this
        # raises TypeError; if it stopped the running loop this assertion
        # never gets a chance to run.
        assert asyncio.get_running_loop().is_running()

    asyncio.run(run())


def test_real_sdk_1_4_0_shape_without_network():
    from lark_channel import FeishuChannel

    assert isinstance(FeishuChannel.is_ready, property)
    assert inspect.iscoroutinefunction(FeishuChannel.start_background)
    assert hasattr(FeishuChannel, "disconnect")
    assert hasattr(FeishuChannel, "send")


def test_config_put_keeps_process_alive_and_test_is_200(tmp_path, monkeypatch):
    class FailingSdk(FakeSdkChannel):
        async def start_background(self, *, timeout: float = 30.0) -> None:
            self.start_calls += 1
            raise RuntimeError("simulated sdk connect failure")

    fake = FailingSdk(ready=False)
    monkeypatch.setattr(FeishuSdkAdapter, "_build_channel", lambda self: fake)
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "ccp.db",
        mock=False,
        onebot_url="",
        ai_enabled=False,
        memory_enabled=False,
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        response = client.put(
            "/api/channels/feishu/config",
            json={
                "app_id": "cli_test",
                "app_secret": "placeholder-sdk-secret",
                "feishu_impl": "sdk",
            },
        )
        assert response.status_code == 200, response.text
        assert client.get("/api/health").status_code == 200
        tested = client.post("/api/channels/feishu/test", json={})
        assert tested.status_code == 200, tested.text
        body = tested.json()
        assert body["ok"] is False
        assert body["error_code"] == "feishu_not_ready"
