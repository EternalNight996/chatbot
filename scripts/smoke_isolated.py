#!/usr/bin/env python
"""隔离端口 + 假 OneBot 的 14 项 smoke（不碰生产 8787 / 真群）。

    python scripts/smoke_isolated.py
    python scripts/smoke_isolated.py --port 8790 --onebot-port 3011 --keep

流程：起一个临时控制面（独立 data_dir / 独立 DB / `--no-mock`），再起
`fake_onebot.py` 扮演协议端；14 项检查全部在这套隔离实例上完成。
真实群只读：若本机存在生产库，只读统计 `qq:group:*` 消息数，前后必须不变。
退出码 0 = 14/14，1 = 有失败；无论成败都会停掉两个子进程。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
TOKEN = secrets.token_hex(16)
PROD_PORTS = {8787, 3000, 3001, 5099}
PROD_DB = Path(r"D:\Chatbot\data\ccp.db")

PASS = 0
FAIL = 0


def add(check_id: str, title: str, ok: bool, detail: str) -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        tag = "PASS"
    else:
        FAIL += 1
        tag = "FAIL"
    print(f"{check_id} {tag}  {title}  [{detail}]", flush=True)


def port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def listen_addresses(port: int) -> list[str]:
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return []
    rows: list[str] = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0].upper() == "TCP" and parts[1].endswith(f":{port}"):
            if parts[-2].upper() in {"LISTENING", "侦听"}:
                rows.append(parts[1])
    return rows


def wait_http(url: str, seconds: float = 30.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=2.0).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def mcp_probe(base: str) -> tuple[int, int]:
    """返回 (无 token 状态码, 带 token 工具数)。"""
    try:
        noauth = httpx.post(
            f"{base}/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            timeout=8.0,
        ).status_code
    except Exception:
        noauth = 0
    headers = {
        "Authorization": "Bearer " + TOKEN,
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }

    def parse(resp):
        if "text/event-stream" in resp.headers.get("content-type", ""):
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:].strip())
            return {}
        return resp.json()

    try:
        init = httpx.post(
            f"{base}/mcp/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "smoke-isolated", "version": "1"},
                },
            },
            timeout=10.0,
        )
        sid = init.headers.get("mcp-session-id")
        if sid:
            headers["mcp-session-id"] = sid
        httpx.post(
            f"{base}/mcp/", headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout=8.0,
        )
        tl = httpx.post(
            f"{base}/mcp/", headers=headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, timeout=10.0,
        )
        tools = (parse(tl).get("result") or {}).get("tools") or []
        return noauth, len(tools)
    except Exception:
        return noauth, 0


def bot_list(base: str) -> list[dict]:
    response = httpx.get(f"{base}/api/fleet/bots", timeout=8.0)
    response.raise_for_status()
    return list((response.json() or {}).get("items") or [])


def wait_bot(base: str, seconds: float = 20.0) -> dict | None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            items = bot_list(base)
            if items:
                return items[0]
        except Exception:
            pass
        time.sleep(0.5)
    return None


def prod_group_count() -> int | None:
    if not PROD_DB.exists():
        return None
    try:
        conn = sqlite3.connect(f"file:{PROD_DB}?mode=ro", uri=True, timeout=3.0)
        try:
            row = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE session_id LIKE 'qq:group:%'"
            ).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="隔离实例 14 项 smoke")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--onebot-port", type=int, default=3011)
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--keep", action="store_true", help="保留临时目录和日志")
    args = parser.parse_args()

    if {args.port, args.onebot_port} & PROD_PORTS:
        print("refuse: isolated ports collide with production ports", file=sys.stderr)
        return 2
    if args.port == args.onebot_port:
        print("refuse: --port and --onebot-port must differ", file=sys.stderr)
        return 2

    data_dir = Path(args.data_dir) if args.data_dir else Path(tempfile.mkdtemp(prefix="ccp-smoke-"))
    data_dir.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{args.port}"
    onebot = f"http://127.0.0.1:{args.onebot_port}"
    prod_before = prod_group_count()

    env = os.environ.copy()
    env.update(
        {
            "CCP_DATA_DIR": str(data_dir),
            "CCP_DB": str(data_dir / "ccp.db"),
            "CCP_MOCK": "0",
            "CCP_PROVIDER": "external",
            "CCP_HOST": "127.0.0.1",
            "CCP_PORT": str(args.port),
            "CCP_ONEBOT_URL": onebot,
            "CCP_ONEBOT_TOKEN": TOKEN,
            "CCP_MCP_TOKEN": TOKEN,
            "CCP_AI_ENABLED": "0",
            "CCP_DRIVER_AUTO_START": "0",
            "PYTHONPATH": str(REPO_ROOT / "src"),
        }
    )

    ccp_log = (data_dir / "ccp.log").open("w", encoding="utf-8")
    ccp_err = (data_dir / "ccp.err.log").open("w", encoding="utf-8")
    fake_log = (data_dir / "fake-onebot.log").open("w", encoding="utf-8")
    ccp_proc = None
    fake_proc = None
    try:
        fake_proc = subprocess.Popen(
            [PYTHON, str(REPO_ROOT / "scripts" / "fake_onebot.py"), "serve",
             "--port", str(args.onebot_port), "--token", TOKEN,
             "--ccp", f"{base}/api/onebot/event", "--ccp-token", TOKEN],
            cwd=str(REPO_ROOT), env=env, stdout=fake_log, stderr=subprocess.STDOUT,
        )
        ccp_proc = subprocess.Popen(
            [PYTHON, "-m", "ccp", "--host", "127.0.0.1", "--port", str(args.port),
             "--db", str(data_dir / "ccp.db"), "--no-mock"],
            cwd=str(REPO_ROOT), env=env, stdout=ccp_log, stderr=ccp_err,
        )

        ready = wait_http(f"{base}/openapi.json", 40.0)
        add("S01", "isolated control plane listens", ready, f"port={args.port}")

        addrs = listen_addresses(args.port)
        add("S02", "isolated control plane bound to loopback",
            bool(addrs) and all(a.startswith("127.0.0.1:") for a in addrs), f"addr={','.join(addrs)}")

        spec_ok = False
        try:
            spec_ok = bool(httpx.get(f"{base}/openapi.json", timeout=8.0).json().get("openapi"))
        except Exception:
            pass
        add("S03", "GET /openapi.json returns a spec", spec_ok, f"http={base}")

        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        version = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M).group(1)
        info_ok = False
        info_detail = "unreachable"
        try:
            info = httpx.get(f"{base}/api/system/info", timeout=8.0).json()
            info_ok = (
                info.get("mock") is False
                and Path(str(info.get("db_path"))).resolve() == (data_dir / "ccp.db").resolve()
                and info.get("version") == version
            )
            info_detail = f"version={info.get('version')} mock={info.get('mock')} db={info.get('db_path')}"
        except Exception:
            pass
        add("S04", "isolated instance identity and db", info_ok, info_detail)

        noauth, tools = mcp_probe(base)
        add("S05", "MCP rejects request without token", noauth == 401, f"status={noauth}")
        add("S06", "MCP initialize 200 and tools >= 81", tools >= 81, f"tools={tools}")

        login_ok = False
        try:
            login = httpx.post(f"{onebot}/get_login_info", json={}, timeout=8.0).json()
            login_ok = login.get("retcode") == 0 and bool((login.get("data") or {}).get("user_id"))
        except Exception:
            pass
        add("S07", "fake OneBot login probe", login_ok, "self_id_present=%s" % login_ok)

        ob_addrs = listen_addresses(args.onebot_port)
        add("S08", "fake OneBot bound to loopback",
            bool(ob_addrs) and all(a.startswith("127.0.0.1:") for a in ob_addrs),
            f"addr={','.join(ob_addrs)}")

        add("S09", "isolated ports avoid production", not ({args.port, args.onebot_port} & PROD_PORTS),
            f"ccp={args.port} onebot={args.onebot_port}")

        bot = wait_bot(base)
        add("S10", "synced bot is readable and state is valid",
            bot is not None and bot.get("work_state") in {"working", "paused"},
            f"bots={1 if bot else 0} state={(bot or {}).get('work_state')}")

        groups = (bot or {}).get("config", {}).get("groups")
        add("S11", "group allow-list is a list", isinstance(groups, list), f"groups={len(groups or [])}")

        announce = ((bot or {}).get("config", {}).get("announce") or {}).get("enabled")
        # 缺省（None）等价于关闭；只有显式 true 才算开启。
        add("S12", "announce is disabled on a fresh isolated bot", announce is not True,
            f"enabled={announce}")

        alive = bool(ccp_proc and ccp_proc.poll() is None and fake_proc and fake_proc.poll() is None)
        add("S13", "both isolated processes are alive", alive,
            f"ccp={ccp_proc.poll() if ccp_proc else 'na'} fake={fake_proc.poll() if fake_proc else 'na'}")

        roundtrip = False
        detail = "not-run"
        if bot:
            try:
                config = dict(bot.get("config") or {})
                config["groups"] = [111]
                httpx.patch(f"{base}/api/bots/{bot['id']}", json={"config": config}, timeout=10.0)
                httpx.post(f"{base}/api/bots/{bot['id']}/work", json={"enabled": True}, timeout=10.0)
                sent = httpx.post(
                    f"{base}/api/chat/send",
                    json={"bot_id": bot["id"], "session_id": "qq:group:111", "text": "isolated smoke"},
                    timeout=10.0,
                )
                httpx.post(
                    f"{onebot}/_inject_group_message",
                    json={"group_id": 111, "text": "isolated ping", "at_self": True},
                    timeout=10.0,
                )
                time.sleep(1.0)
                outbound = httpx.get(f"{onebot}/_sent", timeout=8.0).json().get("items") or []
                inbound = httpx.get(
                    f"{base}/api/chat/messages", params={"session_id": "qq:group:111", "limit": 50},
                    timeout=8.0,
                ).json().get("items") or []
                out_ok = any(
                    item.get("action") == "/send_group_msg"
                    and str((item.get("payload") or {}).get("group_id")) == "111"
                    and "isolated smoke" in str((item.get("payload") or {}).get("message"))
                    for item in outbound
                )
                in_ok = any("isolated ping" in str(row.get("content")) for row in inbound)
                roundtrip = sent.status_code == 200 and out_ok and in_ok
                detail = f"send={sent.status_code} outbound={out_ok} inbound={in_ok}"
            except Exception as exc:  # noqa: BLE001
                detail = f"error={type(exc).__name__}"

        # 真实群只读：隔离测试前后，生产群消息数必须不变；变了就判失败。
        prod_after = prod_group_count()
        if prod_before is not None and prod_after is not None:
            delta = prod_after - prod_before
            roundtrip = roundtrip and delta == 0
            detail = f"{detail} prod_delta={delta}"
            print(f"INFO  real-group messages: before={prod_before} after={prod_after} "
                  f"delta={delta} (read-only)", flush=True)
        add("S14", "fake OneBot round-trip (send + receive)", roundtrip, detail)
    finally:
        for proc in (ccp_proc, fake_proc):
            if proc is not None and proc.poll() is None:
                proc.terminate()
        for proc in (ccp_proc, fake_proc):
            if proc is not None:
                try:
                    proc.wait(timeout=8)
                except Exception:
                    proc.kill()
        ccp_log.close()
        ccp_err.close()
        fake_log.close()

    print(f"\nSMOKE {PASS}/{PASS + FAIL} passed", flush=True)
    if FAIL:
        print(f"logs kept at {data_dir}", flush=True)
        return 1
    if not args.keep:
        shutil.rmtree(data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
