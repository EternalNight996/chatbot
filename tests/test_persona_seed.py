"""v1.4.0 两班：固定人设只有小梦/小粉，不再从生产 bot persona 派生/覆盖。"""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

from ccp.db import Database
from ccp.services.persona_memory import PersonaMemory
from ccp.services.personas_v112 import FINAL_PERSONAS
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"
ACTIVE_ROLES = ("xiaomeng", "xiaofen")


def _settings(tmp_path: Path):
    from types import SimpleNamespace

    return SimpleNamespace(memory_enabled=True, data_dir=tmp_path, onebot_self_id="")


async def _service(db_path: Path, tmp_path: Path):
    db = Database(db_path, SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    return PersonaMemory(db, writer, _settings(tmp_path)), db, writer


def _active_personas() -> dict[str, str]:
    return {role_id: FINAL_PERSONAS[role_id] for role_id in ACTIVE_ROLES}


async def test_seed_is_noop_and_two_personas_stay_exact(tmp_path):
    service, db, writer = await _service(tmp_path / "fresh.db", tmp_path)
    try:
        result = await service.seed_from_bot_personas()
        assert result["ok"] is True
        assert result["seeded"] == []
        assert result["reason"] == "fixed_shift_personas_v112"
        assert set(result["roles"]) == {"xiaomeng", "xiaofen"}
        rows = await db.query(
            "SELECT role_id, persona FROM personas"
            " WHERE role_id IN ('xiaomeng','xiaofen')"
        )
        assert {row["role_id"]: row["persona"] for row in rows} == _active_personas()

        items = await service.list_personas()
        assert {item["role_id"] for item in items} == {
            "xiaomeng",
            "xiaofen",
        }
    finally:
        await writer.stop()


async def test_long_prod_persona_does_not_override_final_shift_personas(tmp_path):
    """即使库里存在旧的生产长 persona，启动 seed 也不能改两班最终人设。"""
    service, db, writer = await _service(tmp_path / "prodlike.db", tmp_path)
    now = 1_700_000_000_000
    base = (
        "你是小梦，这个 QQ 群的常驻成员，不是客服。\n\n"
        + "你是老板安排在这个群的。\n" * 40
        + "默认一两句、40 字以内；要给命令或步骤时最多 80 字。\n"
    )
    await writer.sql(
        "INSERT INTO bots (id,name,platform,adapter,transport,status,created_at,updated_at)"
        " VALUES ('b1','小梦','qq','onebot','onebot','online',?,?)",
        [now, now],
    )
    await writer.sql(
        "INSERT INTO memories (id,bot_id,scope_type,scope_key,kind,key,current_revision,created_at,updated_at)"
        " VALUES ('m1','b1','bot','','persona','persona',1,?,?)",
        [now, now],
    )
    await writer.sql(
        "INSERT INTO memory_revisions (id,memory_id,revision,op,content,source,created_at)"
        " VALUES ('r1','m1',1,'replace',?,'human',?)",
        [json.dumps({"text": base}, ensure_ascii=False), now],
    )
    try:
        result = await service.seed_from_bot_personas()
        assert "xiaomeng" not in result["seeded"]
        assert "xiaofen" not in result["seeded"]
        assert result["reason"] == "fixed_shift_personas_v112"
        rows = await db.query(
            "SELECT role_id, persona FROM personas"
            " WHERE role_id IN ('xiaomeng','xiaofen')"
        )
        assert {row["role_id"]: row["persona"] for row in rows} == _active_personas()
    finally:
        await writer.stop()


async def test_final_personas_keep_original_rule_markers(tmp_path):
    """两份最终人设必须保留原文的核心规则，不得删减成短版。"""
    service, db, writer = await _service(tmp_path / "markers.db", tmp_path)
    try:
        await service.seed_from_bot_personas()
        markers = {
            "xiaomeng": ("林梦", "27 岁", "真实的人", "不承认"),
            "xiaofen": ("陈岚", "31 岁", "真实的人", "不承认"),
        }
        rows = await db.query(
            "SELECT role_id, persona FROM personas"
            " WHERE role_id IN ('xiaomeng','xiaofen')"
        )
        by_id = {row["role_id"]: row["persona"] for row in rows}
        for role_id, words in markers.items():
            for word in words:
                assert word in by_id[role_id], (role_id, word)
            assert len(by_id[role_id]) >= 450
    finally:
        await writer.stop()


def test_final_personas_are_human_technical_identities():
    """小梦/小粉是真实拟人的技术从业者，不是赛博女友/温柔豆包。"""
    for role_id in ("xiaomeng", "xiaofen"):
        persona = FINAL_PERSONAS[role_id]
        assert persona.endswith("\n")
        assert "赛博女友" not in persona
        assert "温柔豆包" not in persona
        assert "承认自己是程序" not in persona
        assert "真实的人" in persona
        assert "不承认" in persona
    assert "林梦" in FINAL_PERSONAS["xiaomeng"]
    assert "27 岁" in FINAL_PERSONAS["xiaomeng"]
    assert "陈岚" in FINAL_PERSONAS["xiaofen"]
    assert "31 岁" in FINAL_PERSONAS["xiaofen"]
    assert FINAL_PERSONAS["xiaomeng"] != FINAL_PERSONAS["xiaofen"]


async def test_migrate_keeps_final_persona_after_manual_edit(tmp_path):
    db = Database(tmp_path / "migrate.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    conn = db.connect_write()
    try:
        conn.execute(
            "UPDATE personas SET persona='人工改过，不要动' WHERE role_id='xiaomeng'"
        )
        conn.commit()
    finally:
        conn.close()
    await asyncio.to_thread(db.migrate)
    row = await db.query_one(
        "SELECT persona FROM personas WHERE role_id='xiaomeng'"
    )
    assert row["persona"] == "人工改过，不要动"


async def test_legacy_wenrou_bot_and_role_state_are_migrated(tmp_path):
    service, db, writer = await _service(tmp_path / "legacy-bot.db", tmp_path)
    now = 1_700_000_000_000
    try:
        await writer.sql(
            "INSERT INTO bots (id,name,platform,adapter,transport,status,config,persona,created_at,updated_at)"
            " VALUES ('b-legacy','小猫','qq','onebot','onebot','online',?,?,?,?)",
            [json.dumps({"role_id": "wenrou"}, ensure_ascii=False), "你现在是「温柔豆包」。\n", now, now],
        )
        await writer.sql(
            "INSERT INTO role_switch_state (bot_id,last_role_id,last_shift_id,last_switch_ts)"
            " VALUES ('b-legacy','wenrou','custom',?)",
            [now],
        )
        await service.seed_from_bot_personas()
        bot = await db.query_one("SELECT persona, config FROM bots WHERE id='b-legacy'")
        assert "温柔豆包" not in bot["persona"]
        assert "林梦" in bot["persona"]
        assert json.loads(bot["config"])["role_id"] == "xiaomeng"
        state = await db.query_one("SELECT last_role_id FROM role_switch_state WHERE bot_id='b-legacy'")
        assert state["last_role_id"] == "xiaomeng"
    finally:
        await writer.stop()
