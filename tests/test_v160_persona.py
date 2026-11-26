"""v1.6.0 A-03 拟人人设：6 条验收用例。"""
from __future__ import annotations

import sqlite3

from v160_helpers import ACTOR, make_bot, v160_client


def _put_persona(client, bot_id: str, persona: str, profile: dict | None, base: int):
    return client.put(
        f"/api/bots/{bot_id}/persona",
        headers=ACTOR,
        json={"persona": persona, "profile": profile or {}, "base_revision": base},
    )


def test_persona_edit_writes_bot_not_role(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, app):
        bot = make_bot(client)
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            before = conn.execute(
                "SELECT persona FROM personas WHERE bot_id=?", (bot["id"],)
            ).fetchone()
            before_count = conn.execute("SELECT COUNT(*) FROM personas").fetchone()[0]
        finally:
            conn.close()
        response = _put_persona(
            client, bot["id"], "我是值班小舟，说话简短。", {"display_name": "值班小舟"}, 0
        )
        assert response.status_code == 200, response.text
        data = client.get(f"/api/bots/{bot['id']}/persona").json()
        assert data["persona"] == "我是值班小舟，说话简短。"
        assert data["revision"] == 1
        conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
        try:
            after = conn.execute(
                "SELECT persona FROM personas WHERE bot_id=?", (bot["id"],)
            ).fetchone()
            count = conn.execute("SELECT COUNT(*) FROM personas").fetchone()[0]
        finally:
            conn.close()
        assert after == before
        assert count == before_count


def test_persona_disable_restores_original(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (_client, app):
        service = app.state.ctx.persona_profile
        original = "首先，作为AI助手，很高兴为您服务。"
        assert service.apply_reply(original, {"humanize_enabled": False}) == original
        assert service.apply_reply(original, {"humanize_enabled": True}) != original


def test_persona_never_denies_ai(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (_client, app):
        service = app.state.ctx.persona_profile
        for mode in ("proactive", "on_ask", "minimal"):
            text = service.identity_reply({"self_disclosure": mode})
            assert ("AI" in text) or ("程序" in text)
            assert "不是AI" not in text
            assert "不是人工智能" not in text
            assert "不是机器人" not in text


def test_persona_legacy_disclosure_aliases(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        first = _put_persona(client, bot["id"], "旧 always", {"self_disclosure": "always"}, 0)
        assert first.status_code == 200, first.text
        assert first.json()["profile"]["self_disclosure"] == "proactive"
        second = _put_persona(client, bot["id"], "旧 off", {"self_disclosure": "off"}, 1)
        assert second.status_code == 200, second.text
        assert second.json()["profile"]["self_disclosure"] == "minimal"
        current = client.get(f"/api/bots/{bot['id']}/persona").json()
        assert current["profile"]["self_disclosure"] == "minimal"
        assert "off" not in {current["profile"]["self_disclosure"]}


def test_persona_no_fixed_template_20_samples(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        assert _put_persona(client, bot["id"], "我是值班小舟。", {"humanize_enabled": True}, 0).status_code == 200
        texts = []
        for _ in range(20):
            response = client.post(
                f"/api/bots/{bot['id']}/persona/preview",
                json={"sample_user_text": "这个怎么处理？", "scene": "knowledge"},
            )
            assert response.status_code == 200, response.text
            texts.append(response.json()["text"])
        assert len(set(texts)) >= 15
        assert max(texts.count(text) for text in set(texts)) <= 1


def test_persona_preview_hits_rules(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        profile = {
            "forbidden_phrases": ["作为助手"],
            "delay_min_ms": 100,
            "delay_max_ms": 300,
            "delay_by_length": True,
            "humanize_enabled": True,
        }
        assert _put_persona(client, bot["id"], "我是值班小舟。", profile, 0).status_code == 200
        response = client.post(
            f"/api/bots/{bot['id']}/persona/preview",
            json={"sample_user_text": "作为助手，这个怎么弄？", "scene": "knowledge"},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["rule_hits"]
        assert data["chars"] > 0
        assert 100 <= data["delay_ms"] <= 300
        assert data["text"]


def test_persona_history_revision(tmp_path, monkeypatch):
    with v160_client(tmp_path, monkeypatch) as (client, _app):
        bot = make_bot(client)
        first = _put_persona(client, bot["id"], "第一版", {}, 0)
        assert first.status_code == 200, first.text
        assert first.json()["revision"] == 1
        second = _put_persona(client, bot["id"], "第二版", {}, 1)
        assert second.status_code == 200, second.text
        assert second.json()["revision"] == 2
        history = client.get(f"/api/bots/{bot['id']}/persona/history").json()["items"]
        assert [item["revision"] for item in history[:2]] == [2, 1]
        assert history[0]["persona"] == "第二版"
