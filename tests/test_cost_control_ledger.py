from __future__ import annotations

from types import SimpleNamespace

import pytest

from ccp.cost_control import CostControl, CostControlConfig, CostControlError, XIAOMENG_BOT_ID
from ccp.cost_control_runtime import (
    ApprovalLedger,
    BudgetApprovalRequired,
    BudgetGate,
    UsageLedger,
    estimate_call_cost_cny,
)
from ccp.services.autoreply import AutoReply


def make_gate(tmp_path, **overrides) -> BudgetGate:
    policy = CostControl(CostControlConfig(**overrides))
    return BudgetGate(
        policy,
        ApprovalLedger(tmp_path / "approvals.json"),
        UsageLedger(tmp_path / "usage.json"),
    )


class FakeIngest:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def emit(self, rows):
        self.rows.extend(rows)


def _settings(tmp_path) -> SimpleNamespace:
    return SimpleNamespace(
        data_dir=tmp_path,
        llm_provider="deepseek",
        llm_base="https://api.deepseek.com",
        llm_model="deepseek-chat",
        llm_key="test-key",
        provider_keys={},
        llm_key_file=str(tmp_path / ".env"),
        llm_key_name="TEST_KEY",
        ai_history=8,
        ai_max_tokens=120,
        web_search=False,
        ai_proactive_prompt="",
        ai_cooldown=8,
        ai_require_mention=True,
        ai_proactive_sessions="",
        ai_proactive_interval=60,
        ai_proactive_enabled=False,
        cost_control_enabled=True,
        cost_context_max_tokens=400_000,
        cost_max_steps_per_turn=120,
        cost_max_delegation_depth=1,
        cost_pro_model="deepseek-v4-pro",
        cost_fallback_model="deepseek-flash",
        cost_pro_whitelist=["abae6a7a-8a53-4f06-890b-f3ab913fb87d"],
        cost_daily_budget_cny=100.0,
        cost_bot_daily_budget_cny=30.0,
        cost_approval_threshold_cny=100.0,
        cost_owner_threshold_cny=200.0,
        cost_monthly_budget_cny=3000.0,
        cost_monthly_owner_ratio=0.9,
        cost_input_price_per_1k_cny=0.001,
        cost_output_price_per_1k_cny=0.002,
    )


def test_over_limit_creates_pending_approval_with_required_fields(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record("bot-a", 99.99)
    with pytest.raises(BudgetApprovalRequired) as caught:
        gate.authorize_model_call(
            bot_id="bot-a",
            turn_id="turn-1",
            estimated_cost_cny=1.0,
            model="deepseek-chat",
        )
    request_id = caught.value.request_id
    record = gate.request(request_id)
    assert record is not None
    for field in (
        "request_id",
        "bot_id",
        "projected_global_cny",
        "projected_bot_cny",
        "projected_month_cny",
        "level",
        "approver",
        "requested_at",
        "decision",
        "decided_at",
        "decided_by",
    ):
        assert field in record
    assert record["decision"] == "pending"
    assert record["bot_id"] == "bot-a"
    assert record["approver"] == "xiaomeng"
    assert record["level"] == "daily_100_200"
    assert record["requested_at"] > 0
    assert record["decided_at"] is None
    assert record["decided_by"] is None


def test_xiaomeng_over_30_request_is_owner_not_self(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record(XIAOMENG_BOT_ID, 30.01)
    with pytest.raises(BudgetApprovalRequired) as caught:
        gate.authorize_model_call(bot_id=XIAOMENG_BOT_ID, estimated_cost_cny=0.01)
    record = gate.request(caught.value.request_id)
    assert record["approver"] == "owner"
    assert record["level"] == "bot_daily_over_threshold"
    assert "不得自批" in record["reason"]


def test_bot_cannot_decide_its_own_request(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record(XIAOMENG_BOT_ID, 30.01)
    with pytest.raises(BudgetApprovalRequired) as caught:
        gate.authorize_model_call(bot_id=XIAOMENG_BOT_ID, estimated_cost_cny=0.01)
    with pytest.raises(ValueError, match="self_approval_forbidden"):
        gate.approve(caught.value.request_id, XIAOMENG_BOT_ID)


def test_approved_request_allows_one_model_call_then_is_consumed(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    with pytest.raises(BudgetApprovalRequired) as caught:
        gate.authorize_model_call(bot_id="bot-a", estimated_cost_cny=1.0)
    request_id = caught.value.request_id
    approved = gate.approve(request_id, "小梦")
    assert approved["decision"] == "approved"
    assert approved["decided_by"] == "小梦"
    assert approved["decided_at"] is not None

    decision = gate.authorize_model_call(bot_id="bot-a", estimated_cost_cny=1.0)
    assert decision.allowed is True
    assert decision.code == "BUDGET_APPROVED"
    assert decision.details["request_id"] == request_id

    with pytest.raises(BudgetApprovalRequired):
        gate.authorize_model_call(bot_id="bot-a", estimated_cost_cny=1.0)


def test_denied_request_never_allows_model_call(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    with pytest.raises(BudgetApprovalRequired) as caught:
        gate.authorize_model_call(bot_id="bot-a", estimated_cost_cny=1.0)
    request_id = caught.value.request_id
    denied = gate.deny(request_id, "小梦")
    assert denied["decision"] == "denied"
    with pytest.raises(BudgetApprovalRequired):
        gate.authorize_model_call(bot_id="bot-a", estimated_cost_cny=1.0)


def test_approval_ledger_is_read_only_queryable(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    with pytest.raises(BudgetApprovalRequired):
        gate.authorize_model_call(bot_id="bot-a", estimated_cost_cny=1.0)
    items = gate.requests(bot_id="bot-a", decision="pending")
    assert len(items) == 1
    assert items[0]["request_id"]
    assert gate.request("missing") is None


def test_usage_ledger_accumulates_day_and_month(tmp_path):
    gate = make_gate(tmp_path)
    gate.record_spend("bot-a", 0.25)
    gate.record_spend("bot-a", 0.75)
    snapshot = gate.usage_snapshot("bot-a")
    assert snapshot["global_today_cny"] == 1.0
    assert snapshot["bot_today_cny"] == 1.0
    assert snapshot["month_cny"] == 1.0


def test_estimate_call_cost_is_positive_and_uses_rates():
    cost = estimate_call_cost_cny(
        [{"role": "user", "content": "你好" * 1000}],
        500,
        input_price_per_1k_cny=0.001,
        output_price_per_1k_cny=0.002,
    )
    assert cost > 0


async def test_runtime_turn_over_limit_makes_zero_model_calls(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    ai = AutoReply(
        db=None,
        ingest=FakeIngest(),
        bots=None,
        settings=_settings(tmp_path),
        adapter_getter=lambda: None,
        budget_gate=gate,
    )
    calls = 0

    async def fake_post(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return {"choices": [{"message": {"content": "不该被调用"}}], "usage": {}}

    ai._post_chat = fake_post
    with pytest.raises(CostControlError) as caught:
        await ai._chat({"id": "bot-a", "platform": "qq"}, [], "hi", "")
    assert caught.value.code == "BUDGET_APPROVAL_REQUIRED"
    assert calls == 0


async def test_runtime_turn_after_denial_makes_zero_model_calls(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    with pytest.raises(BudgetApprovalRequired) as caught:
        gate.authorize_model_call(bot_id="bot-a", estimated_cost_cny=0.01)
    gate.deny(caught.value.request_id, "小梦")

    ai = AutoReply(
        db=None,
        ingest=FakeIngest(),
        bots=None,
        settings=_settings(tmp_path),
        adapter_getter=lambda: None,
        budget_gate=gate,
    )
    calls = 0

    async def fake_post(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return {"choices": [{"message": {"content": "不该被调用"}}], "usage": {}}

    ai._post_chat = fake_post
    with pytest.raises(CostControlError) as caught_error:
        await ai._chat({"id": "bot-a", "platform": "qq"}, [], "hi", "")
    assert caught_error.value.code == "BUDGET_APPROVAL_REQUIRED"
    assert calls == 0


async def test_runtime_turn_after_approval_calls_model(tmp_path):
    gate = make_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    with pytest.raises(BudgetApprovalRequired) as caught:
        gate.authorize_model_call(bot_id="bot-a", estimated_cost_cny=0.01)
    gate.approve(caught.value.request_id, "小梦")

    ai = AutoReply(
        db=None,
        ingest=FakeIngest(),
        bots=None,
        settings=_settings(tmp_path),
        adapter_getter=lambda: None,
        budget_gate=gate,
    )
    calls = 0

    async def fake_post(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return {
            "choices": [{"message": {"content": "approved reply"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }

    ai._post_chat = fake_post
    reply, _tin, _tout = await ai._chat({"id": "bot-a", "platform": "qq"}, [], "hi", "")
    assert reply == "approved reply"
    assert calls == 1
