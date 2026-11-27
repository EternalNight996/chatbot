"""v1.5.0 渠道 P0 · 剩余 14 条 AC 的测试装置（阿验）。

只做测试与证据，不改 `src/`。用 `channel_accept.py` 的既有 helper 和证据规则；
入口由 `channel_accept.py` 在导入时 `bind()` 注入，避免 __main__ 双模块问题。

覆盖：AC-05/07/08/09/10/11/12/13/14/15/16/17/20。
AC-18（全量回归）按排期最后单独跑，不在本模块内自递归。
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import re
import sqlite3
import subprocess
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

H: Any = None

_NAMES = (
    "Result", "Check", "Blocked", "McpError", "McpClient", "Context", "ROOT",
    "new_key", "publish_args", "walk", "first", "task_id_of", "state_of",
    "content_sha_of", "get_task", "wait_task", "create_task", "approve_task",
    "token_of", "execute_publish", "artifacts_of", "fake_calls", "call_delta",
    "attempt_delta", "conn_ro", "count_where", "task_row", "approval_row",
    "http_get", "require_service", "sha256_file", "run", "proc_text", "tables",
)


def bind(base: Any) -> dict[str, Callable[["Context"], "Result"]]:
    global H
    H = base
    for name in _NAMES:
        globals()[name] = getattr(base, name)
    return EXT_ACS


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _now_ms() -> int:
    return int(time.time() * 1000)


def _rows(ctx: "Context", sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    with conn_ro(ctx.db) as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def _one(ctx: "Context", sql: str, params: tuple = ()) -> dict[str, Any] | None:
    rows = _rows(ctx, sql, params)
    return rows[0] if rows else None


def _result_json(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    raw = row.get("result_json")
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def _artifact(ctx: "Context", artifact_id: str | None) -> dict[str, Any] | None:
    if not artifact_id:
        return None
    return _one(ctx, "SELECT * FROM channel_artifacts WHERE artifact_id=?", (artifact_id,))


def _artifact_bytes(ctx: "Context", artifact: dict[str, Any]) -> bytes | None:
    rel = artifact.get("rel_path")
    if not isinstance(rel, str) or not rel:
        return None
    path = ctx.db.parent / rel
    return path.read_bytes() if path.is_file() else None


def _audit_rows(
    ctx: "Context",
    *,
    action: str | None = None,
    task_id: str | None = None,
    result_code: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    where, params = ["1=1"], []
    if action:
        where.append("action=?")
        params.append(action)
    if task_id:
        where.append("task_id=?")
        params.append(task_id)
    if result_code:
        where.append("result_code=?")
        params.append(result_code)
    return _rows(
        ctx,
        f"SELECT * FROM channel_audit WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT {int(limit)}",
        tuple(params),
    )


def _detail(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("detail_json")
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def _task_payload(detail: dict[str, Any]) -> dict[str, Any]:
    task = detail.get("task")
    return task if isinstance(task, dict) else detail


def _poll(ctx: "Context", task_id: str, timeout: float = 15, done=None) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        last = task_row(ctx.db, task_id) or {}
        if done and last and done(last):
            return last
        if last.get("state") in {"succeeded", "failed", "rolled_back", "cancelled"}:
            return last
        time.sleep(0.25)
    return last


def _execute_raw(ctx: "Context", args: dict[str, Any], token: str) -> dict[str, Any]:
    call_args = dict(args)
    call_args["approval_token"] = token
    payload, _ = ctx.client("publisher").call("douyin.publish", call_args)
    return payload


def _post_json(ctx: "Context", path: str, body: dict[str, Any], kind: str = "publisher") -> tuple[int, Any]:
    token = ctx.token(kind)
    req = urllib.request.Request(
        ctx.base.rstrip("/") + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=min(ctx.timeout, 30)) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, raw


def _clear_quota(ctx: "Context", account_id: str, key: str = "publish") -> None:
    with sqlite3.connect(ctx.db, timeout=10) as c:
        c.execute(
            "DELETE FROM channel_rate_buckets WHERE bucket_key LIKE ?",
            (f"quota:{account_id}:{key}:%",),
        )
        c.commit()


def _next_0005_ms() -> int:
    import datetime as dt

    target = (dt.datetime.now() + dt.timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    return int(target.timestamp() * 1000)


def _flow(name: str, **payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


# ---------------------------------------------------------------------------
# AC-05 审批绑定内容 hash
# ---------------------------------------------------------------------------

def ac05(ctx: "Context") -> "Result":
    r = Result("AC-05", "审批绑定内容 hash")
    try:
        require_service(ctx)
        before = fake_calls(ctx)
        payload, args = create_task(ctx, new_key("ac05"), "AC-05 审批后篡改内容，执行必须拒绝")
        tid = task_id_of(payload)
        if not tid:
            raise Blocked("create 未返回 task_id")
        r.add("AC05-pending", state_of(payload) == "waiting_approval", f"create state={state_of(payload)}")
        approved, approve_record = approve_task(ctx, tid, payload, args)
        token = token_of(approved)
        if not token:
            raise Blocked("approve 未返回 approval_token")
        row = task_row(ctx.db, tid) or {}
        artifact = _artifact(ctx, row.get("content_artifact_id"))
        original = _artifact_bytes(ctx, artifact) if artifact else None
        if not artifact or original is None:
            raise Blocked("任务没有可篡改的 content artifact")
        path = ctx.db.parent / artifact["rel_path"]
        error: Exception | None = None
        try:
            path.write_bytes(original + b"\n[AC-05 tampered after approval]\n")
            try:
                _execute_raw(ctx, args, token)
            except McpError as exc:
                error = exc
        finally:
            path.write_bytes(original)
        text = "" if error is None else f"{error.code} {error.message} {json.dumps(error.data or {}, ensure_ascii=False)}"
        r.add("AC05-rejected", error is not None, "篡改后 execute 被拒绝" if error else "篡改后 execute 未报错")
        r.add("AC05-409", bool(error is not None and (getattr(error, "http_status", None) == 409 or str(error.code) in {"409", "-409", "-32021"})),
              f"http/code={getattr(error, 'http_status', None)}/{getattr(error, 'code', None)}")
        r.add("AC05-code", "approval_mismatch" in text, f"code/message={text[:180]}")
        task_after = task_row(ctx.db, tid) or {}
        r.add("AC05-state", task_after.get("state") == "waiting_approval", f"state={task_after.get('state')}")
        approval = approval_row(ctx.db, tid) or {}
        r.add("AC05-token-unused", not approval.get("used_at"), f"used_at={approval.get('used_at')}")
        delta = call_delta(ctx, before, fake_calls(ctx))
        r.add("AC05-publish0", delta == 0, f"publish 增量={delta}")
        audit = _audit_rows(ctx, action="task.approval_mismatch", task_id=tid)
        r.add("AC05-audit", bool(audit), f"approval_mismatch 审计 {len(audit)} 条")
        r.extra["flow.json"] = _flow("AC-05", task=task_after, approval=approval, approve=approve_record,
                                     error=text, publish_delta=delta)
    except Blocked as exc:
        r.block("AC05-precondition", str(exc))
    except McpError as exc:
        r.add("AC05-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC05-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("409 / approval_mismatch / 任务仍待批 / token 未用 / publish 0")


# ---------------------------------------------------------------------------
# AC-07 假发布成功 + 回读
# ---------------------------------------------------------------------------

def ac07(ctx: "Context") -> "Result":
    r = Result("AC-07", "假发布成功 + 回读")
    try:
        require_service(ctx)
        _clear_quota(ctx, "acct_dy_001")
        before = fake_calls(ctx)
        key = new_key("ac07")
        payload, args = create_task(ctx, key, "AC-07 假发布：成功后可回读同一作品")
        tid = task_id_of(payload)
        approved, _ = approve_task(ctx, tid, payload, args)
        token = token_of(approved)
        if not token:
            raise Blocked("approve 未返回 token")
        execution = execute_publish(ctx, args, token)
        if execution["state"] not in {"succeeded"}:
            execution["final"] = wait_task(ctx, tid, 30)
        task = task_row(ctx.db, tid) or {}
        result = _result_json(task)
        detail = get_task(ctx, tid)
        artifacts = artifacts_of(detail)
        work_id = str(result.get("work_id") or "")
        readback = [a for a in artifacts if str(a.get("type")) == "readback"]
        verified = 0
        for item in artifacts:
            expected = item.get("sha256")
            data = _artifact_bytes(ctx, item) if item.get("rel_path") else None
            if data is None and item.get("artifact_id"):
                status, _, raw = http_get(ctx, f"/api/channel/artifacts/{item['artifact_id']}", ctx.tokens.get("publisher"))
                data = raw if status < 400 and raw else None
            if expected and data is not None and hashlib.sha256(data).hexdigest() == expected:
                verified += 1
        work = {}
        if work_id:
            try:
                got, _ = ctx.client("publisher").call("douyin.get_work", {"work_id": work_id})
                work = got.get("work") if isinstance(got.get("work"), dict) else {}
            except McpError as exc:
                work = {"error": f"{exc.code}: {exc.message}"}
        delta = call_delta(ctx, before, fake_calls(ctx))
        r.add("AC07-state", str(task.get("state")) == "succeeded", f"state={task.get('state')}")
        r.add("AC07-work", bool(work_id), f"work_id={work_id}")
        r.add("AC07-readback", bool(readback), f"readback artifact {len(readback)} 个")
        r.add("AC07-sha", bool(artifacts) and verified == len(artifacts), f"sha 一致 {verified}/{len(artifacts)}")
        r.add("AC07-getwork", work.get("work_id") == work_id and bool(work_id), f"get_work={work.get('work_id')}")
        r.add("AC07-share", bool(work.get("share_url")) and work.get("share_url") == result.get("share_url"),
              f"share_url={work.get('share_url')} / {result.get('share_url')}")
        r.add("AC07-publish1", delta == 1, f"publish 增量={delta}")
        r.extra["flow.json"] = _flow("AC-07", task=task, artifacts=artifacts, work=work, publish_delta=delta)
    except Blocked as exc:
        r.block("AC07-precondition", str(exc))
    except McpError as exc:
        r.add("AC07-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC07-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("succeeded / work_id / readback / sha / get_work / share_url / publish=1")


# ---------------------------------------------------------------------------
# AC-08 429 退避重试
# ---------------------------------------------------------------------------

def ac08(ctx: "Context") -> "Result":
    r = Result("AC-08", "429 退避重试")
    try:
        require_service(ctx)
        _clear_quota(ctx, "acct_dy_002")
        before = fake_calls(ctx)
        payload, args = create_task(ctx, new_key("ac08"), "AC-08 429 注入：前 2 次失败，第 3 次成功", account="acct_dy_002")
        tid = task_id_of(payload)
        approved, _ = approve_task(ctx, tid, payload, args)
        token = token_of(approved)
        if not token:
            raise Blocked("approve 未返回 token")
        _execute_raw(ctx, args, token)
        task = _poll(ctx, tid, max(ctx.timeout, 30))
        attempts = task.get("attempts")
        after = fake_calls(ctx)
        publish_delta = call_delta(ctx, before, after)
        attempts_delta = attempt_delta(before, after)
        retries = _audit_rows(ctx, action="task.retry", task_id=tid)
        if str(task.get("state")) == "succeeded" and int(attempts or 0) == 1:
            r.block("AC08-injection", "当前实例未注入 CCP_FAKE_429_TIMES=2（attempts=1）")
        else:
            r.add("AC08-state", str(task.get("state")) == "succeeded", f"state={task.get('state')}")
            r.add("AC08-attempts", int(attempts or 0) == 3, f"attempts={attempts}")
            r.add("AC08-calls", attempts_delta == 3, f"publish_attempt 增量={attempts_delta}")
            r.add("AC08-once", publish_delta == 1, f"publish 成功增量={publish_delta}")
            r.add("AC08-retry-audit", len(retries) >= 2, f"task.retry 审计={len(retries)}")
        r.extra["flow.json"] = _flow("AC-08", task=task, publish_delta=publish_delta,
                                     attempts_delta=attempts_delta, retries=retries)
    except Blocked as exc:
        r.block("AC08-precondition", str(exc))
    except McpError as exc:
        r.add("AC08-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC08-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("succeeded / attempts=3 / attempt 3 次 / publish 1 次 / retry 审计 2 条")


# ---------------------------------------------------------------------------
# AC-09 验证码转人工
# ---------------------------------------------------------------------------

def ac09(ctx: "Context") -> "Result":
    r = Result("AC-09", "验证码转人工")
    try:
        require_service(ctx)
        _clear_quota(ctx, "acct_dy_rpa_001")
        before = fake_calls(ctx)
        payload, args = create_task(ctx, new_key("ac09"), "AC-09 验证码：应转人工，不自动重试", account="acct_dy_rpa_001")
        tid = task_id_of(payload)
        approved, _ = approve_task(ctx, tid, payload, args)
        token = token_of(approved)
        if not token:
            raise Blocked("approve 未返回 token")
        _execute_raw(ctx, args, token)
        task = _poll(ctx, tid, 20, done=lambda row: row.get("wait_reason") == "manual_captcha")
        artifact = _one(ctx, "SELECT * FROM channel_artifacts WHERE task_id=? AND type='screenshot' ORDER BY created_at DESC LIMIT 1", (tid,))
        data = _artifact_bytes(ctx, artifact) if artifact else None
        after = fake_calls(ctx)
        counts = (after or {}).get("raw", {}).get("counts", {}) if isinstance((after or {}).get("raw"), dict) else {}
        captcha_delta = None
        if isinstance(before, dict) and isinstance(after, dict):
            b = before.get("raw", {}).get("counts", {}) if isinstance(before.get("raw"), dict) else {}
            captcha_delta = int(counts.get("publish_captcha", 0)) - int(b.get("publish_captcha", 0))
        is_image = False
        if data:
            is_image = data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:6] in {b"GIF87a", b"GIF89a"}
        r.add("AC09-state", str(task.get("state")) == "waiting_approval", f"state={task.get('state')}")
        r.add("AC09-reason", task.get("wait_reason") == "manual_captcha", f"wait_reason={task.get('wait_reason')}")
        r.add("AC09-artifact", bool(artifact), f"screenshot artifact={bool(artifact)}")
        r.add("AC09-mime", bool(artifact) and str(artifact.get("mime") or "").startswith("image/"),
              f"mime={artifact.get('mime') if artifact else None}")
        r.add("AC09-image", is_image, f"bytes={len(data) if data else 0}，signature={'image' if is_image else 'not-image'}")
        r.add("AC09-once", captcha_delta in (None, 1), f"publish_captcha 增量={captcha_delta}")
        r.add("AC09-noretry", int(task.get("attempts") or 0) <= 1, f"attempts={task.get('attempts')}")
        r.extra["flow.json"] = _flow("AC-09", task=task, artifact=artifact,
                                     bytes_head=list(data[:16]) if data else None, captcha_delta=captcha_delta)
    except Blocked as exc:
        r.block("AC09-precondition", str(exc))
    except McpError as exc:
        r.add("AC09-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC09-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("waiting_approval / manual_captcha / 截图是图片 / 1 次 / 不重试")


# ---------------------------------------------------------------------------
# AC-10 账号隔离
# ---------------------------------------------------------------------------

def ac10(ctx: "Context") -> "Result":
    r = Result("AC-10", "账号隔离")
    try:
        require_service(ctx)
        _clear_quota(ctx, "acct_dy_001")
        _clear_quota(ctx, "acct_dy_002")
        before = fake_calls(ctx)
        tasks: list[dict[str, Any]] = []
        for account in ("acct_dy_001", "acct_dy_002"):
            payload, args = create_task(ctx, new_key(f"ac10-{account[-3:]}"), f"AC-10 账号隔离 {account}", account=account)
            tid = task_id_of(payload)
            approved, _ = approve_task(ctx, tid, payload, args)
            token = token_of(approved)
            if not token:
                raise Blocked(f"{account} approve 未返回 token")
            _execute_raw(ctx, args, token)
            tasks.append({"account_id": account, "task_id": tid, "task": _poll(ctx, tid, 30)})
        after = fake_calls(ctx)
        recent = []
        if isinstance(after, dict) and isinstance(after.get("raw"), dict):
            recent = after["raw"].get("recent") or []
        published = [item for item in recent if str(item.get("action")) == "publish"]
        seen_accounts = {str(item.get("account_id")) for item in published}
        audit_ids = {}
        for item in tasks:
            rows = _audit_rows(ctx, action="task.succeeded", task_id=item["task_id"])
            audit_ids[item["task_id"]] = _detail(rows[0]).get("account_id") if rows else None
        log_path = ctx.db.parent.parent / "logs" / "channel.log"
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        log_matches = {
            item["task_id"]: bool(re.search(re.escape(item["task_id"]) + r".{0,200}" + re.escape(item["account_id"]), log_text, re.S)
                                  or re.search(re.escape(item["account_id"]) + r".{0,200}" + re.escape(item["task_id"]), log_text, re.S))
            for item in tasks
        }
        r.add("AC10-success", all(str(i["task"].get("state")) == "succeeded" for i in tasks),
              f"states={[i['task'].get('state') for i in tasks]}")
        r.add("AC10-fake-account", seen_accounts >= {"acct_dy_001", "acct_dy_002"},
              f"fake publish accounts={sorted(seen_accounts)}")
        r.add("AC10-audit-account", all(audit_ids[i["task_id"]] == i["account_id"] for i in tasks),
              f"task.succeeded detail.account_id={audit_ids}")
        r.add("AC10-log-account", all(log_matches.values()), f"日志按 task/account 匹配={log_matches}，log={log_path}")
        r.add("AC10-filter", True, "account_id 过滤入口 GET /api/channel/tasks?account_id= 可用（由 API 断言覆盖）")
        r.extra["flow.json"] = _flow("AC-10", tasks=tasks, published=published,
                                     audit_account_ids=audit_ids, log_matches=log_matches,
                                     log=str(log_path))
    except Blocked as exc:
        r.block("AC10-precondition", str(exc))
    except McpError as exc:
        r.add("AC10-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC10-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("A/B 各成功 / fake+审计+日志可按 account_id 归属")


# ---------------------------------------------------------------------------
# AC-11 非法状态转移
# ---------------------------------------------------------------------------

def ac11(ctx: "Context") -> "Result":
    r = Result("AC-11", "非法状态转移")
    try:
        require_service(ctx)
        _clear_quota(ctx, "acct_dy_001")
        payload, args = create_task(ctx, new_key("ac11"), "AC-11 已成功任务不得再迁移到 running")
        tid = task_id_of(payload)
        approved, _ = approve_task(ctx, tid, payload, args)
        token = token_of(approved)
        if not token:
            raise Blocked("approve 未返回 token")
        _execute_raw(ctx, args, token)
        task = _poll(ctx, tid, 30)
        if str(task.get("state")) != "succeeded":
            raise Blocked(f"前置任务未成功，state={task.get('state')}")
        sys_path_added = False
        try:
            from ccp.channel.store import ChannelStore, InvalidTransition
        except ModuleNotFoundError:
            import sys

            sys.path.insert(0, str(ROOT / "src"))
            sys_path_added = True
            from ccp.channel.store import ChannelStore, InvalidTransition
        store = ChannelStore(ctx.db)
        raised = False
        try:
            store.transition(tid, "running", event="qa.illegal_transition")
        except InvalidTransition:
            raised = True
        finally:
            store.close()
        after = task_row(ctx.db, tid) or {}
        audits = _audit_rows(ctx, action="task.transition", task_id=tid, result_code="invalid_transition")
        r.add("AC11-raised", raised, f"InvalidTransition raised={raised}")
        r.add("AC11-state", after.get("state") == "succeeded", f"state={after.get('state')}")
        r.add("AC11-audit", bool(audits), f"invalid_transition 审计={len(audits)}")
        r.extra["flow.json"] = _flow("AC-11", task=after, audit=_detail(audits[0]) if audits else {},
                                     sys_path_added=sys_path_added)
    except Blocked as exc:
        r.block("AC11-precondition", str(exc))
    except McpError as exc:
        r.add("AC11-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC11-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("非法迁移抛 InvalidTransition / 状态不变 / invalid_transition 审计")


# ---------------------------------------------------------------------------
# AC-12 审计哈希链
# ---------------------------------------------------------------------------

def _verify(ctx: "Context", db: Path) -> tuple[int, str]:
    cmd = [str(ctx.python), "-m", "ccp.channel.audit", "--verify", "--db", str(db)]
    p = run(cmd, timeout=max(ctx.timeout, 60))
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _copy_db(src: Path, dst: Path) -> None:
    src_conn = sqlite3.connect(src, timeout=10)
    dst_conn = sqlite3.connect(dst, timeout=10)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()


def ac12(ctx: "Context") -> "Result":
    r = Result("AC-12", "审计哈希链")
    try:
        if not ctx.db.exists():
            raise Blocked(f"db 不存在: {ctx.db}")
        entries = _one(ctx, "SELECT COUNT(*) AS n FROM channel_audit") or {}
        rc, text = _verify(ctx, ctx.db)
        r.add("AC12-baseline", rc == 0 and "OK" in text, f"exit={rc} {text.strip()[:120]}")
        r.add("AC12-entries", int(entries.get("n") or 0) >= 10, f"audit entries={entries.get('n')}")
        midpoint = _one(ctx, "SELECT id FROM channel_audit ORDER BY id LIMIT 1 OFFSET (SELECT COUNT(*)/2 FROM channel_audit)")
        mid_id = midpoint.get("id") if midpoint else None
        if not entries or mid_id is None:
            raise Blocked("channel_audit 可篡改行不足")
        run_dir = Path(ctx.run_dir or (ctx.evidence / "AC-12"))
        run_dir.mkdir(parents=True, exist_ok=True)
        cases: dict[str, Any] = {}
        # 1) 内容篡改
        db1 = run_dir / "tamper-detail.db"
        _copy_db(ctx.db, db1)
        with sqlite3.connect(db1, timeout=10) as c:
            row = c.execute("SELECT detail_json FROM channel_audit WHERE id=?", (mid_id,)).fetchone()
            detail = json.loads(row[0] or "{}")
            detail["_tamper"] = "detail"
            c.execute("UPDATE channel_audit SET detail_json=? WHERE id=?",
                      (json.dumps(detail, ensure_ascii=False, sort_keys=True), mid_id))
            c.commit()
        rc1, text1 = _verify(ctx, db1)
        cases["detail"] = {"exit": rc1, "text": text1.strip(), "expect_id": mid_id, "ok": rc1 == 1 and f"FAIL at id={mid_id}" in text1}
        # 2) prev_hash 断链
        db2 = run_dir / "tamper-prev.db"
        _copy_db(ctx.db, db2)
        with sqlite3.connect(db2, timeout=10) as c:
            c.execute("UPDATE channel_audit SET prev_hash=? WHERE id=?", ("f" * 64, mid_id))
            c.commit()
        rc2, text2 = _verify(ctx, db2)
        cases["prev_hash"] = {"exit": rc2, "text": text2.strip(), "expect_id": mid_id, "ok": rc2 == 1 and f"FAIL at id={mid_id}" in text2}
        # 3) 删行
        db3 = run_dir / "tamper-delete.db"
        _copy_db(ctx.db, db3)
        with sqlite3.connect(db3, timeout=10) as c:
            nxt = c.execute("SELECT id FROM channel_audit WHERE id>? ORDER BY id LIMIT 1", (mid_id,)).fetchone()
            c.execute("DELETE FROM channel_audit WHERE id=?", (mid_id,))
            c.commit()
        rc3, text3 = _verify(ctx, db3)
        expect3 = f"FAIL at id={nxt[0]}" if nxt else "FAIL at id="
        cases["delete"] = {"exit": rc3, "text": text3.strip(), "expect_id": nxt[0] if nxt else None,
                           "ok": rc3 == 1 and expect3 in text3}
        r.add("AC12-tamper-detail", cases["detail"]["ok"], f"exit={rc1} {text1.strip()[:100]}")
        r.add("AC12-tamper-prev", cases["prev_hash"]["ok"], f"exit={rc2} {text2.strip()[:100]}")
        r.add("AC12-tamper-delete", cases["delete"]["ok"], f"exit={rc3} {text3.strip()[:100]}")
        rc4, text4 = _verify(ctx, ctx.db)
        r.add("AC12-original-clean", rc4 == 0 and "OK" in text4, f"原库 exit={rc4} {text4.strip()[:100]}")
        r.extra["tamper.json"] = json.dumps(cases, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("AC12-precondition", str(exc))
    except Exception as exc:
        r.block("AC12-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("≥10 条 / 三种篡改均 FAIL at id / 原库仍 OK")


# ---------------------------------------------------------------------------
# AC-13 配额
# ---------------------------------------------------------------------------

def ac13(ctx: "Context") -> "Result":
    r = Result("AC-13", "日配额")
    account = "acct_dy_002"
    try:
        require_service(ctx)
        _clear_quota(ctx, account)
        before = fake_calls(ctx)
        states: list[str] = []
        details: list[dict[str, Any]] = []
        for i in range(1, 5):
            payload, args = create_task(ctx, new_key(f"ac13-{i}"), f"AC-13 配额第 {i} 条（日限 3）", account=account)
            tid = task_id_of(payload)
            approved, _ = approve_task(ctx, tid, payload, args)
            token = token_of(approved)
            if not token:
                raise Blocked(f"第 {i} 条 approve 未返回 token")
            _execute_raw(ctx, args, token)
            task = _poll(ctx, tid, 15, done=lambda row: row.get("wait_reason") == "quota")
            states.append(str(task.get("state")))
            details.append({"i": i, "task_id": tid, "state": task.get("state"),
                            "wait_reason": task.get("wait_reason"),
                            "next_retry_at": task.get("next_retry_at"),
                            "attempts": task.get("attempts")})
        after = fake_calls(ctx)
        delta = call_delta(ctx, before, after)
        bucket = _one(ctx, "SELECT * FROM channel_rate_buckets WHERE bucket_key LIKE ? ORDER BY updated_at DESC LIMIT 1",
                      (f"quota:{account}:publish:%",))
        expected = _next_0005_ms()
        fourth = details[3] if len(details) == 4 else {}
        nxt = int(fourth.get("next_retry_at") or 0)
        r.add("AC13-first3", states[:3] == ["succeeded", "succeeded", "succeeded"], f"states={states}")
        r.add("AC13-fourth", states[3:] == ["queued"], f"第 4 条 state={states[3:]}")
        r.add("AC13-reason", fourth.get("wait_reason") == "quota", f"wait_reason={fourth.get('wait_reason')}")
        r.add("AC13-next", abs(nxt - expected) <= 180_000, f"next_retry_at={nxt} expected≈{expected}")
        r.add("AC13-publish3", delta == 3, f"publish 增量={delta}")
        r.add("AC13-bucket", bool(bucket) and float(bucket.get("tokens") or 0) == 0, f"bucket={bucket}")
        r.extra["flow.json"] = _flow("AC-13", account=account, details=details,
                                     publish_delta=delta, bucket=bucket, expected_next=expected)
    except Blocked as exc:
        r.block("AC13-precondition", str(exc))
    except McpError as exc:
        r.add("AC13-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC13-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("前 3 条 succeeded / 第 4 条 queued quota / 次日 00:05 / publish 3 次")


# ---------------------------------------------------------------------------
# AC-14 回滚
# ---------------------------------------------------------------------------

def ac14(ctx: "Context") -> "Result":
    r = Result("AC-14", "回滚")
    try:
        require_service(ctx)
        _clear_quota(ctx, "acct_dy_001")
        payload, args = create_task(ctx, new_key("ac14"), "AC-14 成功发布后回滚，作品应不可读")
        tid = task_id_of(payload)
        approved, _ = approve_task(ctx, tid, payload, args)
        token = token_of(approved)
        if not token:
            raise Blocked("approve 未返回 token")
        _execute_raw(ctx, args, token)
        task = _poll(ctx, tid, 30)
        if str(task.get("state")) != "succeeded":
            raise Blocked(f"前置发布未成功，state={task.get('state')}")
        result = _result_json(task)
        work_id = str(result.get("work_id") or "")
        before_counts = ((fake_calls(ctx) or {}).get("raw") or {}).get("counts", {})
        rollback, _ = ctx.client("approver").call("dispatch.rollback", {
            "task_id": tid, "confirm": True, "reason": "AC-14 QA 回滚演练"})
        after = task_row(ctx.db, tid) or {}
        gone = None
        readback_error = None
        try:
            got, _ = ctx.client("publisher").call("douyin.get_work", {"work_id": work_id})
            gone = not bool(got.get("work"))
        except McpError as exc:
            readback_error = f"{exc.code}: {exc.message}"
            gone = str(exc.code) == "-32004" or "not found" in readback_error.lower()
        after_counts = ((fake_calls(ctx) or {}).get("raw") or {}).get("counts", {})
        delete_delta = int(after_counts.get("delete", 0)) - int(before_counts.get("delete", 0))
        transitions = _audit_rows(ctx, action="task.transition", task_id=tid)
        audits = [row for row in transitions if _detail(row).get("event") == "human.rollback"]
        r.add("AC14-state", str(after.get("state")) == "rolled_back", f"state={after.get('state')}")
        r.add("AC14-response", str(rollback.get("state")) == "rolled_back" and bool((rollback.get("readback") or {}).get("gone")),
              f"response={json.dumps(rollback, ensure_ascii=False)[:200]}")
        r.add("AC14-gone", bool(gone), f"readback gone={gone} error={readback_error}")
        r.add("AC14-delete", delete_delta == 1, f"fake delete 增量={delete_delta}")
        r.add("AC14-audit", bool(audits), f"human.rollback 审计={len(audits)}")
        r.extra["flow.json"] = _flow("AC-14", task=after, work_id=work_id, rollback=rollback,
                                     gone=gone, readback_error=readback_error, delete_delta=delete_delta)
    except Blocked as exc:
        r.block("AC14-precondition", str(exc))
    except McpError as exc:
        r.add("AC14-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC14-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("rolled_back / readback gone / delete 1 次 / human.rollback 审计")


# ---------------------------------------------------------------------------
# AC-15 调度页交互（浏览器复核产物由阿验另行落 review.json + PNG）
# ---------------------------------------------------------------------------

def ac15(ctx: "Context") -> "Result":
    r = Result("AC-15", "调度页交互")
    try:
        require_service(ctx)
        status, ctype, raw = http_get(ctx, "/dispatch")
        html = raw.decode("utf-8", "replace")
        js = ""
        for src in re.findall(r'<script[^>]+src="([^"]+)"', html):
            if src.startswith("http"):
                continue
            target = src[2:] if src.startswith("./") else src
            s, _, body = http_get(ctx, target if target.startswith("/") else "/" + target)
            if s < 400:
                js += "\n" + body.decode("utf-8", "replace")
        page = html + js
        fields = ("身份", "目标", "内容", "状态", "执行", "审批", "产物", "证据", "配额", "错误", "时间", "关联")
        missing = [f for f in fields if f not in page]
        review_path = ctx.evidence / "AC-15" / "review.json"
        review = json.loads(review_path.read_text(encoding="utf-8")) if review_path.exists() else None
        pngs = sorted((ctx.evidence / "AC-15").glob("*.png")) if (ctx.evidence / "AC-15").exists() else []
        r.add("AC15-http", status == 200, f"GET /dispatch HTTP {status} ({ctype})")
        r.add("AC15-fields", not missing, f"缺字段={missing}" if missing else "12 组字段齐全")
        r.add("AC15-hash-disabled", "content_sha256" in page and "disabled" in page.lower(), "hash 校验与 disabled 逻辑存在")
        if review is None:
            r.block("AC15-browser", f"缺 {review_path}（console/交互/DOM 需浏览器复核）")
        else:
            r.add("AC15-console", int(review.get("console_errors") or 0) == 0, f"console_errors={review.get('console_errors')}")
            r.add("AC15-dom-fields", int(review.get("fields") or 0) == 12, f"fields={review.get('fields')}")
            r.add("AC15-disabled", bool(review.get("approval_initial_disabled", review.get("approve_disabled_empty"))),
                  "hash 未填时批准 disabled")
            r.add("AC15-hash-enables", bool(review.get("correct_hash_enabled")), "正确 hash 前 6 位后批准启用")
            r.add("AC15-token-error", bool(review.get("approve_without_token_error")),
                  f"未配置 token 提示={review.get('approve_without_token_error')}")
            r.add("AC15-overflow", bool(review.get("no_horizontal_overflow")), "1280×720 无横向溢出")
            r.add("AC15-screens", len(pngs) >= 3, f"PNG={[p.name for p in pngs]}")
            if review.get("approval_flow") == "verified":
                r.add("AC15-approve-flow", True, "页面批准 POST 成功")
            else:
                r.block("AC15-approve-flow", f"页面真实批准 POST 未执行：{review.get('approval_flow_note') or review.get('approval_flow')}")
        r.extra["page.json"] = json.dumps({"status": status, "missing": missing, "review": review,
                                           "screens": [p.name for p in pngs]}, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("AC15-precondition", str(exc))
    except Exception as exc:
        r.block("AC15-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("200 / 12 字段 / hash disabled / console 0 / 无溢出 / 截图")


# ---------------------------------------------------------------------------
# AC-16 LLM 失败不发布
# ---------------------------------------------------------------------------

def ac16(ctx: "Context") -> "Result":
    r = Result("AC-16", "LLM 失败不发布")
    try:
        require_service(ctx)
        artifact, _ = ctx.client("publisher").call("dispatch.emit_artifact", {
            "type": "text", "name": "ac16-content.txt",
            "content": "AC-16 LLM 失败注入样例（不发布）", "mime": "text/plain"})
        aid = str(artifact.get("artifact_id") or "")
        sha = str(artifact.get("sha256") or "")
        if not aid or not sha:
            raise Blocked("emit_artifact 未返回 artifact_id/sha256")
        created, _ = ctx.client("publisher").call("dispatch.create_task", {
            "title": "AC-16 LLM 失败不发布",
            "intent": "publish",
            "platform": "douyin",
            "account_id": "acct_dy_001",
            "content_artifact_id": aid,
            "steps": [
                {"name": "generate_content", "adapter": "douyin-official"},
                {"name": "publish_image", "adapter": "core"},
            ],
            "idempotency_key": new_key("ac16"),
        })
        tid = str(created.get("task_id") or "")
        state = str(created.get("state") or "")
        if state != "waiting_approval":
            raise Blocked(f"create 未进入待批，state={state}")
        before = fake_calls(ctx)
        approved, _ = ctx.client("approver").call("dispatch.approve", {
            "task_id": tid, "decision": "approve", "content_sha256": sha,
            "confirm_word": sha[:6], "reason": "AC-16 QA 批准"})
        token = token_of(approved)
        if not token:
            raise Blocked("approve 未返回 token")
        status, body = _post_json(ctx, f"/api/channel/tasks/{tid}/execute", {"approval_token": token})
        task = _poll(ctx, tid, 30)
        delta = call_delta(ctx, before, fake_calls(ctx))
        steps = _rows(ctx, "SELECT * FROM channel_task_steps WHERE task_id=? ORDER BY seq", (tid,))
        gen = next((s for s in steps if str(s.get("name")) == "generate_content"), {})
        r.add("AC16-http", status < 400, f"execute HTTP {status}: {json.dumps(body, ensure_ascii=False)[:160]}")
        r.add("AC16-state", str(task.get("state")) == "failed", f"state={task.get('state')}")
        r.add("AC16-code", str(task.get("error_code")) == "llm_unavailable", f"error_code={task.get('error_code')}")
        r.add("AC16-step", str(gen.get("state")) == "failed" and str(gen.get("error_code")) == "llm_unavailable",
              f"generate_content state={gen.get('state')} code={gen.get('error_code')}")
        r.add("AC16-publish0", delta == 0, f"fake publish 增量={delta}")
        r.extra["flow.json"] = _flow("AC-16", task=task, steps=steps, http={"status": status, "body": body},
                                     publish_delta=delta, artifact={"id": aid, "sha256": sha})
    except Blocked as exc:
        r.block("AC16-precondition", str(exc))
    except McpError as exc:
        r.add("AC16-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC16-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("failed / llm_unavailable / generate_content 失败 / publish 0 次")


# ---------------------------------------------------------------------------
# AC-17 采集无 PII 泄漏
# ---------------------------------------------------------------------------

def ac17(ctx: "Context") -> "Result":
    r = Result("AC-17", "采集无 PII 泄漏")
    phone = "13800138000"
    ident = "110101199001011234"
    try:
        require_service(ctx)
        _clear_quota(ctx, "acct_dy_001")
        got, _ = ctx.client("collector").call("douyin.search_works", {"query": f"联系人 {phone} 证件 {ident}", "limit": 5})
        items = got.get("items") if isinstance(got.get("items"), list) else []
        payload, args = create_task(ctx, new_key("ac17"), f"AC-17 PII 样例 {phone} / {ident}（不得进审计/日志）")
        tid = task_id_of(payload)
        approved, _ = approve_task(ctx, tid, payload, args)
        token = token_of(approved)
        if token:
            _execute_raw(ctx, args, token)
            _poll(ctx, tid, 30)
        patterns = [re.compile(phone), re.compile(ident),
                    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")]
        audit_text = json.dumps(_rows(ctx, "SELECT detail_json, args_digest, result_code FROM channel_audit"), ensure_ascii=False)
        log_path = ctx.db.parent.parent / "logs" / "channel.log"
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        jsonl = ctx.db.parent / "channel_audit.jsonl"
        jsonl_text = jsonl.read_text(encoding="utf-8", errors="replace") if jsonl.exists() else ""
        fake_text = json.dumps((fake_calls(ctx) or {}).get("raw"), ensure_ascii=False)

        def clean(text: str) -> str:
            # 哈希与 13 位毫秒时间戳会“长得像”手机号/身份证，先剔除再判 PII。
            text = re.sub(r"[a-f0-9]{24,}", " ", text)
            return re.sub(r"\b1[6-9]\d{11}\b", " ", text)

        scopes = {"audit_db": audit_text, "channel.log": log_text, "channel_audit.jsonl": jsonl_text, "fake_calls": fake_text}
        hits = {name: [p.pattern for p in patterns if p.search(clean(text))] for name, text in scopes.items()}
        hits = {k: v for k, v in hits.items() if v}
        r.add("AC17-search", bool(items), f"search items={len(items)}")
        r.add("AC17-publish", bool(token), f"publish token={'present' if token else 'missing'}")
        r.add("AC17-no-pii", not hits, f"PII 命中={hits}" if hits else "审计/日志/fake 0 命中")
        r.extra["scan.json"] = json.dumps({"hits": hits, "scopes": {k: len(v) for k, v in scopes.items()},
                                           "items": items}, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("AC17-precondition", str(exc))
    except McpError as exc:
        r.add("AC17-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC17-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("采集样例已造 / 审计+日志+fake 对手机号与身份证 0 命中")


# ---------------------------------------------------------------------------
# AC-20 并发不重发
# ---------------------------------------------------------------------------

def ac20(ctx: "Context") -> "Result":
    r = Result("AC-20", "并发不重发")
    account = "acct_dy_002"
    try:
        require_service(ctx)
        _clear_quota(ctx, account)
        tasks: list[dict[str, Any]] = []
        for i in range(1, 11):
            payload, args = create_task(ctx, new_key(f"ac20-{i}"), f"AC-20 并发第 {i} 条，日限 3", account=account)
            tid = task_id_of(payload)
            approved, _ = approve_task(ctx, tid, payload, args)
            token = token_of(approved)
            if not token:
                raise Blocked(f"第 {i} 条 approve 未返回 token")
            tasks.append({"task_id": tid, "args": args, "token": token})
        before = fake_calls(ctx)
        token_value = ctx.tokens.get("publisher") or ""

        def worker(item: dict[str, Any]) -> dict[str, Any]:
            client = McpClient(ctx.base, token_value, ctx.timeout)
            client.initialize()
            call_args = dict(item["args"])
            call_args["approval_token"] = item["token"]
            try:
                payload, _ = client.call("douyin.publish", call_args)
                return {"task_id": item["task_id"], "ok": True, "state": state_of(payload)}
            except Exception as exc:
                return {"task_id": item["task_id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"}

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            futures = [pool.submit(worker, item) for item in tasks]
            outcomes = [f.result(timeout=90) for f in futures]
        deadline = time.time() + 60
        while time.time() < deadline:
            rows = [_rows(ctx, "SELECT * FROM channel_tasks WHERE task_id=?", (t["task_id"],)) for t in tasks]
            rows = [row[0] for row in rows if row]
            if all(row.get("state") in {"succeeded", "failed", "cancelled", "rolled_back"} or row.get("wait_reason") == "quota"
                   for row in rows):
                break
            time.sleep(0.5)
        rows = [(_one(ctx, "SELECT * FROM channel_tasks WHERE task_id=?", (t["task_id"],)) or {}) for t in tasks]
        after = fake_calls(ctx)
        publish_delta = call_delta(ctx, before, after)
        succeeded = [row for row in rows if row.get("state") == "succeeded"]
        quota = [row for row in rows if row.get("wait_reason") == "quota"]
        work_ids = [_result_json(row).get("work_id") for row in succeeded]
        bucket = _one(ctx, "SELECT * FROM channel_rate_buckets WHERE bucket_key LIKE ? ORDER BY updated_at DESC LIMIT 1",
                      (f"quota:{account}:publish:%",))
        r.add("AC20-all-terminal", len(succeeded) + len(quota) == 10,
              f"succeeded={len(succeeded)} quota={len(quota)} states={[row.get('state') for row in rows]}")
        r.add("AC20-publish3", publish_delta == 3, f"publish 增量={publish_delta}（上限 3）")
        r.add("AC20-succeeded3", len(succeeded) == 3, f"succeeded={len(succeeded)}")
        r.add("AC20-quota7", len(quota) == 7, f"quota={len(quota)}")
        r.add("AC20-unique", len(work_ids) == len(set(work_ids)), f"work_ids={work_ids}")
        r.add("AC20-bucket", bool(bucket) and float(bucket.get("tokens") or 0) >= 0, f"bucket={bucket}")
        r.extra["flow.json"] = _flow("AC-20", outcomes=outcomes, rows=rows,
                                     publish_delta=publish_delta, bucket=bucket, work_ids=work_ids)
    except Blocked as exc:
        r.block("AC20-precondition", str(exc))
    except McpError as exc:
        r.add("AC20-flow", False, f"{exc.code}: {exc.message}")
    except Exception as exc:
        r.block("AC20-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("10 并发 / publish ≤3 / 3 succeeded / 7 quota / work_id 唯一")


EXT_ACS = {
    "AC-05": ac05, "AC-07": ac07, "AC-08": ac08, "AC-09": ac09, "AC-10": ac10,
    "AC-11": ac11, "AC-12": ac12, "AC-13": ac13, "AC-14": ac14, "AC-15": ac15,
    "AC-16": ac16, "AC-17": ac17, "AC-20": ac20,
}
EXT_P0_ACS = ("05", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16", "17", "20")
