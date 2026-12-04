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
        "size_mb": 156,
        "filename": "memory-eternal-0.58.0-standalone.zip",
        "url_env": "CHATBOT_MEMORY_URL",
        "default_url": "https://github.com/EternalNight996/chatbot/releases/download/deps-v2/memory-eternal-0.58.0-standalone.zip",
        "part_count": 3,
        "part_name": "memory-eternal-0.58.0-standalone.zip.{:02d}",
        "kind": "zip",
        "install_dir": "memory-eternal",
    },
    "snowcat": {
        "name": "SnowCat 模板（不含 QQ）",
        "size_mb": 1207,
        "filename": "SnowCat.Shell.zip",
        "url_env": "CHATBOT_SNOWCAT_URL",
        "default_url": "https://github.com/EternalNight996/chatbot/releases/download/deps-v2/SnowCat.Shell.zip",
        "kind": "zip-overlay",
        "install_dir": "snowcat",
        "size_mb": 30,
    },
    "qq": {
        "name": "QQ 运行时（versions）",
        "size_mb": 1178,
        "filename": "QQ.Runtime.zip",
        "url_env": "CHATBOT_QQ_URL",
        "default_url": "https://github.com/EternalNight996/chatbot/releases/download/deps-v2/QQ.Runtime.zip",
        "part_count": 10,
        "part_name": "QQ.Runtime.zip.{:02d}",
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
        self._tasks: dict[str, asyncio.Task] = {}

    def _def(self, key: str) -> dict[str, Any]:
        item = CATALOG.get(str(key))
        if item is None:
            raise KeyError(key)
        return item

    def _target(self, key: str) -> Path:
        return self.cache / self._def(key)["filename"]

    def _installed(self, key: str) -> bool:
        item = self._def(key)
        dest = self.install / item["install_dir"]
        if key == "memory":
            return (dest / "package.json").is_file() or (dest / "index.js").is_file() or (dest / "package" / "package.json").is_file() or (dest / "package" / "index.js").is_file()
        if key == "snowcat":
            return any(dest.glob("*/QQ.exe")) or any(dest.glob("*/static/index.html"))
        if key == "qq":
            return any(dest.glob("*/versions/*/QQ.exe")) or any(dest.glob("*/versions/*/resources/app")) or any(dest.glob("*/versions/*"))
        return dest.exists()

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
            "installed": self._installed(key),
            "cached_bytes": target.stat().st_size if target.is_file() else 0,
            "install_dir": str(self.install / item["install_dir"]),
            "job": self._jobs.get(key),
        }

    def list(self) -> list[dict[str, Any]]:
        return [self.status(k) for k in CATALOG]

    def _part_urls(self, key: str) -> list[str]:
        item = self._def(key)
        count = int(item.get("part_count") or 0)
        if not count:
            return []
        base = os.environ.get(item["url_env"], "") or item.get("default_url", "")
        if not base:
            return []
        if "/" in base:
            base = base.rsplit("/", 1)[0]
        return [base + "/" + str(item["part_name"]).format(i) for i in range(1, count + 1)]

    async def start(self, key: str, force: bool = False) -> dict[str, Any]:
        item = self._def(key)
        if key in self._jobs and self._jobs[key].get("state") in {"downloading", "installing"}:
            return self._jobs[key]
        if self._installed(key) and not force:
            return {"key": key, "state": "ready", "already": True, "percent": 100, "received": 0, "total": 0, "error": ""}
        target = self._target(key)
        if target.is_file() and not force:
            if not self._installed(key):
                try:
                    self._install(key, target)
                except Exception as exc:
                    return {"key": key, "state": "error", "error": str(exc)[:300], "percent": 0, "received": 0, "total": 0}
            return {"key": key, "state": "ready", "already": True, "percent": 100, "received": 0, "total": 0, "error": ""}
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
        self._tasks[key] = task

        def _done(_):
            if self._tasks.get(key) is task:
                self._tasks.pop(key, None)

        task.add_done_callback(_done)
        return job

    def cancel(self, key: str) -> dict[str, Any]:
        job = self._jobs.get(key)
        task = self._tasks.get(key)
        if task is not None and not task.done():
            task.cancel()
        if job is not None:
            job["state"] = "cancelled"
            job["error"] = "用户取消"
        return job or {"key": key, "state": "cancelled"}

    async def _run(self, key: str, url: str, job: dict[str, Any]) -> None:
        item = self._def(key)
        target = self._target(key)
        part = target.with_suffix(target.suffix + ".part")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True, verify=False) as client:
                urls = self._part_urls(key)
                if urls:
                    job["parts"] = [{"index": i + 1, "received": 0, "total": 0, "percent": 0, "state": "waiting"} for i in range(len(urls))]
                    sem = asyncio.Semaphore(10)

                    async def one(idx: int, u: str) -> Path:
                        cp = target.with_suffix(target.suffix + f".part{idx:02d}")
                        info = job["parts"][idx - 1]
                        async with sem:
                            info["state"] = "downloading"
                            async with client.stream("GET", u) as resp:
                                resp.raise_for_status()
                                total = int(resp.headers.get("content-length") or 0)
                                info["total"] = total
                                with cp.open("wb") as fh:
                                    async for chunk in resp.aiter_bytes(1024 * 256):
                                        if not chunk:
                                            continue
                                        fh.write(chunk)
                                        info["received"] += len(chunk)
                                        info["percent"] = int(info["received"] * 100 / total) if total else 0
                                        job["received"] = sum(x["received"] for x in job["parts"])
                                        job["percent"] = int(sum(x["percent"] for x in job["parts"]) / len(job["parts"]))
                            info["state"] = "done"
                            info["percent"] = 100
                        return cp

                    chunks = list(await asyncio.gather(*(one(i + 1, u) for i, u in enumerate(urls))))
                    job["state"] = "installing"
                    with target.open("wb") as out:
                        for cp in chunks:
                            with cp.open("rb") as fh:
                                shutil.copyfileobj(fh, out)
                            cp.unlink(missing_ok=True)
                else:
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
        except asyncio.CancelledError:
            job["state"] = "cancelled"
            job["error"] = "用户取消"
            try:
                for cp in self.cache.glob(target.name + ".part*"):
                    cp.unlink(missing_ok=True)
            except OSError:
                pass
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
        elif item["kind"] in {"zip", "zip-overlay"}:
            with zipfile.ZipFile(archive) as zf:
                for info in zf.infolist():
                    try:
                        zf.extract(info, dest)
                    except PermissionError:
                        # Windows 可能锁住正在运行的 exe/dll；保留旧文件，不中断安装。
                        continue


_MANAGERS: dict[str, DependencyManager] = {}


def manager_for(data_dir: str | Path) -> DependencyManager:
    key = str(Path(data_dir).resolve())
    if key not in _MANAGERS:
        _MANAGERS[key] = DependencyManager(key)
    return _MANAGERS[key]
