"""P0-A：生产 persona 派生 seed（生产库副本只读复制 + 幂等/人工修改保护）。"""
from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from ccp.db import Database
from ccp.services.persona_memory import PersonaMemory
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"
PROD_DB = Path(
    r"C:\Users\Administrator\.mengbot\task-workspaces"
    r"\500b30a2-2a0f-45da-9f6d-4514c17cd4fa"
    r"\c1a09b0d-a76e-4bec-b2f2-84b7a2681645\proddb\ccp.db"
)


def _settings(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        memory_enabled=True,
        data_dir=tmp_path,
        onebot_self_id="",
    )


async def _service(db_path: Path, tmp_path: Path):
    db = Database(db_path, SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    return PersonaMemory(db, writer, _settings(tmp_path)), db, writer


@pytest.mark.skipif(not PROD_DB.exists(), reason="production DB copy is not available")
async def test_seed_from_production_copy_preserves_rules(tmp_path):
    copy = tmp_path / "prod.db"
    shutil.copy2(PROD_DB, copy)
    service, db, writer = await _service(copy, tmp_path)
    try:
        result = await service.seed_from_bot_personas()
        assert result["ok"] is True
        assert result["base_chars"] == 588
        assert {item["role_id"] for item in result["seeded"]} == {
            "xiaomeng",
            "alan",
            "xiaoye",
        }
        rows = await db.query(
            "SELECT role_id, name, persona FROM personas"
            " WHERE role_id IN ('xiaomeng','alan','xiaoye') ORDER BY role_id"
        )
        by_id = {row["role_id"]: row for row in rows}
        assert set(by_id) == {"xiaomeng", "alan", "xiaoye"}
        for role_id, name in (("xiaomeng", "小梦"), ("alan", "阿岚"), ("xiaoye", "小夜")):
            text = by_id[role_id]["persona"]
            assert by_id[role_id]["name"] == name
            assert len(text) >= 500, (role_id, len(text))
            assert "40 字" in text
            assert "80 字" in text
            assert "首先/其次/总之" in text
            assert "被问是不是机器人" in text
        assert by_id["xiaomeng"]["persona"].startswith(
            "你是小梦，这个 QQ 群的常驻成员，不是客服。23 岁，刚毕业，上白班（09:00–18:00）。"
        )
        assert by_id["alan"]["persona"].startswith(
            "你是阿岚，这个 QQ 群的常驻成员，不是客服。24 岁，上晚班（18:00–02:00）"
        )
        assert by_id["xiaoye"]["persona"].startswith(
            "你是小夜，这个 QQ 群的常驻成员，不是客服。22 岁，上夜班（02:00–09:00）"
        )

        second = await service.seed_from_bot_personas()
        assert second["seeded"] == []
        lengths = {row["role_id"]: len(row["persona"]) for row in rows}
        rows2 = await db.query(
            "SELECT role_id, length(persona) AS n FROM personas"
            " WHERE role_id IN ('xiaomeng','alan','xiaoye')"
        )
        assert {row["role_id"]: row["n"] for row in rows2} == lengths

        # 再次启动迁移（roles_v111.sql 幂等）不能把小梦的长文改回短默认。
        await asyncio.to_thread(db.migrate)
        after_migrate = await db.query_one(
            "SELECT length(persona) AS n FROM personas WHERE role_id = 'xiaomeng'"
        )
        assert after_migrate["n"] == 614

        await writer.sql(
            "UPDATE personas SET persona = '人工改过，不要动' WHERE role_id = 'alan'"
        )
        third = await service.seed_from_bot_personas()
        assert third["seeded"] == []
        alan = await db.query_one(
            "SELECT persona FROM personas WHERE role_id = 'alan'"
        )
        assert alan["persona"] == "人工改过，不要动"
    finally:
        await writer.stop()


async def test_seed_keeps_defaults_when_no_bot_persona(tmp_path):
    service, db, writer = await _service(tmp_path / "fresh.db", tmp_path)
    try:
        result = await service.seed_from_bot_personas()
        assert result["ok"] is True
        assert result["seeded"] == []
        assert result["reason"] == "no_bot_persona"
        rows = await db.query(
            "SELECT role_id, length(persona) AS n FROM personas"
            " WHERE role_id IN ('xiaomeng','alan','xiaoye')"
        )
        assert {row["role_id"]: row["n"] for row in rows} == {
            "xiaomeng": 87,
            "alan": 89,
            "xiaoye": 83,
        }
    finally:
        await writer.stop()


async def test_seed_skips_short_staging_persona(tmp_path):
    service, db, writer = await _service(tmp_path / "short.db", tmp_path)
    now = 1_700_000_000_000
    await writer.sql(
        "INSERT INTO bots (id,name,platform,adapter,transport,status,created_at,updated_at)"
        " VALUES ('b1','小梦','qq','onebot','onebot','online',?,?)",
        [now, now],
    )
    content = json.dumps(
        {"text": "你是 QQ 群里的助手，先给结论再给步骤。"}, ensure_ascii=False
    )
    await writer.sql(
        "INSERT INTO memories (id,bot_id,scope_type,scope_key,kind,key,current_revision,created_at,updated_at)"
        " VALUES ('m1','b1','bot','','persona','persona',1,?,?)",
        [now, now],
    )
    await writer.sql(
        "INSERT INTO memory_revisions (id,memory_id,revision,op,content,source,created_at)"
        " VALUES ('r1','m1',1,'replace',?,'human',?)",
        [content, now],
    )
    try:
        result = await service.seed_from_bot_personas()
        assert result["seeded"] == []
        assert result["reason"] == "base_not_full"
        assert result["base_chars"] == 21
    finally:
        await writer.stop()
