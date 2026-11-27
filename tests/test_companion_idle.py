"""v1.0.6 拟人化：拆条、引用、冷场开场决策。"""
from __future__ import annotations

import time

from ccp.services.companion import (
    TOPIC_POOL,
    CompanionState,
    gap_seconds,
    idle_decision,
    load_config,
    pick_topic,
    sent_today,
)
from ccp.services.humanize import build_segments, sanitize_opener, split_reply

DAY = time.mktime((2026, 11, 21, 12, 0, 0, 0, 0, -1))
NIGHT = time.mktime((2026, 11, 21, 2, 0, 0, 0, 0, -1))
CFG = {
    "enabled": True,
    "silence_min": 25,
    "daily_cap": 3,
    "min_gap_min": 60,
    "max_gap_min": 120,
    "active_hours": "8-23",
    "bot_busy_s": 120,
}


def test_split_short_reply_stays_one():
    assert split_reply("这个我试过，能跑") == ["这个我试过，能跑"]


def test_split_long_reply_into_two_without_losing_text():
    text = "第一句先说结论。第二句补充原因，顺便说下怎么复现。第三句给个提醒。"
    parts = split_reply(text, max_len=20, max_parts=2)
    assert len(parts) == 2
    assert "".join(parts) == text


def test_split_respects_max_parts():
    text = "一。" * 30
    parts = split_reply(text, max_len=5, max_parts=2)
    assert len(parts) == 2


def test_sanitize_opener_strips_name_and_quotes():
    assert sanitize_opener('小梦：“行，先这么着”') == "行，先这么着"


def test_sanitize_opener_rejects_service_tone_and_group_greeting():
    assert sanitize_opener("您好，请问有什么可以帮您") == ""
    assert sanitize_opener("大家好，今天聊点啥") == ""
    assert sanitize_opener("在吗") == ""
    assert sanitize_opener("太长" * 50) == ""


def test_build_segments_order_reply_at_text():
    segs = build_segments("正文", at_qq="10001", reply_to="88")
    assert [s["type"] for s in segs] == ["reply", "at", "text"]
    assert segs[0]["data"]["id"] == "88"
    assert segs[1]["data"]["qq"] == "10001"
    assert segs[2]["data"]["text"].startswith(" ")


def test_build_segments_without_quote_or_at():
    segs = build_segments("正文")
    assert segs == [{"type": "text", "data": {"text": "正文"}}]


def test_idle_decision_requires_silence():
    ok, reason, _ = idle_decision(
        now=DAY,
        last_human=DAY - 5 * 60,
        last_bot=0,
        state={},
        cfg=CFG,
        sent_count=0,
    )
    assert (ok, reason) == (False, "not_silent")


def test_idle_decision_allows_after_silence():
    ok, reason, unanswered = idle_decision(
        now=DAY,
        last_human=DAY - 30 * 60,
        last_bot=DAY - 3600,
        state={},
        cfg=CFG,
        sent_count=0,
    )
    assert (ok, reason, unanswered) == (True, "ok", 0)


def test_idle_decision_blocks_night_and_cap():
    ok, reason, _ = idle_decision(
        now=NIGHT,
        last_human=NIGHT - 30 * 60,
        last_bot=0,
        state={},
        cfg=CFG,
        sent_count=0,
    )
    assert (ok, reason) == (False, "night")
    ok, reason, _ = idle_decision(
        now=DAY,
        last_human=DAY - 30 * 60,
        last_bot=0,
        state={},
        cfg=CFG,
        sent_count=3,
    )
    assert (ok, reason) == (False, "daily_cap")


def test_idle_decision_blocks_bot_busy():
    ok, reason, _ = idle_decision(
        now=DAY,
        last_human=DAY - 30 * 60,
        last_bot=DAY - 30,
        state={},
        cfg=CFG,
        sent_count=0,
    )
    assert (ok, reason) == (False, "bot_busy")


class MinRng:
    def randint(self, low, high):
        return low


def test_idle_decision_gap_then_backoff():
    last_sent = DAY - 30 * 60
    ok, reason, unanswered = idle_decision(
        now=DAY,
        last_human=last_sent - 60,
        last_bot=last_sent,
        state={"last_sent_at": last_sent, "unanswered": 0},
        cfg=CFG,
        sent_count=1,
        rng=MinRng(),
    )
    assert (ok, reason, unanswered) == (False, "gap", 1)

    ok, reason, unanswered = idle_decision(
        now=DAY + 5 * 3600,
        last_human=last_sent - 60,
        last_bot=last_sent,
        state={"last_sent_at": last_sent, "unanswered": 0},
        cfg=CFG,
        sent_count=1,
        rng=MinRng(),
    )
    assert ok is True
    assert unanswered == 1


def test_idle_decision_stops_after_three_unanswered():
    last_sent = DAY - 15 * 3600
    ok, reason, _ = idle_decision(
        now=DAY,
        last_human=last_sent - 60,
        last_bot=last_sent,
        state={"last_sent_at": last_sent, "unanswered": 2},
        cfg=CFG,
        sent_count=0,
    )
    assert (ok, reason) == (False, "backoff_exhausted")


def test_idle_decision_daily_cap():
    ok, reason, _ = idle_decision(
        now=DAY,
        last_human=DAY - 30 * 60,
        last_bot=0,
        state={},
        cfg=CFG,
        sent_count=3,
    )
    assert (ok, reason) == (False, "daily_cap")


def test_gap_seconds_backoff_ranges():
    assert 60 * 60 <= gap_seconds(0, CFG) <= 120 * 60
    assert 4 * 3600 <= gap_seconds(1, CFG) <= 10 * 3600
    assert 8 * 3600 <= gap_seconds(2, CFG) <= 20 * 3600
    assert 12 * 3600 <= gap_seconds(5, CFG) <= 24 * 3600


def test_sent_today_counts_only_today():
    assert sent_today([DAY, DAY - 86400], now=DAY) == 1


def test_pick_topic_avoids_recent():
    avoid = TOPIC_POOL[1:]
    assert pick_topic(avoid) == TOPIC_POOL[0]


def test_state_roundtrip_and_prune(tmp_path):
    path = tmp_path / "companion-state.json"
    state = CompanionState(path)
    state.put(
        "qq:group:1",
        {
            "last_sent_at": 123,
            "unanswered": 1,
            "sent": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            "recent_topics": [f"t{i}" for i in range(12)],
        },
    )
    again = CompanionState(path)
    got = again.get("qq:group:1")
    assert got["last_sent_at"] == 123
    assert got["unanswered"] == 1
    assert len(got["sent"]) <= 7  # 只保留 7 天内
    assert len(got["recent_topics"]) == 8


def test_load_config_reads_override(tmp_path):
    (tmp_path / "companion.json").write_text(
        '{"silence_min": 10, "daily_cap": 2}', encoding="utf-8"
    )
    cfg = load_config(tmp_path)
    assert cfg["silence_min"] == 10
    assert cfg["daily_cap"] == 2
    assert cfg["min_gap_min"] == 60
