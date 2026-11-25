"""v1.4.0 两班倒：12:00/00:00 边界、顺序、无群公告、幂等、白名单、notify=false。

两班口径（以 src/ccp/services/shift_roles.py 为准）：
- xiaomeng 12:00–24:00 日班；xiaofen 00:00–12:00 夜班；
- 换班只改昵称/群名片 + 发一条上线招呼，不写群公告（notices_sent=0）；
- roles 只有 xiaomeng / xiaofen，重启/同角色不重复。
"""
from __future__ import annotations

import asyncio
import html
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from ccp.db import Database
from ccp.services.personas_v112 import FINAL_PERSONAS
from ccp.services.shift_roles import (
    NOTICE_TEXTS,
    ROLE_BY_ID,
    SHIFT_ROLES,
    ShiftManager,
    next_boundary,
    notice_content_of,
    notice_text,
    role_for_time,
    switch_text,
)
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


class FakeAdapter:
    """假协议端：持久化公告，供 _get_group_notice 逐字读回。"""

    def __init__(
        self,
        *,
        fail_profile: bool = False,
        fail_notice: bool = False,
        fail_readback: bool = False,
        notice_mismatch: bool = False,
        profile_noop: bool = True,
    ) -> None:
        self.calls: list[dict] = []
        self.notices: dict[str, str] = {}
        self.fail_profile = fail_profile
        self.fail_notice = fail_notice
        self.fail_readback = fail_readback
        self.notice_mismatch = notice_mismatch
        # 默认模拟 SnowLuma 2.4.2：set_qq_profile 返回 ok，但昵称不生效。
        self.profile_noop = profile_noop
        self.login_nickname = "小梦"

    async def invoke(self, action, bot, args, *, command_id=None):
        self.calls.append({"action": action, "args": dict(args)})
        if action == "set_qq_profile":
            if self.fail_profile:
                raise RuntimeError("profile_failed")
            if not self.profile_noop:
                self.login_nickname = str(args.get("nickname") or "")
            return {"status": "ok", "retcode": 0, "data": {}}
        if action == "get_login_info":
            return {
                "status": "ok",
                "retcode": 0,
                "data": {"user_id": 10001, "nickname": self.login_nickname},
            }
        if action == "_send_group_notice":
            if self.fail_notice:
                raise RuntimeError("notice_failed")
            group = str(args.get("group_id"))
            self.notices[group] = str(args.get("content") or "")
            return {"status": "ok", "retcode": 0, "data": {"notice_id": 1}}
        if action == "_get_group_notice":
            if self.fail_readback:
                raise RuntimeError("readback_failed")
            group = str(args.get("group_id"))
            content = self.notices.get(group, "")
            if self.notice_mismatch:
                content = content + "x"
            return {
                "status": "ok",
                "retcode": 0,
                "data": [
                    {
                        "notice_id": 1,
                        "publish_time": 1,
                        "content": content,
                        "message": {"text": content},
                    }
                ],
            }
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


async def _make_manager(
    tmp_path,
    *,
    now: datetime,
    groups=(111,),
    fail_profile=False,
    fail_notice=False,
    fail_readback=False,
    notice_mismatch=False,
):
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
    adapter = FakeAdapter(
        fail_profile=fail_profile,
        fail_notice=fail_notice,
        fail_readback=fail_readback,
        notice_mismatch=notice_mismatch,
    )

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


@pytest.mark.parametrize(
    ("when", "role_id"),
    [
        (datetime(2026, 11, 22, 0, 0), "xiaofen"),
        (datetime(2026, 11, 22, 5, 59), "xiaofen"),
        (datetime(2026, 11, 22, 11, 59), "xiaofen"),
        (datetime(2026, 11, 22, 12, 0), "xiaomeng"),
        (datetime(2026, 11, 22, 17, 59), "xiaomeng"),
        (datetime(2026, 11, 22, 23, 59), "xiaomeng"),
        (datetime(2026, 11, 23, 0, 0), "xiaofen"),
    ],
)
def test_two_shift_boundaries_before_and_at(when, role_id):
    assert role_for_time(when).role_id == role_id


def test_next_boundary_strictly_after_now():
    assert next_boundary(datetime(2026, 11, 22, 5, 59)) == datetime(2026, 11, 22, 12, 0)
    assert next_boundary(datetime(2026, 11, 22, 11, 59)) == datetime(2026, 11, 22, 12, 0)
    assert next_boundary(datetime(2026, 11, 22, 12, 0)) == datetime(2026, 11, 23, 0, 0)
    assert next_boundary(datetime(2026, 11, 22, 23, 59)) == datetime(2026, 11, 23, 0, 0)
    assert next_boundary(datetime(2026, 11, 23, 0, 0)) == datetime(2026, 11, 23, 12, 0)


def test_notice_content_of_parses_napcat_shapes():
    text = NOTICE_TEXTS["xiaomeng"]
    assert notice_content_of(
        {"status": "ok", "data": [{"notice_id": 1, "publish_time": 2, "content": text}]}
    ) == text
    assert notice_content_of(
        {"status": "ok", "data": [{"notice_id": 1, "message": {"text": text}}]}
    ) == text
    assert notice_content_of(
        {"status": "ok", "data": {"content": text, "type": 1}}
    ) == text
    assert notice_content_of(
        {"status": "ok", "data": [{"notice_id": 1, "content": "旧"}, {"notice_id": 2, "publish_time": 2, "content": text}]}
    ) == text


def test_notice_content_of_real_snowluma_hex_and_html():
    body = NOTICE_TEXTS["xiaofen"]
    encoded = (
        html.escape(body, quote=False)
        .replace(" ", "&nbsp;")
        .replace("\n", "&#10;")
    )
    response = {
        "status": "ok",
        "retcode": 0,
        "data": [
            {
                "notice_id": "4cc8a73a000000008a07036b636e0e00",
                "publish_time": 1795360650,
                "message": {"text": encoded},
                "type": 6,
                "pinned": 1,
            }
        ],
    }
    assert notice_content_of(response) == body


def test_notice_content_of_mixed_notice_ids_does_not_crash():
    response = {
        "status": "ok",
        "data": [
            {
                "notice_id": "4cc8a73a000000008a07036b636e0e00",
                "publish_time": 10,
                "message": {"text": "旧公告"},
            },
            {
                "notice_id": 7,
                "publish_time": 11,
                "message": {"text": "新公告"},
            },
        ],
    }
    assert notice_content_of(response) == "新公告"


def test_switch_and_notice_texts_exact():
    expected = {
        "xiaomeng": "小梦上线，有事直接说。",
        "xiaofen": "小粉在，白天我守着。",
    }
    lengths = {"xiaomeng": 11, "xiaofen": 10}
    assert {role.role_id for role in SHIFT_ROLES} == set(expected)
    assert set(ROLE_BY_ID) == set(expected)
    for role in SHIFT_ROLES:
        assert switch_text(role) == expected[role.role_id]
        assert len(switch_text(role)) == lengths[role.role_id]
        assert len(switch_text(role)) <= 50
        assert notice_text(role) == NOTICE_TEXTS[role.role_id]
        assert notice_text(role).startswith(f"【值班】{role.name} · {role.shift_label}")
        assert "\n" in notice_text(role)


def test_notice_texts_match_spec_lines():
    assert NOTICE_TEXTS["xiaomeng"] == (
        "【值班】小梦 · 日班 12:00–24:00\n"
        "职责：陪聊、接技术梗、答疑，记住群里的人和事。"
    )
    assert NOTICE_TEXTS["xiaofen"] == (
        "【值班】小粉 · 夜班 00:00–12:00\n"
        "职责：白天陪聊、接住情绪，记住你说过的事。"
    )


async def test_two_boundaries_each_once_in_order(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 11, 59)
    )
    await _seed_state(writer, "xiaofen")
    try:
        assert (await manager.tick())["changed"] is False
        assert adapter.calls == []

        expected_order = [
            "set_qq_profile",
            "get_login_info",
            "set_group_card",
            "message.send",
        ]
        cases = [
            (datetime(2026, 11, 22, 12, 0), "xiaomeng", "小梦"),
            (datetime(2026, 11, 23, 0, 0), "xiaofen", "小粉"),
            (datetime(2026, 11, 23, 12, 0), "xiaomeng", "小梦"),
        ]
        for when, role_id, name in cases:
            adapter.calls.clear()
            clock["now"] = when
            result = await manager.tick()
            assert result["role_id"] == role_id
            assert result["changed"] is True
            assert result["notify"] is True
            assert result["notice_ok"] is None
            assert result["notices_sent"] == 0
            assert result["notices_readback_ok"] == 0
            assert result["notice_readback_ok"] is None
            assert result["notice_readback"] == []
            assert result["messages_sent"] == 1
            assert adapter.actions() == expected_order
            assert adapter.calls[0]["args"]["nickname"] == name
            assert adapter.calls[1]["args"] == {}
            assert adapter.calls[2]["args"] == {
                "group_id": 111,
                "user_id": 10001,
                "card": name,
            }
            assert adapter.calls[3]["args"] == {
                "session_id": "qq:group:111",
                "text": switch_text(ROLE_BY_ID[role_id]),
            }
            assert (await _state(db))["last_role_id"] == role_id
    finally:
        await writer.stop()


async def test_restart_same_role_no_repeat(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 13, 5)
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.tick()
        assert result["changed"] is False
        assert result["reason"] == "same_role"
        assert adapter.calls == []
    finally:
        await writer.stop()


async def test_startup_different_role_notifies_without_notice(tmp_path):
    """停机跨过换班点：启动时补昵称/名片/招呼，但不写群公告。"""
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 12, 5)
    )
    await _seed_state(writer, "xiaofen")
    try:
        result = await manager.tick()
        assert result["role_id"] == "xiaomeng"
        assert result["notify"] is True
        assert result["messages_sent"] == 1
        assert result["notices_sent"] == 0
        assert result["notice_ok"] is None
        assert adapter.actions() == [
            "set_qq_profile",
            "get_login_info",
            "set_group_card",
            "message.send",
        ]
        assert adapter.calls[3]["args"]["text"] == "小梦上线，有事直接说。"
        assert (await _state(db))["last_role_id"] == "xiaomeng"
    finally:
        await writer.stop()


async def test_profile_noop_readback_warns_without_blocking(tmp_path):
    """SnowLuma 2.4.2：set 返回 ok 但昵称仍是小梦；只 warning，不阻断换班。"""
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 12, 5)
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.switch_to("xiaofen", notify=False)
        assert result["changed"] is True
        assert result["profile_ok"] is False
        assert result["profile_readback"] == "小梦"
        assert "profile_readback:小梦!=小粉" in result["warnings"]
        assert not any(error.startswith("profile_readback") for error in result["errors"])
        assert result["cards_ok"] == 1
        assert result["messages_sent"] == 0
    finally:
        await writer.stop()


async def test_profile_failure_still_notifies(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 11, 59), fail_profile=True
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.tick()
        assert result["role_id"] == "xiaofen"
        assert result["profile_ok"] is False
        assert result["messages_sent"] == 1
        assert result["notices_sent"] == 0
        assert result["notice_ok"] is None
        assert "_send_group_notice" not in adapter.actions()
        assert "message.send" in adapter.actions()
        assert "set_qq_profile:RuntimeError" in result["errors"]
    finally:
        await writer.stop()


async def test_switch_writes_no_group_notice(tmp_path):
    """两班换班不写公告：即使公告接口会失败，也不应被调用，招呼照发。"""
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 11, 59), fail_notice=True
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.tick()
        assert result["role_id"] == "xiaofen"
        assert result["notices_sent"] == 0
        assert result["notice_ok"] is None
        assert result["messages_sent"] == 1
        assert "_send_group_notice" not in adapter.actions()
        assert "_get_group_notice" not in adapter.actions()
        assert not any(
            error.startswith(("_send_group_notice:", "_get_group_notice:"))
            for error in result["errors"]
        )
    finally:
        await writer.stop()


async def test_switch_notice_readback_is_empty(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 11, 59), notice_mismatch=True
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.tick()
        assert result["notices_sent"] == 0
        assert result["notices_readback_ok"] == 0
        assert result["notice_ok"] is None
        assert result["notice_readback"] == []
        assert result["messages_sent"] == 1
    finally:
        await writer.stop()


async def test_only_whitelist_groups_are_touched(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 11, 59), groups=(111, 222)
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.tick()
        assert result["groups"] == ["111", "222"]
        group_calls = [
            c
            for c in adapter.calls
            if c["action"] in {"set_group_card", "message.send"}
        ]
        assert group_calls
        targets = {
            str(c["args"].get("group_id") or c["args"].get("session_id") or "").split(":")[-1]
            for c in group_calls
        }
        assert targets == {"111", "222"}
        assert not any("333" in json.dumps(c["args"], ensure_ascii=False) for c in adapter.calls)
    finally:
        await writer.stop()


async def test_role_table_notify_false_sends_nothing(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 11, 59)
    )
    await _seed_state(writer, "xiaomeng")
    await writer.sql("UPDATE personas SET notify=0, nickname='粉粉' WHERE role_id='xiaofen'")
    try:
        result = await manager.tick()
        assert result["role_id"] == "xiaofen"
        assert result["notify"] is False
        assert result["messages_sent"] == 0
        assert result["notices_sent"] == 0
        assert result["notice_ok"] is None
        assert adapter.actions() == ["set_qq_profile", "get_login_info", "set_group_card"]
        assert adapter.calls[0]["args"]["nickname"] == "粉粉"
    finally:
        await writer.stop()


async def test_manual_switch_notify_false_and_idempotent(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 12, 5)
    )
    await _seed_state(writer, "xiaomeng")
    try:
        result = await manager.switch_to("xiaofen", notify=False)
        assert result["changed"] is True
        assert result["messages_sent"] == 0
        assert result["notices_sent"] == 0
        assert result["notice_ok"] is None
        assert adapter.actions() == ["set_qq_profile", "get_login_info", "set_group_card"]
        assert (await _state(db))["last_role_id"] == "xiaofen"

        adapter.calls.clear()
        again = await manager.switch_to("xiaofen", notify=True)
        assert again["changed"] is False
        assert adapter.calls == []
        with pytest.raises(KeyError):
            await manager.switch_to("xiaozao", notify=False)
        with pytest.raises(KeyError):
            await manager.switch_to("alan", notify=False)
    finally:
        await writer.stop()


async def test_roles_are_seeded_with_two_final_personas(tmp_path):
    db = Database(tmp_path / "roles.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    rows = await db.query(
        "SELECT role_id,name,nickname,group_card,notify,shift_start,shift_end,shift_label,persona"
        " FROM personas WHERE role_id IN ('xiaomeng','xiaofen')"
        " ORDER BY role_id"
    )
    assert {row["role_id"] for row in rows} == {"xiaomeng", "xiaofen"}
    by_id = {row["role_id"]: row for row in rows}
    expected_meta = {
        "xiaomeng": ("小梦", "12:00", "24:00", "日班"),
        "xiaofen": ("小粉", "00:00", "12:00", "夜班"),
    }
    # 调度口径只认代码里的两班表；personas 表的 shift_* 是 v1.1.2 遗留列。
    assert {
        role.role_id: (role.name, role.shift_start, role.shift_end, role.shift_label)
        for role in SHIFT_ROLES
    } == expected_meta
    for role_id, (name, _start, _end, _label) in expected_meta.items():
        row = by_id[role_id]
        assert row["name"] == name
        assert row["nickname"] == name
        assert row["group_card"] == name
        assert row["notify"] == 1
        assert row["persona"] == FINAL_PERSONAS[role_id]
    assert {role.role_id for role in SHIFT_ROLES} == set(expected_meta)
    assert {role.role_id for role in SHIFT_ROLES} == {"xiaomeng", "xiaofen"}
    view = await db.query(
        "SELECT role_id FROM persona_roles"
        " WHERE role_id IN ('xiaomeng','xiaofen') ORDER BY role_id"
    )
    assert [row["role_id"] for row in view] == ["xiaofen", "xiaomeng"]


async def test_personas_table_shift_columns_match_two_shift_table(tmp_path):
    """personas 表班次列必须与 SHIFT_ROLES 两班表一致。

    该列被 GET /api/personas 直接返回，而 GET /api/roles/state 用 SHIFT_ROLES；
    roles_v140.sql 在 roles_v112 之后校正 shift_*，两边必须一致。
    """
    db = Database(tmp_path / "legacy-shift.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    for role in SHIFT_ROLES:
        row = await db.query_one(
            "SELECT shift_start, shift_end, shift_label FROM personas WHERE role_id = ?",
            [role.role_id],
        ) or {}
        assert (
            row.get("shift_start"),
            row.get("shift_end"),
            row.get("shift_label"),
        ) == (role.shift_start, role.shift_end, role.shift_label)


async def test_migration_is_idempotent_and_keeps_manual_persona(tmp_path):
    db = Database(tmp_path / "idem.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    await asyncio.to_thread(db.migrate)
    row = await db.query_one("SELECT persona FROM personas WHERE role_id='xiaomeng'")
    assert row["persona"] == FINAL_PERSONAS["xiaomeng"]

    conn = db.connect_write()
    try:
        conn.execute(
            "UPDATE personas SET persona='人工改过，不要动' WHERE role_id='xiaomeng'"
        )
        conn.commit()
    finally:
        conn.close()
    await asyncio.to_thread(db.migrate)
    row = await db.query_one("SELECT persona FROM personas WHERE role_id='xiaomeng'")
    assert row["persona"] == "人工改过，不要动"


async def test_v140_migration_preserves_manual_persona_from_old_shift(tmp_path):
    """从 v1.1.2 旧班次升级时，只改 shift_*，人工 persona 不能被覆盖。"""
    db = Database(tmp_path / "upgrade.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    conn = db.connect_write()
    try:
        conn.execute(
            "UPDATE personas SET persona='小梦人工稿', shift_start='18:00',"
            " shift_end='24:00', shift_label='晚班' WHERE role_id='xiaomeng'"
        )
        conn.execute(
            "UPDATE personas SET persona='小粉人工稿', shift_start='00:00',"
            " shift_end='06:00', shift_label='夜班' WHERE role_id='xiaofen'"
        )
        conn.commit()
    finally:
        conn.close()

    await asyncio.to_thread(db.migrate)
    rows = await db.query(
        "SELECT role_id, persona, shift_start, shift_end, shift_label FROM personas"
        " WHERE role_id IN ('xiaomeng','xiaofen') ORDER BY role_id"
    )
    by_id = {row["role_id"]: row for row in rows}
    assert by_id["xiaomeng"]["persona"] == "小梦人工稿"
    assert by_id["xiaofen"]["persona"] == "小粉人工稿"
    assert (
        by_id["xiaomeng"]["shift_start"],
        by_id["xiaomeng"]["shift_end"],
        by_id["xiaomeng"]["shift_label"],
    ) == ("12:00", "24:00", "日班")
    assert (
        by_id["xiaofen"]["shift_start"],
        by_id["xiaofen"]["shift_end"],
        by_id["xiaofen"]["shift_label"],
    ) == ("00:00", "12:00", "夜班")
