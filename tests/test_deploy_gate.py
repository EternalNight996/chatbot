from __future__ import annotations

from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.config import Settings
from ccp.services.deploy_state import diff, restore_plan, snapshot


def make_settings(tmp_path) -> Settings:
    return Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "deploy-gate.db",
        mock=False,
        onebot_url="",
        mcp_allowed_hosts=["testserver"],
    )


def create_working_bot(client: TestClient) -> dict:
    response = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": "部署闸门测试",
            "title": "deploy gate",
            "transport": "onebot",
            "work_state": "working",
            "config": {"groups": [111, 222]},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_restart_keeps_working_state_and_same_groups(tmp_path, monkeypatch):
    """重启前 working + 非空白名单，重启后必须原样保留（R1 起存 group_channels）。"""
    monkeypatch.setattr("ccp.api.routes._require_loopback", lambda request: None)
    settings = make_settings(tmp_path)

    app_first = create_app(settings)
    with TestClient(app_first) as client:
        created = create_working_bot(client)
        assert created["work_state"] == "working"
        groups = client.get("/api/groups", params={"bot_id": created["id"]}).json()["items"]
        assert sorted(int(item["group_id"]) for item in groups) == [111, 222]

    # 模拟进程重启：同一 data_dir / db，全新 app 实例。
    app_second = create_app(settings)
    with TestClient(app_second) as client:
        items = client.get("/api/fleet/bots").json()["items"]
        assert len(items) == 1
        bot = items[0]
        assert bot["id"] == created["id"]
        assert bot["work_state"] == "working"
        groups = client.get("/api/groups", params={"bot_id": bot["id"]}).json()["items"]
        assert sorted(int(item["group_id"]) for item in groups) == [111, 222]


def test_snapshot_diff_and_restore_plan():
    before = snapshot(
        [{"id": "bot_1", "name": "值班", "work_state": "working", "config": {"groups": [222, 111]}}]
    )
    after = snapshot(
        [{"id": "bot_1", "name": "值班", "work_state": "paused", "config": {"groups": []}}]
    )

    changes = diff(before, after)
    assert {item["field"] for item in changes} == {"work_state", "groups"}

    plan = restore_plan(before, changes)
    assert plan == [{"id": "bot_1", "work_state": "working", "groups": [111, 222]}]
    assert diff(before, before) == []
