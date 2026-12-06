"""语音 / 收藏表情包的触发词覆盖。

线上样例：用户说「用声音说英文」时不出语音——因为触发词只认「想听你的声音/发语音」。
这里把"用声音/用英文说/念一遍"这类说法和表情包索取、情绪场景一起锁进回归。
"""
from __future__ import annotations

import pytest

from ccp.services.native_faces import (
    emoji_intent,
    emotion_intent,
    inventory_intent,
    show_favorite_intent,
)
from ccp.services.voice import voice_intent


@pytest.mark.parametrize(
    "text",
    [
        "用声音说英文",
        "用声音说一句",
        "用英文说一句",
        "用日语念一段",
        "来段语音",
        "语音条来一个",
        "回我语音",
        "念一遍给我听",
        "唱一句给我听",
        "让我听听你的声音",
        "你的声音真好听",
        "想听你说话",
        "用你声音说说你是谁",
        "用你的嗓音说一句",
        "我想听听你的声音",
        "让我听听你的声音",
        "你会说粤语吗",
        "用上海话说一句",
        "来句四川话",
        "语文课代表",
    ],
)
def test_voice_intent_positive(text):
    assert voice_intent(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "你能说英文吗",
        "语音识别怎么用",
        "语音转文字在哪",
        "语音通话没声音",
        "这个用英语怎么说",
        "这句话怎么翻译",
        "",
    ],
)
def test_voice_intent_negative(text):
    assert voice_intent(text) is False


@pytest.mark.parametrize(
    "text",
    ["来张表情包", "发个贴图", "甩个表情", "斗图", "表情包呢", "发张图", "还有吗", "换一张"],
)
def test_emoji_intent_positive(text):
    assert emoji_intent(text) is True


@pytest.mark.parametrize("text", ["给我讲讲这个报错", "帮我改下配置", "今天几号"])
def test_emoji_intent_negative(text):
    assert emoji_intent(text) is False


@pytest.mark.parametrize(
    "text,expected",
    [
        ("我破防了", "破防"),
        ("绷不住了", "绷不住"),
        ("笑不活了", "笑不活"),
        ("好尬", "好尬"),
        ("这也太可爱了", "可爱"),
        ("今天天气不错", ""),
    ],
)
def test_emotion_intent(text, expected):
    assert emotion_intent(text) == expected


def test_inventory_and_show_favorite():
    assert inventory_intent("收藏夹里有什么") is True
    assert inventory_intent("表情多吗") is True
    assert show_favorite_intent("来几张") is True
    assert show_favorite_intent("晒晒收藏") is True
    assert show_favorite_intent("今天几号") is False
