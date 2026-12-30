"""v1.1.0 记忆持久化 MVP1：迁移、脱敏、去重、限流、上下文、API 边界。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.bus import EventBus
from ccp.db import Database
from ccp.ingest import Ingest
from ccp.services import autoreply as autoreply_module
from ccp.services.autoreply import AutoReply
from ccp.services.bots import BotService
from ccp.services.memory import MemoryService
from ccp.services.persona_memory import (
    DEFAULT_PERSONAS,
    MAX_CONTEXT_CHARS,
    PersonaMemory,
    _extractor_prompt,
    parse_extraction,
    scrub_sensitive,
    sensitive_reason,
    similarity,
)
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


def _settings(tmp_path: Path, *, enabled: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        data_dir=tmp_path,
        memory_enabled=enabled,
        ai_enabled=True,
        llm_provider="deepseek",
        provider_keys={},
        llm_key="test-key",
        llm_base="https://api.deepseek.com",
        llm_model="deepseek-chat",
        llm_key_file="",
        llm_key_name="X",
        ai_max_tokens=300,
        ai_cooldown=8,
        ai_require_mention=False,
        ai_history=8,
        web_search=False,
    )


@pytest.fixture()
async def memory(tmp_path):
    db = Database(tmp_path / "memory.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    service = PersonaMemory(db, writer, _settings(tmp_path))
    try:
        yield service, db, writer
    finally:
        await writer.stop()


async def _seed_profile(service: PersonaMemory, *, role="xiaomeng", person="30001", nickname="张三"):
    await service._touch_profile(role, person, nickname, 1_700_000_000_000)


def test_migration_is_idempotent_and_seeds_xiaomeng(tmp_path):
    async def run():
        db = Database(tmp_path / "m.db", SCHEMA)
        await asyncio.to_thread(db.migrate)
        await asyncio.to_thread(db.migrate)
        rows = await db.query("SELECT name FROM sqlite_master WHERE type='table'")
        names = {row["name"] for row in rows}
        assert {
            "personas",
            "person_profiles",
            "person_facts",
            "group_facts",
            "interaction_summaries",
            "memory_extract_runs",
            "deleted_facts",
            "role_switch_state",
        } <= names
        persona = await db.query_one("SELECT persona FROM personas WHERE role_id = 'xiaomeng'")
        assert persona and persona["persona"].strip()

    asyncio.run(run())


def test_sensitive_filter_covers_phone_id_bank_password_address():
    # 合成测试数据：字符串拆开写，避免被 scripts/preflight.ps1 误判为真实个人信息。
    samples = {
        "138" "00138000": "phone",
        "330106" "199001011234": "id_card",
        "6222021234567890123": "bank_card",
        "密码abc12345": "password",
        "杭州市西湖区文三路123号3幢2单元501": "address",
    }
    for text, expected in samples.items():
        assert sensitive_reason(text) == expected
        cleaned = scrub_sensitive(text)
        assert text not in cleaned
        assert "已过滤" in cleaned
    assert "3幢2单元501" not in scrub_sensitive("住杭州市西湖区文三路123号3幢2单元501")
    assert sensitive_reason("养了一只猫叫豆豆") == ""
    assert sensitive_reason("密码忘了怎么办") == ""


def test_parse_extraction_accepts_fence_strings_and_two_confidences():
    raw = """```json
    {"nickname":"张三","person_facts":[
      {"fact":"在杭州做前端","fact_key":"city_job","tags":["杭州","前端"],"confidence":0.9},
      "养了一只猫叫豆豆"
    ],"group_facts":[],"relationship_delta":9,"todo":["下次问猫"]}
    ```"""
    parsed = parse_extraction(raw)
    assert parsed["nickname"] == "张三"
    assert [item["confidence"] for item in parsed["person_facts"]] == [0.9, 0.5]
    assert parsed["relationship_delta"] == 1
    assert parsed["person_facts"][0]["fact_key"] == "city_job"
    assert parsed["todo"] == ["下次问猫"]


async def test_apply_extraction_dedupes_overlap_and_sensitive(memory):
    service, db, _writer = memory
    await _seed_profile(service)
    parsed = {
        "nickname": "张三",
        "person_facts": [
            {"fact": "养了一只猫叫豆豆", "fact_key": "pet", "tags": ["宠物"], "confidence": 0.9},
            {"fact": "养了只猫叫豆豆", "fact_key": "pet_alt", "tags": ["猫"], "confidence": 0.5},
            {"fact": "手机号138" "00138000", "fact_key": "phone", "tags": [], "confidence": 0.9},
        ],
        "group_facts": [
            {"fact": "群里主要聊前端", "fact_key": "topic", "tags": ["前端"], "confidence": 0.5}
        ],
        "relationship_delta": 1,
        "todo": [],
    }
    result = await service._apply_extraction(
        parsed=parsed,
        role_id="xiaomeng",
        person_id="30001",
        group_id="111",
        session_id="qq:group:111",
        nickname="张三",
        source_msg_id="m1",
        transcript=[{"role": "assistant", "content": "记住了"}],
        now=1_700_000_000_000,
    )
    assert result["person_facts"] == 1
    assert result["sensitive_dropped"] == 1
    rows = await db.query("SELECT * FROM person_facts WHERE person_id = '30001'")
    assert len(rows) == 1
    assert rows[0]["confidence"] == 0.9
    assert "豆豆" in rows[0]["fact"]
    groups = await db.query("SELECT * FROM group_facts WHERE group_id = '111'")
    assert len(groups) == 1
    profile = await db.query_one("SELECT relationship_stage FROM person_profiles WHERE person_id='30001'")
    assert profile["relationship_stage"] == 1


async def test_prepare_caps_context_and_returns_top5(memory):
    service, db, writer = memory
    now = 1_700_000_000_000
    await _seed_profile(service)
    for index in range(8):
        await service._upsert_person_fact(
            role_id="xiaomeng",
            person_id="30001",
            fact=f"事实{index}：喜欢技术话题{index}",
            fact_key=f"f{index}",
            tags=["技术"],
            confidence=0.9 if index % 2 == 0 else 0.5,
            source_msg_id=f"m{index}",
            now=now + index,
        )
    await writer.sql(
        "UPDATE person_profiles SET relationship_stage = 2 WHERE role_id='xiaomeng' AND person_id='30001'"
    )
    await writer.sql(
        "INSERT INTO bots (id,name,platform,adapter,transport,status,created_at,updated_at)"
        " VALUES ('b1','小梦','qq','mock','mock','online',?,?)",
        [now, now],
    )
    for index in range(10):
        role = "user" if index % 2 == 0 else "assistant"
        sender = "张三" if role == "user" else "小梦"
        meta = json.dumps(
            {"user_id": "30001"} if role == "user" else {"person_id": "30001"},
            ensure_ascii=False,
        )
        await writer.sql(
            "INSERT INTO messages (bot_id, session_id, platform_msg_id, role, sender, content, ts, meta)"
            " VALUES ('b1','qq:group:111',?,?,?,?,?,?)",
            [f"m{index}", role, sender, f"对话{index}", now + index, meta],
        )
    block, meta = await service.prepare(
        role_id="xiaomeng",
        person_id="30001",
        session_id="qq:group:111",
        nickname="张三",
        query="你还记得我喜欢什么吗",
        current_msg_id="m9",
    )
    assert len(block) <= MAX_CONTEXT_CHARS
    assert meta["facts"] == 5
    assert meta["recent"] <= 8
    assert "关系：熟人" in block
    assert "已经熟了" in block
    assert "只依据以上事实" in block
    hits = await db.query(
        "SELECT hit_count FROM person_facts WHERE person_id='30001' ORDER BY hit_count DESC LIMIT 1"
    )
    assert hits[0]["hit_count"] == 1
    profile = await db.query_one("SELECT msg_count FROM person_profiles WHERE person_id='30001'")
    assert profile["msg_count"] == 2


async def test_rate_limit_skips_without_calling_llm(memory, monkeypatch):
    service, db, writer = memory
    now = int(__import__("time").time() * 1000)
    for _ in range(40):
        await writer.sql(
            "INSERT INTO memory_extract_runs (role_id,group_id,person_id,session_id,status,created_at)"
            " VALUES ('xiaomeng','111','30001','qq:group:111','ok',?)",
            [now - 60_000],
        )
    called = {"n": 0}

    async def fake_extract(*args, **kwargs):
        called["n"] += 1
        return "{}"

    monkeypatch.setattr(service, "_call_extractor", fake_extract)
    result = await service.extract_and_store(
        role_id="xiaomeng",
        person_id="30001",
        group_id="111",
        session_id="qq:group:111",
        nickname="张三",
        source_msg_id="m1",
        transcript=[{"role": "user", "content": "我叫张三"}],
        llm_cfg=("https://api.deepseek.com", "deepseek-chat", "test-key"),
    )
    assert result == {"ok": False, "skipped": "hourly_cap"}
    assert called["n"] == 0


async def test_ingest_redacts_sensitive_when_memory_on(tmp_path):
    settings = _settings(tmp_path)
    db = Database(tmp_path / "ingest.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    try:
        ingest = Ingest(writer, EventBus())
        ingest.redactor = scrub_sensitive
        bots = BotService(db, writer, ingest, MemoryService(db, writer))
        bot = await bots.create(platform="qq", name="小梦", transport="onebot")
        sensitive = "我手机号138" "00138000" "，身份证330106" "199001011234" "，密码abc12345"
        await ingest.emit(
            [
                {
                    "ts": 1_700_000_000_000,
                    "bot_id": bot["id"],
                    "platform": "qq",
                    "kind": "message.received",
                    "session_id": "qq:group:111",
                    "payload": {
                        "text": sensitive,
                        "platform_msg_id": "redact1",
                        "user": {"id": "39999", "name": "张三"},
                        "chat": {"type": "group", "name": "111"},
                    },
                }
            ]
        )
        message = await db.query_one("SELECT content FROM messages WHERE platform_msg_id='redact1'")
        event = await db.query_one(
            "SELECT payload FROM events WHERE kind='message.received' ORDER BY id DESC LIMIT 1"
        )
        assert message and "138" "00138000" not in message["content"]
        assert "330106" "199001011234" not in message["content"]
        assert "abc12345" not in message["content"]
        assert "138" "00138000" not in (event or {}).get("payload", "")
    finally:
        await writer.stop()


async def test_rate_limit_daily_cap(memory, monkeypatch):
    service, db, writer = memory
    now = int(__import__("time").time() * 1000)
    for _ in range(300):
        await writer.sql(
            "INSERT INTO memory_extract_runs (role_id,group_id,person_id,session_id,status,created_at)"
            " VALUES ('xiaomeng','222','30001','qq:group:222','ok',?)",
            [now - 3600_000],
        )
    called = {"n": 0}

    async def fake_extract(*args, **kwargs):
        called["n"] += 1
        return "{}"

    monkeypatch.setattr(service, "_call_extractor", fake_extract)
    result = await service.extract_and_store(
        role_id="xiaomeng",
        person_id="30001",
        group_id="222",
        session_id="qq:group:222",
        nickname="张三",
        source_msg_id="m1",
        transcript=[{"role": "user", "content": "我叫张三"}],
        llm_cfg=("https://api.deepseek.com", "deepseek-chat", "test-key"),
    )
    assert result == {"ok": False, "skipped": "daily_cap"}
    assert called["n"] == 0


async def test_delete_fact_removes_row_and_not_found(memory):
    service, db, _writer = memory
    await _seed_profile(service)
    await service._upsert_person_fact(
        role_id="xiaomeng",
        person_id="30001",
        fact="养了一只猫叫豆豆",
        fact_key="pet",
        tags=["猫"],
        confidence=0.9,
        source_msg_id="m1",
        now=1_700_000_000_000,
    )
    row = await db.query_one("SELECT id FROM person_facts WHERE person_id='30001'")
    assert await service.delete_fact(int(row["id"])) == 1
    assert await service.delete_fact(int(row["id"])) == 0
    tombstone = await db.query_one("SELECT fact FROM deleted_facts WHERE person_id='30001'")
    assert tombstone and "豆豆" in tombstone["fact"]
    block, meta = await service.prepare(
        role_id="xiaomeng",
        person_id="30001",
        session_id="qq:group:111",
        nickname="张三",
        query="猫叫啥",
    )
    assert "豆豆" not in block
    assert "禁止再提" in block
    assert meta["suppressed_terms"]
    filtered = service.filter_history(
        [
            {"role": "user", "content": "养了只猫叫豆豆"},
            {"role": "assistant", "content": "豆豆挺可爱"},
            {"role": "user", "content": "今天天气不错"},
        ],
        meta["suppressed_terms"],
    )
    assert [row["content"] for row in filtered] == ["今天天气不错"]


def test_similarity_threshold():
    assert similarity("养了一只猫叫豆豆", "养了只猫叫豆豆") > 0.8
    assert similarity("养了一只猫叫豆豆", "在杭州做前端") < 0.5


def test_person_history_filter_does_not_cross_people():
    history = [
        {"role": "user", "content": "我叫张三，猫叫豆豆", "sender": "张三", "meta": '{"user_id":"30002"}'},
        {"role": "assistant", "content": "豆豆挺可爱", "sender": "小梦", "meta": '{"person_id":"30002"}'},
        {"role": "user", "content": "我叫张三，在杭州", "sender": "张三", "meta": '{"user_id":"30001"}'},
        {"role": "assistant", "content": "记住了", "sender": "小梦", "meta": '{"person_id":"30001"}'},
    ]
    filtered = PersonaMemory.filter_person_history(history, "30001", "张三")
    assert [row["content"] for row in filtered] == ["我叫张三，在杭州", "记住了"]
    legacy = [{"role": "user", "content": "旧消息，没有 meta", "sender": "张三"}]
    assert PersonaMemory.filter_person_history(legacy, "30001", "张三") == []


def test_require_loopback_rejects_non_local():
    from ccp.api.routes import _require_loopback

    class _Client:
        host = "10.1.2.3"

    with pytest.raises(HTTPException) as exc:
        _require_loopback(SimpleNamespace(client=_Client()))
    assert exc.value.status_code == 403
    _require_loopback(SimpleNamespace(client=SimpleNamespace(host="127.0.0.1")))


def test_personas_and_memory_api_loopback(tmp_path):
    from ccp.config import Settings

    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "api.db",
        schema_dir=SCHEMA,
        web_dir=tmp_path / "web",
        mock=False,
        memory_enabled=True,
    )
    app = create_app(settings)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        personas = client.get("/api/personas")
        assert personas.status_code == 200
        assert any(item["role_id"] == "xiaomeng" for item in personas.json()["items"])
        saved = client.put(
            "/api/personas",
            json={"role_id": "temp_role", "name": "临时", "persona": "你是临时角色。"},
        )
        assert saved.status_code == 200
        assert any(item["role_id"] == "temp_role" for item in saved.json()["items"])
        assert client.get("/api/memory/persons").status_code == 200
        assert client.get("/api/memory/facts").status_code == 200
    with TestClient(create_app(settings), client=("10.1.2.3", 50001)) as remote:
        assert remote.get("/api/personas").status_code == 403


class _FakeAdapter:
    def __init__(self):
        self.calls = []

    async def invoke(self, action, bot, args, *, command_id=None):
        self.calls.append((action, args))
        return {"ok": True, "sent": 1}


async def _make_autoreply(tmp_path, memory_enabled: bool):
    settings = _settings(tmp_path, enabled=memory_enabled)
    db = Database(tmp_path / "auto.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    ingest = Ingest(writer, EventBus())
    bots = BotService(db, writer, ingest, MemoryService(db, writer))
    bot = await bots.create(
        platform="qq",
        name="小梦",
        persona="旧人设，不应在记忆开启时使用",
        transport="onebot",
        config={"groups": [111]},
    )
    service = PersonaMemory(db, writer, settings, emit=ingest.emit)
    adapter = _FakeAdapter()
    reply = AutoReply(
        db=db,
        ingest=ingest,
        bots=bots,
        settings=settings,
        adapter_getter=lambda: adapter,
        persona_memory=service,
    )
    return reply, service, db, writer, bot, ingest, adapter


async def test_prepare_role_headers_for_xiaolv_and_xiaozao(memory):
    service, db, writer = memory
    for role_id, name, person in (("xiaolv", "小绿", "40001"), ("xiaozao", "小早", "40002")):
        await service._touch_profile(role_id, person, "张三", 1_700_000_000_000)
        block, meta = await service.prepare(
            role_id=role_id,
            person_id=person,
            session_id=f"qq:group:{role_id}",
            nickname="张三",
            query="在吗",
        )
        assert f"【{name}的记忆】" in block
        assert "【小梦的记忆】" not in block
        assert meta["chars"] <= MAX_CONTEXT_CHARS


def test_extractor_prompt_uses_current_role_name():
    prompt = _extractor_prompt(
        [
            {"role": "user", "content": "我叫张三"},
            {"role": "assistant", "content": "记住了"},
        ],
        "小绿",
    )
    assert "小绿的回复" in prompt
    assert "小梦的回复" not in prompt


def test_humanize_strips_all_shift_prefixes():
    from ccp.services.humanize import sanitize_opener

    for prefix in ("小早", "小绿", "小梦", "小粉", "阿岚", "小夜", "助手", "机器人"):
        assert sanitize_opener(f"{prefix}：你来了") == "你来了"


async def test_autoreply_memory_read_write_and_persona(tmp_path, monkeypatch):
    reply, service, db, writer, bot, ingest, adapter = await _make_autoreply(tmp_path, True)
    monkeypatch.setattr(autoreply_module, "decide", lambda **kwargs: (True, "at_reply"))
    captured_systems: list[str] = []
    extracted_inputs: list[list[dict]] = []

    async def fake_call_extractor(transcript, llm_cfg, role_name="小梦"):
        extracted_inputs.append(list(transcript))
        assert role_name == "小梦"
        return json.dumps(
            {
                "nickname": "张三",
                "person_facts": [
                    {"fact": "叫张三", "fact_key": "name", "tags": ["姓名"], "confidence": 0.9},
                    {"fact": "在杭州做前端", "fact_key": "city_job", "tags": ["杭州", "前端"], "confidence": 0.9},
                    {"fact": "养了一只猫叫豆豆", "fact_key": "pet_cat", "tags": ["猫"], "confidence": 0.9},
                ],
                "group_facts": [],
                "relationship_delta": 1,
                "todo": [],
            },
            ensure_ascii=False,
        )

    async def fake_post(base, key, payload):
        captured_systems.append(payload["messages"][0]["content"])
        return {
            "choices": [{"message": {"content": "记住了，张三。"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 5},
        }

    monkeypatch.setattr(service, "_call_extractor", fake_call_extractor)
    monkeypatch.setattr(reply, "_post_chat", fake_post)

    def event(text: str, msg_id: str) -> dict:
        return {
            "ts": 1_700_000_000_000,
            "bot_id": bot["id"],
            "platform": "qq",
            "kind": "message.received",
            "session_id": "qq:group:111",
            "payload": {
                "text": text,
                "platform_msg_id": msg_id,
                "at_me": True,
                "mentions": ["10001"],
                "user": {"id": "30001", "name": "张三"},
                "chat": {"type": "group", "name": "111"},
            },
        }

    try:
        await ingest.emit([event("我叫张三，在杭州做前端，养了只猫叫豆豆", "m1")])
        await reply.handle(event("我叫张三，在杭州做前端，养了只猫叫豆豆", "m1"))
        await asyncio.gather(*list(reply._memory_tasks))
        rows = await db.query("SELECT fact FROM person_facts WHERE person_id='30001'")
        assert len(rows) == 3
        assert any("豆豆" in row["fact"] for row in rows)
        assert extracted_inputs and len(extracted_inputs[0]) == 1
        assert extracted_inputs[0][0]["role"] == "user"
        assert "小梦" not in extracted_inputs[0][0]["content"]
        assert "记住了" not in extracted_inputs[0][0]["content"]

        await ingest.emit([event("我叫什么？在哪？猫叫啥？", "m2")])
        await reply.handle(event("我叫什么？在哪？猫叫啥？", "m2"))
        system = captured_systems[-1]
        assert "【小梦的记忆】" in system
        # R1/B3：人设按 bot 独立存，记忆开启也不再被共享角色人设覆盖。
        assert "旧人设，不应在记忆开启时使用" in system
        assert "赛博女友" not in system
        assert "张三" in system and "杭州" in system and "豆豆" in system
        assert adapter.calls
    finally:
        await writer.stop()


async def test_autoreply_role_provider_overrides_config(tmp_path):
    reply, _service, _db, writer, bot, _ingest, _adapter = await _make_autoreply(tmp_path, True)
    try:
        reply._role_provider = lambda: "xiaolv"
        assert reply._role_id(bot) == "xiaolv"
        reply._role_provider = None
        assert reply._role_id(bot) == "xiaomeng"
    finally:
        await writer.stop()


async def test_autoreply_memory_off_never_calls_memory(tmp_path):
    reply, service, db, writer, bot, ingest, adapter = await _make_autoreply(tmp_path, False)
    calls = {"n": 0}

    async def fail_prepare(**kwargs):
        calls["n"] += 1
        raise AssertionError("memory must not be read when CCP_MEMORY=0")

    service.prepare = fail_prepare  # type: ignore[method-assign]

    async def fake_chat(bot_arg, history, text, extra_prompt="", **kwargs):
        return "普通回复", 1, 1

    reply._chat = fake_chat  # type: ignore[method-assign]
    from ccp.services import autoreply as module

    original = module.decide
    module.decide = lambda **kwargs: (True, "at_reply")
    try:
        await ingest.emit(
            [
                {
                    "ts": 1_700_000_000_000,
                    "bot_id": bot["id"],
                    "platform": "qq",
                    "kind": "message.received",
                    "session_id": "qq:group:111",
                    "payload": {
                        "text": "你好",
                        "platform_msg_id": "off1",
                        "at_me": True,
                        "mentions": ["10001"],
                        "user": {"id": "30001", "name": "张三"},
                        "chat": {"type": "group", "name": "111"},
                    },
                }
            ]
        )
        await reply.handle(
            {
                "bot_id": bot["id"],
                "session_id": "qq:group:111",
                "payload": {
                    "text": "你好",
                    "platform_msg_id": "off1",
                    "at_me": True,
                    "mentions": ["10001"],
                    "user": {"id": "30001", "name": "张三"},
                    "chat": {"type": "group", "name": "111"},
                },
            }
        )
    finally:
        module.decide = original
        await writer.stop()
    assert calls["n"] == 0
    assert adapter.calls
