"""P0-3：OneBot 入站与 ingest 解耦 + 进程内去重 + 队列满 503。

这些用例只用假 db / 假 ingest，不依赖真实 OneBot 或控制面进程。
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ccp.adapters.onebot import OneBotAdapter
from ccp.api.routes import router


class FakeDB:
    """只回答 _resolve_bot 的那条查询。"""

    def __init__(self, work_state: str = "working") -> None:
        self.work_state = work_state
        self.queries: list[str] = []

    async def query(self, sql: str, params=()) -> list[dict]:
        self.queries.append(sql)
        return [
            {
                "id": "bot-1",
                "name": "值班机器人",
                "platform": "qq",
                "transport": "onebot",
                "config": json.dumps({"self_id": "10001"}),
                "work_state": self.work_state,
            }
        ]


class FakeIngest:
    """记录 emit 调用；delay 用来模拟慢速 ingest（LLM/落库）。"""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.calls: list[list[dict]] = []
        self.entered = asyncio.Event()

    async def emit(self, events: list[dict]) -> list[dict]:
        self.calls.append(events)
        self.entered.set()
        if self.delay:
            await asyncio.sleep(self.delay)
        return events


def message_event(message_id: int = 9001, text: str = "这个能退吗") -> dict:
    return {
        "post_type": "message",
        "message_type": "group",
        "message_id": message_id,
        "group_id": 111,
        "user_id": 555,
        "self_id": 10001,
        "time": 1700000000,
        "sender": {"nickname": "张三"},
        "message": [{"type": "text", "data": {"text": text}}],
    }


def recall_event(message_id: int = 9001) -> dict:
    return {
        "post_type": "notice",
        "notice_type": "group_recall",
        "group_id": 111,
        "user_id": 555,
        "message_id": message_id,
        "self_id": 10001,
    }


def build_adapter(ingest: FakeIngest, db: FakeDB | None = None, **kwargs) -> OneBotAdapter:
    return OneBotAdapter(
        ingest,
        db or FakeDB(),
        SimpleNamespace(),
        "http://onebot.local",
        **kwargs,
    )


async def _wait_until(predicate, timeout: float = 2.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return predicate()


# --------------------------------------------------------------- decoupling
async def test_handle_event_returns_under_200ms_with_slow_ingest():
    ingest = FakeIngest(delay=1.0)
    adapter = build_adapter(ingest)
    await adapter.start()
    try:
        started = time.perf_counter()
        result = await adapter.handle_event(message_event())
        elapsed = time.perf_counter() - started

        assert result == {"ok": True, "event": "message.received"}
        assert elapsed < 0.2, f"handle_event 阻塞了 {elapsed:.3f}s"
        assert await _wait_until(lambda: ingest.entered.is_set())
    finally:
        await adapter.stop()


async def test_same_message_id_ingested_only_once():
    ingest = FakeIngest()
    adapter = build_adapter(ingest)
    await adapter.start()
    try:
        results = [await adapter.handle_event(message_event(message_id=9001)) for _ in range(10)]

        assert results[0] == {"ok": True, "event": "message.received"}
        assert all(item == {"ok": True, "skipped": "duplicate"} for item in results[1:])
        assert await _wait_until(lambda: bool(ingest.calls))
        assert len(ingest.calls) == 1
        assert len(ingest.calls[0]) == 1
        assert ingest.calls[0][0]["payload"]["platform_msg_id"] == "9001"
    finally:
        await adapter.stop()
        assert adapter._seen  # 去重表有界且非空


async def test_recall_event_still_goes_through_queue():
    ingest = FakeIngest()
    adapter = build_adapter(ingest)
    await adapter.start()
    try:
        result = await adapter.handle_event(recall_event())

        assert result == {"ok": True, "event": "message.recalled"}
        assert await _wait_until(lambda: bool(ingest.calls))
        event = ingest.calls[0][0]
        assert event["kind"] == "message.recalled"
        assert event["session_id"] == "qq:group:111"
        assert event["payload"]["platform_msg_id"] == "9001"
    finally:
        await adapter.stop()


# --------------------------------------------------------------- backpressure
async def test_full_queue_returns_busy_without_blocking():
    ingest = FakeIngest(delay=30.0)
    adapter = build_adapter(ingest, queue_maxsize=1, drain_budget=0.05)
    await adapter.start()
    try:
        assert await adapter.handle_event(message_event(message_id=1)) == {
            "ok": True,
            "event": "message.received",
        }
        assert await _wait_until(lambda: ingest.entered.is_set())

        # worker 正被第一条占住，queue 容量 1：第二条入队，第三条必须立刻 busy。
        assert await adapter.handle_event(message_event(message_id=2)) == {
            "ok": True,
            "event": "message.received",
        }
        started = time.perf_counter()
        result = await adapter.handle_event(message_event(message_id=3))
        elapsed = time.perf_counter() - started

        assert result == {"ok": False, "busy": True}
        assert elapsed < 0.2, f"队列满时阻塞了 {elapsed:.3f}s"
        # 被拒的事件不能占用去重表，否则 OneBot 重试也会被当成重复丢掉。
        assert ("10001", "message", "3") not in adapter._seen
    finally:
        await adapter.stop()


def test_route_maps_busy_to_503():
    class BusyAdapter:
        async def handle_event(self, payload: dict) -> dict:
            return {"ok": False, "busy": True}

    app = FastAPI()
    app.state.ctx = SimpleNamespace(
        onebot=BusyAdapter(),
        settings=SimpleNamespace(onebot_token=""),
    )
    app.include_router(router, prefix="/api")

    with TestClient(app) as client:
        response = client.post("/api/onebot/event", json=message_event())

    assert response.status_code == 503, response.text
    assert response.json()["detail"] == "onebot_ingest_busy"


# ------------------------------------------------------------ alert wiring
async def test_inbound_observer_measures_worker_time():
    """inbound_timeout 必须测 worker 处理耗时；若只测路由入队，阈值永远打不中。"""
    ingest = FakeIngest(delay=0.15)
    adapter = build_adapter(ingest)
    seen: list[float] = []

    async def observe(elapsed: float) -> None:
        seen.append(elapsed)

    adapter.set_inbound_observer(observe)
    await adapter.start()
    try:
        result = await adapter.handle_event(message_event())

        assert result == {"ok": True, "event": "message.received"}
        assert await _wait_until(lambda: bool(seen))
        assert seen[0] >= 0.1, f"只测到 {seen[0]:.3f}s，计时没有覆盖 worker 处理"
    finally:
        await adapter.stop()
