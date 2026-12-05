"""五个页签用到的值班/记忆/人设/模型接口契约。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.config import Settings
from ccp.services.personas_v112 import FINAL_PERSONAS


def _settings(tmp_path: Path) -> Settings:
    return Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "console.db",
        mock=False,
        memory_enabled=True,
        onebot_url="",
        port=18797,
        llm_provider="deepseek",
        llm_base="https://api.deepseek.com",
        llm_model="deepseek-chat",
        provider_keys={"deepseek": "test-key"},
        mcp_allowed_hosts=["testserver"],
    )


def _seed(db_path: Path) -> int:
    connection = sqlite3.connect(db_path, timeout=10)
    try:
        now = 1795363600000
        connection.execute(
            "INSERT INTO events (ts, bot_id, platform, kind, session_id, trace_id, level, payload)"
            " VALUES (?, 'bot_test', 'qq', 'role.switch', NULL, '', 'info', ?)",
            [
                now,
                '{"role_id":"xiaofen","messages_sent":1,"notice_ok":true,'
                '"errors":[],"trigger":"manual","groups":["111"],'
                '"notice_readback":[{"group_id":"111","expected":"公告正文","actual":"公告正文","equal":true}]}',
            ],
        )
        connection.execute(
            "INSERT INTO events (ts, bot_id, platform, kind, session_id, trace_id, level, payload)"
            " VALUES (?, 'bot_test', 'qq', 'message.received', 'qq:group:111', 't1', 'info', ?)",
            [now + 1, '{"text":"在吗","platform_msg_id":"m1"}'],
        )
        cursor = connection.execute(
            "INSERT INTO person_facts"
            " (role_id, person_id, fact, fact_key, tags_json, confidence, created_at, updated_at)"
            " VALUES ('xiaomeng', '30001', '喜欢冰美式', 'drink', '[]', 0.9, ?, ?)",
            [now, now],
        )
        fact_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO memory_extract_runs"
            " (role_id, group_id, person_id, session_id, status, facts_written, error, created_at)"
            " VALUES ('xiaomeng', '111', '30001', 'qq:group:111', 'ok', 1, NULL, ?)",
            [now],
        )
        connection.commit()
        return fact_id
    finally:
        connection.close()


def test_console_contracts_and_persona_verbatim(tmp_path):
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        fact_id = _seed(settings.db_path)

        state = client.get("/api/roles/state").json()
        assert state["role_id"] in {"xiaomeng", "xiaofen"}
        assert len(state["roles"]) == 2
        assert {role["role_id"] for role in state["roles"]} == {"xiaomeng", "xiaofen"}
        assert {
            role["role_id"]: (role["shift_start"], role["shift_end"], role["shift_label"])
            for role in state["roles"]
        } == {
            "xiaomeng": ("12:00", "24:00", "日班"),
            "xiaofen": ("00:00", "12:00", "夜班"),
        }
        assert all(role["duty"] for role in state["roles"])
        assert all(role["persona_chars"] > 0 for role in state["roles"])
        assert state["next_at"] > 0
        assert state["next_name"]
        assert state["recent_switches"][0]["role_id"] == "xiaofen"
        assert state["recent_switches"][0]["messages_sent"] == 1
        assert state["recent_switches"][0]["notice_ok"] is True
        assert state["notice"]["content"] == "公告正文"
        assert state["notice"]["source"] == "event"

        persona_text = FINAL_PERSONAS["xiaomeng"]
        assert persona_text.endswith("\n")
        saved = client.put(
            "/api/personas",
            json={"role_id": "xiaomeng", "name": "小梦", "persona": persona_text},
        )
        assert saved.status_code == 200, saved.text
        saved_item = next(item for item in saved.json()["items"] if item["role_id"] == "xiaomeng")
        assert saved_item["chars"] == len(persona_text)
        assert saved_item["cyber_gf"] is False
        assert saved_item["cyber_ok"] is None
        assert saved_item["builtin_match"] is True

        personas = client.get("/api/personas").json()["items"]
        assert len(personas) == 2
        assert {item["role_id"] for item in personas} == {"xiaomeng", "xiaofen"}
        xiaomeng = next(item for item in personas if item["role_id"] == "xiaomeng")
        assert xiaomeng["persona"] == persona_text  # 末尾换行必须保留
        assert xiaomeng["chars"] == len(persona_text)
        xiaofen = next(item for item in personas if item["role_id"] == "xiaofen")
        assert xiaofen["cyber_gf"] is False
        assert xiaofen["cyber_ok"] is None

        # 人设页与值班页必须使用同一套两班字段（GET /api/personas vs /api/roles/state）。
        state_by_role = {item["role_id"]: item for item in state["roles"]}
        for item in personas:
            role = state_by_role[item["role_id"]]
            assert (
                item["shift_start"],
                item["shift_end"],
                item["shift_label"],
            ) == (
                role["shift_start"],
                role["shift_end"],
                role["shift_label"],
            )
        assert (xiaomeng["shift_start"], xiaomeng["shift_end"], xiaomeng["shift_label"]) == (
            "12:00",
            "24:00",
            "日班",
        )
        assert (xiaofen["shift_start"], xiaofen["shift_end"], xiaofen["shift_label"]) == (
            "00:00",
            "12:00",
            "夜班",
        )

        facts = client.get("/api/memory/facts?role_id=xiaomeng").json()
        assert any(item["id"] == fact_id for item in facts["items"])

        runs = client.get("/api/memory/runs?limit=20").json()
        assert runs["items"][0]["status"] == "ok"
        assert runs["items"][0]["facts_written"] == 1

        deleted = client.delete("/api/memory/facts/%d?kind=person" % fact_id)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] == 1

        events = client.get("/api/observe/events?kind=message&limit=10").json()
        assert any(item["kind"] == "message.received" for item in events["items"])

        metrics = client.get("/api/observe/metrics?window_min=5&bucket_min=1").json()
        assert metrics["window_min"] == 5
        assert len(metrics["points"]) >= 5

        providers = client.get("/api/ai/providers").json()["items"]
        deepseek = next(item for item in providers if item["id"] == "deepseek")
        assert deepseek["active"] is True
        assert deepseek["has_key"] is True
        assert "deepseek-chat" in deepseek["models"]
        assert deepseek["configured_model"] == "deepseek-chat"
