"""R1 / A1 A2：群授权表、旧配置迁移、并发隔离与跨重启上限。"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from ccp.db import Database
from ccp.ids import now_ms
from ccp.services.groups import GroupRegistry
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


async def _make_bot(writer: Writer, bot_id: str, config: dict | None = None) -> None:
    now = now_ms()
    await writer.sql(
        """
        INSERT OR REPLACE INTO bots
          (id, name, platform, adapter, transport, status, tags, config, created_at, updated_at)
        VALUES (?, ?, 'qq', 'onebot', 'onebot', 'online', '[]', ?, ?, ?)
        """,
        [bot_id, bot_id, json.dumps(config or {}, ensure_ascii=False), now, now],
    )


@pytest.fixture()
async def env(tmp_path):
    db = Database(tmp_path / "r1.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    try:
        yield db, writer, GroupRegistry(db, writer)
    finally:
        await writer.stop()


async def test_crud_and_bot_binding(env):
    _db, writer, groups = env
    await _make_bot(writer, "bot-a")
    await _make_bot(writer, "bot-b")

    item = await groups.upsert(
        "111111",
        {
            "bot_id": "bot-a",
            "name": "主群",
            "proactive_enabled": False,
            "hourly_cap": 2,
            "daily_cap": 8,
            "shift": {"weekdays": [1, 2, 3, 4, 5], "start": 9, "end": 18},
        },
    )
    assert item["group_id"] == "111111"
    assert item["bot_id"] == "bot-a"
    assert item["proactive_enabled"] is False
    assert item["shift"]["start"] == 9

    assert await groups.policy("bot-a", "111111") is not None
    assert await groups.policy("bot-b", "111111") is None

    updated = await groups.upsert("111111", {"bot_id": "bot-a", "hourly_cap": 5})
    assert updated["hourly_cap"] == 5
    assert updated["daily_cap"] == 8

    assert await groups.delete("111111", bot_id="bot-a") is True
    assert await groups.policy("bot-a", "111111") is None


async def test_migrate_legacy_groups_once(env):
    db, writer, groups = env
    await _make_bot(writer, "bot-a", {"groups": [111, 222], "role_id": "xiaomeng"})

    first = await groups.migrate_legacy()
    assert first == {"inserted": 2, "cleaned_bots": 1}
    rows = await db.query("SELECT * FROM group_channels WHERE bot_id='bot-a' ORDER BY group_id")
    assert [row["group_id"] for row in rows] == ["111", "222"]

    raw = await db.query_one("SELECT config FROM bots WHERE id='bot-a'")
    cfg = json.loads(raw["config"])
    assert "groups" not in cfg
    assert cfg["role_id"] == "xiaomeng"

    second = await groups.migrate_legacy()
    assert second == {"inserted": 0, "cleaned_bots": 0}


async def test_disabled_group_is_denied(env):
    _db, writer, groups = env
    await _make_bot(writer, "bot-a")
    await groups.upsert("111111", {"bot_id": "bot-a", "enabled": False})
    assert await groups.policy("bot-a", "111111") is None


async def test_five_groups_are_independent(env):
    _db, writer, groups = env
    await _make_bot(writer, "bot-a")
    for gid in ("111111", "222222", "333333", "444444", "555555"):
        await groups.upsert(gid, {"bot_id": "bot-a", "hourly_cap": 1, "daily_cap": 5})
    await groups.upsert("333333", {"bot_id": "bot-a", "enabled": False})

    policies = await asyncio.gather(
        *(groups.policy("bot-a", gid) for gid in
          ("111111", "222222", "333333", "444444", "555555"))
    )
    assert [p is not None for p in policies] == [True, True, False, True, True]

    # 111 用掉唯一的小时额度，不影响 222。
    assert await groups.quota_allow("111111", "bot-a", hourly_cap=1, daily_cap=5) is True
    await groups.quota_record("111111", "bot-a")
    assert await groups.quota_allow("111111", "bot-a", hourly_cap=1, daily_cap=5) is False
    assert await groups.quota_allow("222222", "bot-a", hourly_cap=1, daily_cap=5) is True


async def test_quota_is_persistent_across_registry_instance(env):
    db, writer, groups = env
    await _make_bot(writer, "bot-a")
    await groups.upsert("111111", {"bot_id": "bot-a", "hourly_cap": 1})
    await groups.quota_record("111111", "bot-a")
    other = GroupRegistry(db, writer)
    assert await other.quota_allow("111111", "bot-a", hourly_cap=1, daily_cap=30) is False


async def test_recruit_cap_two_per_hour(env):
    _db, writer, groups = env
    await _make_bot(writer, "bot-a")
    now = time.time()
    assert await groups.recruit_allow("111111", "bot-a", now=now) is True
    await groups.quota_record("111111", "bot-a", kind="recruit", now=now)
    assert await groups.recruit_allow("111111", "bot-a", now=now + 1) is True
    await groups.quota_record("111111", "bot-a", kind="recruit", now=now + 1)
    assert await groups.recruit_allow("111111", "bot-a", now=now + 2) is False
