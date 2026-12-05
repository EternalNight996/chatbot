"""分层配置：全局默认 < 单机器人配置 < 单群配置。

用途：
- 机器人配置不再依赖 data/ai.json、data/runtime.json 这类全局键；
- 群级覆盖只允许写进 group_channels 表，由后台 API 修改；
- 解析顺序固定，单元测试锁定（见 tests/test_r1_config_layers.py）。
"""
from __future__ import annotations

import json
from typing import Any

# 全局默认值（代码内唯一一份；迁移清单见 docs/design/v1.6.0-r1/MIGRATION.md）
DEFAULTS: dict[str, Any] = {
    "llm_provider": "",
    "llm_model": "",
    "model": "",
    "ai_enabled": True,
    "strategy_passive": "mention",
    "strategy_proactive": "faq",
    "ai_require_mention": True,
    "cooldown_s": 8,
    "max_tokens": 1500,
    "active_hours": "8-23",
    "hourly_cap": 5,
    "daily_cap": 30,
    "rate_limits": {"hourly": 5, "daily": 30},
    "persona": "",
    "persona_profile": {},
    "reply_policy": {},
    "recommend_enabled": False,
    "recruit_enabled": False,
    "duty": None,
    # 机器人能力开关（群级不可覆盖；None=继承全局联网设置）
    "web_search": None,
    "proactive_enabled": True,
    "mention_reply_enabled": True,
    "vision_enabled": False,
    "image_gen_enabled": False,
    "emoji_enabled": False,
    "voice_enabled": False,
    "tts_provider": "edge",
    "tts_voice": "zh-CN-XiaoxiaoNeural",
    "tts_base": "",
    "tts_model": "tts-1",
    "tts_key": "",
    "tts_rate": "+0%",
}

# 单群可覆盖的键；其他键只能落在单机器人配置，防止群配置越权改模型/密钥。
GROUP_OVERRIDE_KEYS = frozenset(
    {
        "strategy_passive",
        "strategy_proactive",
        "active_hours",
        "hourly_cap",
        "daily_cap",
        "persona",
        "recruit_enabled",
        "duty",
    }
)

# 旧的全局设置键 → 新的单机器人配置键。None 表示按同值迁移。
GLOBAL_TO_BOT_KEYS: dict[str, str | None] = {
    "llm_provider": None,
    "llm_model": None,
    "ai_enabled": None,
    "ai_require_mention": "ai_require_mention",
    "ai_cooldown": "cooldown_s",
    "ai_max_tokens": "max_tokens",
    "ai_proactive_enabled": "proactive_enabled",
    "ai_proactive_interval": "proactive_interval_min",
    "ai_proactive_sessions": "proactive_sessions",
    "ai_proactive_prompt": "proactive_prompt",
}


def _as_dict(config: Any) -> dict:
    if isinstance(config, dict):
        return dict(config)
    if isinstance(config, str) and config.strip():
        try:
            value = json.loads(config)
            return value if isinstance(value, dict) else {}
        except (ValueError, TypeError):
            return {}
    return {}


def _duty(value: Any) -> dict | None:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else None
        except (ValueError, TypeError):
            return None
    return None


def resolve_config(
    bot: dict | None,
    group: dict | None = None,
    *,
    global_defaults: dict | None = None,
) -> dict:
    """固定优先级：代码默认 < 全局默认 < bot.config < 单群配置。

    v1.6 新五键在这里映射到运行时旧键：model→llm_model、
    rate_limits.{hourly,daily}→hourly_cap/daily_cap；reply_policy 由
    AutoReply 读取 max_chars。recommend_enabled 仅存，A-07 前不生效。
    """
    cfg = {
        key: (dict(value) if isinstance(value, dict) else value)
        for key, value in DEFAULTS.items()
    }
    if global_defaults:
        for key, value in global_defaults.items():
            if value is not None and value != "":
                cfg[key] = value
    raw_bot = _as_dict((bot or {}).get("config"))
    cfg.update(raw_bot)

    # v1.6 五键 → 现有运行键。
    model = str(cfg.get("model") or "").strip()
    legacy_model = str(cfg.get("llm_model") or "").strip()
    if model:
        cfg["llm_model"] = model
    elif legacy_model:
        cfg["model"] = legacy_model
    # 只有显式 rate_limits 才覆盖旧 hourly_cap/daily_cap；默认值不能压旧配置。
    explicit_rate = "rate_limits" in raw_bot or bool(
        global_defaults and "rate_limits" in global_defaults
    )
    if explicit_rate:
        rate_limits = _as_dict(cfg.get("rate_limits"))
        for key in ("hourly", "daily"):
            if key in rate_limits:
                cfg[f"{key}_cap"] = rate_limits[key]
    cfg["reply_policy"] = _as_dict(cfg.get("reply_policy"))
    cfg["persona_profile"] = _as_dict(cfg.get("persona_profile"))
    cfg["recommend_enabled"] = bool(cfg.get("recommend_enabled", False))

    # 机器人自己的 persona（bot 表 persona 列由 BotService 读成 persona 字段）。
    if (bot or {}).get("persona"):
        cfg["persona"] = str(bot["persona"])

    if group:
        if group.get("persona_override"):
            cfg["persona"] = str(group["persona_override"])
        if group.get("shift"):
            cfg["duty"] = _duty(group.get("shift")) or cfg.get("duty")
        if "proactive_enabled" in group:
            if not bool(group.get("proactive_enabled")):
                cfg["strategy_proactive"] = "off"
            elif cfg.get("strategy_proactive") in (None, "", "off"):
                cfg["strategy_proactive"] = "faq"
        for key in ("hourly_cap", "daily_cap", "recruit_enabled"):
            if key in group and group.get(key) is not None:
                cfg[key] = group[key]
        for key in ("strategy_passive", "strategy_proactive", "active_hours"):
            if group.get(key) not in (None, ""):
                cfg[key] = group[key]

    cfg["duty"] = _duty(cfg.get("duty"))
    cfg["ai_require_mention"] = bool(cfg.get("ai_require_mention", True))
    cfg["ai_enabled"] = bool(cfg.get("ai_enabled", True))
    cfg["recruit_enabled"] = bool(cfg.get("recruit_enabled", False))
    # 主动回复总开关：bot 级关闭优先于群级/策略级。
    if not bool(cfg.get("proactive_enabled", True)):
        cfg["strategy_proactive"] = "off"
    cfg["proactive_enabled"] = bool(cfg.get("proactive_enabled", True))
    cfg["mention_reply_enabled"] = bool(cfg.get("mention_reply_enabled", True))
    for key in ("vision_enabled", "image_gen_enabled", "emoji_enabled", "voice_enabled"):
        cfg[key] = bool(cfg.get(key, False))
    try:
        cfg["hourly_cap"] = max(0, int(cfg.get("hourly_cap") or 0))
        cfg["daily_cap"] = max(0, int(cfg.get("daily_cap") or 0))
        cfg["cooldown_s"] = max(0, int(cfg.get("cooldown_s") or 0))
        cfg["max_tokens"] = max(1, int(cfg.get("max_tokens") or 300))
    except (TypeError, ValueError):
        cfg["hourly_cap"] = 5
        cfg["daily_cap"] = 30
        cfg["cooldown_s"] = 8
        cfg["max_tokens"] = 300
    # effective 里 rate_limits 始终是最终生效的限额（含群级覆盖）。
    cfg["rate_limits"] = {
        "hourly": int(cfg["hourly_cap"]),
        "daily": int(cfg["daily_cap"]),
    }
    return cfg


def bot_only_config(cfg: dict) -> dict:
    """从解析结果还原可写回 bot.config 的部分（不含群级键）。"""
    out = {}
    for key in DEFAULTS:
        if key in cfg and key not in {"duty"}:
            out[key] = cfg[key]
    out["duty"] = cfg.get("duty")
    return out
