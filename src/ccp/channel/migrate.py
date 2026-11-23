"""``channel.db`` 迁移与回滚。

只建/删本模块声明的 8 张表，不触碰 ``ccp.db``、``commands``、``bots``。
重复执行幂等；迁移前默认备份到 ``<db_dir>/backups/channel-<ts>.db``。

    python -m ccp.channel.migrate --db D:\\Chatbot\\staging\\data\\channel.db
    python -m ccp.channel.migrate --db ... --rollback-to 0 --yes
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from . import CHANNEL_SCHEMA_VERSION

CHANNEL_TABLES: tuple[str, ...] = (
    "channel_accounts",
    "channel_tasks",
    "channel_task_steps",
    "channel_approvals",
    "channel_artifacts",
    "channel_audit",
    "channel_rate_buckets",
    "channel_devices",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS channel_accounts (
  account_id       TEXT PRIMARY KEY,
  platform         TEXT NOT NULL,
  channel_mode     TEXT NOT NULL,
  display_name     TEXT NOT NULL,
  bot_id           TEXT,
  credential_ref   TEXT,
  device_id        TEXT,
  capabilities     TEXT NOT NULL DEFAULT '[]',
  daily_quota      TEXT NOT NULL DEFAULT '{}',
  status           TEXT NOT NULL DEFAULT 'active',
  risk_state       TEXT NOT NULL DEFAULT 'ok',
  last_ok_at       INTEGER,
  created_at       INTEGER NOT NULL,
  updated_at       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_tasks (
  task_id          TEXT PRIMARY KEY,
  parent_task_id   TEXT,
  title            TEXT NOT NULL,
  intent           TEXT NOT NULL,
  platform         TEXT NOT NULL,
  account_id       TEXT NOT NULL REFERENCES channel_accounts(account_id),
  channel_mode     TEXT NOT NULL,
  target_ref       TEXT NOT NULL DEFAULT '{}',
  content_artifact_id TEXT,
  content_sha256   TEXT,
  args_json        TEXT NOT NULL DEFAULT '{}',
  args_hash        TEXT NOT NULL,
  steps_json       TEXT NOT NULL DEFAULT '[]',
  state            TEXT NOT NULL DEFAULT 'queued',
  wait_reason      TEXT,
  risk             TEXT NOT NULL DEFAULT 'write',
  priority         TEXT NOT NULL DEFAULT 'P2',
  attempts         INTEGER NOT NULL DEFAULT 0,
  max_attempts     INTEGER NOT NULL DEFAULT 3,
  next_retry_at    INTEGER,
  scheduled_at     INTEGER,
  approval_id      TEXT,
  idempotency_key  TEXT NOT NULL UNIQUE,
  dedupe_key       TEXT NOT NULL,
  created_by_type  TEXT NOT NULL,
  created_by_id    TEXT NOT NULL,
  bot_id           TEXT,
  thread_id        TEXT,
  room_id          TEXT,
  trace_id         TEXT NOT NULL,
  error_code       TEXT,
  error_message    TEXT,
  result_json      TEXT NOT NULL DEFAULT '{}',
  created_at       INTEGER NOT NULL,
  started_at       INTEGER,
  finished_at      INTEGER,
  updated_at       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ct_state ON channel_tasks(state, priority, created_at);
CREATE INDEX IF NOT EXISTS idx_ct_account ON channel_tasks(account_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ct_dedupe ON channel_tasks(dedupe_key, created_at DESC);

CREATE TABLE IF NOT EXISTS channel_task_steps (
  step_id          TEXT PRIMARY KEY,
  task_id          TEXT NOT NULL REFERENCES channel_tasks(task_id) ON DELETE CASCADE,
  seq              INTEGER NOT NULL,
  name             TEXT NOT NULL,
  adapter          TEXT NOT NULL,
  state            TEXT NOT NULL DEFAULT 'pending',
  request_digest   TEXT,
  response_digest  TEXT,
  evidence_path    TEXT,
  error_code       TEXT,
  started_at       INTEGER,
  finished_at      INTEGER,
  UNIQUE(task_id, seq)
);

CREATE TABLE IF NOT EXISTS channel_approvals (
  approval_id      TEXT PRIMARY KEY,
  task_id          TEXT NOT NULL REFERENCES channel_tasks(task_id),
  decision         TEXT NOT NULL,
  approved_by      TEXT NOT NULL,
  content_sha256   TEXT NOT NULL,
  args_hash        TEXT NOT NULL,
  scope_json       TEXT NOT NULL DEFAULT '{}',
  token_hash       TEXT NOT NULL,
  expires_at       INTEGER NOT NULL,
  used_at          INTEGER,
  reason           TEXT,
  created_at       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_artifacts (
  artifact_id      TEXT PRIMARY KEY,
  task_id          TEXT,
  type             TEXT NOT NULL,
  name             TEXT NOT NULL,
  rel_path         TEXT NOT NULL,
  sha256           TEXT NOT NULL,
  bytes            INTEGER NOT NULL,
  mime             TEXT,
  expires_at       INTEGER,
  created_at       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_audit (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  ts               INTEGER NOT NULL,
  actor_type       TEXT NOT NULL,
  actor_id         TEXT NOT NULL,
  action           TEXT NOT NULL,
  task_id          TEXT,
  tool             TEXT,
  args_digest      TEXT,
  result_code      TEXT,
  detail_json      TEXT NOT NULL DEFAULT '{}',
  prev_hash        TEXT,
  hash             TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_rate_buckets (
  bucket_key       TEXT PRIMARY KEY,
  tokens           REAL NOT NULL,
  updated_at       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_devices (
  device_id        TEXT PRIMARY KEY,
  name             TEXT NOT NULL,
  kind             TEXT NOT NULL,
  account_id       TEXT,
  agent_version    TEXT,
  status           TEXT NOT NULL DEFAULT 'offline',
  last_heartbeat   INTEGER,
  screen_state     TEXT,
  proxy_ref        TEXT,
  created_at       INTEGER NOT NULL
);
"""

SCHEMA_META_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

# P0 不接真号：迁移时幂等写入演示账号，供 8790 + 假适配器直接跑通。
DEMO_ACCOUNTS: tuple[dict[str, Any], ...] = (
    {
        "account_id": "acct_dy_001",
        "platform": "douyin",
        "channel_mode": "official",
        "display_name": "抖音企业号（演示）",
        "capabilities": ["search", "work", "comment", "reply", "dm", "publish_image"],
        "daily_quota": {"search": 1000, "publish": 3, "comment": 200, "reply_comment": 200, "dm": 100},
    },
    {
        "account_id": "acct_dy_002",
        "platform": "douyin",
        "channel_mode": "official",
        "display_name": "抖音企业号二（演示）",
        "capabilities": ["search", "work", "comment", "reply", "dm", "publish_image"],
        "daily_quota": {"search": 1000, "publish": 3, "comment": 200, "reply_comment": 200, "dm": 100},
    },
    {
        "account_id": "acct_dy_rpa_001",
        "platform": "douyin",
        "channel_mode": "rpa",
        "display_name": "抖音个人号 RPA（演示）",
        "device_id": "dev_fake_001",
        "capabilities": ["search", "work", "comment", "reply", "publish_image"],
        "daily_quota": {"search": 300, "publish": 2, "comment": 30, "reply_comment": 30},
    },
    {
        "account_id": "acct_xhs_001",
        "platform": "xhs",
        "channel_mode": "official",
        "display_name": "小红书专业号（演示）",
        "capabilities": ["search", "note", "comment", "like", "publish_image"],
        "daily_quota": {"search": 1000, "like": 200, "comment": 200, "publish": 3},
    },
    {
        "account_id": "acct_wx_001",
        "platform": "wechat",
        "channel_mode": "official",
        "display_name": "企业微信（演示）",
        "capabilities": ["conversations", "messages", "score_features", "publish_moments"],
        "daily_quota": {"publish_moments": 1},
    },
    {
        "account_id": "acct_wx_personal_001",
        "platform": "wechat",
        "channel_mode": "rpa",
        "display_name": "个人微信 RPA（演示）",
        "device_id": "dev_fake_002",
        "capabilities": ["conversations", "messages", "score_features", "publish_moments"],
        "daily_quota": {"publish_moments": 2},
    },
)

DEMO_DEVICES: tuple[dict[str, Any], ...] = (
    {
        "device_id": "dev_fake_001",
        "name": "fake-rpa-device-1",
        "kind": "windows_vm",
        "account_id": "acct_dy_rpa_001",
    },
    {
        "device_id": "dev_fake_002",
        "name": "fake-rpa-device-2",
        "kind": "windows_vm",
        "account_id": "acct_wx_personal_001",
    },
)


def now_ms() -> int:
    return int(time.time() * 1000)


def default_db_path() -> Path:
    root = Path(__file__).resolve().parents[3]
    return Path(os.environ.get("CCP_CHANNEL_DB") or (root / "data" / "channel.db"))


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(r[0]) for r in rows}


def _schema_version(conn: sqlite3.Connection) -> int | None:
    try:
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key='channel_schema_version'"
        ).fetchone()
    except sqlite3.Error:
        return None
    if not row:
        return None
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return None


def backup_database(db_path: Path, backup_dir: Path | None = None) -> Path | None:
    """用 SQLite 在线备份 API 备份；空库/不存在返回 None。"""
    db_path = Path(db_path)
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None
    target_dir = Path(backup_dir) if backup_dir else db_path.parent / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    target = target_dir / f"channel-{stamp}-{now_ms() % 1000:03d}.db"
    src = sqlite3.connect(str(db_path), timeout=10)
    dst = sqlite3.connect(str(target), timeout=10)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in CHANNEL_TABLES:
        try:
            out[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        except sqlite3.Error:
            out[table] = -1
    return out


def _seed_demo(conn: sqlite3.Connection) -> None:
    ts = now_ms()
    for account in DEMO_ACCOUNTS:
        conn.execute(
            """
            INSERT OR IGNORE INTO channel_accounts(
              account_id, platform, channel_mode, display_name, bot_id,
              credential_ref, device_id, capabilities, daily_quota, status,
              risk_state, last_ok_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 'ok', NULL, ?, ?)
            """,
            (
                account["account_id"],
                account["platform"],
                account["channel_mode"],
                account["display_name"],
                None,
                "credential_ref:fake",
                account.get("device_id"),
                json.dumps(account["capabilities"], ensure_ascii=False),
                json.dumps(account["daily_quota"], ensure_ascii=False),
                ts,
                ts,
            ),
        )
    for device in DEMO_DEVICES:
        conn.execute(
            """
            INSERT OR IGNORE INTO channel_devices(
              device_id, name, kind, account_id, agent_version, status,
              last_heartbeat, screen_state, proxy_ref, created_at
            ) VALUES (?, ?, ?, ?, 'fake-1.0', 'online', ?, 'unlocked', NULL, ?)
            """,
            (
                device["device_id"],
                device["name"],
                device["kind"],
                device["account_id"],
                ts,
                ts,
            ),
        )
    conn.commit()


def migrate(
    db_path: str | os.PathLike[str] | None = None,
    *,
    backup: bool = True,
    seed_demo: bool = True,
) -> dict[str, Any]:
    """建表 + 写版本号；幂等。返回可序列化报告。"""
    path = Path(db_path) if db_path else default_db_path()
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = backup_database(path) if backup else None

    conn = _connect(path)
    try:
        conn.executescript(SCHEMA_META_SQL)
        conn.executescript(SCHEMA_SQL)
        conn.execute(
            "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('channel_schema_version', ?)",
            (str(CHANNEL_SCHEMA_VERSION),),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('channel_schema_updated_at', ?)",
            (str(now_ms()),),
        )
        conn.commit()
        if seed_demo:
            _seed_demo(conn)
        names = _table_names(conn)
        missing = [t for t in CHANNEL_TABLES if t not in names]
        report = {
            "ok": not missing,
            "db": str(path),
            "backup": str(backup_path) if backup_path else None,
            "schema_version": _schema_version(conn),
            "channel_tables": sum(1 for t in CHANNEL_TABLES if t in names),
            "expected_tables": len(CHANNEL_TABLES),
            "missing_tables": missing,
            "counts": _counts(conn),
            "seeded_accounts": len(DEMO_ACCOUNTS) if seed_demo else 0,
        }
        return report
    finally:
        conn.close()


def ensure_schema(db_path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """服务启动时调用：已是最新结构就只读校验，否则迁移。"""
    path = Path(db_path) if db_path else default_db_path()
    path = path.resolve()
    if not path.exists() or path.stat().st_size == 0:
        return migrate(path, backup=False)
    conn = _connect(path)
    try:
        names = _table_names(conn)
        version = _schema_version(conn)
    finally:
        conn.close()
    if version == CHANNEL_SCHEMA_VERSION and all(t in names for t in CHANNEL_TABLES):
        conn = _connect(path)
        try:
            report = {
                "ok": True,
                "db": str(path),
                "backup": None,
                "schema_version": version,
                "channel_tables": len(CHANNEL_TABLES),
                "expected_tables": len(CHANNEL_TABLES),
                "missing_tables": [],
                "counts": _counts(conn),
                "seeded_accounts": 0,
                "unchanged": True,
            }
        finally:
            conn.close()
        return report
    return migrate(path, backup=True)


def rollback(
    db_path: str | os.PathLike[str] | None = None,
    *,
    to_version: int = 0,
    confirmed: bool = False,
    backup: bool = True,
) -> dict[str, Any]:
    """只删本包 8 张表（先备份）；``schema_meta`` 表保留。"""
    if to_version != 0:
        raise ValueError("P0 only supports --rollback-to 0")
    if not confirmed:
        raise ValueError("rollback requires --yes")
    path = Path(db_path) if db_path else default_db_path()
    path = path.resolve()
    if not path.exists():
        return {"ok": True, "db": str(path), "dropped": [], "backup": None, "note": "db_missing"}
    backup_path = backup_database(path) if backup else None
    conn = _connect(path)
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        dropped: list[str] = []
        for table in reversed(CHANNEL_TABLES):
            if table in _table_names(conn):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
                dropped.append(table)
        try:
            conn.execute("DELETE FROM schema_meta WHERE key='channel_schema_version'")
            conn.execute("DELETE FROM schema_meta WHERE key='channel_schema_updated_at'")
        except sqlite3.Error:
            pass
        conn.commit()
        return {
            "ok": True,
            "db": str(path),
            "dropped": dropped,
            "backup": str(backup_path) if backup_path else None,
            "schema_version": _schema_version(conn),
        }
    finally:
        conn.close()


def _print_human(report: dict[str, Any]) -> None:
    print(f"db={report.get('db')}")
    print(f"backup={report.get('backup')}")
    if "dropped" in report:
        print(f"dropped={','.join(report['dropped']) or '(none)'}")
        print(f"schema_version={report.get('schema_version')}")
        print("rollback=OK")
        return
    print(
        "tables={}/{} channel_schema_version={}".format(
            report.get("channel_tables"),
            report.get("expected_tables"),
            report.get("schema_version"),
        )
    )
    if report.get("missing_tables"):
        print(f"missing={','.join(report['missing_tables'])}")
    counts = report.get("counts") or {}
    print("counts=" + ",".join(f"{k}:{v}" for k, v in counts.items()))
    print("migrate=" + ("OK" if report.get("ok") else "FAILED"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ccp.channel.migrate")
    parser.add_argument("--db", default=None, help="channel.db path")
    parser.add_argument("--rollback-to", type=int, default=None)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--no-backup", action="store_true")
    parser.add_argument("--no-seed", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.rollback_to is not None:
            report = rollback(
                args.db,
                to_version=args.rollback_to,
                confirmed=args.yes,
                backup=not args.no_backup,
            )
        else:
            report = migrate(
                args.db,
                backup=not args.no_backup,
                seed_demo=not args.no_seed,
            )
    except Exception as exc:  # noqa: BLE001 - CLI must return non-zero, not traceback only
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        _print_human(report)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
