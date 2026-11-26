"""把班次 v2 迁移应用到指定 SQLite 库（默认只读检查，--apply 才写）。

用法：
  python scripts/shift_v2_migrate.py --db data/ccp.db
  python scripts/shift_v2_migrate.py --db data/ccp.db --apply
  python scripts/shift_v2_migrate.py --db data/ccp.db --apply --add-test-bot

--apply 前会先做 SQLite 备份（默认同目录 backup/shift-v2-pre-<时间>/ccp.db）。
--add-test-bot 只在库里没有同账号另一班次时，用 BotService 建一个测试 bot。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ccp.bus import EventBus  # noqa: E402
from ccp.db import Database  # noqa: E402
from ccp.ingest import Ingest  # noqa: E402
from ccp.services.bots import BotService  # noqa: E402
from ccp.services.memory import MemoryService  # noqa: E402
from ccp.services.shift_v2 import shift_from_row  # noqa: E402
from ccp.writer import Writer  # noqa: E402


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _summary(path: Path) -> dict:
    conn = _connect(path)
    try:
        bots = []
        for row in conn.execute("SELECT * FROM bots ORDER BY created_at"):
            item = dict(row)
            shift = shift_from_row(item)
            bots.append(
                {
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "account": _account_of(item),
                    "shift_id": shift["shift_id"],
                    "shift_start": shift["shift_start"],
                    "shift_end": shift["shift_end"],
                    "shift_label": shift["shift_label"],
                    "shift_active": int(item.get("shift_active") or 0),
                }
            )
        state_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(role_switch_state)")
        }
        if "bot_id" in state_columns:
            states = [dict(row) for row in conn.execute(
                "SELECT bot_id,last_shift_id,last_switch_ts FROM role_switch_state"
                " WHERE bot_id IS NOT NULL ORDER BY bot_id"
            )]
        else:
            states = [
                {"legacy": dict(row)}
                for row in conn.execute("SELECT * FROM role_switch_state")
            ]
        persona_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(personas)")
        }
        if "bot_id" in persona_columns:
            personas = [dict(row) for row in conn.execute(
                "SELECT bot_id,role_id,name,length(persona) AS chars FROM personas"
                " WHERE bot_id <> '' ORDER BY bot_id"
            )]
        else:
            personas = [
                {
                    "role_id": row["role_id"],
                    "name": row["name"],
                    "chars": len(str(row["persona"] or "")),
                }
                for row in conn.execute("SELECT role_id,name,persona FROM personas")
            ]
        return {"bots": bots, "states": states, "personas": personas}
    finally:
        conn.close()


def _account_of(row: dict) -> str:
    try:
        cfg = json.loads(row.get("config") or "{}")
    except (TypeError, ValueError):
        cfg = {}
    return str((cfg or {}).get("self_id") or (cfg or {}).get("uin") or "")


async def _add_test_bot(db: Database, path: Path) -> dict:
    conn = _connect(path)
    try:
        rows = [dict(row) for row in conn.execute(
            "SELECT * FROM bots ORDER BY created_at"
        )]
    finally:
        conn.close()
    if not rows:
        return {"ok": False, "reason": "no_existing_bot"}

    def account_of(row: dict) -> str:
        try:
            cfg = json.loads(row.get("config") or "{}")
        except (TypeError, ValueError):
            cfg = {}
        return str(cfg.get("self_id") or cfg.get("uin") or "")

    source = next((row for row in rows if account_of(row)), None)
    if source is None:
        return {"ok": False, "reason": "no_account_bot"}
    account = account_of(source)
    source_shift = shift_from_row(source)
    target_id = "night" if source_shift["shift_id"] != "night" else "day"
    for row in rows:
        if account_of(row) == account and shift_from_row(row)["shift_id"] == target_id:
            return {
                "ok": True,
                "skipped": "already_exists",
                "account": account,
                "bot_id": row["id"],
                "shift_id": target_id,
            }

    writer = Writer(db)
    await writer.start()
    try:
        service = BotService(
            db, writer, Ingest(writer, EventBus()), MemoryService(db, writer)
        )
        bot = await service.create(
            platform="qq",
            name="班次v2验收-%s" % ("夜班" if target_id == "night" else "日班"),
            title="班次 v2 迁移测试",
            persona="我是班次 v2 的测试机器人，只用于验证同账号不同班次。",
            transport="onebot",
            config={
                "self_id": account,
                "uin": account,
                "driver_auto": False,
                "groups": [],
            },
            mode="dream",
            shift_id=target_id,
        )
    finally:
        await writer.stop()
    return {
        "ok": True,
        "account": account,
        "bot_id": bot["id"],
        "shift_id": target_id,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-dir", default="")
    parser.add_argument("--add-test-bot", action="store_true")
    parser.add_argument("--report", default="")
    args = parser.parse_args()

    db_path = Path(args.db).resolve()
    if not db_path.exists():
        print("db_not_found:", db_path)
        return 1
    report: dict = {"db": str(db_path), "before": _summary(db_path)}
    print("BEFORE:", json.dumps(report["before"], ensure_ascii=False, indent=2))
    if not args.apply:
        print("DRY-RUN: pass --apply to migrate")
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = (
        Path(args.backup_dir).resolve()
        if args.backup_dir
        else db_path.parent / "backup" / ("shift-v2-pre-" + stamp)
    )
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / db_path.name
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(backup))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    report["backup"] = str(backup)
    report["backup_sha256"] = _sha256(backup)

    Database(db_path, ROOT / "schema").migrate()
    report["after"] = _summary(db_path)
    print("AFTER:", json.dumps(report["after"], ensure_ascii=False, indent=2))

    if args.add_test_bot:
        result = asyncio.run(_add_test_bot(Database(db_path, ROOT / "schema"), db_path))
        report["test_bot"] = result
        print("TEST_BOT:", json.dumps(result, ensure_ascii=False))
        report["after_test_bot"] = _summary(db_path)
        print(
            "AFTER_TEST_BOT:",
            json.dumps(report["after_test_bot"], ensure_ascii=False, indent=2),
        )

    report["ok"] = True
    if args.report:
        Path(args.report).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print("BACKUP:", backup)
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
