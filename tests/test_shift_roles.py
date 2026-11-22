"""v1.1.2 四班倒：边界、顺序、公告读回、幂等、白名单、notify=false。"""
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
        (datetime(2026, 11, 22, 5, 59), "xiaofen"),
        (datetime(2026, 11, 22, 6, 0), "xiaozao"),
        (datetime(2026, 11, 22, 11, 59), "xiaozao"),
        (datetime(2026, 11, 22, 12, 0), "xiaolv"),
        (datetime(2026, 11, 22, 17, 59), "xiaolv"),
        (datetime(2026, 11, 22, 18, 0), "xiaomeng"),
        (datetime(2026, 11, 22, 23, 59), "xiaomeng"),
        (datetime(2026, 11, 23, 0, 0), "xiaofen"),
    ],
)
def test_four_boundaries_before_and_at(when, role_id):
    assert role_for_time(when).role_id == role_id


def test_next_boundary_strictly_after_now():
    assert next_boundary(datetime(2026, 11, 22, 5, 59)) == datetime(2026, 11, 22, 6, 0)
    assert next_boundary(datetime(2026, 11, 22, 6, 0)) == datetime(2026, 11, 22, 12, 0)
    assert next_boundary(datetime(2026, 11, 22, 11, 59)) == datetime(2026, 11, 22, 12, 0)
    assert next_boundary(datetime(2026, 11, 22, 17, 59)) == datetime(2026, 11, 22, 18, 0)
    assert next_boundary(datetime(2026, 11, 22, 23, 59)) == datetime(2026, 11, 23, 0, 0)
    assert next_boundary(datetime(2026, 11, 23, 0, 0)) == datetime(2026, 11, 23, 6, 0)


def test_notice_content_of_parses_napcat_shapes():
    text = NOTICE_TEXTS["xiaozao"]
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
        "xiaozao": "换班，我是小早，早班06:00-12:00，抽塔罗、看星盘、陪你聊。有事@我。",
        "xiaolv": "换班，我是小绿，中班12:00-18:00，解卦、排盘、答疑。有事@我。",
        "xiaomeng": "换班，我是小梦，晚班18:00-24:00，陪聊、接技术梗、记群里的事。有事@我。",
        "xiaofen": "换班，我是小粉，夜班00:00-06:00，夜里陪你说话。有事@我。",
    }
    lengths = {"xiaozao": 39, "xiaolv": 36, "xiaomeng": 41, "xiaofen": 34}
    assert {role.role_id for role in SHIFT_ROLES} == set(expected)
    assert set(ROLE_BY_ID) == set(expected)
    for role in SHIFT_ROLES:
        assert switch_text(role) == expected[role.role_id]
        assert len(switch_text(role)) == lengths[role.role_id]
        assert len(switch_text(role)) <= 50
        assert notice_text(role) == NOTICE_TEXTS[role.role_id]
        assert notice_text(role).startswith(f"【当前班次】{role.name} · {role.shift_label}")
        assert "\n" in notice_text(role)


def test_notice_texts_match_spec_lines():
    assert NOTICE_TEXTS["xiaozao"] == (
        "【当前班次】小早 · 早班 06:00–12:00\n"
        "职责：抽塔罗、看星盘、给现实建议，陪早起的人说话。\n"
        "风格：轻、慢、带点狡黠；牌面说话，最后给一句能做的事。\n"
        "下一班：小绿 12:00 接班。"
    )
    assert NOTICE_TEXTS["xiaolv"] == (
        "【当前班次】小绿 · 中班 12:00–18:00\n"
        "职责：解卦、排八字、看流年，回答群里的问题。\n"
        "风格：江湖先生，先看相再排盘，断语留余地，信不信在你。\n"
        "下一班：小梦 18:00 接班。"
    )
    assert NOTICE_TEXTS["xiaomeng"] == (
        "【当前班次】小梦 · 晚班 18:00–24:00\n"
        "职责：陪聊、接技术梗、答疑，记住群里的人和事。\n"
        "风格：深夜电台，慢一点、软一点；先接情绪，再给一句能做的事。\n"
        "下一班：小粉 00:00 接班。"
    )
    assert NOTICE_TEXTS["xiaofen"] == (
        "【当前班次】小粉 · 夜班 00:00–06:00\n"
        "职责：夜里陪聊、接住情绪，记住你说过的事。\n"
        "风格：深夜电台，慢一点、软一点；群里点到为止，私聊按你的程度走。\n"
        "下一班：小早 06:00 接班。"
    )


async def test_four_boundaries_each_once_in_order(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 5, 59)
    )
    await _seed_state(writer, "xiaofen")
    try:
        assert (await manager.tick())["changed"] is False
        assert adapter.calls == []

        expected_order = [
            "set_qq_profile",
            "get_login_info",
            "set_group_card",
            "_send_group_notice",
            "_get_group_notice",
            "message.send",
        ]
        cases = [
            (datetime(2026, 11, 22, 6, 0), "xiaozao", "小早"),
            (datetime(2026, 11, 22, 12, 0), "xiaolv", "小绿"),
            (datetime(2026, 11, 22, 18, 0), "xiaomeng", "小梦"),
            (datetime(2026, 11, 23, 0, 0), "xiaofen", "小粉"),
        ]
        for when, role_id, name in cases:
            adapter.calls.clear()
            clock["now"] = when
            result = await manager.tick()
            assert result["role_id"] == role_id
            assert result["changed"] is True
            assert result["notify"] is True
            assert result["notice_ok"] is True
            assert result["notices_sent"] == 1
            assert result["notices_readback_ok"] == 1
            assert result["notice_readback_ok"] is True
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
                "group_id": 111,
                "content": NOTICE_TEXTS[role_id],
                "type": 1,
                "pinned": 1,
            }
            assert adapter.calls[4]["args"] == {"group_id": 111}
            assert adapter.calls[5]["args"] == {
                "session_id": "qq:group:111",
                "text": switch_text(ROLE_BY_ID[role_id]),
            }
            readback = result["notice_readback"][0]
            assert readback["equal"] is True
            assert readback["expected"] == NOTICE_TEXTS[role_id]
            assert readback["actual"] == NOTICE_TEXTS[role_id]
            assert readback["raw"].get("data")
            assert (await _state(db))["last_role_id"] == role_id
    finally:
        await writer.stop()


async def test_restart_same_role_no_repeat(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 6, 5)
    )
    await _seed_state(writer, "xiaozao")
    try:
        result = await manager.tick()
        assert result["changed"] is False
        assert result["reason"] == "same_role"
        assert adapter.calls == []
    finally:
        await writer.stop()


async def test_startup_different_role_notifies_and_posts_notice(tmp_path):
    """停机跨过换班点：启动时补昵称/名片/公告/通知。"""
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 18, 5)
    )
    await _seed_state(writer, "xiaozao")
    try:
        result = await manager.tick()
        assert result["role_id"] == "xiaomeng"
        assert result["notify"] is True
        assert result["messages_sent"] == 1
        assert result["notice_ok"] is True
        assert adapter.actions() == [
            "set_qq_profile",
            "get_login_info",
            "set_group_card",
            "_send_group_notice",
            "_get_group_notice",
            "message.send",
        ]
        assert adapter.calls[5]["args"]["text"] == (
            "换班，我是小梦，晚班18:00-24:00，陪聊、接技术梗、记群里的事。有事@我。"
        )
        assert (await _state(db))["last_role_id"] == "xiaomeng"
    finally:
        await writer.stop()


async def test_profile_noop_readback_warns_without_blocking(tmp_path):
    """SnowLuma 2.4.2：set 返回 ok 但昵称仍是小梦；只 warning，不阻断换班。"""
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 6, 5)
    )
    await _seed_state(writer, "xiaofen")
    try:
        result = await manager.switch_to("xiaozao", notify=False)
        assert result["changed"] is True
        assert result["profile_ok"] is False
        assert result["profile_readback"] == "小梦"
        assert "profile_readback:小梦!=小早" in result["warnings"]
        assert not any(error.startswith("profile_readback") for error in result["errors"])
        assert result["cards_ok"] == 1
    finally:
        await writer.stop()


async def test_profile_failure_still_notifies_and_posts_notice(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 5, 59), fail_profile=True
    )
    await _seed_state(writer, "xiaofen")
    try:
        await manager.tick()
        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 22, 6, 0)
        result = await manager.tick()
        assert result["profile_ok"] is False
        assert result["messages_sent"] == 1
        assert result["notice_ok"] is True
        assert "_send_group_notice" in adapter.actions()
        assert "message.send" in adapter.actions()
        assert "set_qq_profile:RuntimeError" in result["errors"]
    finally:
        await writer.stop()


async def test_notice_failure_sets_false_but_still_sends_message(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 5, 59), fail_notice=True
    )
    await _seed_state(writer, "xiaofen")
    try:
        await manager.tick()
        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 22, 6, 0)
        result = await manager.tick()
        assert result["notice_ok"] is False
        assert result["notices_sent"] == 0
        assert result["messages_sent"] == 1
        assert "message.send" in adapter.actions()
        assert any(error.startswith("_send_group_notice:") for error in result["errors"])
    finally:
        await writer.stop()


async def test_notice_readback_mismatch_sets_false(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 5, 59), notice_mismatch=True
    )
    await _seed_state(writer, "xiaofen")
    try:
        await manager.tick()
        clock["now"] = datetime(2026, 11, 22, 6, 0)
        result = await manager.tick()
        assert result["notices_sent"] == 1
        assert result["notices_readback_ok"] == 0
        assert result["notice_ok"] is False
        assert result["notice_readback"][0]["equal"] is False
        assert "_get_group_notice:111:mismatch" in result["errors"]
        assert result["messages_sent"] == 1
    finally:
        await writer.stop()


async def test_only_whitelist_groups_are_touched(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 5, 59), groups=(111, 984074316)
    )
    await _seed_state(writer, "xiaofen")
    try:
        await manager.tick()
        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 22, 6, 0)
        result = await manager.tick()
        assert result["groups"] == ["111", "984074316"]
        group_calls = [
            c
            for c in adapter.calls
            if c["action"] in {"set_group_card", "_send_group_notice", "message.send"}
        ]
        assert group_calls
        targets = {
            str(c["args"].get("group_id") or c["args"].get("session_id") or "").split(":")[-1]
            for c in group_calls
        }
        assert targets == {"111", "984074316"}
        assert not any("222" in json.dumps(c["args"], ensure_ascii=False) for c in adapter.calls)
    finally:
        await writer.stop()


async def test_role_table_notify_false_sends_nothing(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 5, 59)
    )
    await _seed_state(writer, "xiaofen")
    await writer.sql("UPDATE personas SET notify=0, nickname='早早' WHERE role_id='xiaozao'")
    try:
        await manager.tick()
        adapter.calls.clear()
        clock["now"] = datetime(2026, 11, 22, 6, 0)
        result = await manager.tick()
        assert result["notify"] is False
        assert result["messages_sent"] == 0
        assert result["notices_sent"] == 0
        assert result["notice_ok"] is None
        assert adapter.actions() == ["set_qq_profile", "get_login_info", "set_group_card"]
        assert adapter.calls[0]["args"]["nickname"] == "早早"
    finally:
        await writer.stop()


async def test_manual_switch_notify_false_and_idempotent(tmp_path):
    manager, adapter, db, writer, clock = await _make_manager(
        tmp_path, now=datetime(2026, 11, 22, 6, 5)
    )
    await _seed_state(writer, "xiaozao")
    try:
        result = await manager.switch_to("xiaolv", notify=False)
        assert result["changed"] is True
        assert result["messages_sent"] == 0
        assert result["notices_sent"] == 0
        assert result["notice_ok"] is None
        assert adapter.actions() == ["set_qq_profile", "get_login_info", "set_group_card"]
        assert (await _state(db))["last_role_id"] == "xiaolv"

        adapter.calls.clear()
        again = await manager.switch_to("xiaolv", notify=True)
        assert again["changed"] is False
        assert adapter.calls == []
        with pytest.raises(KeyError):
            await manager.switch_to("alan", notify=False)
    finally:
        await writer.stop()


async def test_roles_are_seeded_with_four_final_personas(tmp_path):
    db = Database(tmp_path / "roles.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    rows = await db.query(
        "SELECT role_id,name,nickname,group_card,notify,shift_start,shift_end,shift_label,persona"
        " FROM personas WHERE role_id IN ('xiaozao','xiaolv','xiaomeng','xiaofen')"
        " ORDER BY role_id"
    )
    assert {row["role_id"] for row in rows} == {"xiaozao", "xiaolv", "xiaomeng", "xiaofen"}
    by_id = {row["role_id"]: row for row in rows}
    expected_meta = {
        "xiaozao": ("小早", "06:00", "12:00", "早班"),
        "xiaolv": ("小绿", "12:00", "18:00", "中班"),
        "xiaomeng": ("小梦", "18:00", "24:00", "晚班"),
        "xiaofen": ("小粉", "00:00", "06:00", "夜班"),
    }
    for role_id, (name, start, end, label) in expected_meta.items():
        row = by_id[role_id]
        assert row["name"] == name
        assert row["nickname"] == name
        assert row["group_card"] == name
        assert row["notify"] == 1
        assert (row["shift_start"], row["shift_end"], row["shift_label"]) == (start, end, label)
        assert row["persona"] == FINAL_PERSONAS[role_id]
    assert {role.role_id for role in SHIFT_ROLES} == set(expected_meta)
    view = await db.query("SELECT role_id FROM persona_roles ORDER BY role_id")
    assert [row["role_id"] for row in view] == ["xiaofen", "xiaolv", "xiaomeng", "xiaozao"]


async def test_migration_is_idempotent_and_keeps_manual_persona(tmp_path):
    db = Database(tmp_path / "idem.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    await asyncio.to_thread(db.migrate)
    row = await db.query_one("SELECT persona FROM personas WHERE role_id='xiaozao'")
    assert row["persona"] == FINAL_PERSONAS["xiaozao"]

    conn = db.connect_write()
    try:
        conn.execute(
            "UPDATE personas SET persona='人工改过，不要动' WHERE role_id='xiaozao'"
        )
        conn.commit()
    finally:
        conn.close()
    await asyncio.to_thread(db.migrate)
    row = await db.query_one("SELECT persona FROM personas WHERE role_id='xiaozao'")
    assert row["persona"] == "人工改过，不要动"
