"""R1 / C：memory-eternal 0.54 适配层的 host/type/core 隔离。"""
from __future__ import annotations

import json

import httpx
import pytest

from ccp.services.eternal_memory import EternalMemory, classify

CARDS = [
    {
        "path": "a-daily.md", "kind": "knowledge", "title": "A 的日常",
        "summary": "A 喜欢喝美式", "tags": ["host:A", "memtype:daily"], "score": 1,
    },
    {
        "path": "b-daily.md", "kind": "knowledge", "title": "B 的日常",
        "summary": "B 喜欢喝拿铁", "tags": ["host:B", "memtype:daily"], "score": 1,
    },
    {
        "path": "shared.md", "kind": "knowledge", "title": "共享知识",
        "summary": "memory-eternal 0.54 的记忆卡结构", "tags": ["host:A", "memtype:knowledge"], "score": 2,
    },
    {
        "path": "core-a.md", "kind": "core", "title": "A 的核心约束",
        "summary": "A 的机器人不许群发", "tags": ["host:A", "memtype:knowledge"], "score": 1,
    },
    {
        "path": "core-b.md", "kind": "core", "title": "B 的核心约束",
        "summary": "B 的机器人不许私聊", "tags": ["host:B", "memtype:knowledge"], "score": 1,
    },
]


@pytest.fixture()
def fake_service():
    calls = {"write": [], "approve": [], "delete": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/health":
            return httpx.Response(200, json={"ok": True, "version": "0.54.1", "db": "memory-eternal-r1.db", "cards": 5})
        if path == "/api/search":
            return httpx.Response(200, json={"ok": True, "hits": CARDS})
        if path == "/api/cards":
            return httpx.Response(200, json={"ok": True, "cards": CARDS})
        if path == "/api/write":
            body = json.loads(request.content or b"{}")
            calls["write"].append(body)
            return httpx.Response(200, json={"ok": True, "path": "new-card.md"})
        if path == "/api/audit/approve":
            body = json.loads(request.content or b"{}")
            calls["approve"].append(body)
            return httpx.Response(200, json={"ok": True})
        if path == "/api/delete":
            calls["delete"].append(dict(request.url.params))
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"ok": False})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    service = EternalMemory(
        base_url="http://memory-eternal.test",
        db_name="memory-eternal-r1.db",
        enabled=True,
        client=client,
    )
    return service, calls, client


async def test_daily_isolated_knowledge_shared_core_weighted(fake_service):
    service, _calls, client = fake_service
    try:
        hits = await service.recall("喝什么", host="A")
        paths = [hit["path"] for hit in hits]
        assert "a-daily.md" in paths
        assert "shared.md" in paths
        assert "core-a.md" in paths
        assert "b-daily.md" not in paths
        assert "core-b.md" not in paths
        # 核心记忆加权后应排在最前
        assert paths[0] == "core-a.md"
        assert next(h for h in hits if h["path"] == "core-a.md")["score"] > 2
    finally:
        await client.aclose()


async def test_cards_filter_by_host_and_type(fake_service):
    service, _calls, client = fake_service
    try:
        a_cards = await service.cards(host="A")
        assert {c["path"] for c in a_cards} == {"a-daily.md", "shared.md", "core-a.md"}
        daily = await service.cards(host="B", memtype="daily")
        assert [c["path"] for c in daily] == ["b-daily.md"]
    finally:
        await client.aclose()


async def test_core_prompt_only_current_host(fake_service):
    service, _calls, client = fake_service
    try:
        text = await service.core_prompt(host="A")
        assert "A 的核心约束" in text
        assert "B 的核心约束" not in text
        assert "【核心记忆·必须遵守】" in text
    finally:
        await client.aclose()


async def test_write_sets_host_type_tags_and_approves(fake_service):
    service, calls, client = fake_service
    try:
        result = await service.write(host="A", text="明天上午十点开评审", memtype="daily")
        assert result["ok"] is True
        assert calls["write"][0]["tags"] == ["host:A", "memtype:daily"]
        assert calls["write"][0]["kind"] == "knowledge"
        assert calls["approve"][0]["path"] == "new-card.md"
    finally:
        await client.aclose()


async def test_write_core_uses_native_core_kind(fake_service):
    service, calls, client = fake_service
    try:
        await service.write(host="A", text="不许群发", core=True)
        assert calls["write"][0]["kind"] == "core"
        assert calls["approve"][0]["kind"] == "core"
    finally:
        await client.aclose()


async def test_set_core_toggles_kind(fake_service):
    service, calls, client = fake_service
    try:
        await service.set_core("a-daily.md", core=True)
        assert calls["approve"][-1] == {"path": "a-daily.md", "kind": "core"}
        await service.set_core("a-daily.md", core=False)
        assert calls["approve"][-1] == {"path": "a-daily.md", "kind": "knowledge"}
    finally:
        await client.aclose()


async def test_delete_passes_path_as_query(fake_service):
    service, calls, client = fake_service
    try:
        result = await service.delete("a-daily.md")
        assert result["ok"] is True
        assert calls["delete"][-1] == {"path": "a-daily.md", "permanent": "1"}
    finally:
        await client.aclose()


def test_settings_default_memory_port_and_db(tmp_path, monkeypatch):
    monkeypatch.delenv("CCP_MEMORY_ETERNAL_URL", raising=False)
    monkeypatch.delenv("CCP_MEMORY_ETERNAL_DB", raising=False)
    from ccp.config import Settings

    settings = Settings.load(data_dir=tmp_path, db_path=tmp_path / "ccp.db")
    assert settings.memory_eternal_url == "http://127.0.0.1:8792"
    assert settings.memory_eternal_db == "memory-eternal-r1.db"


def test_classify_daily_vs_knowledge():
    assert classify("我住在杭州，喜欢喝美式") == "daily"
    assert classify("这个接口报错怎么配置") == "knowledge"
    assert classify("memory-eternal 的卡片结构是什么") == "knowledge"
