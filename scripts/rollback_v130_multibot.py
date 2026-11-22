#!/usr/bin/env python
"""v1.3.0 迁移回滚：从冷备恢复 ccp.db，清 -wal/-shm，落 JSON 报告。

用法：
  python scripts/rollback_v130_multibot.py --db <目标库> --backup <cold backup/ccp.db> --apply
不带 --apply 只做演练校验，不改目标库。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v130_migration_lib as lib  # noqa: E402


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sidecars(db: Path) -> list[Path]:
    return [Path(str(db) + "-wal"), Path(str(db) + "-shm")]


def _remove_sidecars(db: Path) -> list[str]:
    removed: list[str] = []
    for path in _sidecars(db):
        if path.exists():
            try:
                path.unlink()
                removed.append(str(path))
            except OSError as exc:
                raise RuntimeError("cannot_remove_sidecar: %s (%s)" % (path, exc)) from exc
    return removed


def _is_migrated(db: Path) -> bool:
    conn = lib.connect(db, readonly=True)
    try:
        return lib.schema_migrated(conn)
    finally:
        conn.close()


def _snapshot(db: Path) -> tuple[dict, dict, str]:
    conn = lib.connect(db)
    try:
        migrated = lib.schema_migrated(conn)
        values = lib.counts(conn)
        digests = lib.hashes(conn, after=migrated)
        integrity = lib.integrity_check(conn)
        return values, digests, integrity
    finally:
        conn.close()


def run(args, report: dict) -> int:
    started = time.time()
    db = Path(args.db).resolve()
    backup = Path(args.backup).resolve()
    report.update({"db": str(db), "backup": str(backup)})
    if not db.exists():
        report["error"] = "db_not_found: %s" % db
        return 1
    if not backup.exists():
        report["error"] = "backup_not_found: %s" % backup
        return 1
    report["backup_sha256"] = _sha256_file(backup)

    backup_conn = None
    try:
        backup_conn = lib.connect(backup, readonly=True)
        backup_integrity = lib.integrity_check(backup_conn)
        report["backup_integrity"] = backup_integrity
        if backup_integrity != "ok":
            raise RuntimeError("backup_integrity_failed: %s" % backup_integrity)
        backup_counts = lib.counts(backup_conn)
        backup_hashes = lib.hashes(backup_conn)
        report["backup_counts"] = backup_counts
        report["backup_hash"] = backup_hashes
        if lib.schema_migrated(backup_conn) and not args.force:
            raise RuntimeError("backup_is_already_v130; pass --force only for a deliberate re-restore")
    finally:
        if backup_conn is not None:
            backup_conn.close()

    counts_before, hashes_before, integrity_before = _snapshot(db)
    report["counts_before"] = counts_before
    report["hash_before"] = hashes_before
    report["integrity_before"] = integrity_before
    report["schema_before"] = lib.SCHEMA_AFTER if _is_migrated(db) else lib.SCHEMA_BEFORE

    if not args.apply:
        report["ok"] = True
        report["message"] = "dry_run: would restore backup"
        return 0

    # 1) 清 sidecar，确保恢复后不会把旧 WAL 重新贴回主库。
    removed = _remove_sidecars(db)
    # 2) 先复制到同目录临时文件，再原子替换，避免半写。
    tmp = db.with_name(db.name + ".rollback.tmp")
    try:
        if tmp.exists():
            tmp.unlink()
        shutil.copy2(backup, tmp)
        os.replace(tmp, db)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    restored_sidecars = _remove_sidecars(db)
    report["sidecars_removed"] = removed + restored_sidecars

    counts_after, hashes_after, integrity_after = _snapshot(db)
    report["counts_after"] = counts_after
    report["hash_after"] = hashes_after
    report["integrity_check"] = integrity_after
    report["schema_after"] = lib.SCHEMA_AFTER if _is_migrated(db) else lib.SCHEMA_BEFORE
    report["ok"] = (
        integrity_after == "ok"
        and counts_after == backup_counts
        and hashes_after == backup_hashes
        and not _is_migrated(db)
    )
    if not report["ok"]:
        report["error"] = "restore_verification_failed"
        return 1
    report["message"] = "restored"
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v1.3.0 迁移回滚")
    parser.add_argument("--db", required=True, help="要恢复的 ccp.db")
    parser.add_argument("--backup", required=True, help="迁移前冷备 ccp.db")
    parser.add_argument("--apply", action="store_true", help="执行恢复；缺省只演练")
    parser.add_argument("--report", default="", help="JSON 报告落盘路径")
    parser.add_argument("--force", action="store_true", help="允许从已迁移库恢复")
    args = parser.parse_args(argv)
    report = {
        "ok": False,
        "mode": "apply" if args.apply else "dry-run",
        "schema_before": "",
        "schema_after": lib.SCHEMA_BEFORE,
        "counts_before": {},
        "counts_after": {},
        "hash_before": {},
        "hash_after": {},
        "backup_counts": {},
        "backup_hash": {},
        "backup_integrity": "",
        "integrity_before": "",
        "integrity_check": "",
        "counts_match": False,
        "hashes_match": False,
        "sidecars_removed": [],
        "started_at": _now_iso(),
        "finished_at": "",
        "elapsed_ms": 0,
        "error": "",
    }
    started = time.time()
    try:
        code = run(args, report)
    except Exception as exc:  # noqa: BLE001
        report["ok"] = False
        report["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:800])
        code = 1
    finally:
        report["elapsed_ms"] = int((time.time() - started) * 1000)
        report["finished_at"] = _now_iso()
        report["counts_match"] = bool(report.get("counts_after") == report.get("backup_counts"))
        report["hashes_match"] = bool(report.get("hash_after") == report.get("backup_hash"))
        lib.write_report(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
