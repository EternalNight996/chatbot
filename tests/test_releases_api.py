"""发版/回滚与测试闭环接口，subprocess 全部 mock，不真发版。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccp.api.app import create_app
from ccp.config import Settings
from ccp.services import releases

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture()
def prod_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "app"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "version.txt").write_text("1.0.0", encoding="utf-8")
    _git(repo, "add", "version.txt")
    _git(repo, "commit", "-q", "-m", "v1.0.0")
    _git(repo, "tag", "-a", "prod-stable-v1.0.0", "-m", "v1.0.0")
    (repo / "version.txt").write_text("1.1.0", encoding="utf-8")
    _git(repo, "add", "version.txt")
    _git(repo, "commit", "-q", "-m", "v1.1.0")
    _git(repo, "tag", "-a", "prod-stable-v1.1.0", "-m", "v1.1.0")
    # 轻量 tag 不应出现在列表里
    _git(repo, "tag", "prod-stable-v1.0.5")
    return repo


def _settings(tmp_path: Path, prod_repo: Path, *, port: int = 18796) -> Settings:
    tmp_path.mkdir(parents=True, exist_ok=True)
    script = tmp_path / "release.ps1"
    script.write_text("# fake release executor\n", encoding="utf-8")
    return Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "release.db",
        mock=False,
        onebot_url="",
        port=port,
        ops_run_dir=tmp_path / "run",
        release_app_dir=prod_repo,
        release_script=script,
        release_spawn_mode="popen",
        mcp_allowed_hosts=["testserver"],
    )


class FakeProcess:
    pid = 424242

    def __init__(self, command, **kwargs):
        self.command = command
        self.kwargs = kwargs

    def wait(self, timeout=None):
        return 0


def test_releases_snapshot_and_launch(monkeypatch, tmp_path, prod_repo):
    settings = _settings(tmp_path, prod_repo)
    app = create_app(settings)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        snap = client.get("/api/ops/releases")
        assert snap.status_code == 200, snap.text
        body = snap.json()
        assert body["current"]["tag"] == "prod-stable-v1.1.0"
        assert body["current"]["version"] == "1.1.0"
        tags = [item["tag"] for item in body["tags"]]
        assert set(tags) == {"prod-stable-v1.1.0", "prod-stable-v1.0.0"}
        assert body["production"] is False
        assert body["active"] is False

        bad = client.post(
            "/api/ops/releases",
            json={"tag": "prod-stable-v1.0.0", "confirm": "RELEASE wrong", "dry_run": True},
        )
        assert bad.status_code == 400
        assert bad.json()["detail"] == "confirm_mismatch"

        light = client.post(
            "/api/ops/releases",
            json={"tag": "prod-stable-v1.0.5", "confirm": "RELEASE prod-stable-v1.0.5", "dry_run": True},
        )
        assert light.status_code == 400
        assert light.json()["detail"] == "annotated_tag_not_found"

        calls: list[FakeProcess] = []

        def fake_popen(command, **kwargs):
            process = FakeProcess(command, **kwargs)
            calls.append(process)
            return process

        monkeypatch.setattr(releases, "_popen", fake_popen)
        started = client.post(
            "/api/ops/releases",
            json={"tag": "prod-stable-v1.0.0", "confirm": "RELEASE prod-stable-v1.0.0", "dry_run": True},
        )
        assert started.status_code == 202, started.text
        payload = started.json()
        assert payload["ok"] is True
        assert payload["tag"] == "prod-stable-v1.0.0"
        assert payload["dry_run"] is True
        assert Path(payload["log"]).exists()
        assert calls and "-DryRun" in calls[0].command
        assert "-ForceWindow" not in calls[0].command

        run_dir = tmp_path / "run"
        run_dir.mkdir(exist_ok=True)
        now = "2026-11-23T03:00:00"
        (run_dir / "release-status.json").write_text(
            json.dumps({"id": "busy", "state": "promoting", "tag": "prod-stable-v1.1.0", "updated_at": now}),
            encoding="utf-8",
        )
        (run_dir / "release.lock").write_text(
            json.dumps({"id": "busy", "pid": os.getpid(), "started_at": now}), encoding="utf-8"
        )
        busy = client.post(
            "/api/ops/releases",
            json={"tag": "prod-stable-v1.0.0", "confirm": "RELEASE prod-stable-v1.0.0", "dry_run": True},
        )
        assert busy.status_code == 409
        assert busy.json()["detail"] == "release_in_progress"
        (run_dir / "release-status.json").unlink()
        (run_dir / "release.lock").unlink()

        rollback = client.post(
            "/api/ops/releases/rollback",
            json={"tag": "prod-stable-v1.0.0", "confirm": "ROLLBACK prod-stable-v1.0.0"},
        )
        assert rollback.status_code == 202, rollback.text
        assert calls[-1].command[-1] == "-ForceWindow"
        assert "-DryRun" not in calls[-1].command

        same = client.post(
            "/api/ops/releases/rollback",
            json={"tag": "prod-stable-v1.1.0", "confirm": "ROLLBACK prod-stable-v1.1.0"},
        )
        assert same.status_code == 400
        assert same.json()["detail"] == "tag_is_current"


def test_status_and_log_endpoints(tmp_path, prod_repo):
    settings = _settings(tmp_path, prod_repo)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    log = run_dir / "release-demo.log"
    log.write_text("line1\nline2\nline3\n", encoding="utf-8")
    (run_dir / "release-status.json").write_text(
        json.dumps({"id": "demo", "tag": "prod-stable-v1.1.0", "state": "done", "log": str(log)}),
        encoding="utf-8",
    )
    app = create_app(settings)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        status = client.get("/api/ops/releases/status").json()
        assert status["id"] == "demo"
        tail = client.get("/api/ops/releases/log?lines=2").json()
        assert tail["lines"] == ["line2", "line3"]


def test_tests_snapshot_run_and_production_readonly(monkeypatch, tmp_path, prod_repo):
    repo = tmp_path / "staging"
    evidence = repo / "docs" / "evidence" / "v1.2.0-ui"
    evidence.mkdir(parents=True)
    (evidence / "pytest.txt").write_text("224 passed in 35.94s\n", encoding="utf-8")
    (evidence / "smoke-isolated.txt").write_text("SMOKE 14/14 passed\n", encoding="utf-8")
    monkeypatch.setattr(releases, "repo_root", lambda: repo)

    settings = _settings(tmp_path, prod_repo)
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "test-status.json").write_text(
        json.dumps({"state": "passed", "passed": 224, "failed": 0, "log": "", "tail": []}),
        encoding="utf-8",
    )
    app = create_app(settings)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        data = client.get("/api/ops/tests").json()
        assert data["read_only"] is False
        kinds = {item["kind"]: item for item in data["items"]}
        assert kinds["pytest"]["passed"] == 224
        assert kinds["smoke"]["passed"] == 14
        assert data["current"]["state"] == "passed"

        real_start_test = releases.start_test_run
        monkeypatch.setattr(
            releases,
            "start_test_run",
            lambda _settings: {"id": "test-demo", "kind": "pytest", "state": "running", "log": "x", "pid": 1},
        )
        started = client.post("/api/ops/tests/run", json={"kind": "pytest"})
        assert started.status_code == 202, started.text
        assert started.json()["id"] == "test-demo"

        bad_kind = client.post("/api/ops/tests/run", json={"kind": "smoke"})
        assert bad_kind.status_code == 400
        # 恢复真实入口，生产实例必须由服务层拒绝。
        monkeypatch.setattr(releases, "start_test_run", real_start_test)

    prod_settings = _settings(tmp_path / "prod", prod_repo, port=8787)
    app = create_app(prod_settings)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get("/api/ops/tests").json()["read_only"] is True
        refused = client.post("/api/ops/tests/run", json={"kind": "pytest"})
        assert refused.status_code == 403
        assert refused.json()["detail"] == "production_read_only"


def _wait_until(predicate, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    return False


def test_executor_detached_and_takeover_after_restart(monkeypatch, tmp_path, prod_repo):
    """cmd start 拉起的执行器：第二实例被拒；清空内存后仍按同一 id/pid 接管。"""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setenv("CCP_TEST_RUN_DIR", str(run_dir))
    script = FIXTURES / "fake_release_executor.ps1"
    settings = _settings(tmp_path, prod_repo)
    settings.release_spawn_mode = "cmd-start"
    settings.release_lock_timeout = 8
    settings.release_script = script

    result = releases.start_release(settings, tag="prod-stable-v1.0.0", dry_run=True)
    assert result["pid"] > 0
    assert result["executor_mode"] == "cmd-start"
    assert releases._pid_alive(result["pid"])

    launch = json.loads((run_dir / "release-launch.json").read_text(encoding="utf-8-sig"))
    assert launch["id"] == result["id"]
    assert launch["pid"] == result["pid"]
    assert _wait_until(lambda: (run_dir / "release-status.json").exists())
    status = json.loads((run_dir / "release-status.json").read_text(encoding="utf-8-sig"))
    assert status["id"] == result["id"]
    assert status["pid"] == result["pid"]

    with pytest.raises(releases.ReleaseBusy):
        releases.start_release(settings, tag="prod-stable-v1.0.0", dry_run=True)

    # 模拟 8788 重启：进程内 _LAUNCHED 清空，只剩磁盘记录。
    releases._LAUNCHED.clear()
    restarted = _settings(tmp_path / "restarted", prod_repo, port=18798)
    restarted.ops_run_dir = run_dir
    restarted.release_spawn_mode = "cmd-start"
    snapshot = releases.release_snapshot(restarted)
    assert snapshot["status"]["id"] == result["id"]
    assert snapshot["status"]["pid"] == result["pid"]
    assert snapshot["active"] is True

    assert _wait_until(
        lambda: json.loads((run_dir / "release-status.json").read_text(encoding="utf-8-sig"))["state"] == "done",
        timeout=20,
    )
    assert _wait_until(lambda: not releases._pid_alive(result["pid"]), timeout=5)
    assert releases.release_active(restarted) is False


def test_child_survives_parent_exit_and_keeps_writing(tmp_path, prod_repo):
    """父进程 os._exit(0) 后，执行器继续写 release-status.json，新控制面读到同一 pid。"""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    script = FIXTURES / "fake_release_executor.ps1"
    parent = FIXTURES / "parent_launch_release.py"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    proc = subprocess.run(
        [sys.executable, str(parent), str(run_dir), str(prod_repo), str(script), "prod-stable-v1.0.0"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    result = json.loads((run_dir / "parent-result.json").read_text(encoding="utf-8-sig"))
    assert result["pid"] > 0

    # 父进程已经退出，子进程必须还活着并继续更新状态。
    assert releases._pid_alive(result["pid"])
    assert _wait_until(lambda: (run_dir / "release-status.json").exists())
    first = json.loads((run_dir / "release-status.json").read_text(encoding="utf-8-sig"))
    assert first["pid"] == result["pid"]
    assert _wait_until(
        lambda: json.loads((run_dir / "release-status.json").read_text(encoding="utf-8-sig"))["updated_at"] > first["updated_at"],
        timeout=5,
    )
    second = json.loads((run_dir / "release-status.json").read_text(encoding="utf-8-sig"))
    assert second["state"] in {"promoting", "smoke", "done"}
    assert second["id"] == result["id"]

    restarted = _settings(tmp_path / "restarted", prod_repo, port=18799)
    restarted.ops_run_dir = run_dir
    snapshot = releases.release_snapshot(restarted)
    assert snapshot["status"]["id"] == result["id"]
    assert snapshot["status"]["pid"] == result["pid"]
    assert _wait_until(
        lambda: json.loads((run_dir / "release-status.json").read_text(encoding="utf-8-sig"))["state"] == "done",
        timeout=20,
    )
