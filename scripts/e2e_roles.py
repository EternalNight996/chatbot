#!/usr/bin/env python
"""v1.1.2 四班倒 e2e：staging 8788 + fake OneBot 13002。

验证：
- 四个角色（小早/小绿/小梦/小粉）从任意当前角色起连跑两轮；
- 每轮顺序：set_qq_profile → set_group_card* → _send_group_notice* →
  _get_group_notice* → 群消息*；
- 每条交班消息逐字等于规格且 len<=50；
- 公告写入后从协议端 _get_group_notice 读回逐字相等；
- 昵称/群名片/消息正文读回逐字相等（UTF-8）；
- 只触达 bot.config.groups 白名单群；
- notify=false 只改名/名片，0 公告、0 消息；
- 同角色重复切换零动作。
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
FAKE = "http://127.0.0.1:13002"
CCP = "http://127.0.0.1:8788"

ROLES: dict[str, dict[str, str]] = {
    "xiaozao": {
        "name": "小早",
        "text": "换班，我是小早，早班06:00-12:00，抽塔罗、看星盘、陪你聊。有事@我。",
        "notice": (
            "【当前班次】小早 · 早班 06:00–12:00\n"
            "职责：抽塔罗、看星盘、给现实建议，陪早起的人说话。\n"
            "风格：轻、慢、带点狡黠；牌面说话，最后给一句能做的事。\n"
            "下一班：小绿 12:00 接班。"
        ),
    },
    "xiaolv": {
        "name": "小绿",
        "text": "换班，我是小绿，中班12:00-18:00，解卦、排盘、答疑。有事@我。",
        "notice": (
            "【当前班次】小绿 · 中班 12:00–18:00\n"
            "职责：解卦、排八字、看流年，回答群里的问题。\n"
            "风格：江湖先生，先看相再排盘，断语留余地，信不信在你。\n"
            "下一班：小梦 18:00 接班。"
        ),
    },
    "xiaomeng": {
        "name": "小梦",
        "text": "换班，我是小梦，晚班18:00-24:00，陪聊、接技术梗、记群里的事。有事@我。",
        "notice": (
            "【当前班次】小梦 · 晚班 18:00–24:00\n"
            "职责：陪聊、接技术梗、答疑，记住群里的人和事。\n"
            "风格：深夜电台，慢一点、软一点；先接情绪，再给一句能做的事。\n"
            "下一班：小粉 00:00 接班。"
        ),
    },
    "xiaofen": {
        "name": "小粉",
        "text": "换班，我是小粉，夜班00:00-06:00，夜里陪你说话。有事@我。",
        "notice": (
            "【当前班次】小粉 · 夜班 00:00–06:00\n"
            "职责：夜里陪聊、接住情绪，记住你说过的事。\n"
            "风格：深夜电台，慢一点、软一点；群里点到为止，私聊按你的程度走。\n"
            "下一班：小早 06:00 接班。"
        ),
    },
}

for role_id, item in ROLES.items():
    assert len(item["text"]) <= 50, (role_id, len(item["text"]))


def _text_of(message: Any) -> str:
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


def _notice_of(response: dict) -> str:
    data = response.get("data", response)
    if isinstance(data, list):
        items = [item for item in data if isinstance(item, dict)]
        if not items:
            return ""
        latest = max(
            items,
            key=lambda item: (
                int(item.get("publish_time") or 0),
                str(item.get("notice_id") or ""),
            ),
        )
        content = latest.get("content")
        if not isinstance(content, str):
            message = latest.get("message")
            if isinstance(message, dict):
                content = str(message.get("text") or "")
            elif isinstance(message, str):
                content = message
            else:
                content = ""
        return (
            html.unescape(content)
            .replace("\xa0", " ")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
        )
    if isinstance(data, dict):
        content = data.get("content")
        if isinstance(content, str):
            return content
        message = data.get("message")
        if isinstance(message, dict):
            return str(message.get("text") or "")
        return str(message or "")
    return ""


def _assert_sequence(calls: list[dict], sent: list[dict], *, role: dict, groups: list[str]) -> list[str]:
    failures: list[str] = []
    profiles = [c for c in calls if c.get("action") == "/set_qq_profile"]
    cards = [c for c in calls if c.get("action") == "/set_group_card"]
    notice_sends = [c for c in calls if c.get("action") == "/_send_group_notice"]
    notice_gets = [c for c in calls if c.get("action") == "/_get_group_notice"]
    messages = [s for s in sent if s.get("action") == "/send_group_msg"]
    name = role["name"]

    if len(profiles) != 1:
        failures.append(f"profile calls={len(profiles)} (want 1)")
    if len(cards) != len(groups):
        failures.append(f"card calls={len(cards)} (want {len(groups)})")
    if len(notice_sends) != len(groups):
        failures.append(f"notice calls={len(notice_sends)} (want {len(groups)})")
    if len(notice_gets) != len(groups):
        failures.append(f"notice readback calls={len(notice_gets)} (want {len(groups)})")
    if len(messages) != len(groups):
        failures.append(f"group messages={len(messages)} (want {len(groups)})")

    if profiles and cards:
        if int(profiles[0]["order"]) >= min(int(c["order"]) for c in cards):
            failures.append("profile is not before group cards")
    if cards and notice_sends:
        if max(int(c["order"]) for c in cards) >= min(int(c["order"]) for c in notice_sends):
            failures.append("group cards are not before notices")
    if notice_sends and messages:
        if max(int(c["order"]) for c in notice_sends) >= min(int(s["order"]) for s in messages):
            failures.append("notices are not before messages")

    if profiles:
        nickname = (profiles[0].get("payload") or {}).get("nickname")
        if nickname != name:
            failures.append(f"profile nickname={nickname!r} (want {name!r})")
    for card in cards:
        payload = card.get("payload") or {}
        if str(payload.get("group_id")) not in groups:
            failures.append(f"card non-whitelist group={payload.get('group_id')}")
        if payload.get("card") != name:
            failures.append(f"card text={payload.get('card')!r} (want {name!r})")
    for notice in notice_sends:
        payload = notice.get("payload") or {}
        if str(payload.get("group_id")) not in groups:
            failures.append(f"notice non-whitelist group={payload.get('group_id')}")
        if payload.get("content") != role["notice"]:
            failures.append(f"notice content mismatch group={payload.get('group_id')}")
        if payload.get("type") != 1:
            failures.append(f"notice type={payload.get('type')!r} (want 1)")
        if payload.get("pinned") != 1:
            failures.append(f"notice pinned={payload.get('pinned')!r} (want 1)")
    for get in notice_gets:
        payload = get.get("payload") or {}
        if str(payload.get("group_id")) not in groups:
            failures.append(f"notice readback non-whitelist group={payload.get('group_id')}")
    for message in messages:
        payload = message.get("payload") or {}
        if str(payload.get("group_id")) not in groups:
            failures.append(f"message non-whitelist group={payload.get('group_id')}")
        text = _text_of(payload.get("message"))
        if text != role["text"]:
            failures.append(f"message text={text!r} (want {role['text']!r})")
        if len(text) > 50:
            failures.append(f"message len={len(text)} (>50)")
    return failures


def _readback(
    client: httpx.Client,
    fake: str,
    self_id: str,
    groups: list[str],
    name: str,
    sent: list[dict],
) -> tuple[dict, list[str]]:
    """写入后从协议端读回：昵称、每个群的名片、每条消息正文，必须原文相等。"""
    failures: list[str] = []
    evidence: dict = {"profile": {}, "members": [], "messages": []}

    login = client.post(f"{fake}/get_login_info", json={}).json()
    nickname = (login.get("data") or {}).get("nickname")
    evidence["profile"] = {"nickname": nickname, "want": name}
    if nickname != name:
        failures.append(f"readback nickname={nickname!r} (want {name!r})")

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
                "want": name,
            }
        )
        if data.get("nickname") != name:
            failures.append(f"readback group={group} nickname={data.get('nickname')!r}")
        if data.get("card") != name:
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


def _notice_readback(
    client: httpx.Client,
    fake: str,
    groups: list[str],
    expected: str,
    headers: dict | None = None,
) -> tuple[list[dict], list[str]]:
    """用协议端 _get_group_notice 读回公告，逐字比对；并校验 UTF-8 往返。"""
    failures: list[str] = []
    evidence: list[dict] = []
    for group in groups:
        response = client.post(
            f"{fake}/_get_group_notice",
            json={"group_id": int(group)},
            headers=headers or {},
        ).json()
        actual = _notice_of(response)
        equal = actual == expected
        utf8_equal = actual.encode("utf-8") == expected.encode("utf-8")
        evidence.append(
            {
                "group_id": group,
                "expected": expected,
                "readback": actual,
                "equal": equal,
                "utf8_equal": utf8_equal,
                "len_equal": len(actual) == len(expected),
            }
        )
        if not equal:
            failures.append(f"notice readback group={group} mismatch")
        if not utf8_equal:
            failures.append(f"notice readback group={group} utf8 mismatch")
    return evidence, failures


def _current_role(client: httpx.Client, ccp: str, db_path: str) -> str:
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
    parser.add_argument("--fake", default=FAKE)
    parser.add_argument("--ccp", default=CCP)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument(
        "--db",
        default=os.environ.get("CCP_DB") or str(ROOT / "data" / "ccp.db"),
        help="只读当前角色用；默认 staging/data/ccp.db",
    )
    parser.add_argument("--json-out", default="", help="可选：完整证据 JSON 输出路径")
    parser.add_argument("--token", default="", help="OneBot token；默认读 CCP_ONEBOT_TOKEN 或 config/ccp.env")
    args = parser.parse_args()

    token = args.token or os.environ.get("CCP_ONEBOT_TOKEN", "")
    if not token:
        env_file = ROOT / "config" / "ccp.env"
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("CCP_ONEBOT_TOKEN="):
                    token = line.split("=", 1)[1].strip()
                    break
    auth_headers = {"authorization": f"Bearer {token}"} if token else {}
    client = httpx.Client(timeout=args.timeout, trust_env=False)
    failures: list[str] = []
    evidence: dict = {"switches": [], "passes": [], "hints": []}
    try:
        system = client.get(f"{args.ccp}/api/system/info").json()
        print("SYSTEM " + json.dumps(system, ensure_ascii=False, sort_keys=True), flush=True)
        roles_state = client.get(f"{args.ccp}/api/roles/state").json()
        role_ids = [str(item.get("role_id")) for item in (roles_state.get("roles") or [])]
        if role_ids != ["xiaozao", "xiaolv", "xiaomeng", "xiaofen"]:
            failures.append(f"/api/roles/state roles={role_ids}")
        if any(item in role_ids for item in ("alan", "xiaoye")):
            failures.append("/api/roles/state still exposes retired roles")
        personas = client.get(f"{args.ccp}/api/personas").json().get("items") or []
        persona_ids = [str(item.get("role_id")) for item in personas]
        if sorted(persona_ids) != ["xiaofen", "xiaolv", "xiaomeng", "xiaozao"]:
            failures.append(f"/api/personas role_ids={persona_ids}")
        print(
            "ROLES_STATE "
            + json.dumps(
                {
                    "current": roles_state.get("role_id"),
                    "roles": roles_state.get("roles"),
                    "persona_ids": persona_ids,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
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

        # 可重复性准备步：首轮第一个用例是 xiaozao；若当前已在此角色，
        # 先静默切到 xiaofen，让第一次切换必然 changed=true。准备步不计入断言。
        current_role = _current_role(client, args.ccp, args.db)
        evidence["current_role_at_start"] = current_role
        if current_role == "xiaozao":
            prep_response = client.post(
                f"{args.ccp}/api/roles/switch",
                json={"role_id": "xiaofen", "notify": False},
            )
            prep_response.raise_for_status()
            prep = prep_response.json()
            time.sleep(0.3)
            prep_calls = _fetch(client, f"{args.fake}/_calls")
            prep_sent = _fetch(client, f"{args.fake}/_sent")
            baseline = _max_order(prep_calls, prep_sent)
            evidence["prep"] = {
                "request": {"role_id": "xiaofen", "notify": False},
                "response": prep,
                "calls": len(prep_calls),
                "sent": len(prep_sent),
                "excluded_from_assertions": True,
            }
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
            record = {
                "request": {"role_id": role_id, "notify": notify},
                "response": body,
                "calls": calls,
                "sent": sent,
            }
            evidence["switches"].append(record)
            return body, calls, sent

        def verify_pass(pass_no: int) -> None:
            nonlocal failures, baseline
            summary = []
            for role_id in ("xiaozao", "xiaolv", "xiaomeng", "xiaofen"):
                role = ROLES[role_id]
                body, calls, sent = switch(role_id, True)
                record = evidence["switches"][-1]
                if not body.get("changed"):
                    failures.append(f"pass{pass_no} {role_id} switch changed={body.get('changed')}")
                if body.get("notice_ok") is not True:
                    failures.append(f"pass{pass_no} {role_id} notice_ok={body.get('notice_ok')!r}")
                failures += _assert_sequence(calls, sent, role=role, groups=groups)
                readback, read_failures = _readback(
                    client, args.fake, self_id, groups, role["name"], sent
                )
                failures += read_failures
                notice_evidence, notice_failures = _notice_readback(
                    client, args.fake, groups, role["notice"], auth_headers
                )
                failures += notice_failures
                # e2e 直连 _get_group_notice 也会被假网关记入 _calls；
                # 推进基线，避免污染下一个角色的调用断言。
                baseline = _max_order(
                    _fetch(client, f"{args.fake}/_calls"),
                    _fetch(client, f"{args.fake}/_sent"),
                )
                record["readback"] = readback
                record["notice_readback"] = notice_evidence
                summary.append(
                    {
                        "role_id": role_id,
                        "name": role["name"],
                        "changed": body.get("changed"),
                        "notice_ok": body.get("notice_ok"),
                        "messages": len([s for s in sent if s.get("action") == "/send_group_msg"]),
                        "notices": len(
                            [c for c in calls if c.get("action") == "/_send_group_notice"]
                        ),
                        "text_len": len(role["text"]),
                        "notice_len": len(role["notice"]),
                        "notice_equal": all(item["equal"] for item in notice_evidence),
                        "utf8_equal": all(item["utf8_equal"] for item in notice_evidence),
                    }
                )
                print(
                    f"PASS{pass_no} role={role_id} text_len={len(role['text'])} "
                    f"notice_len={len(role['notice'])} notice_ok={body.get('notice_ok')} "
                    f"calls={len(calls)} sent={len(sent)}"
                )
                print("CALLS " + json.dumps(calls, ensure_ascii=False), flush=True)
                print("SENT " + json.dumps(sent, ensure_ascii=False), flush=True)
                print("READBACK " + json.dumps(readback, ensure_ascii=False), flush=True)
                print(
                    "NOTICE_READBACK " + json.dumps(notice_evidence, ensure_ascii=False),
                    flush=True,
                )
                evidence["passes"].append({"pass": pass_no, "role_id": role_id, "summary": summary[-1]})
            print(
                f"PASS_RUN pass={pass_no} "
                + json.dumps(summary, ensure_ascii=False),
                flush=True,
            )

        verify_pass(1)
        verify_pass(2)

        # 同角色重复切换零动作。
        before_calls = _fetch(client, f"{args.fake}/_calls")
        before_sent = _fetch(client, f"{args.fake}/_sent")
        before = _max_order(before_calls, before_sent)
        again = client.post(
            f"{args.ccp}/api/roles/switch",
            json={"role_id": "xiaofen", "notify": True},
        )
        again.raise_for_status()
        again_body = again.json()
        time.sleep(0.3)
        new_calls = _since(_fetch(client, f"{args.fake}/_calls"), before)
        new_sent = _since(_fetch(client, f"{args.fake}/_sent"), before)
        evidence["same_role"] = {
            "response": again_body,
            "calls": new_calls,
            "sent": new_sent,
        }
        if again_body.get("changed") is not False:
            failures.append("same-role switch should be idempotent")
        if new_calls or new_sent:
            failures.append("same-role switch produced new calls/messages")
        print("SAME_ROLE " + json.dumps(evidence["same_role"], ensure_ascii=False), flush=True)

        # notify=false：只改名/名片，0 公告、0 消息；公告栏保持上一班内容。
        notices_before = client.get(f"{args.fake}/_notices").json().get("items") or {}
        body, calls, sent = switch("xiaomeng", False)
        record = evidence["switches"][-1]
        if not body.get("changed"):
            failures.append(f"silent switch changed={body.get('changed')}")
        if body.get("messages_sent") != 0 or sent:
            failures.append("notify=false sent a group message")
        if body.get("notices_sent") != 0:
            failures.append("notify=false sent a group notice")
        if any(c.get("action") == "/_send_group_notice" for c in calls):
            failures.append("notify=false called _send_group_notice")
        if len([c for c in calls if c.get("action") == "/set_qq_profile"]) != 1:
            failures.append("notify=false missing profile call")
        if len([c for c in calls if c.get("action") == "/set_group_card"]) != len(groups):
            failures.append("notify=false missing group card calls")
        notices_after = client.get(f"{args.fake}/_notices").json().get("items") or {}
        if notices_after != notices_before:
            failures.append("notify=false changed group notice")
        evidence["silent"] = {
            "request": {"role_id": "xiaomeng", "notify": False},
            "response": body,
            "calls": calls,
            "sent": sent,
            "notices_before": notices_before,
            "notices_after": notices_after,
        }
        readback, read_failures = _readback(
            client, args.fake, self_id, groups, ROLES["xiaomeng"]["name"], sent
        )
        failures += read_failures
        record["readback"] = readback
        print("SILENT " + json.dumps(evidence["silent"], ensure_ascii=False), flush=True)
    finally:
        client.close()

    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print("EVIDENCE_BEGIN")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
    print("EVIDENCE_END")

    if failures:
        for failure in failures:
            print("FAIL " + failure)
        return 1
    print("PASS roles e2e v1.1.2 (2 rounds x 4 roles)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
