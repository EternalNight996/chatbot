from __future__ import annotations

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from ccp.adapters.onebot import OneBotAdapter
from ccp.api.app import create_app
from ccp.config import Settings


@pytest.fixture()
def app_client(tmp_path):
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "onebot.db",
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


def message_event(message_id: int = 9001) -> dict:
    return {
        "post_type": "message",
        "message_type": "group",
        "message_id": message_id,
        "group_id": 111,
        "user_id": 555,
        "self_id": 10001,
        "time": 1700000000,
        "sender": {"nickname": "张三"},
        "message": [{"type": "text", "data": {"text": "这个能退吗"}}],
    }


def test_onebot_requires_token(app_client):
    client, _ = app_client
    response = client.post("/api/onebot/event", json=message_event())
    assert response.status_code == 401


def test_event_alias_uses_same_handler_and_token(app_client):
    """/api/event 与 /api/onebot/event 是同一个 handler，token 规则一致。"""
    client, _app = app_client
    make_bot(client)

    for path in ("/api/event", "/api/onebot/event"):
        unauthorized = client.post(path, json=message_event(message_id=9301))
        assert unauthorized.status_code == 401, (path, unauthorized.text)

    alias = client.post(
        "/api/event",
        json=message_event(message_id=9302),
        headers={"x-onebot-token": "secret"},
    )
    canonical = client.post(
        "/api/onebot/event",
        json=message_event(message_id=9303),
        headers={"x-onebot-token": "secret"},
    )
    assert alias.status_code == 200, alias.text
    assert canonical.status_code == 200, canonical.text
    assert alias.json() == {"ok": True, "event": "message.received"}
    assert canonical.json() == {"ok": True, "event": "message.received"}


def test_global_url_still_falls_back_when_bot_has_no_endpoint(app_client):
    """全局 URL 有值时，未配 onebot_url 的 bot 仍按旧行为回落到全局端点。"""
    client, app = app_client
    bot = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": "回落小水",
            "transport": "onebot",
            "config": {"self_id": "10009", "groups": [111]},
        },
    )
    assert bot.status_code == 201, bot.text
    bot_id = bot.json()["id"]

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": 2}})

    app.state.ctx.onebot._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    sent = client.post(
        "/api/chat/send",
        json={
            "bot_id": bot_id,
            "session_id": "qq:group:111",
            "text": "fallback-global",
        },
    )
    assert sent.status_code == 200, sent.text
    assert len(calls) == 1
    assert calls[0].url.host == "onebot.local"
    assert calls[0].url.path == "/send_group_msg"


def test_onebot_inbound_and_recall(app_client):
    client, _ = app_client
    bot = make_bot(client)

    response = client.post(
        "/api/onebot/event",
        json=message_event(),
        headers={"x-onebot-token": "secret"},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "event": "message.received"}

    events = client.get("/api/observe/events?kind=message").json()["items"]
    received = [e for e in events if e["payload"].get("platform_msg_id") == "9001"]
    assert received and received[0]["bot_id"] == bot["id"]

    recall = {
        "post_type": "notice",
        "notice_type": "group_recall",
        "group_id": 111,
        "user_id": 555,
        "message_id": 9001,
        "self_id": 10001,
    }
    response = client.post(
        "/api/onebot/event", json=recall, headers={"x-onebot-token": "secret"}
    )
    assert response.status_code == 200

    archive = client.get("/api/antirevoke").json()
    # OneBot webhook 只负责入队，落库/归档由后台 worker 完成；轮询等待。
    deadline = time.time() + 5
    while not archive.get("items") and time.time() < deadline:
        time.sleep(0.05)
        archive = client.get("/api/antirevoke").json()
    assert archive["stats"]["total"] == 1
    assert archive["items"][0]["content"] == "这个能退吗"
    assert archive["items"][0]["status"] == "archived"


def test_onebot_paused_bot_ignores_inbound(app_client):
    client, _ = app_client
    bot = make_bot(client)
    client.post(f"/api/bots/{bot['id']}/work", json={"enabled": False})
    response = client.post(
        "/api/onebot/event",
        json=message_event(message_id=9002),
        headers={"x-onebot-token": "secret"},
    )
    assert response.json().get("skipped") == "paused"


def test_onebot_dispatch_sends_to_configured_groups(app_client):
    client, app = app_client
    make_bot(client)
    calls: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": 1}})

    app.state.ctx.onebot._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    created = client.post("/api/commands", json={"text": "@QQ小水 推广今日新闻：测试标题"})
    assert created.status_code == 200
    command_id = created.json()["id"]

    deadline = time.time() + 10
    command = created.json()
    while time.time() < deadline:
        command = client.get(f"/api/commands/{command_id}").json()
        if command["state"] in {"done", "partial", "failed", "skipped"}:
            break
        time.sleep(0.2)

    assert command["state"] == "done", command
    assert any(path.endswith("/send_group_msg") for path, _ in calls)
    assert {payload["group_id"] for _, payload in calls} == {111, 222}


def _plain_payload(text: str) -> dict:
    return {
        "post_type": "message",
        "message_type": "group",
        "message_id": 9100,
        "group_id": 111,
        "user_id": 555,
        "self_id": 10001,
        "time": 1700000000,
        "sender": {"nickname": "张三"},
        "message": [{"type": "text", "data": {"text": text}}],
    }


def test_plain_text_at_alias_sets_at_me_and_mentions():
    bot = {
        "id": "bot-1",
        "name": "FakeOneBot",
        "config": {"self_id": "10001", "at_names": ["小梦"]},
    }
    event = OneBotAdapter._received_event(
        bot,
        _plain_payload(
            "https://github.com/EternalNight996/autokill-purge/releases/tag/v1.2.0"
            " @小梦"
        ),
    )
    body = event["payload"]
    assert body["at_me"] is True
    assert "10001" in body["mentions"]
    assert body["text"].startswith("https://github.com/EternalNight996/autokill-purge")


def test_plain_text_at_bot_name_sets_at_me_without_alias_config():
    bot = {"id": "bot-1", "name": "小梦", "config": {"self_id": "10001"}}
    event = OneBotAdapter._received_event(bot, _plain_payload("＠小梦，看下这个"))
    assert event["payload"]["at_me"] is True
    assert "10001" in event["payload"]["mentions"]


def test_plain_text_at_other_user_does_not_trigger():
    bot = {"id": "bot-1", "name": "小梦", "config": {"self_id": "10001"}}
    event = OneBotAdapter._received_event(bot, _plain_payload("@阿灯 在吗"))
    assert event["payload"]["at_me"] is False
    assert event["payload"]["mentions"] == []


def test_onebot_route_persists_plain_text_at_me(app_client):
    client, app = app_client
    bot = make_bot(client)
    event = message_event(message_id=9110)
    event["message"] = [{"type": "text", "data": {"text": "@QQ小水 这个能退吗"}}]
    response = client.post(
        "/api/onebot/event", json=event, headers={"x-onebot-token": "secret"}
    )
    assert response.status_code == 200
    db = app.state.ctx.db
    deadline = time.time() + 5
    payload = None
    while time.time() < deadline:
        conn = db.connect_read()
        try:
            rows = conn.execute(
                "SELECT payload FROM events WHERE bot_id = ? AND kind = 'message.received'",
                [bot["id"]],
            ).fetchall()
        finally:
            conn.close()
        for row in rows:
            item = json.loads(row["payload"])
            if item.get("platform_msg_id") == "9110":
                payload = item
                break
        if payload is not None:
            break
        time.sleep(0.1)
    assert payload is not None
    assert payload["at_me"] is True
    assert "10001" in payload["mentions"]
