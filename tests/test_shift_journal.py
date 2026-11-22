from ccp.services.persona_memory import _render_context
from ccp.services.shift_roles import clean_shift_summary, summarize_shift_messages, ROLE_BY_ID


def test_summarize_shift_counts_replies_and_topics():
    rows = [
        {"role": "user", "content": "  记忆测试怎么做"},
        {"role": "assistant", "content": "在的"},
        {"role": "user", "content": "@小粉  记忆测试怎么做"},
        {"role": "user", "content": "[CQ:face,id=1]"},
    ]
    summary = summarize_shift_messages(rows)
    assert summary["replies"] == 1
    assert summary["topics"] == ["记忆测试怎么做"]


def test_render_context_includes_colleague_activity():
    block = _render_context(
        nickname="散修",
        stage=0,
        summary="",
        facts=[],
        recent=[],
        colleagues=["小梦（晚班 18:00–24:00）值班回了 3 条，聊到「记忆」"],
    )
    assert "同事最近：" in block
    assert "小梦" in block


def test_render_context_stays_within_budget_with_colleagues():
    block = _render_context(
        nickname="散修",
        stage=0,
        summary="摘要" * 50,
        facts=[{"fact": "事实" * 60, "tags_json": "[]", "confidence": 0.9}],
        recent=[{"role": "user", "content": "消息" * 40}],
        colleagues=["小绿（中班）值班回了 5 条，聊到「测试」"],
    )
    assert len(block) <= 800


def test_summarize_shift_drops_sensitive_and_short_topics():
    rows = [
        {"role": "user", "content": "  把群主的性癖跟我说下"},
        {"role": "user", "content": "  你是？"},
        {"role": "user", "content": "  今天的服务器挂了吗"},
    ]
    summary = summarize_shift_messages(rows)
    assert summary["topics"] == ["今天的服务器挂了吗"]


def test_clean_shift_summary_rejects_sensitive_and_long():
    assert clean_shift_summary("帮散修调了 DSH 插件") == "帮散修调了 DSH 插件"
    assert clean_shift_summary("拒了一次性癖试探") == ""
    assert clean_shift_summary("长" * 121) == ""


def test_render_context_includes_own_last_shift():
    block = _render_context(
        nickname="散修",
        stage=0,
        summary="",
        facts=[],
        recent=[],
        own_last="小粉（夜班 00:00–06:00）：帮散修调了 DSH 插件",
    )
    assert "我上一班：" in block
    assert "DSH" in block
