"""个人微信协议桥管理（wechatauto）。

类比 SnowCat 实例：独立进程、固定端口、健康检查、启动/停止。
P0 只读；发送模式由 Bridge 的 WECHAT_BRIDGE_READONLY 控制。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx


class WeChatBridgeService:
    def __init__(self, root: str | Path | None = None, *, port: int = 19501, token: str = "local-only") -> None:
        if root:
            base = Path(root)
        elif os.environ.get("CCP_WECHAT_BRIDGE_DIR"):
            base = Path(os.environ["CCP_WECHAT_BRIDGE_DIR"])
        else:
            candidates = [
                Path.cwd() / "integrations" / "wechatauto_bridge",
                Path(__file__).resolve().parents[3] / "integrations" / "wechatauto_bridge",
                Path.cwd() / "wechatauto_bridge",
            ]
            base = next((p for p in candidates if (p / "server.py").is_file()), candidates[0])
        self.root = base if base.is_absolute() else (Path.cwd() / base)
        self.port = int(port)
        self.token = str(token or "local-only")
        self._proc: subprocess.Popen | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _python(self) -> Path | str:
        candidate = self.root / ".venv" / "Scripts" / "python.exe"
        return candidate if candidate.is_file() else (sys.executable or "python")

    async def health(self) -> dict:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.get(self.url + "/health", headers={"X-Bridge-Token": self.token})
                data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                return {"ok": resp.status_code == 200 and bool(data.get("ok")), "status": resp.status_code, **data}
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:160]}

    async def start(self) -> dict:
        current = await self.health()
        if current.get("ok"):
            return {"ok": True, "state": "running", **current}
        script = self.root / "server.py"
        if not script.is_file():
            return {"ok": False, "state": "missing", "reason": "bridge_server_missing", "root": str(self.root)}
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        env = dict(os.environ)
        env.update({
            "WECHAT_BRIDGE_TOKEN": self.token,
            "WECHAT_BRIDGE_PORT": str(self.port),
            "WECHAT_BRIDGE_READONLY": "1",
        })
        self._proc = subprocess.Popen(
            [str(self._python()), str(script)],
            cwd=str(self.root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        for _ in range(20):
            time.sleep(1.0)
            state = await self.health()
            if state.get("ok") or state.get("status"):
                return {"ok": bool(state.get("ok")), "state": "starting" if not state.get("ok") else "running", **state}
        return {"ok": False, "state": "timeout", "pid": self._proc.pid, "root": str(self.root)}

    async def stop(self) -> dict:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None
            return {"ok": True, "state": "stopped"}
        return {"ok": True, "state": "not_started_by_ccp"}

    async def sessions(self, limit: int = 20) -> list[dict]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(self.url + "/sessions", params={"limit": int(limit)}, headers={"X-Bridge-Token": self.token})
            resp.raise_for_status()
            return list(resp.json().get("items") or [])

    async def messages(self, chat: str, limit: int = 30) -> list[dict]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(self.url + "/messages", params={"chat": str(chat), "limit": int(limit)}, headers={"X-Bridge-Token": self.token})
            resp.raise_for_status()
            return list(resp.json().get("items") or [])

    async def status(self) -> dict:
        return {
            "ok": True,
            "root": str(self.root),
            "port": self.port,
            "pid": self._proc.pid if self._proc is not None and self._proc.poll() is None else None,
            "health": await self.health(),
        }


_SERVICE: WeChatBridgeService | None = None


def get_wechat_bridge() -> WeChatBridgeService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = WeChatBridgeService()
    return _SERVICE
