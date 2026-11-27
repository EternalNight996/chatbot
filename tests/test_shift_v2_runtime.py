"""AC-S8/S9：同账号两班路由与官方同 AppID 单连接。"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ccp.adapters.official import OfficialAdapter
from ccp.adapters.official_registry import OfficialRegistry
from ccp.adapters.onebot import OneBotAdapter
from ccp.api.app import create_app
from ccp.config import Settings
from ccp.services.autoreply import AutoReply


class FakeIngest:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    async def emit(self, events: list[dict]) -> list[dict]:
        self.calls.append(events)
        return events


class FakeDB:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    async def query(self, sql: str, params=()):
        return list(self.rows)

    async def query_one(self, sql: str, params=()):
        return self.rows[0] if self.rows else None


def bot_row(
    bot_id: str,
    name: str,
    *,
    transport: str = "onebot",
    start: str = "00:00",
    end: str = "12:00",
    app_id: str = "",
) -> dict:
    if transport == "official":
        config = {"app_id": app_id, "app_secret": "secret"}
    else:
        config = {"self_id": "10001"}
    return {
        "id": bot_id,
        "name": name,
        "platform": "qq",
        "transport": transport,
        "config": json.dumps(config, ensure_ascii=False),
        "work_state": "working",
        "shift_id": "custom",
        "shift_start": start,
        "shift_end": end,
        "shift_label": name,
        "shift_active": 0,
        "created_at": 1,
    }


def inbound(message_id: int) -> dict:
    return {
        "post_type": "message",
        "message_type": "group",
        "message_id": message_id,
        "group_id": 111,
        "user_id": 555,
        "self_id": 10001,
        "time": 1700000000,
        "sender": {"nickname": "张三"},
        "message": [{"type": "text", "data": {"text": "在吗"}}],
    }


async def _wait_calls(ingest: FakeIngest, count: int = 1, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if len(ingest.calls) >= count:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"ingest calls={len(ingest.calls)}, expected {count}")


@pytest.mark.asyncio
async def test_ac_s8_same_account_routes_only_active_bot_by_clock():
    rows = [
        bot_row("bot_day", "日班", start="00:00", end="12:00"),
        bot_row("bot_night", "夜班", start="12:00", end="24:00"),
    ]
    clock = {"now": datetime(2026, 11, 22, 11, 59)}
    ingest = FakeIngest()
    adapter = OneBotAdapter(
        ingest,
        FakeDB(rows),
        SimpleNamespace(),
        "http://onebot.local",
        now_fn=lambda: clock["now"],
    )
    cases = [
        (datetime(2026, 11, 22, 11, 59), "bot_day"),
        (datetime(2026, 11, 22, 12, 0), "bot_night"),
        (datetime(2026, 11, 22, 23, 59), "bot_night"),
        (datetime(2026, 11, 23, 0, 0), "bot_day"),
    ]
    try:
        for index, (now, expected) in enumerate(cases):
            clock["now"] = now
            response = await adapter.handle_event(inbound(9000 + index))
            assert response["ok"] is True, response
            await _wait_calls(ingest, index + 1)
            event = ingest.calls[-1][0]
            assert event["bot_id"] == expected, (now, event)
            assert event["payload"].get("skipped") is None
    finally:
        await adapter.stop()


@pytest.mark.asyncio
async def test_ac_s8_off_shift_still_persists_but_skips():
    rows = [bot_row("bot_day", "日班", start="00:00", end="12:00")]
    ingest = FakeIngest()
    adapter = OneBotAdapter(
        ingest,
        FakeDB(rows),
        SimpleNamespace(),
        "http://onebot.local",
        now_fn=lambda: datetime(2026, 11, 22, 13, 0),
    )
    try:
        response = await adapter.handle_event(inbound(9100))
        assert response == {"ok": True, "skipped": "off_shift"}
        await _wait_calls(ingest)
        event = ingest.calls[0][0]
        assert event["bot_id"] == "bot_day"
        assert event["payload"]["skipped"] == "off_shift"
    finally:
        await adapter.stop()


@pytest.mark.asyncio
async def test_off_shift_payload_never_calls_autoreply_llm(tmp_path):
    settings = SimpleNamespace(
        data_dir=tmp_path,
        ai_enabled=True,
        llm_provider="deepseek",
        llm_model="deepseek-chat",
        llm_base="https://api.deepseek.com",
        llm_key="test-key",
        provider_keys={},
        llm_key_file=str(tmp_path / ".env"),
        llm_key_name="TEST_KEY",
        ai_history=8,
        ai_cooldown=8,
        ai_require_mention=True,
        ai_max_tokens=100,
        web_search=False,
    )
    ai = AutoReply(
        db=None,
        ingest=FakeIngest(),
        bots=None,
        settings=settings,
        adapter_getter=lambda: None,
    )
    called = 0

    async def fake_chat(*_args, **_kwargs):
        nonlocal called
        called += 1
        return "不应调用", 0, 0

    ai._chat = fake_chat
    await ai.handle(
        {
            "bot_id": "bot_day",
            "payload": {
                "skipped": "off_shift",
                "text": "在吗",
                "chat": {"type": "group"},
                "user": {"id": "555"},
            },
        }
    )
    assert called == 0


@pytest.mark.asyncio
async def test_ac_s9_same_app_id_shares_one_adapter_and_routes_active(monkeypatch):
    rows = [
        bot_row(
            "official_day",
            "官方日班",
            transport="official",
            start="00:00",
            end="12:00",
            app_id="app-shared",
        ),
        bot_row(
            "official_night",
            "官方夜班",
            transport="official",
            start="12:00",
            end="24:00",
            app_id="app-shared",
        ),
    ]
    clock = {"now": datetime(2026, 11, 22, 11, 59)}
    ingest = FakeIngest()

    async def noop_start(self):
        self._connected = False

    async def noop_stop(self):
        self._connected = False

    monkeypatch.setattr(OfficialAdapter, "start", noop_start)
    monkeypatch.setattr(OfficialAdapter, "stop", noop_stop)
    registry = OfficialRegistry(
        ingest,
        FakeDB(rows),
        SimpleNamespace(),
        token_url="https://example.invalid/token",
        api_base="https://example.invalid/api",
        now_fn=lambda: clock["now"],
    )
    await registry.start()
    try:
        day_adapter = registry._adapters["official_day"]
        night_adapter = registry._adapters["official_night"]
        assert day_adapter is night_adapter
        assert day_adapter.bot_id is None

        await day_adapter._dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {"id": "m1", "content": "hi", "group_openid": "g1", "author": {"user_openid": "u1"}},
        )
        assert ingest.calls[-1][0]["bot_id"] == "official_day"

        clock["now"] = datetime(2026, 11, 22, 12, 0)
        await day_adapter._dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {"id": "m2", "content": "hi", "group_openid": "g1", "author": {"user_openid": "u1"}},
        )
        assert ingest.calls[-1][0]["bot_id"] == "official_night"

        called: list[str] = []

        async def fake_invoke(action, bot, args, *, command_id=None):
            called.append(str(bot["id"]))
            return {"ok": True, "sent": 0}

        monkeypatch.setattr(day_adapter, "invoke", fake_invoke)
        clock["now"] = datetime(2026, 11, 22, 13, 0)
        with pytest.raises(RuntimeError, match="official_off_shift"):
            await registry.invoke("message.send", rows[0], {})
        allowed = await registry.invoke("message.send", rows[1], {})
        assert allowed["ok"] is True
        assert called == ["official_night"]
    finally:
        await registry.stop()


def test_ac_s8_real_webhook_persists_only_active_bot(tmp_path):
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "runtime.db",
        mock=False,
        onebot_url="",
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        day = client.post(
            "/api/bots",
            json={
                "platform": "qq",
                "name": "日班",
                "transport": "onebot",
                "mode": "dream",
                "config": {"self_id": "10001", "groups": [111]},
                "shift_id": "day",
                "shift_start": "00:00",
                "shift_end": "12:00",
                "shift_label": "日班",
            },
        )
        night = client.post(
            "/api/bots",
            json={
                "platform": "qq",
                "name": "夜班",
                "transport": "onebot",
                "mode": "dream",
                "config": {"self_id": "10001", "groups": [111]},
                "shift_id": "night",
                "shift_start": "12:00",
                "shift_end": "24:00",
                "shift_label": "夜班",
            },
        )
        assert day.status_code == 201, day.text
        assert night.status_code == 201, night.text
        day_id = day.json()["id"]
        night_id = night.json()["id"]

        clock = {"now": datetime(2026, 11, 22, 11, 59)}
        app.state.ctx.onebot._now_fn = lambda: clock["now"]
        assert client.post("/api/onebot/event", json=inbound(9200)).json()["ok"] is True

        def count(bot_id: str) -> int:
            conn = sqlite3.connect(str(settings.db_path))
            try:
                return conn.execute(
                    "SELECT COUNT(*) FROM messages WHERE bot_id=? AND session_id='qq:group:111'",
                    (bot_id,),
                ).fetchone()[0]
            finally:
                conn.close()

        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and count(day_id) == 0:
            time.sleep(0.02)
        assert count(day_id) == 1
        assert count(night_id) == 0

        clock["now"] = datetime(2026, 11, 22, 12, 0)
        assert client.post("/api/onebot/event", json=inbound(9201)).json()["ok"] is True
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and count(night_id) == 0:
            time.sleep(0.02)
        assert count(night_id) == 1
        assert count(day_id) == 1
