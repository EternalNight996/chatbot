"""协议实例注册表：一套 SnowCat = 一个实例 = 一组端口。

只做元数据、状态和进程启停；机器人绑定由 bots.config.instance_id 记录。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


class InstanceRegistry:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "protocol_instances.json"
        self._ensure_defaults()

    def _defaults(self) -> list[dict]:
        return [
            {
                "id": "snowcat-a",
                "name": "SnowCat A",
                "kind": "snowcat",
                "root": os.environ.get("CCP_SNOWCAT_DIR") or r"D:\SnowCat.Portable",
                "webui_port": 6099,
                "onebot_port": 3200,
                "brain_port": 2200,
                "webui_token": "665805b520ce",
                "enabled": True,
            }
        ]

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict)]
        except (OSError, ValueError):
            pass
        return []

    def _write(self, items: list[dict]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def _ensure_defaults(self) -> None:
        items = self._read()
        if not items:
            self._write(self._defaults())
            return
        changed = False
        if not any(x.get("id") == "snowcat-a" for x in items):
            items.insert(0, self._defaults()[0])
            changed = True
        if changed:
            self._write(items)

    def _actual_webui(self, root: str) -> tuple[int, str]:
        """读取实例目录里真实的 webui.json；重启后 token 会变，注册表必须跟它一致。"""
        base = Path(str(root or ""))
        try:
            for cfg in base.glob("*/config/webui.json"):
                data = json.loads(cfg.read_text(encoding="utf-8", errors="ignore"))
                return int(data.get("port") or 0), str(data.get("token") or "")
        except (OSError, ValueError):
            pass
        return 0, ""

    def list(self) -> list[dict]:
        import concurrent.futures

        rows = []
        for item in self._read():
            if item.get("enabled") is False:
                continue
            actual_port, actual_token = self._actual_webui(str(item.get("root") or ""))
            item = dict(item)
            if actual_token:
                item["webui_token"] = actual_token
            if actual_port:
                # 目录里的端口可能是 WebUI 默认值；以注册表端口为准，避免误导。
                item["webui_file_port"] = actual_port
            rows.append(item)

        def probe(item):
            webui = int(item.get("webui_port") or 0)
            onebot = int(item.get("onebot_port") or 0)
            return webui, onebot, _port_open(webui), _port_open(onebot)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(rows) or 1) as pool:
            probes = list(pool.map(probe, rows))
        out = []
        for item, (webui, onebot, webui_up, onebot_up) in zip(rows, probes):
            out.append({**item, "running": onebot_up, "webui": webui_up, "status": "online" if onebot_up else "offline"})
        return out

    def get(self, instance_id: str) -> dict | None:
        for item in self.list():
            if item.get("id") == instance_id:
                return item
        return None

    def upsert(self, instance_id: str, patch: dict) -> dict:
        items = self._read()
        current = next((x for x in items if x.get("id") == instance_id), None)
        base = {
            "id": instance_id,
            "name": patch.get("name") or (current or {}).get("name") or instance_id,
            "kind": patch.get("kind") or (current or {}).get("kind") or "snowcat",
            "root": patch.get("root") or (current or {}).get("root") or "",
            "webui_port": int(patch.get("webui_port") or (current or {}).get("webui_port") or 0),
            "onebot_port": int(patch.get("onebot_port") or (current or {}).get("onebot_port") or 0),
            "brain_port": int(patch.get("brain_port") or (current or {}).get("brain_port") or 0),
            "webui_token": patch.get("webui_token") if patch.get("webui_token") is not None else (current or {}).get("webui_token", ""),
            "enabled": bool(patch.get("enabled", (current or {}).get("enabled", True))),
        }
        if current is None:
            items.append(base)
        else:
            current.update(base)
        self._write(items)
        return self.get(instance_id) or base



    def clone_new(self, source_id: str = "snowcat-a", name: str = "", source_root: str = "") -> dict:
        """复制一套 SnowCat 便携目录，分配新 WebUI/OneBot 端口并注册。

        这是重操作（约 1.2GB），由接口层放到线程里执行。
        """
        import shutil
        import subprocess

        source = None
        if source_root:
            source = {"root": str(source_root)}
        else:
            source = self.get(source_id)
        if source is None:
            raise KeyError(source_id)
        items = self._read()
        used_web = {int(x.get("webui_port") or 0) for x in items}
        used_ob = {int(x.get("onebot_port") or 0) for x in items}
        used_brain = {int(x.get("brain_port") or 0) for x in items}
        webui = next(p for p in range(6100, 6200) if p not in used_web and not _port_open(p))
        onebot = next(p for p in range(3200, 3400) if p not in used_ob and not _port_open(p))
        brain = next(p for p in range(2200, 2400) if p not in used_brain and not _port_open(p))
        used_ids = {str(x.get("id") or "") for x in items}
        idx = 1
        while True:
            dest = Path(source["root"]).with_name(f"SnowCat.Portable-{idx}")
            if not dest.exists() and f"snowcat-{idx}" not in used_ids:
                break
            idx += 1
        shutil.copytree(
            source["root"], dest,
            ignore=shutil.ignore_patterns(
                "qq-data", "*.log", "nc-boot.log", "versions",
                "onebot11_*.json", "onebot11_*.json.*",
                "napcat_*.json", "napcat_protocol_*.json",
            ),
        )
        # QQ 运行时占 1.1GB 且基本只读；新实例用目录联接共享，避免每个 QQ 复制一份。
        src_versions = Path(source["root"]) / "SnowCat.9.9.37-54395.Shell" / "versions"
        dst_versions = dest / "SnowCat.9.9.37-54395.Shell" / "versions"
        if src_versions.exists() and not dst_versions.exists():
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(dst_versions), str(src_versions)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        webui_json = dest / "SnowCat.9.9.37-54395.Shell" / "config" / "webui.json"
        try:
            data = json.loads(webui_json.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            data = {}
        data["port"] = webui
        webui_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        script = dest / "start-snowcat.ps1"
        if script.exists():
            text = script.read_text(encoding="utf-8", errors="ignore")
            text = text.replace(str(source["root"]), str(dest)).replace("127.0.0.1:6099", f"127.0.0.1:{webui}")
            # 每个实例必须独立 QQ profile，否则多个 QQ.exe 抢同一 user-data-dir。
            if "--user-data-dir" not in text:
                text = text.replace(
                    '-ArgumentList @("--enable-logging")',
                    f'-ArgumentList @("--enable-logging", "--user-data-dir={dest / "qq-data"}")',
                )
            script.write_text(text, encoding="utf-8")
        instance_id = f"snowcat-{idx}"
        return self.upsert(instance_id, {
            "name": name or f"SnowCat {idx}",
            "kind": "snowcat",
            "root": str(dest),
            "webui_port": webui,
            "onebot_port": onebot,
            "brain_port": brain,
            "webui_token": data.get("token") or "",
            "enabled": True,
        })
    def ensure_onebot(self, instance_id: str) -> dict:
        """用该实例自己的 WebUI 端口/Token 自动补 OneBot HTTP + webhook。"""
        import hashlib
        import json as _json
        import httpx

        item = self.get(instance_id)
        if item is None:
            raise KeyError(instance_id)
        token = str(item.get("webui_token") or "")
        webui = int(item.get("webui_port") or 0)
        onebot = int(item.get("onebot_port") or 0)
        brain = int(item.get("brain_port") or 0)
        if not brain:
            brain = next(p for p in range(2200, 2400) if not _port_open(p))
            self.upsert(instance_id, {"brain_port": brain})
        if not token or not webui or not onebot:
            return {"ok": False, "reason": "instance_ports_or_token_missing"}
        base = f"http://127.0.0.1:{webui}"
        try:
            login = httpx.post(
                base + "/api/auth/login",
                json={"hash": hashlib.sha256((token + ".napcat").encode()).hexdigest()},
                timeout=8,
            ).json()
            credential = ((login or {}).get("data") or {}).get("Credential") or ""
            if not credential:
                return {"ok": False, "reason": "webui_auth_failed"}
            headers = {"Authorization": "Bearer " + credential}
            got = httpx.post(base + "/api/OB11Config/GetConfig", headers=headers, json={}, timeout=8).json()
            if int(got.get("code") or 0) != 0:
                return {"ok": False, "reason": str(got.get("message") or "not_login")}
            cfg = got.get("data") or {}
            network = cfg.get("network") if isinstance(cfg.get("network"), dict) else cfg
            # 纯净配置：每个实例只允许保留自己的 OneBot HTTP。
            # 旧克隆会把 A 的 3010 一起带进来，这里直接收敛掉，避免端口冲突。
            old_servers = list(network.get("httpServers") or [])
            own = next((x for x in old_servers if int(x.get("port") or 0) == onebot), None)
            if own is None:
                own = {
                    "name": "chatbot-http", "enable": True, "host": "127.0.0.1",
                    "port": onebot, "messagePostFormat": "array", "token": "chatbot-local",
                    "debug": False, "heartInterval": 30000,
                }
            network["httpServers"] = [own]
            clients = network.setdefault("httpClients", [])
            webhook_url = "http://127.0.0.1:18787/api/onebot/event"
            hooks = [x for x in clients if str(x.get("url") or "") == webhook_url]
            if not hooks:
                hooks = [{
                    "name": "chatbot-webhook", "enable": True,
                    "url": webhook_url,
                    "messagePostFormat": "array", "token": "chatbot-local",
                    "reportSelfMessage": False, "debug": False, "heartInterval": 30000,
                }]
            network["httpClients"] = hooks
            # 独立 brain-ws 端口段：2200 起；每个实例只保留自己的一个。
            old_ws = list(network.get("websocketServers") or [])
            own_ws = next((x for x in old_ws if int(x.get("port") or 0) == brain), None)
            if own_ws is None:
                own_ws = {
                    "name": "brain-ws", "enable": True, "host": "127.0.0.1",
                    "port": brain, "messagePostFormat": "array", "reportSelfMessage": False,
                    "token": "", "enableForcePushEvent": True, "debug": False, "heartInterval": 30000,
                }
            network["websocketServers"] = [own_ws]
            saved = httpx.post(
                base + "/api/OB11Config/SetConfig",
                headers=headers, json={"config": _json.dumps(cfg, ensure_ascii=False)}, timeout=8,
            ).json()
            if int(saved.get("code") or 0) != 0:
                return {"ok": False, "reason": str(saved.get("message") or "save_failed")}
            return {"ok": True, "instance_id": instance_id, "onebot_port": onebot, "brain_port": brain, "saved": True}
        except Exception as exc:
            return {"ok": False, "reason": type(exc).__name__, "detail": str(exc)[:200]}
    def remove(self, instance_id: str, *, delete_root: bool = False) -> dict:
        import shutil

        items = self._read()
        item = next((x for x in items if x.get("id") == instance_id), None)
        if item is None:
            raise KeyError(instance_id)
        if delete_root:
            root = Path(str(item.get("root") or ""))
            if root.exists() and root.name.startswith("SnowCat.Portable"):
                shutil.rmtree(root, ignore_errors=True)
        self._write([x for x in items if x.get("id") != instance_id])
        return {"ok": True, "removed": instance_id, "root_deleted": bool(delete_root)}

    def start(self, instance_id: str) -> dict:
        item = self.get(instance_id)
        if item is None:
            raise KeyError(instance_id)
        if item["running"]:
            return {"ok": True, "state": "running", **item}
        script = Path(item["root"]) / "start-snowcat.ps1"
        if not script.exists():
            return {"ok": False, "state": "missing", "reason": "start_script_missing", **item}
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            cwd=str(item["root"]), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        return {"ok": True, "state": "starting", **item}

    def stop(self, instance_id: str) -> dict:
        item = self.get(instance_id)
        if item is None:
            raise KeyError(instance_id)
        root = Path(item["root"])
        shell = root / f"SnowCat.9.9.37-54395.Shell"
        if sys.platform == "win32" and shell.exists():
            script = (
                "$s='" + str(shell).replace("'", "''") + "'; "
                "Get-Process QQ -ErrorAction SilentlyContinue | "
                "Where-Object { $_.Path -like ($s + '\\*') } | "
                "Stop-Process -Force -ErrorAction SilentlyContinue"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return {"ok": True, "state": "stopped", **item}
