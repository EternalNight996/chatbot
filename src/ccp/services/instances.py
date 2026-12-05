"""协议实例注册表：一套 SnowCat = 一个实例 = 一组端口。

只做元数据、状态和进程启停；机器人绑定由 bots.config.instance_id 记录。
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _wait_port_closed(port: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + max(0.5, float(timeout))
    while time.monotonic() < deadline:
        if not _port_open(int(port)):
            return True
        time.sleep(0.25)
    return not _port_open(int(port))


def _port_owner(port: int) -> str:
    """冲突时给出 PID/进程名，便于判断是不是本实例。"""
    if sys.platform != "win32":
        return ""
    try:
        command = (
            "$c=Get-NetTCPConnection -LocalPort " + str(int(port)) + " -State Listen -ErrorAction SilentlyContinue | "
            "Select-Object -First 1 -ExpandProperty OwningProcess; "
            "if($c){ $p=Get-Process -Id $c -ErrorAction SilentlyContinue; if($p){ '" + str(int(port)) + " pid=' + $c + ' ' + $p.ProcessName } }"
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True, text=True, timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.stdout.strip()
    except Exception:
        return ""


def _shell_dir(root: str | Path) -> Path | None:
    """SnowCat 模板根目录下的 ``*.Shell`` 目录（版本号会变，不能写死）。"""
    base = Path(str(root or ""))
    try:
        candidates = [p for p in base.iterdir() if p.is_dir() and p.name.endswith(".Shell")]
    except OSError:
        return None
    return sorted(candidates, key=lambda p: p.name)[-1] if candidates else None


def _script_shell_dir(text: str) -> Path | None:
    """从模板 start-snowcat.ps1 的 ``$Shell`` 默认值读出打包机上的原始根目录。"""
    match = re.search(r'\[string\]\$Shell\s*=\s*"([^"]*)"', text)
    if not match:
        return None
    try:
        return Path(match.group(1))
    except (OSError, ValueError):
        return None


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
        # 模板目录名带版本号，不能写死 SnowCat.9.9.37-54395.Shell。
        src_shell = _shell_dir(source["root"])
        dst_shell = _shell_dir(dest)
        if src_shell is not None and dst_shell is not None:
            src_versions = src_shell / "versions"
            dst_versions = dst_shell / "versions"
            if src_versions.exists() and not dst_versions.exists():
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(dst_versions), str(src_versions)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            webui_json = dst_shell / "config" / "webui.json"
        else:
            webui_json = dest / "config" / "webui.json"
        try:
            data = json.loads(webui_json.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            data = {}
        data["port"] = webui
        webui_json.parent.mkdir(parents=True, exist_ok=True)
        webui_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self._ensure_napcat_workdir({"root": str(dest), "webui_port": webui, "webui_token": data.get("token") or ""})
        self._rewrite_start_script(str(dest), webui, str(source["root"]))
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
    def _ensure_napcat_workdir(self, item: dict) -> str:
        """确保每个实例有独立 NapCat 工作目录与完整 webui.json。

        NapCat 在这个 QQ 版本下并没有从 Shell/config 读取端口（实测一直落回默认 6099），
        必须通过 NAPCAT_WORKDIR 指定实例私有目录，并放入完整的 webui.json，
        WebUI 才会使用注册表里分配的端口/Token，多实例也不会互相抢 6099。
        """
        root = Path(str(item.get("root") or ""))
        work = root / "napcat-work"
        config_dir = work / "config"
        config_dir.mkdir(parents=True, exist_ok=True)
        target = config_dir / "webui.json"
        shell = _shell_dir(root)
        data: dict = {}
        if shell is not None:
            source = shell / "config" / "webui.json"
            try:
                loaded = json.loads(source.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, ValueError):
                data = {}
        try:
            existing = json.loads(target.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(existing, dict):
                data.update(existing)
        except (OSError, ValueError):
            pass
        port = int(item.get("webui_port") or 0)
        if port:
            data["port"] = port
        token = str(item.get("webui_token") or "")
        if token:
            data["token"] = token
        data.setdefault("host", "127.0.0.1")
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(work)

    def _rewrite_start_script(self, root: str, webui_port: int, source_root: str = "") -> None:
        """把模板 start-snowcat.ps1 里的打包机绝对路径改写成当前实例目录。

        模板是从 D:\\SnowCat.Portable 打包的，$Shell/$Build 写死在脚本里；旧克隆只替换
        “传入的 source root”，两者不同导致实例一启动就 throw，前端只能看到 30s 超时。
        这里以脚本自身的 $Shell 默认值推断原根目录，幂等改写，已部署的旧实例点启动时也会被修复。
        """
        script = Path(str(root)) / "start-snowcat.ps1"
        if not script.is_file():
            return
        text = script.read_text(encoding="utf-8", errors="ignore")
        dest = Path(str(root))
        old_shell = _script_shell_dir(text)
        old_roots: list[str] = []
        if old_shell is not None and str(old_shell.parent) != str(dest):
            old_roots.append(str(old_shell.parent))
        if source_root and str(Path(source_root)) != str(dest):
            old_roots.append(str(source_root))
        for old_root in sorted({x for x in old_roots if x}, key=len, reverse=True):
            text = text.replace(old_root, str(dest))
            text = text.replace(old_root.replace("\\", "/"), str(dest).replace("\\", "/"))
        text = re.sub(
            r'(?m)^(\s*\$Build\s*=\s*)"[^"]*"',
            lambda m: m.group(1) + '"' + str(dest / "tools" / "build") + '"',
            text,
        )
        if webui_port:
            text = re.sub(
                r"127\.0\.0\.1:\d+/webui/",
                lambda m: "127.0.0.1:%d/webui/" % int(webui_port),
                text,
            )
        # 每个实例独立 NapCat 工作目录；NapCat 只认 NAPCAT_WORKDIR 下的 config/webui.json。
        workdir = dest / "napcat-work"
        env_line = '$env:NAPCAT_WORKDIR = "%s"' % workdir
        if re.search(r"(?m)^\s*\$env:NAPCAT_WORKDIR\s*=", text):
            text = re.sub(r"(?m)^\s*\$env:NAPCAT_WORKDIR\s*=.*$", lambda m: env_line, text)
        else:
            text = re.sub(
                r'(?m)^(\s*\$Build\s*=\s*"[^"]*"\s*)$',
                lambda m: m.group(1) + "\n" + env_line,
                text,
                count=1,
            )
        # 每个实例必须独立 QQ profile，否则多个 QQ.exe 抢同一 user-data-dir。
        # 用单个带引号的参数字符串，避免 Start-Process 数组拼接时在 “=” 后插空格导致 QQ 忽略参数。
        start_line = (
            'Start-Process -FilePath (Join-Path $Shell "QQ.exe") '
            "-ArgumentList '--enable-logging --user-data-dir=\"%s\"' -WorkingDirectory $Shell"
            % (dest / "qq-data")
        )
        text = re.sub(
            r'(?m)^\s*Start-Process\s+-FilePath\s+\(Join-Path\s+\$Shell\s+"QQ\.exe"\).*$',
            lambda m: start_line,
            text,
        )
        script.write_text(text, encoding="utf-8")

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

    @staticmethod
    def _kill_instance_qq(shell: Path | None) -> None:
        """结束该实例目录下的 QQ 进程并等待 DLL 锁释放。"""
        if sys.platform != "win32" or shell is None:
            return
        quoted = str(shell).replace("'", "''")
        script = (
            "$s='" + quoted + "'; "
            "for($i=0;$i -lt 30;$i++){ "
            "  $p=@(Get-Process QQ -ErrorAction SilentlyContinue | Where-Object { $_.Path -like ($s + '\\*') }); "
            "  if(-not $p){ exit 0 }; $p | Stop-Process -Force; Start-Sleep -Milliseconds 300 }"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=15,
            )
        except Exception:
            pass

    def start(self, instance_id: str, *, force: bool = False) -> dict:
        item = self.get(instance_id)
        if item is None:
            raise KeyError(instance_id)
        if force:
            self._kill_instance_qq(_shell_dir(item["root"]))
            if int(item.get("webui_port") or 0):
                _wait_port_closed(int(item.get("webui_port") or 0), 10.0)
            item = self.get(instance_id) or item
        webui = int(item.get("webui_port") or 0)
        shell = _shell_dir(item["root"])
        if item["running"] and item.get("webui"):
            return {"ok": True, "state": "running", **item}
        # WebUI 端口还在、OneBot 没起来：80% 是上一次实例的 QQ/utility 进程占着 6100。
        # 只杀本实例目录下的 QQ 进程；杀完仍占用则明确报冲突，不碰别的程序。
        if item.get("webui") and not item["running"]:
            self._kill_instance_qq(shell)
            if webui and not _wait_port_closed(webui, 10.0):
                owner = _port_owner(webui)
                return {
                    "ok": False,
                    "state": "port_busy",
                    "reason": "webui_port_still_open",
                    "webui_port": webui,
                    "owner": owner,
                    **item,
                }
            item = self.get(instance_id) or item
        script = Path(item["root"]) / "start-snowcat.ps1"
        if not script.exists():
            return {"ok": False, "state": "missing", "reason": "start_script_missing", **item}
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        # 先清掉残留 QQ，避免 winmm.dll 被锁导致脚本 Copy-Item 失败/跳过启动。
        self._kill_instance_qq(shell)
        # 兼容已部署的旧实例：启动前先修复模板残留的打包机绝对路径，并准备私有 NapCat 工作目录。
        self._ensure_napcat_workdir(item)
        self._rewrite_start_script(str(item["root"]), int(item.get("webui_port") or 0))
        log_path = Path(str(item["root"])) / "start-snowcat.log"
        try:
            log = log_path.open("ab")
        except OSError:
            log = subprocess.DEVNULL
        try:
            subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                cwd=str(item["root"]), stdout=log, stderr=log,
                creationflags=flags,
            )
        finally:
            if log is not subprocess.DEVNULL:
                try:
                    log.close()
                except OSError:
                    pass
        return {"ok": True, "state": "starting", **item}

    def stop(self, instance_id: str) -> dict:
        item = self.get(instance_id)
        if item is None:
            raise KeyError(instance_id)
        root = Path(item["root"])
        self._kill_instance_qq(_shell_dir(root))
        return {"ok": True, "state": "stopped", **item}
