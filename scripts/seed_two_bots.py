#!/usr/bin/env python
"""v1.3.0 两 bot fixture（W1-07）。

在一个隔离实例上造出 A（已接入）与 B（未接入）两个 bot，把读回结果写成
fixture JSON，供 AC-01~AC-10 的脚本读取 `bot_a.id` / `bot_b.id`，禁止手写猜 id。

默认自起隔离栈（不碰 8787/8788/3000/3001/5099）：

    python scripts/seed_two_bots.py --port 8791 --onebot-port 13005 \
        --json docs/design/v1.3.0/fixture-two-bots.json

也可以对已运行的实例执行（fixture 仍落盘，不启动/停止任何进程）：

    python scripts/seed_two_bots.py --base http://127.0.0.1:8791 \
        --json docs/design/v1.3.0/fixture-two-bots.json

A：self_id 默认 2147314156（隔离库用 --a-self-id 20001），config.groups=[984074316]，
   work_state=working，值班人 duty=xiaozao，1 条人设（走 bot persona API）；
   v1.3.0 schema 就绪时再落 1 条事实/1 个班次。
B：self_id 默认 10002（隔离库用 --b-self-id 20002），config.groups=[]，work_state=stopped，
   无人设无事实；`/api/bots/{B}/gateway` 在 v1.3.0 就绪时必须返回 state=unbound。

D13 双库隔离：AC-01/02/10 用生产库只读副本（1 bot），AC-03~09 用本脚本的全新隔离库
（A/B self_id 20001/20002，不复用生产号 2147314156）。

硬断言（失败退出 1）：/api/fleet/bots 恰好 2 条；A/B 字段逐项读回一致；
真实群 984074316 在造数前后的生产库消息数 delta=0；fake OneBot 未向该群发消息。

v1.3.0 尚未实现的端点/schema 会写进 fixture 的 `pending_v130`，默认不判失败；
加 `--require-v130` 时一并判失败（W2 之后跑 AC 用这个开关）。
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
PROD_DB = Path(r"D:\Chatbot\data\ccp.db")
FORBIDDEN_PORTS = {8787, 8788, 3000, 3001, 5099}
GROUP_ID = 984074316
A_SELF_ID = "2147314156"
B_SELF_ID = "10002"
TAG = "qa-fixture-v130"
PERSONA_A = (
    "你是值班小舟（QA fixture A）。只做测试，不接真实群；"
    "回答先给结论，再给一句依据。"
)
PERSONA_MARK = "QA fixture A"


class Checker:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        if ok:
            self.passed += 1
            print(f"ASSERT PASS  {name}  [{detail}]", flush=True)
        else:
            self.failed += 1
            print(f"ASSERT FAIL  {name}  [{detail}]", flush=True)
        return ok


def now_ms() -> int:
    return int(time.time() * 1000)


def iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def listener_pids(ports: list[int]) -> list[int]:
    """Windows 上 venv 的 python.exe 会再拉一层子进程；--keep 要记真正监听端口的 pid。"""
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return []
    wanted = {f":{port}" for port in ports}
    pids: set[int] = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        if parts[-2].upper() not in {"LISTENING", "监听"}:
            continue
        if any(parts[1].endswith(suffix) for suffix in wanted):
            try:
                pids.add(int(parts[-1]))
            except ValueError:
                pass
    return sorted(pids)


def wait_http(url: str, seconds: float = 40.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1.5).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def wait_for(predicate, seconds: float = 15.0, interval: float = 0.5):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except Exception:
            pass
        time.sleep(interval)
    return None


def real_group_count() -> int | None:
    """只读生产库，统计真实群 984074316 的消息数；库不可读返回 None。"""
    if not PROD_DB.exists():
        return None
    try:
        conn = sqlite3.connect(f"file:{PROD_DB.as_posix()}?mode=ro", uri=True, timeout=3.0)
        try:
            row = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE session_id = ?",
                [f"qq:group:{GROUP_ID}"],
            ).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()
    except Exception:
        return None


def fetch_bots(client: httpx.Client, base: str) -> list[dict]:
    response = client.get(f"{base}/api/fleet/bots", timeout=10.0)
    response.raise_for_status()
    return list((response.json() or {}).get("items") or [])


def fetch_bot(client: httpx.Client, base: str, bot_id: str) -> dict:
    response = client.get(f"{base}/api/fleet/bots/{bot_id}", timeout=10.0)
    response.raise_for_status()
    return response.json() or {}


def delete_bot(client: httpx.Client, base: str, bot_id: str) -> None:
    try:
        client.delete(f"{base}/api/bots/{bot_id}", timeout=10.0)
    except Exception:
        pass


def cleanup_fixture(client: httpx.Client, base: str) -> list[str]:
    """只删本 fixture 标记的 bot（隔离库内），保证脚本可重复执行。"""
    removed: list[str] = []
    for item in fetch_bots(client, base):
        tags = item.get("tags") or []
        if TAG in tags:
            delete_bot(client, base, item["id"])
            removed.append(item["id"])
    return removed


def find_by_self_id(client: httpx.Client, base: str, self_id: str) -> dict | None:
    for item in fetch_bots(client, base):
        try:
            detail = fetch_bot(client, base, item["id"])
        except Exception:
            continue
        config = detail.get("config") or {}
        if str(config.get("self_id") or config.get("uin") or "") == self_id:
            return detail
    return None


def patch_config(
    client: httpx.Client,
    base: str,
    bot_id: str,
    config: dict,
    *,
    name: str | None = None,
    title: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    body: dict = {"config": config}
    if name is not None:
        body["name"] = name
    if title is not None:
        body["title"] = title
    if tags is not None:
        body["tags"] = tags
    response = client.patch(f"{base}/api/bots/{bot_id}", json=body, timeout=15.0)
    response.raise_for_status()
    return response.json() or {}


def create_bot(
    client: httpx.Client,
    base: str,
    *,
    name: str,
    title: str,
    work_state: str,
    transport: str,
    endpoint: str | None,
    config: dict,
    tags: list[str],
) -> dict:
    """创建时不要带 config.self_id/uin：1.2.x 会触发 QQ 账号注入，隔离环境不需要。"""
    body = {
        "platform": "qq",
        "name": name,
        "title": title,
        "persona": "",
        "tags": tags,
        "antirevoke_enabled": True,
        "work_state": work_state,
        "transport": transport,
        "endpoint": endpoint,
        "config": config,
        "mode": "official",
    }
    response = client.post(f"{base}/api/bots", json=body, timeout=20.0)
    response.raise_for_status()
    return response.json() or {}


def db_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def seed_v130_rows(db_path: Path, a_id: str) -> dict:
    """v1.3.0 schema 就绪时给 A 落 1 条事实/1 个班次/1 条 personas 行。

    1.2.x 的这三张表还没有 bot_id 列：不伪造，记 skipped 交给 pending 列表。
    """
    report: dict = {"personas": "skipped", "person_facts": "skipped", "role_switch_state": "skipped"}
    conn = sqlite3.connect(db_path, timeout=15)
    conn.execute("PRAGMA busy_timeout=8000")
    try:
        ts = now_ms()
        if "bot_id" in db_columns(conn, "personas"):
            conn.execute(
                "INSERT OR REPLACE INTO personas"
                " (bot_id, role_id, name, persona, updated_at, nickname, group_card, notify,"
                "  shift_start, shift_end, shift_label)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [a_id, "xiaozao", "值班小舟", PERSONA_A, ts, "值班小舟", "", 1, "00:00", "06:00", "夜班"],
            )
            report["personas"] = "ok"
        if "bot_id" in db_columns(conn, "person_facts"):
            conn.execute(
                "INSERT OR REPLACE INTO person_facts"
                " (bot_id, role_id, person_id, fact, fact_key, tags_json, confidence,"
                "  created_at, updated_at, hit_count)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [a_id, "xiaozao", "qa_fixture_person", "QA 固定事实：A 只服务测试群。",
                 "qa_fixture_fact", "[]", 0.9, ts, ts, 0],
            )
            report["person_facts"] = "ok"
        if "bot_id" in db_columns(conn, "role_switch_state"):
            conn.execute(
                "INSERT OR REPLACE INTO role_switch_state (bot_id, last_role_id, last_switch_ts)"
                " VALUES (?, ?, ?)",
                [a_id, "xiaozao", ts],
            )
            report["role_switch_state"] = "ok"
        conn.commit()
    finally:
        conn.close()
    return report


def set_bot_status(db_path: Path, bot_id: str, status: str) -> None:
    """1.2.x 的 POST /api/bots 一律写 status=online；B 是未接入，隔离库里改为 offline。

    v1.3.0 的矩阵 online 应由网关状态派生，这个 shim 只影响 fixture 的 status 列。
    """
    conn = sqlite3.connect(db_path, timeout=15)
    conn.execute("PRAGMA busy_timeout=8000")
    try:
        conn.execute("UPDATE bots SET status = ?, updated_at = ? WHERE id = ?", [status, now_ms(), bot_id])
        conn.commit()
    finally:
        conn.close()


def gateway_state(client: httpx.Client, base: str, bot_id: str) -> dict:
    response = client.get(f"{base}/api/bots/{bot_id}/gateway", timeout=10.0)
    if response.status_code == 200:
        return {"available": True, "status": 200, "body": response.json()}
    return {"available": False, "status": response.status_code, "body": response.text[:200]}


def fake_sent_to_group(onebot: str, group_id: int) -> int | None:
    try:
        items = httpx.get(f"{onebot}/_sent", timeout=8.0).json().get("items") or []
    except Exception:
        return None
    count = 0
    for item in items:
        payload = item.get("payload") or {}
        if item.get("action") == "/send_group_msg" and str(payload.get("group_id")) == str(group_id):
            count += 1
    return count


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def start_stack(
    port: int,
    onebot_port: int,
    data_dir: Path,
    a_self_id: str = A_SELF_ID,
) -> tuple[subprocess.Popen, subprocess.Popen, dict]:
    token = secrets.token_hex(16)
    data_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "CCP_DATA_DIR": str(data_dir),
            "CCP_DB": str(data_dir / "ccp.db"),
            "CCP_MOCK": "0",
            "CCP_PROVIDER": "external",
            "CCP_HOST": "127.0.0.1",
            "CCP_PORT": str(port),
            "CCP_ONEBOT_URL": f"http://127.0.0.1:{onebot_port}",
            "CCP_ONEBOT_TOKEN": token,
            "CCP_MCP_TOKEN": token,
            "CCP_AI_ENABLED": "0",
            "CCP_DRIVER_AUTO_START": "0",
            "PYTHONPATH": str(REPO_ROOT / "src"),
        }
    )
    base = f"http://127.0.0.1:{port}"
    onebot = f"http://127.0.0.1:{onebot_port}"
    fake_log = (data_dir / "fake-onebot.log").open("w", encoding="utf-8")
    ccp_log = (data_dir / "ccp.log").open("w", encoding="utf-8")
    fake_proc = subprocess.Popen(
        [
            PYTHON,
            str(REPO_ROOT / "scripts" / "fake_onebot.py"),
            "serve",
            "--port",
            str(onebot_port),
            "--token",
            token,
            "--ccp",
            f"{base}/api/onebot/event",
            "--ccp-token",
            token,
            "--self-id",
            a_self_id,
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=fake_log,
        stderr=subprocess.STDOUT,
    )
    ccp_proc = subprocess.Popen(
        [
            PYTHON,
            "-m",
            "ccp",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--db",
            str(data_dir / "ccp.db"),
            "--no-mock",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=ccp_log,
        stderr=subprocess.STDOUT,
    )
    fake_log.close()
    ccp_log.close()
    if not wait_http(f"{base}/openapi.json", 45.0):
        raise RuntimeError(f"isolated ccp did not become ready: {base} (logs in {data_dir})")
    if not wait_http(f"{onebot}/_health", 15.0):
        raise RuntimeError(f"fake OneBot did not become ready: {onebot}")
    return fake_proc, ccp_proc, {"base": base, "onebot": onebot, "token": token, "data_dir": data_dir}


def stop_stack(procs: list[subprocess.Popen]) -> None:
    for proc in procs:
        if proc is not None and proc.poll() is None:
            proc.terminate()
    for proc in procs:
        if proc is None:
            continue
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="v1.3.0 两 bot fixture（隔离实例）")
    parser.add_argument("--base", default="", help="已运行实例；缺省自起隔离栈")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--onebot-port", type=int, default=13005)
    parser.add_argument("--data-dir", default="", help="隔离数据目录（缺省 .pytest_tmp/seed-two-bots-<ts>）")
    parser.add_argument("--json", default=str(REPO_ROOT / "docs" / "design" / "v1.3.0" / "fixture-two-bots.json"))
    parser.add_argument("--keep", action="store_true", help="跑完保留隔离实例（默认停止）")
    parser.add_argument("--require-v130", action="store_true", help="v1.3.0 端点/schema 缺失也判失败")
    parser.add_argument("--a-self-id", default=A_SELF_ID,
                        help=f"隔离库 A 的 self_id（默认 {A_SELF_ID}；D13 隔离库用 20001）")
    parser.add_argument("--b-self-id", default=B_SELF_ID,
                        help=f"隔离库 B 的 self_id（默认 {B_SELF_ID}；D13 隔离库用 20002）")
    args = parser.parse_args()

    a_self_id = str(args.a_self_id).strip()
    b_self_id = str(args.b_self_id).strip()
    if not a_self_id.isdigit() or not b_self_id.isdigit():
        print("refuse: --a-self-id/--b-self-id must be digits", file=sys.stderr)
        return 2
    if a_self_id == b_self_id:
        print("refuse: --a-self-id and --b-self-id must differ", file=sys.stderr)
        return 2
    if a_self_id == "2147314156" and args.port not in FORBIDDEN_PORTS:
        print("INFO A self_id 复用生产号 2147314156；D13 隔离库应改用 20001", flush=True)

    checker = Checker()
    fixture_path = Path(args.json).resolve()
    pending: list[str] = []
    warnings: list[str] = []
    procs: list[subprocess.Popen] = []
    stack: dict = {}
    db_path: Path | None = None
    real_before = real_group_count()
    out: dict = {"schema": "fixture-two-bots/v1", "generated_at": iso_now(), "pending_v130": pending}

    try:
        if args.base:
            base = args.base.rstrip("/")
            stack = {"base": base, "onebot": ""}
            if not wait_http(f"{base}/openapi.json", 20.0):
                print(f"FAIL base not reachable: {base}", file=sys.stderr)
                return 2
        else:
            for port in (args.port, args.onebot_port):
                if port in FORBIDDEN_PORTS:
                    print(f"refuse: port {port} is reserved for production/staging; use 8791/13005", file=sys.stderr)
                    return 2
                if port_open(port):
                    print(f"refuse: port {port} already in use", file=sys.stderr)
                    return 2
            if args.port == args.onebot_port:
                print("refuse: --port and --onebot-port must differ", file=sys.stderr)
                return 2
            data_dir = Path(args.data_dir).resolve() if args.data_dir else (
                REPO_ROOT / ".pytest_tmp" / f"seed-two-bots-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            )
            if data_dir.exists() and any(data_dir.iterdir()):
                print(f"refuse: data dir not empty: {data_dir}", file=sys.stderr)
                return 2
            procs_fake, procs_ccp, stack = start_stack(args.port, args.onebot_port, data_dir, a_self_id)
            procs = [procs_fake, procs_ccp]
            print(f"INFO isolated stack base={stack['base']} onebot={stack['onebot']} data_dir={data_dir}", flush=True)

        base = stack["base"]
        onebot_url = stack.get("onebot") or ""
        with httpx.Client() as client:
            try:
                info = client.get(f"{base}/api/system/info", timeout=10.0).json()
            except Exception as exc:
                print(f"FAIL cannot read /api/system/info: {exc}", file=sys.stderr)
                return 2
            db_path = Path(str(info.get("db_path") or ""))
            out["base"] = base
            out["onebot"] = onebot_url
            out["db"] = str(db_path)
            out["staging_head"] = subprocess.run(
                ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=15,
            ).stdout.strip()
            out["instance_version"] = info.get("version")
            print(f"INFO base={base} version={info.get('version')} db={db_path}", flush=True)

            if not db_path.exists():
                print(f"FAIL db not found: {db_path}", file=sys.stderr)
                return 2
            # 隔离护栏：拒绝在 staging 日常库 / 生产库上造 fixture。
            resolved = db_path.resolve()
            if resolved == PROD_DB.resolve():
                print("refuse: target db is the production db", file=sys.stderr)
                return 2
            if resolved == (REPO_ROOT / "data" / "ccp.db").resolve() and not args.base:
                print("refuse: seeded boot must use its own data dir, not staging/data/ccp.db", file=sys.stderr)
                return 2

            removed = cleanup_fixture(client, base)
            if removed:
                print(f"INFO removed previous fixture bots: {removed}", flush=True)

            # 先等 OneBot 同步把 self_id=2147314156 的 A 建出来并收编；
            # 同步没起来时退回显式创建，之后同步也会按 self_id 命中同一条。
            existing_a = wait_for(lambda: find_by_self_id(client, base, a_self_id), 12.0)
            if existing_a:
                a_id = existing_a["id"]
                cfg = dict(existing_a.get("config") or {})
                cfg.update(
                    {
                        "self_id": a_self_id,
                        "groups": [GROUP_ID],
                        "fixture": TAG,
                        "driver_auto": False,
                        "auto": False,
                    }
                )
                patch_config(client, base, a_id, cfg, name="值班小舟",
                             title="QA fixture A（已接入）", tags=[TAG, "A"])
                out["a_source"] = "onebot_sync_adopted"
            else:
                created = create_bot(
                    client, base,
                    name="值班小舟", title="QA fixture A（已接入）",
                    work_state="working", transport="onebot", endpoint="onebot",
                    config={"groups": [GROUP_ID], "fixture": TAG, "driver_auto": False},
                    tags=[TAG, "A"],
                )
                a_id = created["id"]
                cfg = dict(created.get("config") or {})
                cfg.update({"self_id": a_self_id, "groups": [GROUP_ID], "fixture": TAG,
                            "driver_auto": False, "auto": False})
                patch_config(client, base, a_id, cfg)
                out["a_source"] = "created"

            created_b = create_bot(
                client, base,
                name="未接入-B", title="QA fixture B（未接入）",
                work_state="stopped", transport="mock", endpoint=None,
                config={"groups": [], "fixture": TAG, "driver_auto": False},
                tags=[TAG, "B"],
            )
            b_id = created_b["id"]
            cfg_b = dict(created_b.get("config") or {})
            cfg_b.update({"self_id": b_self_id, "groups": [], "fixture": TAG,
                          "driver_auto": False, "auto": False})
            patch_config(client, base, b_id, cfg_b)

            # A 的 1 条人设走 bot 作用域 API（v1.2.x 已有）。
            persona_resp = client.post(
                f"{base}/api/bots/{a_id}/persona",
                json={"text": PERSONA_A},
                timeout=15.0,
            )
            persona_resp.raise_for_status()

            # 值班人：AC-09 S10 要求 duty>=1；A 挂 xiaozao，B 留空。
            duty_resp = client.post(
                f"{base}/api/fleet/bots/{a_id}/duty",
                json={"duty": "xiaozao"},
                timeout=15.0,
            )
            duty_resp.raise_for_status()

            # 清理同步竞态产生的重复 A（只限本 fixture 的 self_id）。
            for item in fetch_bots(client, base):
                if item["id"] in {a_id, b_id}:
                    continue
                try:
                    detail = fetch_bot(client, base, item["id"])
                except Exception:
                    continue
                cfg = detail.get("config") or {}
                if str(cfg.get("self_id") or "") == a_self_id:
                    delete_bot(client, base, item["id"])
                    warnings.append(f"deleted duplicate self_id={a_self_id} bot {item['id']}")
                elif TAG in (item.get("tags") or []):
                    delete_bot(client, base, item["id"])
                    warnings.append(f"deleted extra fixture bot {item['id']}")

            # B 是未接入：1.2.x 创建强制 online，隔离库里改成 offline（v1.3.0 由网关派生）。
            set_bot_status(db_path, b_id, "offline")

            v130_rows = seed_v130_rows(db_path, a_id)
            out["v130_rows"] = v130_rows
            for table, state in v130_rows.items():
                if state != "ok":
                    pending.append(f"{table}: 缺 bot_id 列（v1.2.x HEAD），v1.3.0 迁移后重跑本脚本")

            bots = fetch_bots(client, base)
            checker.check("fleet bots == 2", len(bots) == 2, f"count={len(bots)} ids={[b['id'] for b in bots]}")

            a = fetch_bot(client, base, a_id)
            b = fetch_bot(client, base, b_id)
            a_cfg = a.get("config") or {}
            b_cfg = b.get("config") or {}
            a_persona = client.get(f"{base}/api/bots/{a_id}/persona", timeout=10.0).json()
            b_persona = client.get(f"{base}/api/bots/{b_id}/persona", timeout=10.0).json()

            checker.check("A self_id", str(a_cfg.get("self_id") or "") == a_self_id,
                          f"self_id={a_cfg.get('self_id')}")
            # v1.6 起群白名单以 group_channels 为唯一运行源：bot.config.groups 会被
            # migrate_legacy 迁入 group_channels 并从 config 删除，因此改读 /api/groups。
            a_groups = client.get(f"{base}/api/groups", params={"bot_id": a_id}, timeout=10.0).json()
            b_groups = client.get(f"{base}/api/groups", params={"bot_id": b_id}, timeout=10.0).json()
            a_group_ids = [str(g.get("group_id")) for g in (a_groups.get("items") or [])]
            b_group_ids = [str(g.get("group_id")) for g in (b_groups.get("items") or [])]
            checker.check("A groups", a_group_ids == [str(GROUP_ID)], f"groups={a_group_ids}")
            checker.check("A work_state", a.get("work_state") == "working",
                          f"work_state={a.get('work_state')}")
            checker.check("A duty", str(a.get("duty") or "") == "xiaozao",
                          f"duty={a.get('duty')}")
            checker.check("A persona readback", PERSONA_MARK in str(a_persona.get("text") or ""),
                          f"chars={len(str(a_persona.get('text') or ''))} rev={a_persona.get('revision')}")
            checker.check("B self_id", str(b_cfg.get("self_id") or "") == b_self_id,
                          f"self_id={b_cfg.get('self_id')}")
            checker.check("B groups empty", b_group_ids == [], f"groups={b_group_ids}")
            checker.check("B work_state", b.get("work_state") == "stopped",
                          f"work_state={b.get('work_state')}")
            checker.check("B status offline (shim)", b.get("status") == "offline",
                          f"status={b.get('status')}")
            checker.check("B no persona", not str(b_persona.get("text") or "").strip(),
                          f"chars={len(str(b_persona.get('text') or ''))}")

            gw_b = gateway_state(client, base, b_id)
            gw_a = gateway_state(client, base, a_id)
            if gw_b.get("available"):
                state_b = (gw_b.get("body") or {}).get("state")
                checker.check("B gateway unbound", state_b == "unbound", f"state={state_b}")
            else:
                pending.append(
                    f"/api/bots/{{bot_id}}/gateway 不存在（HTTP {gw_b.get('status')}），B=unbound 无法在 v1.2.x 断言"
                )
                print(
                    f"PENDING  B gateway unbound  [HTTP {gw_b.get('status')}; v1.3.0 W2-03 未实现]",
                    flush=True,
                )

            if args.require_v130:
                checker.check("v1.3.0 rows seeded", all(v == "ok" for v in v130_rows.values()),
                              f"rows={v130_rows}")
                if not gw_b.get("available"):
                    checker.check("v1.3.0 gateway endpoint required", False, "missing")

            real_after = real_group_count()
            delta = None if real_before is None or real_after is None else real_after - real_before
            checker.check("real group 984074316 delta == 0", delta == 0,
                          f"before={real_before} after={real_after} delta={delta}")
            sent = fake_sent_to_group(onebot_url, GROUP_ID) if onebot_url else None
            if onebot_url:
                checker.check("fake OneBot sent 0 to real group", sent == 0, f"sent={sent}")
            else:
                pending.append("--base 模式未提供 fake OneBot 地址，无法断言 fake 出站 0 条")

            out.update(
                {
                    "bot_a": {
                        "id": a_id,
                        "name": a.get("name"),
                        "self_id": str(a_cfg.get("self_id") or ""),
                        "groups": a_cfg.get("groups") or [],
                        "work_state": a.get("work_state"),
                        "duty": a.get("duty"),
                        "status": a.get("status"),
                        "transport": a.get("transport"),
                        "persona": str(a_persona.get("text") or ""),
                        "config": a_cfg,
                        "tags": a.get("tags") or [],
                    },
                    "bot_b": {
                        "id": b_id,
                        "name": b.get("name"),
                        "self_id": str(b_cfg.get("self_id") or ""),
                        "groups": b_cfg.get("groups") or [],
                        "work_state": b.get("work_state"),
                        "duty": b.get("duty"),
                        "status": b.get("status"),
                        "transport": b.get("transport"),
                        "persona": str(b_persona.get("text") or ""),
                        "config": b_cfg,
                        "tags": b.get("tags") or [],
                    },
                    "assertions": {
                        "fleet_bots_count": len(bots),
                        "fleet_bot_ids": [item["id"] for item in bots],
                        "real_group_messages_before": real_before,
                        "real_group_messages_after": real_after,
                        "real_group_delta": delta,
                        "fake_sent_to_real_group": sent,
                        "b_gateway": gw_b,
                        "a_gateway": gw_a,
                        "status_shim": "bots.status=offline for B on v1.2.x",
                    },
                    "warnings": warnings,
                }
            )
            out["pending_v130"] = pending
            if args.keep and not args.base:
                keep_pids = listener_pids([args.port, args.onebot_port]) or [p.pid for p in procs]
                out["runtime"] = {
                    "pids": keep_pids,
                    "data_dir": str(stack.get("data_dir") or ""),
                    "base": base,
                    "onebot": onebot_url,
                }
                warnings.append("--keep 留下实例；停止用 runtime.pids 或按 8791/13005 监听 pid")
            write_json(fixture_path, out)
            checker_summary = f"checks_passed={checker.passed} checks_failed={checker.failed}"

            print("\nFIXTURE " + json.dumps(
                {
                    "json": str(fixture_path),
                    "bot_a": a_id,
                    "bot_b": b_id,
                    "fleet": len(bots),
                    "delta": delta,
                    "pending": len(pending),
                },
                ensure_ascii=False,
            ), flush=True)
            print(f"SUMMARY {checker_summary}", flush=True)

            if args.keep and not args.base:
                keep_pids = listener_pids([args.port, args.onebot_port]) or [p.pid for p in procs]
                print(f"INFO kept base={base} pids={keep_pids}", flush=True)
                print(
                    "INFO stop with: Stop-Process -Id "
                    + ",".join(str(p) for p in keep_pids)
                    + " -Force",
                    flush=True,
                )
            return 0 if checker.failed == 0 else 1
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 2
    finally:
        if not args.keep and procs:
            stop_stack(procs)
        elif procs:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
