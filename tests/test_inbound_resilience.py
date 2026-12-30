"""入站韧性：paused 不丢消息 + 静默告警 silent_bot。

覆盖点：
* paused 入站仍然入库（message.received 带 skipped=paused），但不产生任何出站；
* /api/insights 按 bot、按天给出 paused_missed 及其中 @ 数量；
* 恢复 working 后新消息走正常路径；
* silent_bot 在 working 有 @ 无出站时发 P1，抑制窗口内不重复，出站恢复后 recovered，
  paused 及 paused 期间的历史消息都不误报。
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from ccp.adapters.onebot import OneBotAdapter
from ccp.api.app import create_app
from ccp.config import Settings
from ccp.db import Database
from ccp.services.autoreply import AutoReply
from ccp.services.notifier import Notifier
from ccp.services.silence import SilentBotGuard

# --------------------------------------------------------------------- helpers


def wait_for(fn, timeout: float = 5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.02)
    return fn()


def db_rows(db: Database, sql: str, params=()) -> list[dict]:
    conn = db.connect_read()
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def event_payload(db: Database, bot_id: str, message_id: str) -> dict | None:
    rows = db_rows(
        db,
        "SELECT payload FROM events WHERE bot_id = ? AND kind = 'message.received'",
        [bot_id],
    )
    for row in rows:
        payload = json.loads(row["payload"])
        if payload.get("platform_msg_id") == message_id:
            return payload
    return None


class FakeDB:
    """OneBotAdapter 只需要 _resolve_bot 的查询。"""

    def __init__(self, work_state: str = "working") -> None:
        self.work_state = work_state

    async def query(self, sql: str, params=()) -> list[dict]:
        return [
            {
                "id": "bot-1",
                "name": "值班机器人",
                "platform": "qq",
                "transport": "onebot",
                "config": json.dumps({"self_id": "10001", "groups": [111]}),
                "work_state": self.work_state,
            }
        ]


class FakeIngest:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    async def emit(self, events: list[dict]) -> list[dict]:
        self.calls.append(events)
        return events


def inbound_event(*, message_id: int = 9001, at: bool = True, ts: int | None = None) -> dict:
    message: list[dict] = []
    if at:
        message.append({"type": "at", "data": {"qq": "10001"}})
    message.append({"type": "text", "data": {"text": "在吗"}})
    return {
        "post_type": "message",
        "message_type": "group",
        "message_id": message_id,
        "group_id": 111,
        "user_id": 555,
        "self_id": 10001,
        "time": int(ts if ts is not None else time.time()),
        "sender": {"nickname": "张三"},
        "message": message,
    }


# --------------------------------------------------------- paused 入站不丢


@pytest.fixture()
def app_client(tmp_path):
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "inbound.db",
        mock=False,
        onebot_url="http://onebot.local",
        onebot_token="secret",
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, app


def make_bot(client: TestClient) -> dict:
    response = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": "QQ小水",
            "title": "QQ 助手",
            "persona": "你是QQ群里的客服小水。",
            "transport": "onebot",
            "endpoint": "http://onebot.local",
            "config": {"self_id": "10001", "groups": [111, 222]},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_paused_message_persisted_and_counted_but_not_sent(app_client):
    client, app = app_client
    bot = make_bot(client)
    assert client.post(f"/api/bots/{bot['id']}/work", json={"enabled": False}).status_code == 200

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": 1}})

    app.state.ctx.onebot._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    db: Database = app.state.ctx.db

    response = client.post(
        "/api/onebot/event",
        json=inbound_event(message_id=9002),
        headers={"x-onebot-token": "secret"},
    )
    assert response.status_code == 200
    assert response.json().get("skipped") == "paused"

    payload = wait_for(lambda: event_payload(db, bot["id"], "9002"))
    assert payload is not None, "paused 消息没有写入 message.received"
    assert payload["skipped"] == "paused"
    assert payload["at_me"] is True
    assert payload["text"] == "在吗"

    messages = wait_for(
        lambda: db_rows(
            db,
            "SELECT role, content FROM messages WHERE bot_id = ? AND platform_msg_id = '9002'",
            [bot["id"]],
        )
    )
    assert messages == [{"role": "user", "content": "在吗"}]

    insights = client.get("/api/insights?days=7").json()
    paused = [item for item in insights["paused_missed"] if item["bot_id"] == bot["id"]]
    assert paused, insights["paused_missed"]
    assert paused[-1]["count"] == 1
    assert paused[-1]["at_me"] == 1
    assert paused[-1]["bot_name"] == "QQ小水"
    assert insights["totals"]["paused_missed"] == 1
    assert insights["totals"]["paused_missed_at"] == 1

    assert calls == [], f"paused 期间不应有任何出站，实际: {calls}"

    # 恢复 working 后，新消息回到正常路径，不再带 skipped 标记。
    assert client.post(f"/api/bots/{bot['id']}/work", json={"enabled": True}).status_code == 200
    response = client.post(
        "/api/onebot/event",
        json=inbound_event(message_id=9003),
        headers={"x-onebot-token": "secret"},
    )
    assert response.json() == {"ok": True, "event": "message.received"}
    fresh = wait_for(lambda: event_payload(db, bot["id"], "9003"))
    assert fresh is not None
    assert "skipped" not in fresh

    def two_messages():
        rows = db_rows(
            db,
            "SELECT content FROM messages WHERE bot_id = ? AND session_id = 'qq:group:111'",
            [bot["id"]],
        )
        return rows if len(rows) >= 2 else None

    messages = wait_for(two_messages)
    assert messages is not None, "恢复 working 后新消息没有入库"
    assert [row["content"] for row in messages] == ["在吗", "在吗"]

    insights = client.get("/api/insights?days=7").json()
    paused = [item for item in insights["paused_missed"] if item["bot_id"] == bot["id"]]
    assert sum(item["count"] for item in paused) == 1


async def test_paused_event_carries_skipped_in_payload():
    ingest = FakeIngest()
    adapter = OneBotAdapter(
        ingest, FakeDB(work_state="paused"), SimpleNamespace(), "http://onebot.local"
    )
    await adapter.start()
    try:
        result = await adapter.handle_event(inbound_event(message_id=9101))
        assert result == {"ok": True, "skipped": "paused"}
        for _ in range(200):
            if ingest.calls:
                break
            await asyncio.sleep(0.01)
        assert ingest.calls, "paused 消息没有进入 ingest"
        event = ingest.calls[0][0]
        assert event["payload"]["skipped"] == "paused"
        assert event["payload"]["at_me"] is True
    finally:
        await adapter.stop()


# ------------------------------------------------------- AutoReply 不补回


class _FakeWriter:
    async def sql(self, *args, **kwargs) -> None:
        return None


class _FakeReplyIngest:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []
        self._writer = _FakeWriter()

    async def emit(self, events: list[dict]) -> list[dict]:
        self.calls.append(events)
        return events


class _FakeBots:
    def __init__(self, state: str) -> None:
        self.state = state

    async def get(self, bot_id: str) -> dict:
        return {
            "id": bot_id,
            "name": "值班机器人",
            "platform": "qq",
            "work_state": self.state,
            "config": {"groups": [111]},
        }


class _FakeChatDB:
    async def query_one(self, sql: str, params=()):
        return None

    async def query(self, sql: str, params=()):
        return []


class _FakeAdapter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def invoke(self, action: str, bot: dict, args: dict, *, command_id=None):
        self.calls.append((action, args))
        return {"ok": True, "sent": 1}


def _reply_settings(tmp_path) -> SimpleNamespace:
    return SimpleNamespace(
        ai_enabled=True,
        llm_provider="teamorouter",
        provider_keys={},
        llm_key="test-key",
        llm_base="http://llm.local/v1",
        llm_model="test-model",
        llm_key_file="",
        llm_key_name="X",
        ai_max_tokens=100,
        ai_cooldown=8,
        ai_require_mention=True,
        ai_history=8,
        data_dir=tmp_path,
    )


def _reply_event(*, skipped: str | None = None) -> dict:
    payload = {
        "text": "在吗",
        "at_me": True,
        "mentions": ["10001"],
        "user": {"id": "555", "name": "张三"},
        "chat": {"type": "group", "name": "111"},
    }
    if skipped:
        payload["skipped"] = skipped
    return {
        "bot_id": "bot-1",
        "session_id": "qq:group:111",
        "payload": payload,
    }


async def test_autoreply_skips_paused_and_replies_after_resume(tmp_path, monkeypatch):
    settings = _reply_settings(tmp_path)
    ingest = _FakeReplyIngest()
    adapter = _FakeAdapter()
    reply = AutoReply(
        db=_FakeChatDB(),
        ingest=ingest,
        bots=_FakeBots("working"),
        settings=settings,
        adapter_getter=lambda: adapter,
    )

    async def fake_chat(bot, history, text, extra_prompt="", **kwargs):
        return "在的", 0, 0

    monkeypatch.setattr(reply, "_chat", fake_chat)

    await reply.handle(_reply_event(skipped="paused"))
    assert adapter.calls == [], "paused 消息不能补回复"

    await reply.handle(_reply_event())
    assert len(adapter.calls) == 1
    action, args = adapter.calls[0]
    assert action == "message.send"
    assert args["text"] == "在的"
    assert args["session_id"] == "qq:group:111"


# ------------------------------------------------------------- silent_bot


class Clock:
    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def alerts(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def add_bot(db: Database, bot_id: str = "bot-1", state: str = "working", name: str = "值班号") -> None:
    conn = db.connect_write()
    try:
        conn.execute(
            "INSERT INTO bots (id, name, platform, adapter, transport, status, work_state,"
            " created_at, updated_at) VALUES (?, ?, 'qq', 'onebot', 'onebot', 'online', ?, 0, 0)",
            [bot_id, name, state],
        )
        conn.commit()
    finally:
        conn.close()


def add_event(db: Database, bot_id: str, kind: str, ts: int, payload: dict) -> None:
    conn = db.connect_write()
    try:
        conn.execute(
            "INSERT INTO events (ts, bot_id, kind, payload) VALUES (?, ?, ?, ?)",
            [ts, bot_id, kind, json.dumps(payload, ensure_ascii=False)],
        )
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def silence_env(tmp_path):
    settings = Settings.load(
        data_dir=tmp_path, db_path=tmp_path / "silence.db", mock=False
    )
    db = Database(settings.db_path, settings.schema_dir)
    db.migrate()
    clock = Clock()
    notifier = Notifier(
        data_dir=tmp_path,
        desktop_sender=lambda title, body: None,
        clock=clock,
    )
    guard = SilentBotGuard(db, notifier)
    return db, guard, clock, tmp_path / "logs" / "alerts.jsonl"


async def test_silent_bot_alerts_suppresses_and_recovers(silence_env):
    db, guard, clock, path = silence_env
    add_bot(db)
    now = 1_700_000_000_000

    add_event(db, "bot-1", "message.received", now - 60_000, {"at_me": True})
    results = await guard.check(now=now)
    assert results and results[0]["state"] == "alert"
    rows = alerts(path)
    assert [row["kind"] for row in rows] == ["alert"]
    assert rows[0]["event"] == "silent_bot"
    assert rows[0]["severity"] == "P1"
    assert rows[0]["key"] == "silent_bot:bot-1"
    assert rows[0]["detail"]["inbound_at"] == 1

    # 抑制窗口内仍有 @ 且仍无出站：不重复写告警。
    clock.value += 60
    add_event(db, "bot-1", "message.received", now + 1_000, {"at_me": True})
    results = await guard.check(now=now + 1_000)
    assert results and results[0]["state"] == "alert"
    assert results[0]["delivered"] is False
    assert len(alerts(path)) == 1

    # 有成功出站后补 recovered。
    add_event(db, "bot-1", "message.sent", now + 2_000, {"text": "在的"})
    clock.value += 60
    results = await guard.check(now=now + 2_000)
    assert results and results[0]["state"] == "recovered"
    rows = alerts(path)
    assert [row["kind"] for row in rows] == ["alert", "recovered"]
    assert rows[-1]["event"] == "silent_bot"
    assert rows[-1]["key"] == "silent_bot:bot-1"


async def test_silent_bot_ignores_paused_bot(silence_env):
    db, guard, clock, path = silence_env
    add_bot(db, state="paused")
    now = 1_700_000_000_000
    add_event(db, "bot-1", "message.received", now - 60_000, {"at_me": True})

    results = await guard.check(now=now)
    assert results == []
    assert alerts(path) == []


async def test_silent_bot_ignores_paused_skipped_inbound_after_resume(silence_env):
    """恢复 working 后，暂停期那条 @ 不能把机器人误判成静默。"""
    db, guard, clock, path = silence_env
    add_bot(db)
    now = 1_700_000_000_000
    add_event(
        db,
        "bot-1",
        "message.received",
        now - 60_000,
        {"at_me": True, "skipped": "paused"},
    )

    results = await guard.check(now=now)
    assert results == []
    assert alerts(path) == []


async def test_silent_bot_not_triggered_without_at(silence_env):
    db, guard, clock, path = silence_env
    add_bot(db)
    now = 1_700_000_000_000
    add_event(db, "bot-1", "message.received", now - 60_000, {"at_me": False})

    results = await guard.check(now=now)
    assert results == []
    assert alerts(path) == []
