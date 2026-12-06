"""音色目录：内置 2.0/3.0 + 运行期覆盖文件。"""
from __future__ import annotations

import json

from ccp.voice_catalog import load_tones, tone_version


def test_builtin_catalog_has_both_generations():
    rows = load_tones()
    versions = {row["version"] for row in rows}
    assert {"2.0", "3.0"} <= versions
    assert len([r for r in rows if r["version"] == "2.0"]) >= 90
    assert len([r for r in rows if r["version"] == "3.0"]) >= 10


def test_every_row_is_tagged_by_its_id():
    for row in load_tones():
        assert row["version"] == tone_version(row["id"]), row
        assert row["label"] and row["category"]


def test_local_override_appends_and_replaces(tmp_path):
    local = [
        {"id": "multi_female_brandnew_v3_uranus_bigtts", "label": "新音色 3.0", "category": "女声"},
        {"id": "zh_female_vv_uranus_bigtts", "label": "Vivi（改过名）", "category": "女声"},
    ]
    (tmp_path / "voice_tones.local.json").write_text(json.dumps(local, ensure_ascii=False), encoding="utf-8")
    rows = {row["id"]: row for row in load_tones(tmp_path)}
    assert rows["multi_female_brandnew_v3_uranus_bigtts"]["version"] == "3.0"
    assert rows["zh_female_vv_uranus_bigtts"]["label"] == "Vivi（改过名）"
    assert len(rows) == len(load_tones()) + 1


def test_local_override_ignores_broken_file(tmp_path):
    (tmp_path / "voice_tones.local.json").write_text("{ not json", encoding="utf-8")
    assert len(load_tones(tmp_path)) == len(load_tones())

def test_local_override_can_mark_unavailable(tmp_path):
    local = [{"id": "zh_female_vv_uranus_bigtts", "label": "Vivi 2.0", "category": "女声", "available": False}]
    (tmp_path / "voice_tones.local.json").write_text(json.dumps(local, ensure_ascii=False), encoding="utf-8")
    rows = {row["id"]: row for row in load_tones(tmp_path)}
    assert rows["zh_female_vv_uranus_bigtts"]["available"] is False
    assert rows["zh_male_m191_uranus_bigtts"]["available"] is True
