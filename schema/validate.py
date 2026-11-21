"""Schema validator for the chatbot control plane.

Runs init.sql + schema.sql against a throwaway SQLite file, then exercises the
core write paths (fleet, memory revision, event, command) and verifies the
invariants the design depends on.

Usage: python schema/validate.py
"""
import glob
import os
import sqlite3
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "_validate.db")


def cleanup():
    for p in glob.glob(DB + "*"):
        os.remove(p)


def main():
    cleanup()
    con = sqlite3.connect(DB, isolation_level=None)
    con.executescript(open(os.path.join(HERE, "init.sql"), encoding="utf-8").read())
    con.executescript(open(os.path.join(HERE, "schema.sql"), encoding="utf-8").read())
    cur = con.cursor()

    tables = sorted(r[0] for r in cur.execute(
        "select name from sqlite_master where type='table' and name not like 'sqlite_%'"))
    assert len(tables) == 20, tables

    assert cur.execute("pragma auto_vacuum").fetchone()[0] == 2, "auto_vacuum not enabled"
    assert cur.execute("pragma journal_mode").fetchone()[0] == "wal"
    assert cur.execute("pragma foreign_keys").fetchone()[0] == 1

    now = int(time.time() * 1000)

    # fleet
    cur.execute(
        "insert into bots (id,name,platform,adapter,transport,endpoint,status,tags,config,created_at,updated_at)"
        " values (?,?,?,?,?,?,?,?,?,?,?)",
        ("b1", "小梦", "langbot", "langbot-mcp", "mcp", "https://x/mcp", "online", '["ops"]', "{}", now, now))

    # memory: two revisions, pointer follows the latest
    cur.execute(
        "insert into memories (id,bot_id,scope_type,scope_key,kind,key,current_revision,created_at,updated_at)"
        " values (?,?,?,?,?,?,?,?,?)",
        ("m1", "b1", "session", "telegram:42", "preference", "tone", 1, now, now))
    cur.execute(
        "insert into memory_revisions (id,memory_id,revision,op,content,base_revision,source,created_at)"
        " values (?,?,?,?,?,?,?,?)",
        ("r1", "m1", 1, "replace", '{"tone":"concise"}', 0, "human", now))
    # CAS: second writer must pass base_revision=1
    cur.execute(
        "insert into memory_revisions (id,memory_id,revision,op,content,base_revision,source,created_at)"
        " values (?,?,?,?,?,?,?,?)",
        ("r2", "m1", 2, "merge", '{"tone":"warm"}', 1, "agent", now))
    cur.execute("update memories set current_revision=2, updated_at=? where id='m1'", (now,))
    latest = cur.execute(
        "select r.revision, r.content from memories m join memory_revisions r"
        " on r.memory_id=m.id and r.revision=m.current_revision where m.id='m1'").fetchone()
    assert latest[0] == 2 and "warm" in latest[1], latest

    # staging a stale write must fail the UNIQUE(memory_id, revision) guard
    try:
        cur.execute(
            "insert into memory_revisions (id,memory_id,revision,op,content,base_revision,source,created_at)"
            " values (?,?,?,?,?,?,?,?)", ("r3", "m1", 2, "merge", "{}", 1, "agent", now))
        raise AssertionError("duplicate revision was accepted")
    except sqlite3.IntegrityError:
        pass

    # events: monotonically increasing cursor
    for i in range(3):
        cur.execute(
            "insert into events (ts,bot_id,platform,kind,session_id,trace_id,level,payload)"
            " values (?,?,?,?,?,?,?,?)",
            (now + i, "b1", "telegram", "message.received", "telegram:42", "t1", "info", "{}"))
    assert cur.execute("select max(id) - min(id) from events").fetchone()[0] == 2
    cursor = cur.execute("select id from events order by id desc limit 1").fetchone()[0]
    assert cur.execute("select count(*) from events where id > ?", (cursor - 1,)).fetchone()[0] == 1

    # command + per-target fan-out
    cur.execute(
        "insert into commands (id,idempotency_key,action,args,target_selector,state,created_at)"
        " values (?,?,?,?,?,?,?)",
        ("c1", "idem-1", "memory.write", '{"key":"tone"}', '{"bots":["b1"]}', "queued", now))
    cur.execute("insert into command_targets (command_id,bot_id) values (?,?)", ("c1", "b1"))
    try:
        cur.execute(
            "insert into commands (id,idempotency_key,action,args,target_selector,state,created_at)"
            " values (?,?,?,?,?,?,?)",
            ("c2", "idem-1", "memory.write", "{}", "{}", "queued", now))
        raise AssertionError("duplicate idempotency_key was accepted")
    except sqlite3.IntegrityError:
        pass

    # FK enforcement
    try:
        cur.execute("insert into command_targets (command_id,bot_id) values ('nope','b1')")
        raise AssertionError("dangling FK was accepted")
    except sqlite3.IntegrityError:
        pass

    con.close()
    cleanup()
    print("schema OK: 20 tables, wal, auto_vacuum=2, fk on, cas/unique/fk guards verified")


if __name__ == "__main__":
    sys.exit(main())
