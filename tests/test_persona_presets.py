"""预设人设库：质量门禁。"""
from __future__ import annotations

from ccp.services.persona_presets import PRESETS, get_preset, list_presets


def test_presets_are_human_and_have_examples():
    assert len(PRESETS) >= 6
    ids = {item["id"] for item in PRESETS}
    assert len(ids) == len(PRESETS)
    for item in PRESETS:
        prompt = item["prompt"]
        assert item["name"] and item["tagline"]
        assert "示例" in prompt
        assert "作为AI" not in prompt
        assert "赛博女友" not in prompt
        assert "温柔豆包" not in prompt
        assert "作为AI" not in prompt
        assert len(prompt) >= 350


def test_get_and_list_presets():
    assert get_preset("linmeng")["name"] == "林梦"
    assert get_preset("missing") is None
    items = list_presets()
    assert all("prompt" in item and "chars" in item for item in items)
