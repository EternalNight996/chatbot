"""部署状态闸门：重启前后对比 `work_state` 与群白名单。

设计原则：部署只允许“保持原状态”，不再要求先把机器人置为 paused。
重启前记录，重启后逐字段比对；不一致时按记录值恢复并告警。
"""
from __future__ import annotations

from typing import Any, Iterable

FIELDS = ("work_state", "groups")


def _group_list(raw: Any) -> list[Any]:
    """规范化群号：去空、去重、保留 int/str 原类型，按字符串排序。"""
    if not isinstance(raw, (list, tuple)):
        return []
    seen: set[str] = set()
    out: list[Any] = []
    for item in raw:
        if isinstance(item, bool) or item is None:
            continue
        if isinstance(item, int):
            value: Any = item
        else:
            text = str(item).strip()
            if not text:
                continue
            value = int(text) if text.lstrip("-").isdigit() else text
        key = str(value)
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    out.sort(key=str)
    return out


def snapshot(items: Iterable[dict]) -> list[dict]:
    """从 `/api/fleet/bots` 的 items 生成可持久化的状态快照。"""
    rows: list[dict] = []
    for bot in items:
        if not isinstance(bot, dict):
            continue
        cfg = bot.get("config") or {}
        rows.append(
            {
                "id": str(bot.get("id") or ""),
                "name": str(bot.get("name") or ""),
                "work_state": str(bot.get("work_state") or ""),
                "groups": _group_list(cfg.get("groups")),
            }
        )
    rows.sort(key=lambda row: row["id"])
    return rows


def _groups_key(groups: Any) -> list[str]:
    return [str(g) for g in (groups or [])]


def diff(before: list[dict], after: list[dict]) -> list[dict]:
    """返回字段级差异；空列表表示完全一致。"""
    old = {str(row.get("id") or ""): row for row in before}
    new = {str(row.get("id") or ""): row for row in after}
    changes: list[dict] = []
    for bot_id in sorted(set(old) | set(new)):
        if bot_id not in new:
            changes.append({"id": bot_id, "field": "bot", "before": "present", "after": "missing"})
            continue
        if bot_id not in old:
            changes.append({"id": bot_id, "field": "bot", "before": "missing", "after": "present"})
            continue
        for field in FIELDS:
            left = old[bot_id].get(field)
            right = new[bot_id].get(field)
            if field == "groups":
                if _groups_key(left) != _groups_key(right):
                    changes.append(
                        {
                            "id": bot_id,
                            "field": field,
                            "before": list(left or []),
                            "after": list(right or []),
                        }
                    )
            elif left != right:
                changes.append({"id": bot_id, "field": field, "before": left, "after": right})
    return changes


def restore_plan(before: list[dict], changes: list[dict]) -> list[dict]:
    """按记录值生成恢复动作；只恢复仍存在的 bot。"""
    recorded = {str(row.get("id") or ""): row for row in before}
    actions: list[dict] = []
    for change in changes:
        bot_id = str(change.get("id") or "")
        row = recorded.get(bot_id)
        if row is None:
            continue
        if change.get("field") == "work_state":
            actions.append({"id": bot_id, "action": "work", "value": row["work_state"]})
        elif change.get("field") == "groups":
            actions.append({"id": bot_id, "action": "groups", "value": list(row["groups"])})
    # 同一 bot 的多个字段合并成一条，避免恢复两次。
    merged: dict[str, dict] = {}
    for action in actions:
        entry = merged.setdefault(action["id"], {"id": action["id"]})
        if action["action"] == "work":
            entry["work_state"] = action["value"]
        else:
            entry["groups"] = action["value"]
    return [merged[key] for key in sorted(merged)]
