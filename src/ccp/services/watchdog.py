"""网关看护：协议端掉线自动重启、hook 掉了自动重注入。

只有在配置了 SnowLuma WebUI 管理员口令时才会尝试重注入；
子进程/任务两种拉起方式都支持。
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

# 一次探测失败不代表进程死了：必须连续 N 次失败才进入重启流程。
PROBE_MISSES_REQUIRED = 3
# 拉起后给协议端足够的启动时间，期内不再触发第二次拉起。
RESTART_GRACE_SECONDS = 90.0
# 连续重启的退避：30s、60s、120s……最多 10 分钟。
RESTART_BACKOFF_BASE = 30.0
RESTART_BACKOFF_MAX = 600.0
# 稳定运行 5 分钟后清零退避计数。
HEALTHY_RESET_SECONDS = 300.0
# 循环熔断：连续重启这么多次仍未就绪，就停下来等人工（通常是需要扫码登录）。
# 重启会把驱动会话一起杀掉，永远不会自己登上来，无限重启只会把 QQ 登录打成死循环。
MAX_CONSECUTIVE_RESTARTS = 3
# 熔断/暂停时的提示节流（秒）
NAG_INTERVAL_SECONDS = 3600.0


class GatewayWatchdog:
    def __init__(
        self,
        *,
        settings,
        supervisor,
        ingest=None,
        db=None,
        notifier=None,
        interval: float = 20.0,
        clock=None,
    ) -> None:
        self._settings = settings
        self._supervisor = supervisor
        self._ingest = ingest
        self._db = db
        self._notifier = notifier
        self._interval = interval
        self._clock = clock or time.monotonic
        self._task: asyncio.Task | None = None
        self._last_state: str = ""
        self._inject_failures = 0
        self._not_ready = 0
        self._restarts = 0
        self._last_start_at = 0.0
        self._next_restart_at = 0.0
        self._healthy_since = 0.0
        self._gave_up = False
        self._last_nag_at = 0.0

    # ------------------------------------------------------------------ 闸门
    def _run_dir(self) -> Path:
        env = os.environ.get("CCP_RUN_DIR", "").strip()
        if env:
            return Path(env)
        try:
            return Path(self._settings.data_dir).parent / "run"
        except Exception:  # pragma: no cover - 配置异常时退化为当前目录
            return Path("run")

    def _gate(self) -> str:
        """返回本轮是否应该动手：'' 可以动，'pause' 人工暂停，'gaveup' 熔断。"""
        try:
            if (self._run_dir() / "gateway.pause").exists():
                return "pause"
        except OSError:
            pass
        return "gaveup" if self._restarts >= MAX_CONSECUTIVE_RESTARTS else ""

    def _nag(self, reason: str, detail: str) -> None:
        now = self._clock()
        if now - self._last_nag_at < NAG_INTERVAL_SECONDS:
            return
        self._last_nag_at = now
        logger.warning("watchdog: restart suppressed (%s) - %s", reason, detail)

    def _mark_login_required(self) -> None:
        try:
            marker = self._run_dir() / "login-required"
            marker.parent.mkdir(parents=True, exist_ok=True)
            if not marker.exists():
                marker.write_text(
                    "driver not ready: open http://127.0.0.1:5099 and scan QR\n",
                    encoding="utf-8",
                )
        except OSError:
            pass

    def _clear_login_required(self) -> None:
        try:
            (self._run_dir() / "login-required").unlink(missing_ok=True)
        except OSError:
            pass

    def start(self) -> None:
        if os.environ.get("CCP_WATCHDOG_DISABLED", "").strip() in ("1", "true", "yes"):
            logger.warning("watchdog: disabled by CCP_WATCHDOG_DISABLED")
            return
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="ccp-watchdog")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        await asyncio.sleep(5)
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover
                logger.debug("watchdog tick failed", exc_info=True)
            await asyncio.sleep(self._interval)

    async def _tick(self) -> None:
        sup = self._supervisor
        if sup is None or not getattr(sup, "started", False):
            return
        now = self._clock()
        ready = await sup.probe()

        if ready:
            if self._not_ready and self._notifier is not None:
                await self._notifier.recover("watchdog_restart", "网关已恢复就绪")
            self._not_ready = 0
            self._clear_login_required()
            if not self._healthy_since:
                self._healthy_since = now
            elif now - self._healthy_since >= HEALTHY_RESET_SECONDS and self._restarts:
                logger.info("watchdog: gateway stable for %.0fs, reset backoff", now - self._healthy_since)
                self._restarts = 0
                self._next_restart_at = 0.0
        else:
            self._healthy_since = 0.0
            self._not_ready += 1
            gate = self._gate()
            if gate == "pause":
                self._nag("pause", "run/gateway.pause 存在，看门狗本轮只看不动手")
                return
            if gate == "gaveup":
                self._nag(
                    "gaveup",
                    "已连续重启 %s 次仍未就绪，停止自动重启：请到 http://127.0.0.1:5099 扫码登录"
                    % self._restarts,
                )
                self._mark_login_required()
                return
            in_grace = (now - self._last_start_at) < RESTART_GRACE_SECONDS
            if self._not_ready < PROBE_MISSES_REQUIRED:
                logger.debug("watchdog: gateway not ready (miss %s/%s), waiting",
                             self._not_ready, PROBE_MISSES_REQUIRED)
            elif in_grace:
                logger.info("watchdog: still not ready (miss %s), %.0fs left in startup grace",
                            self._not_ready, RESTART_GRACE_SECONDS - (now - self._last_start_at))
            elif now < self._next_restart_at:
                logger.info("watchdog: still not ready (miss %s), backoff %.0fs remaining",
                            self._not_ready, self._next_restart_at - now)
            else:
                self._restarts += 1
                delay = min(RESTART_BACKOFF_BASE * (2 ** (self._restarts - 1)), RESTART_BACKOFF_MAX)
                self._next_restart_at = now + delay
                self._last_start_at = now
                logger.warning(
                    "watchdog: gateway not ready for %s consecutive probes; restart attempt %s "
                    "(next retry in %.0fs)",
                    self._not_ready, self._restarts, delay,
                )
                await sup.start(wait=False)
                await self._emit(
                    "gateway.restart",
                    {"reason": "not_ready", "miss": self._not_ready,
                     "attempt": self._restarts, "backoff_s": delay},
                )
                if self._notifier is not None:
                    await self._notifier.alert(
                        "watchdog_restart",
                        "网关未就绪，看门狗已重启（连续未就绪 %d 次）" % self._not_ready,
                        detail={"reason": "not_ready", "miss": self._not_ready},
                    )

        # 协议端没就绪时不做管理员注入，等它起来再补。
        if not ready:
            return

        if not self._settings.gateway_admin_url:
            return
        injected = await self._ensure_hook()
        if injected is False:
            self._inject_failures += 1
            if self._inject_failures % 3 == 1:
                await self._emit("gateway.hook_missing", {"attempt": self._inject_failures})
        else:
            self._inject_failures = 0

    async def _dream_uins(self) -> list[str]:
        if self._db is None:
            return []
        rows = await self._db.query("SELECT config FROM bots WHERE mode = 'dream'")
        uins: list[str] = []
        import json as _json

        for row in rows:
            try:
                cfg = _json.loads(row.get("config") or "{}")
            except ValueError:
                continue
            uin = str(cfg.get("uin") or cfg.get("self_id") or "")
            if uin:
                uins.append(uin)
        return sorted(set(uins))

    async def _ensure_hook(self) -> bool | None:
        from .qq_accounts import QqAccounts

        uins = await self._dream_uins()
        if uins:
            acc = QqAccounts(self._settings)
            ok_all = True
            for uin in uins:
                try:
                    ok = await acc.inject(uin)
                except Exception:
                    ok = False
                ok_all = ok_all and ok
                if not ok:
                    await self._emit("gateway.hook_missing", {"uin": uin})
            return ok_all
        base = self._settings.gateway_admin_url.rstrip("/")
        user = self._settings.gateway_admin_user or "admin"
        password = self._settings.gateway_admin_password
        if not password:
            return None
        async with httpx.AsyncClient(timeout=8.0) as client:
            try:
                login = await client.post(f"{base}/api/login", json={"username": user, "password": password})
                login.raise_for_status()
                token = (login.json() or {}).get("token")
                if not token:
                    return None
                headers = {"authorization": f"Bearer {token}"}
                procs = await client.get(f"{base}/api/processes", headers=headers)
                procs.raise_for_status()
                items = (procs.json() or {}).get("list") or []
            except Exception:
                logger.debug("watchdog: snowluma admin unavailable", exc_info=True)
                return None
            if not items:
                return False
            healthy = [p for p in items if p.get("injected") and p.get("connected")]
            if healthy:
                return True
            target = None
            for p in items:
                if p.get("account") and p.get("account", {}).get("uin") not in (None, "", "0"):
                    target = p
                    break
            target = target or items[0]
            pid = target.get("pid")
            if not pid:
                return False
            try:
                await client.post(f"{base}/api/processes/{pid}/load", headers=headers, json={})
            except Exception:
                logger.debug("watchdog: inject failed", exc_info=True)
                return False
            await self._emit("gateway.hook_reloaded", {"pid": pid})
            return True

    async def _emit(self, kind: str, payload: dict) -> None:
        if self._ingest is None:
            return
        from ..ids import new_id, now_ms

        await self._ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": None,
                    "platform": "system",
                    "kind": kind,
                    "session_id": None,
                    "trace_id": new_id("tr"),
                    "level": "warn" if "missing" in kind else "info",
                    "payload": payload,
                }
            ]
        )