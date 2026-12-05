"""依赖分片下载：缓存复用 / Range 断点续传 / 单片重试 / 取消保留。

全部用 httpx.MockTransport + tmp_path，不联网、不碰真实缓存目录。
"""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest

from ccp.services import deps

PAYLOADS = [b"A" * 128, b"B" * 64, b"C" * 32]
CACHE_NAME = "test.bundle.zip"


class FakeServer:
    """可编排的假分片服务端：记录请求，支持 206/200/500 与 HEAD 探测。"""

    def __init__(self, payloads, support_range: bool = True, fail_plan: dict[str, int] | None = None, head_status: int = 200) -> None:
        self.payloads = list(payloads)
        self.support_range = support_range
        self.fail_plan = dict(fail_plan or {})
        self.head_status = head_status
        self.requests: list[tuple[str, str, str | None]] = []

    def _index(self, path: str) -> int:
        return int(path.rsplit(".", 1)[-1]) - 1

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        rng = request.headers.get("range")
        self.requests.append((request.method, path, rng))
        payload = self.payloads[self._index(path)]
        if request.method == "HEAD":
            if self.head_status != 200:
                return httpx.Response(self.head_status, content=b"head blocked")
            return httpx.Response(200, headers={"content-length": str(len(payload)), "accept-ranges": "bytes"})
        if self.fail_plan.get(path, 0) > 0:
            self.fail_plan[path] -= 1
            return httpx.Response(500, content=b"boom")
        start = 0
        if rng and self.support_range:
            start = int(rng.split("=", 1)[1].split("-", 1)[0])
            if start >= len(payload):
                return httpx.Response(416, headers={"content-range": "bytes */%d" % len(payload)})
        if start:
            body = payload[start:]
            return httpx.Response(206, content=body, headers={
                "content-range": "bytes %d-%d/%d" % (start, len(payload) - 1, len(payload)),
                "content-length": str(len(body)),
            })
        return httpx.Response(200, content=payload, headers={"content-length": str(len(payload))})

    def gets(self, suffix: str | None = None) -> list[tuple[str, str, str | None]]:
        rows = [r for r in self.requests if r[0] == "GET"]
        if suffix:
            rows = [r for r in rows if r[1].endswith(suffix)]
        return rows


@pytest.fixture
def dep_key(monkeypatch) -> str:
    key = "resume-test"
    monkeypatch.delenv("CHATBOT_TEST_DEPS_URL", raising=False)
    monkeypatch.setitem(deps.CATALOG, key, {
        "name": "测试依赖",
        "size_mb": 1,
        "filename": CACHE_NAME,
        "url_env": "CHATBOT_TEST_DEPS_URL",
        "default_url": "https://test.invalid/deps/test.bundle.zip",
        "part_count": 3,
        "part_name": "test.bundle.zip.{:02d}",
        "kind": "zip",
        "install_dir": "test",
    })
    return key


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATBOT_DOWNLOAD_CONCURRENCY", "3")
    mgr = deps.DependencyManager(tmp_path)
    mgr.retry_backoff = 0.0  # 测试注入 0 退避
    calls: list[tuple[str, bytes]] = []

    def fake_install(key: str, archive) -> None:
        calls.append((key, archive.read_bytes()))

    monkeypatch.setattr(mgr, "_install", fake_install)
    mgr.install_calls = calls
    return mgr


async def _run_job(mgr, key: str, force: bool = False, timeout: float = 15.0) -> dict:
    job = await mgr.start(key, force=force)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if job.get("state") in {"ready", "error", "cancelled"}:
            return job
        await asyncio.sleep(0.01)
    raise AssertionError("job 超时：%r" % (job,))


async def test_skips_complete_parts_and_merges(dep_key, manager):
    server = FakeServer(PAYLOADS)
    manager.transport = httpx.MockTransport(server.handler)
    manager._part_path(dep_key, 1).write_bytes(PAYLOADS[0])
    manager._part_path(dep_key, 2).write_bytes(PAYLOADS[1])

    job = await _run_job(manager, dep_key)

    assert job["state"] == "ready", job
    # 只请求缺失的第三片
    assert [g[1] for g in server.gets()] == ["/deps/test.bundle.zip.03"]
    target = manager._target(dep_key)
    assert target.read_bytes() == b"".join(PAYLOADS)
    for index in (1, 2, 3):
        assert not manager._part_path(dep_key, index).exists()
    assert manager.install_calls == [(dep_key, b"".join(PAYLOADS))]
    states = {p["index"]: p["state"] for p in job["parts"]}
    assert states == {1: "cached", 2: "cached", 3: "done"}


async def test_range_resume_only_appends_remaining_bytes(dep_key, manager):
    server = FakeServer(PAYLOADS)
    manager.transport = httpx.MockTransport(server.handler)
    manager._part_path(dep_key, 1).write_bytes(PAYLOADS[0][:50])

    job = await _run_job(manager, dep_key)

    assert job["state"] == "ready", job
    part1_gets = server.gets(".01")
    assert len(part1_gets) == 1
    assert part1_gets[0][2] == "bytes=50-"
    assert manager._target(dep_key).read_bytes() == b"".join(PAYLOADS)
    assert job["parts"][0]["state"] == "done"


async def test_part_retries_after_500(dep_key, manager):
    server = FakeServer(PAYLOADS, fail_plan={"/deps/test.bundle.zip.02": 1})
    manager.transport = httpx.MockTransport(server.handler)

    job = await _run_job(manager, dep_key)

    assert job["state"] == "ready", job
    assert len(server.gets(".02")) == 2
    assert manager._target(dep_key).read_bytes() == b"".join(PAYLOADS)


async def test_five_failures_keep_other_parts_on_disk(dep_key, manager):
    server = FakeServer(PAYLOADS, fail_plan={"/deps/test.bundle.zip.02": 99})
    manager.transport = httpx.MockTransport(server.handler)

    job = await _run_job(manager, dep_key)

    assert job["state"] == "error"
    assert job["error"]
    assert len(server.gets(".02")) == 5
    # 其他片已下载的字节保留，正式 zip 未生成，安装未执行
    assert manager._part_path(dep_key, 1).read_bytes() == PAYLOADS[0]
    assert manager._part_path(dep_key, 3).read_bytes() == PAYLOADS[2]
    assert not manager._target(dep_key).exists()
    assert manager.install_calls == []
    states = {p["index"]: p["state"] for p in job["parts"]}
    assert states[1] == "done" and states[2] == "error" and states[3] == "done"


async def test_force_clears_parts_and_restarts_from_zero(dep_key, manager):
    server = FakeServer(PAYLOADS)
    manager.transport = httpx.MockTransport(server.handler)
    manager._part_path(dep_key, 1).write_bytes(b"x" * 10)
    manager._part_path(dep_key, 2).write_bytes(PAYLOADS[1])

    job = await _run_job(manager, dep_key, force=True)

    assert job["state"] == "ready", job
    assert all(g[2] is None for g in server.gets())
    assert manager._target(dep_key).read_bytes() == b"".join(PAYLOADS)


def test_status_exposes_part_cache(dep_key, manager):
    manager._part_path(dep_key, 1).write_bytes(PAYLOADS[0])
    manager._part_path(dep_key, 2).write_bytes(b"")
    status = manager.status(dep_key)

    assert status["part_count"] == 3
    assert status["cached_parts"] == 1
    assert status["partial_bytes"] == len(PAYLOADS[0])
    assert status["cached_bytes"] >= len(PAYLOADS[0])
    assert status["cached"] is False
    # 保留原有字段
    for field in ("key", "name", "size_mb", "url", "installed", "install_dir", "job"):
        assert field in status


async def test_416_uses_content_range_to_keep_complete_part(dep_key, manager):
    # HEAD 全部失败：已完整的 part01 只能靠 416 的 Content-Range 判定，不能整片重下。
    server = FakeServer(PAYLOADS, head_status=403)
    manager.transport = httpx.MockTransport(server.handler)
    manager._part_path(dep_key, 1).write_bytes(PAYLOADS[0])

    job = await _run_job(manager, dep_key)

    assert job["state"] == "ready", job
    part1_gets = server.gets(".01")
    assert len(part1_gets) == 1 and part1_gets[0][2] == "bytes=%d-" % len(PAYLOADS[0])
    assert job["parts"][0]["state"] == "cached"
    assert manager._target(dep_key).read_bytes() == b"".join(PAYLOADS)


async def test_416_truncates_part_larger_than_remote(dep_key, manager):
    server = FakeServer(PAYLOADS, head_status=403)
    manager.transport = httpx.MockTransport(server.handler)
    manager._part_path(dep_key, 1).write_bytes(PAYLOADS[0] + b"garbage")

    job = await _run_job(manager, dep_key)

    assert job["state"] == "ready", job
    # 只发一次越界 Range 请求，然后用 416 的 Content-Range 截断到远端长度
    assert len(server.gets(".01")) == 1
    assert manager._target(dep_key).read_bytes() == b"".join(PAYLOADS)


async def test_start_waits_for_inflight_task_before_restart(dep_key, manager):
    # 取消后立刻再点下载：start() 必须等旧任务收尾，避免两个任务同时追写分片。
    finished: list[str] = []

    async def slow():
        await asyncio.sleep(0.05)
        finished.append("old")

    old = asyncio.create_task(slow())
    manager._tasks[dep_key] = old
    server = FakeServer(PAYLOADS)
    manager.transport = httpx.MockTransport(server.handler)

    job = await manager.start(dep_key)
    assert finished == ["old"]
    assert job["state"] == "downloading"
    for _ in range(300):
        if job.get("state") in {"ready", "error", "cancelled"}:
            break
        await asyncio.sleep(0.01)
    assert job["state"] == "ready", job
    assert manager._target(dep_key).read_bytes() == b"".join(PAYLOADS)


async def test_single_file_mode_supports_range_resume(tmp_path, monkeypatch):
    key = "single-test"
    payload = b"S" * 200
    monkeypatch.delenv("CHATBOT_SINGLE_TEST_URL", raising=False)
    monkeypatch.setitem(deps.CATALOG, key, {
        "name": "单文件测试",
        "size_mb": 1,
        "filename": "single.zip",
        "url_env": "CHATBOT_SINGLE_TEST_URL",
        "default_url": "https://test.invalid/deps/single.zip",
        "kind": "zip",
        "install_dir": "single",
    })
    ranges: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": str(len(payload))})
        rng = request.headers.get("range")
        ranges.append(rng)
        if rng:
            start = int(rng.split("=", 1)[1].split("-", 1)[0])
            body = payload[start:]
            return httpx.Response(206, content=body, headers={
                "content-range": "bytes %d-%d/%d" % (start, len(payload) - 1, len(payload)),
                "content-length": str(len(body)),
            })
        return httpx.Response(200, content=payload, headers={"content-length": str(len(payload))})

    mgr = deps.DependencyManager(tmp_path)
    mgr.retry_backoff = 0.0
    mgr.transport = httpx.MockTransport(handler)
    calls: list[bytes] = []
    monkeypatch.setattr(mgr, "_install", lambda k, a: calls.append(a.read_bytes()))
    mgr._single_part(key).write_bytes(payload[:120])

    job = await _run_job(mgr, key)

    assert job["state"] == "ready", job
    assert ranges == ["bytes=120-"]
    assert mgr._target(key).read_bytes() == payload
    assert calls == [payload]
    assert not mgr._single_part(key).exists()

def test_memory_version_mismatch_is_not_installed(tmp_path, monkeypatch):
    from ccp.services.deps import DependencyManager

    monkeypatch.setenv("CHATBOT_MEMORY_RUNTIME_DIR", str(tmp_path / "shared-memory-runtime"))
    manager = DependencyManager(tmp_path)
    dest = manager._dest("memory")
    dest.mkdir(parents=True)
    (dest / "package.json").write_text('{"version": "0.58.0"}', encoding="utf-8")
    status = manager.status("memory")
    assert status["installed"] is False
    assert status["installed_version"] == "0.58.0"
    (dest / "package.json").write_text('{"version": "0.58.2"}', encoding="utf-8")
    status = manager.status("memory")
    assert status["installed"] is True
    assert status["installed_version"] == "0.58.2"
