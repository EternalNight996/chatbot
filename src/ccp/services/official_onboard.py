"""QQ 官方机器人扫码接入（q.qq.com lite bind task）。

原样使用 QQ 开放平台的 ``create_bind_task`` / ``poll_bind_result``：
- 客户端只拿到二维码 URL；
- 扫码完成后用本地 AES-256-GCM key 解密 bot client_secret；
- 再创建/配置 official bot。

参考实现：hermes-agent gateway/platforms/qqbot/onboard.py（MIT）。
"""
from __future__ import annotations

import base64
import secrets
import time
from urllib.parse import quote

import httpx

from ..ids import new_id

PORTAL_HOST = "q.qq.com"
CREATE_PATH = "/lite/create_bind_task"
POLL_PATH = "/lite/poll_bind_result"
QR_TEMPLATE = (
    "https://q.qq.com/qqbot/openclaw/connect.html"
    "?task_id={task_id}&_wv=2&source=chatbot"
)
PENDING, COMPLETED, EXPIRED = 1, 2, 3


def _headers() -> dict:
    return {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Chatbot/1.7.3 (QQBot onboard)",
    }


def _decrypt(encrypted_base64: str, key_base64: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = base64.b64decode(key_base64)
    raw = base64.b64decode(encrypted_base64)
    return AESGCM(key).decrypt(raw[:12], raw[12:], None).decode("utf-8")


class OfficialOnboard:
    def __init__(self, bots, official=None, timeout: float = 10.0) -> None:
        self._bots = bots
        self._official = official
        self._timeout = max(2.0, float(timeout))
        self._sessions: dict[str, dict] = {}

    async def start(self, *, name: str, sandbox: bool = False) -> dict:
        key = base64.b64encode(secrets.token_bytes(32)).decode()
        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=True) as client:
            resp = await client.post(
                f"https://{PORTAL_HOST}{CREATE_PATH}",
                json={"key": key},
                headers=_headers(),
            )
            resp.raise_for_status()
            data = resp.json()
        if int(data.get("retcode") or 0) != 0:
            raise RuntimeError(str(data.get("msg") or "create_bind_task_failed"))
        task_id = str((data.get("data") or {}).get("task_id") or "")
        if not task_id:
            raise RuntimeError("create_bind_task_missing_task_id")
        sid = new_id("qqbind")
        self._sessions[sid] = {
            "id": sid,
            "task_id": task_id,
            "key": key,
            "name": str(name or "QQ 官方机器人"),
            "sandbox": bool(sandbox),
            "status": "pending",
            "app_id": "",
            "secret": "",
            "user_openid": "",
            "bot_id": "",
            "created_at": time.time(),
        }
        return {
            "id": sid,
            "status": "pending",
            "name": self._sessions[sid]["name"],
            "sandbox": self._sessions[sid]["sandbox"],
            "qr_url": QR_TEMPLATE.format(task_id=quote(task_id)),
        }

    async def status(self, sid: str) -> dict:
        session = self._sessions.get(sid)
        if session is None:
            raise KeyError("session_not_found")
        if session["status"] in {"completed", "expired"}:
            return self._public(session)
        if time.time() - session["created_at"] > 600:
            session["status"] = "expired"
            return self._public(session)
        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=True) as client:
            resp = await client.post(
                f"https://{PORTAL_HOST}{POLL_PATH}",
                json={"task_id": session["task_id"]},
                headers=_headers(),
            )
            resp.raise_for_status()
            data = resp.json()
        if int(data.get("retcode") or 0) != 0:
            raise RuntimeError(str(data.get("msg") or "poll_bind_result_failed"))
        d = data.get("data") or {}
        code = int(d.get("status") or 0)
        if code == COMPLETED:
            session["status"] = "completed"
            session["app_id"] = str(d.get("bot_appid") or "")
            session["user_openid"] = str(d.get("user_openid") or "")
            encrypted = str(d.get("bot_encrypt_secret") or "")
            if encrypted:
                session["secret"] = _decrypt(encrypted, session["key"])
        elif code == EXPIRED:
            session["status"] = "expired"
        return self._public(session)

    async def finish(self, sid: str) -> dict:
        session = self._sessions.get(sid)
        if session is None:
            raise KeyError("session_not_found")
        if session["status"] != "completed":
            await self.status(sid)
        if session["status"] != "completed" or not session["app_id"]:
            raise RuntimeError("scan_not_completed")
        if session.get("bot_id"):
            bot = await self._bots.get(session["bot_id"])
            if bot is not None:
                return bot
        bot = await self._bots.create(
            platform="qq",
            name=session["name"],
            title="QQ 官方机器人",
            transport="official",
            mode="official",
            config={"app_id": session["app_id"]},
        )
        session["bot_id"] = str(bot.get("id") or "")
        if self._official is not None:
            await self._official.configure(
                app_id=session["app_id"],
                secret=session["secret"],
                sandbox=session["sandbox"],
                bot_id=session["bot_id"],
            )
        else:
            cfg = dict(bot.get("config") or {})
            cfg.update({"app_id": session["app_id"], "app_secret": session["secret"], "sandbox": session["sandbox"]})
            await self._bots.update(session["bot_id"], {"config": cfg})
        updated = await self._bots.get(session["bot_id"])
        return updated or bot

    @staticmethod
    def _public(session: dict) -> dict:
        return {
            "id": session["id"],
            "status": session["status"],
            "name": session["name"],
            "sandbox": session["sandbox"],
            "app_id": session.get("app_id") or "",
            "user_openid": session.get("user_openid") or "",
        }
