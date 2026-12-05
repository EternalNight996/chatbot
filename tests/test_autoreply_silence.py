"""用户让 bot 闭嘴后的 30 分钟静默规则。"""
from __future__ import annotations

from ccp.services.autoreply import SILENCE_SECONDS, is_stop_request


def test_silence_window_is_30_minutes():
    assert SILENCE_SECONDS == 30 * 60


def test_stop_request_phrases():
    for text in (
        "不要说话",
        "@小猫 不要说话",
        "别说话",
        "闭嘴",
        "不要回复了",
        "别发了",
        "安静点",
        "再说话就禁言",
    ):
        assert is_stop_request(text), text


def test_normal_technical_text_is_not_stop_request():
    for text in (
        "这个 Rust 生命周期怎么写",
        "不要用 unwrap",
        "别用全局变量",
        "安静模式怎么配置",
    ):
        assert not is_stop_request(text), text



def test_silence_state_persists_and_is_scoped(tmp_path):
    from ccp.services.autoreply import AutoReply

    first = object.__new__(AutoReply)
    first._silence_path = tmp_path / "user_silence.json"
    first._silence = None
    first._silence_user("bot-1", "qq:group:1", "user-1")

    second = object.__new__(AutoReply)
    second._silence_path = first._silence_path
    second._silence = None
    assert second._is_silenced("bot-1", "qq:group:1", "user-1") is True
    assert second._is_silenced("bot-1", "qq:group:2", "user-1") is True
    assert second._is_silenced("bot-1", "qq:group:1", "user-2") is False
