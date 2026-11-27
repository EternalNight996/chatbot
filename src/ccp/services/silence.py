"""静默告警：机器人在 working，近窗口内有人 @，但没有任何成功出站。

设计取舍：
* 只看 ``work_state=working`` 的 bot；paused 是主动不回复，不算故障，还会把
  之前遗留的 active 告警补一条 recovered。
* paused 期间落库的消息带 ``payload.skipped="paused"``，不能计入「被 @ 未回」，
  否则恢复 working 的瞬间会拿旧消息误报。
* 成功出站取三类证据之和（任一 > 0 即视为有出站）：``messages`` 表里
  role=assistant 的行、``message.sent`` 事件、``llm.call.completed`` 且
  ``payload.sent > 0``。不同发送路径落点不同，只看单一来源会误报。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from ..ids import now_ms
from .notifier import Notifier

logger = logging.getLogger(__name__)


def _parse(payload: Any) -> dict:
    if isinstance(payload, dict):
        return payload
    try:
        return json.loads(payload or "{}")
    except (TypeError, ValueError):
        return {}


class SilentBotGuard:
    """周期检查「有 @ 无出站」，通过 Notifier 发 P1 并在恢复后补 recovered。"""

    def __init__(self, db, notifier: Notifier, *, clock=None) -> None:
        self._db = db
        self._notifier = notifier
        self._clock = clock or now_ms

    def _cfg(self) -> dict:
        raw = self._notifier.threshold("silent_bot", {}) or {}
        return dict(raw) if isinstance(raw, dict) else {}

    @property
    def enabled(self) -> bool:
        return bool(self._cfg().get("enabled", True))

    @property
    def interval_seconds(self) -> float:
        return max(5.0, float(self._cfg().get("check_interval_seconds") or 60))

    async def check(self, now: int | None = None) -> list[dict]:
        """跑一轮检查；``now`` 是 epoch 毫秒，默认取当前时间。"""
        cfg = self._cfg()
        if not cfg.get("enabled", True):
            return []
        stamp = int(now if now is not None else self._clock())
        window_seconds = max(1.0, float(cfg.get("window_seconds") or 1800))
        since = stamp - int(window_seconds * 1000)
        min_inbound = max(1, int(cfg.get("min_inbound_at") or 1))

        bots = await self._db.query(
            "SELECT id, name, work_state FROM bots ORDER BY id"
        )
        results: list[dict] = []
        for bot in bots:
            bot_id = str(bot.get("id") or "")
            key = f"silent_bot:{bot_id}"
            if (bot.get("work_state") or "working") == "paused":
                # paused 不是静默故障；若之前误报过，这里顺手恢复。
                if await self._notifier.recover(
                    "silent_bot", "机器人已暂停，不计静默", key=key
                ):
                    results.append({"bot_id": bot_id, "state": "recovered"})
                continue

            inbound_at = await self._inbound_at(bot_id, since)
            outbound = await self._outbound(bot_id, since)
            if inbound_at >= min_inbound and outbound == 0:
                delivered = await self._notifier.alert(
                    "silent_bot",
                    "%s 近 %d 分钟收到 %d 条 @，成功出站 0 条"
                    % (bot.get("name") or bot_id, int(window_seconds // 60), inbound_at),
                    key=key,
                    detail={
                        "bot_id": bot_id,
                        "window_seconds": window_seconds,
                        "inbound_at": inbound_at,
                        "outbound": 0,
                    },
                )
                results.append(
                    {
                        "bot_id": bot_id,
                        "state": "alert",
                        "delivered": delivered,
                        "inbound_at": inbound_at,
                    }
                )
            elif await self._notifier.recover(
                "silent_bot", "已有成功出站，静默解除", key=key
            ):
                results.append({"bot_id": bot_id, "state": "recovered"})
        return results

    async def _inbound_at(self, bot_id: str, since: int) -> int:
        rows = await self._db.query(
            "SELECT kind, payload FROM events"
            " WHERE bot_id = ? AND ts >= ? AND kind = 'message.received'",
            [bot_id, since],
        )
        count = 0
        for row in rows:
            payload = _parse(row.get("payload"))
            if payload.get("skipped") == "paused":
                continue
            if payload.get("at_me"):
                count += 1
        return count

    async def _outbound(self, bot_id: str, since: int) -> int:
        rows = await self._db.query(
            "SELECT kind, payload FROM events"
            " WHERE bot_id = ? AND ts >= ?"
            " AND kind IN ('message.sent', 'llm.call.completed')",
            [bot_id, since],
        )
        count = 0
        for row in rows:
            if row.get("kind") == "message.sent":
                count += 1
                continue
            payload = _parse(row.get("payload"))
            try:
                if int(payload.get("sent") or 0) > 0:
                    count += 1
            except (TypeError, ValueError):
                continue
        stored = await self._db.query_one(
            "SELECT COUNT(*) AS n FROM messages"
            " WHERE bot_id = ? AND role = 'assistant' AND ts >= ?",
            [bot_id, since],
        )
        return count + int((stored or {}).get("n") or 0)
