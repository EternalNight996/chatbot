"""R1 / B：禁用句式 >=20 条、清洗后 0 命中、40/80 字口径。"""
from __future__ import annotations

import pytest

from ccp.services.humanize import (
    ROBOTIC_PATTERNS,
    detect_robotic,
    finalize_reply,
    is_step_answer,
    sanitize_opener,
)

BANNED_CASES = [
    "作为AI，我不能这样做。",
    "我是一个AI助手，可以帮你。",
    "以下是具体步骤。",
    "首先，打开配置；其次，保存；最后，重启。",
    "希望对你有帮助。",
    "请问有什么可以帮您？",
    "您好，很高兴为您服务。",
    "感谢您的理解与支持。",
    "综上所述，这个方案可行。",
    "总的来说，先这样处理。",
    "值得注意的是，配置要备份。",
    "需要注意的是，不要重启生产。",
    "如果您有任何问题，请随时联系我。",
    "请问需要我继续吗？",
    "我将为您处理这个问题。",
    "下面为您解答。",
    "根据您的要求，已调整完成。",
    "已为您完成设置。",
    "抱歉，我无法回答这个问题。",
    "我是一个语言模型，没有情感。",
    "我作为人工智能，只能提供建议。",
    "亲爱的用户，欢迎提问。",
    "## 解决方案",
    "**结论**：先查日志。",
]


def test_at_least_twenty_rules():
    assert len(ROBOTIC_PATTERNS) >= 20


@pytest.mark.parametrize("text", BANNED_CASES)
def test_banned_cases_are_detected_and_cleaned(text):
    assert detect_robotic(text), text
    cleaned = finalize_reply(text)
    assert cleaned
    assert detect_robotic(cleaned) == [], (text, cleaned)
    assert len(cleaned) <= 40


def test_normal_reply_is_capped_at_40():
    text = "这个配置要先停掉旧进程，再改端口，最后重启服务，不然会一直占着8787端口导致新实例起不来。"
    assert len(text) > 40
    out = finalize_reply(text)
    assert len(out) <= 40
    assert out


def test_step_answer_can_use_80():
    text = (
        "先停 Chatbot-QD-Health，再备份数据库和配置，然后切 tag，"
        "接着用 scripts/start-chatbot.ps1 启动，最后起 Health 跑 smoke 14/14。"
    )
    assert is_step_answer("第一步 先停服务")
    out = finalize_reply(text)
    assert len(out) <= 80


def test_long_step_answer_capped_at_80():
    text = "1. " + "先检查配置，再重启服务，确认端口没有被占用，" * 8
    out = finalize_reply(text)
    assert len(out) <= 80


def test_sanitize_opener_rejects_service_tone():
    assert sanitize_opener("您好，请问有什么可以帮您") == ""
    assert sanitize_opener("小梦：早上好") == "早上好"
    assert sanitize_opener("作为AI，我来了") == ""


def test_fallback_is_natural_and_short():
    out = finalize_reply("作为AI，我是一个AI助手。")
    assert out == "这个我得看下，稍等。"
    assert len(out) <= 40



def test_stage_directions_are_removed():
    text = "妾身怎么会不知道呢？（故意停顿，眼波流转）你是我的……主人。"
    out = finalize_reply(text, max_chars=200)
    assert "故意停顿" not in out
    assert "眼波流转" not in out
    assert "妾身怎么会不知道呢" in out
    assert "*轻笑*" not in finalize_reply("行。*轻笑*", max_chars=200)
