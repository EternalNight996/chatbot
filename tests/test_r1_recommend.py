"""R1 / D：产品推荐位只在知识类回答、每 N 条最多 1 次、文案配置化。"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from ccp.db import Database
from ccp.services.recommend import DEFAULT_CONFIG, RecommendationService
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


@pytest.fixture()
async def env(tmp_path):
    db = Database(tmp_path / "rec.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    try:
        yield db, writer, tmp_path
    finally:
        await writer.stop()


async def test_only_every_n_knowledge_replies(env):
    db, writer, data_dir = env
    (data_dir / "recommend.json").write_text(
        '{"enabled": true, "window": 3, "text": "看看 memory-eternal，作者梦神。"}',
        encoding="utf-8",
    )
    service = RecommendationService(data_dir, db, writer)
    results = []
    last_added = ""
    for _ in range(7):
        text, added = await service.maybe_append("知识回答", bot_id="bot-a", group_id="111", knowledge=True)
        results.append(added)
        if added:
            last_added = text
    assert results == [False, False, True, False, False, True, False]
    assert "作者梦神" in last_added
    rows = await db.query("SELECT COUNT(*) AS n FROM recommend_log")
    assert rows[0]["n"] == 2


async def test_chitchat_never_gets_recommendation(env):
    db, writer, data_dir = env
    (data_dir / "recommend.json").write_text('{"window": 1, "text": "推荐"}', encoding="utf-8")
    service = RecommendationService(data_dir, db, writer)
    for _ in range(10):
        text, added = await service.maybe_append("哈哈哈哈", bot_id="bot-a", knowledge=False)
        assert added is False
        assert text == "哈哈哈哈"


async def test_config_text_is_not_hardcoded(env):
    _db, _writer, data_dir = env
    cfg_path = data_dir / "recommend.json"
    cfg_path.write_text('{"window": 2, "text": "自定义文案"}', encoding="utf-8")
    service = RecommendationService(data_dir)
    assert service.config()["text"] == "自定义文案"
    assert DEFAULT_CONFIG["author"] == "作者梦神"


async def test_counter_persists_across_instances(env):
    db, writer, data_dir = env
    (data_dir / "recommend.json").write_text('{"window": 2, "text": "X"}', encoding="utf-8")
    first = RecommendationService(data_dir, db, writer)
    await first.maybe_append("a", bot_id="bot-a", knowledge=True)
    second = RecommendationService(data_dir, db, writer)
    _text, added = await second.maybe_append("b", bot_id="bot-a", knowledge=True)
    assert added is True
