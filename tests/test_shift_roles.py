"""v1.1.1 三班倒：边界、顺序、幂等、跨班重启补通知、失败降级、白名单。"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from ccp.db import Database
from ccp.services.shift_roles import (
    ROLE_BY_ID,
    SHIFT_ROLES,
    ShiftManager,
    role_for_time,
    switch_text,
)
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


class FakeAdapter:
    def __init__(self, *, fail_profile: bool = False) -> None:
        self.calls: list[dict] = []
        self.fail_profile = fail_profile

    async def invoke(self, action, bot, args, *, command_id=None):
        self.calls.append({"action": action, "args": dict(args)})
        if action == "set_qq_profile" and self.fail_profile:
            raise RuntimeError("profile_failed")
        return {"ok": True}

    def actions(self) -> list[str]:
        return [call["action"] for call in self.calls]


async def _seed_state(writer: Writer, role_id: str, stamp: int = 0) -> None:
    await writer.sql(
        "INSERT INTO role_switch_state (id, last_role_id, last_switch_ts)"
        " VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET"
        " last_role_id=excluded.last_role_id, last_switch_ts=excluded.last_switch_ts",
        [role_id, stamp],
    )


async def _make_manager(tmp_path, *, now: datetime, groups=(111,), fail_profile=False):
    db = Database(tmp_path / "shift.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    config = json.dumps({"groups": list(groups), "self_id": "10001"}, ensure_ascii=False)
    await writer.sql(
        "INSERT INTO bots (id,name,platform,adapter,transport,status,config,created_at,updated_at)"
        " VALUES ('bot1','小梦','qq','onebot','onebot','online',?,?,?)",
        [config, 1_700_000_000_000, 1_700_000_000_000],
    )
    bot = await db.query_one("SELECT * FROM bots WHERE id='bot1'")
    bot["config"] = json.loads(bot["config"])
    adapter = FakeAdapter(fail_profile=fail_profile)

    async def get_bot():
        return bot

    clock = {"now": now}
    manager = ShiftManager(
        db,
        writer,
        adapter_getter=lambda: adapter,
        bot_getter=get_bot,
        settings=SimpleNamespace(data_dir=tmp_path, onebot_self_id="10001"),
        now_fn=lambda: clock["now"],
    )
    return manager, adapter, db, writer, clock


async def _state(db: Database) -> dict:
    return await db.query_one(
        "SELECT last_role_id, last_switch_ts FROM role_switch_state WHERE id=1"
    ) or {}


def test_boundaries_and_texts():
    assert role_for_time(datetime(2026, 11, 22, 8, 59)).role_id == "xiaoye"
    assert role_for_time(datetime(2026, 11, 22, 9, 0)).role_id == "xiaomeng"
    assert role_for_time(datetime(2026, 11, 22, 17, 59)).role_id == "xiaomeng"
    assert role_for_time(datetime(2026, 11, 22, 18, 0)).role_id == "alan"
    assert role_for_time(datetime(2026, 11, 23, 1, 59)).role_id == "alan"
    assert role_for_time(datetime(2026, 11, 23, 2, 0)).role_id == "xiaoye"
    assert switch_text(ROLE_BY_ID["xiaomeng"]) == "换班了，我是小梦，白班到 18:00。有事 @ 我。"
    assert switch_text(ROLE_BY_ID["alan"]) == "换班了，我是阿岚，晚班到 02:00。有事 @ 我。"
    assert switch_text(ROLE_BY_ID["xiaoye"]) == "换班了，我是小夜，夜班到 09:00。有事 @ 我。"


async def test_three_boundaries_each_once_in_order(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 8, 59)
    )
    await _seed_state(writer, "xiaoye")
    try:
        assert (await manager.tick())["changed"] is False
        assert adapter.calls == []

        clock["now"] = datetime(2026, 11, 22, 9, 0)
        result = await manager.tick()
        assert result["role_id"] == "xiaomeng"
        assert result["notify"] is True
        assert adapter.actions() == ["set_qq_profile", "set_group_card", "message.send"]
        assert adapter.calls[0]["args"]["nickname"] == "小梦"
        assert adapter.calls[1]["args"] == {"group_id": 111, "user_id": 10001, "card": "小梦"}
        assert adapter.calls[2]["args"]["session_id"] == "qq:group:111"
        assert "换班了，我是小梦" in adapter.calls[2]["args"]["text"]
        assert (await _state(db))["last_role_id"] == "xiaomeng"

        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 22, 18, 0)
        result = await manager.tick()
        assert result["role_id"] == "alan"
        assert adapter.actions() == ["set_qq_profile", "set_group_card", "message.send"]
        assert adapter.calls[0]["args"]["nickname"] == "阿岚"
        assert "晚班到 02:00" in adapter.calls[2]["args"]["text"]

        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 23, 2, 0)
        result = await manager.tick()
        assert result["role_id"] == "xiaoye"
        assert adapter.actions() == ["set_qq_profile", "set_group_card", "message.send"]
        assert adapter.calls[0]["args"]["nickname"] == "小夜"
        assert "夜班到 09:00" in adapter.calls[2]["args"]["text"]
    finally:
        await writer.stop()


async def test_restart_same_role_no_repeat(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 9, 5)
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.tick()
        assert result["changed"] is False
        assert result["reason"] == "same_role"
        assert adapter.calls == []
    finally:
        await writer.stop()


async def test_startup_different_role_notifies(tmp_path):
    """停机跨过换班点：启动时补改名/名片，并补一条群通知。"""
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 18, 5)
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.tick()
        assert result["role_id"] == "alan"
        assert result["notify"] is True
        assert result["messages_sent"] == 1
        assert adapter.actions() == ["set_qq_profile", "set_group_card", "message.send"]
        assert "换班了，我是阿岚" in adapter.calls[2]["args"]["text"]
        assert (await _state(db))["last_role_id"] == "alan"
    finally:
        await writer.stop()


async def test_profile_failure_still_notifies(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 8, 59), fail_profile=True
    )
    await _seed_state(writer, "xiaoye")
    try:
        await manager.tick()
        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 22, 9, 0)
        result = await manager.tick()
        assert result["profile_ok"] is False
        assert result["messages_sent"] == 1
        assert "message.send" in adapter.actions()
        assert "set_qq_profile:RuntimeError" in result["errors"]
    finally:
        await writer.stop()


async def test_only_whitelist_groups_are_touched(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 8, 59), groups=(111,)
    )
    await _seed_state(writer, "xiaoye")
    try:
        await manager.tick()
        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 22, 9, 0)
        await manager.tick()
        group_calls = [c for c in adapter.calls if c["action"] in {"set_group_card", "message.send"}]
        assert group_calls
        assert all(
            c["args"].get("group_id") == 111 or c["args"].get("session_id") == "qq:group:111"
            for c in group_calls
        )
        assert not any("222" in json.dumps(c["args"], ensure_ascii=False) for c in group_calls)
    finally:
        await writer.stop()


async def test_role_table_notify_and_nickname_override(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 8, 59)
    )
    await _seed_state(writer, "xiaoye")
    await writer.sql(
        "UPDATE personas SET notify=0, nickname='小梦梦', group_card='梦' WHERE role_id='xiaomeng'"
    )
    try:
        await manager.tick()
        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 22, 9, 0)
        result = await manager.tick()
        assert result["notify"] is False
        assert result["messages_sent"] == 0
        assert adapter.calls[0]["args"]["nickname"] == "小梦梦"
        assert adapter.calls[1]["args"]["card"] == "梦"
        assert "message.send" not in adapter.actions()
    finally:
        await writer.stop()


async def test_manual_switch_notify_false_and_idempotent(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 9, 5)
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.switch_to("alan", notify=False)
        assert result["changed"] is True
        assert result["messages_sent"] == 0
        assert adapter.actions() == ["set_qq_profile", "set_group_card"]
        assert (await _state(db))["last_role_id"] == "alan"

        adapter.calls.clear()
        again = await manager.switch_to("alan", notify=True)
        assert again["changed"] is False
        assert adapter.calls == []
        with pytest.raises(KeyError):
            await manager.switch_to("nobody", notify=False)
    finally:
        await writer.stop()


async def test_roles_are_seeded_with_female_personas(tmp_path):
    db = Database(tmp_path / "roles.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    rows = await db.query(
        "SELECT role_id,name,nickname,group_card,notify,shift_start,shift_end,shift_label,persona"
        " FROM personas WHERE role_id IN ('xiaomeng','alan','xiaoye') ORDER BY role_id"
    )
    assert {row["role_id"] for row in rows} == {"xiaomeng", "alan", "xiaoye"}
    for row in rows:
        assert row["nickname"] == row["name"]
        assert row["group_card"] == row["name"]
        assert row["notify"] == 1
        assert "女生" in row["persona"]
    by_id = {row["role_id"]: row for row in rows}
    assert (by_id["xiaomeng"]["shift_start"], by_id["xiaomeng"]["shift_end"]) == ("09:00", "18:00")
    assert (by_id["alan"]["shift_start"], by_id["alan"]["shift_end"]) == ("18:00", "02:00")
    assert (by_id["xiaoye"]["shift_start"], by_id["xiaoye"]["shift_end"]) == ("02:00", "09:00")
    view = await db.query("SELECT role_id, nickname, group_card FROM persona_roles")
    assert len(view) == 3
