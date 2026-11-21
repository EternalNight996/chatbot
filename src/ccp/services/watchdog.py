"""网关看护：协议端掉线自动重启、hook 掉了自动重注入。

只有在配置了 SnowLuma WebUI 管理员口令时才会尝试重注入；
子进程/任务两种拉起方式都支持。
"""
from __future__ import annotations

import asyncio
import logging

import httpx

logger = logging.getLogger(__name__)


class GatewayWatchdog:
    def __init__(self, *, settings, supervisor, ingest=None, db=None, interval: float = 20.0) -> None:
        self._settings = settings
        self._supervisor = supervisor
        self._ingest = ingest
        self._db = db
        self._interval = interval
        self._task: asyncio.Task | None = None
        self._last_state: str = ""
        self._inject_failures = 0
        self._not_ready = 0

    def start(self) -> None:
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
        ready = await sup.probe()
        if not ready:
            self._not_ready += 1
            if self._not_ready == 1 or self._not_ready % 3 == 0:
                logger.info("watchdog: gateway not ready (miss %s), starting", self._not_ready)
                await sup.start(wait=False)
                await self._emit("gateway.restart", {"reason": "not_ready", "miss": self._not_ready})
        else:
            self._not_ready = 0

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