#!/usr/bin/env python
"""起一个真实的 18789 侧车进程，跑 HTTP 冒烟，再收掉。

    python scripts/cost_control_smoke_http.py

用于证据：证明策略层不只是进程内单测，staging 代码能作为服务跑起来。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from cost_control_smoke import run_http  # noqa: E402


def main() -> int:
    port = int(os.environ.get("CCP_COST_PORT", "18789") or 18789)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    env["CCP_COST_PORT"] = str(port)
    ledger_dir = ROOT / ".cost-smoke-data"
    shutil.rmtree(ledger_dir, ignore_errors=True)
    ledger_dir.mkdir(parents=True, exist_ok=True)
    env["CCP_COST_LEDGER_DIR"] = str(ledger_dir)
    log_path = ROOT / "sidecar-smoke.log"
    err_path = ROOT / "sidecar-smoke.err.log"
    with log_path.open("w", encoding="utf-8") as out, err_path.open("w", encoding="utf-8") as err:
        proc = subprocess.Popen(
            [sys.executable, "-m", "ccp.api.cost_app"],
            cwd=str(ROOT),
            env=env,
            stdout=out,
            stderr=err,
        )
        try:
            import httpx

            deadline = time.monotonic() + 20
            health = None
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"sidecar exited early: {err_path.read_text(encoding='utf-8', errors='replace')}")
                try:
                    response = httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.0)
                    if response.status_code == 200:
                        health = response.json()
                        break
                except httpx.HTTPError:
                    time.sleep(0.3)
            if health is None:
                raise RuntimeError(f"sidecar did not become ready: {err_path.read_text(encoding='utf-8', errors='replace')}")
            results = run_http(f"http://127.0.0.1:{port}")
            print(json.dumps({"ok": True, "health": health, "cases": results}, ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            shutil.rmtree(ledger_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
