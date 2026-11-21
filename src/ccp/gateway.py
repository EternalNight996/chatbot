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
        self._flag = (log_path.parent / "gateway.enabled") if log_path else None

    @property
    def running(self) -> bool:
        if self._task_name:
            return self._ready
        return self._proc is not None and self._proc.returncode is None

    def status(self) -> dict:
        return {
            "running": self.running,
            "ready": self._ready,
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
        self.started = True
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
            try:
                pattern = str(self._cwd).replace("\\", "\\")
                await self._run_cmd(
                    "powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
                    f"Where-Object {{ $_.CommandLine -like '*{pattern}*' }} | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }",
                )
            except Exception:
                logger.debug("gateway: pre-start node cleanup failed", exc_info=True)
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

    async def probe(self) -> bool:
        """单次探测就绪状态（看护用，不阻塞）。"""
        ready = await self._wait_ready(attempts=1, timeout=4.0)
        self._ready = ready
        return ready

    async def _wait_ready(self, attempts: int | None = None, timeout: float | None = None) -> bool:
        if not self._ready_url:
            return True
        headers = {"content-type": "application/json"}
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"
        deadline = asyncio.get_running_loop().time() + (timeout if timeout is not None else self._boot_timeout)
        tries = 0
        async with httpx.AsyncClient(timeout=3.0) as client:
            while asyncio.get_running_loop().time() < deadline:
                if attempts is not None and tries >= attempts:
                    return False
                tries += 1
                if self._proc and self._proc.returncode is not None:
                    logger.error("gateway: exited early code=%s", self._proc.returncode)
                    return False
                try:
                    resp = await client.post(self._ready_url, json={}, headers=headers)
                    if resp.status_code == 200:
                        data = resp.json()
                        if data.get("status") == "ok" or data.get("retcode") == 0:
                            return True
                except Exception:
                    pass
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

    async def stop(self) -> None:
        self.started = False
        self._ready = False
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
            try:
                await self._run_cmd(
                    "powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
                    "Where-Object { $_.CommandLine -match 'index.mjs' } | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }",
                )
            except Exception:
                logger.debug("gateway: node cleanup failed", exc_info=True)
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
        self._proc = None
        self._ready = False
        if self._log_file:
            self._log_file.close()
            self._log_file = None