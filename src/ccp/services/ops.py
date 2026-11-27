"""运维页数据：版本、网关、端口、数据库、备份与部署记录。

这里只做只读探测；唯一的写操作是 ``run_backup_script``，它把当前
控制面的数据库备份到配置目录。staging 默认用 ``staging-ccp-`` 前缀，
只清理同前缀的旧文件，绝不读取或改动生产数据库。
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .. import __version__
from ..config import repo_root

DEFAULT_BACKUP_PREFIX = "staging-ccp-"


def _iso(ts: float | int | None) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromtimestamp(float(ts)).isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        return ""


def _run_git(*args: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root()), *args],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def git_info() -> dict[str, Any]:
    """仓库版本信息；没有 git 或命令失败时返回空串，不影响运维页。"""
    branch = _run_git("rev-parse", "--abbrev-ref", "HEAD")
    commit = _run_git("rev-parse", "--short", "HEAD")
    describe = _run_git("describe", "--tags", "--always", "--dirty")
    return {
        "branch": branch,
        "commit": commit,
        "tag": describe,
        "dirty": describe.endswith("-dirty"),
    }


def db_info(db_path: Path | str) -> dict[str, Any]:
    path = Path(db_path)
    sizes: dict[str, int] = {}
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        try:
            sizes[suffix or "main"] = candidate.stat().st_size if candidate.exists() else 0
        except OSError:
            sizes[suffix or "main"] = 0
    total = sum(sizes.values())
    return {
        "path": str(path),
        "exists": path.exists(),
        "size_bytes": sizes.get("main", 0),
        "wal_bytes": sizes.get("-wal", 0),
        "shm_bytes": sizes.get("-shm", 0),
        "total_bytes": total,
        "size_mb": round(total / (1024 * 1024), 2),
    }


def _safe_url(raw: str) -> str:
    """去掉 query/fragment，避免把 token 之类的参数带到界面。"""
    text = str(raw or "")
    if not text:
        return ""
    parsed = urlparse(text)
    if not parsed.scheme:
        return text.split("?", 1)[0].split("#", 1)[0]
    return parsed._replace(query="", fragment="").geturl()


async def probe_onebot(settings) -> dict[str, Any]:
    """通过 OneBot 的 get_login_info 判断网关是否就绪（只读）。"""
    raw_url = str(getattr(settings, "onebot_url", "") or "").strip().rstrip("/")
    result: dict[str, Any] = {
        "mode": "external",
        "ready": False,
        "url": _safe_url(raw_url),
        "nickname": "",
        "self_id": "",
        "latency_ms": None,
        "error": "",
    }
    if not raw_url:
        result["error"] = "not_configured"
        return result
    token = str(getattr(settings, "onebot_token", "") or "")
    headers = {"Authorization": "Bearer " + token} if token else {}
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=1.8) as client:
            response = await client.post(raw_url + "/get_login_info", headers=headers, json={})
        result["latency_ms"] = int((time.monotonic() - started) * 1000)
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        data = payload.get("data") if isinstance(payload, dict) else {}
        ok = response.status_code == 200 and str((payload or {}).get("status") or "ok") == "ok"
        result["ready"] = bool(ok)
        result["nickname"] = str((data or {}).get("nickname") or "")
        result["self_id"] = str((data or {}).get("user_id") or "")
        if not ok:
            result["error"] = "http_%s" % response.status_code
    except Exception as exc:  # 网络失败是常态，页面显示原因而不是抛错
        result["latency_ms"] = int((time.monotonic() - started) * 1000)
        result["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:120])
    return result


def _port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    target = host if host not in {"", "0.0.0.0", "::", "[::]"} else "127.0.0.1"
    try:
        with socket.create_connection((target, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def port_summary(settings) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [
        {
            "name": "控制面",
            "host": str(getattr(settings, "host", "127.0.0.1") or "127.0.0.1"),
            "port": int(getattr(settings, "port", 8787) or 8787),
        }
    ]
    onebot_url = str(getattr(settings, "onebot_url", "") or "")
    if onebot_url:
        parsed = urlparse(onebot_url)
        items.append(
            {
                "name": "OneBot 网关",
                "host": parsed.hostname or "127.0.0.1",
                "port": int(parsed.port or (443 if parsed.scheme == "https" else 80)),
            }
        )
    if str(getattr(settings, "provider", "") or "") == "embedded":
        items.append(
            {
                "name": "驱动 HTTP",
                "host": "127.0.0.1",
                "port": int(getattr(settings, "gateway_http_port", 3000) or 3000),
            }
        )
        items.append(
            {
                "name": "驱动 WS",
                "host": "127.0.0.1",
                "port": int(getattr(settings, "gateway_ws_port", 3001) or 3001),
            }
        )
    for item in items:
        item["open"] = _port_open(item["host"], item["port"])
    return items


def _file_item(path: Path) -> dict[str, Any]:
    try:
        stat = path.stat()
    except OSError:
        return {"name": path.name, "path": str(path), "size_bytes": 0, "size_mb": 0, "mtime": 0, "mtime_iso": ""}
    return {
        "name": path.name,
        "path": str(path),
        "size_bytes": stat.st_size,
        "size_mb": round(stat.st_size / (1024 * 1024), 2),
        "mtime": stat.st_mtime,
        "mtime_iso": _iso(stat.st_mtime),
    }


def list_backups(backup_dir: Path | str, *, limit: int = 50) -> dict[str, Any]:
    if not backup_dir:
        return {"dir": "", "exists": False, "count": 0, "items": []}
    root = Path(backup_dir)
    items: list[dict[str, Any]] = []
    if root.is_dir():
        try:
            files = [p for p in root.glob("*.db") if p.is_file()]
        except OSError:
            files = []
        try:
            files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            pass
        for path in files[: max(1, int(limit))]:
            item = _file_item(path)
            item["source"] = "staging" if path.name.startswith(DEFAULT_BACKUP_PREFIX) else "prod"
            items.append(item)
    return {
        "dir": str(root),
        "exists": root.is_dir(),
        "count": len(items),
        "items": items,
    }


def list_deployments(run_dir: Path | str, *, limit: int = 20) -> dict[str, Any]:
    if not run_dir:
        return {"dir": "", "exists": False, "count": 0, "items": []}
    root = Path(run_dir)
    rows: list[tuple[float, Path]] = []
    if root.is_dir():
        try:
            for path in root.glob("promote-*-report.json"):
                if path.is_file():
                    try:
                        rows.append((path.stat().st_mtime, path))
                    except OSError:
                        continue
        except OSError:
            rows = []
    rows.sort(key=lambda pair: pair[0], reverse=True)
    items: list[dict[str, Any]] = []
    for mtime, path in rows[: max(1, int(limit))]:
        payload: dict[str, Any] = {}
        error = ""
        try:
            loaded = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                payload = loaded
            else:
                error = "not_an_object"
        except Exception as exc:
            error = "%s: %s" % (type(exc).__name__, str(exc)[:120])
        notes = str(payload.get("notes") or "")
        items.append(
            {
                "file": path.name,
                "path": str(path),
                "mtime": mtime,
                "mtime_iso": _iso(mtime),
                "tag": str(payload.get("tag") or ""),
                "version": str(payload.get("version") or ""),
                "commit": str(payload.get("commit") or ""),
                "previous": str(payload.get("previous") or payload.get("previous_tag") or ""),
                "started_at": str(payload.get("started_at") or ""),
                "finished_at": str(payload.get("finished_at") or ""),
                "promote_ok": payload.get("promote_ok"),
                "verify_ok": payload.get("verify_ok"),
                "errors": payload.get("errors") if isinstance(payload.get("errors"), list) else [],
                "notes": notes[:600],
                "parse_error": error,
            }
        )
    return {"dir": str(root), "exists": root.is_dir(), "count": len(items), "items": items}


def _driver_summary(driver) -> dict[str, Any]:
    if driver is None:
        return {"installed": False, "mode": "external", "error": "driver_not_configured"}
    try:
        status = driver.status()
    except Exception as exc:
        return {"installed": False, "mode": "error", "error": "%s: %s" % (type(exc).__name__, str(exc)[:120])}
    result = dict(status or {})
    result["mode"] = "embedded"
    return result


async def build_summary(settings, *, gateway=None, driver=None) -> dict[str, Any]:
    """运维页首屏：一次返回所有只读摘要。"""
    if str(getattr(settings, "provider", "") or "") == "embedded" and gateway is not None:
        try:
            status = gateway.status()
        except Exception as exc:
            gateway_info = {
                "mode": "embedded",
                "ready": False,
                "running": False,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:120]),
            }
        else:
            gateway_info = {
                "mode": "embedded",
                "ready": bool(status.get("ready")),
                "running": bool(status.get("running")),
                "pid": status.get("pid"),
                "http_port": status.get("http_port"),
                "ws_port": status.get("ws_port"),
                "error": "",
            }
    else:
        gateway_info = await probe_onebot(settings)
    backups = list_backups(getattr(settings, "ops_backup_dir", ""), limit=50)
    deployments = list_deployments(getattr(settings, "ops_run_dir", ""), limit=20)
    return {
        "version": __version__,
        "git": git_info(),
        "gateway": gateway_info,
        "driver": _driver_summary(driver),
        "ports": port_summary(settings),
        "db": db_info(getattr(settings, "db_path", "")),
        "backups": {
            "dir": backups["dir"],
            "count": backups["count"],
            "latest": backups["items"][0] if backups["items"] else None,
        },
        "deployments": {
            "dir": deployments["dir"],
            "count": deployments["count"],
            "latest": deployments["items"][0] if deployments["items"] else None,
        },
        "now": int(time.time() * 1000),
    }


def run_backup_script(
    *,
    script: Path | str,
    src: Path | str,
    out_dir: Path | str,
    log_path: Path | str,
    prefix: str = DEFAULT_BACKUP_PREFIX,
    keep: int = 7,
    timeout: int = 90,
) -> dict[str, Any]:
    """调用 staging 版 backup_daily.py，返回脚本输出的 JSON。"""
    script_path = Path(script)
    if not script_path.exists():
        raise FileNotFoundError("backup_script_not_found")
    command = [
        sys.executable,
        str(script_path),
        "--src",
        str(src),
        "--out-dir",
        str(out_dir),
        "--log",
        str(log_path),
        "--prefix",
        prefix,
        "--keep",
        str(int(keep)),
    ]
    started = time.monotonic()
    proc = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(script_path.resolve().parents[1]),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    duration_ms = int((time.monotonic() - started) * 1000)
    stdout = (proc.stdout or "").strip()
    payload: dict[str, Any] = {}
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            loaded = json.loads(line)
        except ValueError:
            continue
        if isinstance(loaded, dict):
            payload = loaded
            break
    if proc.returncode != 0 or not payload.get("ok"):
        detail = (proc.stderr or stdout or "backup_failed")[-500:]
        raise RuntimeError(detail.strip() or "backup_failed")
    payload["duration_ms"] = duration_ms
    payload["script"] = str(script_path)
    return payload
