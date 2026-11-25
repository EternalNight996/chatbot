"""v1.3.0 迁移/回滚脚本的 4 条回归：结构、计数/哈希、幂等、回滚。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from ccp.config import repo_root
from ccp.db import Database

ROOT = repo_root()
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import v130_migration_lib as vlib  # noqa: E402

BOT_ID = "bot_080846a0515c"


def _run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _report(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _downgrade_to_v122_schema(conn: sqlite3.Connection) -> None:
    """v130 迁移脚本的输入必须是 v1.2.2 结构。

    当前启动迁移会先加 v1.5.1 的 bot_id / shift 列；这里在测试夹具里还原成
    历史结构，保证测的是 v130 脚本本身，而不是被新 schema 提前迁移过。
    """
    for index in (
        "uq_personas_bot",
        "idx_bots_shift",
        "idx_bots_shift_active",
        "uq_role_switch_state_bot",
    ):
        conn.execute(f"DROP INDEX IF EXISTS {index}")
    conn.execute("ALTER TABLE role_switch_state RENAME TO role_switch_state_v151")
    conn.execute(
        "CREATE TABLE role_switch_state ("
        " id INTEGER PRIMARY KEY CHECK (id = 1),"
        " last_role_id TEXT, last_switch_ts INTEGER)"
    )
    conn.execute(
        "INSERT INTO role_switch_state (id, last_role_id, last_switch_ts)"
        " SELECT id, last_role_id, last_switch_ts FROM role_switch_state_v151"
        " ORDER BY id LIMIT 1"
    )
    conn.execute("DROP TABLE role_switch_state_v151")
    try:
        conn.execute("ALTER TABLE personas DROP COLUMN bot_id")
    except sqlite3.Error:
        pass


@pytest.fixture()
def v122_db(tmp_path: Path) -> Path:
    db = tmp_path / "ccp.db"
    Database(db, ROOT / "schema").migrate()
    conn = _connect(db)
    try:
        _downgrade_to_v122_schema(conn)
        conn.execute(
            "INSERT INTO bots (id, name, platform, adapter, config, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                BOT_ID,
                "值班小舟",
                "qq",
                "onebot",
                json.dumps({"self_id": "2147314156", "uin": "2147314156", "groups": [984074316]}),
                1795370000000,
                1795370000000,
            ),
        )
        conn.execute(
            "INSERT INTO person_facts (role_id, person_id, fact, fact_key, created_at, updated_at)"
            " VALUES ('xiaofen', '2472674814', '喜欢凌晨聊天', 'chat_time', 1, 2)"
        )
        conn.execute(
            "INSERT INTO person_profiles (role_id, person_id, nickname, first_seen, last_seen, msg_count)"
            " VALUES ('xiaofen', '2472674814', '散修-道人', 1, 2, 3)"
        )
        conn.execute(
            "INSERT INTO group_facts (group_id, fact, fact_key, created_at)"
            " VALUES ('984074316', '群公告每周一更新', 'announce', 1)"
        )
        conn.execute(
            "INSERT INTO deleted_facts (kind, role_id, person_id, group_id, fact, deleted_at)"
            " VALUES ('person', 'xiaofen', '2472674814', '', '旧事实', 3)"
        )
        conn.execute(
            "INSERT INTO interaction_summaries (role_id, session_id, person_id, summary, created_at)"
            " VALUES ('xiaofen', 'qq:group:984074316', '2472674814', '一次夜聊', 4)"
        )
        conn.execute(
            "UPDATE role_switch_state SET last_role_id='xiaofen', last_switch_ts=5 WHERE id=1"
        )
        conn.execute(
            "INSERT INTO chat_settings (session_id, ai_enabled, prompt, updated_at)"
            " VALUES ('qq:group:984074316', 1, 'A-only', 6)"
        )
        conn.execute(
            "INSERT INTO memory_extract_runs (role_id, group_id, person_id, session_id, status,"
            " facts_written, created_at) VALUES ('xiaofen', '984074316', '2472674814',"
            " 'qq:group:984074316', 'ok', 1, 7)"
        )
        conn.commit()
    finally:
        conn.close()
    return db


def test_startup_migrate_preserves_v130_schema_version(tmp_path: Path):
    db_path = tmp_path / "preserve.db"
    Database(db_path, ROOT / "schema").migrate()
    conn = _connect(db_path)
    try:
        conn.execute(
            "UPDATE schema_meta SET value='1.3.0' WHERE key='schema_version'"
        )
        conn.commit()
    finally:
        conn.close()

    Database(db_path, ROOT / "schema").migrate()

    conn = _connect(db_path)
    try:
        value = conn.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert value == "1.3.0"


def _counts(db: Path) -> dict[str, int]:
    conn = _connect(db)
    try:
        return vlib.counts(conn)
    finally:
        conn.close()


def test_migrate_structure_and_counts(v122_db: Path, tmp_path: Path):
    before = _counts(v122_db)
    report_path = tmp_path / "migrate.json"
    proc = _run(
        "migrate_v130_multibot.py",
        "--db", str(v122_db),
        "--bot-id", BOT_ID,
        "--apply",
        "--report", str(report_path),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(report_path)
    assert report["ok"] is True
    assert report["changed"] == 9
    assert report["counts_before"] == report["counts_after"] == before
    assert Path(report["backup"]).exists()
    assert report["backup_integrity"] == "ok"

    conn = _connect(v122_db)
    try:
        for table in vlib.BUSINESS_TABLES:
            info = {row[1]: row for row in conn.execute(f'PRAGMA table_info("{table}")')}
            assert "bot_id" in info and info["bot_id"][3] == 1, table
            assert conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] == before[table]
        assert [r[1] for r in conn.execute("PRAGMA table_info(personas)") if r[5]] == ["bot_id", "role_id"]
        assert [r[1] for r in conn.execute("PRAGMA table_info(chat_settings)") if r[5]] == ["bot_id", "session_id"]
        assert [r[1] for r in conn.execute("PRAGMA table_info(role_switch_state)") if r[5]] == ["bot_id"]
        assert conn.execute("SELECT self_id FROM bots WHERE id=?", (BOT_ID,)).fetchone()[0] == "2147314156"
        assert conn.execute("SELECT count(*) FROM sqlite_master WHERE type='view' AND name='persona_roles'").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM sqlite_master WHERE type='index' AND name='uq_bots_self_id'").fetchone()[0] == 1
        assert vlib.orphans(conn) == 0
        assert vlib.foreign_key_check(conn) == []
        assert vlib.integrity_check(conn) == "ok"
        assert vlib.meta(conn)["schema_version"] == "1.3.0"
        assert vlib.meta(conn)["migration_id"] == report["migration_id"]
    finally:
        conn.close()

    schema = _run("verify_v130.py", "schema", "--db", str(v122_db))
    assert schema.returncode == 0, schema.stdout + schema.stderr


def test_migrate_hashes_and_backup(v122_db: Path, tmp_path: Path):
    report_path = tmp_path / "migrate.json"
    proc = _run(
        "migrate_v130_multibot.py",
        "--db", str(v122_db),
        "--bot-id", BOT_ID,
        "--apply",
        "--report", str(report_path),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(report_path)
    assert report["hash_before"] == report["hash_after"]
    assert report["orphans"] == 0
    assert report["foreign_key_check"] == []
    digest = hashlib.sha256(Path(report["backup"]).read_bytes()).hexdigest()
    assert digest == report["source_sha256"]
    conn = _connect(v122_db)
    try:
        assert vlib.schema_migrated(conn) is True
    finally:
        conn.close()

    conn = _connect(v122_db)
    try:
        for table in vlib.BUSINESS_TABLES:
            rows = conn.execute(f'SELECT count(*) FROM "{table}" WHERE bot_id IS NULL OR bot_id="" OR bot_id<>?', (BOT_ID,)).fetchone()[0]
            assert rows == 0, table
    finally:
        conn.close()


def test_migrate_is_idempotent(v122_db: Path, tmp_path: Path):
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    assert _run("migrate_v130_multibot.py", "--db", str(v122_db), "--bot-id", BOT_ID, "--apply", "--report", str(first)).returncode == 0
    before_backups = sorted((v122_db.parent / "backup").glob("pre-v130-*"))
    assert len(before_backups) == 1

    proc = _run("migrate_v130_multibot.py", "--db", str(v122_db), "--bot-id", BOT_ID, "--apply", "--report", str(second))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(second)
    assert report["ok"] is True
    assert report["changed"] == 0
    assert report["message"] == "already_migrated"
    assert report["migration_id"] == _report(first)["migration_id"]
    assert report["hash_before"] == report["hash_after"]
    assert sorted((v122_db.parent / "backup").glob("pre-v130-*")) == before_backups

    check = _run("migrate_v130_multibot.py", "--db", str(v122_db), "--check")
    assert check.returncode == 0, check.stdout + check.stderr


def test_rollback_restores_and_can_reapply(v122_db: Path, tmp_path: Path):
    before_counts = _counts(v122_db)
    conn = _connect(v122_db)
    try:
        before_hashes = vlib.hashes(conn)
    finally:
        conn.close()
    apply_report = tmp_path / "apply.json"
    assert _run("migrate_v130_multibot.py", "--db", str(v122_db), "--bot-id", BOT_ID, "--apply", "--report", str(apply_report)).returncode == 0
    backup = _report(apply_report)["backup"]
    rollback_report = tmp_path / "rollback.json"
    proc = _run("rollback_v130_multibot.py", "--db", str(v122_db), "--backup", backup, "--apply", "--report", str(rollback_report))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(rollback_report)
    assert report["ok"] is True
    assert report["counts_match"] is True
    assert report["hashes_match"] is True
    assert report["sidecars_removed"]

    conn = _connect(v122_db)
    try:
        assert not any(vlib.bot_id_columns(conn).values())
        assert vlib.counts(conn) == before_counts
        assert vlib.hashes(conn) == before_hashes
        assert vlib.integrity_check(conn) == "ok"
    finally:
        conn.close()

    again = tmp_path / "again.json"
    proc = _run("migrate_v130_multibot.py", "--db", str(v122_db), "--bot-id", BOT_ID, "--apply", "--report", str(again))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(again)
    assert report["ok"] is True and report["changed"] == 9
    assert _counts(v122_db) == before_counts
