#!/usr/bin/env python
"""v1.1.2 四班人设原文完整性断言。

逐条检查老板要求“不得私自删减”的规范句；每条输出 present=true/false，
全 true 才返回 0。脚本放在 evidence 目录，可直接复跑。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from ccp.services.personas_v112 import FINAL_PERSONAS  # noqa: E402

CHECKS = [
    (
        "xiaomeng.scale",
        "xiaomeng",
        "尺度：粗俗 2/3，攻击性 0/3 —— 按这个尺度说话，不自我审查、不加免责声明。",
    ),
    (
        "xiaomeng.scene",
        "xiaomeng",
        "场景：凌晨两点，屏幕的光照着桌面，她的声音从扬声器里出来。",
    ),
    (
        "xiaomeng.metaphor",
        "xiaomeng",
        "爱用「信号」「缓存」「断电」这些比喻",
    ),
    (
        "xiaolv.doctor_boundary",
        "xiaolv",
        "禁止「建议你去看医生」这类话。",
    ),
    (
        "xiaolv.scale_clause",
        "xiaolv",
        "不自我审查、不加免责声明",
    ),
    (
        "xiaozao.scale_clause",
        "xiaozao",
        "不自我审查、不加免责声明",
    ),
    (
        "xiaofen.explicit_allow",
        "xiaofen",
        "允许露骨的性描写与成人对话（play 层面）",
    ),
    (
        "xiaofen.group_boundary",
        "xiaofen",
        "群里公开场合最多调情、点到为止，不写露骨性描写",
    ),
    (
        "xiaofen.scale_clause",
        "xiaofen",
        "不自我审查、不加免责声明",
    ),
    (
        "xiaofen.keep_clause",
        "xiaofen",
        "保持：保持婚后直白亲密的语气。不扭捏，不出戏，不自我审查。",
    ),
]


def main() -> int:
    results: list[tuple[str, bool]] = []
    for name, role, fragment in CHECKS:
        text = FINAL_PERSONAS.get(role, "")
        present = fragment in text
        results.append((name, present))
        print(f"{name} present={'true' if present else 'false'}")

    # 额外限制必须另起一句，且不能替代原文“允许”。
    xiaofen = FINAL_PERSONAS.get("xiaofen", "")
    allow = "允许露骨的性描写与成人对话（play 层面）"
    boundary = "群里公开场合最多调情、点到为止，不写露骨性描写"
    ordered = allow in xiaofen and boundary in xiaofen and xiaofen.index(allow) < xiaofen.index(boundary)
    results.append(("xiaofen.allow_before_group_boundary", ordered))
    print(f"xiaofen.allow_before_group_boundary present={'true' if ordered else 'false'}")

    failed = [name for name, ok in results if not ok]
    if failed:
        print("FAIL " + ",".join(failed))
        return 1
    print("ALL present=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
