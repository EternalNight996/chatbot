"""CompanionIdle 端到端（假 DB/AI，不发网络）。"""
from __future__ import annotations

import asyncio
import json
import time

from ccp.services.companion import CompanionIdle

DAY = time.mktime((2026, 11, 21, 12, 0, 0, 0, 0, -1))
NIGHT = time.mktime((2026, 11, 21, 2, 0, 0, 0, 0, -1))


class FakeDB:
    def __init__(self, last_human: float) -> None:
        self.last_human = last_human

    async def query_one(self, sql, params):
        role = params[-1]
        if role == "user":
            return {"ts": int(self.last_human * 1000)}
        return {"ts": 0}

    async def query(self, sql, params):
        return [
            {"role": "user", "content": "今晚群里好安静"},
            {"role": "assistant", "content": "都下班了吧"},
        ]


class FakeBots:
    def __init__(self) -> None:
        self.bot = {
            "id": "bot_1",
            "transport": "onebot",
            "work_state": "working",
            "platform": "qq",
            "config": {"groups": [111], "strategy_proactive": "companion"},
        }

    async def list(self):
        return [self.bot]


class FakeAI:
    enabled = True

    def __init__(self) -> None:
        self.calls = 0

    async def generate_idle_topic(self, bot, **kwargs):
        self.calls += 1
        return "刚看到一个说法，AI 改老代码比写新代码难，你们有同感吗"


class FakeSettings:
    def __init__(self, data_dir):
        self.data_dir = data_dir


def run(coro):
    return asyncio.run(coro)


def test_idle_sends_once_and_records_state(tmp_path):
    sent = []
    events = []

    async def send(bot, sid, text):
        sent.append((sid, text))
        return {"ok": True}

    async def emit(items):
        events.extend(items)

    engine = CompanionIdle(
        ai=FakeAI(),
        db=FakeDB(DAY - 30 * 60),
        bots=FakeBots(),
        settings=FakeSettings(tmp_path),
        send=send,
        emit=emit,
        now_fn=lambda: DAY,
    )
    run(engine.tick())

    assert len(sent) == 1
    assert sent[0][0] == "qq:group:111"
    assert "AI" in sent[0][1]
    assert events and events[0]["kind"] == "proactive.sent"
    state = json.loads((tmp_path / "companion-state.json").read_text(encoding="utf-8"))
    assert state["qq:group:111"]["last_sent_at"] == DAY
    assert state["qq:group:111"]["unanswered"] == 0

    # 刚发完，同一天不会再发
    run(engine.tick())
    assert len(sent) == 1


def test_idle_skips_at_night(tmp_path):
    sent = []

    async def send(bot, sid, text):
        sent.append(text)

    async def emit(items):
        pass

    engine = CompanionIdle(
        ai=FakeAI(),
        db=FakeDB(NIGHT - 30 * 60),
        bots=FakeBots(),
        settings=FakeSettings(tmp_path),
        send=send,
        emit=emit,
        now_fn=lambda: NIGHT,
    )
    run(engine.tick())
    assert sent == []


def test_idle_falls_back_to_pool_when_ai_empty(tmp_path):
    sent = []

    class EmptyAI:
        enabled = True

        async def generate_idle_topic(self, *args, **kwargs):
            return ""

    async def send(bot, sid, text):
        sent.append(text)

    async def emit(items):
        pass

    engine = CompanionIdle(
        ai=EmptyAI(),
        db=FakeDB(DAY - 30 * 60),
        bots=FakeBots(),
        settings=FakeSettings(tmp_path),
        send=send,
        emit=emit,
        now_fn=lambda: DAY,
    )
    run(engine.tick())
    assert len(sent) == 1
    assert 5 <= len(sent[0]) <= 80
