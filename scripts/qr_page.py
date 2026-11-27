"""本地二维码展示页：自动刷新 docs/qq-qr.png，方便随时扫码。"""
from __future__ import annotations

import http.server
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QR = os.path.join(ROOT, "docs", "qq-qr.png")

HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>QQ 登录二维码</title>
<style>
 body{background:#0f1115;color:#e6e8ee;font-family:system-ui;display:flex;flex-direction:column;
      align-items:center;justify-content:center;height:100vh;margin:0}
 img{background:#fff;padding:16px;border-radius:16px;width:360px;height:auto}
 p{color:#9aa3b2;font-size:14px}
</style></head>
<body>
<h2>手机 QQ（小号）扫码登录</h2>
<img id="qr" src="/qr.png" alt="二维码">
<p>每 95 秒自动换新 · 页面每 3 秒刷新图片 · 扫码后在手机端点「确认登录」</p>
<script>
setInterval(() => { document.getElementById('qr').src = '/qr.png?t=' + Date.now(); }, 3000);
</script>
</body></html>"""


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", cache="no-store"):
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("cache-control", cache)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/new"):
            subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "qq_login.py"),
                            "--qr-only", "--no-open"], capture_output=True)
            self.send_response(302)
            self.send_header("location", "/")
            self.send_header("content-length", "0")
            self.end_headers()
            return
        if self.path.startswith("/qr.png"):
            try:
                with open(QR, "rb") as fh:
                    self._send(200, fh.read(), "image/png")
            except FileNotFoundError:
                self._send(404, b"no qr yet", "text/plain")
            return
        self._send(200, HTML.encode())


http.server.ThreadingHTTPServer(("127.0.0.1", 8099), H).serve_forever()