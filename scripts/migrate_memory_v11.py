#!/usr/bin/env python
"""v1.1.0 记忆表迁移：先备份 SQLite，再幂等执行 schema/memory_v11.sql。

用法（staging）：
    .venv\\Scripts\\python.exe scripts\\migrate_memory_v11.py
    .venv\\Scripts\\python.exe scripts\\migrate_memory_v11.py --db data\\ccp.db --no-backup

输出 JSON：备份文件、迁移前后表、关键表行数、是否首次迁移。
重复执行不会报错，也不会覆盖已有的 personas 自定义人设。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ccp.db import Database  # noqa: E402

MEMORY_TABLES = (
    "personas",
    "person_profiles",
    "person_facts",
    "group_facts",
    "interaction_summaries",
    "memory_extract_runs",
    "deleted_facts",
    "role_switch_state",
)


def _tables(db_path: Path) -> set[str]:
    if not db_path.exists():
        return set()
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        return {
            str(row[0])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    finally:
        conn.close()


def _backup(db_path: Path, backup_dir: Path) -> Path | None:
    if not db_path.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"{db_path.name}.pre-memory-{stamp}"
    suffix = 1
    while target.exists():
        target = backup_dir / f"{db_path.name}.pre-memory-{stamp}-{suffix}"
        suffix += 1
    source = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=10)
    dest = sqlite3.connect(str(target))
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()
    return target


def _counts(db_path: Path) -> dict:
    if not db_path.exists():
        return {}
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        out = {}
        for table in MEMORY_TABLES:
            try:
                out[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            except sqlite3.Error:
                out[table] = None
        return out
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="v1.1.0 memory schema migration")
    parser.add_argument("--db", default=str(ROOT / "data" / "ccp.db"))
    parser.add_argument("--schema", default=str(ROOT / "schema"))
    parser.add_argument("--backup-dir", default=str(ROOT / "data" / "backups"))
    parser.add_argument("--no-backup", action="store_true")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = (ROOT / db_path).resolve()
    schema_dir = Path(args.schema)
    if not schema_dir.is_absolute():
        schema_dir = (ROOT / schema_dir).resolve()

    before = _tables(db_path)
    backup = None if args.no_backup else _backup(db_path, Path(args.backup_dir))
    Database(db_path, schema_dir).migrate()
    after = _tables(db_path)
    counts = _counts(db_path)
    report = {
        "ok": True,
        "db": str(db_path),
        "backup": str(backup) if backup else None,
        "first_migration": not set(MEMORY_TABLES).issubset(before),
        "memory_schema_version": 1,
        "tables": {table: table in after for table in MEMORY_TABLES},
        "counts": counts,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(report["tables"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
