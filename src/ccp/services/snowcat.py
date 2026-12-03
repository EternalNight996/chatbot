"""SnowCat 协议端最小启停管理器（Windows）。

只做三件事：查 3010、启动便携 SnowCat、停止便携 SnowCat。
不修改 SnowCat 源码，不碰官方 QQ 进程，只操作便携目录下的 QQ.exe。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class SnowCatManager:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(
            root
            or os.environ.get("CCP_SNOWCAT_DIR")
            or r"D:\SnowCat.Portable"
        )
        self.shell = self.root / "SnowCat.9.9.37-54395.Shell"
        self.start_script = self.root / "start-snowcat.ps1"

    def _qq_version(self) -> str:
        roots = [self.shell / "versions"]
        for parent in (Path(r"C:\Program Files\Tencent\QQNT\versions"),):
            roots.append(parent)
        for root in roots:
            try:
                for item in sorted(root.iterdir(), reverse=True):
                    pkg = item / "resources" / "app" / "package.json"
                    if pkg.exists():
                        data = json.loads(pkg.read_text(encoding="utf-8", errors="ignore"))
                        version = str(data.get("version") or item.name).strip()
                        if version:
                            return version
            except OSError:
                continue
        return ""

    def status(self) -> dict:
        running = _port_open(3010)
        webui = _port_open(6099)
        qq_version = self._qq_version()
        compatible = qq_version.startswith("9.9.37") or not qq_version
        webui_token = ""
        try:
            data = json.loads((self.shell / "config" / "webui.json").read_text(encoding="utf-8", errors="ignore"))
            webui_token = str(data.get("token") or "")
        except OSError:
            pass
        return {
            "id": "snowcat",
            "name": "SnowCat",
            "running": running,
            "webui": webui,
            "port": 3010,
            "root": str(self.root),
            "qq_version": qq_version,
            "compatible": compatible,
            "webui_token": webui_token,
            "can_start": self.start_script.exists(),
            "reason": "" if self.start_script.exists() else "start_script_missing",
        }

    def _portable_running(self) -> bool:
        if sys.platform != "win32" or not self.shell.exists():
            return False
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                 "Get-Process QQ -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '" + str(self.shell).replace("'", "''") + "\\*' } | Select-Object -First 1 | ForEach-Object { $_.Id }"],
                capture_output=True, text=True, timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return bool(result.stdout.strip())
        except Exception:
            return False

    def start(self) -> dict:
        if _port_open(3010):
            return {"ok": True, "state": "running", **self.status()}
        if _port_open(6099) or self._portable_running():
            return {"ok": True, "state": "starting", "reason": "already_starting", **self.status()}
        if not self.start_script.exists():
            return {"ok": False, "state": "missing", "reason": "start_script_missing", **self.status()}
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(self.start_script),
            ],
            cwd=str(self.root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        return {"ok": True, "state": "starting", **self.status()}

    def stop(self) -> dict:
        # 只停便携壳里的 QQ，不动用户自己的官方 QQ。
        if sys.platform == "win32" and self.shell.exists():
            script = (
                "$s='" + str(self.shell).replace("'", "''") + "'; "
                "Get-Process QQ -ErrorAction SilentlyContinue | "
                "Where-Object { $_.Path -like ($s + '\\*') } | "
                "Stop-Process -Force -ErrorAction SilentlyContinue"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return {"ok": True, "state": "stopped", **self.status()}

    def list_protocols(self) -> list[dict]:
        base = self.status()
        snow = {
            "id": "snowcat",
            "name": "SnowCat",
            "kind": "managed",
            "description": "QQ 9.9.37 便携协议，支持启动/停止",
            "running": base["running"],
            "webui": base["webui"],
            "port": base["port"],
            "webui_port": 6099,
            "webui_token": base.get("webui_token", ""),
            "qq_version": base.get("qq_version", ""),
            "compatible": base.get("compatible", True),
            "can_start": base["can_start"],
        }
        ext = {
            "id": "external",
            "name": "外部 OneBot",
            "kind": "external",
            "description": "已有 NapCat / Lagrange / 其他 OneBot，只填地址和 Token",
            "running": _port_open(int(os.environ.get("CCP_EXTERNAL_ONEBOT_PORT", "3010"))),
            "webui": False,
            "port": int(os.environ.get("CCP_EXTERNAL_ONEBOT_PORT", "3010")),
            "webui_port": 0,
            "webui_token": "",
            "qq_version": "",
            "compatible": True,
            "can_start": False,
        }
        return [snow, ext]

    def status_for(self, protocol_id: str) -> dict:
        for item in self.list_protocols():
            if item["id"] == protocol_id:
                return item
        raise KeyError(protocol_id)

    def start_for(self, protocol_id: str) -> dict:
        if protocol_id == "snowcat":
            return self.start()
        return {"ok": False, "state": "unsupported", "reason": "external_protocol_must_be_started_by_user"}

    def stop_for(self, protocol_id: str) -> dict:
        if protocol_id == "snowcat":
            return self.stop()
        return {"ok": False, "state": "unsupported", "reason": "external_protocol_must_be_stopped_by_user"}

    def ensure_onebot(self, port: int = 3010) -> dict:
        """通过 SnowCat WebUI 给当前登录账号自动补 3010 + webhook。

        不修改 QQ 登录态；SnowCat 会热应用 OneBot 配置。
        """
        import hashlib
        import json as _json
        import httpx

        try:
            token = _json.loads((self.shell / "config" / "webui.json").read_text(encoding="utf-8", errors="ignore")).get("token") or ""
        except OSError:
            token = ""
        if not token:
            return {"ok": False, "reason": "webui_token_missing"}
        try:
            login = httpx.post(
                "http://127.0.0.1:6099/api/auth/login",
                json={"hash": hashlib.sha256((token + ".napcat").encode()).hexdigest()},
                timeout=8,
            ).json()
            credential = ((login or {}).get("data") or {}).get("Credential") or ""
            if not credential:
                return {"ok": False, "reason": "webui_auth_failed"}
            headers = {"Authorization": "Bearer " + credential}
            got = httpx.post("http://127.0.0.1:6099/api/OB11Config/GetConfig", headers=headers, json={}, timeout=8).json()
            if int(got.get("code") or 0) != 0:
                return {"ok": False, "reason": str(got.get("message") or "not_login")}
            cfg = got.get("data") or {}
            network = cfg.get("network") if isinstance(cfg.get("network"), dict) else cfg
            servers = network.setdefault("httpServers", [])
            if not any(int(item.get("port") or 0) == port for item in servers):
                servers.append({
                    "name": "chatbot-http", "enable": True, "host": "127.0.0.1",
                    "port": port, "messagePostFormat": "array", "token": "chatbot-local",
                    "debug": False, "heartInterval": 30000,
                })
            clients = network.setdefault("httpClients", [])
            if not any(str(item.get("url") or "").endswith("/api/onebot/event") for item in clients):
                clients.append({
                    "name": "chatbot-webhook", "enable": True,
                    "url": "http://127.0.0.1:18787/api/onebot/event",
                    "messagePostFormat": "array", "token": "chatbot-local",
                    "reportSelfMessage": False, "debug": False, "heartInterval": 30000,
                })
            saved = httpx.post(
                "http://127.0.0.1:6099/api/OB11Config/SetConfig",
                headers=headers, json={"config": _json.dumps(cfg, ensure_ascii=False)}, timeout=8,
            ).json()
            if int(saved.get("code") or 0) != 0:
                return {"ok": False, "reason": str(saved.get("message") or "save_failed")}
            return {"ok": True, "port": port, "saved": True}
        except Exception as exc:
            return {"ok": False, "reason": type(exc).__name__, "detail": str(exc)[:200]}
