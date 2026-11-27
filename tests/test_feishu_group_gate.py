"""Feishu group authorization and reply gate.

Two behaviours required by the fix:
- an unauthorized Feishu group stays silent (no LLM / no send);
- an authorized Feishu group with the ``reply`` feature reaches the reply path.
"""
from __future__ import annotations

import functools
import json
import sqlite3
from types import SimpleNamespace

import pytest

from ccp.services.autoreply import AutoReply
from v160_helpers import approve, create_auth, make_bot, v160_client

FEISHU_CHAT = "oc_0da59fbcc8dcd19fbcd5a5d5c13406b1"


class FakeIngest:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def emit(self, rows) -> None:
        self.rows.extend(rows)


class FakeBots:
    def __init__(self, bot: dict) -> None:
        self._bot = bot

    async def get(self, bot_id: str):
        return self._bot if bot_id == self._bot["id"] else None


class FakeGroupAuth:
    def __init__(self, row: dict | None, policy: dict | None) -> None:
        self._row = row
        self._policy = policy

    async def get(self, group_id: str, bot_id: str):
        return self._row

    async def policy(self, bot_id: str, group_id: str):
        return self._policy


class FakeDB:
    async def query_one(self, sql: str, params):
        if "chat_settings" in sql:
            return {"ai_enabled": 1, "prompt": ""}
        return None

    async def query(self, sql: str, params):
        return []


class FakeAdapter:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def invoke(self, action: str, bot: dict, args: dict, command_id=None):
        self.sent.append(args)
        return {"ok": True}


def make_feishu_bot(client, app) -> dict:
    return client.portal.call(
        functools.partial(
            app.state.ctx.bots.create,
            platform="feishu",
            name="飞书验证机器人",
            transport="channel",
            config={"channel_platform": "feishu"},
        )
    )


def test_feishu_group_auth_product_path(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_feishu_bot(client, app)
        assert (
            client.portal.call(
                app.state.ctx.group_auth.reply_allowed, FEISHU_CHAT, bot["id"]
            )
            is False
        )

        created = create_auth(client, FEISHU_CHAT, bot["id"], owner="ou-owner")
        assert created["group_id"] == FEISHU_CHAT
        assert created["status"] == "pending"
        assert (
            client.portal.call(
                app.state.ctx.group_auth.reply_allowed, FEISHU_CHAT, bot["id"]
            )
            is False
        )

        approved = approve(client, FEISHU_CHAT, bot["id"])
        assert approved["status"] == "active"
        assert approved["allowed_features"] == ["reply"]
        assert (
            client.portal.call(
                app.state.ctx.group_auth.reply_allowed, FEISHU_CHAT, bot["id"]
            )
            is True
        )

        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            auth = conn.execute(
                "SELECT status, allowed_features, expires_at, hourly_cap, daily_cap"
                " FROM group_auth LEFT JOIN group_channels USING (group_id, bot_id)"
                " WHERE group_id = ? AND bot_id = ?",
                (FEISHU_CHAT, bot["id"]),
            ).fetchone()
            channel = conn.execute(
                "SELECT enabled, hourly_cap, daily_cap FROM group_channels"
                " WHERE group_id = ? AND bot_id = ?",
                (FEISHU_CHAT, bot["id"]),
            ).fetchone()
        finally:
            conn.close()

        assert auth is not None
        assert auth[0] == "active"
        assert json.loads(auth[1]) == ["reply"]
        assert auth[2] == 0
        assert auth[3] == 5
        assert auth[4] == 30
        assert channel == (1, 5, 30)


def test_feishu_chat_id_rejected_for_qq_bot(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        response = client.post(
            "/api/groups",
            json={
                "group_id": FEISHU_CHAT,
                "bot_id": bot["id"],
                "owner_id": "owner-1",
            },
        )
        assert response.status_code == 400, response.text
        assert response.json()["code"] == "invalid_group_id"


def test_numeric_qq_group_still_creates(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        created = create_auth(client, "123456789", bot["id"])
        assert created["group_id"] == "123456789"
        assert created["status"] == "pending"


@pytest.mark.parametrize(
    "bad_group_id",
    [
        "oc_0da59",  # too short
        "feishu:oc_0da59fbcc8dcd19fbcd5a5d5c13406b1",  # platform-prefixed, not the stored id
        "0da59fbcc8dcd19fbcd5a5d5c13406b1",  # missing oc_ prefix
        "not-a-group",  # arbitrary string
    ],
)
def test_invalid_group_id_rejected_for_feishu(tmp_path, monkeypatch, bad_group_id):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_feishu_bot(client, app)
        response = client.post(
            "/api/groups",
            json={
                "group_id": bad_group_id,
                "bot_id": bot["id"],
                "owner_id": "owner-1",
            },
        )
        assert response.status_code == 400, response.text
        assert response.json()["code"] == "invalid_group_id"


def test_group_id_parser_maps_feishu_group_only():
    assert AutoReply._group_id(f"feishu:chat:{FEISHU_CHAT}") == FEISHU_CHAT
    assert AutoReply._group_id(f"feishu:private:{FEISHU_CHAT}") == ""
    assert AutoReply._group_id("qq:group:123456") == "123456"
    assert AutoReply._group_id("qq:private:123456") == ""


def test_strategy_gate_reads_feishu_chat_session():
    """真实飞书渠道事件的 chat 只有 type/name，群 id 必须从 session 取。

    回归 779a769：event_group_id 当时只读 chat.id/group_id，导致已授权群
    在 decide() 里被 group_allowed 判成 False，入站有记录但永不出站。
    """
    from ccp.services.strategies import event_group_id, group_allowed

    event = _group_event()
    assert "id" not in event["payload"]["chat"]
    assert event_group_id(event) == FEISHU_CHAT
    policy = {
        "group_id": FEISHU_CHAT,
        "bot_id": "bot_feishu",
        "enabled": True,
        "allowed_features": ["reply"],
        "proactive_enabled": False,
    }
    assert group_allowed(policy, event) is True

    private = {
        **event,
        "session_id": f"feishu:private:{FEISHU_CHAT}",
        "payload": {**event["payload"], "chat": {"type": "private", "name": ""}},
    }
    assert event_group_id(private) == ""
    assert group_allowed(policy, private) is False


def _make_autoreply(tmp_path, *, group_auth: FakeGroupAuth) -> tuple[AutoReply, FakeAdapter]:
    settings = SimpleNamespace(
        data_dir=tmp_path,
        ai_enabled=True,
        llm_provider="deepseek",
        llm_base="https://api.deepseek.com",
        llm_model="deepseek-chat",
        llm_key="test-key",
        provider_keys={},
        llm_key_file=str(tmp_path / ".env"),
        llm_key_name="TEST_KEY",
        ai_history=8,
        memory_enabled=False,
        ai_require_mention=True,
        ai_cooldown=0,
        ai_max_tokens=300,
    )
    adapter = FakeAdapter()
    bot = {
        "id": "bot_feishu",
        "platform": "feishu",
        "name": "飞书验证机器人",
        "persona": "测试人设",
        "config": {"ai_enabled": True},
        "work_state": "working",
    }
    ai = AutoReply(
        db=FakeDB(),
        ingest=FakeIngest(),
        bots=FakeBots(bot),
        settings=settings,
        adapter_getter=lambda: adapter,
        group_auth=group_auth,
        groups=None,
    )
    return ai, adapter


def _group_event() -> dict:
    return {
        "ts": 1,
        "bot_id": "bot_feishu",
        "platform": "feishu",
        "kind": "message.received",
        "session_id": f"feishu:chat:{FEISHU_CHAT}",
        "payload": {
            "text": "@机器人 你好",
            "platform_msg_id": "om_test",
            "at_me": True,
            "user": {"id": "ou_user", "name": "老板"},
            "chat": {"type": "group", "name": "飞书验证群"},
            "self_id": "ou_bot",
        },
    }


async def test_feishu_group_unauthorized_is_silent(tmp_path, monkeypatch):
    ai, adapter = _make_autoreply(
        tmp_path, group_auth=FakeGroupAuth(row=None, policy=None)
    )
    called = {"chat": 0}

    async def fake_chat(*args, **kwargs):
        called["chat"] += 1
        return ("收到", 1, 1)

    monkeypatch.setattr(ai, "_chat", fake_chat)
    monkeypatch.setattr("ccp.services.autoreply.decide", lambda **kwargs: (True, "faq"))

    await ai.handle(_group_event())

    assert called["chat"] == 0
    assert adapter.sent == []


async def test_feishu_group_authorized_replies(tmp_path, monkeypatch):
    policy = {
        "group_id": FEISHU_CHAT,
        "bot_id": "bot_feishu",
        "enabled": True,
        "allowed_features": ["reply"],
        "proactive_enabled": False,
        "recruit_enabled": False,
        "hourly_cap": 5,
        "daily_cap": 30,
        "persona_override": "",
    }
    ai, adapter = _make_autoreply(
        tmp_path,
        group_auth=FakeGroupAuth(row={"status": "active"}, policy=policy),
    )
    called = {"chat": 0}

    async def fake_chat(*args, **kwargs):
        called["chat"] += 1
        return ("收到", 1, 1)

    monkeypatch.setattr(ai, "_chat", fake_chat)

    await ai.handle(_group_event())

    assert called["chat"] == 1
    assert len(adapter.sent) == 1
    assert "收到" in adapter.sent[0]["text"]
