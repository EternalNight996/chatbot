"""半适配器夹具回放：只解析本地 fixtures，不发任何网络请求。

输出 docs/evidence/v1.7.0/channels/fixtures-replay.json。
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests" / "channels"))

from support import FIXTURES  # noqa: E402

from ccp.channels.douyin import DouyinAdapter  # noqa: E402
from ccp.channels.kuaishou import KuaishouAdapter  # noqa: E402
from ccp.channels.xiaohongshu import XiaohongshuAdapter  # noqa: E402

CASES = {
    "douyin": (DouyinAdapter, ["im_message", "comment"]),
    "kuaishou": (KuaishouAdapter, ["message", "comment"]),
    "xiaohongshu": (XiaohongshuAdapter, ["dm", "note_comment"]),
}


def blocked_client(calls: list[httpx.Request]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        calls.append(request)
        raise AssertionError("half adapter must not hit network")

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def replay() -> dict:
    items = []
    for platform, (cls, fixtures) in CASES.items():
        calls: list[httpx.Request] = []
        adapter = cls({"access_token": "placeholder-fixture-token"}, client=blocked_client(calls))
        try:
            for name in fixtures:
                payload = json.loads((FIXTURES / platform / f"{name}.json").read_text(encoding="utf-8"))
                messages = await adapter.on_message(payload)
                duplicate = await adapter.on_message(payload)
                items.append(
                    {
                        "platform": platform,
                        "fixture": name,
                        "parsed": len(messages),
                        "duplicate_parsed": len(duplicate),
                        "session_id": messages[0].session_id if messages else None,
                        "text": messages[0].text if messages else None,
                        "live": False,
                        "network_requests": len(calls),
                    }
                )
        finally:
            await adapter.stop()
    return {
        "live": False,
        "network": "none",
        "items": items,
        "passed": all(
            item["parsed"] == 1 and item["duplicate_parsed"] == 0 and item["network_requests"] == 0
            for item in items
        ),
    }


def main() -> int:
    result = asyncio.run(replay())
    target = ROOT / "docs" / "evidence" / "v1.7.0" / "channels" / "fixtures-replay.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
