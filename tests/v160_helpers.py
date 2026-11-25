"""v1.6.0 验收用例共用的小工具（不含 test_ 函数，不参与收集）。"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.config import Settings

SCHEMA = Path(__file__).resolve().parents[1] / "schema"
ACTOR = {"X-CCP-Actor": "alice"}


@contextmanager
def v160_client(tmp_path, monkeypatch):
    monkeypatch.setattr("ccp.api.routes._require_loopback", lambda request: None)
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "v160.db",
        mock=False,
        onebot_url="",
        ai_enabled=False,
        memory_enabled=False,
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, app


def make_bot(client: TestClient, name: str = "值班机器人") -> dict:
    response = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": name,
            "transport": "onebot",
            "mode": "dream",
            "persona": "",
            "config": {"driver_auto": False},
        },
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def create_auth(
    client: TestClient,
    group_id: str,
    bot_id: str,
    *,
    owner: str = "owner-1",
    features: list[str] | None = None,
    expires_at: int = 0,
    hourly_cap: int | None = None,
    daily_cap: int | None = None,
) -> dict:
    body = {
        "group_id": group_id,
        "bot_id": bot_id,
        "owner_id": owner,
        "allowed_features": features or ["reply"],
        "expires_at": expires_at,
    }
    if hourly_cap is not None:
        body["hourly_cap"] = hourly_cap
    if daily_cap is not None:
        body["daily_cap"] = daily_cap
    response = client.post("/api/groups", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def set_rules(client: TestClient, group_id: str, bot_id: str) -> dict:
    response = client.put(
        f"/api/groups/{group_id}/{bot_id}/rules",
        headers=ACTOR,
        json={"rules_text": "群规：只回答与群主题有关的问题。"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def approve(client: TestClient, group_id: str, bot_id: str, *, actor: str = "alice") -> dict:
    set_rules(client, group_id, bot_id)
    response = client.post(
        f"/api/groups/{group_id}/{bot_id}/approve",
        headers={"X-CCP-Actor": actor},
        json={"reason": "资料齐全"},
    )
    assert response.status_code == 200, response.text
    return response.json()
