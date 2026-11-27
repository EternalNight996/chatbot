import asyncio
from pathlib import Path
from unittest.mock import patch

from ccp.gateway import GatewaySupervisor

LOG = Path("tests") / "_gateway_cleanup_test.log"


def make_supervisor():
    return GatewaySupervisor(
        r".\node.exe index.mjs",
        r"D:\Chatbot\driver\snowluma",
        "",
        "",
        log_path=LOG,
    )


def test_stop_kills_orphan_node_under_cwd():
    sup = make_supervisor()
    calls = []

    async def fake_run(*args):
        calls.append(args)

    sup._run_cmd = fake_run
    sup._proc = None

    with patch("ccp.gateway.sys.platform", "win32"):
        asyncio.run(sup.stop())

    assert calls, "stop() must invoke node cleanup"
    script = calls[0][-1]
    assert "index.mjs" in script
    assert r"D:\Chatbot\driver\snowluma" in script
    assert "ExecutablePath" in script


def test_cleanup_is_noop_without_cwd():
    sup = GatewaySupervisor(r".\node.exe index.mjs", "", "", "", log_path=LOG)
    calls = []

    async def fake_run(*args):
        calls.append(args)

    sup._run_cmd = fake_run
    with patch("ccp.gateway.sys.platform", "win32"):
        asyncio.run(sup._kill_nodes_under_cwd())
    assert calls == []
