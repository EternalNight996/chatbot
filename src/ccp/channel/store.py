"""``channel.db`` 存储层：任务、步骤、审批、产物、审计哈希链、限流桶。

单进程单写者：一个连接 + 可重入锁。所有写操作在锁内提交。
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import string
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .migrate import CHANNEL_TABLES, ensure_schema

CHANNEL_STATES = (
    "queued",
    "running",
    "waiting_approval",
    "succeeded",
    "failed",
    "rolled_back",
    "cancelled",
)
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "waiting_approval", "cancelled", "queued"}),
    "running": frozenset(
        {"succeeded", "failed", "waiting_approval", "queued", "rolled_back", "cancelled"}
    ),
    "waiting_approval": frozenset({"queued", "failed", "cancelled", "waiting_approval"}),
    "succeeded": frozenset({"rolled_back"}),
    "failed": frozenset(),
    "rolled_back": frozenset(),
    "cancelled": frozenset(),
}

TASK_FIELDS = (
    "task_id",
    "parent_task_id",
    "title",
    "intent",
    "platform",
    "account_id",
    "channel_mode",
    "target_ref",
    "content_artifact_id",
    "content_sha256",
    "args_json",
    "args_hash",
    "steps_json",
    "state",
    "wait_reason",
    "risk",
    "priority",
    "attempts",
    "max_attempts",
    "next_retry_at",
    "scheduled_at",
    "approval_id",
    "idempotency_key",
    "dedupe_key",
    "created_by_type",
    "created_by_id",
    "bot_id",
    "thread_id",
    "room_id",
    "trace_id",
    "error_code",
    "error_message",
    "result_json",
    "created_at",
    "started_at",
    "finished_at",
    "updated_at",
)


class InvalidTransition(RuntimeError):
    def __init__(self, task_id: str, from_state: str, to_state: str) -> None:
        super().__init__(f"invalid_transition: {from_state} -> {to_state} ({task_id})")
        self.task_id = task_id
        self.from_state = from_state
        self.to_state = to_state


def now_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str, length: int = 12) -> str:
    alphabet = string.ascii_lowercase + string.digits
    return prefix + "".join(secrets.choice(alphabet) for _ in range(length))


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_hex(value: str | bytes) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def _loads_json(value: str | None, default: Any) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


class ChannelStore:
    def __init__(
        self,
        db_path: str | Path,
        *,
        audit_jsonl: str | Path | None = None,
        ensure: bool = True,
    ) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if ensure:
            ensure_schema(self.db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=10)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self.audit_jsonl = (
            Path(audit_jsonl)
            if audit_jsonl
            else self.db_path.parent / "channel_audit.jsonl"
        )

    # ------------------------------------------------------------------ basics
    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    # --------------------------------------------------------------- accounts
    def get_account(self, account_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_accounts WHERE account_id=?", (account_id,)
            ).fetchone()
        out = self._row(row)
        if out:
            out["capabilities"] = _loads_json(out.get("capabilities"), [])
            out["daily_quota"] = _loads_json(out.get("daily_quota"), {})
        return out

    def list_accounts(
        self,
        *,
        platform: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], bool]:
        clauses: list[str] = []
        params: list[Any] = []
        if platform:
            clauses.append("platform=?")
            params.append(platform)
        if status:
            clauses.append("status=?")
            params.append(status)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM channel_accounts{where} ORDER BY platform, account_id LIMIT ? OFFSET ?",
                (*params, limit + 1, offset),
            ).fetchall()
        has_more = len(rows) > limit
        out = []
        for row in rows[:limit]:
            item = dict(row)
            item["capabilities"] = _loads_json(item.get("capabilities"), [])
            item["daily_quota"] = _loads_json(item.get("daily_quota"), {})
            out.append(item)
        return out, has_more

    def touch_account_ok(self, account_id: str) -> None:
        with self._write() as conn:
            conn.execute(
                "UPDATE channel_accounts SET last_ok_at=?, updated_at=? WHERE account_id=?",
                (now_ms(), now_ms(), account_id),
            )

    # ------------------------------------------------------------------ tasks
    def create_task(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = {key: data[key] for key in TASK_FIELDS if key in data}
        for key in ("target_ref", "args_json", "steps_json", "result_json"):
            if key in payload and not isinstance(payload[key], str):
                payload[key] = canonical_json(payload[key])
        columns = ", ".join(payload)
        placeholders = ", ".join("?" for _ in payload)
        with self._write() as conn:
            conn.execute(
                f"INSERT INTO channel_tasks ({columns}) VALUES ({placeholders})",
                tuple(payload.values()),
            )
        task = self.get_task(payload["task_id"])
        assert task is not None
        return task

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
        return self._hydrate_task(row)

    def get_task_by_idempotency(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_tasks WHERE idempotency_key=?", (key,)
            ).fetchone()
        return self._hydrate_task(row)

    def find_dedupe(
        self,
        dedupe_key: str,
        *,
        since_ms: int,
        exclude_failed: bool = True,
    ) -> dict[str, Any] | None:
        sql = (
            "SELECT * FROM channel_tasks WHERE dedupe_key=? AND created_at>=?"
            + (" AND state!='failed'" if exclude_failed else "")
            + " ORDER BY created_at DESC LIMIT 1"
        )
        with self._lock:
            row = self._conn.execute(sql, (dedupe_key, since_ms)).fetchone()
        return self._hydrate_task(row)

    def update_task(self, task_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = set(TASK_FIELDS) - {"task_id", "created_at", "idempotency_key"}
        payload = {k: v for k, v in fields.items() if k in allowed}
        if not payload:
            return self.get_task(task_id)
        for key in ("target_ref", "args_json", "steps_json", "result_json"):
            if key in payload and not isinstance(payload[key], str):
                payload[key] = canonical_json(payload[key])
        payload["updated_at"] = payload.get("updated_at", now_ms())
        sets = ", ".join(f"{key}=?" for key in payload)
        with self._write() as conn:
            conn.execute(
                f"UPDATE channel_tasks SET {sets} WHERE task_id=?",
                (*payload.values(), task_id),
            )
        return self.get_task(task_id)

    def list_tasks(
        self,
        *,
        state: str | None = None,
        platform: str | None = None,
        account_id: str | None = None,
        since: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], bool]:
        clauses: list[str] = []
        params: list[Any] = []
        if state:
            clauses.append("state=?")
            params.append(state)
        if platform:
            clauses.append("platform=?")
            params.append(platform)
        if account_id:
            clauses.append("account_id=?")
            params.append(account_id)
        if since is not None:
            clauses.append("created_at>=?")
            params.append(int(since))
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM channel_tasks{where} ORDER BY created_at DESC, task_id DESC LIMIT ? OFFSET ?",
                (*params, limit + 1, offset),
            ).fetchall()
        has_more = len(rows) > limit
        return [t for t in (self._hydrate_task(r) for r in rows[:limit]) if t], has_more

    def count_tasks(self, *, state: str | None = None, since: int | None = None) -> int:
        clauses: list[str] = []
        params: list[Any] = []
        if state:
            clauses.append("state=?")
            params.append(state)
        if since is not None:
            clauses.append("created_at>=?")
            params.append(int(since))
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            row = self._conn.execute(
                f"SELECT COUNT(*) FROM channel_tasks{where}", tuple(params)
            ).fetchone()
        return int(row[0]) if row else 0

    def _hydrate_task(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        task = self._row(row)
        if not task:
            return None
        for key in ("target_ref", "args_json", "steps_json", "result_json"):
            task[key] = _loads_json(task.get(key), {} if key != "steps_json" else [])
        return task

    def transition(
        self,
        task_id: str,
        to_state: str,
        *,
        event: str,
        actor_type: str = "system",
        actor_id: str = "channel-service",
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """带守卫的状态迁移；非法迁移写审计后抛 InvalidTransition。"""
        task = self.get_task(task_id)
        if not task:
            raise KeyError(task_id)
        from_state = str(task["state"])
        allowed = ALLOWED_TRANSITIONS.get(from_state, frozenset())
        if to_state not in allowed:
            self.append_audit(
                actor_type=actor_type,
                actor_id=actor_id,
                action="task.transition",
                task_id=task_id,
                result_code="invalid_transition",
                detail={"from": from_state, "to": to_state, "event": event},
            )
            raise InvalidTransition(task_id, from_state, to_state)
        update: dict[str, Any] = {"state": to_state}
        if fields:
            update.update(fields)
        update.setdefault("updated_at", now_ms())
        self.update_task(task_id, **update)
        self.append_audit(
            actor_type=actor_type,
            actor_id=actor_id,
            action="task.transition",
            task_id=task_id,
            result_code="ok",
            detail={"from": from_state, "to": to_state, "event": event},
        )
        result = self.get_task(task_id)
        assert result is not None
        return result

    # ------------------------------------------------------------------ steps
    def insert_step(self, data: dict[str, Any]) -> None:
        columns = (
            "step_id",
            "task_id",
            "seq",
            "name",
            "adapter",
            "state",
            "request_digest",
            "response_digest",
            "evidence_path",
            "error_code",
            "started_at",
            "finished_at",
        )
        payload = {key: data.get(key) for key in columns}
        payload["state"] = payload.get("state") or "pending"
        with self._write() as conn:
            conn.execute(
                f"INSERT INTO channel_task_steps ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                tuple(payload[key] for key in columns),
            )

    def update_step(self, step_id: str, **fields: Any) -> None:
        allowed = {
            "state",
            "request_digest",
            "response_digest",
            "evidence_path",
            "error_code",
            "started_at",
            "finished_at",
        }
        payload = {k: v for k, v in fields.items() if k in allowed}
        if not payload:
            return
        sets = ", ".join(f"{key}=?" for key in payload)
        with self._write() as conn:
            conn.execute(
                f"UPDATE channel_task_steps SET {sets} WHERE step_id=?",
                (*payload.values(), step_id),
            )

    def list_steps(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM channel_task_steps WHERE task_id=? ORDER BY seq", (task_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def count_steps(self, task_id: str | None = None) -> int:
        with self._lock:
            if task_id:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM channel_task_steps WHERE task_id=?", (task_id,)
                ).fetchone()
            else:
                row = self._conn.execute("SELECT COUNT(*) FROM channel_task_steps").fetchone()
        return int(row[0]) if row else 0

    # -------------------------------------------------------------- approvals
    def insert_approval(self, data: dict[str, Any]) -> dict[str, Any]:
        columns = (
            "approval_id",
            "task_id",
            "decision",
            "approved_by",
            "content_sha256",
            "args_hash",
            "scope_json",
            "token_hash",
            "expires_at",
            "used_at",
            "reason",
            "created_at",
        )
        payload = {key: data.get(key) for key in columns}
        if not isinstance(payload.get("scope_json"), str):
            payload["scope_json"] = canonical_json(payload.get("scope_json") or {})
        with self._write() as conn:
            conn.execute(
                f"INSERT INTO channel_approvals ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                tuple(payload[key] for key in columns),
            )
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_approvals WHERE approval_id=?",
                (payload["approval_id"],),
            ).fetchone()
        return dict(row) if row else {}

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
        out = self._row(row)
        if out:
            out["scope_json"] = _loads_json(out.get("scope_json"), {})
        return out

    def get_approval_by_hash(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_approvals WHERE token_hash=? ORDER BY created_at DESC LIMIT 1",
                (token_hash,),
            ).fetchone()
        out = self._row(row)
        if out:
            out["scope_json"] = _loads_json(out.get("scope_json"), {})
        return out

    def latest_approval_for_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_approvals WHERE task_id=? ORDER BY created_at DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        out = self._row(row)
        if out:
            out["scope_json"] = _loads_json(out.get("scope_json"), {})
        return out

    def mark_approval_used(self, approval_id: str, used_at: int | None = None) -> None:
        with self._write() as conn:
            conn.execute(
                "UPDATE channel_approvals SET used_at=? WHERE approval_id=? AND used_at IS NULL",
                (used_at or now_ms(), approval_id),
            )

    # -------------------------------------------------------------- artifacts
    def insert_artifact(self, data: dict[str, Any]) -> dict[str, Any]:
        columns = (
            "artifact_id",
            "task_id",
            "type",
            "name",
            "rel_path",
            "sha256",
            "bytes",
            "mime",
            "expires_at",
            "created_at",
        )
        payload = {key: data.get(key) for key in columns}
        with self._write() as conn:
            conn.execute(
                f"INSERT INTO channel_artifacts ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                tuple(payload[key] for key in columns),
            )
        return self.get_artifact(payload["artifact_id"]) or {}

    def get_artifact(self, artifact_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_artifacts WHERE artifact_id=?", (artifact_id,)
            ).fetchone()
        return self._row(row)

    def list_artifacts(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM channel_artifacts WHERE task_id=? ORDER BY created_at", (task_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def link_artifact_task(self, artifact_id: str, task_id: str) -> None:
        with self._write() as conn:
            conn.execute(
                "UPDATE channel_artifacts SET task_id=? WHERE artifact_id=?", (task_id, artifact_id)
            )

    # ------------------------------------------------------------------ audit
    def _last_audit_hash(self, conn: sqlite3.Connection) -> str | None:
        row = conn.execute("SELECT hash FROM channel_audit ORDER BY id DESC LIMIT 1").fetchone()
        return str(row[0]) if row else None

    def _append_audit_locked(
        self,
        conn: sqlite3.Connection,
        *,
        actor_type: str,
        actor_id: str,
        action: str,
        task_id: str | None,
        tool: str | None,
        args_digest: str | None,
        result_code: str,
        detail: dict[str, Any] | None,
    ) -> dict[str, Any]:
        prev_hash = self._last_audit_hash(conn)
        ts = now_ms()
        entry = {
            "ts": ts,
            "actor_type": actor_type,
            "actor_id": actor_id,
            "action": action,
            "task_id": task_id,
            "tool": tool,
            "args_digest": args_digest,
            "result_code": result_code,
            "detail": detail or {},
            "prev_hash": prev_hash,
        }
        digest = "sha256:" + sha256_hex((prev_hash or "") + canonical_json(entry))
        conn.execute(
            """
            INSERT INTO channel_audit(
              ts, actor_type, actor_id, action, task_id, tool, args_digest,
              result_code, detail_json, prev_hash, hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ts,
                actor_type,
                actor_id,
                action,
                task_id,
                tool,
                args_digest,
                result_code,
                canonical_json(detail or {}),
                prev_hash,
                digest,
            ),
        )
        row = conn.execute("SELECT * FROM channel_audit ORDER BY id DESC LIMIT 1").fetchone()
        record = dict(row) if row else {"hash": digest}
        try:
            self.audit_jsonl.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_jsonl.open("a", encoding="utf-8") as fh:
                fh.write(canonical_json(record) + "\n")
        except OSError:
            pass
        return record

    def append_audit(
        self,
        *,
        actor_type: str,
        actor_id: str,
        action: str,
        task_id: str | None = None,
        tool: str | None = None,
        args_digest: str | None = None,
        result_code: str = "ok",
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._write() as conn:
            return self._append_audit_locked(
                conn,
                actor_type=actor_type,
                actor_id=actor_id,
                action=action,
                task_id=task_id,
                tool=tool,
                args_digest=args_digest,
                result_code=result_code,
                detail=detail,
            )

    def list_audit(self, task_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            if task_id:
                rows = self._conn.execute(
                    "SELECT * FROM channel_audit WHERE task_id=? ORDER BY id DESC LIMIT ?",
                    (task_id, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM channel_audit ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["detail"] = _loads_json(item.get("detail_json"), {})
            out.append(item)
        return out

    def verify_audit(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM channel_audit ORDER BY id").fetchall()
        prev: str | None = None
        for row in rows:
            record = dict(row)
            if (record.get("prev_hash") or None) != prev:
                return {"ok": False, "id": record["id"], "reason": "prev_hash"}
            entry = {
                "ts": record["ts"],
                "actor_type": record["actor_type"],
                "actor_id": record["actor_id"],
                "action": record["action"],
                "task_id": record["task_id"],
                "tool": record["tool"],
                "args_digest": record["args_digest"],
                "result_code": record["result_code"],
                "detail": _loads_json(record["detail_json"], {}),
                "prev_hash": record["prev_hash"],
            }
            expected = "sha256:" + sha256_hex((record.get("prev_hash") or "") + canonical_json(entry))
            if record["hash"] != expected:
                return {"ok": False, "id": record["id"], "reason": "hash"}
            prev = record["hash"]
        return {"ok": True, "entries": len(rows)}

    # -------------------------------------------------------------- rate/slot
    def get_bucket(self, bucket_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM channel_rate_buckets WHERE bucket_key=?", (bucket_key,)
            ).fetchone()
        return self._row(row)

    def set_bucket(self, bucket_key: str, tokens: float, updated_at: int | None = None) -> None:
        with self._write() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO channel_rate_buckets(bucket_key, tokens, updated_at) VALUES (?, ?, ?)",
                (bucket_key, float(tokens), updated_at or now_ms()),
            )

    def consume_bucket(self, bucket_key: str, limit: float) -> bool:
        """原子扣减一次配额；余额不足返回 False，余额不会扣成负数。

        初始化与扣减在同一事务内：``UPDATE ... WHERE tokens>=1`` 是条件写，
        并发调用只会有一个成功。单进程内 ``_write`` 锁保证原子；多进程时
        SQLite 的写事务串行化，仍不会双花。
        """
        with self._write() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO channel_rate_buckets(bucket_key, tokens, updated_at) "
                "VALUES (?, ?, ?)",
                (bucket_key, float(limit), now_ms()),
            )
            cursor = conn.execute(
                "UPDATE channel_rate_buckets SET tokens=tokens-1, updated_at=? "
                "WHERE bucket_key=? AND tokens>=1",
                (now_ms(), bucket_key),
            )
            return cursor.rowcount == 1

    def health_snapshot(self) -> dict[str, Any]:
        now = now_ms()
        with self._lock:
            queue_depth = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM channel_tasks WHERE state='queued'"
                ).fetchone()[0]
            )
            failed_24h = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM channel_tasks WHERE state='failed' AND finished_at>=?",
                    (now - 86_400_000,),
                ).fetchone()[0]
            )
            last_ok = self._conn.execute(
                "SELECT MAX(last_ok_at) FROM channel_accounts"
            ).fetchone()[0]
        return {
            "queue_depth": queue_depth,
            "failed_24h": failed_24h,
            "last_ok_at": int(last_ok) if last_ok else None,
        }

    def table_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        with self._lock:
            for table in CHANNEL_TABLES:
                out[table] = int(
                    self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                )
        return out


def task_view(
    task: dict[str, Any],
    *,
    steps: list[dict[str, Any]] | None = None,
    artifacts: list[dict[str, Any]] | None = None,
    approval: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把 DB 行转成 ``$defs/Task`` 形状（不泄露 args/token）。"""
    error = None
    if task.get("error_code"):
        error = {"code": task["error_code"], "message": task.get("error_message") or ""}
    approval_view = None
    if approval or task.get("state") == "waiting_approval":
        approval_view = {
            "required": task.get("state") == "waiting_approval",
            "approval_id": task.get("approval_id"),
            "content_sha256": task.get("content_sha256"),
            "expires_at": (approval or {}).get("expires_at"),
            "decision": (approval or {}).get("decision"),
        }
    step_views = []
    for step in steps or []:
        step_views.append(
            {
                "seq": step["seq"],
                "name": step["name"],
                "adapter": step["adapter"],
                "state": step["state"],
                "started_at": step.get("started_at"),
                "finished_at": step.get("finished_at"),
                "error_code": step.get("error_code"),
            }
        )
    artifact_views = []
    for artifact in artifacts or []:
        artifact_views.append(
            {
                "artifact_id": artifact["artifact_id"],
                "type": artifact["type"],
                "name": artifact["name"],
                "sha256": artifact["sha256"],
                "bytes": artifact["bytes"],
                "preview_url": f"/api/channel/artifacts/{artifact['artifact_id']}",
                "expires_at": artifact.get("expires_at"),
            }
        )
    return {
        "task_id": task["task_id"],
        "parent_task_id": task.get("parent_task_id"),
        "title": task["title"],
        "intent": task["intent"],
        "platform": task["platform"],
        "account_id": task["account_id"],
        "channel_mode": task["channel_mode"],
        "state": task["state"],
        "wait_reason": task.get("wait_reason"),
        "risk": task["risk"],
        "priority": task["priority"],
        "steps": step_views,
        "approval": approval_view,
        "artifacts": artifact_views,
        "error": error,
        "result": task.get("result_json") or {},
        "created_at": task["created_at"],
        "started_at": task.get("started_at"),
        "finished_at": task.get("finished_at"),
    }
