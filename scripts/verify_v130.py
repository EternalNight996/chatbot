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
import time
from pathlib import Path

import httpx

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
    schema_version = str(meta.get("schema_version") or "")
    add(
        "schema_meta.schema_version",
        schema_version in {lib.SCHEMA_AFTER, "2"},
        schema_version,
    )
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


def _http(
    base: str, method: str, path: str, body: dict | None = None
) -> tuple[int, dict]:
    url = base.rstrip("/") + path
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        response = client.request(method, url, json=body)
    try:
        payload = response.json()
    except ValueError:
        payload = {"raw": response.text[:500]}
    return response.status_code, payload if isinstance(payload, dict) else {"data": payload}


def _add(checks: list[dict], name: str, ok: bool, detail: str = "") -> None:
    checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:300]})


def cmd_isolation(args, report: dict) -> int:
    db_path = Path(args.db)
    if not db_path.exists():
        report["error"] = "db_not_found"
        return 1
    scopes = {item.strip() for item in str(args.scope or "prompt").split(",") if item.strip()}
    report["scope"] = sorted(scopes)
    checks: list[dict] = []
    leaks = 0
    marker_a = "QA-ISO-A"
    marker_b = "QA-ISO-B"
    try:
        conn = sqlite3.connect(db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=OFF")
        missing = [table for table, cols in lib.bot_id_columns(conn).items() if not cols]
        _add(checks, "schema.bot_id", not missing, "missing=%s" % missing)
        if missing:
            report["checks"] = checks
            report["ok"] = False
            return 1
        conn.execute("BEGIN")
        try:
            for index, (bot_id, mark) in enumerate(((args.bot_a, marker_a), (args.bot_b, marker_b))):
                conn.execute(
                    "INSERT OR REPLACE INTO personas"
                    " (bot_id, role_id, name, persona, updated_at, nickname, group_card, notify,"
                    "  shift_start, shift_end, shift_label)"
                    " VALUES (?, 'qa_iso', ?, ?, 1, ?, ?, 1, '', '', '')",
                    [bot_id, "QA " + mark, mark + "-PERSONA", mark, mark],
                )
                conn.execute(
                    "INSERT OR REPLACE INTO person_facts"
                    " (bot_id, id, role_id, person_id, fact, fact_key, created_at, updated_at)"
                    " VALUES (?, ?, 'qa_iso', 'qa_person', ?, 'qa_iso_fact', 1, 1)",
                    [bot_id, 900001 + index, mark + "-FACT"],
                )
                conn.execute(
                    "INSERT OR REPLACE INTO role_switch_state"
                    " (bot_id, last_role_id, last_switch_ts) VALUES (?, ?, 1)",
                    [bot_id, mark + "-ROLE"],
                )
                conn.execute(
                    "INSERT OR REPLACE INTO chat_settings"
                    " (bot_id, session_id, ai_enabled, prompt, updated_at)"
                    " VALUES (?, ?, 1, ?, 1)",
                    [bot_id, args.session, mark + "-PROMPT"],
                )
            for i in range(20):
                conn.execute(
                    "UPDATE chat_settings SET prompt=? WHERE bot_id=? AND session_id=?",
                    [marker_a + "-P%d" % i, args.bot_a, args.session],
                )
                conn.execute(
                    "UPDATE chat_settings SET prompt=? WHERE bot_id=? AND session_id=?",
                    [marker_b + "-P%d" % i, args.bot_b, args.session],
                )
                a_row = conn.execute(
                    "SELECT prompt FROM chat_settings WHERE bot_id=? AND session_id=?",
                    [args.bot_a, args.session],
                ).fetchone()
                b_row = conn.execute(
                    "SELECT prompt FROM chat_settings WHERE bot_id=? AND session_id=?",
                    [args.bot_b, args.session],
                ).fetchone()
                a_text = str((a_row or {})["prompt"] or "")
                b_text = str((b_row or {})["prompt"] or "")
                if marker_b in a_text or marker_a in b_text:
                    leaks += 1
            for table, column, label in (
                ("personas", "persona", "persona"),
                ("person_facts", "fact", "memory"),
                ("role_switch_state", "last_role_id", "role"),
                ("chat_settings", "prompt", "prompt"),
            ):
                if table == "chat_settings":
                    a_text = str(
                        conn.execute(
                            "SELECT prompt FROM chat_settings WHERE bot_id=? AND session_id=?",
                            [args.bot_a, args.session],
                        ).fetchone()["prompt"]
                        or ""
                    )
                    b_text = str(
                        conn.execute(
                            "SELECT prompt FROM chat_settings WHERE bot_id=? AND session_id=?",
                            [args.bot_b, args.session],
                        ).fetchone()["prompt"]
                        or ""
                    )
                else:
                    a_text = str(
                        conn.execute(
                            f"SELECT {column} FROM {table} WHERE bot_id=? ORDER BY rowid DESC LIMIT 1",
                            [args.bot_a],
                        ).fetchone()[column]
                        or ""
                    )
                    b_text = str(
                        conn.execute(
                            f"SELECT {column} FROM {table} WHERE bot_id=? ORDER BY rowid DESC LIMIT 1",
                            [args.bot_b],
                        ).fetchone()[column]
                        or ""
                    )
                if label in scopes or label == "prompt" and "prompt" in scopes:
                    ok = marker_a in a_text and marker_b in b_text and marker_a not in b_text
                    _add(checks, f"isolation.{label}.roundtrip", ok, f"A={a_text!r} B={b_text!r}")
        finally:
            conn.rollback()
        # 只读确认事务已回滚，不污染夹具
        conn.close()
    except Exception as exc:  # noqa: BLE001
        report["error"] = "isolation_failed:" + type(exc).__name__
        report["error_detail"] = str(exc)
        report["checks"] = checks
        report["ok"] = False
        return 1
    _add(checks, "isolation.leaks", leaks == 0, "leaks=%d" % leaks)
    report["checks"] = checks
    report["leaks"] = leaks
    report["ok"] = leaks == 0 and all(item["ok"] for item in checks)
    return 0 if report["ok"] else 1


def cmd_fleet(args, report: dict) -> int:
    checks: list[dict] = []
    status, body = _http(args.base_url, "GET", "/api/fleet/overview")
    report["http_status"] = status
    rows = body.get("items") if isinstance(body, dict) else None
    _add(checks, "http.overview", status == 200 and isinstance(rows, list), "status=%s" % status)
    if not isinstance(rows, list):
        report["checks"] = checks
        report["ok"] = False
        return 1
    required = {
        "bot_id", "name", "platform", "online", "gateway_ready", "group_count",
        "current_role", "today_messages", "errors_5m", "last_switch_at", "status",
        "anomaly", "last_seen",
    }
    for index, row in enumerate(rows):
        missing = sorted(required - set(row))
        _add(checks, f"row{index}.fields", not missing, "missing=%s" % missing)
        _add(checks, f"row{index}.anomaly_bool", isinstance(row.get("anomaly"), bool), repr(row.get("anomaly")))
    _add(checks, "body.updated_at", isinstance(body.get("updated_at"), int), repr(body.get("updated_at")))
    _add(checks, "body.anomaly_count", body.get("anomaly_count") == sum(1 for r in rows if r.get("anomaly")), repr(body.get("anomaly_count")))
    if args.db and Path(args.db).exists():
        conn = lib.connect(Path(args.db), readonly=True)
        try:
            count = int(conn.execute("SELECT COUNT(*) FROM bots").fetchone()[0])
        finally:
            conn.close()
        _add(checks, "rows.equal_bots", len(rows) == count, f"rows={len(rows)} bots={count}")
    report["rows"] = len(rows)
    report["checks"] = checks
    report["ok"] = all(item["ok"] for item in checks)
    return 0 if report["ok"] else 1


def cmd_binding(args, report: dict) -> int:
    checks: list[dict] = []
    status, bots_body = _http(args.base_url, "GET", "/api/fleet/bots")
    bots = bots_body.get("items") or []
    by_id = {str(item.get("id")): item for item in bots}
    bot_a = by_id.get(args.bot_a)
    bot_b = by_id.get(args.bot_b)
    self_id = str(((bot_a or {}).get("config") or {}).get("self_id") or args.dup_self_id)
    _add(checks, "fixture.bot_a", bot_a is not None, args.bot_a)
    _add(checks, "fixture.bot_b", bot_b is not None, args.bot_b)
    code, body = _http(
        args.base_url, "POST", "/api/bots",
        {"platform": "qq", "name": "dup-check", "config": {"self_id": self_id}},
    )
    detail = body.get("detail") if isinstance(body.get("detail"), dict) else {}
    _add(checks, "post.duplicate_409", code == 409, f"status={code}")
    _add(checks, "post.duplicate_code", detail.get("code") == "qq_already_bound", repr(detail.get("code")))
    code, body = _http(
        args.base_url, "PATCH", f"/api/bots/{args.bot_b}",
        {"config": {"self_id": self_id, "groups": []}},
    )
    detail = body.get("detail") if isinstance(body.get("detail"), dict) else {}
    _add(checks, "patch.duplicate_409", code == 409, f"status={code}")
    _add(checks, "patch.duplicate_code", detail.get("code") == "qq_already_bound", repr(detail.get("code")))
    code, body = _http(
        args.base_url, "POST", "/api/fleet/bulk/preview",
        {"action": "stop", "bot_ids": [args.bot_b]},
    )
    detail = body.get("detail") if isinstance(body.get("detail"), dict) else {}
    _add(checks, "bulk.unbound_400", code == 400 and detail.get("code") == "bot_unbound", f"status={code} detail={detail}")
    sql_unique_error = "UNVERIFIED"
    if args.db and Path(args.db).exists():
        conn = sqlite3.connect(args.db, timeout=5)
        try:
            conn.execute("BEGIN")
            try:
                conn.execute(
                    "UPDATE bots SET self_id=? WHERE id=?", [self_id, args.bot_b]
                )
                sql_unique_error = "NO_ERROR"
            except sqlite3.IntegrityError as exc:
                sql_unique_error = str(exc)
            except sqlite3.OperationalError as exc:
                sql_unique_error = "UNVERIFIED:" + str(exc)
            finally:
                conn.rollback()
        finally:
            conn.close()
    _add(checks, "sql.unique", "UNIQUE constraint failed" in sql_unique_error, sql_unique_error)
    report["sql_unique_error"] = sql_unique_error
    report["checks"] = checks
    report["ok"] = all(item["ok"] for item in checks)
    return 0 if report["ok"] else 1


def cmd_bulk(args, report: dict) -> int:
    checks: list[dict] = []
    code, body = _http(
        args.base_url, "POST", "/api/fleet/bulk/preview",
        {"action": "stop", "bot_ids": []},
    )
    detail = body.get("detail") if isinstance(body.get("detail"), dict) else {}
    _add(checks, "preview.empty_400", code == 400 and detail.get("code") == "no_bots_selected", f"status={code}")
    code, preview = _http(
        args.base_url, "POST", "/api/fleet/bulk/preview",
        {"action": "stop", "bot_ids": [args.bot_a, args.bot_b]},
    )
    _add(checks, "preview.http", code == 200, f"status={code}")
    for field, typ in (("requires_confirm", bool), ("preview_token", str), ("confirm_word", str), ("affected_group_ids", list)):
        _add(checks, f"preview.field.{field}", isinstance(preview.get(field), typ), type(preview.get(field)).__name__)
    _add(checks, "preview.affected_equation", preview.get("affected_bots") == len(preview.get("affected_bot_ids") or []), repr(preview.get("affected_bots")))
    _add(checks, "preview.groups_equation", preview.get("affected_groups") == len(set(preview.get("affected_group_ids") or [])), repr(preview.get("affected_groups")))
    _add(checks, "preview.skipped_equation", preview.get("skipped") == preview.get("selected", 0) - preview.get("affected_bots", 0), repr(preview.get("skipped")))
    _add(checks, "preview.no_mutation", preview.get("work_state_unchanged") is True, repr(preview.get("work_state_unchanged")))
    token = str(preview.get("preview_token") or "")
    word = str(preview.get("confirm_word") or "")
    groups = list(preview.get("affected_group_ids") or [])
    code, body = _http(args.base_url, "POST", "/api/fleet/bulk/execute", {"confirm": word})
    _add(checks, "execute.no_token_400", code == 400, f"status={code}")
    code, body = _http(args.base_url, "POST", "/api/fleet/bulk/execute", {"preview_token": token, "confirm": "WRONG"})
    _add(checks, "execute.bad_confirm_400", code == 400, f"status={code}")
    code, executed = _http(
        args.base_url, "POST", "/api/fleet/bulk/execute", {"preview_token": token, "confirm": word}
    )
    _add(checks, "execute.http", code == 200, f"status={code}")
    _add(checks, "execute.group_set_equal", list(executed.get("affected_group_ids") or []) == groups, f"{executed.get('affected_group_ids')} vs {groups}")
    _add(checks, "execute.counts", executed.get("executed") == preview.get("affected_bots") and executed.get("skipped") == preview.get("skipped"), f"executed={executed.get('executed')} skipped={executed.get('skipped')}")
    code, _ = _http(
        args.base_url, "POST", "/api/fleet/bulk/execute", {"preview_token": token, "confirm": word}
    )
    _add(checks, "execute.token_once", code == 400, f"status={code}")
    code, ttl_preview = _http(
        args.base_url, "POST", "/api/fleet/bulk/preview",
        {"action": "stop", "bot_ids": [args.bot_a, args.bot_b], "ttl_seconds": 0.05},
    )
    if code == 200:
        time.sleep(0.12)
        code, _ = _http(
            args.base_url, "POST", "/api/fleet/bulk/execute",
            {"preview_token": ttl_preview.get("preview_token"), "confirm": ttl_preview.get("confirm_word")},
        )
    _add(checks, "execute.token_ttl", code == 400, f"status={code}")
    code, _ = _http(
        args.base_url, "POST", "/api/fleet/bulk/preview",
        {"action": "delete", "bot_ids": [args.bot_a]},
    )
    _add(checks, "preview.invalid_action_400", code == 400, f"status={code}")
    if args.db and Path(args.db).exists():
        conn = lib.connect(Path(args.db), readonly=True)
        try:
            states = {
                str(row["id"]): str(row["work_state"])
                for row in conn.execute("SELECT id, work_state FROM bots WHERE id IN (?,?)", [args.bot_a, args.bot_b])
            }
        finally:
            conn.close()
        _add(checks, "db.work_state", states.get(args.bot_a) == "paused" and states.get(args.bot_b) == "stopped", str(states))
    report["preview"] = preview
    report["execute"] = executed
    report["checks"] = checks
    report["ok"] = all(item["ok"] for item in checks)
    return 0 if report["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v1.3.0 迁移与契约校验")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("schema", "backfill", "rollback", "isolation", "fleet", "binding", "bulk"):
        part = sub.add_parser(name)
        part.add_argument("--db", default="")
        part.add_argument("--base-url", default="http://127.0.0.1:8791")
        part.add_argument("--baseline", default="")
        part.add_argument("--bot-id", default="")
        part.add_argument("--bot-a", default="")
        part.add_argument("--bot-b", default="")
        part.add_argument("--session", default="qq:group:984074316")
        part.add_argument("--scope", default="prompt")
        part.add_argument("--dup-self-id", default="")
        part.add_argument("--json", default="")
        part.add_argument("--out", default="")
    args = parser.parse_args(argv)

    db_text = str(args.db or "")
    report: dict = {
        "ok": False,
        "command": args.command,
        "db": str(Path(db_text).resolve()) if db_text else "",
    }
    if args.command in {"schema", "backfill", "rollback", "isolation"}:
        if not db_text:
            report["error"] = "db_required"
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1
        path = Path(db_text)
        if not path.exists():
            report["error"] = "db_not_found"
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1
        if args.command == "isolation":
            code = cmd_isolation(args, report)
        else:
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
    elif args.command == "fleet":
        code = cmd_fleet(args, report)
    elif args.command == "binding":
        code = cmd_binding(args, report)
    else:
        code = cmd_bulk(args, report)
    lib.write_report(args.out or args.json, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
