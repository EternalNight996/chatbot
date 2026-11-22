"""v1.1.2 四班倒：按本机时区定角色，换班时改昵称/群名片/群公告并发通知。

顺序固定：set_qq_profile → set_group_card（白名单每个群）
→ _send_group_notice（每群）→ _get_group_notice 读回逐字比对 → 群消息（每群）。

- 边界 06:00 / 12:00 / 18:00 / 00:00；只有真实边界才通知；
- 启动时记录角色与当前不同（含首次启动）补昵称/名片/公告/通知；同角色重启静默；
- role_switch_state 记录 last_role_id，重启/同角色不重复；
- notify=false 只改昵称/名片，不写公告、不发消息；
- 名称接口失败只记日志，仍继续群名片、公告和通知；
- 公告写入失败或读回不一致时 notice_ok=false，但不阻断群消息。
"""
from __future__ import annotations

import asyncio
import html
import httpx
import json
import logging
import re
import textwrap
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from ..db import Database
from ..ids import now_ms
from ..writer import Writer
from .personas_v112 import FINAL_PERSONAS

logger = logging.getLogger(__name__)

SHIFT_ROLE_IDS: tuple[str, ...] = ("xiaozao", "xiaolv", "xiaomeng", "xiaofen")

SWITCH_TEXTS: dict[str, str] = {
    "xiaozao": "换班，我是小早，早班06:00-12:00，抽塔罗、看星盘、陪你聊。有事@我。",
    "xiaolv": "换班，我是小绿，中班12:00-18:00，解卦、排盘、答疑。有事@我。",
    "xiaomeng": "换班，我是小梦，晚班18:00-24:00，陪聊、接技术梗、记群里的事。有事@我。",
    "xiaofen": "换班，我是小粉，夜班00:00-06:00，夜里陪你说话。有事@我。",
}

NOTICE_TEXTS: dict[str, str] = {
    "xiaozao": textwrap.dedent(
        """\
        【当前班次】小早 · 早班 06:00–12:00
        职责：抽塔罗、看星盘、给现实建议，陪早起的人说话。
        风格：轻、慢、带点狡黠；牌面说话，最后给一句能做的事。
        下一班：小绿 12:00 接班。"""
    ),
    "xiaolv": textwrap.dedent(
        """\
        【当前班次】小绿 · 中班 12:00–18:00
        职责：解卦、排八字、看流年，回答群里的问题。
        风格：江湖先生，先看相再排盘，断语留余地，信不信在你。
        下一班：小梦 18:00 接班。"""
    ),
    "xiaomeng": textwrap.dedent(
        """\
        【当前班次】小梦 · 晚班 18:00–24:00
        职责：陪聊、接技术梗、答疑，记住群里的人和事。
        风格：深夜电台，慢一点、软一点；先接情绪，再给一句能做的事。
        下一班：小粉 00:00 接班。"""
    ),
    "xiaofen": textwrap.dedent(
        """\
        【当前班次】小粉 · 夜班 00:00–06:00
        职责：夜里陪聊、接住情绪，记住你说过的事。
        风格：深夜电台，慢一点、软一点；群里点到为止，私聊按你的程度走。
        下一班：小早 06:00 接班。"""
    ),
}

# 交班消息必须 <=50 字符，且必须介绍班次与职责；在导入时就失败，避免带病上线。
for _role_id, _text in SWITCH_TEXTS.items():
    assert len(_text) <= 50, f"switch_text too long ({len(_text)}): {_role_id}"
    assert "换班" in _text and "班" in _text, f"switch_text missing shift intro: {_role_id}"
for _role_id in SHIFT_ROLE_IDS:
    assert FINAL_PERSONAS.get(_role_id), f"missing final persona: {_role_id}"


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
    switch_message: str
    notice: str
    notify: bool = True


SHIFT_ROLES: tuple[ShiftRole, ...] = (
    ShiftRole(
        role_id="xiaozao",
        name="小早",
        nickname="小早",
        group_card="小早",
        persona=FINAL_PERSONAS["xiaozao"],
        shift_start="06:00",
        shift_end="12:00",
        shift_label="早班",
        switch_message=SWITCH_TEXTS["xiaozao"],
        notice=NOTICE_TEXTS["xiaozao"],
    ),
    ShiftRole(
        role_id="xiaolv",
        name="小绿",
        nickname="小绿",
        group_card="小绿",
        persona=FINAL_PERSONAS["xiaolv"],
        shift_start="12:00",
        shift_end="18:00",
        shift_label="中班",
        switch_message=SWITCH_TEXTS["xiaolv"],
        notice=NOTICE_TEXTS["xiaolv"],
    ),
    ShiftRole(
        role_id="xiaomeng",
        name="小梦",
        nickname="小梦",
        group_card="小梦",
        persona=FINAL_PERSONAS["xiaomeng"],
        shift_start="18:00",
        shift_end="24:00",
        shift_label="晚班",
        switch_message=SWITCH_TEXTS["xiaomeng"],
        notice=NOTICE_TEXTS["xiaomeng"],
    ),
    ShiftRole(
        role_id="xiaofen",
        name="小粉",
        nickname="小粉",
        group_card="小粉",
        persona=FINAL_PERSONAS["xiaofen"],
        shift_start="00:00",
        shift_end="06:00",
        shift_label="夜班",
        switch_message=SWITCH_TEXTS["xiaofen"],
        notice=NOTICE_TEXTS["xiaofen"],
    ),
)

ROLE_BY_ID = {role.role_id: role for role in SHIFT_ROLES}


def role_for_time(now: datetime | None = None) -> ShiftRole:
    """06:00–12:00 小早；12:00–18:00 小绿；18:00–24:00 小梦；00:00–06:00 小粉。"""
    current = now or datetime.now()
    minutes = current.hour * 60 + current.minute
    if 6 * 60 <= minutes < 12 * 60:
        return ROLE_BY_ID["xiaozao"]
    if 12 * 60 <= minutes < 18 * 60:
        return ROLE_BY_ID["xiaolv"]
    if 18 * 60 <= minutes < 24 * 60:
        return ROLE_BY_ID["xiaomeng"]
    return ROLE_BY_ID["xiaofen"]


def switch_text(role: ShiftRole) -> str:
    text = role.switch_message
    if len(text) > 50:
        raise ValueError(f"switch_text_too_long:{len(text)}")
    return text


def shift_duty(role: ShiftRole) -> str:
    """从班次公告里取「职责：」一行，供值班页展示。"""
    for raw in str(getattr(role, "notice", "") or "").splitlines():
        line = raw.strip()
        if line.startswith("职责："):
            return line[3:].strip()
    return ""


def next_shift(now: datetime | None = None) -> tuple[ShiftRole, datetime]:
    """严格晚于 now 的下一个班次起点；同一天/跨天都按真实边界算。"""
    current = now or datetime.now()
    best: tuple[ShiftRole, datetime] | None = None
    for role in SHIFT_ROLES:
        try:
            hour, minute = (int(part) for part in role.shift_start.split(":", 1))
        except (TypeError, ValueError):
            continue
        candidate = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= current:
            candidate += timedelta(days=1)
        if best is None or candidate < best[1]:
            best = (role, candidate)
    if best is None:  # 配置完整时不会发生，保留兜底避免 API 500
        return role_for_time(current), current
    return best


def notice_text(role: ShiftRole) -> str:
    return role.notice


def next_boundary(now: datetime) -> datetime:
    """严格晚于 now 的下一个 00:00/06:00/12:00/18:00。"""
    base = now.replace(second=0, microsecond=0)
    candidates = [
        base.replace(hour=0, minute=0),
        base.replace(hour=6, minute=0),
        base.replace(hour=12, minute=0),
        base.replace(hour=18, minute=0),
    ]
    candidates += [item + timedelta(days=1) for item in candidates if item <= base]
    return min(item for item in candidates if item > base)


def _text_from_node(node: Any) -> str:
    """从 OneBot notice 结构里取出正文；兼容 content / message.text / 消息段数组。"""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        for key in ("content", "text"):
            value = node.get(key)
            if isinstance(value, str):
                return value
        message = node.get("message")
        if message is not None:
            return _text_from_node(message)
        return ""
    if isinstance(node, list):
        return "".join(_text_from_node(item) for item in node)
    return ""


def normalize_notice_text(text: Any) -> str:
    """把协议端 HTML 实体正文还原成可比较的纯文本。"""
    value = html.unescape(str(text or ""))
    value = value.replace("\xa0", " ")
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    return value


def _notice_sort_key(item: dict) -> tuple:
    """按 publish_time 降序；notice_id 只做安全 tie-break（int/str 都不崩）。"""
    try:
        published = int(item.get("publish_time") or 0)
    except (TypeError, ValueError):
        published = 0
    raw = str(item.get("notice_id") or "")
    try:
        # SnowLuma 是 32 位十六进制字符串；纯数字也按十六进制解析，仍保持单调。
        notice_id: tuple = (0, int(raw, 16))
    except (TypeError, ValueError):
        notice_id = (1, raw)
    return (published, notice_id)


def notice_content_of(response: Any) -> str:
    """解析 _get_group_notice 的回执，返回最新一条公告正文（已归一化）。"""
    data = response
    if isinstance(data, dict) and "data" in data:
        data = data.get("data")
    if isinstance(data, list):
        items = [item for item in data if isinstance(item, dict)]
        if not items:
            return ""
        latest = max(items, key=_notice_sort_key)
        return normalize_notice_text(_text_from_node(latest))
    if isinstance(data, dict):
        for key in ("notice", "latest"):
            if key in data:
                return normalize_notice_text(_text_from_node(data[key]))
        for key in ("notices", "items", "data"):
            if key in data and data[key] is not data:
                return notice_content_of(data[key])
        return normalize_notice_text(_text_from_node(data))
    return normalize_notice_text(_text_from_node(data))


_SENSITIVE_TOPIC_WORDS = (
    "性癖", "性欲", "裸", "约炮", "开房", "隐私",
    "密码", "账号", "身份证", "银行卡", "手机号",
    "住址", "门牌", "转账", "借钱",
)


def summarize_shift_messages(rows: list[dict]) -> dict:
    """从换班窗口的消息里提炼「回了多少条 / 聊了什么」，供同事动态使用。"""
    replies = 0
    topics: list[str] = []
    for row in rows:
        role = str(row.get("role") or "")
        if role == "assistant":
            replies += 1
            continue
        if role != "user":
            continue
        text = re.sub(r"\[CQ:[^\]]+\]", " ", str(row.get("content") or ""))
        text = re.sub(r"@\S+\s*", "", text).replace("\n", " ").strip()
        if len(text) < 4:
            continue
        if any(word in text for word in _SENSITIVE_TOPIC_WORDS):
            continue
        snippet = text[:14]
        if snippet in topics:
            continue
        topics.append(snippet)
        if len(topics) >= 3:
            break
    return {"replies": replies, "topics": topics}


def clean_shift_summary(text: str) -> str:
    """把模型摘要压成一句话；过长或含敏感词就丢弃。"""
    value = " ".join(str(text or "").replace("\n", " ").split())
    if not value or len(value) > 120:
        return ""
    if any(word in value for word in _SENSITIVE_TOPIC_WORDS):
        return ""
    return value


def build_shift_summary_prompt(role: ShiftRole, rows: list[dict]) -> str:
    lines = []
    for row in reversed(rows[:40]):
        who = "群友" if str(row.get("role") or "") == "user" else role.name
        text = re.sub(r"\[CQ:[^\]]+\]", " ", str(row.get("content") or "")).replace("\n", " ").strip()
        if text:
            lines.append(who + "：" + text[:60])
    head = (
        "这是" + role.name + "（" + role.shift_label + " " + role.shift_start + "–" + role.shift_end
        + "）值班期间的群聊片段。用一句中文、40 字内概括这一班做了什么："
        + "帮谁处理了什么、拒了什么。只输出这句话，不要解释。\n\n"
    )
    return head + "\n".join(lines[-30:])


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
        """调度循环调用；第一次 tick 也会补当前班次的公告与通知。"""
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
            # 角色与记录不同（含首次启动）都要通知；同角色 tick 已在上方返回。
            if last:
                try:
                    await self._journal_shift(
                        last,
                        int(state.get("last_switch_ts") or 0),
                        int(now.timestamp() * 1000),
                    )
                except Exception:
                    logger.warning("shift journal failed", exc_info=True)
            meta = await self._role_meta(role)
            notify = meta["notify"]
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
            notify_enabled = bool(notify) and meta["notify"]
            result = await self._apply(
                role,
                now=now,
                notify=notify_enabled,
                silent=not notify_enabled,
                trigger="manual",
            )
            if result.get("changed"):
                self._manual_role_id = role.role_id
                self._manual_until = next_boundary(now)
            return result

    async def _llm_shift_summary(self, role: ShiftRole, rows: list[dict]) -> str:
        """换班时用一次小模型把上一班压成一句话；任何失败返回空字符串，由调用方回退到片段。"""
        try:
            base = str(getattr(self._settings, "llm_base", "") or "").rstrip("/")
            model = str(getattr(self._settings, "llm_model", "") or "")
            keys = getattr(self._settings, "provider_keys", {}) or {}
            provider = str(getattr(self._settings, "llm_provider", "") or "")
            key = str(keys.get(provider) or getattr(self._settings, "llm_key", "") or "")
            if not (base and model and key and rows):
                return ""
            prompt = build_shift_summary_prompt(role, rows)
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    base + "/chat/completions",
                    headers={"Authorization": "Bearer " + key},
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.3,
                        "max_tokens": 120,
                    },
                )
            data = resp.json()
            text = str(data["choices"][0]["message"]["content"] or "")
            return clean_shift_summary(text)
        except Exception:
            logger.warning("shift llm summary failed", exc_info=True)
            return ""

    async def _journal_shift(self, role_id: str, since_ms: int, until_ms: int) -> None:
        """换班时写两条：同事动态（共享）+ 本班日记（只给同一角色下次上班看）。"""
        role = ROLE_BY_ID.get(role_id)
        if role is None or since_ms <= 0 or until_ms <= since_ms + 60_000:
            return
        rows = await self._db.query(
            "SELECT role, content FROM messages WHERE ts >= ? AND ts < ? ORDER BY ts DESC LIMIT 80",
            [since_ms, until_ms],
        )
        summary = summarize_shift_messages(rows)
        if not summary["replies"] and not summary["topics"]:
            return
        fact_key = "shift.%s.%d" % (role_id, since_ms)
        exists = await self._db.query_one("SELECT id FROM group_facts WHERE fact_key = ?", [fact_key])
        if exists:
            return
        bot = await self._bot_getter()
        groups = self._groups(bot or {})
        group_id = groups[0] if groups else ""
        digest = await self._llm_shift_summary(role, rows)
        if digest:
            fact = "%s（%s %s–%s）：%s" % (
                role.name, role.shift_label, role.shift_start, role.shift_end, digest,
            )
        else:
            fact = "%s（%s %s–%s）值班回了 %d 条" % (
                role.name,
                role.shift_label,
                role.shift_start,
                role.shift_end,
                summary["replies"],
            )
            if summary["topics"]:
                fact += "，聊到" + "、".join("「%s」" % item for item in summary["topics"])
        await self._writer.sql(
            "INSERT INTO group_facts (group_id, fact, fact_key, tags_json, confidence, created_at, last_hit_at)"
            " VALUES (?,?,?,?,?,?,?)",
            [group_id, fact, fact_key, '["班次"]', 0.9, until_ms, until_ms],
        )
        diary_key = "diary.%s.%d" % (role_id, since_ms)
        if not await self._db.query_one("SELECT id FROM group_facts WHERE fact_key = ?", [diary_key]):
            await self._writer.sql(
                "INSERT INTO group_facts (group_id, fact, fact_key, tags_json, confidence, created_at, last_hit_at)"
                " VALUES (?,?,?,?,?,?,?)",
                [group_id, fact, diary_key, '["班次日记"]', 0.9, until_ms, until_ms],
            )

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
        warnings: list[str] = []
        profile_ok = False
        profile_readback = ""
        cards_ok = 0
        notices_sent = 0
        notices_readback_ok = 0
        notice_readback: list[dict] = []
        messages_sent = 0

        # a. 昵称：SnowLuma 2.4.2 可能返回 ok 但实际空操作，必须读回；
        # 读回不一致只记 warning，不进 errors、不阻断换班。
        try:
            await adapter.invoke("set_qq_profile", bot, {"nickname": nickname})
        except Exception as exc:
            errors.append("set_qq_profile:" + type(exc).__name__)
            logger.warning("set_qq_profile failed: %s", exc)
        else:
            try:
                login = await adapter.invoke("get_login_info", bot, {})
                data = login.get("data") if isinstance(login, dict) else {}
                profile_readback = str((data or {}).get("nickname") or "")
            except Exception as exc:
                warnings.append("profile_readback:error:" + type(exc).__name__)
                logger.warning("get_login_info failed: %s", exc)
            profile_ok = bool(profile_readback) and profile_readback == nickname
            if not profile_ok:
                warnings.append(f"profile_readback:{profile_readback}!={nickname}")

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

        # c. 公告：先写，再用 _get_group_notice 读回逐字比对；失败不阻断群消息。
        notice_body = notice_text(role)
        expected_notice = normalize_notice_text(notice_body)
        if notify:
            for group in groups:
                try:
                    await adapter.invoke(
                        "_send_group_notice",
                        bot,
                        {
                            "group_id": int(group),
                            "content": notice_body,
                            "type": 1,
                            "pinned": 1,
                        },
                    )
                    notices_sent += 1
                except Exception as exc:
                    errors.append(f"_send_group_notice:{group}:{type(exc).__name__}")
                    logger.warning("group notice failed group=%s: %s", group, exc)
                    notice_readback.append(
                        {
                            "group_id": group,
                            "expected": expected_notice,
                            "actual": "",
                            "raw": {},
                            "equal": False,
                        }
                    )
                    continue
                raw: dict = {}
                try:
                    response = await adapter.invoke(
                        "_get_group_notice", bot, {"group_id": int(group)}
                    )
                    raw = response if isinstance(response, dict) else {}
                    actual = notice_content_of(response)
                except Exception as exc:
                    errors.append(f"_get_group_notice:{group}:{type(exc).__name__}")
                    logger.warning("group notice readback failed group=%s: %s", group, exc)
                    actual = ""
                equal = actual == expected_notice
                if equal:
                    notices_readback_ok += 1
                else:
                    errors.append(f"_get_group_notice:{group}:mismatch")
                    logger.warning(
                        "group notice readback mismatch group=%s expected=%r actual=%r",
                        group,
                        expected_notice,
                        actual,
                    )
                notice_readback.append(
                    {
                        "group_id": group,
                        "expected": expected_notice,
                        "actual": actual,
                        "raw": raw,
                        "equal": equal,
                    }
                )

        # d. 通知；只发白名单群，且只在 notify=true 时发。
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

        notice_ok: bool | None
        if not notify:
            notice_ok = None
        else:
            notice_ok = bool(groups) and notices_sent == len(groups) and notices_readback_ok == len(groups)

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
            "profile_readback": profile_readback,
            "warnings": warnings,
            "cards_ok": cards_ok,
            "notices_sent": notices_sent,
            "notices_readback_ok": notices_readback_ok,
            "notice_ok": notice_ok,
            "notice_readback_ok": notice_ok,
            "notice_readback": notice_readback,
            "messages_sent": messages_sent,
            "groups": groups,
            "errors": errors,
            "text": text if notify else "",
            "notice_text": notice_body if notify else "",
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
                            "profile_readback": result.get("profile_readback"),
                            "warnings": result.get("warnings"),
                            "cards_ok": result.get("cards_ok"),
                            "notices_sent": result.get("notices_sent"),
                            "notices_readback_ok": result.get("notices_readback_ok"),
                            "notice_ok": result.get("notice_ok"),
                            "notice_readback_ok": result.get("notice_readback_ok"),
                            "notice_readback": result.get("notice_readback"),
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
