#!/usr/bin/env python
"""部署状态闸门（只操作状态，不重启服务）。

用法（部署窗口内，先跑 record，重启后再跑 verify）：

    python scripts/deploy_gate.py record
    # ... 停服 / 切分支 / 启动 ...
    python scripts/deploy_gate.py verify

`record` 把当前每个 bot 的 `work_state` 与 `config.groups` 写到本地状态文件；
`verify` 重启后逐字段比对，完全一致才 exit 0。
不一致时按记录值恢复 `work_state` / `groups`，写一条 P0 告警，并 exit 2
（恢复成功也仍以 2 退出，提醒操作者复核，不把“自动恢复”当成“没发生”）。

本脚本不启动、不停止 8787，也不发送任何群消息。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

try:
    from ccp.services.deploy_state import diff, restore_plan, snapshot  # noqa: E402
except ImportError:  # 固定副本（D:\Chatbot\ops\gate）不依赖 ccp 包
    import importlib.util

    _local = Path(__file__).with_name("deploy_state.py")
    if not _local.exists():
        raise
    _spec = importlib.util.spec_from_file_location("deploy_state_local", _local)
    _module = importlib.util.module_from_spec(_spec)
    assert _spec.loader is not None
    _spec.loader.exec_module(_module)
    diff, restore_plan, snapshot = _module.diff, _module.restore_plan, _module.snapshot

DEFAULT_BASE = "http://127.0.0.1:8787"
DEFAULT_STATE = Path(r"D:\Chatbot\run\deploy-state.json")
DEFAULT_ALERTS = Path(r"D:\Chatbot\data\logs\alerts.jsonl")


def _bots(client: httpx.Client, base: str) -> list[dict]:
    response = client.get(f"{base}/api/fleet/bots")
    response.raise_for_status()
    return list((response.json() or {}).get("items") or [])


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _mask_changes(changes: list[dict]) -> list[dict]:
    """告警里只写字段和数量，不写群号。"""
    masked: list[dict] = []
    for change in changes:
        item = {"id": change.get("id"), "field": change.get("field")}
        if change.get("field") == "groups":
            item["before"] = len(change.get("before") or [])
            item["after"] = len(change.get("after") or [])
        else:
            item["before"] = change.get("before")
            item["after"] = change.get("after")
        masked.append(item)
    return masked


def _alert(path: Path, changes: list[dict], restored: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": int(datetime.now().timestamp() * 1000),
        "time": _now_iso(),
        "kind": "alert",
        "key": "deploy_state_mismatch",
        "event": "deploy_state_mismatch",
        "severity": "P0",
        "title": "部署重启前后状态不一致",
        "message": "重启后 work_state/groups 与部署前记录不一致，已按记录值恢复" if restored
        else "重启后 work_state/groups 与部署前记录不一致，自动恢复未完成",
        "detail": {"changes": _mask_changes(changes), "restored": restored},
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _restore(client: httpx.Client, base: str, plan: list[dict]) -> list[dict]:
    errors: list[dict] = []
    for action in plan:
        bot_id = action["id"]
        try:
            if "groups" in action:
                bot = client.get(f"{base}/api/fleet/bots/{bot_id}")
                bot.raise_for_status()
                config = dict((bot.json() or {}).get("config") or {})
                config["groups"] = action["groups"]
                response = client.patch(f"{base}/api/bots/{bot_id}", json={"config": config})
                response.raise_for_status()
            if "work_state" in action:
                enabled = action["work_state"] != "paused"
                response = client.post(f"{base}/api/bots/{bot_id}/work", json={"enabled": enabled})
                response.raise_for_status()
        except Exception as exc:  # noqa: BLE001 - 记录后继续尝试其它 bot
            errors.append({"id": bot_id, "error": type(exc).__name__})
    return errors


def cmd_record(args: argparse.Namespace) -> int:
    with httpx.Client(timeout=15.0) as client:
        bots = _bots(client, args.base)
    state = {
        "recorded_at": _now_iso(),
        "base": args.base,
        "bots": snapshot(bots),
    }
    args.state.parent.mkdir(parents=True, exist_ok=True)
    args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "recorded": len(state["bots"]), "state": str(args.state)},
                     ensure_ascii=False))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    if not args.state.exists():
        print(json.dumps({"ok": False, "error": "state_file_missing", "state": str(args.state)},
                         ensure_ascii=False))
        return 3
    state = json.loads(args.state.read_text(encoding="utf-8"))
    before = list(state.get("bots") or [])
    with httpx.Client(timeout=15.0) as client:
        after = snapshot(_bots(client, args.base))
        changes = diff(before, after)
        if not changes:
            print(json.dumps({"ok": True, "changed": 0, "checked": len(after)}, ensure_ascii=False))
            return 0

        print(json.dumps({"ok": False, "changed": len(changes), "changes": _mask_changes(changes)},
                         ensure_ascii=False))
        if args.no_restore:
            _alert(args.alerts, changes, restored=False)
            return 2

        errors = _restore(client, args.base, restore_plan(before, changes))
        after_restore = snapshot(_bots(client, args.base))
        remaining = diff(before, after_restore)
        restored = not remaining and not errors
        _alert(args.alerts, changes, restored=restored)
        print(json.dumps(
            {
                "ok": restored,
                "restored": restored,
                "remaining": _mask_changes(remaining),
                "errors": errors,
                "alert": str(args.alerts),
            },
            ensure_ascii=False,
        ))
        # 检测到不一致就返回 2：即使自动恢复成功，也要人工复核告警后再继续。
        return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="记录并在重启后校验 work_state/groups 不变")
    parser.add_argument("--base", default=DEFAULT_BASE, help="控制面地址，默认 127.0.0.1:8787")
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE, help="状态快照文件")
    parser.add_argument("--alerts", type=Path, default=DEFAULT_ALERTS, help="告警 JSONL 路径")
    sub = parser.add_subparsers(dest="command", required=True)

    record = sub.add_parser("record", help="记录当前 work_state/groups")
    record.set_defaults(func=cmd_record)

    verify = sub.add_parser("verify", help="重启后校验，不一致则恢复并告警")
    verify.add_argument("--no-restore", action="store_true", help="只校验，不自动恢复")
    verify.set_defaults(func=cmd_verify)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
