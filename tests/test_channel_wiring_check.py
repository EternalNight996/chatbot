"""渠道接线自检脚本自身的回归：防止检查表悄悄失效。

`scripts/channel_wiring_check.py` 是「新增渠道」的唯一验收门；如果它自己失效
（比如 UI 真源搬了、注册表改了结构），门就变成摆设。这里钉住三件事：

1. 每个平台固定输出 14 条检查；
2. telegram（标准答案）0 FAIL，退出码 0；
3. 走 legacy 路径的平台（qq_onebot / mock）必须 FAIL，且原因指向 registry。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "channel_wiring_check.py"


def _load():
    spec = importlib.util.spec_from_file_location("channel_wiring_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    # dataclass 需要模块已在 sys.modules 里（否则无法解析注解）
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_script_exists():
    assert SCRIPT.exists(), "scripts/channel_wiring_check.py 不见了"


def test_every_platform_emits_fourteen_checks():
    mod = _load()
    src = mod.Sources()
    for platform in src.caps:
        report = mod.check_platform(src, platform)
        assert len(report.checks) == 14, f"{platform} 输出了 {len(report.checks)} 条检查"
        ids = [c.id for c in report.checks]
        assert len(ids) == len(set(ids)), f"{platform} 有重复检查 id: {ids}"


def test_telegram_is_the_green_baseline():
    mod = _load()
    src = mod.Sources()
    report = mod.check_platform(src, "telegram")
    failed = [c.id for c in report.checks if c.status == mod.FAIL]
    assert failed == [], f"telegram 基线不应有 FAIL，实际 {failed}"
    assert mod.main(["-p", "telegram"]) == 0


def test_legacy_platforms_fail_on_registry():
    mod = _load()
    src = mod.Sources()
    for platform in ("qq_onebot", "mock"):
        report = mod.check_platform(src, platform)
        assert report.failed, f"{platform} 应该报 FAIL（没进 channels/ 注册表）"
        assert mod.main(["-p", platform]) == 1


def test_ui_sources_split_active_and_commented():
    mod = _load()
    src = mod.Sources()
    ui = src.ui
    assert ui["path"] == str(Path("src/ccp/web/index.html"))
    # v1.9.1 收敛：主入口只保留 QQ / 微信 / 企业微信智能机器人
    assert {"qq", "wechat_personal", "wecom_aibot"} <= set(ui["cards"])
    assert "qq_official" not in ui["cards"]
    assert "telegram" in ui["commented"]
    assert "telegram" not in ui["cards"]


def test_public_field_drift_is_detected():
    """C7 的核心断言：UI 能填的字段必须在后端白名单里。"""
    mod = _load()
    src = mod.Sources()
    report = mod.check_platform(src, "telegram")
    c7 = [c for c in report.checks if c.id == "C7"][0]
    assert c7.status == mod.PASS
    field_keys = src.ui["field_map"]["telegram"]
    accepted = src.public_fields | set(src.secret_fields.get("telegram") or ())
    assert set(field_keys) <= accepted, f"UI 字段 {set(field_keys) - accepted} 后端接不住"
