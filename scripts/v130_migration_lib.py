"""v1.3.0 多 bot 迁移的共享常量与只读工具。

只被 scripts/migrate_v130_multibot.py、rollback_v130_multibot.py、
verify_v130.py 引用；不参与运行时导入。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

SCHEMA_BEFORE = "1.2.2"
SCHEMA_AFTER = "1.3.0"
MIGRATION_ID_KEY = "migration_id"
SOURCE_SHA_KEY = "source_sha256"
MIGRATED_AT_KEY = "migrated_at"

BUSINESS_TABLES = [
    "personas",
    "person_facts",
    "person_profiles",
    "group_facts",
    "deleted_facts",
    "interaction_summaries",
    "role_switch_state",
    "chat_settings",
    "memory_extract_runs",
]
ALL_TABLES = BUSINESS_TABLES + ["bots"]

# 迁移前的原始列（顺序固定；canonical hash 与 INSERT ... SELECT 都用它）
ORIGINAL_COLUMNS: dict[str, list[str]] = {
    "personas": [
        "role_id", "name", "persona", "updated_at", "nickname", "group_card",
        "notify", "shift_start", "shift_end", "shift_label",
    ],
    "person_facts": [
        "id", "role_id", "person_id", "fact", "fact_key", "tags_json", "confidence",
        "source_msg_id", "created_at", "updated_at", "last_hit_at", "hit_count",
    ],
    "person_profiles": [
        "role_id", "person_id", "nickname", "aliases", "first_seen", "last_seen",
        "msg_count", "relationship_stage", "summary",
    ],
    "group_facts": [
        "id", "group_id", "fact", "fact_key", "tags_json", "confidence",
        "created_at", "last_hit_at",
    ],
    "deleted_facts": [
        "id", "kind", "role_id", "person_id", "group_id", "fact", "deleted_at",
    ],
    "interaction_summaries": [
        "id", "role_id", "session_id", "person_id", "summary", "created_at",
    ],
    "role_switch_state": ["id", "last_role_id", "last_switch_ts"],
    "chat_settings": ["session_id", "ai_enabled", "prompt", "updated_at"],
    "memory_extract_runs": [
        "id", "role_id", "group_id", "person_id", "session_id", "status",
        "facts_written", "error", "created_at",
    ],
}

ORIGINAL_PK: dict[str, list[str]] = {
    "personas": ["role_id"],
    "person_facts": ["id"],
    "person_profiles": ["role_id", "person_id"],
    "group_facts": ["id"],
    "deleted_facts": ["id"],
    "interaction_summaries": ["id"],
    "role_switch_state": ["id"],
    "chat_settings": ["session_id"],
    "memory_extract_runs": ["id"],
}

# 迁移后用于回读原数据的排序键（role_switch_state 的 id 已删除）
READBACK_PK: dict[str, list[str]] = dict(ORIGINAL_PK)
READBACK_PK["role_switch_state"] = ["bot_id"]

# 迁移后必须存在的索引（名称沿用旧库，查询路径不变）
INDEXES: dict[str, list[str]] = {
    "person_facts": [
        "CREATE UNIQUE INDEX uq_person_facts_key ON person_facts(bot_id, role_id, person_id, fact_key)",
        "CREATE INDEX idx_person_facts_person ON person_facts(bot_id, role_id, person_id, updated_at)",
        "CREATE INDEX idx_person_facts_hit ON person_facts(bot_id, role_id, person_id, last_hit_at)",
    ],
    "person_profiles": [
        "CREATE INDEX idx_person_profiles_seen ON person_profiles(bot_id, role_id, last_seen)",
    ],
    "group_facts": [
        "CREATE UNIQUE INDEX uq_group_facts_key ON group_facts(bot_id, group_id, fact_key)",
        "CREATE INDEX idx_group_facts_group ON group_facts(bot_id, group_id, created_at)",
    ],
    "deleted_facts": [
        "CREATE INDEX idx_deleted_facts_person ON deleted_facts(bot_id, role_id, person_id, deleted_at)",
        "CREATE INDEX idx_deleted_facts_group ON deleted_facts(bot_id, group_id, deleted_at)",
    ],
    "interaction_summaries": [
        "CREATE INDEX idx_interaction_summaries_session ON interaction_summaries(bot_id, session_id, created_at)",
        "CREATE INDEX idx_interaction_summaries_person ON interaction_summaries(bot_id, role_id, person_id, created_at)",
    ],
    "memory_extract_runs": [
        "CREATE INDEX idx_memory_runs_time ON memory_extract_runs(bot_id, created_at)",
        "CREATE INDEX idx_memory_runs_group_time ON memory_extract_runs(bot_id, group_id, created_at)",
    ],
}

BOTS_SELF_ID_INDEX = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_bots_self_id ON bots(self_id) "
    "WHERE self_id IS NOT NULL AND self_id <> ''"
)

# 目标表结构。列顺序与 ORIGINAL_COLUMNS 保持一致，bot_id 放在最前。
DDL: dict[str, str] = {
    "personas": """
        CREATE TABLE personas_v130 (
          bot_id      TEXT NOT NULL,
          role_id     TEXT NOT NULL,
          name        TEXT NOT NULL,
          persona     TEXT NOT NULL,
          updated_at  INTEGER NOT NULL,
          nickname    TEXT NOT NULL DEFAULT '',
          group_card  TEXT NOT NULL DEFAULT '',
          notify      INTEGER NOT NULL DEFAULT 1,
          shift_start TEXT NOT NULL DEFAULT '',
          shift_end   TEXT NOT NULL DEFAULT '',
          shift_label TEXT NOT NULL DEFAULT '',
          PRIMARY KEY (bot_id, role_id)
        )""",
    "person_facts": """
        CREATE TABLE person_facts_v130 (
          id            INTEGER PRIMARY KEY AUTOINCREMENT,
          bot_id        TEXT NOT NULL,
          role_id       TEXT NOT NULL,
          person_id     TEXT NOT NULL,
          fact          TEXT NOT NULL,
          fact_key      TEXT NOT NULL DEFAULT '',
          tags_json     TEXT NOT NULL DEFAULT '[]',
          confidence    REAL NOT NULL DEFAULT 0.5,
          source_msg_id TEXT,
          created_at    INTEGER NOT NULL,
          updated_at    INTEGER NOT NULL,
          last_hit_at   INTEGER,
          hit_count     INTEGER NOT NULL DEFAULT 0
        )""",
    "person_profiles": """
        CREATE TABLE person_profiles_v130 (
          bot_id             TEXT NOT NULL,
          role_id            TEXT NOT NULL,
          person_id          TEXT NOT NULL,
          nickname           TEXT NOT NULL DEFAULT '',
          aliases            TEXT NOT NULL DEFAULT '[]',
          first_seen         INTEGER NOT NULL,
          last_seen          INTEGER NOT NULL,
          msg_count          INTEGER NOT NULL DEFAULT 0,
          relationship_stage INTEGER NOT NULL DEFAULT 0,
          summary            TEXT NOT NULL DEFAULT '',
          PRIMARY KEY (bot_id, role_id, person_id)
        )""",
    "group_facts": """
        CREATE TABLE group_facts_v130 (
          id          INTEGER PRIMARY KEY AUTOINCREMENT,
          bot_id      TEXT NOT NULL,
          group_id    TEXT NOT NULL,
          fact        TEXT NOT NULL,
          fact_key    TEXT NOT NULL DEFAULT '',
          tags_json   TEXT NOT NULL DEFAULT '[]',
          confidence  REAL NOT NULL DEFAULT 0.5,
          created_at  INTEGER NOT NULL,
          last_hit_at INTEGER
        )""",
    "deleted_facts": """
        CREATE TABLE deleted_facts_v130 (
          id         INTEGER PRIMARY KEY AUTOINCREMENT,
          bot_id     TEXT NOT NULL,
          kind       TEXT NOT NULL DEFAULT 'person',
          role_id    TEXT NOT NULL DEFAULT '',
          person_id  TEXT NOT NULL DEFAULT '',
          group_id   TEXT NOT NULL DEFAULT '',
          fact       TEXT NOT NULL,
          deleted_at INTEGER NOT NULL
        )""",
    "interaction_summaries": """
        CREATE TABLE interaction_summaries_v130 (
          id         INTEGER PRIMARY KEY AUTOINCREMENT,
          bot_id     TEXT NOT NULL,
          role_id    TEXT NOT NULL,
          session_id TEXT NOT NULL,
          person_id  TEXT NOT NULL,
          summary    TEXT NOT NULL,
          created_at INTEGER NOT NULL
        )""",
    "role_switch_state": """
        CREATE TABLE role_switch_state_v130 (
          bot_id         TEXT PRIMARY KEY NOT NULL,
          last_role_id   TEXT,
          last_switch_ts INTEGER
        )""",
    "chat_settings": """
        CREATE TABLE chat_settings_v130 (
          bot_id     TEXT NOT NULL,
          session_id TEXT NOT NULL,
          ai_enabled INTEGER NOT NULL DEFAULT 1,
          prompt     TEXT NOT NULL DEFAULT '',
          updated_at INTEGER NOT NULL,
          PRIMARY KEY (bot_id, session_id)
        )""",
    "memory_extract_runs": """
        CREATE TABLE memory_extract_runs_v130 (
          id            INTEGER PRIMARY KEY AUTOINCREMENT,
          bot_id        TEXT NOT NULL,
          role_id       TEXT NOT NULL,
          group_id      TEXT NOT NULL DEFAULT '',
          person_id     TEXT NOT NULL DEFAULT '',
          session_id    TEXT NOT NULL DEFAULT '',
          status        TEXT NOT NULL DEFAULT 'running',
          facts_written INTEGER NOT NULL DEFAULT 0,
          error         TEXT,
          created_at    INTEGER NOT NULL
        )""",
}


def connect(path: Path | str, *, readonly: bool = False, timeout: int = 15) -> sqlite3.Connection:
    path = str(path)
    if readonly:
        uri = "file:" + Path(path).as_posix() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=timeout)
    else:
        conn = sqlite3.connect(path, timeout=timeout)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(r[1]) for r in conn.execute(f'PRAGMA table_info("{table}")')]


def count_rows(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0])


def counts(conn: sqlite3.Connection, tables: list[str] | None = None) -> dict[str, int]:
    return {name: count_rows(conn, name) for name in (tables or ALL_TABLES)}


def _jsonable(value):
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    return value


def canonical_hash(
    conn: sqlite3.Connection,
    table: str,
    column_names: list[str] | None = None,
    order_by: list[str] | None = None,
) -> str:
    """行按稳定主键排序 → JSON（ensure_ascii=False, sort_keys=True）→ SHA-256。"""
    names = column_names or columns(conn, table)
    order = order_by or ORIGINAL_PK.get(table) or [names[0]]
    select = ", ".join(f'"{c}"' for c in names)
    order_sql = ", ".join(f'"{c}"' for c in order)
    rows = [
        {key: _jsonable(row[key]) for key in row.keys()}
        for row in conn.execute(f'SELECT {select} FROM "{table}" ORDER BY {order_sql}')
    ]
    payload = json.dumps(rows, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def hashes(
    conn: sqlite3.Connection,
    tables: list[str] | None = None,
    *,
    after: bool = False,
) -> dict[str, str]:
    result: dict[str, str] = {}
    for table in tables or BUSINESS_TABLES:
        names = ORIGINAL_COLUMNS[table]
        if table == "role_switch_state":
            names = ["last_role_id", "last_switch_ts"]
        order = READBACK_PK[table] if after else ORIGINAL_PK[table]
        result[table] = canonical_hash(conn, table, names, order)
    return result


def bot_id_columns(conn: sqlite3.Connection) -> dict[str, bool]:
    return {table: "bot_id" in columns(conn, table) for table in BUSINESS_TABLES}


def schema_migrated(conn: sqlite3.Connection) -> bool:
    return all(bot_id_columns(conn).values())


def schema_partial(conn: sqlite3.Connection) -> bool:
    state = bot_id_columns(conn)
    return any(state.values()) and not all(state.values())


def meta(conn: sqlite3.Connection) -> dict[str, str]:
    if not table_exists(conn, "schema_meta"):
        return {}
    return {str(r[0]): str(r[1]) for r in conn.execute("SELECT key, value FROM schema_meta")}


def normalize_self_id(value) -> str:
    return str(value or "").strip()


def bot_self_ids(conn: sqlite3.Connection) -> dict[str, str]:
    """从 config.self_id / config.uin 提取，trim 后返回 bot_id -> self_id。"""
    result: dict[str, str] = {}
    has_self_col = "self_id" in columns(conn, "bots")
    for row in conn.execute("SELECT id, config" + (", self_id" if has_self_col else "") + " FROM bots"):
        data = row["config"]
        try:
            config = json.loads(data or "{}")
        except (TypeError, ValueError):
            config = {}
        value = normalize_self_id((config or {}).get("self_id"))
        if not value:
            value = normalize_self_id((config or {}).get("uin"))
        if not value and has_self_col:
            value = normalize_self_id(row["self_id"])
        result[str(row["id"])] = value
    return result


def duplicate_self_ids(conn: sqlite3.Connection) -> list[dict[str, str]]:
    seen: dict[str, list[str]] = {}
    for bot_id, self_id in bot_self_ids(conn).items():
        if self_id:
            seen.setdefault(self_id, []).append(bot_id)
    return [
        {"self_id": self_id, "bots": ids}
        for self_id, ids in seen.items()
        if len(ids) > 1
    ]


def integrity_check(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA integrity_check").fetchone()
    return str(row[0]) if row else "unknown"


def foreign_key_check(conn: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in conn.execute("PRAGMA foreign_key_check")]


def orphans(conn: sqlite3.Connection) -> int:
    total = 0
    for table in BUSINESS_TABLES:
        if "bot_id" in columns(conn, table):
            total += int(
                conn.execute(
                    f'SELECT count(*) FROM "{table}" WHERE bot_id IS NULL OR bot_id = \'\''
                ).fetchone()[0]
            )
    return total


def dependent_views(conn: sqlite3.Connection, tables: list[str] | None = None) -> list[tuple[str, str]]:
    """返回引用了待重建表的视图（SQLite 会因视图引用而拒绝 DROP TABLE）。"""
    names = tables or BUSINESS_TABLES
    found: list[tuple[str, str]] = []
    for row in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='view' AND sql IS NOT NULL"):
        sql = str(row[1])
        lowered = sql.lower()
        if any(re.search(r"\b" + re.escape(name.lower()) + r"\b", lowered) for name in names):
            found.append((str(row[0]), sql))
    return found


def write_report(path: Path | str | None, report: dict) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
