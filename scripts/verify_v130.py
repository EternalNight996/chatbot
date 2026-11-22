#!/usr/bin/env python
"""v1.3.0 迁移校验：schema / backfill / rollback。

  verify_v130.py schema   --db <ccp.db> [--baseline baseline-v122.json]
  verify_v130.py backfill --db <ccp.db> --bot-id bot_080846a0515c --baseline baseline-v122.json
  verify_v130.py rollback --db <ccp.db> --baseline baseline-v122.json

只读：连接一律用 mode=ro；不建表、不写 schema_meta。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v130_migration_lib as lib  # noqa: E402

AC02_TABLES = [
    "personas",
    "person_facts",
    "person_profiles",
    "group_facts",
    "role_switch_state",
    "chat_settings",
    "memory_extract_runs",
]
BASELINE_HASH_TABLES = AC02_TABLES + ["announce_fires"]


def _index_info(conn: sqlite3.Connection, table: str) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for row in conn.execute(f'PRAGMA index_list("{table}")'):
        name = str(row[1])
        unique = bool(row[2])
        cols = [str(r[2]) for r in conn.execute(f'PRAGMA index_info("{name}")')]
        result[name] = {"unique": unique, "columns": cols}
    return result


def _pk(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = list(conn.execute(f'PRAGMA table_info("{table}")'))
    keyed = sorted(
        [(int(r[5]), str(r[1])) for r in rows if int(r[5]) > 0],
        key=lambda pair: pair[0],
    )
    return [name for _, name in keyed]


def _column(conn: sqlite3.Connection, table: str, column: str) -> dict | None:
    for row in conn.execute(f'PRAGMA table_info("{table}")'):
        if str(row[1]) == column:
            return {"name": str(row[1]), "type": str(row[2]), "notnull": bool(row[3]), "default": row[4]}
    return None


def _has_index(indexes: dict[str, dict], columns: list[str], *, unique: bool | None = None) -> bool:
    for info in indexes.values():
        if info["columns"] == columns and (unique is None or info["unique"] == unique):
            return True
    return False


def _baseline_hash(conn: sqlite3.Connection, table: str) -> str:
    """按 baseline-v122.json 的算法复算：SELECT * ORDER BY 主键 -> json -> sha256。"""
    if table == "announce_fires":
        return lib.canonical_hash(conn, table, None, ["bot_id", "day"])
    if table == "role_switch_state":
        if "bot_id" not in lib.columns(conn, table):
            return lib.canonical_hash(
                conn, table, lib.ORIGINAL_COLUMNS[table], lib.ORIGINAL_PK[table]
            )
        rows = [
            {"id": 1, "last_role_id": row["last_role_id"], "last_switch_ts": row["last_switch_ts"]}
            for row in conn.execute(
                "SELECT last_role_id, last_switch_ts FROM role_switch_state ORDER BY bot_id"
            )
        ]
        import hashlib

        return hashlib.sha256(
            json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
    names = lib.ORIGINAL_COLUMNS[table]
    return lib.canonical_hash(conn, table, names, lib.ORIGINAL_PK[table])


def _load_baseline(path: str | None) -> dict:
    if not path:
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def cmd_schema(conn: sqlite3.Connection, report: dict, baseline: dict) -> int:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    required = {
        "personas": (["bot_id", "role_id"], []),
        "person_facts": (["id"], [("uq_person_facts_key", ["bot_id", "role_id", "person_id", "fact_key"], True)]),
        "person_profiles": (["bot_id", "role_id", "person_id"], []),
        "group_facts": (["id"], [("uq_group_facts_key", ["bot_id", "group_id", "fact_key"], True)]),
        "deleted_facts": (["id"], []),
        "interaction_summaries": (["id"], []),
        "role_switch_state": (["bot_id"], []),
        "chat_settings": (["bot_id", "session_id"], []),
        "memory_extract_runs": (["id"], []),
    }
    required_indexes = {
        "person_facts": [["bot_id", "role_id", "person_id", "updated_at"]],
        "person_profiles": [["bot_id", "role_id", "last_seen"]],
        "group_facts": [["bot_id", "group_id", "created_at"]],
        "deleted_facts": [
            ["bot_id", "role_id", "person_id", "deleted_at"],
            ["bot_id", "group_id", "deleted_at"],
        ],
        "interaction_summaries": [
            ["bot_id", "session_id", "created_at"],
            ["bot_id", "role_id", "person_id", "created_at"],
        ],
        "memory_extract_runs": [
            ["bot_id", "created_at"],
            ["bot_id", "group_id", "created_at"],
        ],
    }

    for table, (pk, uniques) in required.items():
        if not lib.table_exists(conn, table):
            add(f"table:{table}", False, "missing")
            continue
        column = _column(conn, table, "bot_id")
        add(f"{table}.bot_id", bool(column and column["notnull"]), str(column))
        actual_pk = _pk(conn, table)
        add(f"{table}.pk", actual_pk == pk, "actual=%s expected=%s" % (actual_pk, pk))
        indexes = _index_info(conn, table)
        for name, cols, unique in uniques:
            add(
                f"{table}.{name}",
                _has_index(indexes, cols, unique=unique),
                "indexes=%s" % sorted(indexes),
            )
        for cols in required_indexes.get(table, []):
            add(f"{table}.idx:{','.join(cols)}", _has_index(indexes, cols), "indexes=%s" % sorted(indexes))

    bot_col = _column(conn, "bots", "self_id")
    add("bots.self_id", bool(bot_col), str(bot_col))
    bot_indexes = _index_info(conn, "bots")
    partial_ok = False
    for name, info in bot_indexes.items():
        if info["columns"] == ["self_id"] and info["unique"]:
            sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (name,)
            ).fetchone()
            text = (sql[0] or "").lower() if sql else ""
            partial_ok = "where" in text and "self_id is not null" in text
    add("bots.uq_bots_self_id", partial_ok, "indexes=%s" % sorted(bot_indexes))

    meta = lib.meta(conn)
    report["schema_meta"] = meta
    add("schema_meta.schema_version", meta.get("schema_version") == lib.SCHEMA_AFTER, meta.get("schema_version", ""))
    add("schema_meta.migration_id", bool(meta.get("migration_id")), meta.get("migration_id", ""))
    add("schema_meta.source_sha256", bool(meta.get("source_sha256")), meta.get("source_sha256", "")[:16])

    integrity = lib.integrity_check(conn)
    fk = lib.foreign_key_check(conn)
    orphans = lib.orphans(conn)
    add("integrity_check", integrity == "ok", integrity)
    add("foreign_key_check", not fk, str(fk[:5]))
    add("bot_id_all_nonempty", orphans == 0, "null_or_empty=%s" % orphans)

    report["checks"] = checks
    report["orphans"] = orphans
    report["schema_ok"] = all(item["ok"] for item in checks)
    report["ok"] = report["schema_ok"]
    return 0 if report["ok"] else 1


def cmd_backfill(conn: sqlite3.Connection, report: dict, baseline: dict, bot_id: str) -> int:
    db_counts = lib.counts(conn)
    report["counts"] = db_counts
    expected_counts = (baseline.get("db") or {}).get("counts") or {}
    expected_hashes = (baseline.get("db") or {}).get("hashes_sha256") or {}
    expected_bot = ((baseline.get("bots") or [{}])[0] or {})
    if not bot_id:
        bot_id = str(expected_bot.get("id") or "bot_080846a0515c")
    report["bot_id"] = bot_id

    table_rows: list[dict] = []
    strict_failures: list[str] = []
    for table in AC02_TABLES:
        actual = db_counts.get(table)
        expected = expected_counts.get(table)
        hash_actual = _baseline_hash(conn, table) if table in BASELINE_HASH_TABLES else ""
        hash_expected = expected_hashes.get(table, "")
        count_ok = expected is None or actual == expected
        hash_ok = not hash_expected or hash_actual == hash_expected
        table_rows.append(
            {
                "table": table,
                "count": actual,
                "expected_count": expected,
                "count_ok": count_ok,
                "hash": hash_actual,
                "expected_hash": hash_expected,
                "hash_ok": hash_ok,
            }
        )
        if not count_ok:
            strict_failures.append(f"count:{table}:{actual}!={expected}")
        if not hash_ok:
            strict_failures.append(f"hash:{table}")

    if "announce_fires" in expected_hashes:
        actual = db_counts.get("announce_fires", 0)
        hash_actual = _baseline_hash(conn, "announce_fires")
        ok = hash_actual == expected_hashes["announce_fires"] and actual == expected_counts.get("announce_fires", 0)
        table_rows.append(
            {
                "table": "announce_fires",
                "count": actual,
                "expected_count": expected_counts.get("announce_fires"),
                "count_ok": actual == expected_counts.get("announce_fires", 0),
                "hash": hash_actual,
                "expected_hash": expected_hashes["announce_fires"],
                "hash_ok": hash_actual == expected_hashes["announce_fires"],
            }
        )
        if not ok:
            strict_failures.append("hash:announce_fires")

    drift: list[dict] = []
    for table in ("deleted_facts", "interaction_summaries", "messages", "events"):
        actual = db_counts.get(table)
        if actual is None and lib.table_exists(conn, table):
            actual = lib.count_rows(conn, table)
        expected = expected_counts.get(table)
        if expected is not None and actual != expected:
            drift.append({"table": table, "count": actual, "baseline": expected})

    foreign_rows: dict[str, int] = {}
    for table in lib.BUSINESS_TABLES:
        foreign_rows[table] = int(
            conn.execute(
                f'SELECT count(*) FROM "{table}" WHERE bot_id IS NULL OR bot_id = \'\' OR bot_id <> ?',
                (bot_id,),
            ).fetchone()[0]
        )
    bots = {str(r["id"]): r["self_id"] for r in conn.execute("SELECT id, self_id FROM bots")}
    self_id_expected = lib.normalize_self_id(expected_bot.get("self_id"))
    self_id_ok = lib.normalize_self_id(bots.get(bot_id)) == self_id_expected

    report.update(
        {
            "tables": table_rows,
            "drift": drift,
            "foreign_bot_rows": {k: v for k, v in foreign_rows.items() if v},
            "bots_self_id": bots,
            "self_id_expected": self_id_expected,
            "self_id_ok": self_id_ok,
            "integrity_check": lib.integrity_check(conn),
            "foreign_key_check": lib.foreign_key_check(conn),
        }
    )
    report["ok"] = (
        not strict_failures
        and not any(foreign_rows.values())
        and report["self_id_ok"]
        and report["integrity_check"] == "ok"
        and not report["foreign_key_check"]
    )
    report["failures"] = strict_failures
    return 0 if report["ok"] else 1


def cmd_rollback(conn: sqlite3.Connection, report: dict, baseline: dict) -> int:
    state = lib.bot_id_columns(conn)
    report["bot_id_columns"] = state
    report["migrated"] = all(state.values())
    meta = lib.meta(conn)
    report["schema_meta"] = meta
    expected_counts = (baseline.get("db") or {}).get("counts") or {}
    expected_hashes = (baseline.get("db") or {}).get("hashes_sha256") or {}
    db_counts = lib.counts(conn, AC02_TABLES + ["announce_fires"])
    report["counts"] = db_counts
    failures: list[str] = []
    if report["migrated"]:
        failures.append("schema_still_v130")
    if meta.get("schema_version") == lib.SCHEMA_AFTER:
        failures.append("schema_meta_still_1.3.0")
    for table in AC02_TABLES:
        if db_counts.get(table) != expected_counts.get(table):
            failures.append(f"count:{table}:{db_counts.get(table)}!={expected_counts.get(table)}")
        if table in expected_hashes:
            actual = _baseline_hash(conn, table)
            if actual != expected_hashes[table]:
                failures.append(f"hash:{table}")
    report["integrity_check"] = lib.integrity_check(conn)
    report["foreign_key_check"] = lib.foreign_key_check(conn)
    if report["integrity_check"] != "ok":
        failures.append("integrity_check")
    if report["foreign_key_check"]:
        failures.append("foreign_key_check")
    drift = []
    for table in ("deleted_facts", "interaction_summaries", "messages", "events"):
        actual = db_counts.get(table)
        if table not in db_counts:
            actual = lib.count_rows(conn, table)
        expected = expected_counts.get(table)
        if expected is not None and actual != expected:
            drift.append({"table": table, "count": actual, "baseline": expected})
    report["drift"] = drift
    report["failures"] = failures
    report["ok"] = not failures
    return 0 if report["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v1.3.0 迁移校验")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("schema", "backfill", "rollback"):
        part = sub.add_parser(name)
        part.add_argument("--db", required=True)
        part.add_argument("--baseline", default="")
        part.add_argument("--bot-id", default="")
        part.add_argument("--json", default="")
    args = parser.parse_args(argv)

    report: dict = {"ok": False, "command": args.command, "db": str(Path(args.db).resolve())}
    path = Path(args.db)
    if not path.exists():
        report["error"] = "db_not_found"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    baseline = _load_baseline(args.baseline)
    conn = lib.connect(path, readonly=True)
    try:
        if args.command == "schema":
            code = cmd_schema(conn, report, baseline)
        elif args.command == "backfill":
            code = cmd_backfill(conn, report, baseline, args.bot_id)
        else:
            code = cmd_rollback(conn, report, baseline)
    finally:
        conn.close()
    lib.write_report(args.json, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
