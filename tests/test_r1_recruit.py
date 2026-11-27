"""R1 / E：招募只写个人资料、群内话术受限、拒绝短链/变形字绕审核。"""
from __future__ import annotations

import json

import pytest

from ccp.services.recruit import RecruitService


@pytest.fixture()
def service(tmp_path):
    (tmp_path / "recruit.json").write_text(
        json.dumps(
            {
                "enabled": True,
                "profile_name": "梦神 · memory-eternal",
                "profile_note": "进群看，点我资料。memory-eternal / MengBot，作者梦神。",
                "group_line": "想了解就进群看，点我资料就行。",
                "topic_keywords": ["记忆", "MengBot"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return RecruitService(tmp_path)


def policy(recruit=True):
    return {"group_id": "111111", "enabled": True, "recruit_enabled": recruit}


def test_profile_fields_are_explicit(service):
    fields = service.profile_fields()
    assert fields["nickname"] == "梦神 · memory-eternal"
    assert "进群看" in fields["personal_note"]
    assert "作者梦神" in fields["personal_note"]


def test_line_only_in_opted_in_group_and_at_or_topic(service):
    assert service.line_for(text="随便聊聊", at_me=False, group_policy=policy()) == ""
    assert service.line_for(text="这个怎么弄", at_me=True, group_policy=policy()) != ""
    assert service.line_for(text="记忆怎么配", at_me=False, group_policy=policy()) != ""
    assert service.line_for(text="记忆怎么配", at_me=True, group_policy=policy(False)) == ""


def test_link_and_short_link_are_rejected(service):
    assert service.audit_text("进群看 https://example.com") == ["url"]
    assert service.audit_text("点 t.cn/abc") == ["short_link"]
    assert service.audit_text("加 群 领 福 利") == ["evasion"]
    assert service.audit_text("v x：abc") == ["evasion"]


def test_compliance_config_cannot_save_link(service):
    bad = service.config()
    bad["group_line"] = "进群 https://t.cn/x"
    violations = service.audit_text(bad["group_line"])
    assert violations
