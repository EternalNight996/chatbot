"""R1 / A3：分层配置优先级与机器人隔离。"""
from __future__ import annotations

from ccp.config_layers import DEFAULTS, resolve_config


def bot(bot_id: str, **config) -> dict:
    return {
        "id": bot_id,
        "name": bot_id,
        "persona": config.pop("persona", ""),
        "config": config,
    }


def policy(**overrides) -> dict:
    value = {
        "group_id": "111",
        "bot_id": "bot-a",
        "enabled": True,
        "proactive_enabled": True,
        "hourly_cap": 5,
        "daily_cap": 30,
        "recruit_enabled": False,
    }
    value.update(overrides)
    return value


def test_priority_default_bot_group():
    a = bot("bot-a", llm_model="model-a", hourly_cap=9, persona="A 的人设")
    base = resolve_config(a)
    assert base["llm_model"] == "model-a"
    assert base["hourly_cap"] == 9
    assert base["persona"] == "A 的人设"

    grouped = resolve_config(a, policy(hourly_cap=2, daily_cap=7, persona_override="群里的人设"))
    assert grouped["hourly_cap"] == 2
    assert grouped["daily_cap"] == 7
    assert grouped["persona"] == "群里的人设"
    # 群配置不能改模型
    assert grouped["llm_model"] == "model-a"


def test_global_defaults_sit_below_bot():
    a = bot("bot-a", llm_model="bot-model")
    cfg = resolve_config(a, global_defaults={"llm_model": "global-model", "cooldown_s": 3})
    assert cfg["llm_model"] == "bot-model"
    assert cfg["cooldown_s"] == 3
    assert DEFAULTS["strategy_passive"] == "mention"


def test_max_tokens_defaults_large_and_bot_can_override():
    assert DEFAULTS["max_tokens"] == 1500
    assert resolve_config(bot("bot-a"))["max_tokens"] == 1500
    assert resolve_config(bot("bot-b", max_tokens=2400))["max_tokens"] == 2400


def test_bot_a_change_does_not_affect_bot_b():
    a = bot("bot-a", llm_model="model-a", strategy_proactive="off", persona="A")
    b = bot("bot-b", llm_model="model-b", strategy_proactive="faq", persona="B")
    before_b = resolve_config(b)
    resolve_config(a, policy(hourly_cap=1, proactive_enabled=False))
    after_b = resolve_config(b)
    assert before_b == after_b
    assert after_b["llm_model"] == "model-b"
    assert after_b["strategy_proactive"] == "faq"
    assert after_b["persona"] == "B"


def test_group_proactive_switch_overrides_bot_but_not_other_bot():
    a = bot("bot-a", strategy_proactive="faq")
    b = bot("bot-b", strategy_proactive="faq")
    assert resolve_config(a, policy(proactive_enabled=False))["strategy_proactive"] == "off"
    assert resolve_config(b)["strategy_proactive"] == "faq"


def test_shift_window_and_recruit_are_group_scoped():
    a = bot("bot-a")
    cfg = resolve_config(
        a,
        policy(
            shift={"weekdays": [1, 2, 3], "start": 9, "end": 18},
            recruit_enabled=True,
        ),
    )
    assert cfg["duty"] == {"weekdays": [1, 2, 3], "start": 9, "end": 18}
    assert cfg["recruit_enabled"] is True


def test_missing_group_config_uses_bot_values():
    a = bot("bot-a", hourly_cap=11, daily_cap=22)
    cfg = resolve_config(a, None)
    assert cfg["hourly_cap"] == 11
    assert cfg["daily_cap"] == 22
    assert cfg["duty"] is None


def test_capability_switches_are_bot_scoped_and_proactive_master_wins():
    a = bot(
        "bot-a",
        web_search=False,
        proactive_enabled=False,
        mention_reply_enabled=False,
        vision_enabled=True,
        image_gen_enabled=True,
        emoji_enabled=True,
        voice_enabled=True,
    )
    cfg = resolve_config(a, policy(proactive_enabled=True, strategy_proactive="faq"))
    assert cfg["web_search"] is False
    assert cfg["proactive_enabled"] is False
    # bot 级主动回复总开关优先于群级；群级 true 不能把它重新打开
    assert cfg["strategy_proactive"] == "off"
    assert cfg["mention_reply_enabled"] is False
    assert cfg["vision_enabled"] is True
    assert cfg["image_gen_enabled"] is True
    assert cfg["emoji_enabled"] is True
    assert cfg["voice_enabled"] is True

    b = bot("bot-b")
    cfg_b = resolve_config(b, None)
    assert cfg_b["proactive_enabled"] is True
    assert cfg_b["mention_reply_enabled"] is True
    assert cfg_b["vision_enabled"] is False
    assert cfg_b["image_gen_enabled"] is False
    assert cfg_b["emoji_enabled"] is False
    assert cfg_b["voice_enabled"] is False
