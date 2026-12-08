"""wechatauto 本地桥（P0 只读）。

依赖 wechatauto-replica：
    pip install -e <path-to-wechatauto-replica>
    pip install winsdk pypinyin

只监听 127.0.0.1；只读数据库，不驱动微信窗口。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOST = os.environ.get("WECHAT_BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("WECHAT_BRIDGE_PORT", "19501"))
TOKEN = os.environ.get("WECHAT_BRIDGE_TOKEN", "local-only")
READ_ONLY = os.environ.get("WECHAT_BRIDGE_READONLY", "1") not in {"0", "false", "False"}
ACCOUNT = os.environ.get("WECHAT_ACCOUNT", "").strip()
HWND = os.environ.get("WECHAT_HWND", "").strip()
_WX = None


def _wechat_running() -> bool:
    try:
        import psutil

        return any(
            str(p.info.get("name") or "").lower() in {"weixin.exe", "wechat.exe"}
            for p in psutil.process_iter(["name"])
        )
    except Exception:
        return True


def _focus_wechat() -> bool:
    """尽量把微信主窗口带到前台；UIA 在后台窗口上容易卡住。"""
    try:
        import ctypes
        import time

        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW("WeChatMainWndForPC", None) or user32.FindWindowW(None, "微信")
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.25)
        return True
    except Exception:
        return False


def _db():
    from wechatauto import WeChatDB

    return WeChatDB(account=ACCOUNT) if ACCOUNT else WeChatDB()


def _account_info(db) -> dict:
    info = dict(db.get_self_info() or {})
    info["wxid"] = info.get("wxid") or info.get("username") or ""
    info["nickname"] = info.get("nickname") or info.get("nick_name") or ""
    info["avatar"] = "/avatar"
    return info


def _avatar_bytes(db) -> tuple[bytes, str]:
    """从本地头像缓存/contact.head_img_md5 取当前账号头像。"""
    info = db.get_self_info() or {}
    username = str(info.get("username") or db.wxid or "")
    md5 = str(info.get("head_img_md5") or "")
    if md5:
        for root in (Path(db.account_dir) / "temp" / "head_image", Path(db.account_dir) / "db_storage" / "head_image"):
            for name in (md5, md5 + ".jpg", md5 + ".png"):
                path = root / name
                if path.is_file():
                    data = path.read_bytes()
                    mime = "image/png" if data.startswith(bytes([0x89]) + b"PNG") else "image/jpeg"
                    return data, mime
    try:
        conn = db._open(os.path.join("contact", "contact.db"))
        try:
            row = conn.execute(
                "SELECT head_img_md5 FROM contact WHERE username=? LIMIT 1", (username,)
            ).fetchone()
            if row and row[0]:
                md5 = str(row[0])
        finally:
            conn.close()
    except Exception:
        pass
    roots = [
        Path(db.account_dir) / "temp" / "head_image",
        Path(db.account_dir) / "db_storage" / "head_image",
    ]
    if md5:
        for root in roots:
            for name in (md5, md5 + ".jpg", md5 + ".png"):
                path = root / name
                if path.is_file():
                    data = path.read_bytes()
                    mime = "image/png" if data.startswith(bytes([0x89]) + b"PNG") else "image/jpeg"
                    return data, mime
    try:
        conn = db._open(os.path.join("head_image", "head_image.db"))
        try:
            row = conn.execute(
                "SELECT image_buffer FROM head_image WHERE username=? LIMIT 1", (username,)
            ).fetchone()
            if row and row[0]:
                data = bytes(row[0])
                mime = "image/png" if data.startswith(bytes([0x89]) + b"PNG") else "image/jpeg"
                return data, mime
        finally:
            conn.close()
    except Exception:
        pass
    raise FileNotFoundError("avatar_not_found")


class Handler(BaseHTTPRequestHandler):
    server_version = "wechatauto-bridge/0.1"

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self) -> bool:
        supplied = self.headers.get("X-Bridge-Token") or ""
        if supplied != TOKEN:
            self._send(401, {"ok": False, "error": "unauthorized"})
            return False
        return True

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        # 头像用于 <img>，不能带自定义请求头；只监听 127.0.0.1，单独放行。
        if parsed.path == "/avatar":
            try:
                data, mime = _avatar_bytes(_db())
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "private, max-age=300")
                self.end_headers()
                self.wfile.write(data)
            except Exception as exc:
                self._send(404, {"ok": False, "error": "avatar_not_found", "detail": str(exc)[:100]})
            return
        if not self._auth():
            return
        try:
            if parsed.path == "/health":
                if not _wechat_running():
                    self._send(503, {"ok": False, "error": "wechat_not_running", "detail": "微信客户端未运行，请先打开并登录微信"})
                    return
                db = _db()
                info = _account_info(db)
                self._send(200, {"ok": True, "account": info, "read_only": READ_ONLY})
                return
            if parsed.path == "/account":
                db = _db()
                self._send(200, {"ok": True, "account": _account_info(db)})
                return
            if parsed.path == "/accounts":
                from wechatauto import list_accounts

                items = list_accounts()
                for item in items:
                    wxid = str(item.get("wxid") or "")
                    item["nickname"] = wxid
                    try:
                        from wechatauto import WeChatDB

                        info = WeChatDB(account=str(item.get("account") or "")).get_self_info() or {}
                        item["nickname"] = str(info.get("nick_name") or info.get("nickname") or wxid)
                    except Exception:
                        pass
                self._send(200, {"ok": True, "items": items})
                return
            if parsed.path == "/sessions":
                limit = int(qs.get("limit", ["20"])[0])
                db = _db()
                items = db.get_sessions(limit=limit)
                for item in items:
                    username = str(item.get("username") or "")
                    try:
                        item["nickname"] = db.get_nickname(username)
                    except Exception:
                        item["nickname"] = username
                self._send(200, {"ok": True, "items": items})
                return
            if parsed.path == "/voice":
                chat = str(qs.get("chat", [""])[0]).strip()
                local_id = str(qs.get("local_id", [""])[0]).strip()
                if not chat or not local_id.isdigit():
                    self._send(400, {"ok": False, "error": "chat_and_local_id_required"})
                    return
                try:
                    from wechatauto.media import MediaDownloader

                    save_dir = Path(os.environ.get("WECHAT_MEDIA_DIR") or (Path.cwd() / "media"))
                    save_dir.mkdir(parents=True, exist_ok=True)
                    path = MediaDownloader(_db(), save_dir=str(save_dir)).download_voice(
                        chat, int(local_id), save_dir=str(save_dir), to_wav=True
                    )
                    if not path:
                        self._send(404, {"ok": False, "error": "voice_not_ready", "detail": "语音未在微信中播放/接收过，或没有 server_id"})
                        return
                    self._send(200, {"ok": True, "path": str(path), "name": Path(path).name})
                except Exception as exc:
                    self._send(500, {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:300]})
                return
            if parsed.path == "/media":
                chat = str(qs.get("chat", [""])[0]).strip()
                local_id = str(qs.get("local_id", [""])[0]).strip()
                if not chat or not local_id.isdigit():
                    self._send(400, {"ok": False, "error": "chat_and_local_id_required"})
                    return
                try:
                    from wechatauto.media import MediaDownloader

                    save_dir = Path(os.environ.get("WECHAT_MEDIA_DIR") or (Path.cwd() / "media"))
                    save_dir.mkdir(parents=True, exist_ok=True)
                    path = MediaDownloader(_db(), save_dir=str(save_dir)).download_media(chat, int(local_id), save_dir=str(save_dir))
                    if not path:
                        self._send(404, {"ok": False, "error": "media_not_ready", "detail": "媒体未下载完成，请先在微信中打开一次"})
                        return
                    self._send(200, {"ok": True, "path": str(path), "name": Path(path).name})
                except Exception as exc:
                    self._send(500, {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:300]})
                return
            if parsed.path == "/media-file":
                name = str(qs.get("name", [""])[0]).strip()
                root = (Path(os.environ.get("WECHAT_MEDIA_DIR") or (Path.cwd() / "media"))).resolve()
                path = (root / name).resolve()
                if not name or root not in path.parents or not path.is_file():
                    self._send(404, {"ok": False, "error": "media_file_not_found"})
                    return
                data = path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % path.name)
                self.end_headers()
                self.wfile.write(data)
                return
            if parsed.path == "/messages":
                chat = (qs.get("chat") or [""])[0].strip()
                if not chat:
                    self._send(400, {"ok": False, "error": "chat_required"})
                    return
                limit = int(qs.get("limit", ["20"])[0])
                db = _db()
                items = db.get_messages(chat, limit=limit)
                names = {}
                for item in items:
                    sender = str(item.get("sender_username") or "")
                    item["is_self"] = sender == str(db.wxid or "")
                    if sender and sender not in names:
                        try:
                            names[sender] = db.get_nickname(sender)
                        except Exception:
                            names[sender] = sender
                    item["sender_nickname"] = names.get(sender) or sender
                self._send(200, {"ok": True, "items": items})
                return
            self._send(404, {"ok": False, "error": "not_found"})
        except Exception as exc:
            self._send(500, {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:300]})

    def do_POST(self):
        global _WX
        if not self._auth():
            return
        if urlparse(self.path).path == "/send-file":
            if READ_ONLY:
                self._send(501, {"ok": False, "error": "read_only", "detail": "bridge is read-only; enable send mode first"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                chat = str(body.get("chat") or "").strip()
                path = str(body.get("path") or "").strip()
                if not chat or not path:
                    self._send(400, {"ok": False, "error": "chat_and_path_required"})
                    return
                if not os.path.isfile(path):
                    self._send(400, {"ok": False, "error": "file_not_found", "detail": path})
                    return
                from wechatauto import WeChat

                if _WX is None:
                    _WX = WeChat(db=_db())
                _focus_wechat()
                try:
                    resp = _WX.SendFiles(path, who=chat)
                except Exception:
                    _WX = None
                    raise
                ok = bool(getattr(resp, "is_success", False))
                self._send(200 if ok else 502, {
                    "ok": ok,
                    "message": str(resp.get("message") or resp.get("msg") or "") if isinstance(resp, dict) else str(resp),
                    "data": resp.get("data") if isinstance(resp, dict) else None,
                })
            except Exception as exc:
                self._send(500, {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:300]})
            return
        if urlparse(self.path).path == "/send":
            if READ_ONLY:
                self._send(501, {"ok": False, "error": "read_only", "detail": "bridge is read-only; enable send mode first"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                chat = str(body.get("chat") or "").strip()
                text = str(body.get("text") or "")
                if not chat or not text:
                    self._send(400, {"ok": False, "error": "chat_and_text_required"})
                    return
                from wechatauto import WeChat

                if _WX is None:
                    _WX = WeChat(db=_db())
                _focus_wechat()
                try:
                    resp = _WX.SendMsg(text, who=chat)
                except Exception:
                    # 窗口可能刚被关闭/重开，丢掉缓存对象，下一次请求重新定位主窗口。
                    _WX = None
                    raise
                ok = bool(getattr(resp, "is_success", False))
                self._send(200 if ok else 502, {
                    "ok": ok,
                    "message": str(resp.get("message") or resp.get("msg") or "") if isinstance(resp, dict) else str(resp),
                    "data": resp.get("data") if isinstance(resp, dict) else None,
                })
            except Exception as exc:
                self._send(500, {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:300]})
            return
        self._send(404, {"ok": False, "error": "not_found"})


def main() -> None:
    print(f"wechatauto bridge on http://{HOST}:{PORT} read_only={READ_ONLY}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
