#!/usr/bin/env python
"""汇总并复核 v1.1.2 e2e 证据：白名单、长度、公告读回、UTF-8、notify=false。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def _message_texts(record: dict) -> list[str]:
    out = []
    for item in record.get("sent") or []:
        payload = item.get("payload") or {}
        if item.get("action") != "/send_group_msg":
            continue
        message = payload.get("message")
        if isinstance(message, list):
            text = "".join(
                str((seg.get("data") or {}).get("text") or "")
                for seg in message
                if isinstance(seg, dict) and seg.get("type") == "text"
            )
        else:
            text = str(message or "")
        out.append(text)
    return out


def check(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    silent = data.get("silent") or {}
    errors: list[str] = []
    groups: set[str] = set()
    message_lengths: list[int] = []
    notices = 0
    notice_equal = 0
    utf8_equal = 0
    readback_profile = 0
    readback_card = 0
    readback_message = 0

    for record in data.get("switches") or []:
        if not record.get("request", {}).get("notify", True):
            continue
        for item in (record.get("calls") or []):
            payload = item.get("payload") or {}
            if payload.get("group_id") is not None:
                groups.add(str(payload.get("group_id")))
            if item.get("action") == "/_send_group_notice":
                notices += 1
        for item in (record.get("sent") or []):
            payload = item.get("payload") or {}
            if payload.get("group_id") is not None:
                groups.add(str(payload.get("group_id")))
        for text in _message_texts(record):
            message_lengths.append(len(text))
            if len(text) > 50:
                errors.append(f"message too long: {len(text)}")
        for item in record.get("notice_readback") or []:
            if item.get("equal"):
                notice_equal += 1
            else:
                errors.append(f"notice mismatch group={item.get('group_id')}")
            if item.get("utf8_equal"):
                utf8_equal += 1
            else:
                errors.append(f"notice utf8 mismatch group={item.get('group_id')}")
        readback = record.get("readback") or {}
        profile = readback.get("profile") or {}
        if profile.get("nickname") == profile.get("want"):
            readback_profile += 1
        else:
            errors.append(f"profile readback mismatch: {profile}")
        for member in readback.get("members") or []:
            if member.get("card") == member.get("want") and member.get("nickname") == member.get("want"):
                readback_card += 1
            else:
                errors.append(f"card readback mismatch: {member}")
        for message in readback.get("messages") or []:
            if message.get("readback") == message.get("expected"):
                readback_message += 1
            else:
                errors.append(f"message readback mismatch: {message}")

    if groups != {"984074316"}:
        errors.append(f"non-whitelist groups: {sorted(groups)}")
    if silent:
        if silent.get("sent"):
            errors.append("notify=false sent messages")
        response = silent.get("response") or {}
        if response.get("messages_sent") != 0 or response.get("notices_sent") != 0:
            errors.append("notify=false response counters not zero")
        if any(c.get("action") == "/_send_group_notice" for c in silent.get("calls") or []):
            errors.append("notify=false wrote notice")
        if silent.get("notices_before") != silent.get("notices_after"):
            errors.append("notify=false changed notice")
    same_role = data.get("same_role") or {}
    if same_role.get("calls") or same_role.get("sent"):
        errors.append("same-role restart/switch produced calls")
    if data.get("prep") and data.get("prep", {}).get("response", {}).get("messages_sent") not in (0, None):
        errors.append("prep silent switch sent message")

    return {
        "file": str(path),
        "groups": sorted(groups),
        "message_count": len(message_lengths),
        "message_max_len": max(message_lengths) if message_lengths else 0,
        "message_lengths": message_lengths,
        "notices": notices,
        "notice_equal": notice_equal,
        "notice_utf8_equal": utf8_equal,
        "readback_profile_equal": readback_profile,
        "readback_card_equal": readback_card,
        "readback_message_equal": readback_message,
        "same_role_calls": len(same_role.get("calls") or []),
        "notify_false_sent": len(silent.get("sent") or []),
        "notify_false_notices": (silent.get("response") or {}).get("notices_sent"),
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    failed = False
    for name in args.files:
        result = check(Path(name))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result["errors"]:
            failed = True
            for error in result["errors"]:
                print("FAIL " + error)
        else:
            print("PASS " + name)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
