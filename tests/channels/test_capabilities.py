from __future__ import annotations

import json
from pathlib import Path

from ccp.channels.capabilities import CAPABILITIES, matrix_json, normalize_platform

REQUIRED = {
    "official_api",
    "requires_approval",
    "can_send_text",
    "can_send_image",
    "can_receive",
    "notes",
}


def test_matrix_has_13_unique_platforms():
    body = matrix_json()
    assert body["count"] == 13
    keys = [item["platform"] for item in body["items"]]
    assert len(keys) == len(set(keys)) == 13


def test_every_row_has_required_capability_fields():
    for item in matrix_json()["items"]:
        assert REQUIRED <= set(item), item["platform"]
        assert isinstance(item["notes"], str) and item["notes"]
        for field in REQUIRED - {"notes"}:
            assert isinstance(item[field], bool), (item["platform"], field)


def test_real_adapters_are_official_and_live():
    for platform in ("telegram", "discord", "feishu", "wecom", "wechat_mp"):
        cap = CAPABILITIES[platform]
        assert cap.official_api is True
        assert cap.live is True
        assert cap.requires_approval is False
        assert cap.can_send_text and cap.can_send_image and cap.can_receive


def test_half_adapters_require_approval_and_not_live():
    for platform in ("douyin", "kuaishou", "xiaohongshu"):
        cap = CAPABILITIES[platform]
        assert cap.requires_approval is True
        assert cap.live is False
        assert cap.status == "requires_approval"


def test_wechat_personal_explicitly_not_supported():
    cap = CAPABILITIES["wechat_personal"]
    assert cap.official_api is False
    assert cap.status == "not_supported"
    assert cap.can_send_text is False
    assert "无官方 API" in cap.notes


def test_aliases_normalize():
    assert normalize_platform("xhs") == "xiaohongshu"
    assert normalize_platform("wechat") == "wechat_personal"
    assert normalize_platform("personal") == "qq_onebot"
    assert normalize_platform("official") == "qq_official"


def test_capability_matrix_json_on_disk_matches_code():
    path = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "v1.7.0" / "channels" / "capability-matrix.json"
    assert path.exists(), "先运行 scripts/gen_channel_capabilities.py 落盘矩阵"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["count"] == 13
    assert [item["platform"] for item in on_disk["items"]] == [item["platform"] for item in matrix_json()["items"]]
