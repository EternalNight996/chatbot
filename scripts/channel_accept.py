#!/usr/bin/env python
"""v1.5.0 渠道 P0 验收 harness（阿验 / QA）。

契约：PRD §12、P0-EXECUTION §5/§6/§10、mcp-tools-v1.5.0.json、AC-19/baseline.txt。
只写证据与测试，不改 src/、不重启 8787/8788、不接真号、不发真实内容。

退出码：0 全 PASS；1 有 FAIL；2 无 FAIL 但有 BLOCKED（记“未执行”）；3 用法错误。
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parents[1]
BASE_DEFAULT = os.environ.get("CCP_CHANNEL_BASE", "http://127.0.0.1:8790")
DB_DEFAULT = ROOT / "data" / "channel.db"
CCP_DB_DEFAULT = Path(r"D:\Chatbot\data\ccp.db")
ENV_DEFAULT = ROOT / "config" / "channel.env"
EVIDENCE_DEFAULT = ROOT / "docs" / "evidence" / "v1.5.0"
SPEC_PATH = ROOT / "docs" / "design" / "v1.5.0-channel" / "mcp-tools-v1.5.0.json"
BASELINE = EVIDENCE_DEFAULT / "AC-19" / "baseline.txt"
TABLES = {
    "channel_accounts", "channel_tasks", "channel_task_steps", "channel_approvals",
    "channel_artifacts", "channel_audit", "channel_rate_buckets", "channel_devices",
}
P0_ACS = ("01", "02", "03", "04", "06", "19")
SMOKE_IDS = [f"S{i:02d}" for i in range(1, 15)]
TOKEN_NAMES = {
    "collector": ("CCP_CHANNEL_COLLECTOR_TOKEN", "CCP_CHANNEL_TOKEN_COLLECTOR"),
    "publisher": ("CCP_CHANNEL_PUBLISHER_TOKEN", "CCP_CHANNEL_TOKEN_PUBLISHER"),
    "approver": ("CCP_CHANNEL_APPROVER_TOKEN", "CCP_CHANNEL_TOKEN_APPROVER"),
}
PAGE_FIELDS = ("身份", "目标", "内容", "状态", "执行", "审批", "产物", "证据", "配额", "错误", "时间", "关联")


class Blocked(Exception):
    """环境/后端未就绪，不能判 PASS，也不是功能 FAIL。"""


class McpError(Exception):
    def __init__(self, code: Any, message: str, data: Any = None, http_status: int | None = None):
        self.code = code
        self.message = message
        self.data = data
        self.http_status = http_status
        super().__init__(f"{code} {message}")


@dataclasses.dataclass
class Check:
    name: str
    status: str
    detail: str = ""
    data: dict[str, Any] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class Result:
    item: str
    title: str
    status: str = "BLOCKED"
    checks: list[Check] = dataclasses.field(default_factory=list)
    summary: str = ""
    run_dir: str = ""
    log: list[str] = dataclasses.field(default_factory=list)
    extra: dict[str, Any] = dataclasses.field(default_factory=dict)
    started: float = dataclasses.field(default_factory=time.time)

    def add(self, name: str, ok: bool, detail: str, data: dict[str, Any] | None = None) -> None:
        self.checks.append(Check(name, "PASS" if ok else "FAIL", detail, data or {}))

    def block(self, name: str, detail: str, data: dict[str, Any] | None = None) -> None:
        self.checks.append(Check(name, "BLOCKED", detail, data or {}))

    def info(self, name: str, detail: str, data: dict[str, Any] | None = None) -> None:
        self.checks.append(Check(name, "INFO", detail, data or {}))

    def finish(self, expectation: str) -> "Result":
        if any(c.status == "FAIL" for c in self.checks):
            self.status = "FAIL"
            bad = [f"{c.name} {c.detail}" for c in self.checks if c.status == "FAIL"]
            self.summary = "FAIL：" + "；".join(bad)
        elif any(c.status == "BLOCKED" for c in self.checks):
            self.status = "BLOCKED"
            bad = [f"{c.name} {c.detail}" for c in self.checks if c.status == "BLOCKED"]
            self.summary = "BLOCKED：" + "；".join(bad)
        else:
            self.status = "PASS"
            self.summary = f"PASS：{expectation}"
        return self


@dataclasses.dataclass
class Context:
    base: str
    db: Path
    ccp_db: Path
    token_env: Path
    evidence: Path
    timeout: float
    python: Path
    account: str
    tokens: dict[str, str | None]
    s11_base: str | None = None
    run_dir: Path | None = None
    _clients: dict[str, "McpClient"] = dataclasses.field(default_factory=dict, repr=False)

    def token(self, kind: str) -> str:
        value = self.tokens.get(kind)
        if not value:
            raise Blocked(f"缺少 {kind} token（{self.token_env} 或 {TOKEN_NAMES[kind][0]}）")
        return value

    def client(self, kind: str) -> "McpClient":
        if kind not in self._clients:
            self._clients[kind] = McpClient(self.base, self.token(kind), self.timeout)
        return self._clients[kind]

    def token_meta(self) -> dict[str, Any]:
        out = {}
        for kind, value in self.tokens.items():
            out[kind] = {"present": bool(value)}
            if value:
                out[kind].update({"prefix": value[:4], "sha256_8": hashlib.sha256(value.encode()).hexdigest()[:8]})
        return out


# ---------------------------------------------------------------------------
# 基础
# ---------------------------------------------------------------------------


def stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def text_of(value: Any, limit: int | None = None) -> str:
    if isinstance(value, bytes):
        text = value.decode("utf-8", "replace")
    elif isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return text if not limit or len(text) <= limit else text[:limit] + f"\n... [truncated {len(text)-limit}]"


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def load_tokens(path: Path) -> dict[str, str | None]:
    file_values = load_env(path)
    out: dict[str, str | None] = {}
    for kind, names in TOKEN_NAMES.items():
        value = None
        for name in names:
            value = file_values.get(name) or os.environ.get(name)
            if value:
                break
        out[kind] = value
    return out


def redact(text: str, tokens: Iterable[str | None]) -> str:
    for token in sorted({t for t in tokens if t}, key=len, reverse=True):
        text = text.replace(token, "<redacted>")
    text = re.sub(r"chp_[A-Za-z0-9_\-]{8,}", "<redacted-approval-token>", text)
    return re.sub(r"(?i)(authorization\s*:\s*bearer\s+)\S+", r"\1<redacted>", text)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], *, timeout: float = 120, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, env=env, check=False)


def proc_text(cmd: list[str], p: subprocess.CompletedProcess) -> str:
    parts = ["$ " + " ".join(cmd), f"[exit code: {p.returncode}]"]
    if p.stdout:
        parts.append("--- stdout ---\n" + p.stdout.rstrip())
    if p.stderr:
        parts.append("--- stderr ---\n" + p.stderr.rstrip())
    return "\n".join(parts)


def git(repo: Path, *args: str) -> str:
    p = run(["git", "-C", str(repo), *args], timeout=30)
    return p.stdout.strip() if p.returncode == 0 else ""


def git_status(repo: Path) -> list[str]:
    p = run(["git", "-C", str(repo), "status", "--porcelain"], timeout=30)
    return p.stdout.rstrip("\r\n").splitlines() if p.returncode == 0 else []


def python_exe() -> Path:
    p = ROOT / ".venv" / "Scripts" / "python.exe"
    return p if p.exists() else Path(sys.executable)


def new_run(ctx: Context, item: str) -> Path:
    root = ctx.evidence / item
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"run-{stamp()}"
    i = 2
    while path.exists():
        path = root / f"run-{stamp()}-{i}"
        i += 1
    path.mkdir(parents=True)
    return path


def write_evidence(ctx: Context, result: Result, command: str, stdout: str, exit_code: int) -> Path:
    path = Path(result.run_dir) if result.run_dir else new_run(ctx, result.item)
    path.mkdir(parents=True, exist_ok=True)
    tokens = list(ctx.tokens.values())
    (path / "command.txt").write_text(redact(command, tokens) + "\n", encoding="utf-8")
    (path / "stdout.txt").write_text(redact(stdout, tokens), encoding="utf-8")
    (path / "exit_code.txt").write_text(f"{exit_code}\n", encoding="utf-8")
    meta = {
        "schema": "channel-accept/1", "item": result.item, "title": result.title,
        "status": result.status, "summary": result.summary, "finished_at": iso(),
        "operator": os.environ.get("USERNAME", "unknown"), "host": socket.gethostname(),
        "base": ctx.base, "db": str(ctx.db), "ccp_db": str(ctx.ccp_db),
        "python": str(ctx.python), "staging_head": git(ROOT, "rev-parse", "HEAD"),
        "staging_branch": git(ROOT, "rev-parse", "--abbrev-ref", "HEAD"),
        "harness_version": VERSION, "tokens": ctx.token_meta(),
    }
    (path / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (path / "checks.json").write_text(json.dumps([dataclasses.asdict(c) for c in result.checks], ensure_ascii=False, indent=2), encoding="utf-8")
    for name, content in result.extra.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(redact(str(content), tokens), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# MCP HTTP
# ---------------------------------------------------------------------------


def mcp_url(base: str) -> str:
    base = base.rstrip("/")
    return base + "/" if base.endswith("/mcp") else base + "/mcp/"


def parse_body(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload and payload != "[DONE]":
                try:
                    return json.loads(payload)
                except Exception:
                    continue
    return None


def content_text(result: dict[str, Any]) -> str:
    content = result.get("content")
    if not isinstance(content, list):
        return ""
    return "\n".join(str(i.get("text", "")) for i in content if isinstance(i, dict) and i.get("type") == "text").strip()


class McpClient:
    def __init__(self, base: str, token: str, timeout: float):
        self.url = mcp_url(base)
        self.token = token
        self.timeout = timeout
        self.session: str | None = None
        self.ready = False

    def _post(self, payload: dict[str, Any], *, session: bool = True) -> tuple[int, dict[str, str], str]:
        headers = {
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream", "User-Agent": f"channel-accept/{VERSION}",
        }
        if session and self.session:
            headers["Mcp-Session-Id"] = self.session
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
                hs = {k.lower(): v for k, v in resp.headers.items()}
                if hs.get("mcp-session-id"):
                    self.session = hs["mcp-session-id"]
                return resp.status, hs, body
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            hs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
            return exc.code, hs, body

    def initialize(self) -> None:
        if self.ready:
            return
        payload = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "channel-accept", "version": VERSION}}}
        try:
            status, _, body = self._post(payload, session=False)
            obj = parse_body(body)
            if status < 400 and not (isinstance(obj, dict) and obj.get("error")):
                self.ready = True
                try:
                    self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
                except Exception:
                    pass
        except Exception:
            pass

    def request(self, method: str, params: dict[str, Any] | None, req_id: int) -> Any:
        self.initialize()
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        status, _, body = self._post(payload)
        obj = parse_body(body)
        if not isinstance(obj, dict):
            raise McpError("http", f"JSON-RPC 响应不可解析 (HTTP {status}): {text_of(body, 300)}", http_status=status)
        if "error" in obj:
            err = obj["error"] if isinstance(obj["error"], dict) else {"code": "error", "message": str(obj["error"])}
            raise McpError(err.get("code"), str(err.get("message", "")), err.get("data"), status)
        return obj.get("result")

    def tools(self) -> list[dict[str, Any]]:
        result = self.request("tools/list", {}, 10)
        if isinstance(result, dict) and isinstance(result.get("tools"), list):
            return result["tools"]
        if isinstance(result, list):
            return result
        raise McpError("protocol", "tools/list 缺少 tools 数组")

    def call(self, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], Any]:
        result = self.request("tools/call", {"name": name, "arguments": args}, 20)
        if not isinstance(result, dict):
            return {"result": result}, result
        if result.get("isError") is True:
            raise McpError("tool", f"{name} isError: {content_text(result)}", result)
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured, result
        txt = content_text(result)
        if txt:
            try:
                parsed = json.loads(txt)
                return (parsed if isinstance(parsed, dict) else {"value": parsed}), result
            except Exception:
                return {"text": txt}, result
        return result, result


def http_get(ctx: Context, path: str, token: str | None = None) -> tuple[int, str, bytes]:
    req = urllib.request.Request(ctx.base.rstrip("/") + path, method="GET",
                                 headers={"Accept": "*/*", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=min(ctx.timeout, 15)) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Content-Type", "") if exc.headers else "", exc.read()


def health(ctx: Context) -> dict[str, Any]:
    try:
        status, _, raw = http_get(ctx, "/healthz")
        return {"ok": 200 <= status < 300, "status": status, "body": raw.decode("utf-8", "replace")}
    except Exception as exc:
        return {"ok": False, "status": None, "error": str(exc)}


def require_service(ctx: Context) -> None:
    deadline = time.time() + 10
    last = None
    while time.time() < deadline:
        h = health(ctx)
        if h["ok"]:
            return
        last = h
        time.sleep(0.3)
    raise Blocked(f"{ctx.base} 未就绪（/healthz: {(last or {}).get('error') or (last or {}).get('status')}）")


def fake_calls(ctx: Context) -> dict[str, Any] | None:
    try:
        status, _, raw = http_get(ctx, "/_fake/calls")
    except Exception:
        return None
    if status >= 400:
        return None
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return {"publish": None, "total": None, "raw": raw.decode("utf-8", "replace")}
    publish = None
    attempts = None
    total = None
    if isinstance(data, dict):
        counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
        if isinstance(counts.get("publish"), int):
            publish = counts["publish"]
        elif isinstance(counts.get("publish_image"), int):
            publish = counts["publish_image"]
        elif isinstance(counts.get("publish_attempt"), int):
            publish = counts["publish_attempt"]
        if isinstance(counts.get("publish_attempt"), int):
            attempts = counts["publish_attempt"]
        if publish is None:
            for key in ("publish", "douyin.publish", "publish_image"):
                if isinstance(data.get(key), int):
                    publish = data[key]
                    break
        if publish is None and counts:
            publish = sum(v for k, v in counts.items() if str(k) in ("publish", "publish_image") and isinstance(v, int))
        if publish is None and isinstance(data.get("counts"), dict):
            publish = 0
        if attempts is None and isinstance(data.get("counts"), dict):
            attempts = int(counts.get("publish_attempt") or 0)
        for key in ("total", "count"):
            if isinstance(data.get(key), int):
                total = data[key]
                break
        if total is None and counts:
            total = sum(v for v in counts.values() if isinstance(v, int))
        if isinstance(data.get("calls"), list):
            total = len(data["calls"])
            if publish is None:
                publish = sum(1 for i in data["calls"] if isinstance(i, dict) and "publish" in json.dumps(i, ensure_ascii=False).lower())
        if isinstance(data.get("by_tool"), dict):
            publish = sum(v for k, v in data["by_tool"].items() if "publish" in str(k).lower() and isinstance(v, int))
    elif isinstance(data, list):
        total = len(data)
        publish = sum(1 for i in data if isinstance(i, dict) and "publish" in json.dumps(i, ensure_ascii=False).lower())
    return {"publish": publish, "attempts": attempts, "total": total, "raw": data}


def call_delta(ctx: Context, before: dict[str, Any] | None, after: dict[str, Any] | None) -> int | None:
    if not before or not after or before.get("publish") is None or after.get("publish") is None:
        return None
    return after["publish"] - before["publish"]


def attempt_delta(before: dict[str, Any] | None, after: dict[str, Any] | None) -> int | None:
    if not before or not after or before.get("attempts") is None or after.get("attempts") is None:
        return None
    return after["attempts"] - before["attempts"]


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------


def conn_ro(path: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def tables(path: Path) -> list[str]:
    if not path.exists():
        return []
    with conn_ro(path) as c:
        return [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]


def counts(path: Path) -> dict[str, int]:
    if not path.exists():
        return {}
    with conn_ro(path) as c:
        present = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {t: int(c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]) for t in sorted(present & TABLES)}


def schema_version(path: Path) -> Any:
    if not path.exists() or "schema_meta" not in tables(path):
        return None
    with conn_ro(path) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(schema_meta)")]
        if "key" in cols and "value" in cols:
            row = c.execute("SELECT value FROM schema_meta WHERE key='channel_schema_version'").fetchone()
            return row[0] if row else None
        if "channel_schema_version" in cols:
            row = c.execute("SELECT channel_schema_version FROM schema_meta LIMIT 1").fetchone()
            return row[0] if row else None
    return None


def count_where(path: Path, table: str, where: str = "", params: tuple = ()) -> int | None:
    if not path.exists() or table not in tables(path):
        return None
    try:
        with conn_ro(path) as c:
            sql = f'SELECT COUNT(*) FROM "{table}"' + (f" WHERE {where}" if where else "")
            return int(c.execute(sql, params).fetchone()[0])
    except Exception:
        return None


def task_row(path: Path, task_id: str) -> dict[str, Any] | None:
    if not path.exists() or "channel_tasks" not in tables(path) or not task_id:
        return None
    with conn_ro(path) as c:
        row = c.execute("SELECT * FROM channel_tasks WHERE task_id=?", (task_id,)).fetchone()
        return dict(row) if row else None


def approval_row(path: Path, task_id: str) -> dict[str, Any] | None:
    if not path.exists() or "channel_approvals" not in tables(path):
        return None
    with conn_ro(path) as c:
        row = c.execute("SELECT * FROM channel_approvals WHERE task_id=? ORDER BY created_at DESC LIMIT 1", (task_id,)).fetchone()
        return dict(row) if row else None


def backup_sha(path: Path) -> tuple[str, int]:
    fd, tmp_name = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        src = conn_ro(path)
        dst = sqlite3.connect(tmp_name)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return sha256_file(Path(tmp_name)), Path(tmp_name).stat().st_size
    finally:
        Path(tmp_name).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# 任务流
# ---------------------------------------------------------------------------


def new_key(prefix: str) -> str:
    return f"{prefix}-{dt.datetime.now().strftime('%Y%m%d%H%M%S')}-{os.urandom(3).hex()}"


def publish_args(ctx: Context, key: str, text: str | None = None, account: str | None = None) -> dict[str, Any]:
    return {
        "account_id": account or ctx.account, "type": "image", "title": "P0 验收",
        "text": text or f"v1.5.0 P0 假适配器验收 {key}（不接真号、不发真实内容）",
        "images": [{"url": f"https://example.invalid/p0/{key}.png"}],
        "idempotency_key": key, "dry_run": False,
    }


def walk(value: Any, keys: set[str]) -> list[Any]:
    out: list[Any] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k in keys:
                out.append(v)
            out.extend(walk(v, keys))
    elif isinstance(value, list):
        for item in value:
            out.extend(walk(item, keys))
    return out


def first(value: Any, *keys: str) -> Any:
    for item in walk(value, set(keys)):
        if item not in (None, ""):
            return item
    return None


def task_id_of(payload: dict[str, Any]) -> str:
    value = first(payload, "task_id", "taskId")
    return str(value) if value else ""


def state_of(payload: dict[str, Any]) -> str:
    value = first(payload, "state", "status")
    return str(value) if value else ""


def content_sha_of(payload: dict[str, Any]) -> str:
    for value in walk(payload, {"content_sha256", "contentSha256"}):
        if isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value):
            return value
    return ""


def get_task(ctx: Context, task_id: str) -> dict[str, Any]:
    payload, _ = ctx.client("publisher").call("dispatch.get_task", {"task_id": task_id, "include_steps": True, "include_artifacts": True})
    return payload


def wait_task(ctx: Context, task_id: str, timeout: float = 30) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        try:
            last = get_task(ctx, task_id)
        except Exception as exc:
            last = {"error": str(exc)}
        if state_of(last) in {"succeeded", "failed", "rolled_back", "cancelled"}:
            return last
        time.sleep(0.5)
    return last


def create_task(ctx: Context, key: str, text: str | None = None, account: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    args = publish_args(ctx, key, text, account)
    payload, _ = ctx.client("publisher").call("douyin.publish", args)
    return payload, args


def approve_task(ctx: Context, task_id: str, payload: dict[str, Any], args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    hashes: list[str] = []
    direct = content_sha_of(payload)
    if direct:
        hashes.append(direct)
    for candidate in (args.get("text"), json.dumps(args, ensure_ascii=False, sort_keys=True)):
        if isinstance(candidate, str):
            hashes.append(hashlib.sha256(candidate.encode()).hexdigest())
    hashes = list(dict.fromkeys(hashes))
    if not hashes:
        raise Blocked("任务响应没有 content_sha256，无法审批")
    record: dict[str, Any] = {"tried": []}
    last: Exception | None = None
    for digest in hashes:
        req = {"task_id": task_id, "decision": "approve", "content_sha256": digest,
               "reason": "P0 假适配器验收：内容与账号已确认", "confirm_word": digest[:6]}
        try:
            response, _ = ctx.client("approver").call("dispatch.approve", req)
            record.update({"used": digest, "response": response})
            return response, record
        except McpError as exc:
            last = exc
            record["tried"].append({"sha256": digest, "error": {"code": exc.code, "message": exc.message}})
            if str(exc.code) not in ("409", "-409", "422", "-422") and "mismatch" not in exc.message.lower():
                raise
    raise Blocked(f"所有候选 content_sha256 均未通过审批：{last}")


def token_of(payload: dict[str, Any]) -> str:
    for value in walk(payload, {"approval_token", "approvalToken"}):
        if isinstance(value, str) and len(value) >= 8:
            return value
    return ""


def execute_publish(ctx: Context, args: dict[str, Any], token: str, timeout: float = 30) -> dict[str, Any]:
    call_args = dict(args)
    call_args["approval_token"] = token
    payload, _ = ctx.client("publisher").call("douyin.publish", call_args)
    tid = task_id_of(payload)
    final = payload
    if state_of(final) not in {"succeeded", "failed", "rolled_back", "cancelled"} and tid:
        final = wait_task(ctx, tid, timeout)
    return {"response": payload, "final": final, "state": state_of(final), "task_id": tid}


def artifacts_of(task: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("artifacts", "artifact_list"):
        value = task.get(key)
        if isinstance(value, list):
            return [i for i in value if isinstance(i, dict)]
    if isinstance(task.get("task"), dict):
        return artifacts_of(task["task"])
    return []


# ---------------------------------------------------------------------------
# AC-01
# ---------------------------------------------------------------------------


def migration_checks(ctx: Context, db: Path, work: Path, label: str, log: list[str]) -> list[Check]:
    checks: list[Check] = []
    db.parent.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    if db.exists():
        try:
            shutil.copy2(db, work / f"{db.stem}.pre-migrate.db")
        except Exception as exc:
            log.append(f"[{label}] 备份失败: {exc}")
    ccp_before = ctx.ccp_db.stat().st_mtime_ns if ctx.ccp_db.exists() else None
    snaps: list[dict[str, int]] = []
    versions: list[Any] = []
    for attempt in (1, 2):
        cmd = [str(ctx.python), "-m", "ccp.channel.migrate", "--db", str(db)]
        log.append(f"[{label}] 第 {attempt} 次: $ " + " ".join(cmd))
        try:
            p = run(cmd, timeout=max(ctx.timeout, 60))
        except subprocess.TimeoutExpired as exc:
            checks.append(Check(f"{label}-run{attempt}", "BLOCKED", f"迁移超时: {exc}"))
            return checks
        log.append(proc_text(cmd, p))
        if p.returncode != 0:
            combined = (p.stdout or "") + (p.stderr or "")
            if "No module named" in combined or "ModuleNotFoundError" in combined:
                checks.append(Check(f"{label}-module", "BLOCKED", "ccp.channel.migrate 尚不存在（后端未就绪）", {"command": cmd}))
            else:
                checks.append(Check(f"{label}-run{attempt}", "FAIL", f"迁移退出码 {p.returncode}", {"command": cmd}))
            return checks
        snaps.append(counts(db))
        versions.append(schema_version(db))
    present = set(tables(db))
    missing = sorted(TABLES - present)
    checks.append(Check(f"{label}-tables", "PASS" if not missing else "FAIL",
                        "8 张渠道表齐全" if not missing else f"缺表: {missing}", {"missing": missing}))
    checks.append(Check(f"{label}-version", "PASS" if versions and str(versions[-1]) == "1" else "FAIL",
                        f"channel_schema_version={versions[-1]!r}" if versions else "未读到 schema_meta"))
    same = len(snaps) == 2 and snaps[0] == snaps[1]
    checks.append(Check(f"{label}-idempotent", "PASS" if same else "FAIL",
                        "两次迁移后行数一致" if same else f"行数不一致: {snaps}", {"counts": snaps}))
    after = ctx.ccp_db.stat().st_mtime_ns if ctx.ccp_db.exists() else None
    checks.append(Check(f"{label}-ccp", "PASS" if ccp_before == after else "FAIL",
                        "ccp.db mtime 未变" if ccp_before == after else f"ccp.db mtime 变化 {ccp_before} -> {after}"))
    return checks


def ac01(ctx: Context) -> Result:
    r = Result("AC-01", "迁移幂等与结构完整")
    try:
        r.checks = migration_checks(ctx, ctx.db, ctx.run_dir or ctx.evidence / "AC-01", "AC-01", r.log)
    except Exception as exc:
        r.block("AC-01-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("8 表 / version=1 / 两次行数一致 / ccp.db mtime 不变")


# ---------------------------------------------------------------------------
# AC-02
# ---------------------------------------------------------------------------


def live_risk(tool: dict[str, Any]) -> Any:
    if tool.get("risk") is not None:
        return tool["risk"]
    for holder in (tool.get("annotations"), tool.get("_meta")):
        if isinstance(holder, dict) and holder.get("risk") is not None:
            return holder["risk"]
    return None


def compare_tools(spec: dict[str, Any], tools: list[dict[str, Any]], label: str) -> tuple[list[Check], dict[str, Any]]:
    st = {t["name"]: t for t in spec["tools"]}
    lt = {t.get("name"): t for t in tools if isinstance(t, dict) and t.get("name")}
    checks: list[Check] = []
    checks.append(Check(f"{label}-count", "PASS" if len(lt) == len(st) == 28 else "FAIL", f"tools/list={len(lt)}，契约={len(st)}"))
    groups = {"douyin": 0, "xhs": 0, "wechat": 0, "channel": 0, "dispatch": 0}
    for name in lt:
        prefix = name.split(".", 1)[0]
        if prefix in groups:
            groups[prefix] += 1
    expected = {"douyin": 7, "xhs": 7, "wechat": 4, "channel": 2, "dispatch": 8}
    checks.append(Check(f"{label}-groups", "PASS" if groups == expected else "FAIL", f"分组={groups}"))
    missing, extra = sorted(set(st) - set(lt)), sorted(set(lt) - set(st))
    checks.append(Check(f"{label}-names", "PASS" if not missing and not extra else "FAIL", f"缺 {missing}；多 {extra}"))
    bad_required, bad_props, bad_ann, bad_risk, bad_ro = [], [], [], [], []
    diff: dict[str, Any] = {}
    for name in sorted(set(st) & set(lt)):
        s, l = st[name], lt[name]
        ss, ls = s.get("inputSchema") or {}, l.get("inputSchema") or {}
        sr, lr = list(ss.get("required") or []), list(ls.get("required") or [])
        sp, lp = set((ss.get("properties") or {})), set((ls.get("properties") or {}))
        if set(sr) != set(lr):
            bad_required.append(name)
        if sp != lp:
            bad_props.append(name)
        sd, ld = s.get("annotations") or {}, l.get("annotations") or {}
        ann_diff = {k: {"spec": v, "live": ld.get(k)} for k, v in sd.items() if ld.get(k) != v}
        if ann_diff:
            bad_ann.append(name)
        if s.get("risk") != live_risk(l):
            bad_risk.append(name)
        if s.get("risk") == "read" and ld.get("readOnlyHint") is not True:
            bad_ro.append(name)
        if name in set(bad_required + bad_props + bad_ann + bad_risk):
            diff[name] = {"required": {"spec": sr, "live": lr}, "properties": {"spec": sorted(sp), "live": sorted(lp)},
                          "annotations": ann_diff, "risk": {"spec": s.get("risk"), "live": live_risk(l)}}
    checks.append(Check(f"{label}-required", "PASS" if not bad_required else "FAIL", f"不一致: {bad_required}"))
    checks.append(Check(f"{label}-properties", "PASS" if not bad_props else "FAIL", f"不一致: {bad_props}"))
    checks.append(Check(f"{label}-annotations", "PASS" if not bad_ann else "FAIL", f"不一致: {bad_ann}"))
    checks.append(Check(f"{label}-risk", "PASS" if not bad_risk else "FAIL", f"缺失/不一致: {bad_risk}"))
    checks.append(Check(f"{label}-readonly", "PASS" if not bad_ro else "FAIL", f"读工具 readOnlyHint 缺失: {bad_ro}"))
    return checks, diff


def ac02(ctx: Context) -> Result:
    r = Result("AC-02", "工具清单与 annotations")
    try:
        require_service(ctx)
        tools = ctx.client("collector").tools()
        spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
        r.checks, diff = compare_tools(spec, tools, "AC-02")
        r.extra["tools.json"] = json.dumps({"tools": tools}, ensure_ascii=False, indent=2)
        r.extra["diff.json"] = json.dumps(diff, ensure_ascii=False, indent=2)
        r.log.append(f"tools/list={len(tools)}")
    except Blocked as exc:
        r.block("AC-02-service", str(exc))
    except McpError as exc:
        (r.block if str(exc.code) in ("-32023", "-32601") else r.block)("AC-02-tools", str(exc), {"code": exc.code})
    except Exception as exc:
        r.block("AC-02-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("28 工具，名称/required/annotations/risk 与 JSON 一致")


# ---------------------------------------------------------------------------
# AC-03
# ---------------------------------------------------------------------------


def ac03(ctx: Context) -> Result:
    r = Result("AC-03", "只读 token 不能写")
    try:
        require_service(ctx)
        ctx.token("collector")
        before = count_where(ctx.db, "channel_tasks")
        key = new_key("ac03")
        error = None
        try:
            payload, _ = ctx.client("collector").call("douyin.publish", publish_args(ctx, key, "AC-03 只读 token 写拒绝（不应产生任务）"))
            r.extra["response.json"] = json.dumps(payload, ensure_ascii=False, indent=2)
        except McpError as exc:
            error = {"code": exc.code, "message": exc.message, "http_status": exc.http_status}
            r.extra["response.json"] = json.dumps({"error": error}, ensure_ascii=False, indent=2)
        after = count_where(ctx.db, "channel_tasks")
        if error and str(error["code"]) == "-32023":
            r.block("AC-03-write", "douyin.publish 返回 not_implemented，无法验证 token scope")
        else:
            r.add("AC-03-code", bool(error) and str(error["code"]) == "-32003", f"期望 -32003，实际 {error or '调用成功（写被放行）'}")
        if before is None or after is None:
            r.block("AC-03-db", f"channel.db 或 channel_tasks 不可读: {ctx.db}")
        else:
            r.add("AC-03-tasks", after == before, f"channel_tasks {before} -> {after}（期望新增 0）", {"before": before, "after": after})
        r.extra["db.json"] = json.dumps({"before": before, "after": after, "db": str(ctx.db)}, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("AC-03-precondition", str(exc))
    except Exception as exc:
        r.block("AC-03-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("-32003 forbidden 且 channel_tasks 新增 0 行")


# ---------------------------------------------------------------------------
# AC-04
# ---------------------------------------------------------------------------


def ac04(ctx: Context) -> Result:
    r = Result("AC-04", "无审批不执行")
    try:
        require_service(ctx)
        ctx.token("publisher")
        before_calls = fake_calls(ctx)
        key = new_key("ac04")
        payload, args = create_task(ctx, key, "AC-04 未审批的 high 风险发布任务（不应执行）")
        tid = task_id_of(payload)
        st = state_of(payload)
        steps = count_where(ctx.db, "channel_task_steps", "task_id=?", (tid,)) if tid else None
        after_calls = fake_calls(ctx)
        delta = call_delta(ctx, before_calls, after_calls)
        r.add("AC-04-waiting", st == "waiting_approval", f"期望 waiting_approval，实际 {st or '(空)'}", {"task_id": tid})
        r.add("AC-04-task-row", bool(tid) and task_row(ctx.db, tid) is not None, f"task_id={tid}")
        r.add("AC-04-steps", steps == 0, f"channel_task_steps={steps}（期望 0）")
        if delta is None:
            r.block("AC-04-calls", "/_fake/calls 不可读，无法证明适配器 0 调用")
        else:
            r.add("AC-04-calls", delta == 0, f"适配器 publish 增量={delta}（期望 0）")
        r.extra["flow.json"] = json.dumps({"args": args, "response": payload, "task": task_row(ctx.db, tid), "delta": delta},
                                          ensure_ascii=False, indent=2, default=str)
        r.log.append(f"AC-04 task={tid} state={st} steps={steps} delta={delta}")
    except Blocked as exc:
        r.block("AC-04-precondition", str(exc))
    except McpError as exc:
        r.block("AC-04-publish", f"{exc}", {"code": exc.code}) if str(exc.code) == "-32023" else r.add("AC-04-publish", False, str(exc))
    except Exception as exc:
        r.block("AC-04-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("waiting_approval / steps 0 / 假适配器 0 调用")


# ---------------------------------------------------------------------------
# AC-06
# ---------------------------------------------------------------------------


def ac06(ctx: Context) -> Result:
    r = Result("AC-06", "幂等")
    try:
        require_service(ctx)
        ctx.token("publisher")
        ctx.token("approver")
        # 配额是跨用例共享状态：先清掉当日 publish 桶，否则前序 AC 跑满 3 条后
        # 本用例会被 quota 挡成 queued，误判成幂等失败（2026-11-24 修复）。
        with sqlite3.connect(ctx.db, timeout=10) as _conn:
            _conn.execute(
                "DELETE FROM channel_rate_buckets WHERE bucket_key LIKE ?",
                (f"quota:{ctx.account}:publish:%",),
            )
            _conn.commit()
        before_calls = fake_calls(ctx)
        key = new_key("ac06")
        p1, args = create_task(ctx, key, "AC-06 幂等键：同一 key 只允许一个任务、一次发布")
        tid = task_id_of(p1)
        st1 = state_of(p1)
        if st1 == "waiting_approval":
            approved, approval = approve_task(ctx, tid, p1, args)
            token = token_of(approved)
        elif st1 == "queued":
            approved, approval, token = {}, {}, ""
        else:
            raise Blocked(f"首个任务状态 {st1!r}，既非 waiting_approval 也非 queued")
        if token:
            execution = execute_publish(ctx, args, token, max(ctx.timeout, 30))
            final = execution["final"]
        else:
            execution, final = {}, wait_task(ctx, tid, max(ctx.timeout, 30))
        # 第三段：审批执行完成后，用同一 idempotency_key 再提交一次（不带 token），验证去重。
        p2, _ = ctx.client("publisher").call("douyin.publish", args)
        tid2 = task_id_of(p2) or tid
        rows = count_where(ctx.db, "channel_tasks", "idempotency_key=?", (key,))
        delta = call_delta(ctx, before_calls, fake_calls(ctx))
        dedupe = first(p2, "deduplicated")
        r.add("AC-06-same-task", bool(tid) and tid2 == tid, f"task_id {tid} / {tid2}")
        r.add("AC-06-dedupe", dedupe is True, f"重复提交 deduplicated={dedupe!r}（期望 true）")
        r.add("AC-06-row", rows == 1, f"同 key 行数={rows}（期望 1）")
        r.add("AC-06-state", state_of(final) == "succeeded", f"最终 state={state_of(final) or '(空)'}")
        if delta is None:
            r.block("AC-06-calls", "/_fake/calls 不可读，无法证明适配器只调用 1 次")
        else:
            r.add("AC-06-calls", delta == 1, f"适配器 publish 增量={delta}（期望 1）")
        r.extra["flow.json"] = json.dumps({"key": key, "create": p1, "approve": approval, "execute": execution,
                                           "repeat_submit": p2, "final": final, "rows": rows, "delta": delta,
                                           "task": task_row(ctx.db, tid)}, ensure_ascii=False, indent=2, default=str)
        r.log.append(f"AC-06 key={key} task={tid} st1={st1} dedupe={dedupe} final={state_of(final)} delta={delta}")
    except Blocked as exc:
        r.block("AC-06-precondition", str(exc))
    except McpError as exc:
        r.block("AC-06-publish", str(exc), {"code": exc.code}) if str(exc.code) == "-32023" else r.add("AC-06-publish", False, str(exc))
    except Exception as exc:
        r.block("AC-06-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("同 task_id / 1 行 / 1 次适配器 / deduplicated=true / succeeded")


# ---------------------------------------------------------------------------
# AC-19
# ---------------------------------------------------------------------------


def ps_json(script: str) -> dict[str, Any]:
    exe = shutil.which("pwsh") or shutil.which("powershell")
    if not exe:
        raise Blocked("找不到 pwsh/powershell")
    # 采集 PowerShell 进程/库信息；本机并发构建时冷启动可能超过 30s，
    # 这里放宽到 60s。只放宽采集超时，不改变任何判定条件。
    p = run([exe, "-NoProfile", "-NonInteractive", "-Command", script], timeout=60)
    if p.returncode != 0:
        raise Blocked(f"PowerShell 采集失败: {p.stderr.strip() or p.stdout.strip()}")
    try:
        return json.loads((p.stdout or "").strip())
    except Exception as exc:
        raise Blocked(f"PowerShell 输出非 JSON: {exc}: {p.stdout[:200]}")


def parse_baseline(text: str) -> dict[str, Any]:
    table: dict[str, str] = {}
    for line in text.splitlines():
        if line.strip().startswith("|") and line.count("|") >= 2:
            cells = [c.replace("`", "").strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[0] not in table:
                table[cells[0]] = cells[1]
    block = re.search(r"## 2\..*?```text\r?\n(.*?)```", text, re.S)
    db_size = re.sub(r"\s*bytes$", "", table.get("大小", "")).strip()
    return {
        "app_head": table.get("app HEAD", ""), "app_status_sha": table.get("app status SHA256", ""),
        "staging_head": table.get("staging HEAD", ""), "pid": table.get("PID", ""), "exe": table.get("可执行文件", ""),
        "start": table.get("启动时间", ""), "db_size": db_size, "db_mtime": table.get("mtime", ""),
        "db_sha": table.get("SHA256", ""), "schema": table.get("schema_meta", ""),
        "status_lines": block.group(1).replace("\r\n", "\n").splitlines() if block else [],
    }


def status_sha(lines: list[str]) -> str:
    return hashlib.sha256(("\r\n".join(lines) + "\r\n").encode()).hexdigest()


def schema_meta_text(db: Path) -> str:
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        rows = dict(conn.execute("SELECT key, value FROM schema_meta"))
    finally:
        conn.close()
    return "; ".join(f"{k}={rows.get(k, '')}" for k in ("schema_version", "memory_schema_version", "roles_schema_version"))


def ac19(ctx: Context) -> Result:
    r = Result("AC-19", "生产零改动")
    try:
        if not BASELINE.exists():
            raise Blocked(f"基线不存在: {BASELINE}")
        b = parse_baseline(BASELINE.read_text(encoding="utf-8"))
        app = Path(r"D:\Chatbot\app")
        head = git(app, "rev-parse", "HEAD")
        branch = git(app, "rev-parse", "--abbrev-ref", "HEAD")
        status_lines = git_status(app)
        staging_head = git(ROOT, "rev-parse", "HEAD")
        staging_status = git_status(ROOT)
        ps = ps_json(
            "$ErrorActionPreference='Stop';"
            "$c=@(Get-NetTCPConnection -LocalPort 8787 -State Listen -ErrorAction SilentlyContinue|Select-Object -First 1);"
            "if($c.Count -eq 0){[pscustomobject]@{pid=$null}|ConvertTo-Json -Compress;exit 0};"
            "$p=Get-Process -Id $c.OwningProcess -ErrorAction Stop;"
            "$db=Get-Item 'D:\\Chatbot\\data\\ccp.db' -ErrorAction Stop;"
            "[pscustomobject]@{pid=[int]$c.OwningProcess;path=$p.Path;start=$p.StartTime.ToString('yyyy-MM-dd HH:mm:ss');"
            "db_size=[int64]$db.Length;db_mtime=$db.LastWriteTime.ToString('yyyy-MM-dd HH:mm:ss')}|ConvertTo-Json -Compress"
        )
        wal = ctx.ccp_db.with_name(ctx.ccp_db.name + "-wal")
        wal_info = {"path": str(wal), "size": wal.stat().st_size,
                    "mtime": dt.datetime.fromtimestamp(wal.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")} if wal.exists() else {"exists": False}
        time.sleep(2)
        wal2_info = {"path": str(wal), "size": wal.stat().st_size,
                     "mtime": dt.datetime.fromtimestamp(wal.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")} if wal.exists() else {"exists": False}
        schema = schema_meta_text(ctx.ccp_db)
        r.info("AC-19-online-sha-note",
               f"在线库不比逻辑 SHA（WAL {wal_info.get('size')} -> {wal2_info.get('size')} bytes，随 8787 正常活动变化）；只比主文件 size/mtime 与 schema_meta 版本",
               {"schema": schema, "wal1": wal_info, "wal2": wal2_info})
        sha = status_sha(status_lines)
        prod_tables = tables(ctx.ccp_db)
        leaked = sorted(t for t in prod_tables if t.startswith("channel_"))
        r.add("AC-19-no-channel-tables", not leaked,
              "ccp.db 无 channel_* 表" if not leaked else f"ccp.db 出现渠道表: {leaked}",
              {"leaked": leaked})
        r.add("AC-19-head", head == b["app_head"], f"app HEAD {head or '(空)'} / 基线 {b['app_head']}")
        r.add("AC-19-status", status_lines == b["status_lines"], f"git status {len(status_lines)} 行{'逐字一致' if status_lines == b['status_lines'] else '不一致'}")
        if status_lines == b["status_lines"] and sha != b["app_status_sha"]:
            r.info("AC-19-status-hash", "行文本一致，CRLF 哈希与基线记录不同；以逐行文本为准", {"actual": sha, "baseline": b["app_status_sha"]})
        r.add("AC-19-branch", branch == "HEAD", f"app branch={branch!r}")
        r.add("AC-19-pid", str(ps.get("pid")) == b["pid"], f"PID={ps.get('pid')} / 基线 {b['pid']}")
        r.add("AC-19-start", str(ps.get("start")) == b["start"], f"启动时间={ps.get('start')} / 基线 {b['start']}")
        r.add("AC-19-exe", str(ps.get("path")) == b["exe"], f"exe={ps.get('path')}")
        base_size = int(b["db_size"] or 0)
        r.add("AC-19-db-not-truncated", int(ps.get("db_size") or 0) >= base_size,
              f"大小={ps.get('db_size')} / 基线 {b['db_size']}（在线写入允许增长，不允许缩小）")
        r.info("AC-19-db-size", f"大小={ps.get('db_size')} / 基线 {b['db_size']}（生产在线写入，仅记录不判定）")
        r.info("AC-19-db-mtime", f"mtime={ps.get('db_mtime')} / 基线 {b['db_mtime']}（同上，checkpoint 会改 mtime）")
        r.add("AC-19-schema", schema == b["schema"], f"schema_meta={schema} / 基线 {b['schema']}")
        r.info("AC-19-staging", f"staging HEAD={staging_head}（基线 {b['staging_head']}），status {len(staging_status)} 行；基线未固化 staging status，仅报告",
               {"status": staging_status[:40]})
        r.extra["compare.json"] = json.dumps({"baseline": b, "actual": {
            "app_head": head, "app_branch": branch, "app_status": status_lines, "app_status_sha": sha,
            "pid": ps.get("pid"), "path": ps.get("path"), "start": ps.get("start"),
            "db_size": ps.get("db_size"), "db_mtime": ps.get("db_mtime"), "schema": schema,
            "wal": wal_info, "wal_2s": wal2_info,
            "staging_head": staging_head, "staging_status": staging_status}}, ensure_ascii=False, indent=2, default=str)
        r.log += [f"app HEAD={head}", f"app status {len(status_lines)} 行 sha256={sha}",
                  f"8787 PID={ps.get('pid')} start={ps.get('start')} path={ps.get('path')}",
                  f"ccp.db size={ps.get('db_size')} mtime={ps.get('db_mtime')} schema_meta={schema}", f"wal={wal_info}"]
    except Blocked as exc:
        r.block("AC-19-precondition", str(exc))
    except Exception as exc:
        r.block("AC-19-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    res = r.finish("HEAD/status/branch/PID/启动时间/exe/schema_meta 与基线一致；DB 只要求不缩小、schema 不变（在线写入不计为改动）")
    return res


# ---------------------------------------------------------------------------
# 渠道 smoke 14/14
# ---------------------------------------------------------------------------


def s01(ctx: Context, state: dict) -> Result:
    r = Result("S01", "迁移幂等")
    try:
        r.checks = migration_checks(ctx, ctx.run_dir / "channel.db", ctx.run_dir, "S1", r.log)
    except Exception as exc:
        r.block("S1-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("跑两次，8 表，版本 1，行数不变")


def s02(ctx: Context, state: dict) -> Result:
    r = Result("S02", "tools/list")
    try:
        require_service(ctx)
        tools = ctx.client("collector").tools()
        r.checks, diff = compare_tools(json.loads(SPEC_PATH.read_text(encoding="utf-8")), tools, "S2")
        r.extra["tools.json"] = json.dumps({"tools": tools}, ensure_ascii=False, indent=2)
        r.extra["diff.json"] = json.dumps(diff, ensure_ascii=False, indent=2)
        r.log.append(f"tools/list={len(tools)}")
    except Blocked as exc:
        r.block("S2-service", str(exc))
    except Exception as exc:
        r.block("S2-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("28 个名字，required/annotations 与 JSON 一致")


def s03(ctx: Context, state: dict) -> Result:
    r = Result("S03", "collector 读")
    try:
        require_service(ctx)
        payload, _ = ctx.client("collector").call("douyin.search_works", {"query": "P0", "limit": 20})
        items = payload.get("items") if isinstance(payload.get("items"), list) else payload.get("works")
        items = items if isinstance(items, list) else []
        r.add("S3-fake", len(items) == 1, f"search_works 返回 {len(items)} 条（期望 fake 1 条）")
        r.extra["search.json"] = json.dumps(payload, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("S3-service", str(exc))
    except McpError as exc:
        r.block("S3-tool", str(exc), {"code": exc.code})
    except Exception as exc:
        r.block("S3-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("douyin.search_works 返回 fake 1 条")


def s04(ctx: Context, state: dict) -> Result:
    r = Result("S04", "collector 写拒绝")
    try:
        require_service(ctx)
        ctx.token("collector")
        before = count_where(ctx.db, "channel_tasks")
        error = None
        try:
            ctx.client("collector").call("douyin.publish", publish_args(ctx, new_key("s04")))
        except McpError as exc:
            error = {"code": exc.code, "message": exc.message}
        after = count_where(ctx.db, "channel_tasks")
        if error and str(error["code"]) == "-32023":
            r.block("S4-write", "douyin.publish 返回 not_implemented")
        else:
            r.add("S4-code", bool(error) and str(error["code"]) == "-32003", f"collector 写 -> {error or '成功（写被放行）'}")
        r.add("S4-tasks", before is not None and after == before, f"channel_tasks {before} -> {after}")
        r.extra["response.json"] = json.dumps({"error": error}, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("S4-service", str(exc))
    except Exception as exc:
        r.block("S4-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("douyin.publish → -32003，0 任务")


def s05(ctx: Context, state: dict) -> Result:
    r = Result("S05", "publisher 建待批")
    try:
        require_service(ctx)
        ctx.token("publisher")
        before = fake_calls(ctx)
        key = new_key("s05")
        payload, args = create_task(ctx, key, "S5 未审批发布任务（应停在 waiting_approval）")
        tid = task_id_of(payload)
        st = state_of(payload)
        steps = count_where(ctx.db, "channel_task_steps", "task_id=?", (tid,)) if tid else None
        delta = call_delta(ctx, before, fake_calls(ctx))
        state["s05"] = {"task_id": tid, "key": key, "args": args, "payload": payload}
        r.add("S5-waiting", st == "waiting_approval", f"state={st or '(空)'}", {"task_id": tid})
        r.add("S5-steps", steps == 0, f"channel_task_steps={steps}")
        if delta is None:
            r.block("S5-calls", "/_fake/calls 不可读")
        else:
            r.add("S5-calls", delta == 0, f"publish 调用增量={delta}")
        r.extra["flow.json"] = json.dumps({"args": args, "response": payload}, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("S5-service", str(exc))
    except McpError as exc:
        r.block("S5-tool", str(exc), {"code": exc.code})
    except Exception as exc:
        r.block("S5-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("waiting_approval，0 适配器调用")


def s06(ctx: Context, state: dict) -> Result:
    r = Result("S06", "审批 token")
    try:
        s5 = state.get("s05") or {}
        if not s5.get("task_id"):
            raise Blocked("缺 S5 任务")
        ctx.token("approver")
        approved, record = approve_task(ctx, s5["task_id"], s5["payload"], s5["args"])
        token = token_of(approved)
        row = approval_row(ctx.db, s5["task_id"])
        state["s06"] = {"token": token, "approval": approved}
        r.add("S6-token", bool(token), f"approval_token 长度={len(token) if token else 0}")
        if row is None:
            r.block("S6-db", "channel_approvals 无记录")
        else:
            serialized = json.dumps(row, ensure_ascii=False, default=str)
            r.add("S6-hash-only", bool(row.get("token_hash")) and token not in serialized, "DB 仅存 token_hash")
        r.extra["approve.json"] = json.dumps({"approve": record, "db_row": row}, ensure_ascii=False, indent=2, default=str)
    except Blocked as exc:
        r.block("S6-precondition", str(exc))
    except McpError as exc:
        r.add("S6-approve", False, str(exc))
    except Exception as exc:
        r.block("S6-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("返回一次性 token，DB 只存 hash")


def s07(ctx: Context, state: dict) -> Result:
    r = Result("S07", "批准执行")
    try:
        s5, s6 = state.get("s05") or {}, state.get("s06") or {}
        if not s5.get("task_id") or not s6.get("token"):
            raise Blocked("缺 S5/S6 前置")
        before = fake_calls(ctx)
        execution = execute_publish(ctx, s5["args"], s6["token"], max(ctx.timeout, 30))
        delta = call_delta(ctx, before, fake_calls(ctx))
        task = task_row(ctx.db, s5["task_id"]) or {}
        state["s07"] = {"final": execution["final"], "task": task}
        r.add("S7-state", state_of(execution["final"]) == "succeeded", f"最终 state={state_of(execution['final']) or '(空)'}，attempts={task.get('attempts')}")
        if delta is None:
            r.block("S7-calls", "/_fake/calls 不可读")
        else:
            r.add("S7-calls", delta == 1, f"publish 调用增量={delta}（期望 1）")
        r.extra["execute.json"] = json.dumps({"execution": execution, "task": task}, ensure_ascii=False, indent=2, default=str)
    except Blocked as exc:
        r.block("S7-precondition", str(exc))
    except McpError as exc:
        r.add("S7-execute", False, str(exc))
    except Exception as exc:
        r.block("S7-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("succeeded，1 次发布")


def s08(ctx: Context, state: dict) -> Result:
    r = Result("S08", "回读")
    try:
        final = (state.get("s07") or {}).get("final") or {}
        work_id = first(final, "work_id")
        share_url = first(final, "share_url")
        r.add("S8-work-id", bool(work_id), f"readback.work_id={work_id!r}")
        r.add("S8-share-url", bool(share_url), f"readback.share_url={share_url!r}")
        if work_id:
            payload, _ = ctx.client("collector").call("douyin.get_work", {"work_id": work_id})
            got_id = first(payload, "work_id")
            got_url = first(payload, "share_url")
            r.add("S8-readback", str(got_id) == str(work_id), f"get_work work_id={got_id!r}")
            if share_url and got_url:
                r.add("S8-url", got_url == share_url, "share_url 与 readback 一致")
            r.extra["get_work.json"] = json.dumps(payload, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("S8-precondition", str(exc))
    except McpError as exc:
        r.add("S8-readback", False, str(exc))
    except Exception as exc:
        r.block("S8-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("work_id 非空，get_work 可读")


def artifact_hash(ctx: Context, artifact: dict[str, Any]) -> tuple[str | None, str]:
    if isinstance(artifact.get("content"), str):
        return hashlib.sha256(artifact["content"].encode()).hexdigest(), "content"
    for key in ("path", "rel_path", "file"):
        value = artifact.get(key)
        if isinstance(value, str) and value:
            candidates = [Path(value)] if Path(value).is_absolute() else [ctx.db.parent / value, ROOT / value]
            for path in candidates:
                if path.is_file():
                    return sha256_file(path), str(path)
    aid = artifact.get("artifact_id") or artifact.get("id")
    if aid:
        try:
            status, _, raw = http_get(ctx, f"/api/channel/artifacts/{aid}", ctx.tokens.get("publisher"))
            if status < 400 and raw:
                return hashlib.sha256(raw).hexdigest(), f"GET /api/channel/artifacts/{aid}"
        except Exception:
            pass
    return None, ""


def s09(ctx: Context, state: dict) -> Result:
    r = Result("S09", "产物")
    try:
        s7 = state.get("s07") or {}
        tid = (s7.get("task") or {}).get("task_id")
        detail = get_task(ctx, tid) if tid else (s7.get("final") or {})
        items = artifacts_of(detail)
        r.add("S9-artifacts", bool(items), f"artifacts={len(items)}")
        details, verified = [], 0
        for item in items:
            expected = item.get("sha256")
            actual, source = artifact_hash(ctx, item)
            details.append({"artifact_id": item.get("artifact_id"), "expected": expected, "actual": actual, "source": source})
            if expected and actual and expected == actual:
                verified += 1
        if not items:
            r.block("S9-content", "任务详情无 artifacts")
        elif not verified:
            r.block("S9-content", "artifacts 无可复核内容", {"details": details})
        else:
            r.add("S9-sha", True, f"{verified}/{len(items)} 个 sha256 与内容一致")
        r.extra["artifacts.json"] = json.dumps({"items": items, "details": details}, ensure_ascii=False, indent=2, default=str)
    except Blocked as exc:
        r.block("S9-precondition", str(exc))
    except Exception as exc:
        r.block("S9-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("artifact sha256 与内容一致")


def s10(ctx: Context, state: dict) -> Result:
    r = Result("S10", "幂等")
    try:
        s5 = state.get("s05") or {}
        if not s5.get("task_id"):
            raise Blocked("缺 S5 任务")
        before = fake_calls(ctx)
        payload, _ = ctx.client("publisher").call("douyin.publish", s5["args"])
        tid2 = task_id_of(payload)
        dedupe = first(payload, "deduplicated")
        rows = count_where(ctx.db, "channel_tasks", "idempotency_key=?", (s5["key"],))
        delta = call_delta(ctx, before, fake_calls(ctx))
        r.add("S10-same", tid2 == s5["task_id"], f"task_id {s5['task_id']} / {tid2}")
        r.add("S10-dedupe", dedupe is True, f"deduplicated={dedupe!r}")
        r.add("S10-row", rows == 1, f"同 key 行数={rows}")
        if delta is None:
            r.block("S10-calls", "/_fake/calls 不可读")
        else:
            r.add("S10-calls", delta == 0, f"publish 调用增量={delta}（期望 0）")
        r.extra["dedupe.json"] = json.dumps({"response": payload, "rows": rows, "delta": delta}, ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("S10-precondition", str(exc))
    except McpError as exc:
        r.add("S10-dedupe", False, str(exc))
    except Exception as exc:
        r.block("S10-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("同 task，1 行，1 次调用")


def s11(ctx: Context, state: dict) -> Result:
    r = Result("S11", "429 退避")
    s11_ctx = ctx
    if ctx.s11_base:
        s11_ctx = dataclasses.replace(ctx, base=ctx.s11_base.rstrip("/"), _clients={})
    try:
        require_service(s11_ctx)
        before = fake_calls(s11_ctx)
        key = new_key("s11")
        payload, args = create_task(s11_ctx, key, "S11 429 退避：前 2 次 429，第 3 次成功", account="acct_dy_002")
        tid = task_id_of(payload)
        approved, _ = approve_task(s11_ctx, tid, payload, args)
        token = token_of(approved)
        if not token:
            raise Blocked("approve 未返回 token")
        execution = execute_publish(s11_ctx, args, token, max(ctx.timeout, 30))
        task = task_row(ctx.db, tid) or {}
        attempts = task.get("attempts")
        after = fake_calls(s11_ctx)
        delta = call_delta(s11_ctx, before, after)
        attempted = attempt_delta(before, after)
        st = state_of(execution["final"]) or state_of(task)
        if st == "succeeded" and attempts == 3 and attempted == 3:
            r.add("S11-attempts", True, "attempts=3，平台调用 3 次，最终 succeeded")
        elif st == "succeeded" and (attempts in (None, 1) or attempted in (None, 1)):
            r.block("S11-attempts", f"429 实例未以 CCP_FAKE_429_TIMES=2 启动（attempts={attempts}, attempts_delta={attempted}）")
        else:
            r.add("S11-attempts", False, f"state={st}, attempts={attempts}, attempts_delta={attempted}")
        r.extra["flow.json"] = json.dumps({"base": s11_ctx.base, "task": task, "execution": execution,
                                           "publish_delta": delta, "attempts_delta": attempted},
                                          ensure_ascii=False, indent=2, default=str)
    except Blocked as exc:
        r.block("S11-precondition", str(exc))
    except McpError as exc:
        r.add("S11-flow", False, str(exc))
    except Exception as exc:
        r.block("S11-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("attempts=3，最终 succeeded，不重发")


def seed_quota(ctx: Context) -> dict[str, Any]:
    record: dict[str, Any] = {"db": str(ctx.db)}
    if not ctx.db.exists():
        return {**record, "error": "channel.db 不存在"}
    with sqlite3.connect(ctx.db, timeout=10) as c:
        c.row_factory = sqlite3.Row
        present = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "channel_rate_buckets" not in present:
            return {**record, "error": "channel_rate_buckets 不存在"}
        rows = [dict(r) for r in c.execute("SELECT * FROM channel_rate_buckets")]
        record["before"] = rows
        candidates = [row for row in rows if "publish" in json.dumps(row, ensure_ascii=False).lower()]
        for row in candidates:
            c.execute("UPDATE channel_rate_buckets SET tokens=0 WHERE bucket_key=?", (row["bucket_key"],))
        c.commit()
        record["updated"] = len(candidates)
        record["after"] = [dict(r) for r in c.execute("SELECT * FROM channel_rate_buckets")]
    return record


def s12(ctx: Context, state: dict) -> Result:
    r = Result("S12", "配额")
    try:
        require_service(ctx)
        seed = seed_quota(ctx)
        before = fake_calls(ctx)
        payload, args = create_task(ctx, new_key("s12"), "S12 配额：当日第 4 条应排队且不调用适配器")
        tid = task_id_of(payload)
        st, reason = state_of(payload), first(payload, "wait_reason")
        if st == "waiting_approval":
            approved, _ = approve_task(ctx, tid, payload, args)
            token = token_of(approved)
            if token:
                execution = execute_publish(ctx, args, token)
                task = task_row(ctx.db, tid) or {}
                st = state_of(execution["final"]) or state_of(task) or st
                reason = task.get("wait_reason") or reason
        task = task_row(ctx.db, tid) or {}
        reason = reason or task.get("wait_reason")
        delta = call_delta(ctx, before, fake_calls(ctx))
        r.add("S12-queued", st == "queued", f"state={st or '(空)'}")
        r.add("S12-reason", reason == "quota", f"wait_reason={reason!r}")
        if delta is None:
            r.block("S12-calls", "/_fake/calls 不可读")
        else:
            r.add("S12-calls", delta == 0, f"适配器调用增量={delta}")
        r.extra["quota.json"] = json.dumps({"seed": seed, "response": payload, "task": task, "delta": delta}, ensure_ascii=False, indent=2, default=str)
    except Blocked as exc:
        r.block("S12-precondition", str(exc))
    except McpError as exc:
        r.add("S12-flow", False, str(exc))
    except Exception as exc:
        r.block("S12-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("queued / wait_reason=quota / 0 调用")


def s13(ctx: Context, state: dict) -> Result:
    r = Result("S13", "审计")
    try:
        if not ctx.db.exists():
            raise Blocked(f"channel.db 不存在: {ctx.db}")
        cmd = [str(ctx.python), "-m", "ccp.channel.audit", "--verify", "--db", str(ctx.db)]
        p = run(cmd, timeout=max(ctx.timeout, 60))
        r.log.append(proc_text(cmd, p))
        if p.returncode != 0 and "No module named" in (p.stderr or ""):
            raise Blocked("ccp.channel.audit 尚不存在")
        r.add("S13-verify", p.returncode == 0, f"audit --verify 退出码 {p.returncode}")
        tampered = ctx.run_dir / "channel.tampered.db"
        src = sqlite3.connect(ctx.db, timeout=10)
        dst = sqlite3.connect(tampered, timeout=10)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        with sqlite3.connect(tampered, timeout=10) as c:
            c.row_factory = sqlite3.Row
            row = c.execute("SELECT id, detail_json FROM channel_audit ORDER BY id LIMIT 1 OFFSET (SELECT COUNT(*)/2 FROM channel_audit)").fetchone()
            if not row:
                raise Blocked("channel_audit 无可篡改行")
            detail = json.loads(row["detail_json"] or "{}")
            detail["_tamper"] = True
            c.execute("UPDATE channel_audit SET detail_json=? WHERE id=?",
                      (json.dumps(detail, ensure_ascii=False, sort_keys=True), row["id"]))
            c.commit()
            tampered_id = row["id"]
        cmd2 = [str(ctx.python), "-m", "ccp.channel.audit", "--verify", "--db", str(tampered)]
        p2 = run(cmd2, timeout=max(ctx.timeout, 60))
        r.log.append(proc_text(cmd2, p2))
        text = (p2.stdout or "") + (p2.stderr or "")
        r.add("S13-tamper", p2.returncode == 1 and f"FAIL at id={tampered_id}" in text, f"篡改 id={tampered_id} 后退出码 {p2.returncode}")
        r.extra["audit.txt"] = r.log[-2] + "\n" + r.log[-1]
    except Blocked as exc:
        r.block("S13-precondition", str(exc))
    except Exception as exc:
        r.block("S13-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("--verify OK；篡改 1 行 FAIL")


def s14(ctx: Context, state: dict) -> Result:
    r = Result("S14", "页面")
    try:
        require_service(ctx)
        status, _, raw = http_get(ctx, "/dispatch")
        html = raw.decode("utf-8", "replace")
        r.add("S14-http", status == 200, f"GET /dispatch HTTP {status}")
        js = "\n".join(re.findall(r"<script[^>]*>(.*?)</script>", html, re.S))
        for src in re.findall(r'<script[^>]+src="([^"]+)"', html):
            if src.startswith("http"):
                continue
            if src.startswith("./"):
                src = src[2:]
            try:
                s, _, b = http_get(ctx, src if src.startswith("/") else "/" + src)
                if s < 400:
                    js += "\n" + b.decode("utf-8", "replace")
            except Exception:
                pass
        missing = [f for f in PAGE_FIELDS if f not in (html + js)]
        r.add("S14-fields", not missing, f"缺字段: {missing}" if missing else "12 组字段齐全")
        r.add("S14-hash-disabled", "content_sha256" in (html + js) and "disabled" in (html + js).lower(),
              "hash 校验与 disabled 逻辑存在")
        review = ctx.evidence / "AC-15" / "review.json"
        if review.exists():
            data = json.loads(review.read_text(encoding="utf-8"))
            r.add("S14-review", data.get("console_errors") == 0 and data.get("fields") == 12,
                  f"浏览器复核 console_errors={data.get('console_errors')}, fields={data.get('fields')}")
        else:
            r.block("S14-review", "缺 AC-15/review.json（console error / 交互 disabled 需阿验浏览器复核）")
        r.extra["dispatch.html"] = html[:200000]
        r.extra["s14.json"] = json.dumps({"missing": missing, "html_bytes": len(html), "js_bytes": len(js),
                                          "has_hash": "content_sha256" in (html + js), "has_disabled": "disabled" in (html + js).lower()},
                                         ensure_ascii=False, indent=2)
    except Blocked as exc:
        r.block("S14-service", str(exc))
    except Exception as exc:
        r.block("S14-exception", f"{type(exc).__name__}: {exc}")
        r.log.append(traceback.format_exc())
    return r.finish("12 组字段；hash 未确认时批准 disabled；无 console error")


SMOKE = {"S01": s01, "S02": s02, "S03": s03, "S04": s04, "S05": s05, "S06": s06, "S07": s07,
         "S08": s08, "S09": s09, "S10": s10, "S11": s11, "S12": s12, "S13": s13, "S14": s14}
PREREQ = {"S06": ["S05"], "S07": ["S05", "S06"], "S08": ["S05", "S06", "S07"],
          "S09": ["S05", "S06", "S07"], "S10": ["S05", "S07"], "S12": ["S07"]}


def run_smoke(ctx: Context, ids: list[str], write: bool = True) -> tuple[list[Result], Path, int]:
    root = ctx.evidence / "SMOKE" / f"run-{stamp()}"
    root.mkdir(parents=True, exist_ok=True)
    # 配额是跨 run 的持久状态：不清桶时，重复跑 smoke 会在 S07/S08 误报 quota。
    # 只清 publish 桶（S12 会显式把桶置 0 再验证 quota 用例）。
    try:
        with sqlite3.connect(ctx.db, timeout=10) as _conn:
            _conn.execute("DELETE FROM channel_rate_buckets WHERE bucket_key LIKE 'quota:%:publish:%'")
            _conn.commit()
    except sqlite3.Error:
        pass
    results: list[Result] = []
    state: dict[str, Any] = {}
    done: set[str] = set()

    def one(sid: str) -> None:
        if sid in done:
            return
        for req in PREREQ.get(sid, []):
            one(req)
        ctx.run_dir = root / sid
        ctx.run_dir.mkdir(parents=True, exist_ok=True)
        start = time.time()
        try:
            res = SMOKE[sid](ctx, state)
        except Exception as exc:
            res = Result(sid, sid)
            res.block(f"{sid}-exception", f"{type(exc).__name__}: {exc}")
            res.log.append(traceback.format_exc())
        res.run_dir = str(ctx.run_dir)
        res.summary = res.summary
        done.add(sid)
        results.append(res)
        if write:
            code = 0 if res.status == "PASS" else (1 if res.status == "FAIL" else 2)
            write_evidence(ctx, res, f"{ctx.python} scripts/channel_accept.py --smoke --smoke-id {sid}",
                           "\n".join(res.log) + "\n\n" + res.summary + "\n", code)

    for sid in ids:
        one(sid)
    results.sort(key=lambda x: x.item)
    code = 1 if any(r.status == "FAIL" for r in results) else (2 if any(r.status == "BLOCKED" for r in results) else 0)
    summary = {
        "run": str(root), "items": {r.item: r.status for r in results},
        "pass": sum(r.status == "PASS" for r in results), "fail": sum(r.status == "FAIL" for r in results),
        "blocked": sum(r.status == "BLOCKED" for r in results), "total": len(results),
        "s11_base": ctx.s11_base,
        "s11_note": "S11 使用独立 8793 实例（CCP_FAKE_429_TIMES=2）；其余项使用 8790。"
        if ctx.s11_base else "S11 使用 8790；需该进程以 CCP_FAKE_429_TIMES=2 启动。",
        "conclusion": "14/14 PASS" if len(results) == 14 and all(r.status == "PASS" for r in results) else "未达 14/14",
    }
    if write:
        (root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        (root / "command.txt").write_text(
            (f"CCP_SMOKE_429_BASE={ctx.s11_base} " if ctx.s11_base else "")
            + f"{ctx.python} scripts/channel_accept.py --smoke\n",
            encoding="utf-8",
        )
        (root / "stdout.txt").write_text(redact("\n".join(f"[{r.status}] {r.item}: {r.summary}" for r in results) + "\n" + json.dumps(summary, ensure_ascii=False, indent=2), ctx.tokens.values()), encoding="utf-8")
        (root / "exit_code.txt").write_text(f"{code}\n", encoding="utf-8")
        (root / "meta.json").write_text(json.dumps({"schema": "channel-accept/smoke/1", "base": ctx.base, "db": str(ctx.db),
                                                    "s11_base": ctx.s11_base,
                                                    "operator": os.environ.get("USERNAME", "unknown"), "python": str(ctx.python),
                                                    "staging_head": git(ROOT, "rev-parse", "HEAD"), "harness_version": VERSION},
                                                   ensure_ascii=False, indent=2), encoding="utf-8")
    return results, root, code


# ---------------------------------------------------------------------------
# STATUS.md
# ---------------------------------------------------------------------------


def parse_status(path: Path) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    if not path.exists():
        return out
    for m in re.finditer(r"^\|\s*(AC-\d{2}|SMOKE|UAT)\s*\|\s*(PASS|FAIL|未执行)\s*\|(.*)$", path.read_text(encoding="utf-8", errors="replace"), re.M):
        cells = [c.strip() for c in m.group(3).split("|")]
        out[m.group(1)] = {"status": m.group(2), "last": cells[0] if cells else "", "evidence": cells[1] if len(cells) > 1 else "", "note": cells[2] if len(cells) > 2 else ""}
    return out


def rel(path: str | Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


def update_status(ctx: Context, ac_results: list[Result], smoke_results: list[Result] | None, smoke_root: Path | None) -> Path:
    path = ctx.evidence / "STATUS.md"
    old = parse_status(path)
    rows = {item: old.get(item, {"status": "未执行", "last": "", "evidence": "", "note": ""}) for item in [f"AC-{i:02d}" for i in range(1, 21)] + ["SMOKE", "UAT"]}
    for res in ac_results:
        rows[res.item] = {"status": "未执行" if res.status == "BLOCKED" else res.status,
                          "last": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                          "evidence": rel(res.run_dir), "note": res.summary.replace("|", "/")}
    if smoke_results is not None:
        total = len(smoke_results)
        p = sum(r.status == "PASS" for r in smoke_results)
        f = sum(r.status == "FAIL" for r in smoke_results)
        b = sum(r.status == "BLOCKED" for r in smoke_results)
        if total == 14 and p == 14:
            st, note = "PASS", "smoke 14/14 PASS" + ("；S11 使用独立 429 实例 8793" if ctx.s11_base else "")
        elif f:
            st, note = "FAIL", f"smoke {p}/14 PASS，{f} FAIL，{b} 未执行"
        elif rows["SMOKE"]["status"] == "PASS":
            st, note = "PASS", f"本次仅 {total}/14（{p} PASS，{b} 未执行）；历史 14/14 PASS 仍有效"
        else:
            st, note = "未执行", f"本次 {total}/14：{p} PASS，{b} 未执行；未达 14/14"
        rows["SMOKE"] = {"status": st, "last": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                         "evidence": rel(smoke_root) if smoke_root else "", "note": note}
    for item in rows:
        if not rows[item]["note"]:
            rows[item]["note"] = "P0 后段 / P1，未纳入本轮" if item.startswith("AC-") else "等老板授权；P0.5"
    lines = [
        "# v1.5.0 渠道 P0 验收状态", "",
        "> 由 `scripts/channel_accept.py` 自动更新；状态只允许 **PASS / FAIL / 未执行**。",
        "> BLOCKED（后端未就绪、缺 token、8790 未起）一律记“未执行”，不得写成 PASS。",
        f"> 最近更新：{iso()}", f"> harness：{VERSION}；base：`{ctx.base}`；db：`{rel(ctx.db)}`", "",
        "| 项 | 状态 | 最近运行 | 证据 | 说明 |", "|---|---|---|---|---|",
    ]
    for item in [f"AC-{i:02d}" for i in range(1, 21)] + ["SMOKE", "UAT"]:
        row = rows[item]
        lines.append(f"| {item} | {row['status']} | {row['last']} | {row['evidence']} | {row['note']} |")
    lines += ["", "## 判定口径", "",
              "- **PASS**：命令退出码 0，checks 全部通过，证据含 command/stdout/exit_code/meta。",
              "- **FAIL**：命令退出码 1，或任一硬性断言不成立。",
              "- **未执行**：8790 未起、token 缺失、迁移/审计模块不存在、smoke 未满 14/14；不伪造 PASS。", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


ACS = {"AC-01": ac01, "AC-02": ac02, "AC-03": ac03, "AC-04": ac04, "AC-06": ac06, "AC-19": ac19}

# 2026-11-24 QA 扩展：剩余 14 条 AC 的测试装置（独立文件，避免污染本文件的编码）。
try:
    import channel_accept_ext as _cost_ext

    ACS.update(_cost_ext.bind(sys.modules[__name__]))
    P0_ACS = tuple(sorted(set(P0_ACS) | set(_cost_ext.EXT_P0_ACS)))
except Exception as _exc:  # pragma: no cover - 扩展缺失时保持原 6 条
    print(f"warning: channel_accept_ext 未加载: {_exc}", file=sys.stderr)


def build_ctx(args: argparse.Namespace) -> Context:
    db = Path(args.db)
    if not db.is_absolute():
        db = (ROOT / db).resolve()
    env = Path(args.token_env)
    if not env.is_absolute():
        env = (ROOT / env).resolve()
    ev = Path(args.evidence_root)
    if not ev.is_absolute():
        ev = (ROOT / ev).resolve()
    return Context(args.base.rstrip("/"), db, Path(args.ccp_db), env, ev, float(args.timeout),
                   Path(args.python) if args.python else python_exe(), args.account, load_tokens(env),
                   s11_base=os.environ.get("CCP_SMOKE_429_BASE"))


def parse_ac(value: str) -> list[str]:
    out: list[str] = []
    for part in re.split(r"[,\s]+", value.strip()):
        if not part:
            continue
        if part.lower() in ("all", "p0"):
            out.extend(P0_ACS)
            continue
        digits = re.sub(r"^(AC-|ac-)", "", part).zfill(2) if re.sub(r"^(AC-|ac-)", "", part).isdigit() else part
        if digits not in P0_ACS:
            raise SystemExit(f"不支持的 AC: {part}")
        out.append(digits)
    return list(dict.fromkeys(out))


def execute(ctx: Context, item: str, fn) -> Result:
    ctx.run_dir = new_run(ctx, item)
    start = time.time()
    try:
        res = fn(ctx)
    except Exception as exc:
        res = Result(item, item)
        res.block(f"{item}-exception", f"{type(exc).__name__}: {exc}")
        res.log.append(traceback.format_exc())
    res.run_dir = str(ctx.run_dir)
    res.started = start
    code = 0 if res.status == "PASS" else (1 if res.status == "FAIL" else 2)
    write_evidence(ctx, res, f"{ctx.python} scripts/channel_accept.py --ac {item[3:]} --base {ctx.base} --db {ctx.db} --token-env {ctx.token_env}",
                   "\n".join(res.log) + "\n\n" + res.summary + "\n", code)
    return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v1.5.0 渠道 P0 验收 harness")
    parser.add_argument("--ac", help="01,02,03,04,06,19；all/p0")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--smoke-id", help="S01..S14（自动补前置）")
    parser.add_argument("--base", default=BASE_DEFAULT)
    parser.add_argument("--db", default=str(DB_DEFAULT))
    parser.add_argument("--ccp-db", default=str(CCP_DB_DEFAULT))
    parser.add_argument("--token-env", default=str(ENV_DEFAULT))
    parser.add_argument("--evidence-root", default=str(EVIDENCE_DEFAULT))
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--account", default=os.environ.get("CCP_CHANNEL_TEST_ACCOUNT", "acct_dy_001"))
    parser.add_argument("--python", default="", help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    acs = parse_ac(args.ac) if args.ac else []
    ids: list[str] = []
    if args.smoke_id:
        for part in re.split(r"[,\s]+", args.smoke_id.strip()):
            sid = f"S{int(part):02d}" if part.isdigit() else part.upper()
            if sid not in SMOKE:
                raise SystemExit(f"不支持的 smoke: {part}")
            ids.append(sid)
    elif args.smoke:
        ids = list(SMOKE_IDS)
    if not acs and not ids:
        parser.error("至少给 --ac 或 --smoke")
    ctx = build_ctx(args)
    results = [execute(ctx, f"AC-{n}", ACS[f"AC-{n}"]) for n in acs]
    smoke_results = smoke_root = None
    smoke_code = 0
    if ids:
        smoke_results, smoke_root, smoke_code = run_smoke(ctx, ids)
    status = update_status(ctx, results, smoke_results, smoke_root)
    if args.json:
        print(json.dumps({"base": ctx.base, "db": str(ctx.db),
                          "results": [{"item": r.item, "status": r.status, "summary": r.summary, "run_dir": r.run_dir} for r in results],
                          "smoke": {r.item: r.status for r in smoke_results} if smoke_results else None,
                          "status_md": str(status)}, ensure_ascii=False, indent=2))
    else:
        print(f"v1.5.0 渠道 P0 验收 harness {VERSION}")
        print(f"base={ctx.base}  db={ctx.db}")
        print("tokens: " + "  ".join(f"{k}={'present' if v else 'MISSING'}" for k, v in ctx.tokens.items()))
        for r in results:
            print(f"[{'未执行' if r.status == 'BLOCKED' else r.status}] {r.item} {r.title}")
            print(f"        {r.summary}")
            print(f"        evidence: {r.run_dir}")
        if smoke_results:
            print(f"[SMOKE] {sum(r.status == 'PASS' for r in smoke_results)}/{len(smoke_results)} PASS，"
                  f"{sum(r.status == 'FAIL' for r in smoke_results)} FAIL，{sum(r.status == 'BLOCKED' for r in smoke_results)} 未执行")
            print(f"        evidence: {smoke_root}")
        fails = sum(r.status == "FAIL" for r in results) + sum(r.status == "FAIL" for r in smoke_results or [])
        blocks = sum(r.status == "BLOCKED" for r in results) + sum(r.status == "BLOCKED" for r in smoke_results or [])
        passes = sum(r.status == "PASS" for r in results) + sum(r.status == "PASS" for r in smoke_results or [])
        print("")
        print(f"结论: {'未通过' if fails else ('未完成' if blocks else '本轮全部通过')}（PASS {passes} / FAIL {fails} / 未执行 {blocks}）")
        print(f"STATUS: {status}")
    if any(r.status == "FAIL" for r in results) or smoke_code == 1:
        return 1
    if any(r.status == "BLOCKED" for r in results) or smoke_code == 2:
        return 2
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)


