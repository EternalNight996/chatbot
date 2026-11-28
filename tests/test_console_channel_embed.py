"""P0.5：调度台并回主控制面（8788 单端口，不依赖 8790）。"""
from __future__ import annotations

import os
import sqlite3
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.channel.tokens import load_env_file
from ccp.config import Settings

ROOT = Path(__file__).resolve().parents[1]
TOKEN_ENV = ROOT / "config" / "channel.env"


def _settings(tmp_path: Path) -> Settings:
    return Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "ccp.db",
        mock=True,
        mcp_allowed_hosts=["testserver"],
        port=18797,
    )


def _tokens() -> dict[str, str]:
    load_env_file(TOKEN_ENV)
    values = {
        "publisher": os.environ.get("CCP_CHANNEL_PUBLISHER_TOKEN") or "",
        "approver": os.environ.get("CCP_CHANNEL_APPROVER_TOKEN") or "",
    }
    if not all(values.values()):
        pytest.skip(f"{TOKEN_ENV} 缺 publisher/approver token")
    return values


def _tables(db_path: Path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


def test_main_app_serves_dispatch_page_and_assets(tmp_path):
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        page = client.get("/channel/dispatch")
        assert page.status_code == 200, page.text
        assert "调度台" in page.text
        assert "./dispatch.css" in page.text
        assert "./dispatch.js" in page.text

        assert client.get("/channel/dispatch.css").status_code == 200
        js = client.get("/channel/dispatch.js")
        assert js.status_code == 200
        assert "/channel/api/channel/tasks" in js.text

        listing = client.get("/channel/api/channel/tasks", params={"limit": 5})
        assert listing.status_code == 200
        assert listing.json()["read_only"] is True

    assert (settings.data_dir / "channel.db").exists()
    assert (settings.db_path).exists()
    assert "channel_tasks" in _tables(settings.data_dir / "channel.db")
    assert "channel_tasks" not in _tables(settings.db_path)


def test_console_has_dispatch_entry_and_v150_title(tmp_path):
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "/channel/dispatch" in page.text
        assert "调度台" in page.text
        assert "v1.7.27 UI" in page.text
        assert "v1.4.0 UI" not in page.text


def test_dispatch_approval_works_through_main_app_and_audits(tmp_path):
    tokens = _tokens()
    settings = _settings(tmp_path)
    app = create_app(settings)
    task_id = ""
    with TestClient(app) as client:
        created = client.post(
            "/channel/api/channel/tasks",
            headers={"Authorization": f"Bearer {tokens['publisher']}"},
            json={
                "platform": "douyin",
                "account_id": "acct_dy_001",
                "intent": "publish",
                "title": "P0.5 主控制面审批",
                "steps": [
                    {
                        "name": "douyin.publish",
                        "adapter": "douyin",
                        "requires_approval": True,
                    }
                ],
                "idempotency_key": "embed-" + uuid.uuid4().hex,
            },
        )
        assert created.status_code == 201, created.text
        body = created.json()
        task_id = body["task_id"]
        assert body["state"] == "waiting_approval"
        sha = body["approval"]["content_sha256"]

        approved = client.post(
            f"/channel/api/channel/tasks/{task_id}/approve",
            headers={"Authorization": f"Bearer {tokens['approver']}"},
            json={
                "decision": "approve",
                "content_sha256": sha,
                "confirm_word": sha[:6],
                "reason": "P0.5 embed pytest",
            },
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["state"] == "queued"

    conn = sqlite3.connect(str(settings.data_dir / "channel.db"))
    try:
        actions = [
            row[0]
            for row in conn.execute(
                "SELECT action FROM channel_audit WHERE task_id=? ORDER BY id", (task_id,)
            )
        ]
    finally:
        conn.close()
    assert "task.approve" in actions, actions
    assert "task.transition" in actions, actions
    assert "http.write" in actions, actions
