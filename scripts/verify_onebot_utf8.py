#!/usr/bin/env python
"""OneBot 中文写入 → 读回原文校验。

直接对 OneBot 网关（staging 默认 13002）走生产同款 httpx JSON 路径，
写昵称 / 群名片 / 群消息，再分别用 get_login_info、get_group_member_info、
get_msg 读回并逐字比较。任何一项不相等即失败。

    python scripts/verify_onebot_utf8.py --gateway http://127.0.0.1:13002 \
        --group 984074316
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import httpx

NICKNAME = "阿拓中文校验·梦神破甲"
CARD = "客服中文名片·三宿主"
MESSAGE = "中文群消息读回：梦神破甲 v1.2.0"


def text_of(message) -> str:
    if isinstance(message, str):
        return message
    if isinstance(message, list):
        return "".join(
            str((segment.get("data") or {}).get("text") or "")
            for segment in message
            if isinstance(segment, dict) and segment.get("type") == "text"
        )
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gateway", default="http://127.0.0.1:13002")
    parser.add_argument("--group", type=int, default=984074316)
    parser.add_argument("--token", default=os.environ.get("CCP_ONEBOT_TOKEN", ""))
    args = parser.parse_args()

    headers = {"x-onebot-token": args.token} if args.token else {}
    client = httpx.Client(timeout=10.0, trust_env=False, headers=headers)

    def action(path: str, body: dict) -> dict:
        response = client.post(args.gateway + path, json=body)
        response.raise_for_status()
        data = response.json()
        if data.get("retcode") != 0:
            raise RuntimeError(f"{path}: retcode={data.get('retcode')} {data.get('wording')}")
        return data

    try:
        login = action("/get_login_info", {})
        self_id = int((login.get("data") or {}).get("user_id"))
        before = action(
            "/get_group_member_info", {"group_id": args.group, "user_id": self_id}
        ).get("data") or {}
        old_nickname = str((login.get("data") or {}).get("nickname") or "")
        old_card = str(before.get("card") or "")

        action("/set_qq_profile", {"nickname": NICKNAME})
        action(
            "/set_group_card",
            {"group_id": args.group, "user_id": self_id, "card": CARD},
        )
        login_after = action("/get_login_info", {}).get("data") or {}
        member_after = action(
            "/get_group_member_info", {"group_id": args.group, "user_id": self_id}
        ).get("data") or {}

        sent = action(
            "/send_group_msg",
            {
                "group_id": args.group,
                "message": [{"type": "text", "data": {"text": MESSAGE}}],
            },
        )
        message_id = int((sent.get("data") or {}).get("message_id"))
        read_message = action("/get_msg", {"message_id": message_id}).get("data") or {}

        nickname_back = str(login_after.get("nickname") or "")
        card_back = str(member_after.get("card") or "")
        message_back = text_of(read_message.get("message"))
        evidence = {
            "self_id": self_id,
            "group_id": args.group,
            "nickname": {
                "written": NICKNAME,
                "readback": nickname_back,
                "equal": nickname_back == NICKNAME,
            },
            "card": {
                "written": CARD,
                "readback": card_back,
                "equal": card_back == CARD,
            },
            "message": {
                "message_id": message_id,
                "written": MESSAGE,
                "readback": message_back,
                "equal": message_back == MESSAGE,
            },
        }
        print("UTF8_READBACK " + json.dumps(evidence, ensure_ascii=False), flush=True)
        failed = [key for key in ("nickname", "card", "message") if not evidence[key]["equal"]]
        if failed:
            for key in failed:
                print(f"FAIL {key} readback mismatch", flush=True)
            return 1
        print("PASS utf8 write-readback", flush=True)
        return 0
    finally:
        # 测试值不留在假网关上；恢复失败不影响证据输出。
        try:
            if "old_nickname" in locals():
                action("/set_qq_profile", {"nickname": old_nickname})
            if "old_card" in locals():
                action(
                    "/set_group_card",
                    {"group_id": args.group, "user_id": self_id, "card": old_card},
                )
        except Exception:
            pass
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
