from __future__ import annotations

import asyncio
import sqlite3
import sqlite3.dbapi2
from pathlib import Path


class Database:
    """SQLite access.

    One writer connection (owned by :class:`ccp.writer.Writer`), many short-lived
    read-only connections. Reads never block the writer under WAL.
    """

    def __init__(self, path: Path, schema_dir: Path) -> None:
        self.path = Path(path)
        self.schema_dir = Path(schema_dir)

    # ---------------------------------------------------------------- setup
    def migrate(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = not self.path.exists()
        conn = self.connect_write()
        try:
            schema_sql = (self.schema_dir / "schema.sql").read_text(encoding="utf-8")
            if fresh:
                init_sql = (self.schema_dir / "init.sql").read_text(encoding="utf-8")
                conn.executescript(init_sql)
            conn.executescript(schema_sql)
            memory_sql = self.schema_dir / "memory_v11.sql"
            if memory_sql.exists():
                # v1.1.0 只新增表/索引，重复执行幂等；CCP_MEMORY=0 时也先建好空表，
                # 但没有任何读写路径，行为与 v1.0.10 一致。
                conn.executescript(memory_sql.read_text(encoding="utf-8"))
            self._ensure_columns(conn)
            # v1.1.2 起不再执行 v1.1.1 的三班迁移：它会无条件把 xiaomeng 的
            # 班次改回 09:00–18:00，并在每次启动时覆盖四班人设。
            roles_v112 = self.schema_dir / "roles_v112.sql"
            if roles_v112.exists():
                conn.executescript(roles_v112.read_text(encoding="utf-8"))
            # v1.4.0 两班班次校正：roles_v112 每次都会把旧四班值写回，
            # 这里只修正 shift_*，不动 persona/昵称/群名片。
            roles_v140 = self.schema_dir / "roles_v140.sql"
            if roles_v140.exists():
                conn.executescript(roles_v140.read_text(encoding="utf-8"))
            # v1.3.0 迁移后的库会把版本写成 1.3.0；普通的启动迁移不能把它
            # 回写成兼容版本 "2"，否则 verify --check 会误报。
            current = conn.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
            if not current or str(current[0]) != "1.3.0":
                conn.execute(
                    "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('schema_version', '2')"
                )
            conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('memory_schema_version', '1')"
            )
            conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('roles_schema_version', '3')"
            )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _ensure_columns(conn: sqlite3.Connection) -> None:
        """Forward-only migrations for additive columns (schema v1 -> v2)."""
        def columns(table: str) -> set[str]:
            return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}

        additions: dict[str, dict[str, str]] = {
            "bots": {
                "title": "TEXT",
                "work_state": "TEXT NOT NULL DEFAULT 'working'",
                "antirevoke_enabled": "INTEGER NOT NULL DEFAULT 1",
                "avatar_color": "TEXT",
                "duty": "TEXT",
                "duty_since": "INTEGER",
                "mode": "TEXT NOT NULL DEFAULT 'official'",
            },
            "messages": {
                "sender": "TEXT",
                "recalled_at": "INTEGER",
            },
            "commands": {
                "text": "TEXT",
                "intent": "TEXT",
            },
            "personas": {
                "nickname": "TEXT NOT NULL DEFAULT ''",
                "group_card": "TEXT NOT NULL DEFAULT ''",
                "notify": "INTEGER NOT NULL DEFAULT 1",
                "shift_start": "TEXT NOT NULL DEFAULT ''",
                "shift_end": "TEXT NOT NULL DEFAULT ''",
                "shift_label": "TEXT NOT NULL DEFAULT ''",
            },
        }
        for table, columns_to_add in additions.items():
            existing = columns(table)
            for name, ddl in columns_to_add.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")

    def connect_write(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_size_limit=67108864")
        return conn

    def connect_read(self) -> sqlite3.Connection:
        uri = f"file:{self.path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    # ---------------------------------------------------------------- reads
    @staticmethod
    def _rows(conn: sqlite3.Connection, sql: str, params) -> list[dict]:
        cur = conn.execute(sql, params)
        rows = [dict(r) for r in cur.fetchall()]
        cur.close()
        return rows

    async def query(self, sql: str, params=()) -> list[dict]:
        def run() -> list[dict]:
            conn = self.connect_read()
            try:
                return self._rows(conn, sql, params)
            finally:
                conn.close()

        return await asyncio.to_thread(run)

    async def query_one(self, sql: str, params=()) -> dict | None:
        rows = await self.query(sql, params)
        return rows[0] if rows else None