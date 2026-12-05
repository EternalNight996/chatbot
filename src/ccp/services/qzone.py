"""QQ 空间本机授权 + 说说只读采集。

边界：
- 只使用用户在本机官方 QQ 登录页产生、并由用户点击授权的会话；
- 会话用 Windows DPAPI 加密后保存在本机，不写日志、不发模型；
- 只读取这个账号本来就能看到的内容，不绕过 QQ 空间权限；
- 采集结果只是用户档案的补充，不参与自动回复的硬事实。
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

QZONE_LOGIN_URL = "https://qzone.qq.com/"
QZONE_MOMENTS_URL = (
    "https://user.qzone.qq.com/proxy/domain/taotao.qq.com/cgi-bin/"
    "emotion_cgi_msglist_v6"
)
DEFAULT_LIMIT = 20
MAX_LIMIT = 50


class QzoneError(RuntimeError):
    """可返回给 UI 的 QQ 空间错误。"""

    def __init__(self, code: str, message: str = "", *, detail: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.detail = detail


def _normalize_uin(value: str) -> str:
    text = str(value or "").strip()
    if text.startswith("o") and text[1:].isdigit():
        return text[1:]
    return text


def g_tk(skey: str) -> int:
    value = str(skey or "")
    h = 5381
    for ch in value:
        h += (h << 5) + ord(ch)
        h &= 0x7FFFFFFF
    return h


def _cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join("%s=%s" % (k, v) for k, v in cookies.items() if k and v)


def _parse_jsonp(text: str) -> dict:
    raw = str(text or "").strip()
    if not raw:
        raise QzoneError("qzone_empty_response", "QQ 空间返回为空")
    if raw.startswith("{"):
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise QzoneError("qzone_bad_json", "QQ 空间返回格式异常") from exc
    match = re.search(r"^[^(]*\((.*)\)\s*;?\s*$", raw, re.S)
    if not match:
        raise QzoneError("qzone_bad_jsonp", "QQ 空间返回不是合法 JSONP")
    try:
        return json.loads(match.group(1))
    except ValueError as exc:
        raise QzoneError("qzone_bad_jsonp", "QQ 空间 JSONP 解析失败") from exc


def _clean_text(value: Any) -> str:
    text = str(value or "")
    text = re.sub(r"\[em\].*?\[/em\]", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    if os.name != "nt":
        raise QzoneError("qzone_dpapi_windows_only", "本机授权只支持 Windows")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob = _DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    if protect:
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob), "chatbot qzone session", None, None, None, 1,
            ctypes.byref(out_blob),
        )
    else:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 1, ctypes.byref(out_blob)
        )
    if not ok:
        raise QzoneError("qzone_dpapi_failed", "本机加密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def parse_moments_payload(data: dict, limit: int = DEFAULT_LIMIT) -> list[dict]:
    rows = data.get("msglist")
    if rows is None and isinstance(data.get("data"), dict):
        rows = data["data"].get("msglist")
    if not isinstance(rows, list):
        return []
    out: list[dict] = []
    for item in rows[: max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))]:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "id": str(item.get("tid") or item.get("id") or ""),
                "created_at": int(item.get("created_time") or 0),
                "text": _clean_text(item.get("content") or item.get("rt_con")),
                "secret": int(item.get("secret") or 0),
                "has_image": bool(item.get("pic") or item.get("rt_pic")),
                "source": "qzone",
            }
        )
    return out


class QzoneAuthService:
    """启动一个独立 Edge 登录窗口，抓取本机 QQ 空间会话。"""

    def __init__(self, settings) -> None:
        self._settings = settings
        self.data_dir = Path(getattr(settings, "data_dir", ".") or ".")
        self.session_path = self.data_dir / "qzone_session.json"
        self.profile_dir = self.data_dir / "qzone-edge-profile"
        self._state = "idle"
        self._message = ""
        self._uin = ""
        self._saved_at = 0
        self._task: asyncio.Task | None = None
        self._proc: subprocess.Popen | None = None
        self._port = 0
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------------- status
    def _load_session(self) -> dict:
        try:
            payload = json.loads(self.session_path.read_text(encoding="utf-8"))
            if payload.get("cipher") != "dpapi":
                return {}
            raw = base64.b64decode(str(payload.get("data") or ""))
            data = json.loads(_dpapi(raw, protect=False).decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, TypeError, QzoneError):
            return {}

    def status(self) -> dict:
        session = self._load_session()
        if session:
            self._state = "authorized"
            self._uin = str(session.get("uin") or "")
            self._saved_at = int(session.get("saved_at") or 0)
            self._message = "已授权"
        return {
            "state": self._state,
            "authorized": bool(session),
            "uin": self._uin if session else "",
            "saved_at": self._saved_at if session else 0,
            "message": self._message,
            "edge_available": bool(self._edge_path()),
        }

    # ---------------------------------------------------------------- auth
    async def start(self) -> dict:
        async with self._lock:
            if self._task is not None and not self._task.done():
                return self.status()
            if self._load_session():
                return self.status()
            self._state = "starting"
            self._message = "正在打开 QQ 登录窗口…"
            self._task = asyncio.create_task(self._run_auth(), name="ccp-qzone-auth")
            return self.status()

    async def revoke(self) -> dict:
        async with self._lock:
            self._message = "已撤销 QQ 空间授权"
            self._state = "idle"
            self._uin = ""
            self._saved_at = 0
            try:
                self.session_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("qzone session delete failed", exc_info=True)
            task = self._task
            self._task = None
            await self._close_browser()
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        return self.status()

    async def close(self) -> None:
        async with self._lock:
            await self._close_browser()
            if self._task is not None and not self._task.done():
                self._task.cancel()
                try:
                    await self._task
                except (asyncio.CancelledError, Exception):
                    pass
            self._task = None

    def session(self) -> dict:
        return self._load_session()

    def _edge_path(self) -> str:
        candidates = [
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
            + r"\Microsoft\Edge\Application\msedge.exe",
            os.environ.get("PROGRAMFILES", r"C:\Program Files")
            + r"\Microsoft\Edge\Application\msedge.exe",
            str(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
            os.environ.get("PROGRAMFILES", r"C:\Program Files")
            + r"\Google\Chrome\Application\chrome.exe",
        ]
        for item in candidates:
            if item and Path(item).is_file():
                return item
        return ""

    def _free_port(self) -> int:
        sock = socket.socket()
        try:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])
        finally:
            sock.close()

    async def _close_browser(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            proc.terminate()
            await asyncio.to_thread(proc.wait, 3)
        except Exception:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                )
            except Exception:
                pass
        if self.profile_dir.exists():
            try:
                shutil.rmtree(self.profile_dir, ignore_errors=True)
            except OSError:
                pass

    async def _run_auth(self) -> None:
        try:
            edge = self._edge_path()
            if not edge:
                raise QzoneError("qzone_edge_missing", "没有找到 Edge/Chrome，请先安装 Edge")
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self._port = self._free_port()
            self._proc = subprocess.Popen(
                [
                    edge,
                    f"--remote-debugging-port={self._port}",
                    f"--user-data-dir={self.profile_dir}",
                    "--remote-allow-origins=*",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--new-window",
                    QZONE_LOGIN_URL,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._state = "waiting_login"
            self._message = "请在弹出的 Edge 窗口用手机 QQ 扫码登录，完成后等待自动识别"
            ws_url = await self._wait_cdp_page(timeout=45)
            cookies = await self._wait_cookies(ws_url, timeout=600)
            uin = _normalize_uin(cookies.get("uin") or cookies.get("p_uin") or "")
            if not uin:
                raise QzoneError("qzone_no_uin", "没有识别到 QQ 登录态")
            payload = {
                "v": 1,
                "uin": uin,
                "cookies": cookies,
                "saved_at": int(time.time() * 1000),
                "source": "qzone_local_browser",
            }
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            encrypted = base64.b64encode(_dpapi(raw, protect=True)).decode("ascii")
            self.session_path.parent.mkdir(parents=True, exist_ok=True)
            self.session_path.write_text(
                json.dumps({"cipher": "dpapi", "data": encrypted}), encoding="utf-8"
            )
            self._uin = uin
            self._saved_at = payload["saved_at"]
            self._state = "authorized"
            self._message = "授权成功，只保存了本机会话，未保存密码"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._state = "error"
            self._message = str(getattr(exc, "message", "") or exc)[:300]
            logger.warning("qzone auth failed: %s", type(exc).__name__)
        finally:
            await self._close_browser()
            self._task = None

    async def _wait_cdp_page(self, *, timeout: float) -> str:
        deadline = time.monotonic() + timeout
        async with httpx.AsyncClient(timeout=2.0) as client:
            while time.monotonic() < deadline:
                try:
                    response = await client.get(f"http://127.0.0.1:{self._port}/json/list")
                    rows = response.json()
                    pages = [
                        item for item in rows
                        if isinstance(item, dict) and item.get("type") == "page"
                    ]
                    preferred = [
                        item for item in pages
                        if "qzone.qq.com" in str(item.get("url") or "")
                        or "qq.com" in str(item.get("url") or "")
                    ]
                    target = (preferred or pages or [{}])[0]
                    ws = str(target.get("webSocketDebuggerUrl") or "")
                    if ws:
                        return ws
                except Exception:
                    pass
                await asyncio.sleep(1.0)
        raise QzoneError("qzone_cdp_timeout", "没有等到浏览器调试端口；请确认 Edge 窗口已打开")

    async def _wait_cookies(self, ws_url: str, *, timeout: float) -> dict[str, str]:
        import websockets

        deadline = time.monotonic() + timeout
        async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as ws:
            cdp_id = 0

            async def call(method: str, params: dict | None = None) -> dict:
                nonlocal cdp_id
                cdp_id += 1
                current = cdp_id
                await ws.send(json.dumps({"id": current, "method": method, "params": params or {}}))
                while True:
                    raw = await asyncio.wait_for(ws.recv(), timeout=15)
                    message = json.loads(raw)
                    if message.get("id") == current:
                        return message

            await call("Network.enable")
            while time.monotonic() < deadline:
                result = await call("Network.getAllCookies")
                cookies = {
                    str(item.get("name")): str(item.get("value"))
                    for item in (result.get("result") or {}).get("cookies") or []
                    if str(item.get("domain") or "").endswith("qq.com")
                }
                if cookies.get("uin") or cookies.get("p_uin"):
                    if cookies.get("p_skey") or cookies.get("skey"):
                        return cookies
                await asyncio.sleep(2.0)
        raise QzoneError("qzone_login_timeout", "等待扫码超时；请重试授权")


class QzoneProvider:
    """只读说说接口。"""

    def __init__(self, auth: QzoneAuthService) -> None:
        self._auth = auth
        self._lock = asyncio.Lock()
        self._last_fetch: dict[str, float] = {}
        self.cooldown_seconds = 600

    async def fetch_moments(self, user_id: str, *, limit: int = DEFAULT_LIMIT) -> list[dict]:
        target = _normalize_uin(user_id)
        if not target.isdigit():
            raise QzoneError("qzone_bad_user", "QQ 号不合法")
        limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
        now = time.time()
        last = float(self._last_fetch.get(target, 0) or 0)
        if last and now - last < self.cooldown_seconds:
            raise QzoneError("qzone_cooldown", "同一目标 10 分钟内只采集一次，避免频繁访问")
        session = self._auth.session()
        if not session:
            raise QzoneError("qzone_not_authorized", "还没有授权 QQ 空间")
        cookies = session.get("cookies") or {}
        if not isinstance(cookies, dict):
            raise QzoneError("qzone_bad_session", "QQ 空间会话损坏，请重新授权")
        # QZone 的 g_tk 通常由 skey 计算；p_skey 作为兼容回退。
        skey = str(cookies.get("skey") or cookies.get("p_skey") or "")
        if not skey:
            raise QzoneError("qzone_no_skey", "QQ 空间会话缺少 skey，请重新授权")
        params = {
            "uin": target,
            "ftype": "0",
            "sort": "0",
            "pos": "0",
            "num": str(limit),
            "replynum": "20",
            "g_tk": str(g_tk(skey)),
            "callback": "_preloadCallback",
            "code_version": "1",
            "format": "jsonp",
            "need_private_comment": "0",
        }
        headers = {
            "Cookie": _cookie_header({str(k): str(v) for k, v in cookies.items()}),
            "Referer": "https://user.qzone.qq.com/%s" % target,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125 Safari/537.36",
        }
        async with self._lock:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                response = await client.get(QZONE_MOMENTS_URL, params=params, headers=headers)
        if response.status_code in {401, 403}:
            raise QzoneError("qzone_forbidden", "QQ 空间拒绝访问；授权可能过期或没有权限")
        if response.status_code >= 400:
            raise QzoneError("qzone_http_%s" % response.status_code, "QQ 空间暂时不可用")
        self._last_fetch[target] = now
        data = _parse_jsonp(response.text)
        if data.get("code") not in (None, 0) and not data.get("msglist"):
            raise QzoneError(
                "qzone_api_error",
                str(data.get("message") or "QQ 空间返回错误"),
            )
        return parse_moments_payload(data, limit)
