"""冷场开话题：群里安静到阈值后，由小梦主动接一句。

设计目标是「有人味、但不刷屏」：
- 只在 companion 策略、working、白名单群、08:00–23:00 生效；
- 群静默 ≥ 25 分钟才有资格，发完按 1–2 小时随机窗等下一次；
- 上一次主动没人接，退避 4–10 小时，再一次 8–20、12–24 小时；
- 同一群每天最多 3 条，连续 3 次没人接就停到有人说话为止；
- 有 LLM 就用最近聊天生成，失败回落到句池；两条都要求像人、不像群发。
"""
from __future__ import annotations

import json
import logging
import random
import time
from pathlib import Path

from .humanize import sanitize_opener
from .strategies import in_hours, is_night

logger = logging.getLogger(__name__)

DEFAULT_CONFIG = {
    "enabled": True,
    "silence_min": 25,
    "daily_cap": 3,
    "min_gap_min": 60,
    "max_gap_min": 120,
    "active_hours": "8-23",
    "bot_busy_s": 120,
}

# LLM 不可用时的兜底句池：只聊具体的小事，不发群问候、不编事实。
TOPIC_POOL = [
    "刚翻到之前收藏的一篇讲 RAG 的文章，越看越觉得落地比 demo 难。",
    "你们最近有在折腾什么新工具吗，我这几天有点选择困难。",
    "突然想到，群里的项目要是让新人接手，最难的是哪一块。",
    "今天试了下让模型直接改老代码，补全挺猛，读上下文还是差点意思。",
    "有没有人用过那种一接就能跑的本地向量库，想找个不折腾的。",
    "刚看到有人说「日志比 debugger 好用」，我一半同意一半不同意。",
    "前端这边最近是不是又出新东西了，我有点跟不上节奏。",
    "想给一个小服务加监控，Prometheus 和直接打日志，你们会怎么选。",
    "发现一个规律：项目前期写得越快，后期补测试越狠。",
    "你们写脚本会先写测试，还是先跑通再说。",
    "最近在想要不要把小项目的部署全换成容器，又觉得有点重。",
    "有没有那种「用完就回不去」的命令行工具，推荐一个。",
    "刚踩了个编码的坑，Windows 下 UTF-8 还是能让人怀疑人生。",
    "如果只能保留一个效率工具，你们留哪个。",
    "今天翻旧代码，发现三个月前的自己写得比现在清楚，有点受打击。",
    "群里的项目现在最缺的是功能还是文档，我猜是后者。",
    "看到一个说法：AI 时代最值钱的是能把问题讲清楚，不是会写代码。",
    "你们平时怎么记零碎的想法，笔记软件还是直接丢群里。",
    "最近在试把重复的运维动作脚本化，感觉比加机器有用。",
    "有没有人研究过小模型做分类，效果和成本比大模型划算吗。",
    "突然好奇，大家下班后还会看技术东西吗，还是完全切走。",
    "刚把一个接口的超时从 5 秒调到 30 秒，世界安静了。",
    "你们觉得代码 review 最该盯的是什么，命名、边界还是测试。",
    "最近老看到 MCP，实际用起来最顺手的是哪类工具。",
    "有个小问题一直没想明白：为什么很多项目文档最后都变成 README 里塞一切。",
    "你们会为了一个不确定的需求先做原型，还是先问清楚。",
    "刚整理硬盘，发现一堆下了一半的教程，人果然高估自己。",
    "如果要给新人讲这个群在做什么，一句话你会怎么说。",
    "今天最浪费时间的事是调一个拼写错误，你们最近踩了什么坑。",
    "感觉群里最近有点安静，是都在忙，还是天冷了都不想动。",
]


def load_config(data_dir: Path) -> dict:
    """读取 data/companion.json，缺省用内置值；文件坏了也不影响启动。"""
    cfg = dict(DEFAULT_CONFIG)
    path = Path(data_dir) / "companion.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key in cfg:
                if key in raw:
                    cfg[key] = raw[key]
    except (OSError, ValueError):
        pass
    return cfg


def gap_seconds(unanswered: int, cfg: dict, rng: random.Random | None = None) -> int:
    """按「上一次有没有人接」算下一次的最小间隔。"""
    rng = rng or random
    if unanswered <= 0:
        lo, hi = int(cfg["min_gap_min"]), int(cfg["max_gap_min"])
    elif unanswered == 1:
        lo, hi = 240, 600
    elif unanswered == 2:
        lo, hi = 480, 1200
    else:
        lo, hi = 720, 1440
    if hi < lo:
        hi = lo
    return rng.randint(lo, hi) * 60


def sent_today(sent: list, now: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    day = time.strftime("%Y-%m-%d", time.localtime(stamp))
    total = 0
    for item in sent or []:
        try:
            if time.strftime("%Y-%m-%d", time.localtime(float(item))) == day:
                total += 1
        except (TypeError, ValueError):
            continue
    return total


def idle_decision(
    *,
    now: float,
    last_human: float,
    last_bot: float,
    state: dict,
    cfg: dict,
    sent_count: int,
    rng: random.Random | None = None,
) -> tuple[bool, str, int]:
    """返回 (能不能发, 原因, 上一次主动是否没人接)。"""
    if not cfg.get("enabled", True):
        return False, "disabled", 0
    if not last_human:
        return False, "no_history", 0
    if now - last_human < int(cfg["silence_min"]) * 60:
        return False, "not_silent", 0
    if int(sent_count) >= int(cfg["daily_cap"]):
        return False, "daily_cap", 0
    if is_night(now):
        return False, "night", 0
    if not in_hours(str(cfg.get("active_hours") or ""), now):
        return False, "outside_hours", 0
    if last_bot and now - last_bot < int(cfg.get("bot_busy_s", 120)):
        return False, "bot_busy", 0

    last_sent = float(state.get("last_sent_at") or 0)
    answered = bool(last_sent and last_human > last_sent)
    unanswered = 0 if answered else (int(state.get("unanswered") or 0) + 1 if last_sent else 0)
    if unanswered >= 3:
        return False, "backoff_exhausted", unanswered
    if last_sent:
        gap = gap_seconds(unanswered, cfg, rng)
        if now - last_sent < gap:
            return False, "gap", unanswered
    return True, "ok", unanswered


class CompanionState:
    """每个群一条短期状态，落 data/companion-state.json；重启不丢。"""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._data: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            self._data = {}

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self._path)
        except OSError:
            logger.debug("save companion state failed", exc_info=True)

    def get(self, session_id: str) -> dict:
        return dict(self._data.get(session_id) or {})

    def put(self, session_id: str, value: dict) -> None:
        sent = [int(x) for x in (value.get("sent") or []) if str(x).isdigit()]
        cutoff = time.time() - 7 * 86400
        value = dict(value)
        value["sent"] = [x for x in sent if x >= cutoff][-20:]
        value["recent_topics"] = list(value.get("recent_topics") or [])[-8:]
        self._data[session_id] = value
        self._save()


def pick_topic(avoid: list[str], rng: random.Random | None = None) -> str:
    rng = rng or random
    blocked = {str(x) for x in avoid or []}
    pool = [item for item in TOPIC_POOL if item not in blocked]
    return rng.choice(pool or TOPIC_POOL)


class CompanionIdle:
    def __init__(
        self,
        *,
        ai,
        db,
        bots,
        settings,
        send,
        emit,
        rng: random.Random | None = None,
        now_fn=time.time,
    ) -> None:
        self._ai = ai
        self._db = db
        self._bots = bots
        self._settings = settings
        self._send = send
        self._emit = emit
        self._rng = rng or random.Random()
        self._now = now_fn
        self._state = CompanionState(Path(settings.data_dir) / "companion-state.json")

    async def _last_ts(self, bot_id: str, session_id: str, role: str) -> float:
        row = await self._db.query_one(
            "SELECT MAX(ts) AS ts FROM messages WHERE bot_id = ? AND session_id = ? AND role = ?",
            [bot_id, session_id, role],
        )
        try:
            return float((row or {}).get("ts") or 0) / 1000.0
        except (TypeError, ValueError):
            return 0.0

    async def _recent(self, bot_id: str, session_id: str, limit: int = 10) -> list[str]:
        rows = await self._db.query(
            "SELECT role, content FROM messages WHERE bot_id = ? AND session_id = ?"
            " ORDER BY ts DESC LIMIT ?",
            [bot_id, session_id, limit],
        )
        out: list[str] = []
        for row in reversed(rows):
            text = str(row.get("content") or "").strip()
            if text:
                out.append(("小梦：" if row.get("role") == "assistant" else "群友：") + text[:80])
        return out

    async def tick(self) -> None:
        cfg = load_config(Path(self._settings.data_dir))
        if not cfg.get("enabled", True) or self._ai is None or not getattr(self._ai, "enabled", False):
            return
        bots = await self._bots.list()
        for bot in bots:
            if bot.get("transport") != "onebot" or bot.get("work_state") == "paused":
                continue
            config = bot.get("config") or {}
            if str(config.get("strategy_proactive") or "") != "companion":
                continue
            groups = [str(g) for g in (config.get("groups") or []) if str(g)]
            for group_id in groups:
                session_id = f"qq:group:{group_id}"
                try:
                    await self._maybe_send(bot, session_id, cfg)
                except Exception:
                    logger.debug("companion idle tick failed: %s", session_id, exc_info=True)

    async def _maybe_send(self, bot: dict, session_id: str, cfg: dict) -> None:
        now = float(self._now())
        last_human = await self._last_ts(bot["id"], session_id, "user")
        last_bot = await self._last_ts(bot["id"], session_id, "assistant")
        state = self._state.get(session_id)
        count = sent_today(state.get("sent") or [], now)
        allowed, reason, unanswered = idle_decision(
            now=now,
            last_human=last_human,
            last_bot=last_bot,
            state=state,
            cfg=cfg,
            sent_count=count,
            rng=self._rng,
        )
        if not allowed:
            logger.debug("companion idle skip %s: %s", session_id, reason)
            return

        recent = await self._recent(bot["id"], session_id)
        avoid = list(state.get("recent_topics") or [])
        text = ""
        try:
            text = await self._ai.generate_idle_topic(
                bot,
                session_id=session_id,
                recent=recent,
                idle_min=int((now - last_human) / 60),
                avoid=avoid,
            )
        except Exception:
            logger.exception("idle topic generation failed")
        text = sanitize_opener(text) or pick_topic(avoid, self._rng)

        parts = [text]
        for index, part in enumerate(parts):
            await self._send(bot, session_id, part)
            if index < len(parts) - 1:
                await self._wait()

        await self._emit(
            [
                {
                    "ts": int(now * 1000),
                    "bot_id": bot["id"],
                    "platform": bot.get("platform") or "qq",
                    "kind": "proactive.sent",
                    "session_id": session_id,
                    "level": "info",
                    "payload": {
                        "source": "idle",
                        "text": text[:120],
                        "idle_min": int((now - last_human) / 60),
                        "unanswered": unanswered,
                    },
                }
            ]
        )
        sent = list(state.get("sent") or []) + [int(now)]
        topics = list(state.get("recent_topics") or []) + [text]
        self._state.put(
            session_id,
            {
                "last_sent_at": now,
                "unanswered": unanswered,
                "sent": sent,
                "recent_topics": topics,
            },
        )

    async def _wait(self) -> None:
        import asyncio

        await asyncio.sleep(0.8 + self._rng.random() * 0.7)
