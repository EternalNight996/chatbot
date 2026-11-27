"""QQ 账号发现与按需注入（由 chatbot 统一管理，驱动不自主监听所有进程）。"""
from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)


class QqAccounts:
    def __init__(self, settings) -> None:
        self._settings = settings
        self._base = (settings.gateway_admin_url or "http://127.0.0.1:5099").rstrip("/")
        self._user = settings.gateway_admin_user or "admin"
        self._pass = settings.gateway_admin_password or ""

    async def _token(self, client: httpx.AsyncClient) -> str:
        if not self._pass:
            return ""
        try:
            resp = await client.post(
                f"{self._base}/api/login", json={"username": self._user, "password": self._pass}
            )
            return str((resp.json() or {}).get("token") or "")
        except Exception:
            return ""

    async def accounts(self) -> list[dict]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            tok = await self._token(client)
            if not tok:
                return []
            resp = await client.get(f"{self._base}/api/processes", headers={"authorization": f"Bearer {tok}"})
            items = (resp.json() or {}).get("list") or []
        out = []
        for p in items:
            acc = p.get("account") or {}
            uin = str(acc.get("uin") or "")
            if uin in ("", "0"):
                continue
            out.append(
                {
                    "pid": p.get("pid"),
                    "uin": uin,
                    "nickname": acc.get("nickname") or "",
                    "injected": bool(p.get("injected")),
                    "connected": bool(p.get("connected")),
                    "logged_in": bool(p.get("loggedIn")),
                    "status": p.get("status") or "",
                }
            )
        return out

    async def inject(self, uin: str) -> bool:
        async with httpx.AsyncClient(timeout=60.0) as client:
            tok = await self._token(client)
            if not tok:
                return False
            resp = await client.get(f"{self._base}/api/processes", headers={"authorization": f"Bearer {tok}"})
            items = (resp.json() or {}).get("list") or []
            target = None
            for p in items:
                acc = p.get("account") or {}
                if str(acc.get("uin") or "") == str(uin):
                    target = p
                    break
            if target is None:
                return False
            if target.get("injected") and target.get("connected"):
                return True
            pid = target.get("pid")
            if not pid:
                return False
            r = await client.post(
                f"{self._base}/api/processes/{pid}/load",
                headers={"authorization": f"Bearer {tok}"},
                json={},
            )
            return r.status_code < 300

    async def unload(self, uin: str) -> bool:
        async with httpx.AsyncClient(timeout=60.0) as client:
            tok = await self._token(client)
            if not tok:
                return False
            resp = await client.get(f"{self._base}/api/processes", headers={"authorization": f"Bearer {tok}"})
            items = (resp.json() or {}).get("list") or []
            for p in items:
                acc = p.get("account") or {}
                if str(acc.get("uin") or "") == str(uin) and p.get("pid"):
                    r = await client.post(
                        f"{self._base}/api/processes/{p['pid']}/unload",
                        headers={"authorization": f"Bearer {tok}"},
                        json={},
                    )
                    return r.status_code < 300
        return False