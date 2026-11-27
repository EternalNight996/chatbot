"""D17：GatewaySupervisor 先 HTTP 探测，外部网关已可用时只接管不启动。"""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ccp.gateway import GatewaySupervisor


def make_supervisor(tmp_path: Path) -> GatewaySupervisor:
    return GatewaySupervisor(
        "node index.mjs",
        "",
        "http://127.0.0.1:3000/get_login_info",
        "",
        log_path=tmp_path / "gateway.log",
    )


def test_probe_uses_http_even_when_child_exited(tmp_path):
    sup = make_supervisor(tmp_path)
    sup._proc = SimpleNamespace(pid=99, returncode=1)

    async def http_ok():
        return True

    sup._probe_http = http_ok
    assert asyncio.run(sup.probe()) is True
    assert sup.running is True


def test_start_adopts_external_gateway_without_kill_or_spawn(tmp_path):
    sup = make_supervisor(tmp_path)
    calls: list[str] = []

    async def http_ok():
        return True

    async def cleanup():
        calls.append("cleanup")

    async def no_spawn(*args, **kwargs):
        raise AssertionError("must not spawn when external gateway is ready")

    sup._probe_http = http_ok
    sup._kill_nodes_under_cwd = cleanup

    with patch("ccp.gateway.asyncio.create_subprocess_shell", no_spawn):
        assert asyncio.run(sup.start()) is True

    assert calls == []
    assert sup._adopted is True
    assert sup.status()["running"] is True
    assert sup.status()["adopted"] is True


def test_start_spawns_only_after_http_failure(tmp_path):
    sup = make_supervisor(tmp_path)

    async def http_down():
        return False

    async def ready():
        return True

    fake_proc = SimpleNamespace(pid=123, returncode=None)
    spawned: list[tuple] = []

    async def spawn(*args, **kwargs):
        spawned.append((args, kwargs))
        return fake_proc

    sup._probe_http = http_down
    sup._wait_ready = ready

    with patch("ccp.gateway.asyncio.create_subprocess_shell", spawn):
        assert asyncio.run(sup.start()) is True

    assert len(spawned) == 1
    assert sup._adopted is False


def test_stop_adopted_does_not_kill_external_node(tmp_path):
    sup = make_supervisor(tmp_path)
    sup._adopted = True
    sup._ready = True
    calls: list[tuple] = []

    async def run_cmd(*args):
        calls.append(args)

    sup._run_cmd = run_cmd
    asyncio.run(sup.stop())
    assert calls == []
    assert sup.status()["adopted"] is False
