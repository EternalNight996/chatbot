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


def test_proactive_feature_syncs_group_channels(tmp_path, monkeypatch):
    """allowed_features 与 group_channels.proactive_enabled 必须同源。

    只改 features 时也要写 channel 行；否则页面显示 proactive=1、
    实际 policy 仍是 false，群里永远不会主动接话。
    """
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"], features=["reply"])

        def channel_flag() -> int:
            conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
            try:
                return int(
                    conn.execute(
                        "SELECT proactive_enabled FROM group_channels"
                        " WHERE group_id = ? AND bot_id = ?",
                        ("111111", bot["id"]),
                    ).fetchone()[0]
                )
            finally:
                conn.close()

        approve(client, "111111", bot["id"])
        assert channel_flag() == 0

        updated = client.put(
            "/api/groups/111111/" + bot["id"],
            headers=ACTOR,
            json={"allowed_features": ["reply", "proactive"]},
        )
        assert updated.status_code == 200, updated.text
        assert channel_flag() == 1
        policy = client.portal.call(
            app.state.ctx.group_auth.policy, bot["id"], "111111"
        )
        assert policy is not None
        assert policy["proactive_enabled"] is True

        updated = client.put(
            "/api/groups/111111/" + bot["id"],
            headers=ACTOR,
            json={"allowed_features": ["reply"]},
        )
        assert updated.status_code == 200, updated.text
        assert channel_flag() == 0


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


def test_group_create_persists_caps(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        created = create_auth(client, "111111", bot["id"], hourly_cap=2, daily_cap=10)
        assert created["hourly_cap"] == 2
        assert created["daily_cap"] == 10
        create_auth(client, "222222", bot["id"])
        items = {
            item["group_id"]: item for item in client.get("/api/groups").json()["items"]
        }
        assert items["111111"]["hourly_cap"] == 2
        assert items["111111"]["daily_cap"] == 10
        assert items["222222"]["hourly_cap"] == 5
        assert items["222222"]["daily_cap"] == 30


def test_group_update_persists_caps(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            conn.execute(
                "INSERT INTO group_channels"
                " (group_id,bot_id,name,enabled,shift,proactive_enabled,hourly_cap,"
                "  daily_cap,recruit_enabled,persona_override,note,created_at,updated_at)"
                " VALUES ('111111',?,'群',1,'',0,5,30,1,'群人设','keep',1,1)",
                (bot["id"],),
            )
            conn.commit()
        finally:
            conn.close()
        create_auth(client, "111111", bot["id"], hourly_cap=2, daily_cap=10)
        updated = client.put(
            "/api/groups/111111/" + bot["id"],
            headers=ACTOR,
            json={"hourly_cap": 7, "daily_cap": 40},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["hourly_cap"] == 7
        assert updated.json()["daily_cap"] == 40
        item = next(
            row for row in client.get("/api/groups").json()["items"]
            if row["group_id"] == "111111"
        )
        assert item["hourly_cap"] == 7
        assert item["daily_cap"] == 40
        assert item["owner_id"] == "owner-1"
        assert item["status"] == "pending"
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            channel = conn.execute(
                "SELECT proactive_enabled,recruit_enabled,persona_override,hourly_cap,daily_cap"
                " FROM group_channels WHERE group_id='111111' AND bot_id=?",
                (bot["id"],),
            ).fetchone()
            auth = conn.execute(
                "SELECT owner_id,status,allowed_features FROM group_auth"
                " WHERE group_id='111111' AND bot_id=?",
                (bot["id"],),
            ).fetchone()
        finally:
            conn.close()
        assert channel == (0, 1, "群人设", 7, 40)
        assert auth[0] == "owner-1"
        assert auth[1] == "pending"
        assert json.loads(auth[2]) == ["reply"]


def test_group_event_detail_from_to(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        new_bot = make_bot(client, "新班次")
        create_auth(client, "111111", bot["id"])
        submitted = client.post(
            f"/api/groups/111111/{bot['id']}/submit", headers=ACTOR, json={}
        )
        assert submitted.status_code == 200, submitted.text
        approve(client, "111111", bot["id"])
        revoked = client.post(
            f"/api/groups/111111/{bot['id']}/revoke",
            headers=ACTOR,
            json={"reason": "换班"},
        )
        assert revoked.status_code == 200, revoked.text
        rebound = client.post(
            f"/api/groups/111111/{bot['id']}/rebind",
            headers=ACTOR,
            json={"new_bot_id": new_bot["id"], "reason": "换班"},
        )
        assert rebound.status_code == 200, rebound.text
        events = {
            item["action"]: item["detail"]
            for item in client.get(
                f"/api/groups/111111/{bot['id']}/events"
            ).json()["items"]
        }
        assert events["create"]["to"] == "pending"
        assert events["submit"] == {**events["submit"], "from": "pending", "to": "pending"}
        assert events["approve"] == {**events["approve"], "from": "pending", "to": "active"}
        assert events["revoke"] == {**events["revoke"], "from": "active", "to": "revoked"}
        assert events["rebind"]["from"] == "revoked"
        assert events["rebind"]["to"] == "revoked"
        assert events["rebind"]["from_bot"] == bot["id"]
        assert events["rebind"]["to_bot"] == new_bot["id"]
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM group_auth WHERE group_id='111111'"
            ).fetchone()[0]
        finally:
            conn.close()
        assert count == 2


def test_group_caps_enforced_in_reply_path(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"], hourly_cap=2, daily_cap=10)
        approve(client, "111111", bot["id"])
        policy = client.portal.call(app.state.ctx.group_auth.policy, bot["id"], "111111")
        assert policy["hourly_cap"] == 2
        assert policy["daily_cap"] == 10
        client.portal.call(
            lambda: app.state.ctx.groups.quota_record(
                "111111", bot["id"], kind="proactive"
            )
        )
        client.portal.call(
            lambda: app.state.ctx.groups.quota_record(
                "111111", bot["id"], kind="proactive"
            )
        )
        allowed = client.portal.call(
            lambda: app.state.ctx.groups.quota_allow(
                "111111",
                bot["id"],
                hourly_cap=policy["hourly_cap"],
                daily_cap=policy["daily_cap"],
            )
        )
        assert allowed is False
        create_auth(client, "222222", bot["id"])
        approve(client, "222222", bot["id"])
        fallback = client.portal.call(
            app.state.ctx.group_auth.policy, bot["id"], "222222"
        )
        assert fallback["hourly_cap"] == 5
        assert fallback["daily_cap"] == 30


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
