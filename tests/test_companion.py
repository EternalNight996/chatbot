"""陪聊策略 companion：控频、去 AI 味、防误触与防连回。

所有用例使用固定本地时间（2026-11-21 20:00）和显式 now，不依赖运行时钟。
"""
from __future__ import annotations

import time
from pathlib import Path

from ccp.adapters.onebot import OneBotAdapter
from ccp.services.strategies import RateLimiter, StrategyStore, decide

DAY = time.mktime((2026, 11, 21, 20, 0, 0, 0, 0, -1))
NIGHT = time.mktime((2026, 11, 21, 2, 0, 0, 0, 0, -1))
DUTY = {"weekdays": [1, 2, 3, 4, 5, 6, 7], "start": 0, "end": 24}


def make_store(tmp_path: Path, **overrides) -> StrategyStore:
    store = StrategyStore(tmp_path / "strategies.json")
    if overrides:
        store.update("companion", overrides)
    return store


def make_event(
    text: str,
    *,
    user: str = "555",
    is_bot: bool = False,
    at_me: bool = False,
    mentions: list[str] | None = None,
    session_id: str = "qq:group:111",
) -> dict:
    return {
        "session_id": session_id,
        "payload": {
            "text": text,
            "at_me": at_me,
            "mentions": list(mentions or []),
            "is_bot": is_bot,
            "user": {"id": str(user), "name": "阿明", "is_bot": is_bot},
            "chat": {"type": "group", "id": "111"},
        },
    }


def call(
    store: StrategyStore,
    limiter: RateLimiter,
    text: str,
    *,
    now: float = DAY,
    user: str = "555",
    is_bot: bool = False,
    at_me: bool = False,
    mentions: list[str] | None = None,
    bot_ids: list[str] | None = None,
    groups: list[int] | None = None,
    duty: dict | None = None,
) -> tuple[bool, str]:
    bot = {
        "id": "bot-1",
        "work_state": "working",
        "config": {
            "groups": [111] if groups is None else groups,
            "strategy_passive": "mention",
            "strategy_proactive": "companion",
            "duty": DUTY if duty is None else duty,
            "bot_ids": list(bot_ids or []),
        },
    }
    return decide(
        bot=bot,
        event=make_event(text, user=user, is_bot=is_bot, at_me=at_me, mentions=mentions),
        text=text,
        is_group=True,
        at_me=at_me,
        mentions=list(mentions or []),
        store=store,
        limiter=limiter,
        now=now,
    )


# ------------------------------------------------------------------ 默认值


def test_companion_preset_defaults(tmp_path):
    preset = StrategyStore(tmp_path / "strategies.json").get("companion")
    assert preset is not None
    assert preset["kind"] == "proactive"
    assert preset["trigger"] == "ambient"
    assert preset["prob"] == 0.5
    assert preset["cooldown_s"] == 150
    assert preset["hourly_cap"] == 5
    assert preset["daily_cap"] == 30
    assert preset["active_hours"] == "8-23"
    assert preset["desc"] == "陪聊+答疑"


# ------------------------------------------------------------ 陪聊频控与提问


def test_plain_chat_allowed_then_cooldown(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    allowed, strategy = call(store, limiter, "大家晚上好", user="501", now=DAY)
    assert (allowed, strategy) == (True, "companion")

    blocked, _ = call(store, limiter, "今天人真多", user="502", now=DAY + 10)
    assert blocked is False, "150 秒冷却内不应继续陪聊"

    again, _ = call(store, limiter, "都吃了吗", user="503", now=DAY + 151)
    assert again is True, "冷却结束后应恢复陪聊"


def test_question_bypasses_companion_cooldown(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "晚上好呀", user="501", now=DAY)[0] is True
    assert call(store, limiter, "随便聊聊", user="502", now=DAY + 10)[0] is False

    answered, strategy = call(store, limiter, "这个报错怎么解决？", user="503", now=DAY + 11)
    assert (answered, strategy) == (True, "companion"), "提问通道不受陪聊冷却影响"


def test_question_channel_rate_limits(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    results = [
        call(store, limiter, "为什么连不上？", user="u%d" % i, now=DAY + i * 20)[0]
        for i in range(8)
    ]
    assert results == [True] * 8, "15 秒冷却之外、8 次/小时内应全部放行"

    ninth, _ = call(store, limiter, "还在吗？", user="u9", now=DAY + 160)
    assert ninth is False, "第 9 次应被 8/h 上限拦截"


def test_chat_probability_can_reject(tmp_path, monkeypatch):
    store = make_store(tmp_path, prob=0.5)
    limiter = RateLimiter()
    monkeypatch.setattr("ccp.services.strategies.random.random", lambda: 0.99)

    allowed, strategy = call(store, limiter, "今晚真安静", user="501", now=DAY)
    assert (allowed, strategy) == (False, "companion")


# ---------------------------------------------------------------- 三类误触


def test_bot_sender_rejected(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "在吗", is_bot=True, now=DAY)[0] is False
    assert call(store, limiter, "在吗", user="9001", bot_ids=["9001"], now=DAY)[0] is False


def test_command_prefix_rejected(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "/help", now=DAY)[0] is False
    assert call(store, limiter, "!签到", now=DAY)[0] is False


def test_pure_cq_media_rejected(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "[CQ:image,file=a.jpg]", now=DAY)[0] is False
    assert call(
        store, limiter, "[CQ:image,file=a.jpg][CQ:face,id=1]", now=DAY + 1
    )[0] is False
    assert call(
        store, limiter, "[CQ:record,file=a.amr][CQ:video,file=b.mp4]", now=DAY + 2
    )[0] is False
    assert call(
        store, limiter, "你看这张图 [CQ:image,file=a.jpg]", user="502", now=DAY + 3
    )[0] is True, "带文字的消息不是纯媒体，应进入陪聊"


def test_mention_other_rejected_but_at_self_allowed(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "你看他说的", mentions=["20002"], now=DAY)[0] is False
    allowed, strategy = call(
        store, limiter, "帮我看看", mentions=["10001"], at_me=True, now=DAY + 1
    )
    assert (allowed, strategy) == (True, "mention"), "@ 自己仍走被动必回通道"


# ------------------------------------------------------------ 夜间与连回


def test_night_only_replies_mentions(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "晚上好", now=NIGHT) == (False, "night_proactive_off")
    assert call(store, limiter, "为什么？", now=NIGHT) == (False, "night_proactive_off")

    allowed, strategy = call(
        store, limiter, "在吗", mentions=["10001"], at_me=True, now=NIGHT
    )
    assert (allowed, strategy) == (True, "mention"), "夜间 @ 仍然要回"


def test_same_user_three_in_a_row_muted_for_ten_minutes(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "第一条", user="501", now=DAY)[0] is True
    assert call(store, limiter, "第二条", user="501", now=DAY + 151)[0] is True

    third, _ = call(store, limiter, "第三条", user="501", now=DAY + 302)
    assert third is False, "同一人连续 3 条且已回复过，应停止接话"

    still_muted, _ = call(store, limiter, "第四条", user="501", now=DAY + 303)
    assert still_muted is False, "10 分钟静默窗口内继续拒"

    recovered, _ = call(store, limiter, "过了十分钟了", user="501", now=DAY + 903)
    assert recovered is True, "静默窗口结束后应恢复"


def test_other_sender_breaks_consecutive_streak(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "A 第一条", user="501", now=DAY)[0] is True
    assert call(store, limiter, "B 插一句", user="502", now=DAY + 1)[0] is False
    assert call(store, limiter, "A 第二条", user="501", now=DAY + 151)[0] is True
    assert call(store, limiter, "A 第三条", user="501", now=DAY + 302)[0] is True, (
        "换人后 A 的连续计数已重置，第三条不应触发连回静默"
    )


def test_adapter_carries_sender_is_bot():
    bot = {"id": "bot-1", "platform": "qq"}
    payload = {
        "post_type": "message",
        "message_type": "group",
        "message_id": 10001,
        "group_id": 111,
        "user_id": 9001,
        "self_id": 10001,
        "time": int(DAY),
        "sender": {"nickname": "另一个机器人", "is_bot": True},
        "message": [{"type": "text", "data": {"text": "机器人说话"}}],
    }
    event = OneBotAdapter._received_event(bot, payload)
    assert event["payload"]["is_bot"] is True
    assert event["payload"]["user"]["is_bot"] is True


def test_whitelist_and_duty_still_apply(tmp_path):
    store = make_store(tmp_path, prob=1.0)
    limiter = RateLimiter()

    assert call(store, limiter, "晚上好", groups=[222], now=DAY)[0] is False
    assert call(
        store, limiter, "晚上好", duty={"weekdays": [1], "start": 9, "end": 10}, now=DAY
    )[0] is False
