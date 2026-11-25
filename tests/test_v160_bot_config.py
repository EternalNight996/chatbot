"""v1.6.0 A-02 机器人级配置：5 条验收用例。"""
from __future__ import annotations

import sqlite3

from v160_helpers import ACTOR, make_bot, v160_client


def _put(client, bot_id: str, config: dict, base: int, note: str = ""):
    return client.put(
        f"/api/bots/{bot_id}/config",
        headers=ACTOR,
        json={"config": config, "base_revision": base, "note": note},
    )


def test_config_change_isolated_per_bot(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        a = make_bot(client, "A")
        b = make_bot(client, "B")
        response = _put(client, a["id"], {"model": "model-a"}, 0)
        assert response.status_code == 200, response.text
        assert client.get(f"/api/bots/{a['id']}/config").json()["effective"]["model"] == "model-a"
        b_effective = client.get(f"/api/bots/{b['id']}/config").json()["effective"]
        assert b_effective.get("model") != "model-a"


def test_config_model_applies_to_runtime(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        a = make_bot(client, "A")
        b = make_bot(client, "B")
        assert _put(client, a["id"], {"model": "model-a"}, 0).status_code == 200
        a_bot = client.get(f"/api/fleet/bots/{a['id']}").json()
        b_bot = client.get(f"/api/fleet/bots/{b['id']}").json()
        _base, a_model, _key = app.state.ctx.ai._llm_cfg_for(a_bot)
        _base2, b_model, _key2 = app.state.ctx.ai._llm_cfg_for(b_bot)
        assert a_model == "model-a"
        assert b_model != "model-a"


def test_config_rate_limits_apply(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        response = _put(client, bot["id"], {"rate_limits": {"hourly": 2, "daily": 9}}, 0)
        assert response.status_code == 200, response.text
        effective = client.get(f"/api/bots/{bot['id']}/config").json()["effective"]
        assert effective["hourly_cap"] == 2
        assert effective["daily_cap"] == 9
        assert effective["rate_limits"] == {"hourly": 2, "daily": 9}


def test_config_reply_policy_max_chars_applies(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        response = _put(client, bot["id"], {"reply_policy": {"max_chars": 12}}, 0)
        assert response.status_code == 200, response.text
        effective = client.get(f"/api/bots/{bot['id']}/config").json()["effective"]
        assert effective["reply_policy"]["max_chars"] == 12
        text = app.state.ctx.ai._finalize_reply(
            "这是一段很长的回复内容" * 10,
            max_chars=effective["reply_policy"]["max_chars"],
            profile={},
        )
        assert 0 < len(text) <= 12


def test_config_revision_increments(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        first = _put(client, bot["id"], {"model": "m1"}, 0)
        assert first.status_code == 200, first.text
        assert first.json()["revision"] == 1
        second = _put(client, bot["id"], {"model": "m2"}, 1)
        assert second.status_code == 200, second.text
        assert second.json()["revision"] == 2


def test_config_conflict_409(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        assert _put(client, bot["id"], {"model": "m1"}, 0).status_code == 200
        conflict = _put(client, bot["id"], {"model": "m2"}, 0)
        assert conflict.status_code == 409, conflict.text
        body = conflict.json()
        assert body["code"] == "config_revision_conflict"
        assert body["current_revision"] == 1
        assert "diff" in body


def test_config_rollback_restores(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        first = _put(
            client,
            bot["id"],
            {"model": "m1", "reply_policy": {"tone": "short"}},
            0,
        )
        assert first.status_code == 200, first.text
        second = _put(client, bot["id"], {"model": "m2"}, 1)
        assert second.status_code == 200, second.text
        rollback = client.post(
            f"/api/bots/{bot['id']}/config/rollback",
            headers=ACTOR,
            json={"revision": 1, "base_revision": 2},
        )
        assert rollback.status_code == 200, rollback.text
        assert rollback.json()["revision"] == 3
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            current = conn.execute(
                "SELECT config FROM bots WHERE id=?", (bot["id"],)
            ).fetchone()[0]
            target = conn.execute(
                "SELECT config_json FROM bot_config_versions WHERE bot_id=? AND revision=1",
                (bot["id"],),
            ).fetchone()[0]
        finally:
            conn.close()
        assert current == target


def test_config_effective_layers_readback(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        assert _put(client, bot["id"], {"model": "m1"}, 0).status_code == 200
        data = client.get(f"/api/bots/{bot['id']}/config").json()
        assert set(data["layers"]) == {"default", "global", "bot", "group"}
        assert data["layers"]["bot"]["source"] == "bots.config"
        assert data["layers"]["default"]["source"] == "code"
        assert data["layers"]["global"]["source"] == "runtime"
        assert data["layers"]["group"]["source"] == "none"
        assert {"model", "persona_profile", "reply_policy", "recommend_enabled", "rate_limits"} <= set(
            data["effective"]
        )
        rejected = _put(client, bot["id"], {"unknown_key": 1}, 1)
        assert rejected.status_code == 400, rejected.text
        assert rejected.json()["code"] == "unknown_config_key"
