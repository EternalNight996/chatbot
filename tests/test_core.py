from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.bus import EventBus
from ccp.config import Settings
from ccp.db import Database
from ccp.ingest import Ingest
from ccp.services.antirevoke import AntirevokeService
from ccp.services.bots import BotService
from ccp.services.commands import CommandService, parse_intent
from ccp.services.memory import MemoryService
from ccp.writer import Writer


@pytest.fixture()
def settings(tmp_path) -> Settings:
    return Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "test.db",
        # 示范员工只在 mock 模式 seed；这组测试断言 seed 结果，必须开启 mock。
        mock=True,
        mcp_allowed_hosts=["testserver"],
    )


@pytest.fixture()
def client(settings):
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def test_system_info(client):
    body = client.get("/api/system/info").json()
    assert body["name"] == "chatbot-cp"
    assert body["mcp_endpoint"] == "/mcp"


def test_seeded_fleet(client):
    body = client.get("/api/fleet/bots").json()
    assert body["total"] == 3
    names = sorted(b["name"] for b in body["items"])
    assert names == ["小水", "小水", "小王"]
    qq = next(b for b in body["items"] if b["platform"] == "qq")
    assert qq["title"] == "QQ 平台助手"
    assert qq["work_state"] == "working"
    assert qq["antirevoke_enabled"] is True
    assert "persona" in qq and qq["persona"]


def test_mock_seed_creates_no_official_bots(client):
    """全新 mock 库的 3 个演示员工只能是 mock，不能被前端当成官方机器人。"""
    body = client.get("/api/fleet/bots").json()
    assert body["total"] == 3
    assert all(item["transport"] == "mock" for item in body["items"])
    assert all(item["mode"] == "mock" for item in body["items"])

    conn = client.app.state.ctx.db.connect_read()
    try:
        row = conn.execute("SELECT COUNT(*) FROM bots WHERE mode = 'official'").fetchone()
    finally:
        conn.close()
    assert int(row[0]) == 0


def test_platforms(client):
    items = client.get("/api/platforms").json()["items"]
    ids = [p["id"] for p in items]
    assert {"qq", "wechat", "telegram"} <= set(ids)
    assert all(p["available"] for p in items)


def test_onboarding_qr_and_create_bot(client):
    qr = client.post("/api/onboarding/qr", json={"platform": "qq"}).json()
    assert qr["status"] == "pending"
    assert qr["qr_svg"].startswith("<svg")

    scanned = client.post(f"/api/onboarding/qr/{qr['id']}/scan").json()
    assert scanned["status"] == "scanned"
    assert scanned["profile"]["platform"] == "qq"

    bot = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": "测试助手",
            "title": "测试定位",
            "persona": "你是一个测试助手。",
            "tags": ["测试"],
            "antirevoke_enabled": True,
        },
    )
    assert bot.status_code == 201
    body = bot.json()
    assert body["name"] == "测试助手"
    assert body["persona"] == "你是一个测试助手。"
    assert body["persona_revision"] == 1
    assert len(body["capabilities"]) >= 6

    listed = client.get("/api/fleet/bots").json()
    assert listed["total"] == 4


def test_work_switch_and_persona(client):
    bots = client.get("/api/fleet/bots").json()["items"]
    bot = bots[0]
    paused = client.post(f"/api/bots/{bot['id']}/work", json={"enabled": False}).json()
    assert paused["work_state"] == "paused"

    persona = client.post(
        f"/api/bots/{bot['id']}/persona",
        json={"text": "新的定位：只回答售后问题", "base_revision": 1},
    )
    assert persona.status_code == 200
    assert persona.json()["revision"] == 2

    conflict = client.post(
        f"/api/bots/{bot['id']}/persona",
        json={"text": "过期写入", "base_revision": 1},
    )
    assert conflict.status_code == 409


def test_antirevoke_page_empty(client):
    body = client.get("/api/antirevoke").json()
    assert body["items"] == []
    assert body["stats"]["total"] == 0


def test_metrics_shape(client):
    body = client.get("/api/observe/metrics?window_min=5&bucket_min=1").json()
    assert body["window_min"] == 5
    assert len(body["points"]) >= 5


def test_ws_stream_ready_frame(client):
    with client.websocket_connect("/ws/events?since_id=0") as ws:
        types = []
        for _ in range(20):
            frame = ws.receive_json()
            types.append(frame["type"])
            if frame["type"] == "ready":
                break
        assert "ready" in types


def test_intent_parser():
    assert parse_intent("@小水 推广今日新闻：AI 客服满意度超过人工")[0] == "news.publish"
    assert parse_intent("@小王 关闭工作")[0] == "bot.disable"
    assert parse_intent("@小水 开启工作")[0] == "bot.enable"
    assert parse_intent("@小水 人设：只回答售后问题")[0] == "persona.update"
    assert parse_intent("@小王 关闭防撤回")[0] == "antirevoke.toggle"
    assert parse_intent("大家好")[0] == "message.send"
    assert parse_intent("关闭防撤回")[1]["enabled"] is False


@pytest.mark.asyncio
async def test_command_flow_end_to_end(tmp_path):
    settings = Settings.load(data_dir=tmp_path, db_path=tmp_path / "c.db", mock=False)
    db = Database(settings.db_path, settings.schema_dir)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    try:
        bus = EventBus()
        ingest = Ingest(writer, bus)
        memory = MemoryService(db, writer)
        bots = BotService(db, writer, ingest, memory)
        await bots.create(platform="qq", name="小水", title="QQ 平台助手", persona="你是小水")
        await bots.create(platform="wechat", name="小王", title="微信运营", persona="你是小王")

        class FakeAdapter:
            async def invoke(self, action, bot, args, *, command_id=None):
                return {"ok": True, "action": action}

        commands = CommandService(db, writer, ingest, bots)
        commands.set_adapter(FakeAdapter())

        command = await commands.create(text="@小水 推广今日新闻：测试标题")
        assert command["intent"] == "news.publish"
        assert len(command["targets"]) == 1
        final = await commands.wait(command["id"], timeout=10)
        assert final["state"] == "done"
        assert final["targets"][0]["state"] == "acked"

        # paused bots are skipped, not failed
        await bots.set_work(final["targets"][0]["bot_id"], False)
        paused_cmd = await commands.create(text="@小水 推广今日新闻")
        paused_final = await commands.wait(paused_cmd["id"], timeout=10)
        assert paused_final["targets"][0]["state"] == "skipped"
        assert paused_final["targets"][0]["error"] == "work_paused"
    finally:
        await writer.stop()


@pytest.mark.asyncio
async def test_recall_archives_original_message(tmp_path):
    settings = Settings.load(data_dir=tmp_path, db_path=tmp_path / "r.db", mock=False)
    db = Database(settings.db_path, settings.schema_dir)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    try:
        bus = EventBus()
        ingest = Ingest(writer, bus)
        memory = MemoryService(db, writer)
        bots = BotService(db, writer, ingest, memory)
        bot = await bots.create(platform="wechat", name="小水", persona="你是小水")
        antirevoke = AntirevokeService(db, writer, ingest)
        ingest.on_recall = antirevoke.handle_recall

        now = int(time.time() * 1000)
        await ingest.emit([{
            "ts": now, "bot_id": bot["id"], "platform": "wechat", "kind": "message.received",
            "session_id": "wx:1", "trace_id": "t1", "level": "info",
            "payload": {"text": "这是一条会被撤回的消息", "platform_msg_id": "m_1",
                        "user": {"id": "u1", "name": "张三"}, "chat": {"type": "group"}},
        }])
        await ingest.emit([{
            "ts": now + 100, "bot_id": bot["id"], "platform": "wechat", "kind": "message.recalled",
            "session_id": "wx:1", "trace_id": "t1", "level": "warn",
            "payload": {"platform_msg_id": "m_1", "user": {"id": "u1", "name": "张三"}},
        }])

        archive = await antirevoke.list()
        assert len(archive) == 1
        assert archive[0]["content"] == "这是一条会被撤回的消息"
        assert archive[0]["status"] == "archived"
        assert archive[0]["sender"] == "张三"

        # turning anti-revoke off still records the recall, but as ignored
        await bots.set_antirevoke(bot["id"], False)
        await ingest.emit([{
            "ts": now + 200, "bot_id": bot["id"], "platform": "wechat", "kind": "message.received",
            "session_id": "wx:1", "trace_id": "t2", "level": "info",
            "payload": {"text": "第二条", "platform_msg_id": "m_2", "user": {"id": "u1", "name": "张三"}},
        }])
        await ingest.emit([{
            "ts": now + 300, "bot_id": bot["id"], "platform": "wechat", "kind": "message.recalled",
            "session_id": "wx:1", "trace_id": "t2", "level": "warn",
            "payload": {"platform_msg_id": "m_2", "user": {"id": "u1", "name": "张三"}},
        }])
        archive = await antirevoke.list()
        assert len(archive) == 2
        assert sorted(a["status"] for a in archive) == ["archived", "ignored"]
    finally:
        await writer.stop()


@pytest.mark.asyncio
async def test_concurrent_writes_serialize(tmp_path):
    settings = Settings.load(data_dir=tmp_path, db_path=tmp_path / "w.db", mock=False)
    db = Database(settings.db_path, settings.schema_dir)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    try:
        async def one(i: int) -> None:
            await writer.sql(
                "INSERT INTO audit_log (ts, actor, action, detail) VALUES (?, 'test', 'ping', '{}')",
                [i],
            )

        await asyncio.gather(*(one(i) for i in range(200)))
        rows = await db.query("SELECT COUNT(*) AS n FROM audit_log")
        assert rows[0]["n"] == 200
    finally:
        await writer.stop()
