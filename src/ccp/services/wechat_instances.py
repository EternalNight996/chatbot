"""微信协议实例：复制桥代码 + 独立端口 + 独立账号/窗口。

参考 SnowCat 实例：
- 每个实例一个目录、一份 server.py、一个端口、一个账号；
- 共享 wechatauto 虚拟环境，不重复存几十 MB 依赖；
- 启动/停止互不影响。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

BASE_PORT = 19501
PORT_STEP = 10


def _bridge_base() -> Path:
    env = os.environ.get("CCP_WECHAT_BRIDGE_DIR")
    if env:
        p = Path(env)
        if (p / "server.py").is_file():
            return p
    candidates = [
        Path.cwd() / "integrations" / "wechatauto_bridge",
        Path(__file__).resolve().parents[3] / "integrations" / "wechatauto_bridge",
    ]
    return next((p for p in candidates if (p / "server.py").is_file()), candidates[0])


def _data_root() -> Path:
    env = os.environ.get("CCP_DATA_DIR")
    base = Path(env) if env else Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "com.eternal.chatbot" / "control-plane"
    return base / "wechat-instances"


def _free_port(start: int) -> int:
    port = int(start)
    while port < 65535:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
        port += PORT_STEP
    raise RuntimeError("no_free_port")


class WeChatInstanceRegistry:
    def __init__(self) -> None:
        self.base = _bridge_base()
        self.root = _data_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self.store = self.root / "instances.json"
        self._proc: dict[str, subprocess.Popen] = {}

    def _load(self) -> list[dict]:
        if not self.store.is_file():
            return []
        try:
            data = json.loads(self.store.read_text(encoding="utf-8"))
            return list(data.get("items") or [])
        except Exception:
            return []

    def _save(self, items: list[dict]) -> None:
        tmp = self.store.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.store)

    def _python(self, root: Path) -> Path | str:
        candidate = root / ".venv" / "Scripts" / "python.exe"
        if candidate.is_file():
            return candidate
        shared = self.base / ".venv" / "Scripts" / "python.exe"
        return shared if shared.is_file() else (sys.executable or "python")

    async def _health(self, port: int, token: str, timeout: float = 20.0) -> dict:
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(f"http://127.0.0.1:{port}/health", headers={"X-Bridge-Token": token})
                data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                return {"ok": resp.status_code == 200 and bool(data.get("ok")), "status": resp.status_code, **data}
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:160]}

    async def list(self) -> list[dict]:
        items = self._load()
        result = []
        for item in items:
            proc = self._proc.get(item["id"])
            pid = proc.pid if proc is not None and proc.poll() is None else item.get("pid")
            health = await self._health(int(item["port"]), str(item.get("token") or "local-only"))
            result.append({**item, "pid": pid if health.get("status") else None, "health": health})
        return result

    async def create(self, *, name: str = "", account: str = "", hwnd: str = "") -> dict:
        items = self._load()
        index = 1
        used = {int(x.get("port") or 0) for x in items}
        while True:
            iid = f"wechat-{chr(96 + index)}"
            if iid not in {x.get("id") for x in items}:
                break
            index += 1
        port = _free_port(BASE_PORT + (index - 1) * PORT_STEP)
        while port in used:
            port = _free_port(port + PORT_STEP)
        root = self.root / iid
        root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.base / "server.py", root / "server.py")
        item = {
            "id": iid,
            "name": name or iid,
            "root": str(root),
            "port": port,
            "token": f"wechat-{iid}",
            "account": str(account or ""),
            "hwnd": str(hwnd or ""),
            "pid": None,
            "send_mode": "readonly",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        items.append(item)
        self._save(items)
        return item

    async def start(self, instance_id: str) -> dict:
        items = self._load()
        item = next((x for x in items if x.get("id") == instance_id), None)
        if item is None:
            raise KeyError(instance_id)
        root = Path(str(item["root"]))
        if not (root / "server.py").is_file():
            return {"ok": False, "state": "missing", "reason": "instance_server_missing"}
        # 协议代码升级后，启动前把基础 server.py 同步到实例目录，避免旧副本。
        try:
            shutil.copy2(self.base / "server.py", root / "server.py")
        except OSError:
            pass
        env = dict(os.environ)
        env.update({
            "WECHAT_BRIDGE_PORT": str(item["port"]),
            "WECHAT_BRIDGE_TOKEN": str(item.get("token") or "local-only"),
            "WECHAT_BRIDGE_READONLY": "0" if str(item.get("send_mode") or "readonly") != "readonly" else "1",
            "WECHAT_ACCOUNT": str(item.get("account") or ""),
            "WECHAT_HWND": str(item.get("hwnd") or ""),
        })
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            [str(self._python(root)), str(root / "server.py")],
            cwd=str(root), env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
        )
        self._proc[instance_id] = proc
        item["pid"] = proc.pid
        self._save(items)
        for _ in range(20):
            time.sleep(1.0)
            health = await self._health(int(item["port"]), str(item.get("token") or "local-only"))
            if health.get("ok") or health.get("status"):
                return {"ok": bool(health.get("ok")), "state": "running" if health.get("ok") else "waiting_wechat_login", **item, "health": health}
        return {"ok": False, "state": "timeout", **item}

    async def remove(self, instance_id: str, *, delete_root: bool = True) -> dict:
        await self.stop(instance_id)
        items = self._load()
        target = next((x for x in items if x.get("id") == instance_id), None)
        if target and delete_root:
            try:
                shutil.rmtree(Path(str(target.get("root") or "")), ignore_errors=True)
            except Exception:
                pass
        self._save([x for x in items if x.get("id") != instance_id])
        return {"ok": True, "removed": instance_id}

    async def set_send_mode(self, instance_id: str, mode: str) -> dict:
        items = self._load()
        item = next((x for x in items if x.get("id") == instance_id), None)
        if item is None:
            raise KeyError(instance_id)
        item["send_mode"] = "send" if str(mode) == "send" else "readonly"
        self._save(items)
        return item

    async def bind_account(self, instance_id: str, account: str, hwnd: str = "") -> dict:
        items = self._load()
        item = next((x for x in items if x.get("id") == instance_id), None)
        if item is None:
            raise KeyError(instance_id)
        item["account"] = str(account or "").strip()
        item["hwnd"] = str(hwnd or "").strip()
        self._save(items)
        return item

    async def stop(self, instance_id: str) -> dict:
        items_before = self._load()
        item_before = next((x for x in items_before if x.get("id") == instance_id), None)
        proc = self._proc.pop(instance_id, None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
        # ccp 重启后 _proc 会丢失；按实例端口回收残留进程，避免健康检查仍命中旧号。
        if item_before:
            try:
                port = int(item_before.get("port") or 0)
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     f"(Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue).OwningProcess"],
                    capture_output=True, text=True, timeout=8,
                ).stdout
                for raw in out.split():
                    if raw.strip().isdigit():
                        subprocess.run(["taskkill", "/PID", raw.strip(), "/F"], capture_output=True, timeout=5)
            except Exception:
                pass
        items = self._load()
        for item in items:
            if item.get("id") == instance_id:
                item["pid"] = None
        self._save(items)
        return {"ok": True, "state": "stopped"}


_REGISTRY: WeChatInstanceRegistry | None = None


def get_wechat_instances() -> WeChatInstanceRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = WeChatInstanceRegistry()
    return _REGISTRY
