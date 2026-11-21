"""一键 QQ 登录：重启 Lagrange → 出二维码 → 等你扫码 → 检测登录结果。

用法：
    python scripts/qq_login.py            # 完整流程（出图后打开图片，等扫码）
    python scripts/qq_login.py --qr-only  # 只出二维码，不等待
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # 控制台默认 GBK，中文会炸
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "data", "lagrange.log")
QR = os.path.join(ROOT, "docs", "qq-qr.png")
CONTAINER = "lgr"
BRIDGE = "http://127.0.0.1:3000/health"


def sh(*args: str) -> str:
    out = subprocess.run(args, capture_output=True)
    return (out.stdout + out.stderr).decode("utf-8", "replace")


def bridge_state() -> dict:
    try:
        with urllib.request.urlopen(BRIDGE, timeout=3) as r:
            import json
            return json.loads(r.read().decode())
    except Exception:
        return {}


def make_qr() -> str:
    sh("docker", "restart", CONTAINER)
    print("已重启 Lagrange，等待二维码…", flush=True)
    deadline = time.time() + 40
    last = ""
    while time.time() < deadline:
        time.sleep(3)
        last = sh("docker", "logs", CONTAINER)
        with open(LOG, "w", encoding="utf-8") as fh:
            fh.write(last)
        if "^" in last and "Please scan this QR code" in last:
            break
    out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "qr_render.py"), LOG, QR],
                         capture_output=True)
    print(out.stdout.decode("utf-8", "replace").strip())
    if out.returncode != 0:
        print(out.stderr.decode("utf-8", "replace")[:500])
    return last


def wait_login(seconds: int) -> dict | None:
    end = time.time() + seconds
    while time.time() < end:
        state = bridge_state()
        if state.get("connected") and state.get("self_id"):
            return state
        time.sleep(3)
    return None


def login_loop(rounds: int = 60) -> int:
    """持续刷新二维码，直到扫码登录成功（按增量日志判断，避免读到旧二维码）。"""
    for i in range(1, rounds + 1):
        sh("docker", "rm", "-f", CONTAINER)
        sh("docker", "run", "-d", "--name", CONTAINER, "--add-host=host.docker.internal:host-gateway",
           "-v", os.path.join(ROOT, ".tools", "lagrange-linux") + ":/app", "-w", "/app",
           "mcr.microsoft.com/dotnet/runtime:9.0",
           "bash", "-lc", "chmod +x ./Lagrange.OneBot && ./Lagrange.OneBot")
        print(f"[round {i}] 重建 Lagrange 容器，等待二维码…", flush=True)
        before = 0

        deadline = time.time() + 60
        fresh = ""
        while time.time() < deadline:
            time.sleep(2)
            fresh = sh("docker", "logs", CONTAINER)[before:]
            if "QrCode Fetched" in fresh or "Please scan this QR code" in fresh:
                break
            if "All login failed" in fresh:
                break
        if "Please scan this QR code" not in fresh:
            tail = " | ".join(fresh.splitlines()[-3:])[:300]
            print(f"[round {i}] 没拿到二维码：{tail}", flush=True)
            continue

        with open(LOG, "w", encoding="utf-8") as fh:
            fh.write(fresh)
        mtime_before = os.path.getmtime(QR) if os.path.exists(QR) else 0
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "qr_render.py"), LOG, QR],
                       capture_output=True)
        mtime_after = os.path.getmtime(QR) if os.path.exists(QR) else 0
        if mtime_after <= mtime_before:
            print(f"[round {i}] 渲染失败，重试", flush=True)
            continue
        print(f"[round {i}] 二维码已更新（约 100 秒后换新）", flush=True)

        state = wait_login(100)
        if state:
            print(f"LOGIN_OK self_id={state['self_id']}", flush=True)
            return 0
    print("LOGIN_TIMEOUT", flush=True)
    return 3


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--qr-only", action="store_true")
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--loop", action="store_true", help="持续刷新二维码直到登录成功")
    args = parser.parse_args()

    if args.loop:
        return login_loop()

    make_qr()
    if not os.path.exists(QR):
        print("生成二维码失败")
        return 1
    if not args.no_open:
        os.startfile(QR)  # noqa: S606 - 本地打开图片
    print(f"二维码：{QR}（有效期约 2 分钟，过期就重跑本命令）")
    if args.qr_only:
        return 0

    print("等待扫码登录…（最多 3 分钟）")
    deadline = time.time() + 180
    while time.time() < deadline:
        time.sleep(3)
        state = bridge_state()
        logs = sh("docker", "logs", "--tail", "25", CONTAINER)
        if state.get("connected") and state.get("self_id"):
            print(f"LOGIN_OK self_id={state['self_id']}")
            return 0
        if "Login Success" in logs or "Online" in logs:
            print("日志显示登录成功，等待 OneBot 连接…")
        if "All login failed" in logs or "QRCode expired" in logs:
            print("这张二维码已失效，重跑本命令生成新的")
            return 2
    print("超时：没有检测到登录（二维码可能已过期）")
    return 3


if __name__ == "__main__":
    sys.exit(main())