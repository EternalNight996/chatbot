from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.config import Settings

TOKEN = "".join(("placeholder", "-telegram", "-token"))
SCHEMA = Path(__file__).resolve().parents[2] / "schema"


@contextmanager
def channel_client(tmp_path, monkeypatch):
    monkeypatch.setattr("ccp.api.channel_routes._require_loopback", lambda request: None)
    monkeypatch.setattr("ccp.api.routes._require_loopback", lambda request: None)
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "channels.db",
        mock=False,
        onebot_url="",
        ai_enabled=False,
        memory_enabled=False,
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, app


def configure(client: TestClient, platform: str, config: dict) -> dict:
    response = client.put(f"/api/channels/{platform}/config", json={"config": config})
    assert response.status_code == 200, response.text
    return response.json()


def test_matrix_endpoint_has_14_platforms(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        body = client.get("/api/channels/matrix").json()
    assert body["count"] == 14
    assert len(body["items"]) == 14
    keys = {item["platform"] for item in body["items"]}
    assert {"telegram", "discord", "feishu", "wecom", "wechat_mp", "douyin", "kuaishou", "xiaohongshu"} <= keys
    fields = {"official_api", "requires_approval", "can_send_text", "can_send_image", "can_receive", "notes"}
    assert all(fields <= set(item) for item in body["items"])
    assert body["implemented"] == sorted(
        ["telegram", "discord", "feishu", "wecom", "wecom_aibot", "wecom_bot", "wechat_mp", "douyin", "kuaishou", "xiaohongshu"]
    )


def test_first_config_creates_channel_bot_and_redacts_secret(tmp_path, monkeypatch, mock_server):
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        status = configure(
            client,
            "telegram",
            {"bot_token": TOKEN, "api_base": mock_server.base_url, "mode": "webhook", "bot_username": "ccp_bot"},
        )
        assert status["configured"] is True
        assert status["credentials"]["bot_token"]["configured"] is True
        assert status["credentials"]["bot_token"]["last4"] == TOKEN[-4:]

        listed = client.get("/api/channels").json()
        assert len(listed["items"]) == 1
        assert listed["items"][0]["platform"] == "telegram"

        raw = sqlite3.connect(Path(tmp_path) / "channels.db")
        try:
            config_text = raw.execute("SELECT config FROM bots WHERE platform='telegram'").fetchone()[0]
        finally:
            raw.close()
        assert "enc:v1:" in config_text
        assert TOKEN not in config_text

        bots = client.get("/api/fleet/bots").json()["items"]
        bot = next(item for item in bots if item["platform"] == "telegram")
        assert "credentials" not in bot["config"]
        assert bot["config"].get("has_secret") is True
        assert TOKEN not in client.get("/api/fleet/bots").text


def test_connect_test_success_returns_latency_and_account(tmp_path, monkeypatch, mock_server):
    mock_server.on(
        "GET",
        f"/bot{TOKEN}/getMe",
        json={"ok": True, "result": {"id": 7, "username": "ccp_bot", "is_bot": True}},
    )
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        configure(
            client,
            "telegram",
            {"bot_token": TOKEN, "api_base": mock_server.base_url, "mode": "webhook"},
        )
        response = client.post("/api/channels/telegram/test")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True
        assert isinstance(body["latency_ms"], int)
        assert body["detail"]["account"]["username"] == "ccp_bot"
        assert TOKEN not in response.text


def test_connect_test_failure_returns_stable_code_without_token(tmp_path, monkeypatch, mock_server):
    mock_server.on("GET", f"/bot{TOKEN}/getMe", status=401, json={"ok": False})
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        configure(
            client,
            "telegram",
            {"bot_token": TOKEN, "api_base": mock_server.base_url, "mode": "webhook"},
        )
        response = client.post("/api/channels/telegram/test")
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is False
        assert body["error_code"] == "unauthorized"
        assert TOKEN not in response.text


def test_connect_test_unconfigured_platform(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        body = client.post("/api/channels/feishu/test").json()
    assert body["ok"] is False
    assert body["error_code"] == "not_configured"
    assert "app_secret" in body["detail"]["missing"]


def test_half_adapter_test_reports_requires_approval(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        configure(client, "douyin", {"access_token": "placeholder-dy-token"})
        body = client.post("/api/channels/douyin/test").json()
    assert body["ok"] is False
    assert body["error_code"] == "requires_approval"
    assert body["detail"]["live"] is False


def test_wechat_personal_is_not_supported(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        response = client.put("/api/channels/wechat_personal/config", json={"config": {}})
    assert response.status_code == 400
    assert response.json()["error_code"] == "not_supported"
    assert response.json()["detail"]["reason"] == "wechat_personal_no_official_api"


def test_telegram_webhook_signature_failure_and_success(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        configure(
            client,
            "telegram",
            {"bot_token": TOKEN, "api_base": "http://127.0.0.1:1", "mode": "webhook", "webhook_secret": "s3cret"},
        )
        update = {
            "update_id": 101,
            "message": {"message_id": 102, "text": "在吗", "chat": {"id": 5, "type": "private"}, "from": {"id": 9}},
        }
        bad = client.post("/api/channels/telegram/webhook", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "bad"})
        assert bad.status_code == 401
        assert bad.json()["error_code"] == "signature_invalid"

        good = client.post(
            "/api/channels/telegram/webhook",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": "s3" + "cret"},
        )
        assert good.status_code == 200, good.text
        assert good.json()["accepted"] == 1
        duplicate = client.post(
            "/api/channels/telegram/webhook",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": "s3" + "cret"},
        )
        assert duplicate.json()["accepted"] == 0


def test_wechat_mp_url_verification(tmp_path, monkeypatch):
    token = "".join(("mp", "-token"))
    timestamp, nonce, echo = "1700000000", "n1", "echo-123"
    signature = hashlib.sha1(
        "".join(sorted([token, timestamp, nonce])).encode()
    ).hexdigest()
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        configure(
            client,
            "wechat_mp",
            {"app_id": "wx123", "app_secret": "placeholder-mp-secret", "token": token, "api_base": "http://127.0.0.1:1"},
        )
        response = client.get(
            "/api/channels/wechat_mp/callback",
            params={"signature": signature, "timestamp": timestamp, "nonce": nonce, "echostr": echo},
        )
        assert response.status_code == 200
        assert response.text == echo


def test_patch_bot_preserves_encrypted_credentials(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        configure(client, "telegram", {"bot_token": TOKEN, "api_base": "http://127.0.0.1:1", "mode": "webhook"})
        bot_id = client.get("/api/channels/telegram").json()["bot_id"]
        patched = client.patch(f"/api/bots/{bot_id}", json={"config": {"nickname": "值班号"}})
        assert patched.status_code == 200, patched.text
        assert patched.json()["config"]["nickname"] == "值班号"
        status = client.get("/api/channels/telegram").json()
        assert status["configured"] is True
        assert status["credentials"]["bot_token"]["configured"] is True


def test_status_and_responses_never_leak_token(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, _app):
        configure(client, "telegram", {"bot_token": TOKEN, "api_base": "http://127.0.0.1:1", "mode": "webhook"})
        for path in ("/api/channels", "/api/channels/telegram", "/api/channels/matrix"):
            response = client.get(path)
            assert response.status_code == 200
            assert TOKEN not in response.text


class _LiveAdapter:
    platform = "feishu"
    capability = None

    def __init__(self) -> None:
        self._started = True
        self.stopped = 0
        self.app_id = "cli_live_adapter"

    async def start(self) -> None:
        self._started = True

    async def stop(self) -> None:
        self.stopped += 1
        self._started = False

    async def health(self) -> dict:
        return {
            "ok": True,
            "platform": "feishu",
            "impl": "sdk",
            "account": {
                "app_id": self.app_id,
                "name": "海格SOP助手",
                "open_id": "ou_live_adapter",
            },
        }


def test_channel_test_reuses_running_adapter_and_does_not_stop_it(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, app):
        registry = app.state.ctx.channels
        assert registry is not None
        built: list[str] = []
        original = registry.build_adapter

        def build(bot):
            built.append(str(bot["id"]))
            return _LiveAdapter()

        monkeypatch.setattr(registry, "build_adapter", build)
        status = configure(
            client,
            "feishu",
            {"app_id": "cli_live_adapter", "app_secret": "placeholder-sdk-secret"},
        )
        bot_id = status["bot_id"]
        fake = registry._adapters[bot_id]
        fake.app_id = "cli_live_adapter"
        before = len(registry._adapters)
        built_before = list(built)

        response = client.post("/api/channels/feishu/test", json={"bot_id": bot_id})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True
        assert body["detail"]["account"]["name"] == "海格SOP助手"
        assert body["detail"]["account"]["open_id"].startswith("ou_")
        assert body["detail"]["account"]["app_id"] == "cli_live_adapter"
        assert len(registry._adapters) == before
        assert built == built_before, "test() must not build/search for a second adapter"
        assert fake.stopped == 0, "test() must not stop the live adapter"
        # Restore the temporary fake's method for app shutdown.
        monkeypatch.setattr(registry, "build_adapter", original)


def test_channel_test_without_running_adapter_returns_channel_not_started(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, app):
        registry = app.state.ctx.channels
        status = configure(
            client,
            "feishu",
            {"app_id": "cli_not_started", "app_secret": "placeholder-sdk-secret"},
        )
        bot_id = status["bot_id"]
        registry._adapters.pop(bot_id, None)
        built: list[str] = []

        def build(bot):
            built.append(str(bot["id"]))
            return _LiveAdapter()

        monkeypatch.setattr(registry, "build_adapter", build)
        response = client.post("/api/channels/feishu/test", json={"bot_id": bot_id})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is False
        assert body["error_code"] == "channel_not_started"
        assert built == []


def test_registry_persists_chat_entered_event(tmp_path, monkeypatch):
    with channel_client(tmp_path, monkeypatch) as (client, app):
        registry = app.state.ctx.channels

        def build(bot):
            return _LiveAdapter()

        monkeypatch.setattr(registry, "build_adapter", build)
        status = configure(
            client,
            "feishu",
            {"app_id": "cli_event", "app_secret": "placeholder-sdk-secret"},
        )
        bot_id = status["bot_id"]
        fake = registry._adapters[bot_id]
        assert fake.on_event is not None
        event = {
            "ts": 1,
            "bot_id": bot_id,
            "platform": "feishu",
            "kind": "chat.entered",
            "session_id": "feishu:chat:oc_p2p",
            "trace_id": "tr_test",
            "level": "info",
            "payload": {"open_id": "ou_operator", "open_chat_id": "oc_p2p"},
        }
        client.portal.call(fake.on_event, event)
        conn = sqlite3.connect(tmp_path / "channels.db")
        try:
            row = conn.execute(
                "SELECT kind,payload FROM events WHERE kind='chat.entered' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        assert row is not None
        assert row[0] == "chat.entered"
        assert json.loads(row[1])["open_id"] == "ou_operator"
