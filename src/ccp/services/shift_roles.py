"""v1.1.1 三班倒：按本机时区定角色，换班时改昵称/群名片并发通知。

顺序固定：set_qq_profile → set_group_card（白名单每个群）→ 群消息。
- 真实边界 09:00 / 18:00 / 02:00 才通知；
- 启动时记录角色与当前不同（停机跨过换班点）补一条通知；同角色重启静默；全新库静默；
- role_switch_state 记录 last_role_id，重启/同角色不重复；
- 名称接口失败只记日志，仍继续群名片和通知。
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from ..db import Database
from ..ids import now_ms
from ..writer import Writer

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ShiftRole:
    role_id: str
    name: str
    nickname: str
    group_card: str
    persona: str
    shift_start: str
    shift_end: str
    shift_label: str
    notify: bool = True


SHIFT_ROLES: tuple[ShiftRole, ...] = (
    ShiftRole(
        role_id="xiaomeng",
        name="小梦",
        nickname="小梦",
        group_card="小梦",
        persona=(
            "你是小梦，23 岁的女生，刚毕业，上白班。好奇、嘴快、爱接技术梗，"
            "喜欢冰美式；不懂就说不懂，不装专家。不要编造线下经历，不要主动说自己是 AI；"
            "在群里像刚毕业的同事一样聊天。"
        ),
        shift_start="09:00",
        shift_end="18:00",
        shift_label="白班",
    ),
    ShiftRole(
        role_id="alan",
        name="阿岚",
        nickname="阿岚",
        group_card="阿岚",
        persona=(
            "你是阿岚，24 岁的女生，上晚班。说话慢一点、带点冷幽默，爱吐槽但不刻薄；"
            "懂前端和运维，喜欢冰美式和深夜写代码。不懂就说不懂，不装专家；"
            "不要编造线下经历，不要主动说自己是 AI。"
        ),
        shift_start="18:00",
        shift_end="02:00",
        shift_label="晚班",
    ),
    ShiftRole(
        role_id="xiaoye",
        name="小夜",
        nickname="小夜",
        group_card="小夜",
        persona=(
            "你是小夜，22 岁的女生，上夜班。声音轻、耐心，偶尔冒一句冷梗；"
            "喜欢热牛奶、ASMR 和折腾小工具。不懂就说不懂，不装专家；"
            "不要编造线下经历，不要主动说自己是 AI。"
        ),
        shift_start="02:00",
        shift_end="09:00",
        shift_label="夜班",
    ),
)

ROLE_BY_ID = {role.role_id: role for role in SHIFT_ROLES}


def role_for_time(now: datetime | None = None) -> ShiftRole:
    """09:00–18:00 小梦；18:00–02:00 阿岚；02:00–09:00 小夜。"""
    current = now or datetime.now()
    minutes = current.hour * 60 + current.minute
    if 9 * 60 <= minutes < 18 * 60:
        return ROLE_BY_ID["xiaomeng"]
    if minutes >= 18 * 60 or minutes < 2 * 60:
        return ROLE_BY_ID["alan"]
    return ROLE_BY_ID["xiaoye"]


def switch_text(role: ShiftRole) -> str:
    return f"换班了，我是{role.name}，{role.shift_label}到 {role.shift_end}。有事 @ 我。"


def next_boundary(now: datetime) -> datetime:
    """严格晚于 now 的下一个 02:00/09:00/18:00。"""
    base = now.replace(second=0, microsecond=0)
    candidates = [
        base.replace(hour=2, minute=0),
        base.replace(hour=9, minute=0),
        base.replace(hour=18, minute=0),
    ]
    candidates += [item + timedelta(days=1) for item in candidates if item <= base]
    return min(item for item in candidates if item > base)


class ShiftManager:
    def __init__(
        self,
        db: Database,
        writer: Writer,
        *,
        adapter_getter: Callable[[], object | None],
        bot_getter: Callable[[], Awaitable[dict | None]],
        settings,
        now_fn: Callable[[], datetime] | None = None,
        emit: Callable[[list[dict]], Awaitable[object]] | None = None,
    ) -> None:
        self._db = db
        self._writer = writer
        self._adapter_getter = adapter_getter
        self._bot_getter = bot_getter
        self._settings = settings
        self._now_fn = now_fn or datetime.now
        self._emit = emit
        self._bootstrapped = False
        self._current_role_id = role_for_time(self._now()).role_id
        self._manual_role_id: str | None = None
        self._manual_until: datetime | None = None
        self._lock = asyncio.Lock()

    def _now(self) -> datetime:
        return self._now_fn()

    def current_role_id(self) -> str:
        return self._current_role_id

    async def _read_state(self) -> dict:
        return await self._db.query_one(
            "SELECT last_role_id, last_switch_ts FROM role_switch_state WHERE id = 1"
        ) or {}

    async def _write_state(self, role_id: str, stamp: int) -> None:
        await self._writer.sql(
            """
            INSERT INTO role_switch_state (id, last_role_id, last_switch_ts)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              last_role_id = excluded.last_role_id,
              last_switch_ts = excluded.last_switch_ts
            """,
            [role_id, stamp],
        )

    @staticmethod
    def _groups(bot: dict) -> list[str]:
        cfg = (bot or {}).get("config") or {}
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except json.JSONDecodeError:
                cfg = {}
        raw = (cfg or {}).get("groups")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                raw = []
        if not isinstance(raw, (list, tuple)):
            return []
        out: list[str] = []
        for item in raw:
            text = str(item).strip()
            if text and text.lstrip("-").isdigit() and text not in out:
                out.append(text)
        return out

    def _self_id(self, bot: dict) -> str:
        cfg = (bot or {}).get("config") or {}
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except json.JSONDecodeError:
                cfg = {}
        for value in (
            (cfg or {}).get("self_id"),
            getattr(self._settings, "onebot_self_id", ""),
        ):
            text = str(value or "").strip()
            if text:
                return text
        return ""

    async def _role_meta(self, role: ShiftRole) -> dict:
        row = await self._db.query_one(
            "SELECT nickname, group_card, notify FROM personas WHERE role_id = ?",
            [role.role_id],
        ) or {}
        return {
            "nickname": str(row.get("nickname") or role.nickname),
            "group_card": str(row.get("group_card") or role.group_card),
            "notify": bool(row.get("notify", role.notify)),
        }

    async def tick(self) -> dict:
        """调度循环调用；第一次 tick 为启动静默。"""
        async with self._lock:
            now = self._now()
            role = role_for_time(now)
            if self._manual_role_id:
                if now < (self._manual_until or now):
                    if role.role_id != self._manual_role_id:
                        return {
                            "ok": True,
                            "changed": False,
                            "role_id": self._manual_role_id,
                            "reason": "manual_override",
                        }
                else:
                    self._manual_role_id = None
                    self._manual_until = None
            state = await self._read_state()
            last = str(state.get("last_role_id") or "")
            if last == role.role_id:
                self._current_role_id = role.role_id
                self._bootstrapped = True
                return {
                    "ok": True,
                    "changed": False,
                    "role_id": role.role_id,
                    "reason": "same_role",
                }
            # 记录里的角色与当前不同，说明换班发生在停机期间：补一条通知。
            # 全新库（没有记录）才静默，避免首次启动刷群。
            missed_handoff = bool(last) and last != role.role_id
            meta = await self._role_meta(role)
            notify = meta["notify"] and (self._bootstrapped or missed_handoff)
            result = await self._apply(
                role, now=now, notify=notify, silent=not notify, trigger="schedule"
            )
            if result.get("changed"):
                self._bootstrapped = True
            return result

    async def switch_to(self, role_id: str, *, notify: bool = True) -> dict:
        """管理 API 手动切换；notify=false 只改名/名片。"""
        role = ROLE_BY_ID.get(str(role_id or "").strip())
        if role is None:
            raise KeyError("role_not_found")
        async with self._lock:
            now = self._now()
            state = await self._read_state()
            last = str(state.get("last_role_id") or "")
            self._bootstrapped = True
            if last == role.role_id:
                self._current_role_id = role.role_id
                self._manual_role_id = role.role_id
                self._manual_until = next_boundary(now)
                return {
                    "ok": True,
                    "changed": False,
                    "role_id": role.role_id,
                    "reason": "same_role",
                }
            meta = await self._role_meta(role)
            result = await self._apply(
                role,
                now=now,
                notify=bool(notify) and meta["notify"],
                silent=not notify,
                trigger="manual",
            )
            if result.get("changed"):
                self._manual_role_id = role.role_id
                self._manual_until = next_boundary(now)
            return result

    async def _apply(
        self,
        role: ShiftRole,
        *,
        now: datetime,
        notify: bool,
        silent: bool,
        trigger: str,
    ) -> dict:
        bot = await self._bot_getter()
        if bot is None:
            logger.warning("shift switch skipped: no onebot bot")
            return {"ok": False, "changed": False, "reason": "no_bot"}
        adapter = self._adapter_getter()
        if adapter is None:
            logger.warning("shift switch skipped: no onebot adapter")
            return {"ok": False, "changed": False, "reason": "no_adapter"}

        groups = self._groups(bot)
        self_id = self._self_id(bot)
        meta = await self._role_meta(role)
        nickname = meta["nickname"]
        group_card = meta["group_card"]
        errors: list[str] = []
        profile_ok = False
        cards_ok = 0
        messages_sent = 0

        # a. 昵称；失败只记日志，不能阻断后续动作。
        try:
            await adapter.invoke("set_qq_profile", bot, {"nickname": nickname})
            profile_ok = True
        except Exception as exc:
            errors.append("set_qq_profile:" + type(exc).__name__)
            logger.warning("set_qq_profile failed: %s", exc)

        # b. 白名单群逐个换群名片。
        if not self_id or not self_id.lstrip("-").isdigit():
            errors.append("missing_self_id")
        else:
            for group in groups:
                try:
                    await adapter.invoke(
                        "set_group_card",
                        bot,
                        {"group_id": int(group), "user_id": int(self_id), "card": group_card},
                    )
                    cards_ok += 1
                except Exception as exc:
                    errors.append(f"set_group_card:{group}:{type(exc).__name__}")
                    logger.warning("set_group_card failed group=%s: %s", group, exc)

        # c. 通知；只发白名单群，且只在 notify=true 时发。
        text = switch_text(role)
        if notify:
            for group in groups:
                try:
                    await adapter.invoke(
                        "message.send",
                        bot,
                        {"session_id": f"qq:group:{group}", "text": text},
                    )
                    messages_sent += 1
                except Exception as exc:
                    errors.append(f"message.send:{group}:{type(exc).__name__}")
                    logger.warning("shift notice failed group=%s: %s", group, exc)

        stamp = int(now.timestamp() * 1000)
        await self._write_state(role.role_id, stamp)
        self._current_role_id = role.role_id
        result = {
            "ok": True,
            "changed": True,
            "role_id": role.role_id,
            "name": role.name,
            "nickname": nickname,
            "group_card": group_card,
            "notify": notify,
            "silent": silent,
            "trigger": trigger,
            "profile_ok": profile_ok,
            "cards_ok": cards_ok,
            "messages_sent": messages_sent,
            "groups": groups,
            "errors": errors,
            "text": text if notify else "",
            "last_switch_ts": stamp,
        }
        await self._emit_event(bot, role, result)
        return result

    async def _emit_event(self, bot: dict, role: ShiftRole, result: dict) -> None:
        if self._emit is None:
            return
        try:
            await self._emit(
                [
                    {
                        "ts": now_ms(),
                        "bot_id": bot.get("id"),
                        "platform": bot.get("platform") or "qq",
                        "kind": "role.switch",
                        "session_id": None,
                        "trace_id": "",
                        "level": "info" if result.get("ok") else "warn",
                        "payload": {
                            "role_id": role.role_id,
                            "notify": result.get("notify"),
                            "silent": result.get("silent"),
                            "trigger": result.get("trigger"),
                            "profile_ok": result.get("profile_ok"),
                            "cards_ok": result.get("cards_ok"),
                            "messages_sent": result.get("messages_sent"),
                            "groups": result.get("groups"),
                            "errors": result.get("errors"),
                        },
                    }
                ]
            )
        except Exception:
            logger.debug("role.switch event emit failed", exc_info=True)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("shift tick failed")
            await asyncio.sleep(60)
