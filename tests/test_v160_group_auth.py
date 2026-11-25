"""v1.6.0 A-01 群授权：8 条验收用例。"""
from __future__ import annotations

import json
import sqlite3

from v160_helpers import ACTOR, approve, create_auth, make_bot, set_rules, v160_client


def test_unauthorized_group_silent(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        assert client.get("/api/groups", params={"owner_id": "owner-1"}).json()["total"] == 0
        assert client.portal.call(app.state.ctx.group_auth.reply_allowed, "111111", bot["id"]) is False


def test_active_group_feature_gate(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"], features=["reply"])
        approve(client, "111111", bot["id"])
        assert client.portal.call(app.state.ctx.group_auth.reply_allowed, "111111", bot["id"]) is True
        updated = client.put(
            "/api/groups/111111/" + bot["id"],
            headers=ACTOR,
            json={"allowed_features": []},
        )
        assert updated.status_code == 200, updated.text
        assert client.portal.call(app.state.ctx.group_auth.reply_allowed, "111111", bot["id"]) is False


def test_expired_group_silent(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"])
        approve(client, "111111", bot["id"])
        expired = client.put(
            "/api/groups/111111/" + bot["id"],
            headers=ACTOR,
            json={"expires_at": 1},
        )
        assert expired.status_code == 200, expired.text
        items = client.get(
            "/api/groups",
            params={"owner_id": "owner-1", "status": "expired"},
        ).json()["items"]
        assert len(items) == 1
        assert items[0]["status"] == "expired"
        assert client.portal.call(app.state.ctx.group_auth.reply_allowed, "111111", bot["id"]) is False


def test_duplicate_group_bot_409(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"])
        duplicate = client.post(
            "/api/groups",
            json={"group_id": "111111", "bot_id": bot["id"], "owner_id": "owner-1"},
        )
        assert duplicate.status_code == 409, duplicate.text
        body = duplicate.json()
        assert body["code"] == "group_bot_exists"
        assert body["existing_id"]


def test_edit_bot_is_immutable(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        other = make_bot(client, "另一个机器人")
        create_auth(client, "111111", bot["id"])
        changed = client.put(
            "/api/groups/111111/" + bot["id"],
            headers=ACTOR,
            json={"bot_id": other["id"], "owner_id": "owner-2"},
        )
        assert changed.status_code == 400, changed.text
        assert changed.json()["code"] == "bot_id_immutable"
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            count = conn.execute("SELECT COUNT(*) FROM group_auth").fetchone()[0]
            owner = conn.execute("SELECT owner_id FROM group_auth").fetchone()[0]
        finally:
            conn.close()
        assert count == 1
        assert owner == "owner-1"


def test_revoke_stops_reply(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"])
        approve(client, "111111", bot["id"])
        revoked = client.post(
            "/api/groups/111111/" + bot["id"] + "/revoke",
            headers=ACTOR,
            json={"reason": "群主投诉"},
        )
        assert revoked.status_code == 200, revoked.text
        assert client.portal.call(app.state.ctx.group_auth.reply_allowed, "111111", bot["id"]) is False
        events = client.get("/api/groups/111111/" + bot["id"] + "/events").json()["items"]
        assert any(item["action"] == "revoke" and item["reason"] == "群主投诉" for item in events)


def test_approval_actor_from_session(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"])
        set_rules(client, "111111", bot["id"])
        response = client.post(
            "/api/groups/111111/" + bot["id"] + "/approve",
            headers={"X-CCP-Actor": "alice"},
            json={"approved_by": "mallory", "reason": "资料齐全"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["approved_by"] == "alice"
        assert body["approved_at"] is not None


def test_group_auth_list_limits_and_owner_filter(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"], owner="owner-1")
        create_auth(client, "222222", bot["id"], owner="owner-2")
        create_auth(client, "333333", bot["id"], owner="owner-2")
        items = client.get("/api/groups").json()["items"]
        assert len(items) == 3
        for item in items:
            assert item["hourly_cap"] == 5
            assert item["daily_cap"] == 30
        filtered = client.get("/api/groups", params={"owner_id": "owner-1"}).json()["items"]
        assert len(filtered) == 1
        assert filtered[0]["group_id"] == "111111"


def test_group_auth_fields_readback(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        create_auth(
            client,
            "111111",
            bot["id"],
            features=["reply", "knowledge"],
            expires_at=4102444800000,
        )
        items = client.get("/api/groups").json()["items"]
        assert len(items) == 1
        item = items[0]
        for key in (
            "group_id", "bot_id", "owner_id", "status", "allowed_features",
            "expires_at", "approved_by", "approved_at",
        ):
            assert key in item
        assert item["group_id"] == "111111"
        assert item["bot_id"] == bot["id"]
        assert item["owner_id"] == "owner-1"
        assert item["status"] == "pending"
        assert item["allowed_features"] == ["reply", "knowledge"]
        assert isinstance(item["expires_at"], int)
        assert item["approved_by"] is None
        assert item["approved_at"] is None
