from __future__ import annotations

import pytest

from ccp.cost_control import (
    XIAOMENG_BOT_ID,
    CostControl,
    CostControlConfig,
    CostControlError,
    RoundGuard,
    compress_messages,
    estimate_messages_tokens,
    estimate_text_tokens,
    event_for_decision,
)


def make_policy(**overrides) -> CostControl:
    return CostControl(CostControlConfig(**overrides))


# --------------------------------------------------------------------- config
def test_defaults_follow_the_2026_11_24_cost_order():
    config = CostControlConfig.from_env({})
    assert config.enabled is True
    assert config.context_max_tokens == 400_000
    assert config.max_steps_per_turn == 120
    assert config.max_delegation_depth == 1
    assert config.pro_model == "deepseek-v4-pro"
    assert config.fallback_model == "deepseek-flash"
    assert config.pro_whitelist == ("abae6a7a-8a53-4f06-890b-f3ab913fb87d",)
    assert config.daily_budget_cny == 100.0
    assert config.bot_daily_budget_cny == 30.0
    assert config.approval_threshold_cny == 100.0
    assert config.owner_threshold_cny == 200.0
    assert config.monthly_budget_cny == 3000.0
    assert config.monthly_owner_ratio == 0.9
    assert config.input_price_per_1k_cny == 0.001
    assert config.output_price_per_1k_cny == 0.002


def test_env_overrides_every_cost_constraint():
    config = CostControlConfig.from_env(
        {
            "CCP_COST_CONTROL": "0",
            "CCP_CTX_MAX_TOKENS": "12345",
            "CCP_MAX_STEPS_PER_TURN": "7",
            "CCP_MAX_DELEGATION_DEPTH": "0",
            "CCP_PRO_MODEL": "custom-pro",
            "CCP_FALLBACK_MODEL": "custom-flash",
            "CCP_PRO_WHITELIST": "bot-a,bot-b",
            "CCP_DAILY_BUDGET_CNY": "88.5",
            "CCP_BOT_DAILY_BUDGET_CNY": "12",
            "CCP_APPROVAL_THRESHOLD_CNY": "90",
            "CCP_OWNER_THRESHOLD_CNY": "180",
            "CCP_MONTHLY_BUDGET_CNY": "900",
            "CCP_MONTHLY_OWNER_RATIO": "0.8",
        }
    )
    assert config.enabled is False
    assert config.context_max_tokens == 12345
    assert config.max_steps_per_turn == 7
    assert config.max_delegation_depth == 0
    assert config.pro_model == "custom-pro"
    assert config.fallback_model == "custom-flash"
    assert config.pro_whitelist == ("bot-a", "bot-b")
    assert config.daily_budget_cny == 88.5
    assert config.bot_daily_budget_cny == 12.0
    assert config.approval_threshold_cny == 90.0
    assert config.owner_threshold_cny == 180.0
    assert config.monthly_budget_cny == 900.0
    assert config.monthly_owner_ratio == 0.8


def test_from_settings_reads_cost_attributes():
    class Settings:
        cost_control_enabled = True
        cost_context_max_tokens = 400_000
        cost_max_steps_per_turn = 120
        cost_max_delegation_depth = 1
        cost_pro_model = "deepseek-v4-pro"
        cost_fallback_model = "deepseek-flash"
        cost_pro_whitelist = ["bot-x"]
        cost_daily_budget_cny = 100
        cost_bot_daily_budget_cny = 30
        cost_approval_threshold_cny = 100
        cost_owner_threshold_cny = 200
        cost_monthly_budget_cny = 3000
        cost_monthly_owner_ratio = 0.9

    config = CostControlConfig.from_settings(Settings())
    assert config.pro_whitelist == ("bot-x",)
    assert config.context_max_tokens == 400_000


def test_invalid_config_is_rejected():
    with pytest.raises(ValueError):
        CostControlConfig(context_max_tokens=0)
    with pytest.raises(ValueError):
        CostControlConfig(max_steps_per_turn=0)
    with pytest.raises(ValueError):
        CostControlConfig(approval_threshold_cny=250, owner_threshold_cny=200)
    with pytest.raises(ValueError):
        CostControlConfig(monthly_owner_ratio=1.2)


def test_snapshot_exposes_all_five_constraint_groups():
    snapshot = make_policy().snapshot()
    constraints = snapshot["constraints"]
    assert {"context", "steps", "delegation", "model", "budget"} <= set(constraints)
    assert constraints["context"]["max_tokens"] == 400_000
    assert constraints["steps"]["max_per_turn"] == 120
    assert constraints["delegation"]["max_depth"] == 1
    assert constraints["model"]["whitelist"] == ["abae6a7a-8a53-4f06-890b-f3ab913fb87d"]
    assert constraints["budget"]["daily_cny"] == 100.0
    assert constraints["budget"]["self_approval_forbidden"]["xiaomeng_bot_id"] == XIAOMENG_BOT_ID
    assert constraints["sensitive_actions"]["auto_action"] is False


# -------------------------------------------------------------------- context
def test_context_at_limit_is_allowed():
    decision = make_policy().check_context(400_000, bot_id="bot-a")
    assert decision.allowed is True
    assert decision.code == "CONTEXT_WITHIN_LIMIT"


def test_context_over_limit_requires_compression():
    with pytest.raises(CostControlError) as caught:
        make_policy().check_context(400_001, bot_id="bot-a", turn_id="turn-1")
    assert caught.value.code == "CONTEXT_COMPRESSION_REQUIRED"
    assert caught.value.http_status == 413
    assert "400001" in caught.value.message
    assert "压缩" in caught.value.hint


def test_context_compressed_back_under_limit_is_allowed():
    decision = make_policy().check_context(
        500_000, bot_id="bot-a", turn_id="turn-1", compressed_tokens=399_999
    )
    assert decision.allowed is True
    assert decision.action == "compressed"
    assert decision.details["compressed_tokens"] == 399_999


def test_context_compression_failure_is_terminal():
    with pytest.raises(CostControlError) as caught:
        make_policy().check_context(500_000, compressed_tokens=450_000, turn_id="turn-1")
    assert caught.value.code == "CONTEXT_COMPRESSION_FAILED"
    assert "终止" in caught.value.message


def test_estimate_tokens_handles_cjk_and_latin():
    assert estimate_text_tokens("") == 0
    assert estimate_text_tokens("你好") == 2
    assert estimate_text_tokens("abcd") == 1
    assert estimate_text_tokens("你好world") == 4


def test_compress_messages_keeps_system_and_last_message():
    system = {"role": "system", "content": "系统设定" * 10}
    old = [{"role": "user", "content": "旧消息" * 50} for _ in range(8)]
    messages = [system] + old + [{"role": "user", "content": "最后一条"}]
    result = compress_messages(messages, max_tokens=200)
    assert result.ok is True
    assert result.after_tokens <= 200
    assert result.messages[0] == system
    assert result.messages[-1] == messages[-1]
    assert result.dropped_messages > 0


def test_compress_messages_fails_when_system_plus_last_exceeds_limit():
    messages = [
        {"role": "system", "content": "系统" * 1000},
        {"role": "user", "content": "最后一条"},
    ]
    result = compress_messages(messages, max_tokens=100)
    assert result.ok is False
    assert "exceeds_limit" in result.reason


# ---------------------------------------------------------------------- steps
def test_round_guard_allows_120_steps_and_rejects_121():
    guard = RoundGuard(make_policy(), turn_id="turn-1")
    for step in range(1, 121):
        decision = guard.next_step()
        assert decision.allowed is True
        assert decision.details["step"] == step
        assert decision.details["remaining"] == 120 - step
    assert guard.step == 120
    with pytest.raises(CostControlError) as caught:
        guard.next_step()
    assert caught.value.code == "STEP_LIMIT_EXCEEDED"
    assert caught.value.http_status == 429
    assert "120" in caught.value.message and "121" in caught.value.message
    assert "turn-1" in caught.value.message
    assert guard.step == 121


def test_step_zero_is_invalid():
    with pytest.raises(ValueError):
        make_policy().check_step(0)


# ---------------------------------------------------------------- delegation
def test_delegation_depth_one_is_allowed():
    policy = make_policy()
    assert policy.check_delegation(0, parent_bot_id="a", child_bot_id="b").allowed is True
    decision = policy.check_delegation(1, parent_bot_id="a", child_bot_id="b")
    assert decision.allowed is True
    assert decision.details["auto_reassign"] is False


def test_delegation_depth_two_is_rejected_without_reassign():
    with pytest.raises(CostControlError) as caught:
        make_policy().check_delegation(2, parent_bot_id="a", child_bot_id="b")
    assert caught.value.code == "DELEGATION_DEPTH_EXCEEDED"
    assert caught.value.http_status == 409
    assert "不自动改派" in caught.value.hint
    assert caught.value.details["auto_reassign"] is False


def test_delegation_negative_depth_is_invalid():
    with pytest.raises(ValueError):
        make_policy().check_delegation(-1)


# ---------------------------------------------------------------------- model
def test_v4pro_is_allowed_for_whitelisted_bot():
    decision = make_policy().resolve_model(
        "abae6a7a-8a53-4f06-890b-f3ab913fb87d", "deepseek-v4-pro"
    )
    assert decision.details["whitelisted"] is True
    assert decision.details["downgraded"] is False
    assert decision.details["effective_model"] == "deepseek-v4-pro"


def test_v4pro_is_downgraded_for_other_bots():
    decision = make_policy().resolve_model("bot-other", "deepseek-v4-pro")
    assert decision.action == "downgrade"
    assert decision.details["downgraded"] is True
    assert decision.details["effective_model"] == "deepseek-flash"
    assert decision.code == "MODEL_DOWNGRADED"


def test_v4pro_alias_is_still_whitelisted():
    decision = make_policy().resolve_model(
        "ABAE6A7A-8A53-4F06-890B-F3AB913FB87D", "V4-Pro"
    )
    assert decision.details["downgraded"] is False


def test_non_pro_model_is_untouched():
    decision = make_policy().resolve_model("bot-other", "deepseek-chat")
    assert decision.code == "MODEL_AS_REQUESTED"
    assert decision.details["effective_model"] == "deepseek-chat"


# --------------------------------------------------------------------- budget
def test_budget_under_both_limits_is_autonomous():
    decision = make_policy().check_budget(
        bot_id="bot-a", projected_global_cny=99.99, projected_bot_cny=29.99
    )
    assert decision.allowed is True
    assert decision.approver == "none"
    assert decision.code == "BUDGET_ALLOWED"


def test_budget_100_to_200_needs_xiaomeng():
    decision = make_policy().check_budget(bot_id="bot-a", projected_global_cny=100)
    assert decision.allowed is False
    assert decision.approver == "xiaomeng"
    assert decision.requires_approval is True
    assert decision.details["approval_reason"] == "daily_100_200"

    decision = make_policy().check_budget(bot_id="bot-a", projected_global_cny=200)
    assert decision.approver == "xiaomeng"


def test_budget_over_200_needs_owner():
    decision = make_policy().check_budget(bot_id="bot-a", projected_global_cny=200.01)
    assert decision.allowed is False
    assert decision.approver == "owner"
    assert decision.details["approval_reason"] == "daily_over_owner_threshold"


def test_single_bot_over_30_needs_xiaomeng():
    decision = make_policy().check_budget(
        bot_id="bot-a", projected_global_cny=50, projected_bot_cny=30.01
    )
    assert decision.allowed is False
    assert decision.approver == "xiaomeng"
    assert decision.details["approval_reason"] == "bot_daily_over_threshold"


def test_monthly_90_percent_needs_owner_even_below_daily_cap():
    decision = make_policy().check_budget(
        bot_id="bot-a",
        projected_global_cny=10,
        projected_bot_cny=10,
        projected_month_cny=2700,
    )
    assert decision.allowed is False
    assert decision.approver == "owner"
    assert decision.details["approval_reason"] == "monthly_90pct"
    assert decision.details["approval_line_cny"] == 2700.0


def test_monthly_below_90_percent_stays_autonomous():
    decision = make_policy().check_budget(
        bot_id="bot-a",
        projected_global_cny=10,
        projected_bot_cny=10,
        projected_month_cny=2699.99,
    )
    assert decision.allowed is True


def test_xiaomeng_over_30_is_escalated_to_owner_not_self_approved():
    decision = make_policy().check_budget(
        bot_id=XIAOMENG_BOT_ID,
        projected_global_cny=50,
        projected_bot_cny=30.01,
    )
    assert decision.allowed is False
    assert decision.approver == "owner"
    assert decision.details["approval_reason"] == "bot_daily_over_threshold"
    assert decision.details["self_approval_blocked"] is True
    assert "不得自批" in decision.reason


def test_xiaomeng_in_100_to_200_is_escalated_to_owner():
    decision = make_policy().check_budget(
        bot_id=XIAOMENG_BOT_ID,
        projected_global_cny=150,
        projected_bot_cny=10,
    )
    assert decision.allowed is False
    assert decision.approver == "owner"
    assert decision.details["approval_reason"] == "daily_100_200"
    assert decision.details["self_approval_blocked"] is True


def test_xiaomeng_under_limits_stays_autonomous():
    decision = make_policy().check_budget(
        bot_id=XIAOMENG_BOT_ID,
        projected_global_cny=50,
        projected_bot_cny=10,
    )
    assert decision.allowed is True
    assert decision.approver == "none"


# ---------------------------------------------------------- sensitive actions
@pytest.mark.parametrize("action", ["new_key", "create_key", "recharge", "top_up"])
def test_sensitive_actions_require_owner_and_never_auto_run(action):
    decision = make_policy().check_sensitive_action(action)
    assert decision.allowed is False
    assert decision.approver == "owner"
    assert decision.auto_action is False
    assert decision.code == "OWNER_SIGNOFF_REQUIRED"


def test_read_only_action_is_not_sensitive():
    decision = make_policy().check_sensitive_action("list_models")
    assert decision.allowed is True
    assert decision.code == "NO_SENSITIVE_ACTION"


# ---------------------------------------------------------------------- misc
def test_event_payload_carries_code_reason_and_details():
    decision = make_policy().resolve_model("bot-other", "deepseek-v4-pro")
    payload = event_for_decision("cost.model.downgraded", decision, bot_id="bot-other")
    assert payload["kind"] == "cost.model.downgraded"
    assert payload["code"] == "MODEL_DOWNGRADED"
    assert payload["effective_model"] == "deepseek-flash"
    assert payload["bot_id"] == "bot-other"


def test_disabled_policy_does_not_block_any_surface():
    policy = make_policy(enabled=False)
    assert policy.check_context(999_999).allowed is True
    assert policy.check_step(999).allowed is True
    assert policy.check_delegation(9).allowed is True
    assert policy.resolve_model("bot-other", "deepseek-v4-pro").details["downgraded"] is False
    assert policy.check_budget(projected_global_cny=999).allowed is True
