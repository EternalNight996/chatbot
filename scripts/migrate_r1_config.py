"""R1 / A4：把全局设置一次性迁进每个机器人的 config。

用法（隔离实例）：
  python scripts/migrate_r1_config.py --db D:\\Chatbot\\worktrees\\r1\\data\\ccp.db ^
      --data D:\\Chatbot\\worktrees\\r1\\data --dry-run
去掉 --dry-run 执行；脚本可重复执行，只填空缺键，不覆盖机器人已显式配置。

映射清单见 docs/design/v1.6.0-r1/MIGRATION.md。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

GLOBAL_FILES = ("ai.json", "runtime.json")


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def global_values(data_dir: Path) -> dict:
    out: dict = {}
    for name in GLOBAL_FILES:
        for key, value in _read_json(data_dir / name).items():
            if value not in (None, ""):
                out.setdefault(key, value)
    return out


def bot_patch(bot_cfg: dict, globals_: dict, strategy_overrides: dict) -> dict:
    patch: dict = {}
    mapping = {
        "llm_provider": "llm_provider",
        "llm_model": "llm_model",
        "ai_cooldown": "cooldown_s",
        "ai_max_tokens": "max_tokens",
        "ai_proactive_enabled": "proactive_enabled",
        "ai_proactive_interval": "proactive_interval_min",
        "ai_proactive_sessions": "proactive_sessions",
        "ai_proactive_prompt": "proactive_prompt",
    }
    for old, new in mapping.items():
        if new not in bot_cfg and old in globals_:
            patch[new] = globals_[old]
    if "strategy_passive" not in bot_cfg and "ai_require_mention" in globals_:
        patch["strategy_passive"] = "mention" if globals_["ai_require_mention"] else "open"
    if "strategy_overrides" not in bot_cfg and strategy_overrides:
        patch["strategy_overrides"] = strategy_overrides
    return patch


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    data_dir = Path(args.data)
    globals_ = global_values(data_dir)
    strategies = _read_json(data_dir / "strategies.json")
    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT id, name, config FROM bots").fetchall()
    report = {"bots": len(rows), "updated": 0, "keys": {}, "dry_run": bool(args.dry_run)}
    for row in rows:
        try:
            cfg = json.loads(row["config"] or "{}")
        except ValueError:
            cfg = {}
        patch = bot_patch(cfg, globals_, strategies)
        if not patch:
            continue
        report["updated"] += 1
        for key in patch:
            report["keys"][key] = report["keys"].get(key, 0) + 1
        if args.dry_run:
            continue
        cfg.update(patch)
        con.execute(
            "UPDATE bots SET config = ?, updated_at = strftime('%s','now')*1000 WHERE id = ?",
            [json.dumps(cfg, ensure_ascii=False), row["id"]],
        )
    if not args.dry_run:
        con.commit()
    con.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
