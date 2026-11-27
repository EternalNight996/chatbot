"""定时公告执行器。

扫描 ``bots.config.announce``，在配置的本地时间与星期命中时调用统一发送
入口。幂等由 ``announce_fires(bot_id, day)`` 主键保证：同一机器人同一计划日
最多发送一次，进程重启也不会重发。

配置形状（由 REST/MCP 写入）::

    {"enabled": true, "time": "09:00", "weekdays": [1, 2, 3],
     "sessions": ["qq:group:123"], "text": "早上好"}

默认关闭：只有 ``enabled`` 显式为真且 ``sessions`` 非空才会发送。
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..ids import new_id, now_ms

logger = logging.getLogger(__name__)

SendFn = Callable[[dict, str, str], Awaitable[Any]]
EmitFn = Callable[[list[dict]], Awaitable[Any]]

DEFAULT_TZ = "Asia/Shanghai"


def parse_hhmm(raw: Any) -> tuple[int, int] | None:
    """把 ``HH:MM`` 解析成 ``(hour, minute)``；非法值返回 None。"""
    text = str(raw or "").strip()
    if len(text) != 5 or text[2] != ":":
        return None
    try:
        hour, minute = int(text[:2]), int(text[3:])
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def _normalize_weekdays(raw: Any) -> set[int]:
    if not isinstance(raw, (list, tuple, set)):
        return {1, 2, 3, 4, 5, 6, 7}
    out: set[int] = set()
    for item in raw:
        try:
            day = int(item)
        except (TypeError, ValueError):
            continue
        if 1 <= day <= 7:
            out.add(day)
    return out or {1, 2, 3, 4, 5, 6, 7}


def load_plan(config: Any) -> dict | None:
    """从 bot.config 里取出公告计划；形状不对返回 None。"""
    try:
        cfg = json.loads(config) if isinstance(config, str) else dict(config or {})
    except (TypeError, ValueError):
        return None
    plan = cfg.get("announce") if isinstance(cfg, dict) else None
    return plan if isinstance(plan, dict) else None


class Announcer:
    """每 ``interval`` 秒扫描一次公告计划；``tick`` 可单独调用便于测试。"""

    def __init__(
        self,
        *,
        db,
        writer,
        send: SendFn,
        emit: EmitFn | None = None,
        tz: str = DEFAULT_TZ,
        interval: float = 30.0,
        retries: int = 3,
        retry_delay: float = 1.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._db = db
        self._writer = writer
        self._send = send
        self._emit = emit
        self._interval = max(5.0, float(interval))
        self._retries = max(0, int(retries))
        self._retry_delay = max(0.0, float(retry_delay))
        self._clock = clock
        try:
            self._tz = ZoneInfo(tz or DEFAULT_TZ)
        except ZoneInfoNotFoundError:  # Windows 未装 tzdata
            if str(tz or DEFAULT_TZ) in {"Asia/Shanghai", "Asia/Chongqing", "PRC"}:
                self._tz = timezone(timedelta(hours=8))
            else:
                logger.warning("announce: timezone %s unavailable, using local time", tz)
                self._tz = None
        self._empty_logged: set[str] = set()

    def now(self) -> datetime:
        if self._clock is not None:
            return self._clock()
        if self._tz is not None:
            return datetime.now(self._tz)
        return datetime.now().astimezone()

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover - 单次失败不拖垮循环
                logger.exception("announce tick failed")
            await asyncio.sleep(self._interval)

    async def tick(self, now: datetime | None = None) -> list[dict]:
        """扫描并发送一轮；返回本轮实际处理的计划结果。"""
        current = now or self.now()
        day = current.date().isoformat()
        weekday = current.isoweekday()
        hhmm = current.strftime("%H:%M")

        rows = await self._db.query("SELECT id, name, platform, config FROM bots")
        results: list[dict] = []
        for row in rows:
            bot_id = str(row.get("id") or "")
            plan = load_plan(row.get("config"))
            enabled = bool(plan and (plan.get("enabled") is True or plan.get("enabled") == 1))
            if not bot_id or not plan or not enabled:
                self._empty_logged.discard(bot_id)
                continue

            sessions = [str(s).strip() for s in (plan.get("sessions") or []) if str(s).strip()]
            if not sessions:
                # 只在配置从有到无（或进程首次看到）时记一条，避免每 30 秒刷屏。
                if bot_id not in self._empty_logged:
                    logger.debug("announce %s skipped: sessions is empty", bot_id)
                    self._empty_logged.add(bot_id)
                continue
            self._empty_logged.discard(bot_id)

            parsed = parse_hhmm(plan.get("time"))
            text = str(plan.get("text") or "").strip()
            if parsed is None:
                logger.debug("announce %s skipped: invalid time %r", bot_id, plan.get("time"))
                continue
            if weekday not in _normalize_weekdays(plan.get("weekdays")):
                continue
            if (current.hour, current.minute) != parsed:
                continue
            if not text:
                logger.debug("announce %s skipped: empty text", bot_id)
                continue

            claimed = await self._writer.execute(
                """
                INSERT OR IGNORE INTO announce_fires
                  (bot_id, day, plan_time, status, sessions, sent, created_at, updated_at)
                VALUES (?, ?, ?, 'sending', ?, 0, ?, ?)
                """,
                [bot_id, day, hhmm, json.dumps(sessions, ensure_ascii=False), now_ms(), now_ms()],
            )
            if not claimed:
                continue

            sent, errors = await self._deliver(row, sessions, text)
            status = "sent" if not errors else "failed"
            error_text = json.dumps(errors, ensure_ascii=False) if errors else None
            await self._writer.sql(
                """
                UPDATE announce_fires
                   SET status = ?, sent = ?, error = ?, updated_at = ?
                 WHERE bot_id = ? AND day = ?
                """,
                [status, sent, error_text, now_ms(), bot_id, day],
            )
            result = {
                "bot_id": bot_id,
                "day": day,
                "time": hhmm,
                "sessions": len(sessions),
                "sent": sent,
                "failed": len(errors),
            }
            results.append(result)
            await self._emit_event(bot_id, status, result, errors)
            if errors:
                logger.warning("announce %s partially failed: %s", bot_id, errors)
        return results

    async def _deliver(self, bot: dict, sessions: list[str], text: str) -> tuple[int, list[dict]]:
        sent = 0
        errors: list[dict] = []
        for session_id in sessions:
            last_error = "send_failed"
            for attempt in range(self._retries + 1):
                try:
                    await self._send(bot, session_id, text)
                    sent += 1
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # 单个会话失败不影响其他会话
                    last_error = str(exc) or exc.__class__.__name__
                    if attempt < self._retries:
                        await asyncio.sleep(self._retry_delay * (attempt + 1))
            else:
                errors.append({"session_id": session_id, "error": last_error})
        return sent, errors

    async def _emit_event(self, bot_id: str, status: str, result: dict, errors: list[dict]) -> None:
        if self._emit is None:
            return
        kind = "announce.sent" if status == "sent" else "announce.failed"
        payload = dict(result)
        if errors:
            payload["errors"] = errors
        try:
            await self._emit(
                [
                    {
                        "ts": now_ms(),
                        "bot_id": bot_id,
                        "platform": "qq",
                        "kind": kind,
                        "session_id": None,
                        "trace_id": new_id("tr"),
                        "level": "info" if status == "sent" else "error",
                        "payload": payload,
                    }
                ]
            )
        except Exception:  # pragma: no cover - 事件写失败不阻塞发送
            logger.debug("announce event emit failed", exc_info=True)
