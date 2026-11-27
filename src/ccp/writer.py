from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Callable

from .db import Database

logger = logging.getLogger(__name__)

EVENT_INSERT = (
    "INSERT INTO events (ts, bot_id, platform, kind, session_id, trace_id, level, payload)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)


@dataclass
class Job:
    kind: str
    future: asyncio.Future
    sql: str | None = None
    params: Any = ()
    events: list[dict] | None = None
    on_commit: Callable[[Any], None] | None = field(default=None)


class Writer:
    """Single writer.

    Every mutation goes through one queue and one connection. Jobs are grouped
    per commit so a burst of events costs one WAL append instead of hundreds.
    """

    def __init__(self, db: Database, *, coalesce_ms: int = 20, max_batch: int = 500) -> None:
        self._db = db
        self._q: asyncio.Queue[Job | None] = asyncio.Queue(maxsize=20000)
        self._coalesce_ms = coalesce_ms
        self._max_batch = max_batch
        self._task: asyncio.Task | None = None
        self._conn: sqlite3.Connection | None = None

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._conn = await asyncio.to_thread(self._db.connect_write)
        self._task = asyncio.create_task(self._run(), name="ccp-writer")

    async def stop(self) -> None:
        if self._task is None:
            return
        await self._q.put(None)
        try:
            await asyncio.wait_for(self._task, timeout=10)
        except asyncio.TimeoutError:  # pragma: no cover - defensive
            self._task.cancel()
        self._task = None

    # ---------------------------------------------------------------- submit
    async def sql(self, sql: str, params: Any = ()) -> int:
        job = Job(kind="sql", sql=sql, params=params, future=self._new_future())
        await self._q.put(job)
        return await job.future

    async def execute(self, sql: str, params: Any = ()) -> int:
        """Run one statement and return ``rowcount`` (for INSERT OR IGNORE)."""
        job = Job(kind="execute", sql=sql, params=params, future=self._new_future())
        await self._q.put(job)
        return await job.future

    async def events(self, events: list[dict], on_commit: Callable[[list[dict]], None] | None = None) -> list[dict]:
        job = Job(kind="events", events=events, future=self._new_future(), on_commit=on_commit)
        await self._q.put(job)
        return await job.future

    @staticmethod
    def _new_future() -> asyncio.Future:
        return asyncio.get_running_loop().create_future()

    # ------------------------------------------------------------------ loop
    async def _run(self) -> None:
        assert self._conn is not None
        while True:
            job = await self._q.get()
            if job is None:
                break
            batch = [job]
            if job.kind == "events" and not self._q.empty():
                await asyncio.sleep(self._coalesce_ms / 1000)
            while len(batch) < self._max_batch:
                try:
                    nxt = self._q.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if nxt is None:
                    self._q.put_nowait(None)
                    break
                batch.append(nxt)

            try:
                results = await asyncio.to_thread(self._apply, self._conn, batch)
            except Exception as exc:  # keep the writer alive
                logger.exception("write batch failed (%d jobs)", len(batch))
                for item in batch:
                    if not item.future.done():
                        item.future.set_exception(exc)
                continue

            for item, result in zip(batch, results):
                if item.on_commit is not None:
                    try:
                        item.on_commit(result)
                    except Exception:  # pragma: no cover - defensive
                        logger.exception("on_commit callback failed")
                if not item.future.done():
                    item.future.set_result(result)

    def _apply(self, conn: sqlite3.Connection, batch: list[Job]) -> list[Any]:
        out: list[Any] = []
        cur = conn.cursor()
        try:
            cur.execute("BEGIN IMMEDIATE")
            for item in batch:
                if item.kind == "sql":
                    cur.execute(item.sql or "", item.params or ())
                    out.append(cur.lastrowid)
                elif item.kind == "execute":
                    cur.execute(item.sql or "", item.params or ())
                    out.append(cur.rowcount)
                elif item.kind == "events":
                    rows: list[dict] = []
                    for ev in item.events or []:
                        payload = ev.get("payload") or {}
                        cur.execute(
                            EVENT_INSERT,
                            (
                                ev["ts"],
                                ev.get("bot_id"),
                                ev.get("platform"),
                                ev["kind"],
                                ev.get("session_id"),
                                ev.get("trace_id"),
                                ev.get("level", "info"),
                                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                            ),
                        )
                        stored = dict(ev)
                        stored["id"] = cur.lastrowid
                        stored["payload"] = payload
                        rows.append(stored)
                    out.append(rows)
                else:  # pragma: no cover - defensive
                    raise ValueError(f"unknown job kind: {item.kind}")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            cur.close()
        return out
