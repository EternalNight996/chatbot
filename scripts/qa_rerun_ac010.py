#!/usr/bin/env python
"""AC-01/02/10 冻结字节复跑（v1.3.0 W1 补课，决策 D12/D13）。

只操作 staging 下的迁移实验室副本，不碰生产 8787 / D:\\Chatbot\\data / 真实群。

  python scripts/qa_rerun_ac010.py run --commit dcbf4af

流程（全部用 `git show <commit>:scripts/...` 导出的脚本字节）：
  sample → dry-run → apply ×2 → schema → backfill
         → rollback → verify rollback → 列检查 → remigrate → schema
证据落 docs/evidence/v1.3.0/AC-01|AC-02|AC-10/rc-<label>/。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

STAGING = Path(r"D:\Chatbot\staging")
PROD_DB = Path(r"D:\Chatbot\data\ccp.db")
PY = sys.executable
IMMUTABLE = [
    "personas", "person_facts", "person_profiles", "group_facts",
    "role_switch_state", "chat_settings", "memory_extract_runs",
]
APPEND = ["events", "messages"]
OTHER = ["interaction_summaries", "deleted_facts", "announce_fires"]
SCRIPTS = [
    "migrate_v130_multibot.py",
    "rollback_v130_multibot.py",
    "verify_v130.py",
    "v130_migration_lib.py",
]
BOT_ID = "bot_080846a0515c"


def iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(cmd: list[str], log: Path, timeout: int = 180) -> tuple[int, str]:
    started = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    output = (proc.stdout or "") + (proc.stderr or "")
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(
        f"$ {' '.join(cmd)}\n# exit={proc.returncode} elapsed={time.time() - started:.2f}s\n\n{output}",
        encoding="utf-8",
    )
    return proc.returncode, output


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return bool(row)


def counts(db: Path, tables: list[str]) -> dict:
    db = Path(db)
    uri = f"file:{db}?mode=ro" if db.resolve() == PROD_DB.resolve() else str(db)
    conn = sqlite3.connect(uri, uri=db.resolve() == PROD_DB.resolve(), timeout=15)
    try:
        return {
            table: conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in tables
            if table_exists(conn, table)
        }
    finally:
        conn.close()


def columns(db: Path, tables: list[str]) -> dict:
    conn = sqlite3.connect(str(db), timeout=15)
    try:
        return {
            table: any(str(row[1]) == "bot_id" for row in conn.execute(f'PRAGMA table_info("{table}")'))
            for table in tables
        }
    finally:
        conn.close()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="AC-01/02/10 冻结字节复跑")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "sample"])
    parser.add_argument("--commit", default="dcbf4af89a39cd7a438a6976a0b083339f757ac7")
    parser.add_argument("--label", default="", help="证据目录后缀，默认取 commit 前 7 位")
    parser.add_argument("--lab", default=str(STAGING / "data" / "migration-lab-qa2"))
    parser.add_argument("--evidence", default=str(STAGING / "docs" / "evidence" / "v1.3.0"))
    parser.add_argument("--db", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    if args.command == "sample":
        db = Path(args.db)
        out = Path(args.out)
        write_json(
            out,
            {
                "captured_at": iso_now(),
                "db": str(db),
                "counts": counts(db, IMMUTABLE + APPEND + OTHER),
                "bots": counts(db, ["bots"]).get("bots"),
            },
        )
        print(f"sampled {db} -> {out}")
        return 0

    commit_sha = subprocess.run(
        ["git", "-C", str(STAGING), "rev-parse", args.commit],
        capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    if not commit_sha:
        print(f"FAIL commit not found: {args.commit}", file=sys.stderr)
        return 2
    commit = commit_sha

    ev = Path(args.evidence)
    lab = Path(args.lab)
    label = args.label or commit[:7]
    rc_dir = STAGING / ".pytest_tmp" / f"rc-{label}"
    dirs = {name: ev / name / f"rc-{label}" for name in ("AC-01", "AC-02", "AC-10")}

    # 1) 导出冻结提交的脚本字节
    if rc_dir.exists():
        shutil.rmtree(rc_dir)
    rc_dir.mkdir(parents=True, exist_ok=True)
    for name in SCRIPTS:
        code, text = run(
            ["git", "-C", str(STAGING), "show", f"{commit}:scripts/{name}"],
            rc_dir / f"{name}.git-show.log",
        )
        if code != 0:
            print(f"FAIL git show {name}: {text[:200]}", file=sys.stderr)
            return 2
        (rc_dir / name).write_text(text, encoding="utf-8")

    # 2) 证据目录 + 脚本 sha256
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    sha_lines = [f"# frozen commit {commit}", f"# generated_at {iso_now()}"]
    shas = {}
    for name in SCRIPTS:
        digest = sha256(rc_dir / name)
        shas[name] = digest
        sha_lines.append(f"{digest.upper()}  {name}")
    (dirs["AC-01"] / "script-sha256.txt").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")
    head = subprocess.run(
        ["git", "-C", str(STAGING), "rev-parse", "HEAD"],
        capture_output=True, text=True, timeout=30,
    ).stdout.strip()

    # 3) 全新迁移实验室副本（生产库只读备份）
    if lab.exists():
        resolved = lab.resolve()
        if STAGING.resolve() not in resolved.parents or "migration-lab" not in resolved.name:
            print(f"refuse: lab path not under staging migration-lab*: {resolved}", file=sys.stderr)
            return 2
        shutil.rmtree(lab)
    lab.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{PROD_DB}?mode=ro", uri=True)
    dst = sqlite3.connect(lab / "ccp.db")
    src.backup(dst)
    dst.close()
    src.close()

    start_sample = dirs["AC-02"] / "migrate-start-sample.json"
    write_json(
        start_sample,
        {
            "captured_at": iso_now(),
            "db": str(lab / "ccp.db"),
            "source": str(PROD_DB),
            "source_sha256": sha256(PROD_DB),
            "bots": counts(lab / "ccp.db", ["bots"]).get("bots"),
            "counts": counts(lab / "ccp.db", IMMUTABLE + APPEND + OTHER),
        },
    )
    start = load(start_sample)

    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    # 4) dry-run / apply x2 / schema
    code, _ = run([PY, str(rc_dir / "migrate_v130_multibot.py"), "--db", str(lab / "ccp.db"),
                   "--bot-id", BOT_ID, "--dry-run",
                   "--report", str(dirs["AC-01"] / "dryrun-report.json")],
                  dirs["AC-01"] / "dryrun-console.txt")
    check("AC01.dryrun.exit", code == 0, f"exit={code}")
    dry = load(dirs["AC-01"] / "dryrun-report.json")
    check("AC01.dryrun.ok", dry.get("ok") is True, f"ok={dry.get('ok')}")
    check("AC01.dryrun.changed", dry.get("changed") == 0, f"changed={dry.get('changed')}")

    code, _ = run([PY, str(rc_dir / "migrate_v130_multibot.py"), "--db", str(lab / "ccp.db"),
                   "--bot-id", BOT_ID, "--apply", "--backup-dir", str(lab / "backup"),
                   "--report", str(dirs["AC-01"] / "migrate-report-1.json")],
                  dirs["AC-01"] / "migrate-1-console.txt")
    check("AC01.apply1.exit", code == 0, f"exit={code}")
    mig1 = load(dirs["AC-01"] / "migrate-report-1.json")
    check("AC01.apply1.changed9", mig1.get("changed") == 9, f"changed={mig1.get('changed')}")
    check("AC01.apply1.backup_integrity", mig1.get("backup_integrity") == "ok",
          f"backup_integrity={mig1.get('backup_integrity')}")

    code, _ = run([PY, str(rc_dir / "migrate_v130_multibot.py"), "--db", str(lab / "ccp.db"),
                   "--bot-id", BOT_ID, "--apply", "--backup-dir", str(lab / "backup"),
                   "--report", str(dirs["AC-01"] / "migrate-report-2.json")],
                  dirs["AC-01"] / "migrate-2-console.txt")
    check("AC01.apply2.exit", code == 0, f"exit={code}")
    mig2 = load(dirs["AC-01"] / "migrate-report-2.json")
    check("AC01.apply2.idempotent", mig2.get("changed") == 0 and mig2.get("message") == "already_migrated",
          f"changed={mig2.get('changed')} message={mig2.get('message')}")

    code, text = run([PY, str(rc_dir / "verify_v130.py"), "schema", "--db", str(lab / "ccp.db"),
                      "--baseline", str(STAGING / "docs" / "design" / "v1.3.0" / "baseline-v122.json"),
                      "--json", str(dirs["AC-01"] / "schema-verify.json")],
                     dirs["AC-01"] / "schema-verify.txt")
    check("AC01.schema.exit", code == 0, f"exit={code}")
    schema = load(dirs["AC-01"] / "schema-verify.json")
    check("AC01.schema.ok", schema.get("schema_ok") is True, f"schema_ok={schema.get('schema_ok')}")
    check("AC01.schema.orphans", schema.get("orphans") == 0, f"orphans={schema.get('orphans')}")
    failed_checks = [item["name"] for item in schema.get("checks", []) if not item.get("ok")]
    check("AC01.schema.checks", not failed_checks, f"failed={failed_checks}")
    check("AC01.schema.integrity",
          mig1.get("integrity_check") == "ok" and not mig1.get("foreign_key_check") and not mig1.get("duplicate_self_id"),
          f"integrity={mig1.get('integrity_check')} fk={mig1.get('foreign_key_check')} dup={mig1.get('duplicate_self_id')}")

    # 5) backfill（7 张不可变表 + drift）
    code, _ = run([PY, str(rc_dir / "verify_v130.py"), "backfill", "--db", str(lab / "ccp.db"),
                   "--bot-id", BOT_ID,
                   "--baseline", str(STAGING / "docs" / "design" / "v1.3.0" / "baseline-v122.json"),
                   "--json", str(dirs["AC-02"] / "backfill.json")],
                  dirs["AC-02"] / "backfill.txt")
    check("AC02.backfill.exit", code == 0, f"exit={code}")
    backfill = load(dirs["AC-02"] / "backfill.json")
    check("AC02.backfill.ok", backfill.get("ok") is True and backfill.get("failures") == [],
          f"ok={backfill.get('ok')} failures={backfill.get('failures')}")
    by_table = {row["table"]: row for row in backfill.get("tables", [])}
    for table in IMMUTABLE:
        row = by_table.get(table) or {}
        check(f"AC02.table.{table}", bool(row.get("count_ok")) and bool(row.get("hash_ok")),
              f"count={row.get('count')} expected={row.get('expected_count')} "
              f"count_ok={row.get('count_ok')} hash_ok={row.get('hash_ok')}")
    check("AC02.interaction_summaries",
          backfill.get("counts", {}).get("interaction_summaries") == 15 == start["counts"].get("interaction_summaries"),
          f"after={backfill.get('counts', {}).get('interaction_summaries')} "
          f"start={start['counts'].get('interaction_summaries')}")
    drift = backfill.get("drift") or []
    drift_ok = all(item["table"] in APPEND and item["count"] >= start["counts"].get(item["table"], -1) for item in drift)
    check("AC02.drift.only_append_no_loss", drift_ok, f"drift={drift}")
    check("AC02.foreign_bot_rows", not backfill.get("foreign_bot_rows"), f"rows={backfill.get('foreign_bot_rows')}")

    # 6) rollback（副本，用 apply1 的冷备）
    backups = sorted((lab / "backup").glob("pre-v130-*/ccp.db"), key=lambda p: p.stat().st_mtime)
    check("AC10.pre_backup", bool(backups), f"backups={[str(p) for p in backups]}")
    rb_dir = STAGING / ".pytest_tmp" / "v130-rollback-check"
    if rb_dir.exists():
        shutil.rmtree(rb_dir)
    rb_dir.mkdir(parents=True, exist_ok=True)
    pre = backups[0]
    shutil.copy2(pre, rb_dir / "ccp-pre.db")
    shutil.copy2(lab / "ccp.db", rb_dir / "ccp.db")

    code, text = run([PY, str(rc_dir / "rollback_v130_multibot.py"), "--db", str(rb_dir / "ccp.db"),
                      "--backup", str(rb_dir / "ccp-pre.db"), "--apply",
                      "--report", str(dirs["AC-10"] / "rollback-report.json")],
                     dirs["AC-10"] / "rollback-console.txt")
    if code != 0 and "force" in text.lower():
        code, text = run([PY, str(rc_dir / "rollback_v130_multibot.py"), "--db", str(rb_dir / "ccp.db"),
                          "--backup", str(rb_dir / "ccp-pre.db"), "--apply", "--force",
                          "--report", str(dirs["AC-10"] / "rollback-report.json")],
                         dirs["AC-10"] / "rollback-console-force.txt")
    check("AC10.rollback.exit", code == 0, f"exit={code}")
    rollback = load(dirs["AC-10"] / "rollback-report.json")
    check("AC10.rollback.message", rollback.get("message") == "restored", f"message={rollback.get('message')}")

    cols = columns(rb_dir / "ccp.db", IMMUTABLE + ["deleted_facts", "interaction_summaries"])
    write_json(dirs["AC-10"] / "rollback-columns-before-remigrate.json", cols)
    check("AC10.columns_removed", not any(cols.values()), f"columns={cols}")

    code, _ = run([PY, str(rc_dir / "verify_v130.py"), "rollback", "--db", str(rb_dir / "ccp.db"),
                   "--baseline", str(STAGING / "docs" / "design" / "v1.3.0" / "baseline-v122.json"),
                   "--json", str(dirs["AC-10"] / "verify-rollback-before-remigrate.json")],
                  dirs["AC-10"] / "verify-rollback.txt")
    check("AC10.verify_rollback.exit", code == 0, f"exit={code}")
    verify_rb = load(dirs["AC-10"] / "verify-rollback-before-remigrate.json")
    rb_drift = verify_rb.get("drift") or []
    rb_drift_ok = all(item["table"] in APPEND and item["count"] >= start["counts"].get(item["table"], -1) for item in rb_drift)
    check("AC10.verify_rollback.ok", verify_rb.get("ok") is True and verify_rb.get("failures") == [] and rb_drift_ok,
          f"ok={verify_rb.get('ok')} failures={verify_rb.get('failures')} drift={rb_drift}")
    check("AC10.integrity", rollback.get("integrity_check") == "ok" and not rollback.get("foreign_key_check"),
          f"integrity={rollback.get('integrity_check')} fk={rollback.get('foreign_key_check')}")

    code, _ = run([PY, str(rc_dir / "migrate_v130_multibot.py"), "--db", str(rb_dir / "ccp.db"),
                   "--bot-id", BOT_ID, "--apply", "--backup-dir", str(rb_dir / "backup"),
                   "--report", str(dirs["AC-10"] / "remigrate-report.json")],
                  dirs["AC-10"] / "remigrate-console.txt")
    check("AC10.remigrate.exit", code == 0, f"exit={code}")
    remig = load(dirs["AC-10"] / "remigrate-report.json")
    check("AC10.remigrate.changed9", remig.get("changed") == 9 and remig.get("ok") is True,
          f"changed={remig.get('changed')} ok={remig.get('ok')}")

    after = counts(rb_dir / "ccp.db", IMMUTABLE + ["interaction_summaries"])
    compare = {table: {"start": start["counts"].get(table), "after_remigrate": after.get(table)}
               for table in IMMUTABLE + ["interaction_summaries"]}
    check("AC10.counts_preserved", all(v["start"] == v["after_remigrate"] for v in compare.values()), str(compare))

    # 7) 生产库零改动 + 汇总
    prod_after = counts(PROD_DB, IMMUTABLE + ["interaction_summaries", "bots"])
    prod_same = all(start["counts"].get(k) == v for k, v in prod_after.items() if k in start["counts"])
    check("PROD.counts_unchanged", prod_same, f"prod={prod_after} start={start['counts']}")

    ac01 = all(item["ok"] for item in checks if item["name"].startswith("AC01"))
    ac02 = all(item["ok"] for item in checks if item["name"].startswith("AC02"))
    ac10_db = all(item["ok"] for item in checks if item["name"].startswith("AC10"))

    summary = {
        "generated_at": iso_now(),
        "staging_head": head,
        "frozen_commit": commit,
        "script_sha256": shas,
        "lab_db": str(lab / "ccp.db"),
        "prod_db": str(PROD_DB),
        "start_sample": str(start_sample),
        "checks": checks,
        "verdicts": {
            "AC-01": "PASS" if ac01 else "FAIL",
            "AC-02": "PASS" if ac02 else "FAIL",
            "AC-10": "PARTIAL" if ac10_db else "FAIL",
            "AC-10_db_level": "PASS" if ac10_db else "FAIL",
            "AC-10_service_rollback": "UNVERIFIED",
            "prod_unchanged": prod_same,
        },
    }
    write_json(ev / f"AC-01/rc-{label}/summary.json", summary)
    write_json(ev / f"AC-02/rc-{label}/summary.json", summary)
    write_json(ev / f"AC-10/rc-{label}/summary.json", summary)

    lines = [
        f"# AC-01/02/10 冻结字节复跑（{commit[:12]}）",
        "",
        f"- 生成时间：{summary['generated_at']}",
        f"- staging HEAD：`{head}`",
        f"- 冻结提交：`{commit}`",
        f"- 迁移库：`{lab / 'ccp.db'}`（生产只读副本）",
        f"- 脚本 SHA256：见 `script-sha256.txt`",
        "",
        "| 检查 | 结果 | 明细 |",
        "|---|---|---|",
    ]
    for item in checks:
        lines.append(f"| {item['name']} | {'PASS' if item['ok'] else 'FAIL'} | {item['detail']} |")
    lines += [
        "",
        "## 结论",
        f"- AC-01：**{summary['verdicts']['AC-01']}**（迁移幂等 + 结构完整）",
        f"- AC-02：**{summary['verdicts']['AC-02']}**（7 张不可变表；interaction_summaries=15；追加表只判不丢行）",
        f"- AC-10：**{summary['verdicts']['AC-10']}**（DB 级 {summary['verdicts']['AC-10_db_level']}；服务级回滚 UNVERIFIED，缺陷 D10）",
        f"- 生产库计数未变：{prod_same}",
        "",
    ]
    (ev / f"AC-01/rc-{label}/SUMMARY.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(summary["verdicts"], ensure_ascii=False))
    failed = [item["name"] for item in checks if not item["ok"]]
    print(f"checks={len(checks)} failed={len(failed)} {failed}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
