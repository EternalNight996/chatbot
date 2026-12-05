"""群友目录：QQ 号 + 昵称、@ 提及落档、30 天清理。"""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from ccp.db import Database
from ccp.services.persona_memory import PersonaMemory
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


async def _service(tmp_path: Path, days: int = 30):
    db = Database(tmp_path / "users.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    settings = SimpleNamespace(memory_enabled=True, data_dir=tmp_path, user_memory_days=days)
    return PersonaMemory(db, writer, settings), db, writer


async def test_remember_mentioned_user_and_profile(tmp_path):
    service, db, writer = await _service(tmp_path)
    try:
        await service.remember_user(
            role_id="xiaomeng",
            person_id="123456",
            nickname="张三",
            source="mention",
        )
        await service.remember_user(
            role_id="xiaomeng",
            person_id="123456",
            nickname="张三",
            source="profile_enrich",
            profile={"card": "张三", "group_role": "member"},
        )
        row = await db.query_one(
            "SELECT person_id,nickname,source,profile_json FROM person_profiles WHERE person_id='123456'"
        )
        assert row["person_id"] == "123456"
        assert row["nickname"] == "张三"
        assert row["source"] == "profile_enrich"
        assert '"card"' in row["profile_json"]
    finally:
        await writer.stop()


async def test_profiles_and_facts_expire_after_retention(tmp_path):
    service, db, writer = await _service(tmp_path, days=30)
    try:
        old = 1_700_000_000_000
        await writer.sql(
            "INSERT INTO person_profiles"
            " (role_id,person_id,nickname,aliases,first_seen,last_seen,msg_count,relationship_stage,summary)"
            " VALUES ('xiaomeng','old-user','旧用户','[]',?,?,1,0,'')",
            [old, old],
        )
        await writer.sql(
            "INSERT INTO person_facts"
            " (role_id,person_id,fact,fact_key,tags_json,confidence,created_at,updated_at)"
            " VALUES ('xiaomeng','old-user','旧事实','old','[]',0.5,?,?)",
            [old, old],
        )
        result = await service.prune_users(30)
        assert result["profiles"] >= 1
        profile = await db.query_one(
            "SELECT person_id FROM person_profiles WHERE person_id='old-user'"
        )
        assert profile is None
    finally:
        await writer.stop()



async def test_mentioned_users_are_recorded_even_without_reply(tmp_path):
    from ccp.services.autoreply import AutoReply

    calls = []

    class FakeMemory:
        async def remember_user(self, **kwargs):
            calls.append(kwargs)

    reply = object.__new__(AutoReply)
    reply._persona_memory = FakeMemory()
    reply._role_id = lambda bot: "xiaomeng"
    reply._profile_enrich_at = {"bot-1:group-1": 9_999_999_999}
    reply._profile_tasks = set()
    reply._adapter_getter = lambda: None

    await reply._remember_event_users(
        bot={"id": "bot-1", "config": {"uin": "999"}},
        payload={
            "user": {"id": "u-1", "name": "张三"},
            "self_id": "999",
            "mentions": ["u-2", "999", "u-3"],
        },
        group_id="group-1",
        is_group=True,
    )
    ids = {item["person_id"] for item in calls}
    assert ids == {"u-1", "u-2", "u-3"}
    assert {item["source"] for item in calls} == {"message", "mention"}
