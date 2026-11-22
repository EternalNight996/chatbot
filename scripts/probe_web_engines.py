"""逐引擎联网检索探针（staging 验收用，不写库、不发消息）。

用法：
    .venv\\Scripts\\python.exe scripts\\probe_web_engines.py --query "DeepSeek V4"
    .venv\\Scripts\\python.exe scripts\\probe_web_engines.py --query "DeepSeek V4" --only sogou,so360,toutiao

输出 JSON：每个引擎的 ok / count / first_url / elapsed_ms / error，
以及整条回落链 research() 的 engine / elapsed_ms。只读外网，不碰 QQ。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from urllib.parse import quote_plus

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ccp.services import websurf  # noqa: E402


async def probe_engine(
    client: httpx.AsyncClient,
    name: str,
    template: str,
    parser,
    query: str,
    timeout: float,
) -> dict:
    started = time.monotonic()
    url = template.replace("{q}", quote_plus(query))
    try:
        raw, _final = await asyncio.wait_for(
            websurf._fetch_bytes(
                client, url, resolver=None, deadline=time.monotonic() + timeout
            ),
            timeout=timeout,
        )
        items = parser(websurf._decode_html(raw))
        items = [item for item in items if websurf._relevant(item, query)]
        items = websurf._dedupe(items)
        elapsed = int((time.monotonic() - started) * 1000)
        return {
            "engine": name,
            "ok": bool(items),
            "count": len(items),
            "first_url": items[0]["url"] if items else "",
            "titles": [item["title"] for item in items[:3]],
            "elapsed_ms": elapsed,
            "error": "" if items else "empty",
        }
    except Exception as exc:  # noqa: BLE001 - 单引擎失败只记录
        return {
            "engine": name,
            "ok": False,
            "count": 0,
            "first_url": "",
            "titles": [],
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "error": type(exc).__name__,
        }


def read_instance(url: str) -> dict:
    """把探针绑定到正在运行的 staging 8788，证明同版本同库。"""
    try:
        response = httpx.get(
            url.rstrip("/") + "/api/system/info", timeout=3.0, trust_env=False
        )
        data = response.json()
        return {
            "url": url,
            "ok": response.status_code == 200,
            "version": data.get("version"),
            "db_path": data.get("db_path"),
            "mock": data.get("mock"),
        }
    except Exception as exc:  # noqa: BLE001 - 探针信息失败不影响引擎测试
        return {"url": url, "ok": False, "error": type(exc).__name__}


async def run(args: argparse.Namespace) -> dict:
    client = httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        headers={
            "User-Agent": websurf._UA,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    try:
        specs = websurf._engine_specs()
        if args.only:
            wanted = {part.strip() for part in args.only.split(",") if part.strip()}
            specs = tuple(spec for spec in specs if spec[0] in wanted)
        rows = []
        for name, template, parser in specs:
            rows.append(
                await probe_engine(
                    client, name, template, parser, args.query, args.engine_timeout
                )
            )
        whole = await websurf.research(
            args.query, client=client, budget_seconds=args.budget
        )
        return {
            "query": args.query,
            "instance": read_instance(args.instance_url),
            "engine_timeout_s": args.engine_timeout,
            "budget_s": args.budget,
            "engines": rows,
            "chain": {
                "ok": whole["ok"],
                "engine": whole["engine"],
                "sources": len(whole["sources"]),
                "first_url": whole["sources"][0]["url"] if whole["sources"] else "",
                "elapsed_ms": whole["elapsed_ms"],
                "error": whole["error"],
            },
        }
    finally:
        await client.aclose()


def main() -> int:
    parser = argparse.ArgumentParser(description="staging 搜索引擎逐项探针")
    parser.add_argument("--query", required=True)
    parser.add_argument("--only", default="", help="逗号分隔的引擎名，默认全部")
    parser.add_argument("--budget", type=float, default=12.0)
    parser.add_argument("--engine-timeout", type=float, default=3.0)
    parser.add_argument("--instance-url", default="http://127.0.0.1:8788")
    args = parser.parse_args()
    result = asyncio.run(run(args))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["chain"]["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
