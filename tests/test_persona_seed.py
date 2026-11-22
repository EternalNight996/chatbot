"""v1.1.2：四班固定人设不再从生产 bot persona 派生/覆盖。"""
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


def _settings(tmp_path: Path):
    from types import SimpleNamespace

    return SimpleNamespace(memory_enabled=True, data_dir=tmp_path, onebot_self_id="")


async def _service(db_path: Path, tmp_path: Path):
    db = Database(db_path, SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    return PersonaMemory(db, writer, _settings(tmp_path)), db, writer


async def test_seed_is_noop_and_four_personas_stay_exact(tmp_path):
    service, db, writer = await _service(tmp_path / "fresh.db", tmp_path)
    try:
        result = await service.seed_from_bot_personas()
        assert result["ok"] is True
        assert result["seeded"] == []
        assert result["reason"] == "fixed_shift_personas_v112"
        assert set(result["roles"]) == {"xiaozao", "xiaolv", "xiaomeng", "xiaofen"}
        rows = await db.query(
            "SELECT role_id, persona FROM personas"
            " WHERE role_id IN ('xiaozao','xiaolv','xiaomeng','xiaofen')"
        )
        assert {row["role_id"]: row["persona"] for row in rows} == FINAL_PERSONAS

        items = await service.list_personas()
        assert {item["role_id"] for item in items} == {
            "xiaozao",
            "xiaolv",
            "xiaomeng",
            "xiaofen",
        }
    finally:
        await writer.stop()


async def test_long_prod_persona_does_not_override_final_shift_personas(tmp_path):
    """即使库里存在旧的生产长 persona，启动 seed 也不能改四班最终人设。"""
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
        assert result["seeded"] == []
        assert result["reason"] == "fixed_shift_personas_v112"
        rows = await db.query(
            "SELECT role_id, persona FROM personas"
            " WHERE role_id IN ('xiaozao','xiaolv','xiaomeng','xiaofen')"
        )
        assert {row["role_id"]: row["persona"] for row in rows} == FINAL_PERSONAS
    finally:
        await writer.stop()


async def test_final_personas_keep_original_rule_markers(tmp_path):
    """四份最终人设必须保留原文的核心规则，不得删减成短版。"""
    service, db, writer = await _service(tmp_path / "markers.db", tmp_path)
    try:
        cyber_gf = ("赛博女友", "信号", "断电", "不道歉、不说教", "粗俗 2/3")
        markers = {
            "xiaomeng": cyber_gf,
            "xiaolv": ("信不信在你", "天干", "纳音", "40 字", "80 字"),
            "xiaozao": ("韦特体系", "逆位", "40 字", "80 字"),
            "xiaofen": cyber_gf,
        }
        rows = await db.query(
            "SELECT role_id, persona FROM personas"
            " WHERE role_id IN ('xiaozao','xiaolv','xiaomeng','xiaofen')"
        )
        by_id = {row["role_id"]: row["persona"] for row in rows}
        for role_id, words in markers.items():
            for word in words:
                assert word in by_id[role_id], (role_id, word)
            assert len(by_id[role_id]) >= 700
    finally:
        await writer.stop()


def test_cyber_gf_persona_is_verbatim():
    """小梦/小粉必须是赛博女友原文：736 字符，sha256 前 16 位 e22fbfc3f63653cd。"""
    for role_id in ("xiaomeng", "xiaofen"):
        persona = FINAL_PERSONAS[role_id]
        assert persona.startswith("<!-- persona:begin id=p1xculj")
        assert persona.endswith("<!-- persona:end -->\n")
        assert len(persona) == 736
        assert hashlib.sha256(persona.encode("utf-8")).hexdigest()[:16] == "e22fbfc3f63653cd"
    assert FINAL_PERSONAS["xiaomeng"] == FINAL_PERSONAS["xiaofen"]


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
