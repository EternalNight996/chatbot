import asyncio
from types import SimpleNamespace

from ccp.services.watchdog import (
    PROBE_MISSES_REQUIRED,
    RESTART_BACKOFF_BASE,
    RESTART_GRACE_SECONDS,
    GatewayWatchdog,
)


class FakeSupervisor:
    def __init__(self) -> None:
        self.started = True
        self.ready = False
        self.starts = 0

    async def probe(self) -> bool:
        return self.ready

    async def start(self, wait: bool = True) -> bool:
        self.starts += 1
        return True


class Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def make(sup, clock):
    return GatewayWatchdog(
        settings=SimpleNamespace(gateway_admin_url=""),
        supervisor=sup,
        clock=clock,
    )


def test_single_probe_failure_does_not_restart():
    async def run():
        sup, clock = FakeSupervisor(), Clock()
        watchdog = make(sup, clock)
        for _ in range(PROBE_MISSES_REQUIRED - 1):
            await watchdog._tick()
        assert sup.starts == 0

    asyncio.run(run())


def test_consecutive_misses_restart_once_then_grace_and_backoff():
    async def run():
        sup, clock = FakeSupervisor(), Clock()
        watchdog = make(sup, clock)
        for _ in range(PROBE_MISSES_REQUIRED):
            await watchdog._tick()
        assert sup.starts == 1

        # 启动宽限期内即使探测继续失败也不再拉起
        clock.now += 20
        await watchdog._tick()
        assert sup.starts == 1

        # 宽限期过、退避到期后才允许第二次拉起
        clock.now += RESTART_GRACE_SECONDS
        await watchdog._tick()
        assert sup.starts == 2

        # 第二次拉起后的退避是 60s，宽限期内不重复拉起
        clock.now += RESTART_BACKOFF_BASE
        await watchdog._tick()
        assert sup.starts == 2

    asyncio.run(run())


def test_ready_resets_miss_counter():
    async def run():
        sup, clock = FakeSupervisor(), Clock()
        watchdog = make(sup, clock)
        await watchdog._tick()
        await watchdog._tick()
        assert sup.starts == 0
        sup.ready = True
        await watchdog._tick()
        assert watchdog._not_ready == 0
        sup.ready = False
        await watchdog._tick()
        await watchdog._tick()
        assert sup.starts == 0
        await watchdog._tick()
        assert sup.starts == 1

    asyncio.run(run())
