"""人物记忆：兜底抽取与启用默认。"""
from __future__ import annotations

from ccp.services.persona_memory import _heuristic_facts


def test_heuristic_facts_extracts_explicit_self_description():
    parsed = _heuristic_facts(
        [{"role": "user", "content": "我叫阿散，住在杭州，平时喜欢折腾 Rust 和表情包"}],
        "散修",
    )
    facts = {item["fact_key"]: item["fact"] for item in parsed["person_facts"]}
    assert facts["auto.name"] == "名字叫 阿散"
    assert facts["auto.city"] == "在 杭州"
    assert "Rust" in facts["auto.like"]
    assert parsed["group_facts"] == []


def test_heuristic_facts_falls_back_to_nickname():
    parsed = _heuristic_facts([{"role": "user", "content": "今天好累"}], "散修")
    assert parsed["person_facts"][0]["fact_key"] == "auto.nickname"



def test_kimi_temperature_is_forced_to_one():
    from ccp.services.autoreply import _llm_temperature

    assert _llm_temperature("kimi-k3-1-pro-261024", 0.8) == 1.0
    assert _llm_temperature("deepseek-v4-flash-ga-260731", 0.8) == 0.8
