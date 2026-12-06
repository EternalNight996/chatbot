"""官方音色列表导入脚本：解析、去重、版本/分类推断、写入覆盖文件。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("import_voice_tones", ROOT / "scripts" / "import_voice_tones.py")
import_voice_tones = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(import_voice_tones)

DUMP = """\
音色名称\tvoice_type
Vivi 2.0\tzh_female_vv_uranus_bigtts
zh_male_m191_uranus_bigtts\t云舟 2.0
新闻解说女 3.0 multi_female_xinwenjieshuonv_v3_uranus_bigtts 中文
随便一段话里混着 multi_male_ryan_v3_uranus_bigtts
zh_female_vv_uranus_bigtts
"""


def test_parse_dump_reads_all_shapes():
    rows = {row["id"]: row for row in import_voice_tones.parse_dump(DUMP)}
    assert set(rows) == {
        "zh_female_vv_uranus_bigtts",
        "zh_male_m191_uranus_bigtts",
        "multi_female_xinwenjieshuonv_v3_uranus_bigtts",
        "multi_male_ryan_v3_uranus_bigtts",
    }
    assert rows["zh_female_vv_uranus_bigtts"]["label"] == "Vivi 2.0"
    assert rows["zh_male_m191_uranus_bigtts"]["label"] == "云舟 2.0"
    assert rows["multi_female_xinwenjieshuonv_v3_uranus_bigtts"]["label"] == "新闻解说女"


def test_parse_dump_infers_version_and_category():
    rows = {row["id"]: row for row in import_voice_tones.parse_dump(DUMP)}
    assert rows["multi_male_ryan_v3_uranus_bigtts"]["version"] == "3.0"
    assert rows["multi_male_ryan_v3_uranus_bigtts"]["category"] == "男声"
    assert rows["zh_female_vv_uranus_bigtts"]["version"] == "2.0"
    assert rows["zh_female_vv_uranus_bigtts"]["category"] == "女声"


def test_merge_keeps_existing_and_appends():
    rows = import_voice_tones.merge(
        [{"id": "zh_female_vv_uranus_bigtts", "label": "旧标签"}],
        [{"id": "multi_male_ryan_v3_uranus_bigtts", "label": "Ryan 3.0"}],
    )
    assert len(rows) == 2
    assert {row["id"] for row in rows} == {"zh_female_vv_uranus_bigtts", "multi_male_ryan_v3_uranus_bigtts"}


def test_main_writes_local_catalog(tmp_path):
    dump = tmp_path / "dump.txt"
    dump.write_text(DUMP, encoding="utf-8")
    assert import_voice_tones.main([str(dump), "--data-dir", str(tmp_path)]) == 0
    target = tmp_path / "voice_tones.local.json"
    rows = json.loads(target.read_text(encoding="utf-8"))
    assert len(rows) == 4

    from ccp.voice_catalog import load_tones

    merged = {row["id"] for row in load_tones(tmp_path)}
    assert "multi_female_xinwenjieshuonv_v3_uranus_bigtts" in merged


def test_main_without_ids_fails_cleanly(tmp_path):
    dump = tmp_path / "empty.txt"
    dump.write_text("这里没有一个音色 id", encoding="utf-8")
    assert import_voice_tones.main([str(dump), "--data-dir", str(tmp_path)]) == 2
