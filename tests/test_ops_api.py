"""运维页接口：summary/backups/deployments/立即备份。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.config import Settings

ROOT = Path(__file__).resolve().parents[1]


def _settings(tmp_path: Path) -> Settings:
    return Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "ops.db",
        mock=False,
        onebot_url="",
        port=18798,
        ops_backup_dir=tmp_path / "backups",
        ops_run_dir=tmp_path / "run",
        ops_backup_script=ROOT / "scripts" / "backup_daily.py",
        ops_backup_log=tmp_path / "backup.log",
        mcp_allowed_hosts=["testserver"],
    )


def test_ops_summary_backups_deployments_and_backup(tmp_path):
    settings = _settings(tmp_path)
    backup_dir = tmp_path / "backups"
    run_dir = tmp_path / "run"
    backup_dir.mkdir(parents=True)
    run_dir.mkdir(parents=True)
    (backup_dir / "ccp-20260101-000000.db").write_bytes(b"old backup placeholder")
    (run_dir / "promote-v9.9.9-report.json").write_text(
        json.dumps(
            {
                "tag": "prod-stable-v9.9.9",
                "version": "9.9.9",
                "commit": "abc1234",
                "finished_at": "2026-01-01T00:00:00",
                "promote_ok": True,
                "verify_ok": True,
                "notes": "unit test deployment",
                "errors": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    app = create_app(settings)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        summary = client.get("/api/ops/summary")
        assert summary.status_code == 200
        body = summary.json()
        assert body["version"]
        assert body["db"]["exists"] is True
        assert body["backups"]["count"] == 1
        assert body["deployments"]["count"] == 1
        assert body["ports"][0]["port"] == 18798
        assert body["gateway"]["ready"] is False
        assert body["gateway"]["error"] == "not_configured"

        backups = client.get("/api/ops/backups").json()
        assert backups["count"] == 1
        assert backups["items"][0]["name"] == "ccp-20260101-000000.db"
        assert backups["items"][0]["source"] == "prod"

        deployments = client.get("/api/ops/deployments").json()
        assert deployments["count"] == 1
        assert deployments["items"][0]["tag"] == "prod-stable-v9.9.9"
        assert deployments["items"][0]["promote_ok"] is True

        refused = client.post("/api/ops/backup", json={})
        assert refused.status_code == 400
        assert refused.json()["detail"] == "confirm_required"

        created = client.post("/api/ops/backup", json={"confirm": True})
        assert created.status_code == 200, created.text
        result = created.json()
        assert result["ok"] is True
        assert result["name"].startswith("staging-ccp-")
        assert result["quick_check"] == "ok"
        assert result["messages"] >= 0
        assert Path(result["file"]).exists()

        after = client.get("/api/ops/backups").json()
        assert after["count"] == 2
        assert any(item["source"] == "staging" for item in after["items"])

    with TestClient(create_app(settings), client=("10.1.2.3", 50001)) as remote:
        assert remote.get("/api/ops/summary").status_code == 403
        assert remote.get("/api/ops/backups").status_code == 403
        assert remote.post("/api/ops/backup", json={"confirm": True}).status_code == 403
