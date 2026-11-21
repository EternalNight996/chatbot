from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import pytest

from ccp.config import Settings
from ccp.db import Database
from ccp.ids import now_ms
from ccp.services.announcer import Announcer
from ccp.writer import Writer

TZ = timezone(timedelta(hours=8))


@pytest.fixture()
async def env(tmp_path):
    settings = Settings.load(data_dir=tmp_path, db_path=tmp_path / "announce.db", mock=False)
    db = Database(settings.db_path, settings.schema_dir)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    try:
        yield db, writer
    finally:
        await writer.stop()


async def add_bot(writer: Writer, bot_id: str = "bot-1", announce: dict | None = None) -> None:
    import json

    await writer.sql(
        """
        INSERT INTO bots (id, name, platform, adapter, transport, status, config, created_at, updated_at)
        VALUES (?, '测试助手', 'qq', 'onebot', 'onebot', 'online', ?, ?, ?)
        """,
        [bot_id, json.dumps({"announce": announce or {}}, ensure_ascii=False), now_ms(), now_ms()],
    )


class Sender:
    def __init__(self, fail_times: int = 0) -> None:
        self.fail_times = fail_times
        self.attempts = 0
        self.calls: list[tuple[str, str, str]] = []

    async def __call__(self, bot: dict, session_id: str, text: str) -> None:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise RuntimeError("fake_send_failure")
        self.calls.append((bot["id"], session_id, text))


class Emitter:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def __call__(self, events: list[dict]) -> None:
        self.events.extend(events)

    @property
    def kinds(self) -> list[str]:
        return [e["kind"] for e in self.events]


def plan(**overrides) -> dict:
    base = {
        "enabled": True,
        "time": "09:00",
        "weekdays": [6],
        "sessions": ["qq:group:123"],
        "text": "早上好",
    }
    base.update(overrides)
    return base


def at(hour: int, minute: int, second: int = 5) -> datetime:
    return datetime(2026, 11, 21, hour, minute, second, tzinfo=TZ)


def make(db, writer, sender, emitter, **kwargs) -> Announcer:
    return Announcer(
        db=db,
        writer=writer,
        send=sender,
        emit=emitter,
        tz="Asia/Shanghai",
        retries=kwargs.pop("retries", 3),
        retry_delay=kwargs.pop("retry_delay", 0.0),
        **kwargs,
    )


async def test_due_time_sends_once_and_records(env):
    db, writer = env
    await add_bot(writer, announce=plan())
    sender, emitter = Sender(), Emitter()
    announcer = make(db, writer, sender, emitter)

    results = await announcer.tick(now=at(9, 0))

    assert results == [
        {
            "bot_id": "bot-1",
            "day": "2026-11-21",
            "time": "09:00",
            "sessions": 1,
            "sent": 1,
            "failed": 0,
        }
    ]
    assert sender.calls == [("bot-1", "qq:group:123", "早上好")]
    assert emitter.kinds == ["announce.sent"]
    row = await db.query_one("SELECT * FROM announce_fires WHERE bot_id = 'bot-1'")
    assert row["status"] == "sent"
    assert row["sent"] == 1
    assert row["day"] == "2026-11-21"


async def test_disabled_plan_never_sends(env):
    db, writer = env
    await add_bot(writer, announce=plan(enabled=False))
    sender, emitter = Sender(), Emitter()

    assert await make(db, writer, sender, emitter).tick(now=at(9, 0)) == []
    assert sender.calls == []
    assert emitter.events == []
    assert await db.query_one("SELECT * FROM announce_fires") is None


async def test_same_plan_day_is_idempotent_across_restart(env):
    db, writer = env
    await add_bot(writer, announce=plan())
    sender, emitter = Sender(), Emitter()
    await make(db, writer, sender, emitter).tick(now=at(9, 0))

    # 模拟进程重启：全新的 Announcer 实例，仍读同一个库
    restarted = make(db, writer, sender, emitter)
    assert await restarted.tick(now=at(9, 0, 45)) == []

    assert sender.calls == [("bot-1", "qq:group:123", "早上好")]
    assert emitter.kinds == ["announce.sent"]
    row = await db.query_one("SELECT * FROM announce_fires")
    assert row["sent"] == 1


async def test_empty_sessions_does_not_send_and_logs_once(env, caplog):
    db, writer = env
    await add_bot(writer, announce=plan(sessions=[]))
    sender, emitter = Sender(), Emitter()
    announcer = make(db, writer, sender, emitter)

    with caplog.at_level(logging.DEBUG, logger="ccp.services.announcer"):
        assert await announcer.tick(now=at(9, 0)) == []
        assert await announcer.tick(now=at(9, 0, 30)) == []

    assert sender.calls == []
    assert emitter.events == []
    messages = [r.message for r in caplog.records if "sessions is empty" in r.message]
    assert len(messages) == 1


async def test_wrong_weekday_or_minute_does_not_send(env):
    db, writer = env
    await add_bot(writer, announce=plan(weekdays=[1, 2]))
    sender, emitter = Sender(), Emitter()
    announcer = make(db, writer, sender, emitter)

    assert await announcer.tick(now=at(9, 0)) == []  # 2026-11-21 是周六
    await add_bot(writer, "bot-2", plan(weekdays=[6]))
    assert await announcer.tick(now=at(9, 1)) == []  # 分钟不匹配
    assert sender.calls == []


async def test_send_retries_then_succeeds(env):
    db, writer = env
    await add_bot(writer, announce=plan())
    sender, emitter = Sender(fail_times=2), Emitter()
    announcer = make(db, writer, sender, emitter, retries=3)

    result = await announcer.tick(now=at(9, 0))

    assert sender.attempts == 3
    assert result[0]["sent"] == 1 and result[0]["failed"] == 0
    assert emitter.kinds == ["announce.sent"]
    assert (await db.query_one("SELECT status FROM announce_fires"))["status"] == "sent"


async def test_send_retries_exhausted_marks_failed(env):
    db, writer = env
    await add_bot(writer, announce=plan())
    sender, emitter = Sender(fail_times=99), Emitter()
    announcer = make(db, writer, sender, emitter, retries=3)

    result = await announcer.tick(now=at(9, 0))

    assert sender.attempts == 4  # 1 次首发 + 3 次重试
    assert result[0]["sent"] == 0 and result[0]["failed"] == 1
    assert emitter.kinds == ["announce.failed"]
    row = await db.query_one("SELECT * FROM announce_fires")
    assert row["status"] == "failed"
    assert "fake_send_failure" in row["error"]


def test_app_registers_announce_loop(tmp_path, monkeypatch):
    """lifespan 里必须真的把 announce 循环作为后台任务启动。"""
    import threading

    from fastapi.testclient import TestClient

    from ccp.api.app import create_app

    started = threading.Event()

    async def fake_run(self):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            pass

    monkeypatch.setattr(Announcer, "run", fake_run)
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "loop.db",
        mock=False,
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert started.wait(5), "announce loop was not started"
        assert app.state.ctx.notifier is not None
        assert app.state.announcer is not None
        assert client.get("/api/system/info").status_code == 200

