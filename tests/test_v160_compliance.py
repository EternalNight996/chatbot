"""v1.6.0 A-08 合规基础：4 条验收用例。"""
from __future__ import annotations

import json
import sqlite3

from v160_helpers import ACTOR, approve, create_auth, make_bot, v160_client


def test_group_rules_required_before_active(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"])
        response = client.post(
            "/api/groups/111111/" + bot["id"] + "/approve",
            headers=ACTOR,
            json={"reason": "直接通过"},
        )
        assert response.status_code == 400, response.text
        assert response.json()["code"] == "group_rules_required"
        item = client.get(
            "/api/groups", params={"owner_id": "owner-1"}
        ).json()["items"][0]
        assert item["status"] == "pending"


def test_no_auto_dm(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        result = client.portal.call(
            app.state.ctx.compliance.record_group_join, "111111", bot["id"]
        )
        assert result["dm_sent"] == 0
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            sent = conn.execute(
                "SELECT COUNT(*) FROM events WHERE kind='message.send'"
            ).fetchone()[0]
            audit = conn.execute(
                "SELECT detail FROM audit_log WHERE action='group.join'"
            ).fetchone()
        finally:
            conn.close()
        assert sent == 0
        assert audit is not None
        assert json.loads(audit[0])["dm_sent"] == 0


def test_rate_limit_2_per_hour(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        service = app.state.ctx.compliance
        assert client.portal.call(lambda: service.rate_allow("111111", "bot-a", cap=2)) is True
        client.portal.call(service.rate_record, "111111", "bot-a")
        assert client.portal.call(lambda: service.rate_allow("111111", "bot-a", cap=2)) is True
        client.portal.call(service.rate_record, "111111", "bot-a")
        assert client.portal.call(lambda: service.rate_allow("111111", "bot-a", cap=2)) is False
        assert client.portal.call(lambda: service.rate_allow("111111", "bot-b", cap=2)) is True


def test_official_entry_roundtrip_and_audit(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        default = client.get("/api/compliance/official-entry").json()
        assert default["author_name"] == "梦神"
        saved = client.put(
            "/api/compliance/official-entry",
            headers=ACTOR,
            json={
                "invite_url": "https://example.com/group",
                "profile_text": "官方入口，只展示不私聊",
            },
        )
        assert saved.status_code == 200, saved.text
        data = client.get("/api/compliance/official-entry").json()
        assert data["author_name"] == "梦神"
        assert data["invite_url"] == "https://example.com/group"
        assert data["profile_text"] == "官方入口，只展示不私聊"
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            row = conn.execute(
                "SELECT actor, detail FROM audit_log WHERE action='official_entry.update'"
            ).fetchone()
        finally:
            conn.close()
        assert row is not None
        assert row[0] == "alice"


def test_revoke_and_complaint_audited(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        create_auth(client, "111111", bot["id"])
        approve(client, "111111", bot["id"])
        revoked = client.post(
            "/api/groups/111111/" + bot["id"] + "/revoke",
            headers=ACTOR,
            json={"reason": "群规不符"},
        )
        assert revoked.status_code == 200, revoked.text
        complaint = client.post(
            "/api/complaints",
            headers=ACTOR,
            json={"group_id": "111111", "bot_id": bot["id"], "reason": "回复越界"},
        )
        assert complaint.status_code == 200, complaint.text
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            rows = conn.execute(
                "SELECT action, actor, detail FROM audit_log"
                " WHERE action IN ('group.revoke','complaint.create') ORDER BY id"
            ).fetchall()
        finally:
            conn.close()
        actions = {row[0] for row in rows}
        assert actions == {"group.revoke", "complaint.create"}
        assert all(row[1] == "alice" for row in rows)
        details = [json.loads(row[2]) for row in rows]
        assert any("群规不符" in json.dumps(item, ensure_ascii=False) for item in details)
        assert any("回复越界" in json.dumps(item, ensure_ascii=False) for item in details)
