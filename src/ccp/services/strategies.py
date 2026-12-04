"""对话策略：被动 / 主动，统一参数与判定。"""
from __future__ import annotations

import json
import logging
import random
import re
import time
from pathlib import Path

logger = logging.getLogger(__name__)

PRESETS = [
    {
        "id": "quiet", "name": "静默", "kind": "passive",
        "desc": "不回复，只记录。适合观察期或外包群。",
        "cooldown_s": 0, "prob": 0.0, "hourly_cap": 0, "daily_cap": 0,
        "active_hours": "", "trigger": "never",
    },
    {
        "id": "mention", "name": "被动 @ 回复", "kind": "passive",
        "desc": "只有 @ 机器人或私聊才回。",
        "cooldown_s": 8, "prob": 1.0, "hourly_cap": 60, "daily_cap": 500,
        "active_hours": "", "trigger": "mention",
    },
    {
        "id": "open", "name": "全量回复", "kind": "passive",
        "desc": "群里任何消息都回（容易刷屏）。",
        "cooldown_s": 8, "prob": 1.0, "hourly_cap": 60, "daily_cap": 500,
        "active_hours": "", "trigger": "any",
    },
    {
        "id": "faq", "name": "主动答疑", "kind": "proactive",
        "desc": "识别提问且把握较大才接，不抢别人的 @。",
        "cooldown_s": 30, "prob": 1.0, "hourly_cap": 5, "daily_cap": 30,
        "active_hours": "8-23", "trigger": "question",
    },
    {
        "id": "ambient", "name": "值班活跃", "kind": "proactive",
        "desc": "低概率自然接话，活跃气氛。",
        "cooldown_s": 600, "prob": 0.05, "hourly_cap": 3, "daily_cap": 20,
        "active_hours": "9-23", "trigger": "ambient",
    },
    {
        "id": "companion", "name": "陪聊+答疑", "kind": "proactive",
        "desc": "陪聊+答疑",
        "cooldown_s": 150, "prob": 0.5, "hourly_cap": 5, "daily_cap": 30,
        "active_hours": "8-23", "trigger": "ambient",
    },
    {
        "id": "burst", "name": "连回两条后冷却", "kind": "proactive",
        "desc": "非 @ / 非喊昵称时最多连回两条，随后进入冷却，冷却内不再接话。",
        "cooldown_s": 0, "prob": 1.0, "hourly_cap": 60, "daily_cap": 500,
        "active_hours": "", "trigger": "any",
    },
    {
        "id": "unlimited", "name": "无限制陪聊（土豪）", "kind": "proactive",
        "desc": "只要判断是提问就接，不限额、不冷却",
        "cooldown_s": 0, "prob": 1.0, "hourly_cap": 0, "daily_cap": 0,
        "active_hours": "", "trigger": "question",
    },
]

QUESTION_RE = re.compile(r"[?？]|怎么|如何|为什么|为啥|能不能|可不可以|是不是|有没有|求|请问|帮我|报错|出错|怎么弄|咋|哪里|哪个|多少")

# 纯 CQ 媒体：整条消息只有图片/语音/视频/表情/文件/JSON/XML 片段，没有文字。
CQ_MEDIA_RE = re.compile(
    r"^\s*(?:\[CQ:(?:image|record|video|face|mface|file|json|xml)(?:,[^\]]*)?\]\s*)+$",
    re.I,
)

# 陪聊防连回：同一人连续 3 条且上一轮已回过，10 分钟内不再主动接此人。
COMPANION_MUTE_SECONDS = 600.0

# 夜间（23:00–08:00）只允许被动 @，主动答疑/活跃一律关闭。
NIGHT_START_HOUR = 23
NIGHT_END_HOUR = 8


def is_night(now: float | None = None) -> bool:
    hour = time.localtime(now or time.time()).tm_hour
    return hour >= NIGHT_START_HOUR or hour < NIGHT_END_HOUR


def event_group_id(event: dict) -> str:
    session_id = str(event.get("session_id") or "")
    if session_id.startswith("qq:group:"):
        return session_id.rsplit(":", 1)[-1]
    if session_id.startswith("feishu:chat:"):
        # 飞书渠道事件只把 oc_ 群 id 放在 session_id 里；payload.chat.name
        # 是展示名（当前也是 oc_ id），不是可靠的结构字段。群回复门禁
        # 必须从 session 取，否则授权群会被判成 group_not_allowed。
        return session_id.split(":", 2)[2]
    chat = (event.get("payload") or {}).get("chat") or {}
    if chat.get("type") == "group":
        return str(chat.get("id") or chat.get("group_id") or "")
    return ""


def group_allowed(policy: dict | None, event: dict) -> bool:
    """群授权是硬控制：只有 group_channels 里启用且绑定本 bot 的群才回复。

    `policy` 由 GroupRegistry.policy(bot_id, group_id) 返回；None 一律拒绝。
    私聊不经过这里。
    """
    if not policy or not policy.get("enabled"):
        return False
    group_id = event_group_id(event)
    return bool(group_id) and str(policy.get("group_id") or group_id) == group_id



class StrategyStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._overrides: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._overrides = {str(k): dict(v) for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            self._overrides = {}

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._overrides, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            logger.debug("save strategies failed", exc_info=True)

    def list(self) -> list[dict]:
        out = []
        for p in PRESETS:
            item = dict(p)
            item.update(self._overrides.get(p["id"], {}))
            out.append(item)
        return out

    def get(self, sid: str) -> dict | None:
        return next((s for s in self.list() if s["id"] == sid), None)

    def update(self, sid: str, values: dict) -> dict | None:
        preset = next((p for p in PRESETS if p["id"] == sid), None)
        if preset is None:
            return None
        allowed = {"cooldown_s", "prob", "hourly_cap", "daily_cap", "active_hours", "desc"}
        patch = {k: v for k, v in values.items() if k in allowed}
        self._overrides.setdefault(sid, {}).update(patch)
        self._save()
        item = dict(preset)
        item.update(self._overrides[sid])
        return item


def is_question(text: str) -> bool:
    return bool(QUESTION_RE.search(text or ""))


def is_bot_sender(payload: dict | None) -> bool:
    data = payload or {}
    user = data.get("user") or {}
    return bool(data.get("is_bot") or user.get("is_bot"))


def in_hours(spec: str, now: float | None = None) -> bool:
    if not spec:
        return True
    try:
        start_s, end_s = spec.split("-", 1)
        start, end = int(start_s), int(end_s)
    except ValueError:
        return True
    hour = time.localtime(now or time.time()).tm_hour
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end


class CompanionTracker:
    """进程内的陪聊短期记忆：连续发言、最近一次被回复、连回静默。

    只保存在内存，不落库、不跨进程；重启后清零是可接受的。
    """

    def __init__(self) -> None:
        self._last_sender: dict[str, str] = {}
        self._streak: dict[str, int] = {}
        self._last_reply: dict[str, float] = {}
        self._muted_until: dict[str, float] = {}

    @staticmethod
    def _key(session_id: str, user_id: str) -> str:
        return "%s:%s" % (session_id or "", user_id or "")

    def observe(self, session_id: str, user_id: str, now: float) -> int:
        """记录一条入站消息，返回该用户在当前会话的连续发言条数。"""
        session = str(session_id or "")
        uid = str(user_id or "")
        if not uid:
            return 0
        key = self._key(session, uid)
        previous = self._last_sender.get(session)
        self._streak[key] = self._streak.get(key, 0) + 1 if previous == uid else 1
        self._last_sender[session] = uid
        return self._streak[key]

    def note_reply(self, session_id: str, user_id: str, now: float) -> None:
        """记录本轮已经回复了该用户。"""
        uid = str(user_id or "")
        if uid:
            self._last_reply[self._key(str(session_id or ""), uid)] = now

    def should_mute(self, session_id: str, user_id: str, now: float) -> bool:
        """连续 3 条且上一轮已回复过 → 静默该用户 10 分钟。"""
        uid = str(user_id or "")
        if not uid:
            return False
        key = self._key(str(session_id or ""), uid)
        if self._muted_until.get(key, 0.0) > now:
            return True
        last_reply = self._last_reply.get(key)
        if (
            self._streak.get(key, 0) >= 3
            and last_reply is not None
            and now - last_reply <= COMPANION_MUTE_SECONDS
        ):
            self._muted_until[key] = now + COMPANION_MUTE_SECONDS
            self._streak[key] = 0
            return True
        return False


class RateLimiter:
    def __init__(self) -> None:
        self._marks: dict[str, list[float]] = {}
        self.companion = CompanionTracker()

    def allow(
        self,
        key: str,
        hourly_cap: int,
        daily_cap: int,
        cooldown_s: float,
        *,
        now: float | None = None,
    ) -> bool:
        stamp = time.time() if now is None else float(now)
        marks = [t for t in self._marks.get(key, []) if stamp - t < 86400]
        if cooldown_s and marks and stamp - marks[-1] < cooldown_s:
            return False
        if hourly_cap and sum(1 for t in marks if stamp - t < 3600) >= hourly_cap:
            return False
        if daily_cap and len(marks) >= daily_cap:
            return False
        self._marks[key] = marks
        return True

    def mark(self, key: str, *, now: float | None = None) -> None:
        self._marks.setdefault(key, []).append(time.time() if now is None else float(now))


_UNSET = object()


def legacy_decide_policy(bot: dict, event: dict) -> dict | None:
    """decide() 直调方的迁移桥：只读旧 config.groups，不进入生产回复链路。"""
    cfg = bot.get("config") or {}
    raw = cfg.get("groups")
    if not isinstance(raw, (list, tuple)):
        return None
    gid = event_group_id(event)
    if not gid or gid not in {str(item) for item in raw}:
        return None
    return {
        "group_id": gid,
        "bot_id": str(bot.get("id") or ""),
        "enabled": True,
        "proactive_enabled": True,
        "hourly_cap": int(cfg.get("hourly_cap") or 5),
        "daily_cap": int(cfg.get("daily_cap") or 30),
        "recruit_enabled": bool(cfg.get("recruit_enabled", False)),
    }


def bot_preset(store: "StrategyStore", sid: str, cfg: dict) -> dict | None:
    """单机器人策略微调：preset < bot.config.strategy_overrides[sid]。

    只允许覆盖数值/时段字段，不允许新增策略 id 或改 trigger。
    """
    item = store.get(sid)
    if item is None:
        return None
    raw = (cfg or {}).get("strategy_overrides")
    overrides = raw.get(sid) if isinstance(raw, dict) else None
    if not isinstance(overrides, dict):
        return item
    allowed = {"cooldown_s", "prob", "hourly_cap", "daily_cap", "active_hours", "desc"}
    merged = dict(item)
    for key in allowed:
        if key in overrides:
            merged[key] = overrides[key]
    return merged


def decide(*, bot: dict, event: dict, text: str, is_group: bool, at_me: bool,
           mentions: list, store: StrategyStore, limiter: RateLimiter,
           fallback_mention: bool = True, group_policy=_UNSET,
           now: float | None = None) -> tuple[bool, str]:
    """返回 (是否回复, 命中的策略 id)。

    group_policy 来自 group_channels：群授权、单群主动开关、单群小时/日上限
    都在这里生效。显式传 None 表示未授权；不传时只给旧测试/直调方走迁移桥。
    """
    if is_group and group_policy is _UNSET:
        group_policy = legacy_decide_policy(bot, event)
    cfg = bot.get("config") or {}
    passive_id = str(cfg.get("strategy_passive") or ("mention" if fallback_mention else "open"))
    proactive_id = str(cfg.get("strategy_proactive") or "off")
    passive = bot_preset(store, passive_id, cfg) or store.get("mention")
    session_id = event.get("session_id") or ""
    now = time.time() if now is None else float(now)
    group_id = event_group_id(event)

    from .roles import in_duty

    if is_group:
        if not group_allowed(group_policy, event):
            return False, "group_not_allowed"
        if group_policy is not None and not group_policy.get("proactive_enabled") and not at_me:
            return False, "group_proactive_off"
        if proactive_id == "unlimited" and is_question(text):
            payload = event.get("payload") or {}
            if is_bot_sender(payload):
                return False, "unlimited"
            return True, "unlimited"
    if not in_duty(cfg.get("duty"), now):
        return False, "duty_off"

    if not is_group:
        if passive and passive["id"] != "quiet" and in_hours(passive.get("active_hours", ""), now):
            return True, passive["id"]
        return False, "quiet"

    # 群聊：被 @ 或全量；被动回复同样受冷却/小时/日上限约束。
    if at_me and passive and passive["id"] in ("mention", "open"):
        if in_hours(passive.get("active_hours", ""), now):
            key = "p:" + session_id
            if limiter.allow(key, passive.get("hourly_cap", 60), passive.get("daily_cap", 500),
                             passive.get("cooldown_s", 8), now=now):
                limiter.mark(key, now=now)
                return True, passive["id"]
        return False, passive["id"]
    if passive and passive["id"] == "open" and in_hours(passive.get("active_hours", ""), now):
        if limiter.allow("p:" + session_id, passive.get("hourly_cap", 60), passive.get("daily_cap", 500), passive.get("cooldown_s", 8), now=now):
            limiter.mark("p:" + session_id, now=now)
            return True, passive["id"]

    # 以下只可能是主动策略；夜间硬关闭，不受配置影响。
    if is_night(now):
        return False, "night_proactive_off"

    proactive = bot_preset(store, proactive_id, cfg)
    if not proactive or proactive["id"] == "off":
        return False, "off"
    if is_group and group_policy is not None:
        cap_hourly = int(group_policy.get("hourly_cap", proactive.get("hourly_cap", 5)) or 0)
        cap_daily = int(group_policy.get("daily_cap", proactive.get("daily_cap", 30)) or 0)
    else:
        cap_hourly = int(proactive.get("hourly_cap", 5) or 0)
        cap_daily = int(proactive.get("daily_cap", 30) or 0)
    if not in_hours(proactive.get("active_hours", ""), now):
        return False, proactive["id"]
    if proactive["id"] == "companion":
        payload = event.get("payload") or {}
        user = payload.get("user") or {}
        uid = str(user.get("id") or payload.get("user_id") or "")
        bot_ids = {str(x) for x in (cfg.get("bot_ids") or [])}
        # 1) bot 消息不接，避免两个机器人互相刷屏。
        if is_bot_sender(payload) or (uid and uid in bot_ids):
            return False, proactive["id"]
        stripped = str(text or "").strip()
        # 2) 命令式消息交给命令处理器，不陪聊。
        if stripped.startswith(("/", "!")):
            return False, proactive["id"]
        # 3) 纯图片/语音/视频/表情/文件等 CQ 媒体不接。
        if CQ_MEDIA_RE.match(stripped):
            return False, proactive["id"]
        # 4) @ 了别人就不抢话；@ 自己会走前面的被动必回分支。
        if mentions and not at_me:
            return False, proactive["id"]

        tracker = getattr(limiter, "companion", None)
        if tracker is None:
            tracker = CompanionTracker()
            limiter.companion = tracker
        if uid:
            tracker.observe(session_id, uid, now)
            if tracker.should_mute(session_id, uid, now):
                return False, proactive["id"]

        # 5) 提问走独立通道，不受陪聊冷却影响。
        if is_question(text):
            key = "compq:" + session_id
            if not limiter.allow(key, 8, 50, 15, now=now):
                return False, proactive["id"]
            limiter.mark(key, now=now)
            if uid:
                tracker.note_reply(session_id, uid, now)
            return True, proactive["id"]

        # 6) 普通闲聊：概率 + 150s/小时/日上限，与 ambient 共用 "amb:" 通道。
        if random.random() > float(proactive.get("prob", 0.5)):
            return False, proactive["id"]
        key = "amb:" + session_id
        if not limiter.allow(
            key,
            cap_hourly or 6,
            cap_daily or 40,
            proactive.get("cooldown_s", 150),
            now=now,
        ):
            return False, proactive["id"]
        limiter.mark(key, now=now)
        if uid:
            tracker.note_reply(session_id, uid, now)
        return True, proactive["id"]

    if proactive["id"] == "burst":
        if mentions and not at_me:
            return False, proactive["id"]
        key = "burst:" + session_id
        if not limiter.allow(key, cap_hourly or 60, cap_daily or 500, 1, now=now):
            return False, proactive["id"]
        limiter.mark(key, now=now)
        return True, proactive["id"]
    if proactive["id"] == "faq":
        if not is_question(text):
            return False, proactive["id"]
        if mentions and not at_me:
            return False, proactive["id"]
        if random.random() > float(proactive.get("prob", 1.0)):
            return False, proactive["id"]
        key = "faq:" + session_id
        if not limiter.allow(key, cap_hourly, cap_daily, proactive.get("cooldown_s", 30), now=now):
            return False, proactive["id"]
        limiter.mark(key, now=now)
        return True, proactive["id"]
    if proactive["id"] == "ambient":
        if random.random() > float(proactive.get("prob", 0.05)):
            return False, proactive["id"]
        key = "amb:" + session_id
        if not limiter.allow(key, cap_hourly or 3, cap_daily or 20, proactive.get("cooldown_s", 600), now=now):
            return False, proactive["id"]
        limiter.mark(key, now=now)
        return True, proactive["id"]
    return False, proactive["id"]