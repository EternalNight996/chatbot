#!/usr/bin/env python
"""把一台 OneBot(NapCat/Lagrange) 上的 QQ 号接入总控台。

用法：
  python scripts/connect_qq.py --name QQ小水 --self-id 10001 --groups 111,222

需要总控台已启动（默认 http://127.0.0.1:8787），且启动时设置了：
  CCP_ONEBOT_URL=http://127.0.0.1:3000
  CCP_ONEBOT_TOKEN=<与 NapCat 的 token 一致>
"""
from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request


def post(base: str, path: str, body: dict) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        base + path, data=data, method="POST", headers={"content-type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="连接一台 OneBot QQ 到总控台")
    parser.add_argument("--base", default="http://127.0.0.1:8787", help="总控台地址")
    parser.add_argument("--name", default="QQ小水", help="员工名字")
    parser.add_argument("--self-id", required=True, help="QQ 号（OneBot 的 self_id）")
    parser.add_argument("--groups", default="", help="默认发送群号，逗号分隔")
    parser.add_argument("--users", default="", help="默认私聊 QQ，逗号分隔")
    parser.add_argument("--persona", default="你是QQ群里的客服助手，先给结论再给步骤。")
    args = parser.parse_args()

    groups = [int(v) for v in args.groups.split(",") if v.strip()]
    users = [int(v) for v in args.users.split(",") if v.strip()]

    bot = post(
        args.base,
        "/api/bots",
        {
            "platform": "qq",
            "name": args.name,
            "title": "QQ 平台助手",
            "persona": args.persona,
            "transport": "onebot",
            "endpoint": "onebot",
            "config": {"self_id": str(args.self_id), "groups": groups, "users": users},
        },
    )
    print("已接入：", bot["name"], bot["id"])
    print("OneBot webhook： POST", args.base + "/api/onebot/event")
    print("默认群：", groups or "未配置（派活需带 group_ids）")
    print("下一步：在 NapCat 里把 HTTP POST 指向上面的 webhook，并带上 X-OneBot-Token。")


if __name__ == "__main__":
    main()
