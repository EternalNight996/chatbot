from __future__ import annotations

from types import SimpleNamespace

import pytest

from ccp.cost_control import CostControl, CostControlConfig, CostControlError
from ccp.services.autoreply import AutoReply


class FakeIngest:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def emit(self, rows):
        self.rows.extend(rows)


def make_ai(tmp_path, policy: CostControl | None = None) -> tuple[AutoReply, FakeIngest]:
    settings = SimpleNamespace(
        data_dir=tmp_path,
        llm_provider="deepseek",
        llm_base="https://api.deepseek.com",
        llm_model="deepseek-chat",
        llm_key="test-key",
        provider_keys={},
        llm_key_file=str(tmp_path / ".env"),
        llm_key_name="TEST_KEY",
    )
    ingest = FakeIngest()
    ai = AutoReply(
        db=None,
        ingest=ingest,
        bots=None,
        settings=settings,
        adapter_getter=lambda: None,
        cost_control=policy or CostControl(CostControlConfig()),
    )
    return ai, ingest


def test_model_policy_downgrades_non_whitelisted_bot(tmp_path):
    ai, ingest = make_ai(tmp_path)
    bot = {"id": "other-bot", "platform": "qq", "config": {"llm_model": "deepseek-v4-pro"}}
    base, model, key = ai._llm_cfg_for(bot)
    assert base == "https://api.deepseek.com"
    assert model == "deepseek-flash"
    assert key == "test-key"
    assert ai._pending_cost_events
    payload = ai._pending_cost_events[0]
    assert payload["kind"] == "cost.model.downgraded"
    assert payload["requested_model"] == "deepseek-v4-pro"
    assert payload["effective_model"] == "deepseek-flash"


def test_model_policy_allows_whitelisted_bot(tmp_path):
    ai, _ingest = make_ai(tmp_path)
    bot = {
        "id": "abae6a7a-8a53-4f06-890b-f3ab913fb87d",
        "platform": "qq",
        "config": {"llm_model": "deepseek-v4-pro"},
    }
    _base, model, _key = ai._llm_cfg_for(bot)
    assert model == "deepseek-v4-pro"
    assert ai._pending_cost_events == []


async def test_downgrade_event_is_written_to_ingest(tmp_path):
    ai, ingest = make_ai(tmp_path)
    ai._llm_cfg_for({"id": "other-bot", "config": {"llm_model": "deepseek-v4-pro"}})
    await ai._emit_cost_events()
    assert len(ingest.rows) == 1
    row = ingest.rows[0]
    assert row["kind"] == "cost.model.downgraded"
    assert row["level"] == "warn"
    assert row["payload"]["effective_model"] == "deepseek-flash"


async def test_context_compression_is_applied_before_model_call(tmp_path):
    policy = CostControl(CostControlConfig(context_max_tokens=200))
    ai, ingest = make_ai(tmp_path, policy)
    messages = [{"role": "system", "content": "系统" * 10}]
    messages += [{"role": "user", "content": "旧消息" * 50} for _ in range(5)]
    messages += [{"role": "user", "content": "最后一条"}]
    prepared = await ai._prepare_context_messages(messages, {"id": "bot-a", "platform": "qq"})
    assert len(prepared) < len(messages)
    assert prepared[0] == messages[0]
    assert prepared[-1] == messages[-1]
    await ai._emit_cost_events()
    assert ingest.rows[-1]["kind"] == "cost.context.compressed"
    assert ingest.rows[-1]["payload"]["compressed_tokens"] <= 200


async def test_context_compression_failure_raises_and_emits_event(tmp_path):
    policy = CostControl(CostControlConfig(context_max_tokens=50))
    ai, ingest = make_ai(tmp_path, policy)
    messages = [
        {"role": "system", "content": "系统" * 100},
        {"role": "user", "content": "最后一条"},
    ]
    with pytest.raises(CostControlError) as caught:
        await ai._prepare_context_messages(messages, {"id": "bot-a", "platform": "qq"})
    assert caught.value.code == "CONTEXT_COMPRESSION_FAILED"
    await ai._emit_cost_events()
    assert len(ingest.rows) == 1
    assert ingest.rows[0]["kind"] == "cost.context.compression_failed"
    assert ingest.rows[0]["level"] == "warn"
