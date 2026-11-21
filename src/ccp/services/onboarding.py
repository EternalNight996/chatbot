from __future__ import annotations

import hashlib
import random
import time

from ..ids import new_id

PLATFORMS = [
    {
        "id": "qq",
        "name": "QQ",
        "color": "#12B7F5",
        "login": "qr",
        "note": "QQ 群 / 私聊机器人",
        "available": True,
    },
    {
        "id": "wechat",
        "name": "微信",
        "color": "#07C160",
        "login": "qr",
        "note": "个人微信 / 客服助手",
        "available": True,
    },
    {
        "id": "wecom",
        "name": "企业微信",
        "color": "#2F7DFF",
        "login": "qr",
        "note": "企业微信应用 / 外部联系人",
        "available": True,
    },
    {
        "id": "telegram",
        "name": "Telegram",
        "color": "#229ED9",
        "login": "token",
        "note": "Bot Token 接入",
        "available": True,
    },
    {
        "id": "discord",
        "name": "Discord",
        "color": "#5865F2",
        "login": "token",
        "note": "Bot Token 接入",
        "available": True,
    },
]

TTL_SECONDS = 180


def _qr_svg(seed: str, size: int = 25) -> str:
    """Deterministic pseudo-QR for the demo login flow (not scannable)."""
    margin = 2
    total = size + margin * 2
    rng = random.Random(int(hashlib.sha256(seed.encode()).hexdigest()[:12], 16))
    grid = [[False] * size for _ in range(size)]

    def finder(ox: int, oy: int) -> None:
        for y in range(7):
            for x in range(7):
                edge = x in (0, 6) or y in (0, 6)
                core = 2 <= x <= 4 and 2 <= y <= 4
                grid[oy + y][ox + x] = edge or core

    finder(0, 0)
    finder(size - 7, 0)
    finder(0, size - 7)
    for i in range(8, size - 8):
        grid[6][i] = i % 2 == 0
        grid[i][6] = i % 2 == 0
    for y in range(size):
        for x in range(size):
            if (x <= 7 and y <= 7) or (x >= size - 8 and y <= 7) or (x <= 7 and y >= size - 8):
                continue
            grid[y][x] = rng.random() < 0.46

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}"'
        f' width="220" height="220" shape-rendering="crispEdges">',
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>',
    ]
    for y in range(size):
        for x in range(size):
            if grid[y][x]:
                parts.append(
                    f'<rect x="{x + margin}" y="{y + margin}" width="1" height="1" fill="#111111"/>'
                )
    parts.append("</svg>")
    return "".join(parts)


class OnboardingService:
    """Simulated platform login. Real QR/token validation lands with the adapters."""

    def __init__(self) -> None:
        self._sessions: dict[str, dict] = {}

    def platforms(self) -> list[dict]:
        return PLATFORMS

    def start_qr(self, platform: str) -> dict:
        meta = next((p for p in PLATFORMS if p["id"] == platform), None)
        if meta is None:
            raise ValueError(f"unsupported_platform: {platform}")
        sid = new_id("login")
        now = int(time.time())
        session = {
            "id": sid,
            "platform": platform,
            "status": "pending",
            "created_at": now,
            "expires_at": now + TTL_SECONDS,
            "profile": None,
            "qr_svg": _qr_svg(sid),
        }
        self._sessions[sid] = session
        return {k: session[k] for k in ("id", "platform", "status", "expires_at", "qr_svg")}

    def scan(self, sid: str) -> dict:
        session = self._require(sid)
        if session["status"] == "expired":
            raise ValueError("session_expired")
        if session["status"] == "pending":
            names = {"qq": "QQ", "wechat": "微信", "wecom": "企业微信", "telegram": "Telegram", "discord": "Discord"}
            session["status"] = "scanned"
            session["profile"] = {
                "nickname": names.get(session["platform"], session["platform"]) + "用户_" + sid[-4:],
                "platform": session["platform"],
            }
        return self.status(sid)

    def connect_token(self, platform: str, token: str) -> dict:
        if platform not in {p["id"] for p in PLATFORMS}:
            raise ValueError(f"unsupported_platform: {platform}")
        if len(token.strip()) < 8:
            raise ValueError("invalid_token")
        sid = new_id("login")
        now = int(time.time())
        profile = {"nickname": f"{platform}_bot_{token.strip()[-4:]}", "platform": platform}
        self._sessions[sid] = {
            "id": sid,
            "platform": platform,
            "status": "scanned",
            "created_at": now,
            "expires_at": now + TTL_SECONDS,
            "profile": profile,
            "qr_svg": None,
        }
        return self.status(sid)

    def status(self, sid: str) -> dict:
        session = self._require(sid)
        if session["status"] in {"pending", "scanned"} and time.time() > session["expires_at"]:
            session["status"] = "expired"
        return {
            "id": session["id"],
            "platform": session["platform"],
            "status": session["status"],
            "expires_at": session["expires_at"],
            "profile": session["profile"],
        }

    def confirm(self, sid: str) -> dict:
        session = self._require(sid)
        if session["status"] not in {"scanned", "confirmed"}:
            raise ValueError(f"login_not_ready: {session['status']}")
        session["status"] = "confirmed"
        return self.status(sid)

    def _require(self, sid: str) -> dict:
        session = self._sessions.get(sid)
        if session is None:
            raise ValueError("session_not_found")
        return session
