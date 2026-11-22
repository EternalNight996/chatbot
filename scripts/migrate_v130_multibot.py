#!/usr/bin/env python
"""v1.3.0 多 bot 数据迁移：--dry-run / --apply / --check。

设计约束（PRD §6.3/§6.5）：
- --apply 前先做冷备（默认 data/backup/pre-v130-<migration_id>/ccp.db），
  对备份做 integrity_check，并记录 source_sha256。
- 单事务建新表 -> 回填 bot_id -> 校验计数/哈希 -> DROP/RENAME -> 重建索引；
  任一步失败自动 ROLLBACK。
- 幂等：已是 1.3.0 结构时 changed=0，不重建、不再备份。
- 只处理 9 张业务表 + bots.self_id；messages/events 等已有 bot_id 的表不重建。
"""
from __future__ import annotations

import argparse
import hashlib
import json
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


def _migration_id(backup_root: Path) -> str:
    base = time.strftime("%Y%m%d-%H%M%S")
    candidate = base
    suffix = 1
    while (backup_root / ("pre-v130-" + candidate) / "ccp.db").exists():
        suffix += 1
        candidate = "%s-%d" % (base, suffix)
    return candidate


def _new_report(db_path: Path, mode: str) -> dict:
    return {
        "ok": False,
        "mode": mode,
        "migration_id": "",
        "schema_before": lib.SCHEMA_BEFORE,
        "schema_after": lib.SCHEMA_AFTER,
        "db": str(db_path),
        "bot_id": "",
        "changed": 0,
        "planned_changes": 0,
        "counts_before": {},
        "counts_after": {},
        "hash_before": {},
        "hash_after": {},
        "orphans": 0,
        "duplicate_self_id": [],
        "self_id_backfill": {},
        "integrity_check": "unknown",
        "foreign_key_check": [],
        "backup": "",
        "backup_integrity": "",
        "source_sha256": "",
        "elapsed_ms": 0,
        "error": "",
        "failed_at": "",
    }


def _resolve_bot_id(conn: sqlite3.Connection, requested: str) -> str:
    bots = [str(r[0]) for r in conn.execute("SELECT id FROM bots ORDER BY id")]
    # v1.3.0 只做“单 bot 回填”；多 bot 库必须另写映射，不能猜。
    if len(bots) != 1:
        raise RuntimeError("bots_not_one: %s (single-bot backfill only)" % bots)
    if requested and requested != bots[0]:
        raise RuntimeError("bot_not_found: %s (existing=%s)" % (requested, bots))
    return requested or bots[0]


def _check_backup(conn: sqlite3.Connection, backup: Path, report: dict) -> None:
    backup_conn = sqlite3.connect(str(backup), timeout=15)
    try:
        value = lib.integrity_check(backup_conn)
    finally:
        backup_conn.close()
    report["backup_integrity"] = value
    if value != "ok":
        raise RuntimeError("backup_integrity_failed: %s" % value)


def _make_backup(conn: sqlite3.Connection, db_path: Path, backup_dir: Path, migration_id: str, report: dict) -> Path:
    checkpoint = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    report["wal_checkpoint"] = list(checkpoint) if checkpoint else []
    if checkpoint and int(checkpoint[0]) != 0:
        raise RuntimeError("database_busy: wal_checkpoint returned %s" % (list(checkpoint),))
    folder = backup_dir / ("pre-v130-" + migration_id)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "ccp.db"
    if target.exists():
        target.unlink()
    dst = sqlite3.connect(str(target), timeout=15)
    try:
        conn.backup(dst)
    finally:
        dst.close()
    report["backup"] = str(target)
    _check_backup(conn, target, report)
    report["source_sha256"] = _sha256_file(target)
    return target


def _apply(conn: sqlite3.Connection, bot_id: str, migration_id: str, report: dict, counts_before: dict, hash_before: dict) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        # SQLite 在 DROP TABLE 时会校验依赖视图；先摘掉、重建完再按原 SQL 恢复。
        views = lib.dependent_views(conn)
        for name, _sql in views:
            conn.execute('DROP VIEW "%s"' % name)
        for table in lib.BUSINESS_TABLES:
            existing = lib.columns(conn, table)
            missing = [name for name in lib.ORIGINAL_COLUMNS[table] if name not in existing]
            if missing:
                raise RuntimeError("missing_columns: %s.%s" % (table, ",".join(missing)))
            conn.execute(lib.DDL[table])
            select_cols = [
                name
                for name in lib.ORIGINAL_COLUMNS[table]
                if not (table == "role_switch_state" and name == "id")
            ]
            insert_cols = ["bot_id"] + select_cols
            select_sql = ", ".join(f'"{name}"' for name in select_cols)
            conn.execute(
                'INSERT INTO "%s_v130" (%s) SELECT ?, %s FROM "%s"'
                % (table, ", ".join(f'"{name}"' for name in insert_cols), select_sql, table),
                (bot_id,),
            )
            written = lib.count_rows(conn, table + "_v130")
            if written != counts_before[table]:
                raise RuntimeError(
                    "row_count_mismatch: %s before=%s after=%s"
                    % (table, counts_before[table], written)
                )
            conn.execute('DROP TABLE "%s"' % table)
            conn.execute('ALTER TABLE "%s_v130" RENAME TO "%s"' % (table, table))

        if "self_id" not in lib.columns(conn, "bots"):
            conn.execute("ALTER TABLE bots ADD COLUMN self_id TEXT")
        backfill = lib.bot_self_ids(conn)
        for current_bot, self_id in backfill.items():
            conn.execute("UPDATE bots SET self_id = ? WHERE id = ?", (self_id, current_bot))
        report["self_id_backfill"] = backfill
        conn.execute(lib.BOTS_SELF_ID_INDEX)

        for table, statements in lib.INDEXES.items():
            for statement in statements:
                conn.execute(statement)

        for name, sql in views:
            try:
                conn.execute(sql)
            except sqlite3.Error as exc:
                raise RuntimeError("view_rebuild_failed: %s (%s)" % (name, exc)) from exc
        report["views_rebuilt"] = [name for name, _sql in views]

        stamp = _now_iso()
        for key, value in (
            ("schema_version", lib.SCHEMA_AFTER),
            (lib.MIGRATION_ID_KEY, migration_id),
            (lib.MIGRATED_AT_KEY, stamp),
            (lib.SOURCE_SHA_KEY, report.get("source_sha256") or ""),
            ("migration_bot_id", bot_id),
        ):
            conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)", (key, value)
            )

        counts_after = lib.counts(conn)
        hash_after = lib.hashes(conn, after=True)
        for table in lib.BUSINESS_TABLES:
            if counts_after[table] != counts_before[table]:
                raise RuntimeError(
                    "count_changed: %s %s -> %s"
                    % (table, counts_before[table], counts_after[table])
                )
            if hash_after[table] != hash_before[table]:
                raise RuntimeError(
                    "hash_changed: %s %s -> %s"
                    % (table, hash_before[table][:16], hash_after[table][:16])
                )
        orphan_count = lib.orphans(conn)
        if orphan_count:
            raise RuntimeError("orphans: %s" % orphan_count)
        fk = lib.foreign_key_check(conn)
        if fk:
            raise RuntimeError("foreign_key_check_failed: %s" % fk[:5])
        integrity = lib.integrity_check(conn)
        if integrity != "ok":
            raise RuntimeError("integrity_check_failed: %s" % integrity)
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    report["counts_after"] = counts_after
    report["hash_after"] = hash_after
    report["orphans"] = orphan_count
    report["foreign_key_check"] = fk
    report["integrity_check"] = integrity


def run(args, report: dict) -> int:
    started = time.time()
    db_path = Path(args.db).resolve()
    report["db"] = str(db_path)
    if not db_path.exists():
        report["error"] = "db_not_found: %s" % db_path
        return 1
    report["backup_root"] = str(Path(args.backup_dir).resolve() if args.backup_dir else (db_path.parent / "backup").resolve())

    conn = None
    try:
        conn = lib.connect(db_path)
        for table in lib.ALL_TABLES:
            if not lib.table_exists(conn, table):
                raise RuntimeError("table_missing: %s" % table)

        state = lib.bot_id_columns(conn)
        meta = lib.meta(conn)
        report["schema_meta_before"] = meta
        report["bot_id_columns_before"] = state

        if args.check:
            issues: list[str] = []
            if not all(state.values()):
                issues.append("schema_not_migrated")
            if meta.get("schema_version") != lib.SCHEMA_AFTER:
                issues.append("schema_version=%s" % meta.get("schema_version"))
            report["issues"] = issues
            report["counts_before"] = lib.counts(conn)
            if all(state.values()):
                report["hash_before"] = lib.hashes(conn, after=True)
            report["integrity_check"] = lib.integrity_check(conn)
            report["duplicate_self_id"] = lib.duplicate_self_ids(conn)
            report["ok"] = not issues
            report["changed"] = 0
            return 0 if report["ok"] else 1

        if lib.schema_migrated(conn):
            report["schema_before"] = lib.SCHEMA_AFTER
            report["migration_id"] = meta.get(lib.MIGRATION_ID_KEY, "")
            report["bot_id"] = meta.get("migration_bot_id", "")
            report["counts_before"] = lib.counts(conn)
            report["counts_after"] = dict(report["counts_before"])
            report["hash_before"] = lib.hashes(conn, after=True)
            report["hash_after"] = dict(report["hash_before"])
            report["orphans"] = lib.orphans(conn)
            report["duplicate_self_id"] = lib.duplicate_self_ids(conn)
            report["integrity_check"] = lib.integrity_check(conn)
            report["foreign_key_check"] = lib.foreign_key_check(conn)
            report["changed"] = 0
            report["message"] = "already_migrated"
            issues = []
            if report["orphans"]:
                issues.append("orphans=%s" % report["orphans"])
            if report["duplicate_self_id"]:
                issues.append("duplicate_self_id")
            if report["integrity_check"] != "ok":
                issues.append("integrity=%s" % report["integrity_check"])
            report["ok"] = not issues
            report["issues"] = issues
            return 0 if report["ok"] else 1

        if lib.schema_partial(conn):
            raise RuntimeError("partial_migration_detected: %s" % state)

        bot_id = _resolve_bot_id(conn, args.bot_id)
        report["bot_id"] = bot_id
        duplicate = lib.duplicate_self_ids(conn)
        report["duplicate_self_id"] = duplicate
        if duplicate:
            raise RuntimeError("duplicate_self_id: %s" % duplicate)

        counts_before = lib.counts(conn)
        hash_before = lib.hashes(conn)
        report["counts_before"] = counts_before
        report["hash_before"] = hash_before
        report["planned_changes"] = len(lib.BUSINESS_TABLES)
        report["self_id_backfill"] = lib.bot_self_ids(conn)

        if args.dry_run:
            report["ok"] = True
            report["changed"] = 0
            report["integrity_check"] = lib.integrity_check(conn)
            report["message"] = "dry_run: no writes"
            return 0

        backup_root = Path(args.backup_dir).resolve() if args.backup_dir else (db_path.parent / "backup").resolve()
        migration_id = _migration_id(backup_root)
        report["migration_id"] = migration_id
        _make_backup(conn, db_path, backup_root, migration_id, report)
        _apply(conn, bot_id, migration_id, report, counts_before, hash_before)
        report["changed"] = len(lib.BUSINESS_TABLES)
        report["ok"] = True
        report["message"] = "migrated"
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        return 0
    except Exception as exc:  # noqa: BLE001 - report every failure as JSON
        report["ok"] = False
        report["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:800])
        report["failed_at"] = _now_iso()
        if conn is not None:
            try:
                report["integrity_check"] = lib.integrity_check(conn)
                report["foreign_key_check"] = lib.foreign_key_check(conn)
            except sqlite3.Error:
                pass
        return 1
    finally:
        if conn is not None:
            conn.close()
        report["elapsed_ms"] = int((time.time() - started) * 1000)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v1.3.0 多 bot 迁移")
    parser.add_argument("--db", required=True, help="ccp.db 路径")
    parser.add_argument("--bot-id", default="", help="回填 bot id；仅 1 个 bot 时可省略")
    parser.add_argument("--dry-run", action="store_true", help="只读演练，不写库")
    parser.add_argument("--apply", action="store_true", help="执行迁移")
    parser.add_argument("--check", action="store_true", help="只读检查是否已迁移")
    parser.add_argument("--report", default="", help="JSON 报告落盘路径")
    parser.add_argument("--backup-dir", default="", help="冷备根目录；默认 <db 目录>/backup")
    args = parser.parse_args(argv)
    if sum([args.dry_run, args.apply, args.check]) > 1:
        parser.error("--dry-run / --apply / --check 只能选一个")
    mode = "apply" if args.apply else ("check" if args.check else "dry-run")
    report = _new_report(Path(args.db), mode)
    code = run(args, report)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    lib.write_report(args.report, report)
    print(text)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
