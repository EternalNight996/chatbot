"""未提交的 _copy_role_memory：旧 role 记忆复制到 bot:<id>，可读且幂等。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from ccp.db import Database

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


def test_role_memory_copy_is_readable_and_idempotent(tmp_path):
    db_path = tmp_path / "memory-copy.db"
    Database(db_path, SCHEMA).migrate()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            "INSERT INTO bots"
            " (id,name,platform,adapter,transport,status,config,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            [
                "bot_legacy",
                "旧机器人",
                "qq",
                "onebot",
                "onebot",
                "online",
                json.dumps({"self_id": "10001", "role_id": "xiaomeng"}),
                1,
                1,
            ],
        )
        conn.execute(
            "INSERT INTO person_profiles"
            " (role_id,person_id,nickname,aliases,first_seen,last_seen,msg_count,"
            "  relationship_stage,summary)"
            " VALUES ('xiaomeng','p1','旧昵称','[]',1,2,3,1,'旧档案')"
        )
        conn.execute(
            "INSERT INTO person_facts"
            " (role_id,person_id,fact,fact_key,tags_json,confidence,source_msg_id,"
            "  created_at,updated_at,last_hit_at,hit_count)"
            " VALUES ('xiaomeng','p1','喜欢冰美式','drink','[]',0.9,'m1',1,2,3,4)"
        )
        conn.execute(
            "INSERT INTO deleted_facts"
            " (kind,role_id,person_id,group_id,fact,deleted_at)"
            " VALUES ('person','xiaomeng','p1','','旧删除',5)"
        )
        conn.execute(
            "INSERT INTO interaction_summaries"
            " (role_id,session_id,person_id,summary,created_at)"
            " VALUES ('xiaomeng','qq:group:1','p1','旧摘要',6)"
        )
        conn.commit()
    finally:
        conn.close()

    Database(db_path, SCHEMA).migrate()
    Database(db_path, SCHEMA).migrate()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        synthetic = "bot:bot_legacy"
        profile = conn.execute(
            "SELECT nickname, summary FROM person_profiles WHERE role_id=? AND person_id='p1'",
            (synthetic,),
        ).fetchone()
        fact = conn.execute(
            "SELECT fact, hit_count FROM person_facts WHERE role_id=? AND fact_key='drink'",
            (synthetic,),
        ).fetchone()
        deleted = conn.execute(
            "SELECT fact FROM deleted_facts WHERE role_id=? AND person_id='p1'",
            (synthetic,),
        ).fetchone()
        summary = conn.execute(
            "SELECT summary FROM interaction_summaries WHERE role_id=? AND session_id='qq:group:1'",
            (synthetic,),
        ).fetchone()
        counts = {
            table: conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE role_id=?", (synthetic,)
            ).fetchone()[0]
            for table in (
                "person_profiles",
                "person_facts",
                "deleted_facts",
                "interaction_summaries",
            )
        }
    finally:
        conn.close()

    assert profile["nickname"] == "旧昵称"
    assert profile["summary"] == "旧档案"
    assert fact["fact"] == "喜欢冰美式"
    assert fact["hit_count"] == 4
    assert deleted["fact"] == "旧删除"
    assert summary["summary"] == "旧摘要"
    assert counts == {
        "person_profiles": 1,
        "person_facts": 1,
        "deleted_facts": 1,
        "interaction_summaries": 1,
    }
