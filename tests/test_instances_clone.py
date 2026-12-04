"""SnowCat 实例克隆：模板绝对路径/端口/工作目录必须改写到实例目录。"""
from __future__ import annotations

import json
from pathlib import Path

from ccp.services.instances import InstanceRegistry


def _make_template(root: Path) -> Path:
    source = root / "snowcat"
    shell = source / "SnowCat.9.9.37-54395.Shell"
    (shell / "config").mkdir(parents=True)
    (shell / "config" / "webui.json").write_text(
        json.dumps({"host": "::", "port": 6099, "token": "token-6099"}),
        encoding="utf-8",
    )
    (source / "tools" / "build").mkdir(parents=True)
    script = source / "start-snowcat.ps1"
    script.write_text(
        "\n".join([
            "#requires -Version 5.1",
            'param([string]$Shell = "D:\\SnowCat.Portable\\SnowCat.9.9.37-54395.Shell")',
            '$Build = "D:\\SnowCat.Portable\\tools\\build"',
            '$WebUi = "http://127.0.0.1:6099/webui/"',
            'Start-Process -FilePath (Join-Path $Shell "QQ.exe") -ArgumentList @("--enable-logging") -WorkingDirectory $Shell',
            "",
        ]),
        encoding="utf-8",
    )
    return source


def test_clone_rewrites_absolute_paths_and_webui_port(tmp_path):
    source = _make_template(tmp_path)
    reg = InstanceRegistry(tmp_path / "data")
    item = reg.clone_new(source_root=str(source), name="测试机器人")
    root = Path(item["root"])

    text = (root / "start-snowcat.ps1").read_text(encoding="utf-8")
    assert "D:\\SnowCat.Portable" not in text
    assert str(root) in text
    assert "$env:NAPCAT_WORKDIR" in text
    assert str(root / "napcat-work") in text
    assert f"127.0.0.1:{item['webui_port']}/webui/" in text
    assert f'--user-data-dir="{root / "qq-data"}"' in text

    config = json.loads((root / "napcat-work" / "config" / "webui.json").read_text(encoding="utf-8"))
    assert config["port"] == item["webui_port"]
    assert config["token"] == "token-6099"
    assert item["webui_port"] != 6099


def test_rewrite_is_idempotent(tmp_path):
    source = _make_template(tmp_path)
    reg = InstanceRegistry(tmp_path / "data")
    item = reg.clone_new(source_root=str(source), name="幂等")
    root = Path(item["root"])
    script = root / "start-snowcat.ps1"

    before = script.read_text(encoding="utf-8")
    reg._rewrite_start_script(str(root), int(item["webui_port"]), str(source))
    after = script.read_text(encoding="utf-8")
    assert after.count("$env:NAPCAT_WORKDIR") == 1
    assert after.count("Start-Process -FilePath") == 1
    assert f"127.0.0.1:{item['webui_port']}/webui/" in after
    assert before == after
