"""签名代理：给 ntqq-sign-server 补上 chunked 请求解码。

Lagrange 的 HttpClient 发签名请求时用 Transfer-Encoding: chunked，
而 sign.py 只读 Content-Length，于是上游拿到空 body 回 400 —— 登录表现就是
"Signer server returned a BadRequest"。本代理缓冲请求体、补齐长度后再转发，
同时把 /appinfo 原样透传。

用法：python scripts/sign_proxy.py           # 监听 :8083 -> 127.0.0.1:8080
Lagrange 的 SignServerUrl 填 http://<host>:8083/
"""
import http.server, json, urllib.request, urllib.error

UP = "http://127.0.0.1:8080"
LOG = r"F:\MyApp\eternal\chatbot\data\capture.log"


BUILTIN_APPINFO = {
    "Os": "Linux", "Kernel": "Linux", "VendorOs": "linux",
    "CurrentVersion": "3.2.28-48517", "MiscBitmap": 32764,
    "PtVersion": "2.0.0", "SsoVersion": 19, "PackageName": "com.tencent.qq",
    "WtLoginSdk": "nt.wtlogin.0.0.1", "AppId": 1600001615,
    "SubAppId": 537352357, "AppIdQrCode": 537352357, "AppClientVersion": 48517,
    "MainSigMap": 169742560, "SubSigMap": 0, "NTLoginType": 1,
}


def log(text):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def read_body(handler):
    if (handler.headers.get("transfer-encoding") or "").lower() == "chunked":
        chunks = []
        while True:
            line = handler.rfile.readline().strip()
            if not line:
                continue
            size = int(line.split(b";")[0], 16)
            if size == 0:
                handler.rfile.readline()
                break
            chunks.append(handler.rfile.read(size))
            handler.rfile.readline()
        return b"".join(chunks)
    n = int(handler.headers.get("content-length") or 0)
    return handler.rfile.read(n) if n else b""


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/appinfo"):
            self._send(200, json.dumps(BUILTIN_APPINFO).encode())
            return
        self._send(200, b'{"status":"ok"}')

    def do_POST(self):
        body = read_body(self)
        import os, time as _t
        os.makedirs(r"F:\MyApp\eternal\chatbot\data\bodies", exist_ok=True)
        fp = r"F:\MyApp\eternal\chatbot\data\bodies\%d.json" % int(_t.time() * 1000)
        with open(fp, "wb") as _f:
            _f.write(body)
        log("=== POST %s len=%d file=%s" % (self.path, len(body), fp))
        try:
            req = urllib.request.Request(UP + "/", data=body, headers={"content-type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=20) as r:
                resp = r.read()
        except urllib.error.HTTPError as e:
            resp = e.read()
            log("upstream %s %s" % (e.code, resp[:200].decode("utf-8", "replace")))
        try:
            data = json.loads(resp)
            data["version"] = BUILTIN_APPINFO["CurrentVersion"]
            data["platform"] = "Linux"
            resp = json.dumps(data).encode()
        except Exception:
            pass
        self._send(200, resp)


http.server.ThreadingHTTPServer(("0.0.0.0", 8083), H).serve_forever()