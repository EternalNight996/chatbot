from __future__ import annotations

import asyncio
import logging
import random
import time

from ..db import Database
from ..ids import new_id, now_ms
from ..ingest import Ingest
from ..services.bots import BotService
from .base import Adapter

logger = logging.getLogger(__name__)

TEXTS = [
    "这个订单能改地址吗？",
    "退款大概多久到账？",
    "你们支持开发票吗",
    "刚刚的优惠券怎么用不了",
    "帮我查一下物流",
    "这个型号和上一代有什么区别？",
    "周末有人值班吗",
    "能不能批量采购",
    "我想投诉一下客服态度",
    "这个功能什么时候上线",
]
USERS = ["u_1024", "u_2048", "u_3072", "u_4096", "u_5120"]
MODELS = ["deepseek-chat", "gpt-4o-mini", "qwen-plus"]
TOOLS = ["web_search", "kb_lookup", "calculator"]
GROUPS = {
    "qq": ["小水的粉丝群", "售后 3 群", "新品内测群"],
    "wechat": ["客服 1 群", "老客户群", "会员群"],
    "wecom": ["企业服务群", "客户成功群"],
    "telegram": ["Community", "Support"],
    "discord": ["#general", "#help"],
}


class MockAdapter(Adapter):
    """Simulated platform runtime: generates traffic and executes commands."""

    name = "mock"

    def __init__(self, ingest: Ingest, db: Database, bots: BotService) -> None:
        self._ingest = ingest
        self._db = db
        self._bots = bots
        self._task: asyncio.Task | None = None
        self._bots_cache: list[dict] = []
        self._refreshed_at = 0
        self._recent: list[dict] = []
        self._paused = False

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="ccp-mock")

    async def stop(self) -> None:
        self._paused = True
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    # ------------------------------------------------------------- inbound
    async def _refresh_bots(self) -> None:
        now = now_ms()
        if now - self._refreshed_at < 20_000 and self._bots_cache:
            return
        self._bots_cache = await self._db.query(
            "SELECT id, name, platform, status, work_state FROM bots"
            " WHERE transport = 'mock' ORDER BY name"
        )
        self._refreshed_at = now

    async def _run(self) -> None:
        await asyncio.sleep(0.4)
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover - never kill the demo stream
                logger.exception("mock tick failed")
            await asyncio.sleep(random.uniform(0.7, 1.8))

    async def _tick(self) -> None:
        await self._refresh_bots()
        candidates = [
            b for b in self._bots_cache
            if b["status"] != "offline" and (b["work_state"] or "working") == "working"
        ]
        if not candidates:
            return
        bot = random.choice(candidates)
        trace_id = new_id("tr")
        session_id = f"{bot['platform']}:{random.randint(1000, 9999)}"
        group = random.choice(GROUPS.get(bot["platform"], ["默认群"]))
        user = random.choice(USERS)
        platform_msg_id = new_id("msg")
        ts = now_ms()

        if bot["status"] == "degraded" and random.random() < 0.12:
            await self._ingest.emit([
                self._event(bot, ts, "error.raised", session_id, trace_id, "error", {
                    "code": "upstream_timeout",
                    "message": "LLM provider timed out after 30s",
                    "retryable": True,
                })
            ])
            return

        text = random.choice(TEXTS)
        await self._ingest.emit([
            self._event(bot, ts, "message.received", session_id, trace_id, "info", {
                "text": text,
                "platform_msg_id": platform_msg_id,
                "user": {"id": user, "name": user.upper()},
                "chat": {"type": "group", "name": group},
            })
        ])
        self._remember(bot, session_id, platform_msg_id, user, text, ts)

        if random.random() < 0.75:
            await self._ingest.emit([
                self._event(bot, ts + random.randint(300, 1600), "llm.call.completed", session_id, trace_id, "info", {
                    "model": random.choice(MODELS),
                    "latency_ms": random.randint(620, 4200),
                    "tokens_in": random.randint(180, 900),
                    "tokens_out": random.randint(40, 320),
                })
            ])
        if random.random() < 0.2:
            await self._ingest.emit([
                self._event(bot, ts + random.randint(800, 2400), "tool.call.completed", session_id, trace_id, "info", {
                    "tool": random.choice(TOOLS),
                    "latency_ms": random.randint(80, 900),
                    "ok": True,
                })
            ])
        if random.random() < 0.14:
            await self._maybe_recall(bot, trace_id)

    def _remember(self, bot: dict, session_id: str, platform_msg_id: str, user: str, text: str, ts: int) -> None:
        self._recent.append({
            "bot": bot, "session_id": session_id, "platform_msg_id": platform_msg_id,
            "user": user, "text": text, "ts": ts,
        })
        cut = time.time() * 1000 - 120_000
        self._recent = [m for m in self._recent if m["ts"] >= cut][-40:]

    async def _maybe_recall(self, bot: dict, trace_id: str) -> None:
        older = [m for m in self._recent if m["bot"]["id"] == bot["id"] and now_ms() - m["ts"] > 2500]
        if not older:
            return
        target = random.choice(older)
        await self._ingest.emit([
            self._event(bot, now_ms(), "message.recalled", target["session_id"], trace_id, "warn", {
                "platform_msg_id": target["platform_msg_id"],
                "user": {"id": target["user"], "name": target["user"].upper()},
                "chat": {"type": "group"},
            })
        ])

    # ------------------------------------------------------------ commands
    async def invoke(self, action: str, bot: dict, args: dict, *, command_id: str | None = None) -> dict:
        await asyncio.sleep(random.uniform(0.35, 1.2))
        if action == "news.publish":
            headline = args.get("headline") or "今日新闻"
            sent = 0
            for group in random.sample(GROUPS.get(bot["platform"], ["默认群"]), k=min(2, len(GROUPS.get(bot["platform"], ["默认群"])))):
                text = f"【今日新闻】{headline}\n—— 来自 {bot['name']} 的推送"
                await self._emit_sent(bot, group, text, command_id, kind="news.publish")
                sent += 1
            return {"ok": True, "sent": sent, "headline": headline}

        if action == "message.send":
            text = args.get("text") or "（空消息）"
            group = random.choice(GROUPS.get(bot["platform"], ["默认群"]))
            await self._emit_sent(bot, group, text, command_id, kind="message.send")
            return {"ok": True, "sent": 1, "text": text, "chat": group}

        if action in {"bot.enable", "bot.disable"}:
            enabled = action == "bot.enable"
            await self._bots.set_work(bot["id"], enabled, source="command")
            return {"ok": True, "work_state": "working" if enabled else "paused"}

        if action == "persona.update":
            text = args.get("text") or ""
            result = await self._bots.set_persona(bot["id"], text, source="command")
            return {"ok": True, "revision": result["revision"]}

        if action == "antirevoke.toggle":
            enabled = bool(args.get("enabled", True))
            await self._bots.set_antirevoke(bot["id"], enabled)
            return {"ok": True, "antirevoke_enabled": enabled}

        if action == "bot.restart":
            await asyncio.sleep(0.4)
            return {"ok": True, "restarted": True}

        return {"ok": True, "action": action}

    async def _emit_sent(self, bot: dict, group: str, text: str, command_id: str | None, *, kind: str) -> None:
        await self._ingest.emit([
            self._event(bot, now_ms(), "message.sent", None, new_id("tr"), "info", {
                "text": text,
                "chat": {"type": "group", "name": group},
                "command_id": command_id,
                "intent": kind,
            })
        ])

    # --------------------------------------------------------------- util
    @staticmethod
    def _event(bot: dict, ts: int, kind: str, session_id: str | None, trace_id: str, level: str, payload: dict) -> dict:
        return {
            "ts": ts,
            "bot_id": bot["id"],
            "platform": bot["platform"],
            "kind": kind,
            "session_id": session_id,
            "trace_id": trace_id,
            "level": level,
            "payload": payload,
        }