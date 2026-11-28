"""班次模型 v2：一个机器人 = 一个固定班次 = 一个人设 = 一份记忆。

与 v1.4.0 的 ``ShiftManager`` 不同，本模块不按时间在同一个 bot 内切换人格，
而是按每个 bot 自己的 ``shift_start`` / ``shift_end`` 计算它当前是否当班：

- 一个账号可以挂多个班次，但同一账号同一班次 409 ``account_shift_conflict``；
- 同一账号不同班次但时间重叠 409 ``shift_overlap``；
- 不同账号同一班次允许；
- 调度器只维护 ``bots.shift_active`` 并写 ``bot.shift.activate`` /
  ``bot.shift.deactivate`` 审计，不修改 persona / 记忆。

时间窗口统一按本地时区的 ``[start, end)`` 表示；支持跨午夜与 ``24:00``。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from ..db import Database
from ..ids import now_ms
from ..writer import Writer

logger = logging.getLogger(__name__)

DAY = 24 * 60
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")

DEFAULT_SHIFTS: dict[str, dict[str, str]] = {
    "day": {
        "shift_id": "day",
        "shift_start": "12:00",
        "shift_end": "24:00",
        "shift_label": "日班",
    },
    "night": {
        "shift_id": "night",
        "shift_start": "00:00",
        "shift_end": "12:00",
        "shift_label": "夜班",
    },
}

_ROLE_TO_SHIFT = {"xiaomeng": "day", "xiaofen": "night"}
_SHIFT_TO_ROLE = {"day": "xiaomeng", "night": "xiaofen"}


class ShiftError(ValueError):
    """班次字段不合法；``code`` 供 API 转成 400 错误体。"""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def parse_clock(value: Any, *, end: bool = False) -> int:
    """``HH:MM`` -> 当天分钟数。end=True 时允许 24:00（返回 1440）。"""
    text = str(value or "").strip()
    match = _TIME_RE.match(text)
    if not match:
        raise ShiftError("shift_time_invalid", "shift time must be HH:MM")
    hour = int(match.group(1))
    minute = int(match.group(2))
    if minute > 59:
        raise ShiftError("shift_time_invalid", "minute out of range")
    if hour == 24 and minute == 0 and end:
        return DAY
    if hour > 23:
        raise ShiftError("shift_time_invalid", "hour out of range")
    return hour * 60 + minute


def shift_segments(start_min: int, end_min: int) -> list[tuple[int, int]]:
    """把 ``[start, end)`` 展开成 00–24 内的 1~2 段（跨午夜拆两段）。"""
    if not (0 <= start_min < DAY):
        raise ShiftError("shift_time_invalid", "start out of range")
    if not (1 <= end_min <= DAY):
        raise ShiftError("shift_time_invalid", "end out of range")
    if start_min == end_min:
        raise ShiftError("shift_window_empty", "start equals end")
    if end_min > start_min:
        return [(start_min, end_min)]
    return [(start_min, DAY), (0, end_min)]


def windows_overlap(left: dict, right: dict) -> bool:
    """两个班次窗口在 00–24 上是否有交集；端点相邻不算重叠。"""
    for a_start, a_end in left["segments"]:
        for b_start, b_end in right["segments"]:
            if max(a_start, b_start) < min(a_end, b_end):
                return True
    return False


def normalize_shift(
    *,
    shift_id: Any = "",
    shift_start: Any = "",
    shift_end: Any = "",
    shift_label: Any = "",
    role_id: Any = "",
) -> dict:
    """补齐并校验班次字段，返回含 ``segments`` 的稳定结构。

    缺省规则：显式传了 start/end 但没 shift_id -> ``custom``；只有 role
    （历史数据）-> day/night；什么都没有 -> day。
    """
    sid = str(shift_id or "").strip()
    start_text = str(shift_start or "").strip()
    end_text = str(shift_end or "").strip()
    role = str(role_id or "").strip()
    if not sid:
        if start_text or end_text:
            sid = "custom"
        elif role in _ROLE_TO_SHIFT:
            sid = _ROLE_TO_SHIFT[role]
        else:
            # 缺省全日制：00:00–24:00，人设由 bot.persona 独立选择（默认小梦）。
            sid = "custom"
            start_text = "00:00"
            end_text = "24:00"
            shift_label = shift_label or "全日制"
    if sid in DEFAULT_SHIFTS:
        default = DEFAULT_SHIFTS[sid]
        start_text = start_text or default["shift_start"]
        end_text = end_text or default["shift_end"]
        label = str(shift_label or "").strip() or default["shift_label"]
    else:
        if not start_text or not end_text:
            raise ShiftError("shift_time_required", "custom shift needs start/end")
        label = str(shift_label or "").strip() or "自定义"
    start_min = parse_clock(start_text, end=False)
    # 00:00 作结束时间是常见的「到午夜」写法（如 16:00–00:00）；
    # 直接 parse 会得到 0 并触发 end out of range。这里按 24:00 处理，
    # start=00:00 的 0 点起始仍走正常路径，不会把整天空班变成 24 小时。
    if end_text.strip() in {"00:00", "0:00"} and start_min > 0:
        end_min = DAY
    else:
        end_min = parse_clock(end_text, end=True)
    segments = shift_segments(start_min, end_min)
    return {
        "shift_id": sid,
        "shift_start": "%02d:%02d" % divmod(start_min, 60)
        if start_min < DAY
        else "00:00",
        "shift_end": "24:00" if end_min == DAY else "%02d:%02d" % divmod(end_min, 60),
        "shift_label": label,
        "start_min": start_min,
        "end_min": end_min,
        "segments": segments,
        "role_id": _SHIFT_TO_ROLE.get(sid, role),
    }


def shift_from_row(row: dict) -> dict:
    """从 bots 行恢复班次；历史行没有 shift_id 时按 role/config 推断。"""
    cfg = row.get("config") or {}
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except (TypeError, ValueError):
            cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    role_id = str(cfg.get("role_id") or "")
    return normalize_shift(
        shift_id=row.get("shift_id") or "",
        shift_start=row.get("shift_start") or "",
        shift_end=row.get("shift_end") or "",
        shift_label=row.get("shift_label") or "",
        role_id=role_id,
    )


def is_active_at(shift: dict, now: datetime | None = None) -> bool:
    current = now or datetime.now()
    minute = current.hour * 60 + current.minute
    return any(start <= minute < end for start, end in shift["segments"])


def has_explicit_shift(row: dict) -> bool:
    """显式排班才按时间路由；历史/单 bot 没有标记时回退字段判断。

    v1.6 建号时没有传任何 shift 字段会写 ``shift_explicit=0``，按常开处理；
    显式传了 day/night 才写 1，才参与两班时间路由。
    """
    marker = (row or {}).get("shift_explicit")
    if marker is not None:
        return bool(int(marker))
    return any(
        str((row or {}).get(key) or "").strip()
        for key in ("shift_id", "shift_start", "shift_end")
    )


def bot_shift_state(row: dict, now: datetime | None = None) -> str:
    """``active`` / ``off_shift``；无显式班次的旧 bot 视为常开。"""
    if not has_explicit_shift(row):
        return "active"
    try:
        shift = shift_from_row(row)
    except ShiftError:
        return "off_shift"
    return "active" if is_active_at(shift, now) else "off_shift"


def select_active_bot(
    rows: list[dict], now: datetime | None = None
) -> tuple[dict | None, str]:
    """同账号多条 bot 中选当班者；返回 (代表 bot, active|off_shift)。

    没有当班 bot 时返回第一条作为“落库代表”，调用方必须按 ``off_shift``
    标记 skipped，不能把它当成回复者。
    """
    if not rows:
        return None, "off_shift"
    active = [row for row in rows if bot_shift_state(row, now) == "active"]
    if active:
        return active[0], "active"
    return rows[0], "off_shift"


def next_change_at(shift: dict, now: datetime | None = None) -> datetime:
    """严格晚于 now 的下一个班次起点/终点（本地时间）。"""
    current = (now or datetime.now()).replace(second=0, microsecond=0)
    boundaries = {shift["start_min"], shift["end_min"] % DAY}
    candidates: list[datetime] = []
    for minute in boundaries:
        candidate = current.replace(hour=minute // 60, minute=minute % 60)
        if candidate <= current:
            candidate += timedelta(days=1)
        candidates.append(candidate)
    return min(candidates)


def _bot_accounts(bot: dict) -> set[str]:
    cfg = bot.get("config") or {}
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except (TypeError, ValueError):
            cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    values = {
        str(cfg.get(key) or "").strip()
        for key in ("self_id", "uin", "app_id")
    }
    values.discard("")
    return values


def bots_for_account(bots: list[dict], account: str) -> list[dict]:
    target = str(account or "").strip()
    if not target:
        return []
    return [bot for bot in bots if target in _bot_accounts(bot)]


async def find_account_shift_conflict(
    ctx: Any,
    *,
    bot_id: str,
    config: dict | None,
    shift: dict,
    transport: str = "",
) -> dict | None:
    """返回 PRD 规定的 409 错误体；没有冲突返回 None。"""
    if not isinstance(config, dict):
        return None
    # 一个协议端可以挂多个机器人：QQ onebot 不再按账号做班次互斥。
    # 群消息由 OneBotAdapter 按 bot.config.groups 路由到对应机器人。
    if transport == "onebot":
        return None
    candidate = dict(config)
    candidate.setdefault("transport", transport)
    accounts = _bot_accounts({"config": candidate, "transport": transport})
    if not accounts:
        return None
    for item in await ctx.bots.list():
        if str(item.get("id") or "") == str(bot_id or ""):
            continue
        if not (_bot_accounts(item) & accounts):
            continue
        existing = shift_from_row(item)
        if existing["shift_id"] == shift["shift_id"]:
            return {
                "code": "account_shift_conflict",
                "account": sorted(accounts)[0],
                "shift_id": shift["shift_id"],
                "existing_bot": str(item.get("id") or ""),
            }
        if windows_overlap(existing, shift):
            return {
                "code": "shift_overlap",
                "account": sorted(accounts)[0],
                "shift_id": shift["shift_id"],
                "existing_bot": str(item.get("id") or ""),
            }
    return None


def coverage_for_account(bots: list[dict], account: str) -> dict:
    """账号级 00–24 覆盖、空档与重叠。"""
    target = str(account or "").strip()
    items = []
    for bot in bots_for_account(bots, target):
        shift = shift_from_row(bot)
        items.append(
            {
                "bot_id": str(bot.get("id") or ""),
                "name": str(bot.get("name") or ""),
                "shift_id": shift["shift_id"],
                "shift_start": shift["shift_start"],
                "shift_end": shift["shift_end"],
                "shift_label": shift["shift_label"],
                "segments": [[a, b] for a, b in shift["segments"]],
            }
        )

    overlaps: list[dict] = []
    for index, left in enumerate(items):
        for right in items[index + 1 :]:
            left_shift = {
                "segments": [tuple(seg) for seg in left["segments"]]
            }
            right_shift = {
                "segments": [tuple(seg) for seg in right["segments"]]
            }
            if windows_overlap(left_shift, right_shift):
                overlaps.append(
                    {
                        "left_bot": left["bot_id"],
                        "right_bot": right["bot_id"],
                        "shift_id": left["shift_id"],
                    }
                )

    points = sorted(
        {
            point
            for item in items
            for segment in item["segments"]
            for point in segment
        }
    )
    coverage: list[list[int]] = []
    # 用区间合并代替逐分钟扫描，保持返回结构稳定。
    spans = sorted(
        (int(seg[0]), int(seg[1]))
        for item in items
        for seg in item["segments"]
    )
    for start, end in spans:
        if coverage and start <= coverage[-1][1]:
            coverage[-1][1] = max(coverage[-1][1], end)
        else:
            coverage.append([start, end])

    gaps: list[list[int]] = []
    cursor = 0
    for start, end in coverage:
        if start > cursor:
            gaps.append([cursor, start])
        cursor = max(cursor, end)
    if cursor < DAY:
        gaps.append([cursor, DAY])

    return {
        "account": target,
        "items": items,
        "coverage": coverage,
        "gaps": gaps,
        "overlaps": overlaps,
        "minutes_covered": sum(end - start for start, end in coverage),
        "boundaries": points,
    }


@dataclass
class ShiftTickResult:
    changed: int
    activated: int
    deactivated: int
    skipped: int
    events: list[dict]


class BotShiftScheduler:
    """按 bot 固定班次启停；不触碰 persona / 记忆。"""

    def __init__(
        self,
        db: Database,
        writer: Writer,
        *,
        emit: Callable[[list[dict]], Awaitable[Any]] | None = None,
        now_fn: Callable[[], datetime] | None = None,
        interval: int = 60,
    ) -> None:
        self._db = db
        self._writer = writer
        self._emit = emit
        self._now_fn = now_fn or datetime.now
        self.interval = interval
        self._lock = asyncio.Lock()

    async def tick(self, now: datetime | None = None) -> ShiftTickResult:
        current = now or self._now_fn()
        changed = activated = deactivated = skipped = 0
        events: list[dict] = []
        async with self._lock:
            rows = await self._db.query(
                "SELECT id, name, platform, shift_id, shift_start, shift_end,"
                " shift_label, shift_active, config FROM bots"
                " ORDER BY created_at ASC, name ASC"
            )
            for row in rows:
                try:
                    shift = shift_from_row(row)
                except ShiftError:
                    skipped += 1
                    continue
                active = is_active_at(shift, current)
                previous = bool(int(row.get("shift_active") or 0))
                if active == previous:
                    continue
                await self._writer.sql(
                    "UPDATE bots SET shift_active = ?, updated_at = ? WHERE id = ?",
                    [1 if active else 0, now_ms(), row["id"]],
                )
                stamp = int(current.timestamp() * 1000)
                await self._write_state(
                    row["id"], shift, stamp, active=active
                )
                kind = "bot.shift.activate" if active else "bot.shift.deactivate"
                event = {
                    "ts": stamp,
                    "bot_id": row["id"],
                    "platform": row.get("platform") or "qq",
                    "kind": kind,
                    "session_id": None,
                    "trace_id": "",
                    "level": "info",
                    "payload": {
                        "shift_id": shift["shift_id"],
                        "shift_start": shift["shift_start"],
                        "shift_end": shift["shift_end"],
                        "shift_label": shift["shift_label"],
                        "active": active,
                    },
                }
                events.append(event)
                await self._audit(kind, row["id"], event["payload"], stamp)
                changed += 1
                if active:
                    activated += 1
                else:
                    deactivated += 1
            if events and self._emit is not None:
                try:
                    await self._emit(events)
                except Exception:
                    logger.warning("shift v2 event emit failed", exc_info=True)
        return ShiftTickResult(
            changed=changed,
            activated=activated,
            deactivated=deactivated,
            skipped=skipped,
            events=events,
        )

    async def _write_state(
        self, bot_id: str, shift: dict, stamp: int, *, active: bool
    ) -> None:
        try:
            await self._writer.sql(
                """
                INSERT INTO role_switch_state
                  (bot_id, last_role_id, last_shift_id, last_switch_ts)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(bot_id) DO UPDATE SET
                  last_role_id = excluded.last_role_id,
                  last_shift_id = excluded.last_shift_id,
                  last_switch_ts = excluded.last_switch_ts
                """,
                [bot_id, shift.get("role_id") or "", shift["shift_id"], stamp],
            )
        except Exception:
            logger.warning("shift v2 state write failed bot=%s", bot_id, exc_info=True)

    async def _audit(
        self, action: str, bot_id: str, payload: dict, stamp: int
    ) -> None:
        try:
            await self._writer.sql(
                "INSERT INTO audit_log (ts, actor, action, target, detail)"
                " VALUES (?, 'system', ?, ?, ?)",
                [stamp, action, bot_id, json.dumps(payload, ensure_ascii=False)],
            )
        except Exception:
            logger.warning("shift v2 audit write failed", exc_info=True)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("shift v2 tick failed")
            await asyncio.sleep(self.interval)
