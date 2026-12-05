from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import sqlite3.dbapi2
from pathlib import Path

logger = logging.getLogger(__name__)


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
            # v1.6.0 R1：群授权表与推荐台账。只新增表/索引，可重复执行。
            r1_sql = self.schema_dir / "r1_groups.sql"
            if r1_sql.exists():
                conn.executescript(r1_sql.read_text(encoding="utf-8"))
            v160_sql = self.schema_dir / "v160.sql"
            if v160_sql.exists():
                conn.executescript(v160_sql.read_text(encoding="utf-8"))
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
            # 2026-12-05：旧「赛博女友」内置人设迁移为真实拟人技术身份；
            # 只改带旧标记的行，不覆盖用户手改的人设。
            persona_human = self.schema_dir / "persona_human_v113.sql"
            if persona_human.exists():
                conn.executescript(persona_human.read_text(encoding="utf-8"))
            native_faces = self.schema_dir / "native_faces_v1.sql"
            if native_faces.exists():
                conn.executescript(native_faces.read_text(encoding="utf-8"))
            native_media = self.schema_dir / "native_media_v1.sql"
            if native_media.exists():
                conn.executescript(native_media.read_text(encoding="utf-8"))
            sticker_feedback = self.schema_dir / "sticker_feedback_v1.sql"
            if sticker_feedback.exists():
                conn.executescript(sticker_feedback.read_text(encoding="utf-8"))
                # 旧表补会话/用户归属，模仿时只取本会话最近一张。
                existing = {row[1] for row in conn.execute("PRAGMA table_info(native_media)")}
                for name, ddl in (
                    ("session_id", "TEXT NOT NULL DEFAULT ''"),
                    ("user_id", "TEXT NOT NULL DEFAULT ''"),
                ):
                    if name not in existing:
                        conn.execute(f"ALTER TABLE native_media ADD COLUMN {name} {ddl}")
            # v1.5.1 班次模型 v2：索引在 SQL，数据回填在 Python。
            shift_v2 = self.schema_dir / "shift_v2.sql"
            if shift_v2.exists():
                conn.executescript(shift_v2.read_text(encoding="utf-8"))
            self._migrate_shift_v2(conn)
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
            conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('shift_schema_version', '2')"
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
                "shift_id": "TEXT NOT NULL DEFAULT ''",
                "shift_start": "TEXT NOT NULL DEFAULT ''",
                "shift_end": "TEXT NOT NULL DEFAULT ''",
                "shift_label": "TEXT NOT NULL DEFAULT ''",
                "shift_active": "INTEGER NOT NULL DEFAULT 0",
                "shift_explicit": "INTEGER",
                "persona": "TEXT NOT NULL DEFAULT ''",
                "persona_profile": "TEXT NOT NULL DEFAULT '{}'",
                "persona_revision": "INTEGER NOT NULL DEFAULT 0",
            },
            "messages": {
                "sender": "TEXT",
                "recalled_at": "INTEGER",
            },
            "commands": {
                "text": "TEXT",
                "intent": "TEXT",
            },
            "person_profiles": {
                "profile_json": "TEXT NOT NULL DEFAULT '{}'",
                "last_enriched_at": "INTEGER",
                "source": "TEXT NOT NULL DEFAULT 'message'",
                "expires_at": "INTEGER",
            },
            "personas": {
                "nickname": "TEXT NOT NULL DEFAULT ''",
                "group_card": "TEXT NOT NULL DEFAULT ''",
                "notify": "INTEGER NOT NULL DEFAULT 1",
                "shift_start": "TEXT NOT NULL DEFAULT ''",
                "shift_end": "TEXT NOT NULL DEFAULT ''",
                "shift_label": "TEXT NOT NULL DEFAULT ''",
                "bot_id": "TEXT NOT NULL DEFAULT ''",
            },
        }
        for table, columns_to_add in additions.items():
            existing = columns(table)
            for name, ddl in columns_to_add.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")

    @staticmethod
    def _table_sql(conn: sqlite3.Connection, table: str) -> str:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", [table]
        ).fetchone()
        return str((row or [""])[0] or "")

    @staticmethod
    def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}

    @classmethod
    def _migrate_shift_v2(cls, conn: sqlite3.Connection) -> None:
        """把 v1.4.0 的全局班次状态迁到 per-bot，并回填 bots/personas/state。

        幂等：每次启动只补齐缺失列、缺失行，不覆盖人工修改的人设正文。
        """
        from .services.shift_v2 import DEFAULT_SHIFTS, ShiftError, normalize_shift

        table = "role_switch_state"
        columns = cls._table_columns(conn, table)
        table_sql = cls._table_sql(conn, table)
        primary_key = {
            row[1]: int(row[5] or 0)
            for row in conn.execute(f"PRAGMA table_info({table})")
        }
        # 旧表是 id=1 单行（含 CHECK）；v1.3.0 迁移后的表只有 bot_id。
        # v1.5.1 中间版本曾用 id 作主键，也在这里重建为 bot_id 主键。
        needs_rebuild = (
            ("bot_id" not in columns)
            or ("check(id=1)" in table_sql.replace(" ", "").lower())
            or (primary_key.get("bot_id") != 1)
        )
        if needs_rebuild:
            old_rows: list[dict] = []
            if columns:
                wanted = [
                    name
                    for name in (
                        "id",
                        "bot_id",
                        "last_role_id",
                        "last_shift_id",
                        "last_switch_ts",
                    )
                    if name in columns
                ]
                if wanted:
                    old_rows = [
                        dict(row)
                        for row in conn.execute(
                            "SELECT %s FROM role_switch_state" % ", ".join(wanted)
                        )
                    ]
            conn.execute("DROP TABLE IF EXISTS role_switch_state_v1_legacy")
            if columns:
                conn.execute(
                    "ALTER TABLE role_switch_state RENAME TO role_switch_state_v1_legacy"
                )
            conn.execute(
                """
                CREATE TABLE role_switch_state (
                  bot_id         TEXT PRIMARY KEY,
                  id             INTEGER UNIQUE,
                  last_role_id   TEXT,
                  last_shift_id  TEXT,
                  last_switch_ts INTEGER
                )
                """
            )
            for item in old_rows:
                conn.execute(
                    "INSERT INTO role_switch_state"
                    " (bot_id, id, last_role_id, last_shift_id, last_switch_ts)"
                    " VALUES (?, ?, ?, ?, ?)",
                    [
                        item.get("bot_id"),
                        int(item["id"]) if item.get("id") is not None else None,
                        item.get("last_role_id"),
                        item.get("last_shift_id"),
                        item.get("last_switch_ts"),
                    ],
                )
            columns = cls._table_columns(conn, table)
        if "last_shift_id" not in columns:
            conn.execute("ALTER TABLE role_switch_state ADD COLUMN last_shift_id TEXT")
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_role_switch_state_bot"
                " ON role_switch_state(bot_id)"
            )
        except sqlite3.Error:
            logger.warning("role_switch_state bot_id unique index skipped", exc_info=True)

        # v1.3.0 迁移脚本需要一个全局 id=1 行做回读；空表时补上。
        columns = cls._table_columns(conn, table)
        if "id" in columns:
            count = conn.execute("SELECT COUNT(*) FROM role_switch_state").fetchone()[0]
            if not int(count or 0):
                conn.execute(
                    "INSERT INTO role_switch_state"
                    " (id, bot_id, last_role_id, last_shift_id, last_switch_ts)"
                    " VALUES (1, NULL, NULL, NULL, NULL)"
                )

        bot_columns = cls._table_columns(conn, "bots")
        rows = conn.execute(
            "SELECT * FROM bots ORDER BY created_at ASC, name ASC"
        ).fetchall()
        for row in rows:
            item = dict(row)
            config = item.get("config") or "{}"
            try:
                config_data = json.loads(config) if isinstance(config, str) else dict(config)
            except (TypeError, ValueError):
                config_data = {}
            if not isinstance(config_data, dict):
                config_data = {}
            try:
                shift = normalize_shift(
                    shift_id=item.get("shift_id") or "",
                    shift_start=item.get("shift_start") or "",
                    shift_end=item.get("shift_end") or "",
                    shift_label=item.get("shift_label") or "",
                    role_id=config_data.get("role_id") or "",
                )
            except ShiftError:
                shift = normalize_shift(
                    shift_id="day",
                    shift_start=DEFAULT_SHIFTS["day"]["shift_start"],
                    shift_end=DEFAULT_SHIFTS["day"]["shift_end"],
                    shift_label=DEFAULT_SHIFTS["day"]["shift_label"],
                )
            conn.execute(
                "UPDATE bots SET shift_id = ?, shift_start = ?, shift_end = ?,"
                " shift_label = ? WHERE id = ?",
                [
                    shift["shift_id"],
                    shift["shift_start"],
                    shift["shift_end"],
                    shift["shift_label"],
                    item["id"],
                ],
            )
            if "shift_active" not in bot_columns:
                conn.execute(
                    "ALTER TABLE bots ADD COLUMN shift_active INTEGER NOT NULL DEFAULT 0"
                )
                bot_columns.add("shift_active")

            # 每个 bot 一行班次状态；已有行只补 last_shift_id，不覆盖 last_switch_ts。
            state = conn.execute(
                "SELECT id FROM role_switch_state WHERE bot_id = ?", [item["id"]]
            ).fetchone()
            if state is None:
                conn.execute(
                    "INSERT INTO role_switch_state"
                    " (bot_id, last_role_id, last_shift_id, last_switch_ts)"
                    " VALUES (?, ?, ?, NULL)",
                    [item["id"], shift.get("role_id") or "", shift["shift_id"]],
                )
            else:
                conn.execute(
                    "UPDATE role_switch_state SET last_shift_id = ?,"
                    " last_role_id = COALESCE(last_role_id, ?) WHERE bot_id = ?",
                    [shift["shift_id"], shift.get("role_id") or "", item["id"]],
                )

            cls._ensure_bot_persona(conn, item, shift)
            cls._copy_role_memory(
                conn,
                item["id"],
                str(config_data.get("role_id") or shift.get("role_id") or ""),
            )

    @classmethod
    def _copy_role_memory(
        cls, conn: sqlite3.Connection, bot_id: str, source_role: str
    ) -> None:
        """把历史 role 维度的记忆复制到 bot 维度，避免迁移后旧记忆读不到。

        只用 INSERT OR IGNORE / NOT EXISTS，重复启动不会膨胀。
        """
        source_role = str(source_role or "").strip()
        synthetic = "bot:" + bot_id
        if not source_role or source_role == synthetic:
            return
        try:
            conn.execute(
                "INSERT OR IGNORE INTO person_profiles"
                " (role_id, person_id, nickname, aliases, first_seen, last_seen,"
                "  msg_count, relationship_stage, summary)"
                " SELECT ?, person_id, nickname, aliases, first_seen, last_seen,"
                "  msg_count, relationship_stage, summary"
                " FROM person_profiles WHERE role_id = ?",
                [synthetic, source_role],
            )
            conn.execute(
                "INSERT OR IGNORE INTO person_facts"
                " (role_id, person_id, fact, fact_key, tags_json, confidence,"
                "  source_msg_id, created_at, updated_at, last_hit_at, hit_count)"
                " SELECT ?, person_id, fact, fact_key, tags_json, confidence,"
                "  source_msg_id, created_at, updated_at, last_hit_at, hit_count"
                " FROM person_facts WHERE role_id = ?",
                [synthetic, source_role],
            )
            conn.execute(
                "INSERT INTO deleted_facts"
                " (kind, role_id, person_id, group_id, fact, deleted_at)"
                " SELECT kind, ?, person_id, group_id, fact, deleted_at"
                " FROM deleted_facts src WHERE src.role_id = ?"
                " AND NOT EXISTS (SELECT 1 FROM deleted_facts d"
                "  WHERE d.role_id = ? AND d.kind = src.kind"
                "   AND d.person_id = src.person_id AND d.group_id = src.group_id"
                "   AND d.fact = src.fact AND d.deleted_at = src.deleted_at)",
                [synthetic, source_role, synthetic],
            )
            conn.execute(
                "INSERT INTO interaction_summaries"
                " (role_id, session_id, person_id, summary, created_at)"
                " SELECT ?, session_id, person_id, summary, created_at"
                " FROM interaction_summaries src WHERE src.role_id = ?"
                " AND NOT EXISTS (SELECT 1 FROM interaction_summaries s"
                "  WHERE s.role_id = ? AND s.session_id = src.session_id"
                "   AND s.person_id = src.person_id AND s.summary = src.summary"
                "   AND s.created_at = src.created_at)",
                [synthetic, source_role, synthetic],
            )
        except sqlite3.Error:
            logger.warning("role memory copy skipped bot=%s", bot_id, exc_info=True)

    @classmethod
    def _ensure_bot_persona(
        cls, conn: sqlite3.Connection, bot: dict, shift: dict
    ) -> None:
        """给每个 bot 建一条 active persona；已有则不动（保护人工修改）。"""
        bot_id = str(bot.get("id") or "")
        if not bot_id:
            return
        existing = conn.execute(
            "SELECT role_id FROM personas WHERE bot_id = ? LIMIT 1", [bot_id]
        ).fetchone()
        if existing is not None:
            return
        role_id = str(shift.get("role_id") or "")
        name = str(bot.get("name") or "").strip() or role_id or bot_id
        text = str(bot.get("description") or "").strip()
        if not text and role_id:
            template = conn.execute(
                "SELECT name, persona FROM personas WHERE role_id = ?", [role_id]
            ).fetchone()
            if template is not None:
                text = str(template["persona"] or "")
                name = str(template["name"] or name)
        if not text:
            try:
                from .services.personas_v112 import FINAL_PERSONAS

                text = str(FINAL_PERSONAS.get(role_id) or "")
            except Exception:
                text = ""
        if not text:
            # 没有正文也建一条，保证一个 bot 只允许一条 active persona 的约束可见。
            text = "你是%s。" % name
        synthetic_role = "bot:" + bot_id
        try:
            conn.execute(
                "INSERT OR IGNORE INTO personas"
                " (role_id, bot_id, name, persona, updated_at)"
                " VALUES (?, ?, ?, ?, 0)",
                [synthetic_role, bot_id, name, text],
            )
        except sqlite3.Error:
            logger.warning("bot persona seed skipped bot=%s", bot_id, exc_info=True)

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