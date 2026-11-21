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


def bot(groups=(111,), duty=None, proactive="faq"):
    return {
        "id": "bot_test",
        "config": {
            "groups": list(groups),
            "strategy_passive": "mention",
            "strategy_proactive": proactive,
            "duty": duty or GROUPS,
        },
    }


def run_decide(event, payload_bot=None, hour=12, limiter=None, store=None):
    store = store or StrategyStore(Path("unused-strategies.json"))
    limiter = limiter or RateLimiter()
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
        )


def test_group_in_whitelist_allowed():
    allowed, hit = run_decide(group_event(111))
    assert allowed and hit == "mention"


def test_group_not_in_whitelist_denied_even_at_me():
    allowed, hit = run_decide(group_event(222))
    assert not allowed and hit == "group_not_allowed"


def test_missing_whitelist_denies_all_groups():
    assert group_allowed({"config": {}}, group_event(111)) is False
    allowed, hit = run_decide(group_event(111), payload_bot=bot(groups=()))
    assert not allowed and hit == "group_not_allowed"


def test_private_chat_not_blocked_by_group_whitelist():
    allowed, hit = run_decide(private_event(), payload_bot=bot(groups=()))
    assert allowed and hit == "mention"


def test_passive_mention_cooldown_enforced():
    limiter = RateLimiter()
    first, _ = run_decide(group_event(111), limiter=limiter)
    second, _ = run_decide(group_event(111), limiter=limiter)
    assert first is True
    assert second is False


def test_night_allows_passive_but_blocks_proactive():
    # 02:00 被 @：允许被动回复
    allowed, hit = run_decide(group_event(111, at_me=True), hour=2)
    assert allowed and hit == "mention"
    # 02:00 未被 @ 的提问：夜间主动策略硬关闭
    allowed, hit = run_decide(group_event(111, at_me=False), hour=2)
    assert not allowed and hit == "night_proactive_off"


def test_daytime_question_can_hit_proactive():
    allowed, hit = run_decide(group_event(111, at_me=False), hour=12)
    assert allowed and hit == "faq"


def test_duty_window_blocks_passive_at_night():
    duty = {"weekdays": [1, 2, 3, 4, 5, 6, 7], "start": 9, "end": 23}
    allowed, hit = run_decide(group_event(111, at_me=True), payload_bot=bot(duty=duty), hour=2)
    assert not allowed and hit == "duty_off"
