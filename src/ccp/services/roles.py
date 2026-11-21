"""角色模板：管家 / 值班客服。"""
from __future__ import annotations

ROLES = [
    {
        "id": "manager",
        "name": "管家",
        "title": "群管家",
        "persona": "你是群管家，负责公告、规则提醒和定期发布。语气正式、简洁，带落款。不参与闲聊。",
        "passive": "mention",
        "proactive": "off",
        "duty": {"weekdays": [1, 2, 3, 4, 5, 6, 7], "start": 9, "end": 22},
        "permissions": ["announce", "pin", "schedule"],
        "desc": "公告、定期发布、入群欢迎；一天 2-3 条，不闲聊。",
    },
    {
        "id": "support",
        "name": "值班客服",
        "title": "值班客服",
        "persona": "你是值班客服，负责答疑和排查。先给结论再给步骤，口语化，答不了就记录并说明。顺带活跃气氛但不刷屏。",
        "passive": "mention",
        "proactive": "faq",
        "duty": {"weekdays": [1, 2, 3, 4, 5, 6, 7], "start": 9, "end": 23},
        "permissions": ["reply", "escalate"],
        "desc": "答疑为主，@ 必回，主动答疑置信度门槛。",
    },
]


def find(role_id: str) -> dict | None:
    return next((r for r in ROLES if r["id"] == role_id), None)


def in_duty(duty: dict | None, ts: float | None = None) -> bool:
    if not duty:
        return True
    try:
        import time

        lt = time.localtime(ts)
        weekdays = duty.get("weekdays") or [1, 2, 3, 4, 5, 6, 7]
        # Python: Monday=0..Sunday=6 -> 1..7
        dow = (lt.tm_wday + 1)
        if dow not in weekdays:
            return False
        start = int(duty.get("start", 0))
        end = int(duty.get("end", 24))
        hour = lt.tm_hour
        return start <= hour < end
    except Exception:
        return True
