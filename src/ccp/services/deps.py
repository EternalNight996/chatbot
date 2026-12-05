"""软件依赖的在线下载、缓存与解压（不碰用户 QQ 数据）。

下载策略（多片包 part01..partNN）：
- 每片单独缓存到 <cache>/<filename>.partNN，已下载的字节不会被下一次启动截断；
- 启动时先 HEAD 探测远端大小：本地已完整则跳过、本地过大则删除重下、其余发 Range 续传；
- 单片最多重试 5 次（指数退避），单片失败不影响其他片；
- 取消/失败只标记 job 状态，分片保留，用户再点继续时从断点接着下；
- 全部片齐了按编号顺序合并成正式 zip，再解压安装。

单文件包（snowcat 等）用 <cache>/<filename>.part 同样支持 Range 续传。
"""
from __future__ import annotations

import asyncio
import json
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
        "version": "0.58.2",
        "size_mb": 56,
        "filename": "memory-eternal-0.58.2-standalone.zip",
        "url_env": "CHATBOT_MEMORY_URL",
        "default_url": "https://github.com/EternalNight996/chatbot/releases/download/deps-v2/memory-eternal-0.58.2-standalone.zip",
        "part_count": 3,
        "part_name": "memory-eternal-0.58.2-standalone.zip.{:02d}",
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

# 读超时视为“卡住”，交给单片重试逻辑重连；连接/写入/取池各自设上限。
DOWNLOAD_TIMEOUT = httpx.Timeout(connect=30.0, read=60.0, write=30.0, pool=30.0)
MAX_ATTEMPTS = 5
DEFAULT_CONCURRENCY = 4
CHUNK_SIZE = 64 * 1024
MERGE_CHUNK = 4 * 1024 * 1024


def _describe(exc: BaseException | None) -> str:
    """异常的可读文案；ReadTimeout 之类 str() 可能为空，至少给出类型名。"""
    if exc is None:
        return "unknown"
    text = str(exc).strip()
    return "%s: %s" % (type(exc).__name__, text) if text else type(exc).__name__


def shared_memory_runtime() -> Path:
    """memory-eternal 运行时放在用户级共享目录，安装一次供所有项目复用。"""
    raw = os.environ.get("CHATBOT_MEMORY_RUNTIME_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    version = str(CATALOG.get("memory", {}).get("version") or "current")
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "memory-eternal" / "runtime" / version
    return Path.home() / ".local" / "share" / "memory-eternal" / "runtime" / version


class DependencyManager:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.cache = self.data_dir / "deps-cache"
        self.install = self.data_dir / "deps"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.install.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        # 测试注入点：httpx.MockTransport 替换真实网络；0 退避让重试立即执行。
        self.transport: httpx.AsyncBaseTransport | None = None
        self.retry_backoff = float(os.environ.get("CHATBOT_DOWNLOAD_RETRY_DELAY", "1.0") or 1.0)
        self.max_attempts = MAX_ATTEMPTS

    # ----------------------------------------------------------- 目录与定义
    def _def(self, key: str) -> dict[str, Any]:
        item = CATALOG.get(str(key))
        if item is None:
            raise KeyError(key)
        return item

    def _target(self, key: str) -> Path:
        return self.cache / self._def(key)["filename"]

    def _part_count(self, key: str) -> int:
        try:
            return max(0, int(self._def(key).get("part_count") or 0))
        except (TypeError, ValueError):
            return 0

    def _part_path(self, key: str, index: int) -> Path:
        target = self._target(key)
        return target.with_name(target.name + ".part%02d" % index)

    def _part_paths(self, key: str) -> list[Path]:
        return [self._part_path(key, i) for i in range(1, self._part_count(key) + 1)]

    def _single_part(self, key: str) -> Path:
        target = self._target(key)
        return target.with_name(target.name + ".part")

    def _clear_cache(self, key: str) -> None:
        """force=True 时清掉正式文件与全部分片/临时合并文件。"""
        target = self._target(key)
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        for path in self.cache.glob(target.name + "*"):
            try:
                if path.is_file():
                    path.unlink(missing_ok=True)
            except OSError:
                pass

    def _dest(self, key: str) -> Path:
        if key == "memory":
            return shared_memory_runtime()
        return self.install / self._def(key)["install_dir"]

    def _installed_version(self, key: str) -> str:
        item = self._def(key)
        dest = self._dest(key)
        for candidate in (dest / "package.json", dest / "package" / "package.json"):
            if not candidate.is_file():
                continue
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
            except Exception:
                continue
            version = str(data.get("version") or "").strip()
            if version:
                return version
        return ""

    def _installed(self, key: str) -> bool:
        item = self._def(key)
        dest = self._dest(key)
        if key == "memory":
            expected = str(item.get("version") or "").strip()
            version = self._installed_version(key)
            if expected:
                return version == expected
            return bool(version) or (dest / "index.js").is_file() or (dest / "package" / "index.js").is_file()
        if key == "snowcat":
            return any(dest.glob("*/QQ.exe")) or any(dest.glob("*/static/index.html"))
        if key == "qq":
            return any(dest.glob("*/versions/*/QQ.exe")) or any(dest.glob("*/versions/*/resources/app")) or any(dest.glob("*/versions/*"))
        return dest.exists()

    # ----------------------------------------------------------- 状态
    def status(self, key: str) -> dict[str, Any]:
        item = self._def(key)
        url = os.environ.get(item["url_env"], "") or item.get("default_url", "")
        target = self._target(key)
        target_bytes = self._size(target)
        count = self._part_count(key)
        cached_parts = 0
        partial_bytes = 0
        if count:
            for path in self._part_paths(key):
                size = self._size(path)
                if size > 0:
                    cached_parts += 1
                    partial_bytes += size
        else:
            size = self._size(self._single_part(key))
            if size > 0:
                cached_parts = 1
                partial_bytes = size
        return {
            "key": key,
            "name": item["name"],
            "size_mb": item["size_mb"],
            "url": url,
            "url_configured": bool(url),
            "cached": target.is_file(),
            "installed": self._installed(key),
            "installed_version": self._installed_version(key) if key == "memory" else "",
            # 至少包含已缓存分片的字节数，前端用它做“继续下载”提示。
            "cached_bytes": target_bytes + partial_bytes,
            "install_dir": str(self._dest(key)),
            "job": self._jobs.get(key),
            "part_count": count,
            "cached_parts": cached_parts,
            "partial_bytes": partial_bytes,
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

    # ----------------------------------------------------------- 启动/取消
    async def start(self, key: str, force: bool = False) -> dict[str, Any]:
        item = self._def(key)
        if key in self._jobs and self._jobs[key].get("state") in {"downloading", "installing"}:
            return self._jobs[key]
        if self._installed(key) and not force:
            return {"key": key, "state": "ready", "already": True, "percent": 100, "received": 0, "total": 0, "error": ""}
        # 取消后马上再点下载：先等旧任务真正收尾（关闭分片文件/线程），避免同一分片被两个任务同时追加。
        old = self._tasks.get(key)
        if old is not None and not old.done():
            try:
                await asyncio.wait({old}, timeout=10.0)
            except asyncio.CancelledError:
                raise
        target = self._target(key)
        if force:
            # 只有显式 force 才丢弃缓存（分片/正式 zip 一起清），否则一律续传。
            self._clear_cache(key)
        elif target.is_file():
            if not self._installed(key):
                try:
                    await asyncio.to_thread(self._install, key, target)
                except Exception as exc:
                    return {"key": key, "state": "error", "error": str(exc)[:300], "percent": 0, "received": 0, "total": 0}
            return {"key": key, "state": "ready", "already": True, "percent": 100, "received": 0, "total": 0, "error": ""}
        url = os.environ.get(item["url_env"], "") or item.get("default_url", "")
        if not url:
            return {"key": key, "state": "error", "error": "url_not_configured"}
        job: dict[str, Any] = {
            "key": key,
            "state": "downloading",
            "received": 0,
            "total": 0,
            "percent": 0,
            "error": "",
            "started_at": time.time(),
            "part_count": self._part_count(key),
            "cached_parts": 0,
            "partial_bytes": 0,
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
        # 不删除 .partNN：取消后用户可继续下载，已下载字节全部保留。
        return job or {"key": key, "state": "cancelled"}

    # ----------------------------------------------------------- 下载主流程
    def _make_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=DOWNLOAD_TIMEOUT,
            follow_redirects=True,
            verify=False,
            transport=self.transport,
        )

    def _concurrency(self) -> int:
        raw = os.environ.get("CHATBOT_DOWNLOAD_CONCURRENCY", "")
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            value = DEFAULT_CONCURRENCY
        return max(1, min(10, value))

    async def _sleep(self, seconds: float) -> None:
        if seconds > 0:
            await asyncio.sleep(seconds)

    async def _run(self, key: str, url: str, job: dict[str, Any]) -> None:
        target = self._target(key)
        try:
            async with self._make_client() as client:
                urls = self._part_urls(key)
                if urls:
                    await self._download_parts(client, key, urls, job, target)
                else:
                    await self._download_single(client, key, url, job, target)
            job["state"] = "installing"
            await asyncio.to_thread(self._install, key, target)
            job["state"] = "ready"
            job["percent"] = 100
            job["error"] = ""
        except asyncio.CancelledError:
            # 只标记状态：分片文件保留，下次继续从断点下载。
            job["state"] = "cancelled"
            job["error"] = "用户取消"
        except Exception as exc:
            job["state"] = "error"
            job["error"] = str(exc)[:300]
            # 已下载/部分分片同样保留。

    async def _download_parts(self, client: httpx.AsyncClient, key: str, urls: list[str], job: dict[str, Any], target: Path) -> None:
        count = len(urls)
        paths = [self._part_path(key, i) for i in range(1, count + 1)]
        parts: list[dict[str, Any]] = []
        for index, path in enumerate(paths, start=1):
            size = self._size(path)
            parts.append({
                "index": index,
                "received": size,
                "total": 0,
                "percent": 0,
                "state": "cached" if size > 0 else "waiting",
                "cached": size > 0,
            })
        job["parts"] = parts
        job["part_count"] = count
        self._refresh_job(job)

        # HEAD 探测远端大小；失败不致命（GET 时从 Content-Length/Content-Range 再判断）。
        probe_sem = asyncio.Semaphore(self._concurrency())

        async def probe(index: int, part_url: str) -> int | None:
            size = await self._probe_size(client, part_url, probe_sem)
            if size:
                parts[index - 1]["total"] = size
                if not parts[index - 1]["received"]:
                    parts[index - 1]["percent"] = 0
                self._refresh_job(job)
            return size

        probed = await asyncio.gather(*(probe(i, u) for i, u in enumerate(urls, start=1)), return_exceptions=True)
        expected_sizes: list[int | None] = [None if isinstance(x, BaseException) else x for x in probed]

        sem = asyncio.Semaphore(self._concurrency())

        async def one(index: int, part_url: str) -> Path:
            info = parts[index - 1]
            path = paths[index - 1]
            expected = expected_sizes[index - 1]
            local = self._size(path)
            if expected and local == expected:
                self._mark_done(info, local, expected, cached=True)
                self._refresh_job(job)
                return path
            if expected and local > expected:
                self._safe_unlink(path)
                local = 0
                info["received"] = 0
            last_error: Exception | None = None
            for attempt in range(1, self.max_attempts + 1):
                info.pop("from_cache", None)
                local = self._size(path)
                info["received"] = local
                if expected and local == expected:
                    self._mark_done(info, local, expected, cached=True)
                    self._refresh_job(job)
                    return path
                try:
                    async with sem:
                        await self._fetch(client, part_url, path, info, job, expected)
                    size = self._size(path)
                    total = expected or int(info.get("total") or 0) or size
                    if expected and size != expected:
                        raise IOError("分片大小不符：%d != %d" % (size, expected))
                    if total and size != total:
                        raise IOError("分片大小不符：%d != %d" % (size, total))
                    self._mark_done(info, size, total, cached=bool(info.pop("from_cache", False)))
                    self._refresh_job(job)
                    return path
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # 单次尝试失败 → 退避后重试该片
                    last_error = exc
                    info["state"] = "error" if attempt >= self.max_attempts else "downloading"
                    info["error"] = _describe(exc)[:200]
                    self._refresh_job(job)
                    if attempt < self.max_attempts:
                        await self._sleep(self.retry_backoff * (2 ** (attempt - 1)))
            raise RuntimeError("第 %d 片下载失败：%s" % (index, _describe(last_error)[:200]))

        results = await asyncio.gather(*(one(i, u) for i, u in enumerate(urls, start=1)), return_exceptions=True)
        self._refresh_job(job)
        failures = [r for r in results if isinstance(r, BaseException)]
        if failures:
            first = failures[0]
            first_msg = str(first) if isinstance(first, RuntimeError) else _describe(first)
            raise RuntimeError("%d 个分片下载失败：%s" % (len(failures), first_msg[:300]))

        # 合并安装：按编号顺序写入临时 .merge，成功后替换正式 zip 并删除分片。
        job["state"] = "installing"
        await self._merge_parts(paths, target, job, expected_sizes)

    async def _merge_parts(self, paths: list[Path], target: Path, job: dict[str, Any], expected_sizes: list[int | None]) -> None:
        tmp = target.with_name(target.name + ".merge")
        try:
            with tmp.open("wb") as out:
                for i, path in enumerate(paths):
                    expected = expected_sizes[i] if i < len(expected_sizes) else None
                    size = self._size(path)
                    if expected and size != expected:
                        raise IOError("合并前校验失败：%s %d != %d" % (path.name, size, expected))
                    if size <= 0:
                        raise IOError("分片缺失：%s" % path.name)
                    with path.open("rb") as fh:
                        while True:
                            chunk = fh.read(MERGE_CHUNK)
                            if not chunk:
                                break
                            out.write(chunk)
                            await asyncio.sleep(0)  # 合并大文件时也响应取消
            tmp.replace(target)
        except asyncio.CancelledError:
            self._safe_unlink(tmp)
            job["state"] = "cancelled"
            raise
        except Exception:
            self._safe_unlink(tmp)
            raise
        for path in paths:
            self._safe_unlink(path)

    async def _download_single(self, client: httpx.AsyncClient, key: str, url: str, job: dict[str, Any], target: Path) -> None:
        part = self._single_part(key)
        expected = await self._probe_size(client, url, None)
        if expected:
            job["total"] = expected
        local = self._size(part)
        if expected and local == expected:
            part.replace(target)
            job["received"] = local
            job["total"] = expected
            job["percent"] = 100
            return
        if expected and local > expected:
            self._safe_unlink(part)
            local = 0
        job["received"] = local
        info: dict[str, Any] = {
            "index": 1,
            "received": local,
            "total": expected or 0,
            "percent": int(local * 100 / expected) if expected else 0,
            "state": "cached" if local > 0 else "waiting",
        }
        job["parts"] = [info]
        self._refresh_job(job)
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            local = self._size(part)
            info["received"] = local
            try:
                await self._fetch(client, url, part, info, job, expected)
                size = self._size(part)
                total = expected or int(info.get("total") or 0) or size
                if expected and size != expected:
                    raise IOError("文件大小不符：%d != %d" % (size, expected))
                if total and size != total:
                    raise IOError("文件大小不符：%d != %d" % (size, total))
                info.update({"received": size, "total": total or size, "percent": 100, "state": "done"})
                part.replace(target)
                self._refresh_job(job)
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_error = exc
                info["state"] = "error" if attempt >= self.max_attempts else "downloading"
                info["error"] = _describe(exc)[:200]
                self._refresh_job(job)
                if attempt < self.max_attempts:
                    await self._sleep(self.retry_backoff * (2 ** (attempt - 1)))
        raise RuntimeError("下载失败：%s" % _describe(last_error)[:200])

    async def _probe_total(self, client: httpx.AsyncClient, url: str) -> int | None:
        """HEAD 失败或收到 416 时，用 1 字节 Range 探测远端总大小（不读响应体）。"""
        try:
            async with client.stream("GET", url, headers={"Accept-Encoding": "identity", "Range": "bytes=0-0"}) as resp:
                if resp.status_code == 206:
                    return self._range_total(resp.headers.get("content-range")) or None
                if resp.status_code == 200:
                    # 服务端不支持 Range，Content-Length 就是完整大小
                    return int(resp.headers.get("content-length") or 0) or None
                return None
        except Exception:
            return None

    async def _probe_size(self, client: httpx.AsyncClient, url: str, sem: asyncio.Semaphore | None) -> int | None:
        async def run() -> int | None:
            try:
                resp = await client.head(url, headers={"Accept-Encoding": "identity"})
                if resp.status_code >= 400:
                    return None
                length = int(resp.headers.get("content-length") or 0)
                return length or None
            except Exception:
                return None

        if sem is None:
            return await run()
        async with sem:
            return await run()

    async def _fetch(self, client: httpx.AsyncClient, url: str, path: Path, info: dict[str, Any], job: dict[str, Any], expected: int | None = None) -> None:
        """单次 HTTP 拉取：本地有字节就带 Range，按 206/200/416 决定追加还是重下。"""
        local = self._size(path)
        headers = {"Accept-Encoding": "identity"}
        if local:
            headers["Range"] = "bytes=%d-" % local
        async with client.stream("GET", url, headers=headers) as resp:
            status = resp.status_code
            if status == 416:
                # 416 = 本地 >= 远端（Range 起点越界）。优先读 Content-Range: bytes */<total>，
                # 拿不到再用 1 字节 Range 探测，最后才谨慎重下这一片。
                total = self._range_total(resp.headers.get("content-range")) or expected or 0
                if not total:
                    total = await self._probe_total(client, url)
                if total and local == total:
                    # 已下载的字节正好就是完整分片：直接标完成，不再重复下载。
                    self._mark_done(info, local, total, cached=True)
                    info["from_cache"] = True
                    self._refresh_job(job)
                    return
                if total and local > total:
                    # 本地比远端长：截断到远端长度，保留前缀，不整片重下。
                    try:
                        with path.open("r+b") as fh:
                            fh.truncate(total)
                    except OSError:
                        self._safe_unlink(path)
                        info["received"] = 0
                        if local:
                            await self._fetch(client, url, path, info, job, expected)
                            return
                        resp.raise_for_status()
                        return
                    self._mark_done(info, total, total, cached=True)
                    info["from_cache"] = True
                    self._refresh_job(job)
                    return
                # 远端长度确实未知/请求异常：只能重下这一片（其他片不受影响）。
                self._safe_unlink(path)
                info["received"] = 0
                if local:
                    await self._fetch(client, url, path, info, job, expected)
                    return
                resp.raise_for_status()
                return
            if status == 206:
                total = self._range_total(resp.headers.get("content-range"))
                if total:
                    info["total"] = total
                    expected = expected or total
                mode = "ab"
                info["received"] = local
            elif status == 200:
                resp.raise_for_status()
                # 服务器不支持/忽略 Range：清空从头写
                mode = "wb"
                content_length = int(resp.headers.get("content-length") or 0)
                info["total"] = content_length or expected or 0
                expected = expected or content_length or None
                info["received"] = 0
            else:
                resp.raise_for_status()
                return
            with path.open(mode) as fh:
                async for chunk in resp.aiter_bytes(CHUNK_SIZE):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    info["received"] = int(info.get("received") or 0) + len(chunk)
                    total = int(info.get("total") or 0)
                    info["percent"] = min(100, int(info["received"] * 100 / total)) if total else 0
                    self._refresh_job(job)

    # ----------------------------------------------------------- 小工具
    def _refresh_job(self, job: dict[str, Any]) -> None:
        parts = job.get("parts") or []
        if parts:
            received = sum(int(p.get("received") or 0) for p in parts)
            total = sum(int(p.get("total") or 0) for p in parts)
            job["received"] = received
            job["total"] = total
            if total:
                job["percent"] = min(100, int(received * 100 / total))
            else:
                done = sum(1 for p in parts if p.get("state") in {"done", "cached"})
                job["percent"] = int(done * 100 / len(parts))
            job["cached_parts"] = sum(1 for p in parts if p.get("received") and p.get("state") in {"done", "cached"})
            job["partial_bytes"] = received
        else:
            total = int(job.get("total") or 0)
            received = int(job.get("received") or 0)
            job["percent"] = min(100, int(received * 100 / total)) if total else 0

    @staticmethod
    def _mark_done(info: dict[str, Any], size: int, total: int, cached: bool) -> None:
        info["received"] = size
        info["total"] = total or size
        info["percent"] = 100
        info["state"] = "cached" if cached else "done"
        info.pop("error", None)

    @staticmethod
    def _range_total(content_range: str | None) -> int:
        if not content_range:
            return 0
        try:
            total = content_range.rsplit("/", 1)[-1].strip()
            return int(total)
        except (ValueError, TypeError):
            return 0

    @staticmethod
    def _size(path: Path) -> int:
        try:
            return path.stat().st_size if path.is_file() else 0
        except OSError:
            return 0

    @staticmethod
    def _safe_unlink(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def _install(self, key: str, archive: Path) -> None:
        item = self._def(key)
        dest = self._dest(key)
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