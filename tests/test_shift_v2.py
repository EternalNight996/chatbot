"""v1.5.1 班次模型 v2：AC-S1~S5 + AC-S7 后端。"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccp.adapters.official import OfficialAdapter
from ccp.api.app import create_app
from ccp.config import Settings
from ccp.db import Database
from ccp.services.qq_accounts import QqAccounts
from ccp.services.shift_v2 import (
    BotShiftScheduler,
    ShiftTickResult,
    coverage_for_account,
    is_active_at,
    normalize_shift,
    shift_segments,
    windows_overlap,
)
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    async def noop(self, *args, **kwargs):
        return None

    async def noop_tick(self, now=None):
        return ShiftTickResult(0, 0, 0, 0, [])

    monkeypatch.setattr(OfficialAdapter, "start", noop)
    monkeypatch.setattr(OfficialAdapter, "stop", noop)
    monkeypatch.setattr(QqAccounts, "inject", noop)
    monkeypatch.setattr(BotShiftScheduler, "tick", noop_tick)
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "shift-v2.db",
        mock=False,
        onebot_url="",
        provider="external",
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, app


def create_shift_bot(
    client: TestClient,
    *,
    name: str,
    account: str,
    shift_id: str = "",
    shift_start: str = "",
    shift_end: str = "",
    shift_label: str = "",
    transport: str = "onebot",
):
    config: dict = {"driver_auto": False, "groups": [111]}
    if transport == "official":
        config["app_id"] = account
        config["app_secret"] = "secret-" + account
    else:
        config["self_id"] = account
        config["uin"] = account
    payload = {
        "platform": "qq",
        "name": name,
        "transport": transport,
        "mode": "dream" if transport == "onebot" else "official",
        "config": config,
        "shift_id": shift_id,
        "shift_start": shift_start,
        "shift_end": shift_end,
        "shift_label": shift_label,
    }
    return client.post("/api/bots", json=payload)


def bots_of(client: TestClient) -> list[dict]:
    return client.get("/api/fleet/bots").json()["items"]


def test_shift_window_unit_math():
    day = normalize_shift(shift_id="day")
    night = normalize_shift(shift_id="night")
    assert day["segments"] == [(720, 1440)]
    assert night["segments"] == [(0, 720)]
    assert not windows_overlap(day, night)
    assert shift_segments(22 * 60, 2 * 60) == [(1320, 1440), (0, 120)]
    assert windows_overlap(
        normalize_shift(shift_id="custom", shift_start="23:00", shift_end="01:00"),
        normalize_shift(shift_id="custom", shift_start="00:30", shift_end="02:00"),
    )


def test_default_shift_is_24h_full_day():
    d = normalize_shift()
    assert d["shift_id"] == "custom"
    assert d["shift_start"] == "00:00"
    assert d["shift_end"] == "24:00"
    assert d["shift_label"] == "全日制"
    assert d["segments"] == [(0, 1440)]


def test_ac_s1_same_account_day_and_night(env):
    client, app = env
    day = create_shift_bot(client, name="小梦", account="10001", shift_id="day")
    night = create_shift_bot(client, name="小粉", account="10001", shift_id="night")
    assert day.status_code == 201, day.text
    assert night.status_code == 201, night.text
    rows = [b for b in bots_of(client) if b["config"].get("self_id") == "10001"]
    assert len(rows) == 2
    assert {row["shift_id"] for row in rows} == {"day", "night"}
    assert len({row["persona_role_id"] for row in rows}) == 2

    conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
    try:
        states = conn.execute(
            "SELECT bot_id, last_shift_id FROM role_switch_state"
            " WHERE bot_id IS NOT NULL ORDER BY bot_id"
        ).fetchall()
        assert len(states) == 2
        assert {row[1] for row in states} == {"day", "night"}
        personas = conn.execute(
            "SELECT COUNT(*) FROM personas WHERE bot_id <> ''"
        ).fetchone()[0]
        assert personas == 2
    finally:
        conn.close()


def test_ac_s2_same_account_same_shift_409(env):
    client, app = env
    assert create_shift_bot(
        client, name="小梦", account="10001", shift_id="day"
    ).status_code == 201
    before = len(bots_of(client))
    conflict = create_shift_bot(client, name="小梦副本", account="10001", shift_id="day")
    assert conflict.status_code == 409, conflict.text
    body = conflict.json()
    assert body["code"] == "account_shift_conflict"
    assert body["account"] == "10001"
    assert body["shift_id"] == "day"
    assert body["existing_bot"]
    assert len(bots_of(client)) == before

    conn = sqlite3.connect(str(app.state.ctx.settings.db_path))
    try:
        rejected = conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action = 'bot.shift.reject'"
        ).fetchone()[0]
        assert rejected == 1
    finally:
        conn.close()


def test_ac_s3_different_accounts_same_shift(env):
    client, _app = env
    first = create_shift_bot(client, name="账号A", account="10001", shift_id="day")
    second = create_shift_bot(client, name="账号B", account="10002", shift_id="day")
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    rows = [b for b in bots_of(client) if b["shift_id"] == "day"]
    assert len(rows) == 2


def test_ac_s4_same_account_overlap_and_non_overlap(env):
    client, _app = env
    assert create_shift_bot(
        client, name="日班", account="10001", shift_id="day"
    ).status_code == 201
    overlap = create_shift_bot(
        client,
        name="午间",
        account="10001",
        shift_id="custom",
        shift_start="13:00",
        shift_end="15:00",
        shift_label="午班",
    )
    assert overlap.status_code == 409, overlap.text
    body = overlap.json()
    assert body["code"] == "shift_overlap"
    assert body["account"] == "10001"
    assert body["existing_bot"]

    non_overlap = create_shift_bot(
        client,
        name="凌晨",
        account="10001",
        shift_id="custom",
        shift_start="00:00",
        shift_end="06:00",
        shift_label="凌晨班",
    )
    assert non_overlap.status_code == 201, non_overlap.text


async def test_ac_s5_scheduler_activates_only_matching_shift(tmp_path):
    db = Database(tmp_path / "scheduler.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    emitted: list[dict] = []

    async def emit(events):
        emitted.extend(events)

    try:
        now = 1_700_000_000_000
        day = "bot_day"
        night = "bot_night"
        for bot_id, name, shift_id, start, end, label in (
            (day, "小梦", "day", "12:00", "24:00", "日班"),
            (night, "小粉", "night", "00:00", "12:00", "夜班"),
        ):
            await writer.sql(
                "INSERT INTO bots"
                " (id,name,platform,adapter,transport,status,config,created_at,updated_at,"
                "  shift_id,shift_start,shift_end,shift_label,shift_active)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
                [
                    bot_id,
                    name,
                    "qq",
                    "onebot",
                    "onebot",
                    "online",
                    "{}",
                    now,
                    now,
                    shift_id,
                    start,
                    end,
                    label,
                ],
            )
        scheduler = BotShiftScheduler(db, writer, emit=emit)
        first = await scheduler.tick(datetime(2026, 11, 22, 11, 59))
        rows = {
            row["id"]: row
            for row in await db.query("SELECT id, shift_active FROM bots")
        }
        assert rows[night]["shift_active"] == 1
        assert rows[day]["shift_active"] == 0
        assert first.activated == 1
        assert [event["kind"] for event in first.events] == ["bot.shift.activate"]

        second = await scheduler.tick(datetime(2026, 11, 22, 12, 0))
        rows = {
            row["id"]: row
            for row in await db.query("SELECT id, shift_active FROM bots")
        }
        assert rows[day]["shift_active"] == 1
        assert rows[night]["shift_active"] == 0
        assert second.activated == 1
        assert second.deactivated == 1
        kinds = {event["kind"] for event in second.events}
        assert kinds == {"bot.shift.activate", "bot.shift.deactivate"}

        audits = await db.query(
            "SELECT action, target FROM audit_log"
            " WHERE action LIKE 'bot.shift.%' ORDER BY id"
        )
        assert [item["action"] for item in audits] == [
            "bot.shift.activate",
            "bot.shift.activate",
            "bot.shift.deactivate",
        ]
        assert {event["kind"] for event in emitted} == {
            "bot.shift.activate",
            "bot.shift.deactivate",
        }
        role_switches = await db.query(
            "SELECT COUNT(*) AS n FROM events WHERE kind = 'role.switch'"
        )
        assert int(role_switches[0]["n"]) == 0
        personas = await db.query(
            "SELECT COUNT(*) AS n FROM personas WHERE bot_id <> ''"
        )
        assert int(personas[0]["n"]) == 0  # 调度器不写人设
    finally:
        await writer.stop()


def test_shift_and_coverage_api(env):
    client, _app = env
    day = create_shift_bot(client, name="日班", account="10001", shift_id="day").json()
    night = create_shift_bot(client, name="夜班", account="10001", shift_id="night").json()
    detail = client.get(f"/api/bots/{day['id']}/shift")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["shift_id"] == "day"
    assert payload["shift_start"] == "12:00"
    assert payload["shift_end"] == "24:00"
    assert payload["segments"] == [[720, 1440]]
    assert payload["next_change_at"] > 0

    coverage = client.get("/api/shifts/coverage", params={"account": "10001"})
    assert coverage.status_code == 200
    data = coverage.json()
    assert {item["bot_id"] for item in data["items"]} == {day["id"], night["id"]}
    assert data["coverage"] == [[0, 1440]]
    assert data["gaps"] == []
    assert data["overlaps"] == []
    assert data["minutes_covered"] == 1440

    missing = client.get("/api/shifts/coverage", params={"account": "99999"})
    assert missing.json()["gaps"] == [[0, 1440]]


def test_official_app_id_can_take_two_non_overlapping_shifts(env):
    client, _app = env
    day = create_shift_bot(
        client, name="官方日班", account="app-100", shift_id="day", transport="official"
    )
    night = create_shift_bot(
        client, name="官方夜班", account="app-100", shift_id="night", transport="official"
    )
    assert day.status_code == 201, day.text
    assert night.status_code == 201, night.text
    dup = create_shift_bot(
        client, name="官方日班重复", account="app-100", shift_id="day", transport="official"
    )
    assert dup.status_code == 409, dup.text
    assert dup.json()["code"] == "account_shift_conflict"
    assert dup.json()["account"] == "app-100"


def test_official_same_app_id_configure_both_shifts_and_route(env, monkeypatch):
    client, app = env
    day = create_shift_bot(
        client,
        name="官方配置日班",
        account="app-100",
        shift_id="day",
        shift_start="00:00",
        shift_end="12:00",
        transport="official",
    ).json()
    night = create_shift_bot(
        client,
        name="官方配置夜班",
        account="app-100",
        shift_id="night",
        shift_start="12:00",
        shift_end="24:00",
        transport="official",
    ).json()

    for bot in (day, night):
        configured = client.put(
            "/api/official/config",
            json={
                "bot_id": bot["id"],
                "app_id": "app-100",
                "secret": "secret-app-100",
                "sandbox": False,
            },
        )
        assert configured.status_code == 200, configured.text

    registry = app.state.ctx.official
    adapter = registry._adapters[day["id"]]
    assert adapter is registry._adapters[night["id"]]

    called: list[str] = []

    async def fake_invoke(action, bot, args, *, command_id=None):
        called.append(str(bot["id"]))
        return {"ok": True, "sent": 0}

    monkeypatch.setattr(adapter, "invoke", fake_invoke)
    clock = {"now": datetime(2026, 11, 22, 11, 59)}
    registry._now_fn = lambda: clock["now"]

    async def check_routing():
        await registry.invoke("message.send", day, {})
        with pytest.raises(RuntimeError, match="official_off_shift"):
            await registry.invoke("message.send", night, {})
        clock["now"] = datetime(2026, 11, 22, 12, 0)
        await registry.invoke("message.send", night, {})
        with pytest.raises(RuntimeError, match="official_off_shift"):
            await registry.invoke("message.send", day, {})

    asyncio.run(check_routing())
    assert called == [day["id"], night["id"]]


def test_official_configure_same_shift_and_overlap_409(env):
    client, _app = env
    day = create_shift_bot(
        client, name="官方日班基准", account="app-100", shift_id="day", transport="official"
    ).json()
    same = create_shift_bot(
        client, name="官方日班冲突", account="app-other", shift_id="day", transport="official"
    ).json()
    overlap = create_shift_bot(
        client,
        name="官方重叠",
        account="app-over",
        shift_id="custom",
        shift_start="06:00",
        shift_end="18:00",
        transport="official",
    ).json()

    conflict = client.put(
        "/api/official/config",
        json={
            "bot_id": same["id"],
            "app_id": "app-100",
            "secret": "secret-app-100",
            "sandbox": False,
        },
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["code"] == "account_shift_conflict"
    assert conflict.json()["account"] == "app-100"
    assert conflict.json()["shift_id"] == "day"
    assert conflict.json()["existing_bot"] == day["id"]

    overlapped = client.put(
        "/api/official/config",
        json={
            "bot_id": overlap["id"],
            "app_id": "app-100",
            "secret": "secret-app-100",
            "sandbox": False,
        },
    )
    assert overlapped.status_code == 409, overlapped.text
    assert overlapped.json()["code"] == "shift_overlap"
    assert overlapped.json()["account"] == "app-100"
    assert overlapped.json()["existing_bot"] == day["id"]


def test_shift_update_conflict_and_success(env):
    client, _app = env
    first = create_shift_bot(client, name="A", account="10001", shift_id="day").json()
    second = create_shift_bot(client, name="B", account="10001", shift_id="night").json()
    # 把 night 改成 day：同账号同班 -> 409（PUT 与 PATCH 同一契约）
    conflict = client.put(
        f"/api/bots/{second['id']}", json={"shift_id": "day"}
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["code"] == "account_shift_conflict"

    # 把 day 改成与夜班不重叠的自定义班次 -> 200 成功
    updated = client.patch(
        f"/api/bots/{first['id']}",
        json={
            "shift_id": "custom",
            "shift_start": "12:00",
            "shift_end": "18:00",
            "shift_label": "午班",
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["shift_id"] == "custom"
    assert updated.json()["shift_end"] == "18:00"

    # 只给 shift_id=day 时回到日班默认 12:00–24:00，不继承旧自定义时间。
    back = client.patch(f"/api/bots/{first['id']}", json={"shift_id": "day"})
    assert back.status_code == 200, back.text
    assert back.json()["shift_start"] == "12:00"
    assert back.json()["shift_end"] == "24:00"


def test_ac_s7_migrates_legacy_bots_one_shift_one_persona(tmp_path):
    db_path = tmp_path / "legacy.db"
    Database(db_path, SCHEMA).migrate()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        # 还原成 v1.4.0：全局 id=1 班次状态、personas 没有 bot_id。
        for index in (
            "uq_personas_bot",
            "idx_bots_shift",
            "idx_bots_shift_active",
            "uq_role_switch_state_bot",
        ):
            conn.execute(f"DROP INDEX IF EXISTS {index}")
        conn.execute("ALTER TABLE role_switch_state RENAME TO role_switch_state_v151")
        conn.execute(
            "CREATE TABLE role_switch_state ("
            " id INTEGER PRIMARY KEY CHECK (id = 1),"
            " last_role_id TEXT, last_switch_ts INTEGER)"
        )
        conn.execute(
            "INSERT INTO role_switch_state (id, last_role_id, last_switch_ts)"
            " VALUES (1, 'xiaomeng', 123)"
        )
        conn.execute("DROP TABLE role_switch_state_v151")
        conn.execute("ALTER TABLE personas DROP COLUMN bot_id")
        now = 1_700_000_000_000
        conn.execute(
            "INSERT INTO bots (id,name,platform,adapter,transport,status,config,description,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                "bot_legacy_day",
                "老日班",
                "qq",
                "onebot",
                "onebot",
                "online",
                json.dumps({"self_id": "10001", "role_id": "xiaomeng"}),
                "我是老日班的人设。",
                now,
                now,
            ],
        )
        conn.execute(
            "INSERT INTO bots (id,name,platform,adapter,transport,status,config,description,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                "bot_legacy_night",
                "老夜班",
                "qq",
                "onebot",
                "onebot",
                "online",
                json.dumps({"self_id": "10001", "role_id": "xiaofen"}),
                "我是老夜班的人设。",
                now + 1,
                now + 1,
            ],
        )
        conn.commit()
    finally:
        conn.close()

    Database(db_path, SCHEMA).migrate()
    Database(db_path, SCHEMA).migrate()  # 幂等

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        bots = [dict(row) for row in conn.execute(
            "SELECT id, shift_id, shift_start, shift_end, shift_label FROM bots"
            " ORDER BY created_at"
        )]
        assert [row["shift_id"] for row in bots] == ["day", "night"]
        assert all(row["shift_start"] and row["shift_end"] for row in bots)

        states = [dict(row) for row in conn.execute(
            "SELECT bot_id, last_shift_id FROM role_switch_state WHERE bot_id IS NOT NULL"
        )]
        assert len(states) == 2
        assert {row["bot_id"] for row in states} == {"bot_legacy_day", "bot_legacy_night"}

        personas = [dict(row) for row in conn.execute(
            "SELECT bot_id, role_id, persona FROM personas WHERE bot_id <> ''"
        )]
        assert len(personas) == 2
        by_bot = {row["bot_id"]: row for row in personas}
        assert by_bot["bot_legacy_day"]["persona"] == "我是老日班的人设。"
        assert by_bot["bot_legacy_night"]["persona"] == "我是老夜班的人设。"
        assert by_bot["bot_legacy_day"]["role_id"] != by_bot["bot_legacy_night"]["role_id"]

        # 一个 bot 只允许一条 active persona。
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO personas (role_id,bot_id,name,persona,updated_at)"
                " VALUES ('bot:dup','bot_legacy_day','dup','dup',0)"
            )
    finally:
        conn.close()


def test_coverage_marks_gaps_and_overlaps():
    bots = [
        {
            "id": "a",
            "name": "A",
            "config": {"self_id": "1"},
            "shift_id": "custom",
            "shift_start": "00:00",
            "shift_end": "08:00",
            "shift_label": "A",
        },
        {
            "id": "b",
            "name": "B",
            "config": {"self_id": "1"},
            "shift_id": "custom",
            "shift_start": "06:00",
            "shift_end": "12:00",
            "shift_label": "B",
        },
    ]
    data = coverage_for_account(bots, "1")
    assert data["coverage"] == [[0, 720]]
    assert data["gaps"] == [[720, 1440]]
    assert data["overlaps"]

def test_shift_end_at_midnight_is_24_hours_boundary():
    """00:00 作为结束时间按 24:00 处理，不能在 00:xx 边界被判非法。"""
    shift = normalize_shift(
        shift_id="custom", shift_start="16:00", shift_end="00:00", shift_label="晚班"
    )
    assert shift["shift_end"] == "24:00"
    assert shift["end_min"] == 1440
    assert shift["segments"] == [(960, 1440)]
    assert is_active_at(shift, datetime(2026, 11, 22, 23, 59)) is True
    assert is_active_at(shift, datetime(2026, 11, 23, 0, 0)) is False
    assert is_active_at(shift, datetime(2026, 11, 22, 15, 59)) is False


def test_shift_start_midnight_still_parses_as_zero():
    shift = normalize_shift(
        shift_id="custom", shift_start="00:00", shift_end="08:00", shift_label="早班"
    )
    assert shift["start_min"] == 0
    assert shift["segments"] == [(0, 480)]
    assert is_active_at(shift, datetime(2026, 11, 22, 0, 0)) is True
