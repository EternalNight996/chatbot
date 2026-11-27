r"""内置协议端托管：把 SnowLuma / NapCat / LLBot 当子进程拉起来。

两种模式：
  embedded —— ccp 自己拉起内置协议端（SnowLuma），用户只用 chatbot 的 UI；
  external —— 用户自己跑 Lagrange/LLBot 等，只提供 OneBot 地址（CCP_ONEBOT_URL）。

内置模式会先写好协议端配置（config/onebot.json），所以不需要打开协议端自带的 WebUI。

环境变量：
    CCP_PROVIDER=embedded|external
    CCP_GATEWAY_CMD='.\node.exe index.mjs'
    CCP_GATEWAY_CWD='F:\...\snowluma'
    CCP_GATEWAY_READY_URL='http://127.0.0.1:3000/get_login_info'
    CCP_GATEWAY_HTTP_PORT=3000        # 内置 OneBot HTTP 端口
    CCP_GATEWAY_WS_PORT=3001          # 内置 OneBot WS 端口
    CCP_ONEBOT_TOKEN='<token>'        # 同时用于出站鉴权与 webhook 签名
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

_CREATE_NO_WINDOW = 0x08000000


def hidden_kwargs() -> dict:
    """Windows 下隐藏子进程控制台，避免弹黑框。"""
    if sys.platform != "win32":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return {"creationflags": _CREATE_NO_WINDOW, "startupinfo": si}


def write_onebot_config(
    cwd: Path,
    *,
    http_port: int,
    ws_port: int,
    token: str,
    webhook_url: str,
    uin: str = "",
) -> Path | None:
    """给 SnowLuma 写全局 OneBot 配置（config/onebot.json）。

    这样账号登录后自动套用这份配置，不需要进它自己的 WebUI 点一遍。
    """
    config_dir = cwd / "config"
    if not config_dir.exists():
        return None
    payload = {
        "mode": "snapshot",
        "networks": {
            "httpServers": [
                {
                    "name": "ccp-http",
                    "enabled": True,
                    "host": "127.0.0.1",
                    "port": http_port,
                    "path": "/",
                    "accessToken": token,
                    "messageFormat": "array",
                    "reportSelfMessage": False,
                    "enableWebSocket": False,
                    "enableSse": False,
                }
            ],
            "httpClients": [
                {
                    "name": "ccp-webhook",
                    "enabled": True,
                    "url": webhook_url,
                    "accessToken": token,
                    "messageFormat": "array",
                    "reportSelfMessage": False,
                    "timeoutMs": 10000,
                }
            ],
            "wsServers": [
                {
                    "name": "ccp-ws",
                    "enabled": True,
                    "host": "127.0.0.1",
                    "port": ws_port,
                    "path": "/",
                    "role": "Universal",
                    "accessToken": token,
                    "messageFormat": "array",
                    "reportSelfMessage": False,
                }
            ],
            "wsClients": [],
        },
    }
    target = config_dir / "onebot.json"
    if uin:
        # 只让选定的账号开 OneBot 适配器，避免多账号抢 3000/3001
        empty = {
            "mode": "snapshot",
            "networks": {"httpServers": [], "httpClients": [], "wsServers": [], "wsClients": []},
        }
        target.write_text(json.dumps(empty, ensure_ascii=False, indent=2), encoding="utf-8")
        target = config_dir / f"onebot_{uin}.json"
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


class GatewaySupervisor:
    """托管一个 OneBot 协议端进程，并等它就绪。"""

    def __init__(
        self,
        command: str,
        cwd: str,
        ready_url: str,
        token: str = "",
        *,
        log_path: Path,
        task_name: str = "",
        http_port: int = 3000,
        ws_port: int = 3001,
        webhook_url: str = "",
        uin: str = "",
        boot_timeout: float = 90.0,
    ) -> None:
        self._command = command
        self._cwd = cwd or None
        self._ready_url = ready_url
        self._token = token
        self._log_path = log_path
        self._task_name = task_name
        self._http_port = http_port
        self._ws_port = ws_port
        self._webhook_url = webhook_url
        self._uin = uin
        self._boot_timeout = boot_timeout
        self._proc: asyncio.subprocess.Process | None = None
        self._log_file = None
        self._ready = False
        self.started = False
        self._adopted = False
        self._flag = (log_path.parent / "gateway.enabled") if log_path else None

    @property
    def running(self) -> bool:
        if self._ready:
            return True
        if self._task_name:
            return False
        return self._proc is not None and self._proc.returncode is None

    def status(self) -> dict:
        return {
            "running": self.running,
            "ready": self._ready,
            "adopted": self._adopted,
            "pid": self._proc.pid if self._proc else None,
            "http_port": self._http_port,
            "ws_port": self._ws_port,
            "command": self._command,
            "cwd": self._cwd,
        }

    def log_tail(self, lines: int = 30) -> list[str]:
        try:
            text = self._log_path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return []
        return text.splitlines()[-lines:]

    async def start(self, wait: bool = True) -> bool:
        if not self._command and not self._task_name:
            return False
        # D17：先 HTTP 探测。3000 上已有可用网关时只接管，绝不 kill / spawn
        # 第二个 node，也不改它的配置。
        if await self._probe_http():
            self.started = True
            self._ready = True
            self._adopted = True
            logger.info("gateway: adopted existing external gateway at %s", self._ready_url)
            return True
        self.started = True
        self._adopted = False
        if self._flag is not None:
            try:
                self._flag.write_text("1", encoding="utf-8")
            except OSError:
                pass
        if self._cwd and self._command:
            try:
                wrote = write_onebot_config(
                    Path(self._cwd),
                    http_port=self._http_port,
                    ws_port=self._ws_port,
                    token=self._token,
                    webhook_url=self._webhook_url,
                    uin=self._uin,
                )
                if wrote:
                    logger.info("gateway: wrote %s", wrote)
            except OSError as exc:
                logger.warning("gateway: cannot write onebot config (%s), using existing", exc)
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_file = open(self._log_path, "wb", buffering=0)
        if not self._task_name and self._cwd:
            # 单实例：先清掉同一目录下残留的 node，避免端口漂移到 5100/5101
            await self._kill_nodes_under_cwd()
        if self._task_name:
            # 计划任务模式：以中/高完整性启动，才能 hook 进 QQ 进程
            logger.info("gateway: starting scheduled task %s", self._task_name)
            await self._run_cmd("schtasks", "/run", "/tn", self._task_name)
            self._proc = None
        else:
            logger.info("gateway: starting %s (cwd=%s)", self._command, self._cwd)
            self._proc = await asyncio.create_subprocess_shell(
                self._command,
                cwd=self._cwd,
                stdout=self._log_file,
                stderr=self._log_file,
                **hidden_kwargs(),
            )
        self._ready = await self._wait_ready() if wait else False
        pid = self._proc.pid if self._proc is not None else None
        if self._ready:
            logger.info("gateway: ready (pid=%s)", pid)
        elif wait:
            logger.warning("gateway: not ready after %.0fs", self._boot_timeout)
        return self._ready

    async def _probe_http(self) -> bool:
        """单次 HTTP 探测；不检查子进程，外部网关可用也算就绪。"""
        if not self._ready_url:
            return False
        headers = {"content-type": "application/json"}
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"
        try:
            async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
                resp = await client.post(self._ready_url, json={}, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    return bool(data.get("status") == "ok" or data.get("retcode") == 0)
        except Exception:
            return False
        return False

    async def probe(self) -> bool:
        """HTTP 优先；HTTP 不通才看子进程是否已经退出。"""
        ready = await self._probe_http()
        if ready:
            self._ready = True
            return True
        self._ready = False
        if self._proc is not None and self._proc.returncode is not None:
            logger.error("gateway: child exited and HTTP is down code=%s", self._proc.returncode)
        return False

    async def _wait_ready(self, attempts: int | None = None, timeout: float | None = None) -> bool:
        if not self._ready_url:
            return True
        headers = {"content-type": "application/json"}
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"
        deadline = asyncio.get_running_loop().time() + (timeout if timeout is not None else self._boot_timeout)
        tries = 0
        async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
            while asyncio.get_running_loop().time() < deadline:
                if attempts is not None and tries >= attempts:
                    return False
                tries += 1
                try:
                    resp = await client.post(self._ready_url, json={}, headers=headers)
                    if resp.status_code == 200:
                        data = resp.json()
                        if data.get("status") == "ok" or data.get("retcode") == 0:
                            return True
                except Exception:
                    pass
                # HTTP 已失败，再看子进程是否提前退出，避免空等 boot_timeout。
                if self._proc and self._proc.returncode is not None:
                    logger.error("gateway: exited early code=%s", self._proc.returncode)
                    return False
                await asyncio.sleep(1.0)
        return False

    async def _run_cmd(self, *args: str) -> None:
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                **hidden_kwargs(),
            )
            await proc.wait()
        except FileNotFoundError:
            logger.warning("gateway: command not found: %s", args[0])

    async def _kill_nodes_under_cwd(self) -> None:
        """清掉本实例驱动目录下的 node 进程。

        只匹配可执行文件路径或以本目录开头的命令行，避免误杀别的 SnowLuma 副本
        或老板自己的 QQ 进程。
        """
        if sys.platform != "win32" or not self._cwd:
            return
        cwd = str(self._cwd).replace("'", "''")
        script = (
            "Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
            "Where-Object { $_.CommandLine -like '*index.mjs*' -and "
            f"($_.ExecutablePath -like '*{cwd}*' -or $_.CommandLine -like '*{cwd}*') }} | "
            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
        )
        try:
            await self._run_cmd("powershell", "-NoProfile", "-Command", script)
        except Exception:
            logger.debug("gateway: node cleanup failed", exc_info=True)

    async def stop(self) -> None:
        adopted = self._adopted
        self.started = False
        self._ready = False
        self._adopted = False
        if adopted:
            # 接管的进程不属于本实例，stop 只释放接管状态，不 kill 外部 node。
            logger.info("gateway: release adopted external gateway (no kill)")
            if self._log_file:
                self._log_file.close()
                self._log_file = None
            return
        if self._flag is not None:
            try:
                self._flag.unlink(missing_ok=True)
            except OSError:
                pass
        if self._task_name:
            try:
                await self._run_cmd("schtasks", "/end", "/tn", self._task_name)
            except Exception:
                logger.debug("gateway: schtasks end failed", exc_info=True)
            await self._kill_nodes_under_cwd()
            self._ready = False
            return
        if self._proc and self._proc.returncode is None:
            pid = self._proc.pid
            logger.info("gateway: stopping pid=%s", pid)
            # Windows 下 shell 被杀不会带走 node 子进程，用 taskkill /T 连树一起收
            if hasattr(asyncio, "create_subprocess_exec"):
                try:
                    killer = await asyncio.create_subprocess_exec(
                        "taskkill", "/F", "/T", "/PID", str(pid),
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                        **hidden_kwargs(),
                    )
                    await killer.wait()
                except FileNotFoundError:
                    pass
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=10)
            except asyncio.TimeoutError:
                try:
                    self._proc.kill()
                except ProcessLookupError:
                    pass
        # 控制面重启后 _proc 可能为 None（旧 node 仍在），退出时兜底清理。
        await self._kill_nodes_under_cwd()
        self._proc = None
        self._ready = False
        if self._log_file:
            self._log_file.close()
            self._log_file = None