"""个人微信适配骨架（P0）。

真正收发由 integrations/wechatauto_bridge 独立进程完成；这里只做 ccp 侧薄客户端。
P0 只读；P1 再启用 message.send。
"""
from __future__ import annotations

import httpx

from .base import Adapter


class WeChatBridgeAdapter(Adapter):
    name = "wechat"

    def __init__(self, base_url: str = "http://127.0.0.1:19501", token: str = "local-only") -> None:
        self.base_url = str(base_url or "").rstrip("/")
        self.token = str(token or "")
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=20.0)
        return self._client

    def _headers(self) -> dict:
        return {"X-Bridge-Token": self.token} if self.token else {}

    async def start(self) -> None:
        # P0 不主动拉起 Bridge；由桌面端/运维单独启动。
        return None

    async def stop(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def health(self) -> dict:
        resp = await self.client.get(self.base_url + "/health", headers=self._headers())
        resp.raise_for_status()
        return resp.json()

    async def sessions(self, limit: int = 20) -> list[dict]:
        resp = await self.client.get(
            self.base_url + "/sessions", params={"limit": int(limit)}, headers=self._headers()
        )
        resp.raise_for_status()
        return list(resp.json().get("items") or [])

    async def messages(self, chat: str, limit: int = 20) -> list[dict]:
        resp = await self.client.get(
            self.base_url + "/messages",
            params={"chat": str(chat), "limit": int(limit)},
            headers=self._headers(),
        )
        resp.raise_for_status()
        return list(resp.json().get("items") or [])

    async def invoke(self, action: str, bot: dict, args: dict, *, command_id: str | None = None) -> dict:
        if action not in {"message.send", "image.send", "file.send"}:
            raise RuntimeError(f"unsupported_wechat_action:{action}")
        if str((bot or {}).get("config", {}).get("send_mode") or "readonly") == "readonly":
            raise RuntimeError("wechat_read_only")
        data = args or {}
        chat = str(data.get("session_id") or data.get("chat") or "")
        if ":" in chat:
            chat = chat.rsplit(":", 1)[-1]
        # AutoReply 的语音/媒体分段：微信没有协议级语音气泡，先把音频作为文件发出。
        for segment in data.get("segments") or []:
            if not isinstance(segment, dict) or segment.get("type") != "record":
                continue
            raw = (segment.get("data") or {}).get("file") or ""
            path = str(raw)
            if path.startswith("base64://"):
                import base64
                import tempfile
                from pathlib import Path

                suffix = ".silk"
                payload = base64.b64decode(path[len("base64://"):])
                out = Path(tempfile.gettempdir()) / ("ccp-wechat-voice-" + str(abs(hash(payload))) + suffix)
                out.write_bytes(payload)
                path = str(out)
            if not path:
                raise RuntimeError("wechat_voice_file_missing")
            resp = await self.client.post(
                self.base_url + "/send-file",
                json={"chat": chat, "path": path},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()
        endpoint = "/send"
        body = {"chat": chat, "text": str(data.get("text") or "")}
        if action in {"image.send", "file.send"}:
            endpoint = "/send-file"
            body = {"chat": chat, "path": str(data.get("path") or data.get("file") or "")}
        last = None
        for attempt in range(2):
            try:
                resp = await self.client.post(self.base_url + endpoint, json=body, headers=self._headers())
                if resp.status_code < 500:
                    resp.raise_for_status()
                    return resp.json()
                last = resp
            except Exception as exc:
                last = exc
            if attempt == 0:
                await __import__("asyncio").sleep(0.4)
        if isinstance(last, Exception):
            raise last
        last.raise_for_status()
        return last.json()
