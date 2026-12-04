"""v1.5.0 渠道 P0 验收的 pytest 包装（阿验 / QA）。

只调用 `scripts/channel_accept.py` 的同一套实现，不重复写断言。
- AC-01 用 tmp DB，避免污染共享 channel.db。
- AC-02/03/04/06 需要 8790 与 token；未起时 skip，不伪造 pass。
- AC-19 直跑生产只读比对；不一致即 fail（这是质量闸门，不吞）。
- smoke 14 条默认 skip，设 `CCP_CHANNEL_SMOKE=1` 才跑（会写 staging channel.db）。
"""

from __future__ import annotations

import concurrent.futures
import importlib.util
import json
import logging
import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccp.channel.mcp_server import create_app

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("channel_accept", ROOT / "scripts" / "channel_accept.py")
assert _spec and _spec.loader
channel_accept = importlib.util.module_from_spec(_spec)
sys.modules["channel_accept"] = channel_accept
_spec.loader.exec_module(channel_accept)

BASE = os.environ.get("CCP_CHANNEL_BASE", "http://127.0.0.1:8790")
SHARED_DB = Path(os.environ.get("CCP_CHANNEL_DB", ROOT / "data" / "channel.db"))
PROD_CCP_DB = Path(os.environ.get("CCP_CHANNEL_CCP_DB", r"D:\Chatbot\data\ccp.db"))
TOKEN_ENV = Path(os.environ.get("CCP_CHANNEL_TOKEN_ENV", ROOT / "config" / "channel.env"))
EVIDENCE = ROOT / ".pytest_channel_evidence"


def make_ctx(tmp_path: Path, db: Path) -> channel_accept.Context:
    return channel_accept.Context(
        base=BASE,
        db=db,
        ccp_db=PROD_CCP_DB,
        token_env=TOKEN_ENV,
        evidence=tmp_path / "evidence",
        timeout=30.0,
        python=channel_accept.python_exe(),
        account=os.environ.get("CCP_CHANNEL_TEST_ACCOUNT", "acct_dy_001"),
        tokens=channel_accept.load_tokens(TOKEN_ENV),
        s11_base=os.environ.get("CCP_SMOKE_429_BASE"),
    )


def run_item(ctx: channel_accept.Context, item: str, fn) -> channel_accept.Result:
    result = channel_accept.execute(ctx, item, fn)
    return result


def _require_service() -> None:
    h = channel_accept.health(channel_accept.Context(
        base=BASE, db=SHARED_DB, ccp_db=PROD_CCP_DB,
        token_env=TOKEN_ENV, evidence=EVIDENCE, timeout=5.0,
        python=channel_accept.python_exe(), account="acct_dy_001",
        tokens=channel_accept.load_tokens(TOKEN_ENV),
    ))
    if not h.get("ok"):
        pytest.skip(f"8790 未就绪（{BASE} /healthz: {h.get('error') or h.get('status')}）；AC 记未执行")


# ---------------------------------------------------------------------------
# P0 AC：一条一个
# ---------------------------------------------------------------------------


def test_ac01_migration_idempotent(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, tmp_path / "channel.db")
    result = run_item(ctx, "AC-01", channel_accept.ac01)
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac02_tools_list(tmp_path: Path) -> None:
    _require_service()
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-02", channel_accept.ac02)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac03_readonly_token_cannot_write(tmp_path: Path) -> None:
    _require_service()
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-03", channel_accept.ac03)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac04_no_approval_no_execution(tmp_path: Path) -> None:
    _require_service()
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-04", channel_accept.ac04)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac06_idempotency(tmp_path: Path) -> None:
    _require_service()
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-06", channel_accept.ac06)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


@pytest.mark.skipif(not PROD_CCP_DB.exists(), reason="生产 ccp.db 不在本机；AC-19 需现场库")
def test_ac19_production_zero_change(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-19", channel_accept.ac19)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    # AC-19 是硬闸门：FAIL 必须让 pytest 红，不能 skip/xfail。
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


# ---------------------------------------------------------------------------
# 渠道 smoke 14 条（opt-in）
# ---------------------------------------------------------------------------

_smoke_cache: dict[str, channel_accept.Result] = {}


@pytest.fixture(scope="module")
def smoke_results(tmp_path_factory: pytest.TempPathFactory) -> dict[str, channel_accept.Result]:
    if os.environ.get("CCP_CHANNEL_SMOKE") != "1":
        pytest.skip("smoke 需 8790 + 写入 staging channel.db；设 CCP_CHANNEL_SMOKE=1 后运行")
    if not channel_accept.health(channel_accept.Context(
        base=BASE, db=SHARED_DB, ccp_db=Path(r"D:\Chatbot\data\ccp.db"),
        token_env=TOKEN_ENV, evidence=EVIDENCE, timeout=5.0,
        python=channel_accept.python_exe(), account="acct_dy_001",
        tokens=channel_accept.load_tokens(TOKEN_ENV),
    )).get("ok"):
        pytest.skip("8790 未就绪；smoke 记未执行")
    ctx = make_ctx(tmp_path_factory.mktemp("smoke"), SHARED_DB)
    results, _root, _code = channel_accept.run_smoke(ctx, list(channel_accept.SMOKE_IDS), write=False)
    return {r.item: r for r in results}


def _assert_smoke(results: dict[str, channel_accept.Result], sid: str) -> None:
    result = results.get(sid)
    assert result is not None, f"{sid} 未返回结果"
    if result.status == "BLOCKED":
        pytest.skip(f"{sid} 未执行：{result.summary}")
    assert result.status == "PASS", f"{sid} {result.summary}"


def test_smoke_s01_migration(smoke_results) -> None:
    _assert_smoke(smoke_results, "S01")


def test_smoke_s02_tools(smoke_results) -> None:
    _assert_smoke(smoke_results, "S02")


def test_smoke_s03_collector_read(smoke_results) -> None:
    _assert_smoke(smoke_results, "S03")


def test_smoke_s04_collector_write_denied(smoke_results) -> None:
    _assert_smoke(smoke_results, "S04")


def test_smoke_s05_waiting_approval(smoke_results) -> None:
    _assert_smoke(smoke_results, "S05")


def test_smoke_s06_approval_token(smoke_results) -> None:
    _assert_smoke(smoke_results, "S06")


def test_smoke_s07_approved_execute(smoke_results) -> None:
    _assert_smoke(smoke_results, "S07")


def test_smoke_s08_readback(smoke_results) -> None:
    _assert_smoke(smoke_results, "S08")


def test_smoke_s09_artifact_sha(smoke_results) -> None:
    _assert_smoke(smoke_results, "S09")


def test_smoke_s10_idempotency(smoke_results) -> None:
    _assert_smoke(smoke_results, "S10")


def test_smoke_s11_retry_429(smoke_results) -> None:
    _assert_smoke(smoke_results, "S11")


def test_smoke_s12_quota(smoke_results) -> None:
    _assert_smoke(smoke_results, "S12")


def test_smoke_s13_audit_chain(smoke_results) -> None:
    _assert_smoke(smoke_results, "S13")


def test_smoke_s14_dispatch_page(smoke_results) -> None:
    _assert_smoke(smoke_results, "S14")


# ---------------------------------------------------------------------------
# 本轮 4 条实现缺口：AC-09 / AC-10 / AC-16 / AC-20
#
# 不依赖 8790：用 FastAPI TestClient + tmp DB + 假适配器复现同一执行链路；
# 8790 的真实链路由 `scripts/channel_accept.py --ac 09/10/16/20` 另行复验。
# ---------------------------------------------------------------------------

TOKEN_ENVS = {
    "collector": "CCP_CHANNEL_COLLECTOR_TOKEN",
    "publisher": "CCP_CHANNEL_PUBLISHER_TOKEN",
    "approver": "CCP_CHANNEL_APPROVER_TOKEN",
}


def _tokens() -> dict[str, str]:
    from ccp.channel.tokens import load_env_file

    load_env_file(TOKEN_ENV)
    out = {kind: (os.environ.get(name) or "") for kind, name in TOKEN_ENVS.items()}
    if not all(out.values()):
        pytest.skip(f"{TOKEN_ENV} 缺三把 token，无法跑黑盒执行链路")
    return out


@contextmanager
def _app_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **env: str | None):
    tokens = _tokens()
    monkeypatch.setenv("CCP_FAKE_429_TIMES", "0")
    monkeypatch.setenv("CCP_CHANNEL_RETRY_BASE_MS", "1")
    for key, value in env.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    app = create_app(tmp_path / "channel.db", env_path=TOKEN_ENV, retry_base_ms=1)
    with TestClient(app) as client:
        yield app, client, tokens


def _rpc(client: TestClient, token: str, name: str, args: dict) -> dict:
    response = client.post(
        "/mcp/",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "error" not in body, body
    return body["result"]["structuredContent"]


def _publish_args(account: str, key: str, text: str) -> dict:
    return {
        "account_id": account,
        "type": "image",
        "title": text[:20],
        "text": text,
        "images": [{"url": "https://example.invalid/p0.jpg"}],
        "topics": ["P0"],
        "idempotency_key": key,
    }


def _create_approve(
    client: TestClient, tokens: dict[str, str], args: dict
) -> tuple[str, str]:
    handle = _rpc(client, tokens["publisher"], "douyin.publish", args)
    assert handle["state"] == "waiting_approval", handle
    task_id = str(handle["task_id"])
    sha = str(handle["content_sha256"])
    approved = _rpc(
        client,
        tokens["approver"],
        "dispatch.approve",
        {
            "task_id": task_id,
            "decision": "approve",
            "content_sha256": sha,
            "confirm_word": sha[:6],
            "reason": "pytest 缺口复验",
        },
    )
    return task_id, str(approved["approval_token"])


def _execute(client: TestClient, tokens: dict[str, str], args: dict, token: str) -> dict:
    call_args = dict(args)
    call_args["approval_token"] = token
    return _rpc(client, tokens["publisher"], "douyin.publish", call_args)


def _rows(db: Path, sql: str, params: tuple = ()) -> list[dict]:
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def test_ac10_account_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog) -> None:
    caplog.set_level(logging.INFO, logger="ccp.channel.service")
    with _app_client(tmp_path, monkeypatch, CCP_FAKE_CAPTCHA="") as (app, client, tokens):
        task_ids: dict[str, str] = {}
        for account in ("acct_dy_001", "acct_dy_002"):
            args = _publish_args(account, f"ac10-{account[-3:]}", f"AC-10 隔离 {account}")
            task_id, token = _create_approve(client, tokens, args)
            handle = _execute(client, tokens, args, token)
            assert handle["state"] == "succeeded", handle
            task_ids[account] = task_id

        db = app.state.db_path
        for account, task_id in task_ids.items():
            rows = _rows(
                db,
                "SELECT detail_json FROM channel_audit "
                "WHERE action='task.succeeded' AND task_id=?",
                (task_id,),
            )
            assert rows, f"缺 task.succeeded 审计: {task_id}"
            detail = json.loads(rows[0]["detail_json"])
            assert detail.get("account_id") == account, detail

        calls = client.get("/_fake/calls").json()
        publish_accounts = {
            str(item.get("account_id"))
            for item in calls.get("recent") or []
            if item.get("action") == "publish"
        }
        assert publish_accounts == {"acct_dy_001", "acct_dy_002"}, publish_accounts

        listed = client.get("/api/channel/tasks", params={"account_id": "acct_dy_001"}).json()
        assert listed["items"], listed
        assert all(item["account_id"] == "acct_dy_001" for item in listed["items"]), listed

        messages = [r.getMessage() for r in caplog.records if r.name == "ccp.channel.service"]
        for account, task_id in task_ids.items():
            assert any(task_id in msg and account in msg for msg in messages), (account, task_id, messages)


def test_ac20_per_account_serial_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _app_client(tmp_path, monkeypatch, CCP_FAKE_CAPTCHA="") as (app, client, tokens):
        tasks: list[tuple[str, dict, str]] = []
        for index in range(10):
            args = _publish_args("acct_dy_002", f"ac20-{index}", f"AC-20 并发第 {index} 条")
            task_id, token = _create_approve(client, tokens, args)
            tasks.append((task_id, args, token))

        principal = app.state.registry.authenticate(f"Bearer {tokens['publisher']}")
        assert principal is not None
        service = app.state.service

        def run(item: tuple[str, dict, str]) -> None:
            task_id, _args, token = item
            task = service.store.get_task(task_id)
            assert task is not None
            service._execute_with_token(task, token, principal)

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            list(pool.map(run, tasks))

        rows = _rows(
            app.state.db_path,
            "SELECT * FROM channel_tasks WHERE account_id=?",
            ("acct_dy_002",),
        )
        succeeded = [row for row in rows if row["state"] == "succeeded"]
        quota = [row for row in rows if row["wait_reason"] == "quota"]
        assert len(rows) == 10, rows
        assert len(succeeded) == 3, [row["state"] for row in rows]
        assert len(quota) == 7, len(quota)
        assert all(
            row["state"] == "succeeded" or row["wait_reason"] == "quota" for row in rows
        ), rows

        work_ids = [json.loads(row["result_json"] or "{}").get("work_id") for row in succeeded]
        assert len(work_ids) == len(set(work_ids)) == 3, work_ids

        calls = client.get("/_fake/calls").json()
        assert calls["counts"].get("publish") == 3, calls["counts"]

        bucket = _rows(
            app.state.db_path,
            "SELECT tokens FROM channel_rate_buckets WHERE bucket_key LIKE ?",
            ("quota:acct_dy_002:publish:%",),
        )
        assert bucket and float(bucket[0]["tokens"]) == 0.0, bucket


def test_ac09_captcha_is_real_png_and_rpa_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 只设 CCP_CHANNEL_RPA=1，不设 CCP_FAKE_CAPTCHA：验证开关口径统一。
    with _app_client(
        tmp_path, monkeypatch, CCP_CHANNEL_RPA="1", CCP_FAKE_CAPTCHA=None
    ) as (app, client, tokens):
        args = _publish_args("acct_dy_rpa_001", "ac09-rpa", "AC-09 验证码转人工")
        task_id, token = _create_approve(client, tokens, args)
        handle = _execute(client, tokens, args, token)
        assert handle["state"] == "waiting_approval", handle
        assert handle.get("wait_reason") == "manual_captcha", handle

        task = _rows(
            app.state.db_path, "SELECT * FROM channel_tasks WHERE task_id=?", (task_id,)
        )[0]
        assert task["wait_reason"] == "manual_captcha", task
        assert int(task["attempts"] or 0) <= 1, task["attempts"]

        artifacts = _rows(
            app.state.db_path,
            "SELECT * FROM channel_artifacts WHERE task_id=? AND type='screenshot'",
            (task_id,),
        )
        assert len(artifacts) == 1, artifacts
        artifact = artifacts[0]
        assert artifact["mime"] == "image/png", artifact
        path = app.state.db_path.parent / artifact["rel_path"]
        assert path.is_file(), path
        data = path.read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n", data[:8]
        width, height = (
            int.from_bytes(data[16:20], "big"),
            int.from_bytes(data[20:24], "big"),
        )
        assert (width, height) == (640, 360), (width, height)

        calls = client.get("/_fake/calls").json()
        assert calls["counts"].get("publish_captcha") == 1, calls["counts"]
        assert calls["counts"].get("publish", 0) == 0, calls["counts"]

        wait_audit = _rows(
            app.state.db_path,
            "SELECT detail_json FROM channel_audit "
            "WHERE action='task.waiting_approval' AND task_id=?",
            (task_id,),
        )
        assert wait_audit, "缺 task.waiting_approval 审计"
        assert json.loads(wait_audit[0]["detail_json"]).get("account_id") == "acct_dy_rpa_001"


def test_ac10_retry_audit_has_account_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _app_client(
        tmp_path, monkeypatch, CCP_FAKE_429_TIMES="2", CCP_FAKE_CAPTCHA=""
    ) as (app, client, tokens):
        args = _publish_args("acct_dy_001", "ac10-retry", "AC-10 429 retry 审计")
        task_id, token = _create_approve(client, tokens, args)
        handle = _execute(client, tokens, args, token)
        assert handle["state"] == "succeeded", handle

        retries = _rows(
            app.state.db_path,
            "SELECT detail_json FROM channel_audit WHERE action='task.retry' AND task_id=?",
            (task_id,),
        )
        assert len(retries) == 2, retries
        assert all(
            json.loads(row["detail_json"]).get("account_id") == "acct_dy_001"
            for row in retries
        ), retries


def _create_steps_task(
    client: TestClient, tokens: dict[str, str], key: str, steps: list[dict]
) -> tuple[str, str]:
    artifact = _rpc(
        client,
        tokens["publisher"],
        "dispatch.emit_artifact",
        {
            "type": "text",
            "name": f"{key}.txt",
            "content": "AC-16 LLM 失败注入样例（不发布）",
            "mime": "text/plain",
        },
    )
    created = _rpc(
        client,
        tokens["publisher"],
        "dispatch.create_task",
        {
            "title": "AC-16 LLM 失败不发布",
            "intent": "publish",
            "platform": "douyin",
            "account_id": "acct_dy_001",
            "content_artifact_id": artifact["artifact_id"],
            "steps": steps,
            "idempotency_key": key,
        },
    )
    assert created["state"] == "waiting_approval", created
    task_id = str(created["task_id"])
    sha = str((created.get("approval") or {}).get("content_sha256") or "")
    assert len(sha) == 64, created
    approved = _rpc(
        client,
        tokens["approver"],
        "dispatch.approve",
        {
            "task_id": task_id,
            "decision": "approve",
            "content_sha256": sha,
            "confirm_word": sha[:6],
            "reason": "AC-16 pytest 批准",
        },
    )
    return task_id, str(approved["approval_token"])


def _execute_http(client: TestClient, task_id: str, token: str) -> None:
    response = client.post(
        f"/api/channel/tasks/{task_id}/execute",
        headers={"Authorization": f"Bearer {os.environ['CCP_CHANNEL_PUBLISHER_TOKEN']}"},
        json={"approval_token": token},
    )
    assert response.status_code < 400, response.text


def test_ac16_llm_failure_never_publishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _app_client(
        tmp_path, monkeypatch, CCP_FAKE_LLM="timeout", CCP_FAKE_CAPTCHA=""
    ) as (app, client, tokens):
        task_id, token = _create_steps_task(
            client,
            tokens,
            "ac16",
            [
                {"name": "generate_content", "adapter": "douyin-official"},
                {"name": "publish_image", "adapter": "core"},
            ],
        )
        _execute_http(client, task_id, token)

        task = _rows(
            app.state.db_path, "SELECT * FROM channel_tasks WHERE task_id=?", (task_id,)
        )[0]
        assert task["state"] == "failed", task
        assert task["error_code"] == "llm_unavailable", task

        steps = {
            row["name"]: row
            for row in _rows(
                app.state.db_path,
                "SELECT * FROM channel_task_steps WHERE task_id=?",
                (task_id,),
            )
        }
        assert steps["generate_content"]["state"] == "failed", steps
        assert steps["generate_content"]["error_code"] == "llm_unavailable", steps
        assert steps["publish_image"]["state"] == "pending", steps

        calls = client.get("/_fake/calls").json()
        assert calls["counts"].get("publish", 0) == 0, calls["counts"]

        fail_audit = _rows(
            app.state.db_path,
            "SELECT detail_json FROM channel_audit WHERE action='task.failed' AND task_id=?",
            (task_id,),
        )
        assert fail_audit, "缺 task.failed 审计"
        assert json.loads(fail_audit[0]["detail_json"]).get("account_id") == "acct_dy_001"


def test_ac16_unknown_step_does_not_default_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _app_client(tmp_path, monkeypatch, CCP_FAKE_CAPTCHA="") as (app, client, tokens):
        task_id, token = _create_steps_task(
            client, tokens, "ac16-unknown", [{"name": "mystery_step", "adapter": "fake"}]
        )
        _execute_http(client, task_id, token)

        task = _rows(
            app.state.db_path, "SELECT * FROM channel_tasks WHERE task_id=?", (task_id,)
        )[0]
        assert task["state"] == "failed", task
        assert task["error_code"] == "unsupported_step", task
        calls = client.get("/_fake/calls").json()
        assert calls["counts"].get("publish", 0) == 0, calls["counts"]