#!/usr/bin/env python
"""QQ(OneBot) 链路端到端冒烟测试。

前提：
  1. 总控台已启动，且 CCP_ONEBOT_URL 指向假网关或 NapCat，CCP_ONEBOT_TOKEN 一致；
  2. scripts/fake_onebot.py 已在本机 3000 端口运行。

用法：
  python scripts/verify_qq.py
  python scripts/verify_qq.py --base http://127.0.0.1:8787 --gateway http://127.0.0.1:3000
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

PASS, FAIL = "PASS", "FAIL"
results: list[tuple[str, str, str]] = []


def _http(method: str, url: str, body: dict | None = None, headers: dict | None = None, timeout: float = 10.0) -> tuple[int, dict]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    hdrs = {"content-type": "application/json"}
    hdrs.update(headers or {})
    request = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return response.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}


def _text_of(message) -> str:
    if isinstance(message, str):
        return message
    if isinstance(message, list):
        return "".join(
            str((segment.get("data") or {}).get("text") or "")
            for segment in message
            if isinstance(segment, dict) and segment.get("type") == "text"
        )
    return ""


def _readback_matches(gateway: str, item: dict) -> bool:
    """用 get_msg 读回消息正文，必须与 /_sent 记录的原文逐字相等。"""
    message_id = item.get("message_id")
    if message_id is None:
        return False
    code, data = _http("POST", gateway + "/get_msg", {"message_id": message_id})
    if code != 200 or data.get("retcode") != 0:
        return False
    expected = _text_of((item.get("payload") or {}).get("message"))
    actual = _text_of((data.get("data") or {}).get("message"))
    return bool(expected) and actual == expected


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((PASS if ok else FAIL, name, detail))
    print(f"[{PASS if ok else FAIL}] {name}" + (f"  — {detail}" if detail else ""), flush=True)


def wait_for(fn, timeout: float = 12.0, interval: float = 0.4):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    return last


def main() -> int:
    parser = argparse.ArgumentParser(description="QQ/OneBot 链路冒烟")
    parser.add_argument("--base", default="http://127.0.0.1:8787")
    parser.add_argument("--gateway", default="http://127.0.0.1:3000")
    parser.add_argument("--bot-name", default="QQ小水")
    parser.add_argument("--group", type=int, default=111)
    args = parser.parse_args()
    base, gw = args.base.rstrip("/"), args.gateway.rstrip("/")

    # 1. 总控台活着
    code, info = _http("GET", base + "/api/system/info")
    check("总控台可访问", code == 200 and info.get("name") == "chatbot-cp", f"{info.get('version')} mock={info.get('mock')}")

    # 2. OneBot 已配置
    code, health = _http("GET", base + "/api/onebot/health")
    check("OneBot 已配置", code == 200 and health.get("configured") is True, json.dumps(health, ensure_ascii=False))

    # 3. 找到接入的 QQ 员工
    code, fleet = _http("GET", base + "/api/fleet/bots")
    bots = [b for b in (fleet.get("items") or []) if b.get("transport") == "onebot"]
    bot = next((b for b in bots if b.get("name") == args.bot_name), bots[0] if bots else None)
    check("存在 onebot 员工", bot is not None, (bot or {}).get("name") or "无")

    # 4. 入站：模拟群里 @ 机器人
    code, injected = _http("POST", gw + "/_inject_group_message", {"group_id": args.group, "text": "这单能改地址吗"})
    message_id = (injected.get("injected") or {}).get("message_id")
    check("入站事件被总控台接收", code == 200 and injected.get("event") == "message.received", json.dumps(injected, ensure_ascii=False)[:160])

    def _received():
        c, ev = _http("GET", base + "/api/observe/events?kind=message.received&limit=200")
        for item in ev.get("items") or []:
            payload = item.get("payload") or {}
            if str(payload.get("platform_msg_id")) == str(message_id) and payload.get("chat", {}).get("type") == "group":
                return item
        return None

    event = wait_for(_received)
    check("事件出现在动态流", bool(event), f"session={event.get('session_id') if event else '未出现'} text={(event or {}).get('payload', {}).get('text', '')}")

    # 5. 撤回留档
    code, recall = _http("POST", gw + "/_inject_recall", {"group_id": args.group, "message_id": message_id})
    check("撤回事件上报成功", code == 200, json.dumps(recall, ensure_ascii=False)[:120])

    def _archived():
        c, arc = _http("GET", base + "/api/antirevoke?limit=50")
        for item in arc.get("items") or []:
            if str(item.get("platform_msg_id")) == str(message_id):
                return item
        return None

    archived = wait_for(_archived)
    check("撤回进入防撤回档案", bool(archived), (archived or {}).get("content") or (archived or {}).get("text") or "未归档")

    # 6. 出站：派活给 QQ 员工
    before = len((_http("GET", gw + "/_sent")[1].get("items") or []))
    code, command = _http("POST", base + "/api/commands", {"text": f"@{args.bot_name} 推广今日新闻", "bot_ids": [bot["id"]]})
    command_id = command.get("id")
    check("派活指令已创建", code in {200, 201} and bool(command_id), f"id={command_id} intent={command.get('action')}")

    def _done():
        c, cmd = _http("GET", f"{base}/api/commands/{command_id}")
        return cmd if cmd.get("state") in {"done", "failed", "partial", "skipped"} else None

    final = wait_for(_done, timeout=20)
    targets = (final or {}).get("targets") or []
    check("指令执行完成", (final or {}).get("state") == "done", f"state={(final or {}).get('state')} targets={[(t.get('state'), t.get('reason')) for t in targets]}")

    def _sent_grew():
        items = _http("GET", gw + "/_sent")[1].get("items") or []
        return items if len(items) > before else None

    sent = wait_for(_sent_grew, timeout=10, interval=0.3) or []
    groups = [int(i["payload"].get("group_id") or 0) for i in sent if i["action"] == "/send_group_msg"]
    check("群消息真实下发到网关", len(groups) >= 1, f"send_group_msg x{len(groups)} -> {groups}")
    group_items = [i for i in sent if i.get("action") == "/send_group_msg"]
    check(
        "群消息读回与发送原文一致",
        bool(group_items) and all(_readback_matches(gw, item) for item in group_items),
        f"get_msg readback n={len(group_items)}",
    )

    # 7. 兜底消息
    before2 = len(_http("GET", gw + "/_sent")[1].get("items") or [])
    code, plain = _http("POST", base + "/api/commands", {"text": "链路已通，大家好", "bot_ids": [bot["id"]]})
    plain_id = plain.get("id")
    final2 = wait_for(lambda: (_http("GET", f"{base}/api/commands/{plain_id}")[1].get("state") in {"done", "failed", "partial", "skipped"}) and _http("GET", f"{base}/api/commands/{plain_id}")[1], timeout=20)
    check("兜底文本下发", (final2 or {}).get("state") == "done", f"state={(final2 or {}).get('state')}")
    sent2 = _http("GET", gw + "/_sent")[1].get("items") or []
    plain_items = [
        item for item in sent2[before2:] if item.get("action") == "/send_group_msg"
    ]
    check(
        "兜底消息读回与发送原文一致",
        bool(plain_items) and all(_readback_matches(gw, item) for item in plain_items),
        f"get_msg readback n={len(plain_items)}",
    )

    failed = [r for r in results if r[0] == FAIL]
    print("\n==== 结果 ====")
    print(f"通过 {len(results) - len(failed)}/{len(results)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
