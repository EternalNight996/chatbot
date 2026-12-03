"""软件依赖的在线下载、缓存与解压（不碰用户 QQ 数据）。"""
from __future__ import annotations

import asyncio
import os
import shutil
import tarfile
import time
import zipfile
from pathlib import Path
from typing import Any

import httpx

CATALOG: dict[str, dict[str, Any]] = {
    "memory": {
        "name": "memory-eternal 记忆库",
        "size_mb": 198,
        "filename": "mengbot-mem-0.57.0.tgz",
        "url_env": "CHATBOT_MEMORY_URL",
        "default_url": "https://github.com/EternalNight996/memory-eternal/releases/download/v0.57.0/mengbot-mem-0.57.0.tgz",
        "kind": "tgz",
        "install_dir": "memory-eternal",
    },
    "snowcat": {
        "name": "SnowCat 模板（不含 QQ）",
        "size_mb": 1207,
        "filename": "SnowCat.Shell.zip",
        "url_env": "CHATBOT_SNOWCAT_URL",
        "default_url": "https://github.com/EternalNight996/chatbot/releases/download/deps-v1/SnowCat.Shell.zip",
        "kind": "zip",
        "install_dir": "snowcat",
        "size_mb": 30,
    },
    "qq": {
        "name": "QQ 运行时（versions）",
        "size_mb": 1178,
        "filename": "QQ.Runtime.zip",
        "url_env": "CHATBOT_QQ_URL",
        "default_url": "https://github.com/EternalNight996/chatbot/releases/download/deps-v1/QQ.Runtime.zip",
        "kind": "zip-overlay",
        "install_dir": "snowcat",
    },
    "webview2": {
        "name": "WebView2 运行库",
        "size_mb": 1151,
        "filename": "MicrosoftEdgeWebView2RuntimeInstallerX64.exe",
        "url_env": "CHATBOT_WEBVIEW2_URL",
        "default_url": "https://go.microsoft.com/fwlink/?linkid=2124701",
        "kind": "exe",
        "install_dir": "webview2",
    },
}


class DependencyManager:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.cache = self.data_dir / "deps-cache"
        self.install = self.data_dir / "deps"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.install.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, dict[str, Any]] = {}
        self._tasks: set[asyncio.Task] = set()

    def _def(self, key: str) -> dict[str, Any]:
        item = CATALOG.get(str(key))
        if item is None:
            raise KeyError(key)
        return item

    def _target(self, key: str) -> Path:
        return self.cache / self._def(key)["filename"]

    def status(self, key: str) -> dict[str, Any]:
        item = self._def(key)
        url = os.environ.get(item["url_env"], "") or item.get("default_url", "")
        target = self._target(key)
        return {
            "key": key,
            "name": item["name"],
            "size_mb": item["size_mb"],
            "url": url,
            "url_configured": bool(url),
            "cached": target.is_file(),
            "cached_bytes": target.stat().st_size if target.is_file() else 0,
            "install_dir": str(self.install / item["install_dir"]),
            "job": self._jobs.get(key),
        }

    def list(self) -> list[dict[str, Any]]:
        return [self.status(k) for k in CATALOG]

    async def start(self, key: str) -> dict[str, Any]:
        item = self._def(key)
        if key in self._jobs and self._jobs[key].get("state") in {"downloading", "installing"}:
            return self._jobs[key]
        url = os.environ.get(item["url_env"], "") or item.get("default_url", "")
        if not url:
            return {"key": key, "state": "error", "error": "url_not_configured"}
        job = {
            "key": key,
            "state": "downloading",
            "received": 0,
            "total": 0,
            "percent": 0,
            "error": "",
            "started_at": time.time(),
        }
        self._jobs[key] = job
        task = asyncio.create_task(self._run(key, url, job))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    async def _run(self, key: str, url: str, job: dict[str, Any]) -> None:
        item = self._def(key)
        target = self._target(key)
        part = target.with_suffix(target.suffix + ".part")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True) as client:
                async with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    total = int(resp.headers.get("content-length") or 0)
                    job["total"] = total
                    with part.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(1024 * 256):
                            if not chunk:
                                continue
                            fh.write(chunk)
                            job["received"] += len(chunk)
                            job["percent"] = int(job["received"] * 100 / total) if total else 0
            part.replace(target)
            job["state"] = "installing"
            self._install(key, target)
            job["state"] = "ready"
            job["percent"] = 100
        except Exception as exc:
            job["state"] = "error"
            job["error"] = str(exc)[:300]
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass

    def _install(self, key: str, archive: Path) -> None:
        item = self._def(key)
        dest = self.install / item["install_dir"]
        if key == "webview2":
            return
        if item["kind"] != "zip-overlay" and dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
        if item["kind"] == "tgz":
            with tarfile.open(archive, "r:gz") as tf:
                tf.extractall(dest)
        elif item["kind"] == "zip":
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(dest)


_MANAGERS: dict[str, DependencyManager] = {}


def manager_for(data_dir: str | Path) -> DependencyManager:
    key = str(Path(data_dir).resolve())
    if key not in _MANAGERS:
        _MANAGERS[key] = DependencyManager(key)
    return _MANAGERS[key]
