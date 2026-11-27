import datetime as dt
from pathlib import Path
from unittest.mock import patch

from ccp.services.strategies import RateLimiter, StrategyStore, decide, group_allowed

GROUPS = {"weekdays": [1, 2, 3, 4, 5, 6, 7], "start": 0, "end": 24}


def ts_at(hour: int) -> float:
    return dt.datetime(2026, 11, 21, hour, 0, 0).timestamp()


def group_event(group_id: int, at_me: bool = True, text: str = "这个怎么弄？") -> dict:
    return {
        "session_id": f"qq:group:{group_id}",
        "payload": {
            "text": text,
            "at_me": at_me,
            "mentions": [],
            "chat": {"type": "group", "name": str(group_id)},
        },
    }


def private_event() -> dict:
    return {
        "session_id": "qq:private:2472674814",
        "payload": {"text": "在吗", "at_me": False, "mentions": [], "chat": {"type": "private"}},
    }


def bot(groups=(111,), duty=None, proactive="faq") -> dict:
    # groups 已废弃：仅为确认旧键不再参与判定。
    return {
        "id": "bot_test",
        "config": {
            "groups": list(groups),
            "strategy_passive": "mention",
            "strategy_proactive": proactive,
            "duty": duty or GROUPS,
        },
    }


def policy(group_id=111, **overrides) -> dict:
    value = {
        "group_id": str(group_id),
        "enabled": True,
        "bot_id": "bot_test",
        "proactive_enabled": True,
        "hourly_cap": 5,
        "daily_cap": 30,
        "recruit_enabled": False,
    }
    value.update(overrides)
    return value


def run_decide(event, payload_bot=None, hour=12, limiter=None, store=None, group_policy="auto"):
    store = store or StrategyStore(Path("unused-strategies.json"))
    limiter = limiter or RateLimiter()
    if group_policy == "auto":
        group_policy = policy(event["session_id"].rsplit(":", 1)[-1]) if ":group:" in event["session_id"] else None
    with patch("ccp.services.strategies.time.time", return_value=ts_at(hour)):
        return decide(
            bot=payload_bot or bot(),
            event=event,
            text=event["payload"]["text"],
            is_group=event["payload"]["chat"]["type"] == "group",
            at_me=bool(event["payload"]["at_me"]),
            mentions=[],
            store=store,
            limiter=limiter,
            fallback_mention=True,
            group_policy=group_policy,
        )


def test_group_in_whitelist_allowed():
    allowed, hit = run_decide(group_event(111))
    assert allowed and hit == "mention"


def test_legacy_bot_config_groups_no_longer_authorize():
    # bot.config.groups 已迁移，不再参与判定；没 policy 就是未授权。
    assert group_allowed(None, group_event(111)) is False
    allowed, hit = run_decide(group_event(111), group_policy=None)
    assert not allowed and hit == "group_not_allowed"


def test_group_not_in_whitelist_denied_even_at_me():
    allowed, hit = run_decide(group_event(222), group_policy=None)
    assert not allowed and hit == "group_not_allowed"


def test_disabled_group_denied():
    allowed, hit = run_decide(group_event(111), group_policy=policy(111, enabled=False))
    assert not allowed and hit == "group_not_allowed"


def test_private_chat_not_blocked_by_group_whitelist():
    allowed, hit = run_decide(private_event(), payload_bot=bot(groups=()), group_policy=None)
    assert allowed and hit == "mention"


def test_passive_mention_cooldown_enforced():
    limiter = RateLimiter()
    first, _ = run_decide(group_event(111), limiter=limiter)
    second, _ = run_decide(group_event(111), limiter=limiter)
    assert first is True
    assert second is False


def test_night_allows_passive_but_blocks_proactive():
    allowed, hit = run_decide(group_event(111, at_me=True), hour=2)
    assert allowed and hit == "mention"
    allowed, hit = run_decide(group_event(111, at_me=False), hour=2)
    assert not allowed and hit == "night_proactive_off"


def test_daytime_question_can_hit_proactive():
    allowed, hit = run_decide(group_event(111, at_me=False), hour=12)
    assert allowed and hit == "faq"


def test_group_proactive_switch_off_blocks_non_at_but_allows_at():
    off = policy(111, proactive_enabled=False)
    allowed, hit = run_decide(group_event(111, at_me=False), group_policy=off)
    assert not allowed and hit == "group_proactive_off"
    allowed, hit = run_decide(group_event(111, at_me=True), group_policy=off)
    assert allowed and hit == "mention"


def test_group_hourly_cap_limits_proactive():
    limiter = RateLimiter()
    capped = policy(111, hourly_cap=1, daily_cap=30)
    first, _ = run_decide(group_event(111, at_me=False), limiter=limiter, group_policy=capped)
    second, _ = run_decide(group_event(111, at_me=False), limiter=limiter, group_policy=capped)
    assert first is True
    assert second is False


def test_two_groups_have_independent_caps():
    limiter = RateLimiter()
    capped = policy(111, hourly_cap=1, daily_cap=30)
    other = policy(222, hourly_cap=1, daily_cap=30)
    assert run_decide(group_event(111, at_me=False), limiter=limiter, group_policy=capped)[0] is True
    assert run_decide(group_event(111, at_me=False), limiter=limiter, group_policy=capped)[0] is False
    # 222 不受 111 的限流影响。
    assert run_decide(group_event(222, at_me=False), limiter=limiter, group_policy=other)[0] is True


def test_duty_window_blocks_passive_at_night():
    duty = {"weekdays": [1, 2, 3, 4, 5, 6, 7], "start": 9, "end": 23}
    allowed, hit = run_decide(
        group_event(111, at_me=True), payload_bot=bot(duty=duty), hour=2
    )
    assert not allowed and hit == "duty_off"


def test_bot_strategy_override_does_not_affect_other_bot():
    limiter = RateLimiter()
    a = bot()
    a["id"] = "bot-a"
    a["config"]["strategy_overrides"] = {"faq": {"cooldown_s": 100}}
    b = bot()
    b["id"] = "bot-b"
    b["config"]["strategy_overrides"] = {"faq": {"cooldown_s": 0}}
    assert run_decide(group_event(111, at_me=False), payload_bot=a, limiter=limiter)[0] is True
    # A 自己 100s 冷却生效
    assert run_decide(group_event(111, at_me=False), payload_bot=a, limiter=limiter)[0] is False
    # B 的覆盖为 0，不受 A 影响；222 也是另一个会话
    assert run_decide(group_event(222, at_me=False), payload_bot=b, limiter=limiter)[0] is True
    assert run_decide(group_event(222, at_me=False), payload_bot=b, limiter=limiter)[0] is True
