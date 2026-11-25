"""R1 控制面 API：群授权 CRUD、记忆库、推荐配置、招募合规。"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.config import Settings

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


class FakeEternal:
    enabled = True

    def __init__(self):
        self.written = []

    async def health(self):
        return {"ok": True, "version": "0.54.1", "db": "memory-eternal-r1.db"}

    async def cards(self, *, host="", memtype="", limit=200):
        return [
            {
                "path": "a-daily.md",
                "kind": "knowledge",
                "title": "A 日常",
                "summary": "喜欢美式",
                "tags": ["host:A", "memtype:daily"],
                "host": host or "A",
                "memtype": "daily",
                "core": False,
            }
        ]

    async def write(self, **kwargs):
        self.written.append(kwargs)
        return {"ok": True, "path": "new.md", **kwargs}

    async def recall(self, query, *, host, limit=6):
        return [{"path": "a-daily.md", "title": "A 日常", "memtype": "daily", "core": False, "score": 1.0}]

    async def set_core(self, path, *, core, confirm=False):
        return {"ok": True, "path": path, "core": core}

    async def close(self):
        return None


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # TestClient 的来源是 "testclient"；生产只允许回环，这里仅测试环境放行。
    monkeypatch.setattr("ccp.api.routes._require_loopback", lambda request: None)
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "r1-api.db",
        mock=False,
        onebot_url="",
        ai_enabled=False,
        memory_enabled=False,
        memory_eternal_enabled=True,
        memory_eternal_url="http://127.0.0.1:8791",
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app) as c:
        app.state.ctx.eternal_memory = FakeEternal()
        yield c, app


def _bot(client, name, gid):
    resp = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": name,
            "transport": "onebot",
            "mode": "dream",
            "config": {
                "onebot_url": "http://127.0.0.1:1",
                "groups": [gid],
                "driver_auto": False,
                "llm_model": name + "-model",
            },
        },
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


def test_groups_crud_and_bot_isolation(client):
    c, _app = client
    a = _bot(c, "bot-a", 111111)
    b = _bot(c, "bot-b", 222222)

    groups = c.get("/api/groups").json()["items"]
    assert {row["group_id"] for row in groups} == {"111111", "222222"}
    assert all(row["bot_id"] for row in groups)

    updated = c.put(
        "/api/groups/111111",
        json={"bot_id": a["id"], "hourly_cap": 2, "daily_cap": 9, "proactive_enabled": False},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["hourly_cap"] == 2
    assert updated.json()["proactive_enabled"] is False

    # A 的配置变更不影响 B。
    patched = c.patch("/api/bots/" + a["id"], json={"config": {"llm_model": "changed-a"}})
    assert patched.status_code == 200, patched.text
    b_after = c.get("/api/fleet/bots/" + b["id"]).json()
    assert b_after["config"]["llm_model"] == "bot-b-model"

    deleted = c.delete("/api/groups/111111", params={"bot_id": a["id"]})
    assert deleted.status_code == 200
    left = c.get("/api/groups").json()["items"]
    assert {row["group_id"] for row in left} == {"222222"}


def test_memory_endpoints_and_page(client):
    c, _app = client
    health = c.get("/api/memory/eternal/health").json()
    assert health["ok"] is True
    assert health["version"] == "0.54.1"

    cards = c.get("/api/memory/eternal/cards", params={"host": "A"}).json()
    assert cards["total"] == 1

    written = c.post(
        "/api/memory/eternal/cards",
        json={"host": "A", "text": "明天十点评审", "memtype": "daily"},
    )
    assert written.status_code == 200, written.text

    core = c.post("/api/memory/eternal/core", json={"path": "a-daily.md", "core": True})
    assert core.json()["core"] is True

    page = c.get("/memory-eternal")
    assert page.status_code == 200
    assert "memory-eternal" in page.text


def test_memory_sensitive_and_core_rejections_are_400(client):
    c, app = client

    class RejectEternal:
        async def write(self, **kwargs):
            return {
                "ok": False,
                "error": "sensitive_blocked",
                "sensitive_hit": True,
                "reason_code": "R1:contact",
            }

        async def set_core(self, path, *, core, confirm=False):
            return {
                "ok": False,
                "error": "core_rejected",
                "reason_code": "R7:core_cards_limit",
                "reason": "每个机器人最多 6 条核心记忆。",
            }

    app.state.ctx.eternal_memory = RejectEternal()
    blocked = c.post(
        "/api/memory/eternal/cards",
        json={"host": "A", "text": "手机号 13800138000"},
    )
    assert blocked.status_code == 400, blocked.text
    assert blocked.json()["detail"]["reason_code"] == "R1:contact"
    core = c.post("/api/memory/eternal/core", json={"path": "x.md", "core": True})
    assert core.status_code == 400, core.text
    assert core.json()["detail"]["reason_code"] == "R7:core_cards_limit"


def test_recommend_and_recruit_config(client, tmp_path):
    c, _app = client
    assert c.get("/api/recommend/config").json()["window"] == 8
    saved = c.put(
        "/api/recommend/config",
        json={"window": 5, "text": "memory-eternal / MengBot，作者梦神。"},
    )
    assert saved.status_code == 200
    assert saved.json()["window"] == 5

    ok = c.put("/api/recruit/config", json={"group_line": "想了解就进群看，点我资料。"})
    assert ok.status_code == 200
    bad = c.put("/api/recruit/config", json={"group_line": "进群 https://t.cn/x"})
    assert bad.status_code == 400
    assert bad.json()["detail"]["error"] == "compliance_violation"
