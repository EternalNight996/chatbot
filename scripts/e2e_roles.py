#!/usr/bin/env python
"""v1.1.1 三班倒 e2e：staging 8788 + fake OneBot 13002。

验证：
- 手动切班 a→b→c 顺序：set_qq_profile → set_group_card* → 群消息*；
- 只触达 bot.config.groups 白名单群；
- 同角色重复切换零动作；
- notify=false 只改名/名片、不发消息；
- 输出 fake /_calls 与 /_sent 原始记录。
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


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


def _fetch(client: httpx.Client, url: str) -> list[dict]:
    response = client.get(url)
    response.raise_for_status()
    return list(response.json().get("items") or [])


def _since(items: list[dict], order: int) -> list[dict]:
    return [item for item in items if int(item.get("order") or 0) > order]


def _max_order(*groups: list[dict]) -> int:
    return max([int(item.get("order") or 0) for group in groups for item in group] or [0])


def _assert_sequence(calls: list[dict], sent: list[dict], *, role: str, groups: list[str]) -> list[str]:
    failures: list[str] = []
    profiles = [c for c in calls if c.get("action") == "/set_qq_profile"]
    cards = [c for c in calls if c.get("action") == "/set_group_card"]
    messages = [s for s in sent if s.get("action") == "/send_group_msg"]
    if len(profiles) != 1:
        failures.append(f"profile calls={len(profiles)} (want 1)")
    if len(cards) != len(groups):
        failures.append(f"card calls={len(cards)} (want {len(groups)})")
    if len(messages) != len(groups):
        failures.append(f"group messages={len(messages)} (want {len(groups)})")
    if profiles and cards:
        if int(profiles[0]["order"]) >= min(int(c["order"]) for c in cards):
            failures.append("profile is not before group cards")
    if cards and messages:
        if max(int(c["order"]) for c in cards) >= min(int(s["order"]) for s in messages):
            failures.append("group cards are not before messages")
    if profiles:
        nickname = (profiles[0].get("payload") or {}).get("nickname")
        if nickname != role:
            failures.append(f"profile nickname={nickname!r} (want {role!r})")
    for card in cards:
        payload = card.get("payload") or {}
        if str(payload.get("group_id")) not in groups:
            failures.append(f"card non-whitelist group={payload.get('group_id')}")
        if payload.get("card") != role:
            failures.append(f"card text={payload.get('card')!r} (want {role!r})")
    for message in messages:
        payload = message.get("payload") or {}
        if str(payload.get("group_id")) not in groups:
            failures.append(f"message non-whitelist group={payload.get('group_id')}")
        text = _text_of(payload.get("message"))
        if f"换班了，我是{role}" not in text:
            failures.append(f"message text missing role: {text[:80]!r}")
    return failures


def _readback(
    client: httpx.Client,
    fake: str,
    self_id: str,
    groups: list[str],
    role: str,
    sent: list[dict],
) -> tuple[dict, list[str]]:
    """写入后从协议端读回：昵称、每个群的名片、每条消息正文，必须原文相等。"""
    failures: list[str] = []
    evidence: dict = {"profile": {}, "members": [], "messages": []}

    login = client.post(f"{fake}/get_login_info", json={}).json()
    nickname = (login.get("data") or {}).get("nickname")
    evidence["profile"] = {"nickname": nickname, "want": role}
    if nickname != role:
        failures.append(f"readback nickname={nickname!r} (want {role!r})")

    for group in groups:
        response = client.post(
            f"{fake}/get_group_member_info",
            json={"group_id": int(group), "user_id": int(self_id)},
        ).json()
        data = response.get("data") or {}
        evidence["members"].append(
            {
                "group_id": group,
                "nickname": data.get("nickname"),
                "card": data.get("card"),
                "want": role,
            }
        )
        if data.get("nickname") != role:
            failures.append(f"readback group={group} nickname={data.get('nickname')!r}")
        if data.get("card") != role:
            failures.append(f"readback group={group} card={data.get('card')!r}")

    for item in sent:
        message_id = item.get("message_id")
        response = client.post(f"{fake}/get_msg", json={"message_id": message_id}).json()
        expected = _text_of((item.get("payload") or {}).get("message"))
        actual = _text_of((response.get("data") or {}).get("message"))
        evidence["messages"].append(
            {"message_id": message_id, "expected": expected, "readback": actual}
        )
        if actual != expected:
            failures.append(
                f"readback message_id={message_id} text={actual!r} (want {expected!r})"
            )
    return evidence, failures


def _current_role(client: httpx.Client, ccp: str, db_path: str) -> str:
    """优先读 /api/roles/state；没有该路由时只读 role_switch_state。"""
    try:
        response = client.get(f"{ccp}/api/roles/state")
        if response.status_code == 200:
            data = response.json()
            role = str(data.get("role_id") or data.get("last_role_id") or "")
            if role:
                return role
    except Exception:
        pass
    try:
        uri = Path(db_path).resolve().as_uri() + "?mode=ro"
        con = sqlite3.connect(uri, uri=True)
        try:
            row = con.execute(
                "SELECT last_role_id FROM role_switch_state WHERE id = 1"
            ).fetchone()
        finally:
            con.close()
        return str((row or [""])[0] or "")
    except Exception:
        return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fake", default="http://127.0.0.1:13002")
    parser.add_argument("--ccp", default="http://127.0.0.1:8788")
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument(
        "--db",
        default=os.environ.get("CCP_DB") or str(ROOT / "data" / "ccp.db"),
        help="只读当前角色用；默认 staging/data/ccp.db",
    )
    args = parser.parse_args()
    client = httpx.Client(timeout=args.timeout, trust_env=False)
    failures: list[str] = []
    evidence: dict = {"switches": [], "startup": {}, "hints": []}
    try:
        bots = client.get(f"{args.ccp}/api/fleet/bots").json().get("items") or []
        onebot = next((b for b in bots if b.get("transport") == "onebot"), None)
        if onebot is None:
            print("FAIL no onebot bot")
            return 1
        config = onebot.get("config") or {}
        groups = [str(g) for g in (config.get("groups") or [])]
        self_id = str(config.get("self_id") or "")
        print(f"BOT {onebot['id']} groups={groups} self_id={self_id}")
        if not groups:
            print("FAIL no whitelist groups")
            return 1
        if not self_id:
            print("FAIL missing self_id")
            return 1

        baseline_calls = _fetch(client, f"{args.fake}/_calls")
        baseline_sent = _fetch(client, f"{args.fake}/_sent")
        baseline = _max_order(baseline_calls, baseline_sent)
        evidence["startup"] = {
            "calls": [c for c in baseline_calls if int(c.get("order") or 0) <= baseline],
            "sent": [s for s in baseline_sent if int(s.get("order") or 0) <= baseline],
        }

        # 可重复性准备步：若当前已经是第一个用例 xiaomeng，先静默切到
        # xiaoye，让第一次 xiaomeng switch 必然 changed=true。准备步的
        # calls/sent 不计入后面的断言，baseline 在准备完成后重新取。
        current_role = _current_role(client, args.ccp, args.db)
        evidence["current_role_at_start"] = current_role
        if current_role in {"", "xiaomeng"}:
            prep_response = client.post(
                f"{args.ccp}/api/roles/switch",
                json={"role_id": "xiaoye", "notify": False},
            )
            prep_response.raise_for_status()
            prep = prep_response.json()
            time.sleep(0.3)
            prep_calls = _fetch(client, f"{args.fake}/_calls")
            prep_sent = _fetch(client, f"{args.fake}/_sent")
            baseline = _max_order(prep_calls, prep_sent)
            evidence["prep"] = {
                "request": {"role_id": "xiaoye", "notify": False},
                "response": prep,
                "calls": len(prep_calls),
                "sent": len(prep_sent),
                "excluded_from_assertions": True,
            }
            if current_role == "xiaomeng" and not prep.get("changed"):
                failures.append(
                    "prep switch to xiaoye changed=%r" % prep.get("changed")
                )
        print(
            "RUN_META "
            + json.dumps(
                {
                    "current_role_at_start": current_role,
                    "prep": evidence.get("prep"),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )

        def switch(role_id: str, notify: bool) -> tuple[dict, list[dict], list[dict]]:
            nonlocal baseline
            response = client.post(
                f"{args.ccp}/api/roles/switch",
                json={"role_id": role_id, "notify": notify},
            )
            response.raise_for_status()
            body = response.json()
            time.sleep(0.3)
            calls = _since(_fetch(client, f"{args.fake}/_calls"), baseline)
            sent = _since(_fetch(client, f"{args.fake}/_sent"), baseline)
            baseline = _max_order(
                _fetch(client, f"{args.fake}/_calls"),
                _fetch(client, f"{args.fake}/_sent"),
            )
            evidence["switches"].append(
                {
                    "request": {"role_id": role_id, "notify": notify},
                    "response": body,
                    "calls": calls,
                    "sent": sent,
                }
            )
            return body, calls, sent

        body, calls, sent = switch("xiaomeng", True)
        if not body.get("changed"):
            failures.append(f"xiaomeng switch changed={body.get('changed')}")
        failures += _assert_sequence(calls, sent, role="小梦", groups=groups)
        readback, read_failures = _readback(client, args.fake, self_id, groups, "小梦", sent)
        failures += read_failures
        evidence["switches"][-1]["readback"] = readback

        body, calls, sent = switch("xiaomeng", True)
        if body.get("changed") is not False:
            failures.append("same-role switch should be idempotent")
        if calls or sent:
            failures.append("same-role switch produced new calls/messages")
        readback, read_failures = _readback(client, args.fake, self_id, groups, "小梦", sent)
        failures += read_failures
        evidence["switches"][-1]["readback"] = readback

        body, calls, sent = switch("xiaoye", True)
        if not body.get("changed"):
            failures.append(f"xiaoye switch changed={body.get('changed')}")
        failures += _assert_sequence(calls, sent, role="小夜", groups=groups)
        readback, read_failures = _readback(client, args.fake, self_id, groups, "小夜", sent)
        failures += read_failures
        evidence["switches"][-1]["readback"] = readback

        body, calls, sent = switch("xiaomeng", False)
        if not body.get("changed"):
            failures.append(f"silent switch changed={body.get('changed')}")
        if body.get("messages_sent") != 0 or sent:
            failures.append("notify=false sent a group message")
        if len([c for c in calls if c.get("action") == "/set_qq_profile"]) != 1:
            failures.append("notify=false missing profile call")
        if len([c for c in calls if c.get("action") == "/set_group_card"]) != len(groups):
            failures.append("notify=false missing group card calls")
        readback, read_failures = _readback(client, args.fake, self_id, groups, "小梦", sent)
        failures += read_failures
        evidence["switches"][-1]["readback"] = readback

        print("EVIDENCE_BEGIN")
        print(json.dumps(evidence, ensure_ascii=False, indent=2)[:30000])
        print("EVIDENCE_END")
    finally:
        client.close()

    if failures:
        for failure in failures:
            print("FAIL " + failure)
        return 1
    print("PASS roles e2e")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
