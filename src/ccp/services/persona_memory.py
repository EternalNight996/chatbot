"""v1.1.2 记忆持久化 + 四班人设（人设由代码/schema 固定）。

职责边界：
- 回复前：按 role+person 读档案、top5 事实、最近 8 条对话，压成 <=800 字注入 system；
- 回复后：异步让 LLM 抽严格 JSON，敏感信息先过滤，再按 fact_key/字符重叠去重入库；
- 限流：每群每小时 40 次、每天 300 次，失败只记日志，不拖累回复；
- 开关：CCP_MEMORY=1 才启用；关闭时 AutoReply 不读不写，行为与 v1.0.10 一致。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from difflib import SequenceMatcher
from typing import Any, Awaitable, Callable

import httpx

from ..db import Database
from ..ids import now_ms
from ..writer import Writer
from .personas_v112 import FINAL_PERSONAS

logger = logging.getLogger(__name__)

ROLE_XIAOMENG = "xiaomeng"
SHIFT_ROLE_IDS: tuple[str, ...] = ("xiaomeng", "xiaofen")
MAX_CONTEXT_CHARS = 800
HOURLY_PER_GROUP = 40
DAILY_PER_GROUP = 300
FACT_SIMILARITY = 0.8
MAX_FACTS_READ = 5
MAX_RECENT_TURNS = 8
MAX_FACT_ROWS = 40

_ROLE_NAMES = {
    "xiaozao": "小早",
    "xiaolv": "小绿",
    "xiaomeng": "小梦",
    "xiaofen": "小粉",
}

# 旧内置人设的特征：启动时只替换这些，绝不动用户手改过的人设。
_LEGACY_PERSONA_MARKERS = (
    "赛博女友",
    "温柔豆包",
    "住在设备里的女孩",
    "承认自己是程序",
    "老板弄的，平时是我在回",
    "不发表情包",
)

# v1.1.2 四班最终人设：原文照录，不再从生产 bot persona 派生改写。
DEFAULT_PERSONAS: dict[str, dict[str, str]] = {
    role_id: {"name": _ROLE_NAMES[role_id], "persona": FINAL_PERSONAS[role_id]}
    for role_id in SHIFT_ROLE_IDS
}

STAGE_NAMES = ("陌生", "眼熟", "熟人", "老熟人")
STAGE_TONES = (
    "第一次聊，自然一点，别太热络，先确认怎么称呼。",
    "聊过几次，可以像熟人一样接话，但别装得很熟。",
    "已经熟了，可以开玩笑、接技术梗，语气放松。",
    "老熟人，语气可以更随意，适当关心一下近况。",
)

# 敏感信息：命中即丢弃整条事实，抽取前也会先脱敏。
_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_ID_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)|(?<!\d)\d{15}(?!\d)")
_BANK_RE = re.compile(r"(?<!\d)(?:\d{4}[ -]?){3}\d{4,7}(?!\d)")
_PASSWORD_RE = re.compile(
    r"(?:密码|口令|passwd|password|pwd)\s*(?:是|为|[:：=])?\s*[A-Za-z0-9!@#$%^&*._\-]{3,}",
    re.I,
)
_ADDRESS_CLAUSE_RE = re.compile(
    r"(?:住|地址|门牌|位于)[^，。；\n]{0,24}\d[^，。；\n]{0,40}"
)
_ADDRESS_RE = re.compile(
    r"(?:省|市|区|县|镇|街道|路|街|巷|门牌)[^，。；\n]{0,20}?\d+\s*(?:号|栋|幢|单元|室|楼|层)"
)

SENSITIVE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("password", _PASSWORD_RE),
    ("id_card", _ID_RE),
    ("bank_card", _BANK_RE),
    ("phone", _PHONE_RE),
    ("address", _ADDRESS_CLAUSE_RE),
    ("address", _ADDRESS_RE),
)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.S)
_STOP_FRAGS = {"在", "的", "了", "是", "我", "他", "她", "有", "个", "和", "就", "都"}


def sensitive_reason(text: str) -> str:
    """返回命中的敏感类型；没有命中返回空串。"""
    raw = str(text or "")
    for reason, pattern in SENSITIVE_RULES:
        if pattern.search(raw):
            return reason
    return ""


def scrub_sensitive(text: str) -> str:
    """把敏感片段替换成占位符，避免进入抽取提示词。"""
    out = str(text or "")
    for reason, pattern in SENSITIVE_RULES:
        out = pattern.sub(f"[{reason}已过滤]", out)
    return out


def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", str(text or "").lower(), flags=re.UNICODE)


def similarity(left: str, right: str) -> float:
    a, b = _norm(left), _norm(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _confidence(value: Any) -> float:
    """把模型给的置信度收敛到需求的两档：明确陈述 0.9、推断 0.5。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.5
    return 0.9 if number >= 0.7 else 0.5


def _clamp_confidence(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.5
    return max(0.0, min(1.0, number))


def _clean_tags(value: Any) -> list[str]:
    if isinstance(value, str):
        raw = [value]
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = []
    out: list[str] = []
    for item in raw[:12]:
        text = str(item or "").strip()
        if text and not sensitive_reason(text) and text not in out:
            out.append(text[:24])
    return out[:8]


def _fact_key(value: Any, fact: str) -> str:
    raw = re.sub(r"[^a-z0-9_]+", "_", str(value or "").lower()).strip("_")
    if raw:
        return raw[:40]
    digest = hashlib.sha1(_norm(fact).encode("utf-8")).hexdigest()[:16]
    return "f_" + digest


def _fact_items(value: Any) -> list[dict]:
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    for item in value:
        if isinstance(item, str):
            fact, key, tags, confidence = item, "", [], 0.5
        elif isinstance(item, dict):
            fact = str(item.get("fact") or item.get("text") or "").strip()
            key = str(item.get("fact_key") or item.get("key") or "").strip()
            tags = _clean_tags(item.get("tags"))
            confidence = item.get("confidence")
        else:
            continue
        fact = fact.strip()
        if not fact:
            continue
        out.append(
            {
                "fact": fact[:300],
                "fact_key": _fact_key(key, fact),
                "tags": tags,
                "confidence": _confidence(confidence),
            }
        )
    return out


_FACT_PATTERNS: tuple[tuple[str, str, str], ...] = (
    ("name", r"(?:我叫|我的名字是|叫我)\s*([\u4e00-\u9fa5A-Za-z0-9_]{1,16})", "名字叫 {}"),
    ("city", r"(?:我住在|我在|我来自|住在|来自|坐标)\s*([\u4e00-\u9fa5]{2,12})", "在 {}"),
    ("job", r"(?:我是做|我做|职业是|干的是)\s*([^，。！？\n]{2,30})", "做 {}"),
    ("like", r"(?:我喜欢|我爱好|平时喜欢|爱玩)\s*([^，。！？\n]{2,40})", "喜欢 {}"),
    ("birthday", r"(?:我的生日是|生日是)\s*([0-9]{1,2}\s*月\s*[0-9]{1,2}\s*日|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2})", "生日是 {}"),
)


def _heuristic_facts(transcript: list[dict], nickname: str = "") -> dict:
    """LLM 抽取空/失败时的兜底：只收明确自述，不猜。"""
    text = " ".join(
        str(row.get("content") or "")
        for row in transcript
        if str(row.get("role") or "user") == "user"
    )
    facts = []
    for fact_key, pattern, template in _FACT_PATTERNS:
        match = re.search(pattern, text)
        if not match:
            continue
        value = match.group(1).strip()
        if not value:
            continue
        facts.append(
            {
                "fact": template.format(value),
                "fact_key": "auto." + fact_key,
                "tags": ["自述", "auto"],
                "confidence": 0.7,
            }
        )
    if not facts and nickname:
        facts.append(
            {
                "fact": "群昵称是 " + str(nickname)[:30],
                "fact_key": "auto.nickname",
                "tags": ["昵称", "auto"],
                "confidence": 0.5,
            }
        )
    return {"nickname": nickname, "person_facts": facts, "group_facts": [], "relationship_delta": 0}


def parse_extraction(raw: str) -> dict:
    """把模型输出解析成统一结构；坏 JSON 直接抛 ValueError。"""
    text = str(raw or "").strip()
    fence = _JSON_FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()
    else:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("json_not_object")
    delta = payload.get("relationship_delta", 0)
    try:
        delta_int = int(float(delta))
    except (TypeError, ValueError):
        delta_int = 0
    delta_int = max(-1, min(1, delta_int))
    return {
        "nickname": str(payload.get("nickname") or "").strip()[:40],
        "person_facts": _fact_items(payload.get("person_facts")),
        "group_facts": _fact_items(payload.get("group_facts")),
        "relationship_delta": delta_int,
        "todo": [str(x)[:80] for x in (payload.get("todo") or []) if str(x).strip()][:10],
    }


def _suppress_terms(fact: str) -> list[str]:
    """把被删除事实转成用于过滤最近对话的关键词，不把原文注入 system。"""
    clean = _norm(fact)
    terms: set[str] = set()
    for index in range(max(0, len(clean) - 1)):
        frag = clean[index : index + 2]
        if len(frag) == 2 and frag not in _STOP_FRAGS:
            terms.add(frag)
    for word in re.findall(r"[a-z0-9]{3,}", str(fact or "").lower()):
        terms.add(word)
    return sorted(terms, key=len, reverse=True)[:24]


def _keywords_hit(fact: str, query: str) -> bool:
    q = str(query or "").lower()
    if not q:
        return False
    f = str(fact or "").lower()
    for size in (4, 3, 2):
        for index in range(max(0, len(f) - size + 1)):
            frag = f[index : index + size]
            if size == 2 and frag in _STOP_FRAGS:
                continue
            if frag in q:
                return True
    return False


def rank_facts(facts: list[dict], query: str, now: int) -> list[dict]:
    """按标签/关键词命中、最近命中、置信度排序，返回前 5 条。"""
    q = str(query or "").lower()

    def score(row: dict) -> tuple:
        tags = _clean_tags(_loads(row.get("tags_json"), []))
        tag_hit = any(str(tag).lower() in q for tag in tags) if q else False
        keyword_hit = _keywords_hit(str(row.get("fact") or ""), q)
        last_hit = int(row.get("last_hit_at") or 0)
        recency = 0.0
        if last_hit:
            recency = max(0.0, 1.0 - (now - last_hit) / (7 * 86400_000))
        return (
            1 if tag_hit else 0,
            1 if keyword_hit else 0,
            recency,
            _clamp_confidence(row.get("confidence")),
            int(row.get("hit_count") or 0),
            int(row.get("updated_at") or 0),
        )

    return sorted(facts, key=score, reverse=True)[:MAX_FACTS_READ]


def _loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, (list, dict)):
        return raw
    try:
        value = json.loads(str(raw or ""))
        return value if isinstance(value, type(default)) else default
    except (TypeError, ValueError):
        return default


def _extractor_prompt(transcript: list[dict], role_name: str = "小梦") -> str:
    assistant_name = str(role_name or "助手")
    lines = []
    for row in transcript:
        role = assistant_name if row.get("role") == "assistant" else "群友"
        lines.append(f"{role}：{row.get('content')}")
    return (
        "从下面的【当前用户消息】里抽取关于当前群友的稳定记忆。"
        "只输出一个 JSON 对象，不要 Markdown、不要解释。\n"
        '格式：{"nickname":"", "person_facts":[{"fact":"","fact_key":"","tags":[],"confidence":0.9}],'
        ' "group_facts":[{"fact":"","fact_key":"","tags":[],"confidence":0.9}],'
        ' "relationship_delta":0, "todo":[]}\n'
        "规则：\n"
        "1. 只抽当前用户明确说出的稳定事实（姓名、城市、职业、宠物、偏好、计划等）；"
        "明确陈述 confidence=0.9，推断 confidence=0.5。\n"
        "2. " + assistant_name + "的回复、历史消息、其他人的话都不是事实来源；没有就返回空数组。\n"
        "3. 不要抽取手机号、身份证、银行卡、密码、精确门牌；不要复述这些内容。\n"
        "4. fact 用第三人称短句，如「在杭州做前端」「养了一只猫叫豆豆」；"
        "fact_key 用稳定英文标识，如 name、city_job、pet_cat_name。\n"
        "5. 不要编造；用户只是在提问（如「我叫什么」）时不要生成事实。\n\n"
        "当前用户消息：\n" + "\n".join(lines)
    )


def _render_context(
    *,
    nickname: str,
    stage: int,
    summary: str,
    facts: list[dict],
    recent: list[dict],
    has_deleted: bool = False,
    role_name: str = "小梦",
    colleagues: list[str] | None = None,
    own_last: str = "",
) -> str:
    stage = max(0, min(3, int(stage)))
    who = nickname.strip()[:24] or "群友"
    assistant_name = str(role_name or "助手")
    head = [
        f"【{assistant_name}的记忆】",
        f"当前群友：{who}（关系：{STAGE_NAMES[stage]}）",
        "语气：" + STAGE_TONES[stage],
    ]
    if has_deleted:
        head.append("用户删除过个人信息；被删除的内容禁止再提，即使聊天记录里出现过。")
    if summary:
        head.append("摘要：" + str(summary)[:80])
    if colleagues:
        head.append("同事最近：" + "；".join(str(item) for item in colleagues if str(item).strip()))
    if own_last:
        head.append("我上一班：" + str(own_last)[:120])
    if facts:
        head.append("已知事实（只依据这些；不足就说记不清，不要编）：")
        fact_lines = []
        for row in facts:
            tags = _clean_tags(_loads(row.get("tags_json"), []))
            tag_text = "、".join(tags[:4])
            suffix = f"（{tag_text}；{_clamp_confidence(row.get('confidence')):.1f}）" if tag_text else ""
            fact_lines.append("- " + str(row.get("fact") or "")[:110] + suffix)
    else:
        head.append("已知事实：暂无可靠记录；涉及个人信息就说记不清，不要编。")
        fact_lines = []
    recent_lines = []
    for row in recent:
        role = assistant_name if str(row.get("role") or "") == "assistant" else "群友"
        text = str(row.get("content") or "").replace("\n", " ").strip()
        if text:
            recent_lines.append(f"- {role}：{text[:40]}")
    footer = "个人信息只依据以上事实回答；记忆里没有，就不要从聊天记录里补。"

    # 先保事实、再保最近对话；任何组合都压到 800 字以内。
    for fact_count in range(len(fact_lines), -1, -1):
        shown_facts = fact_lines[:fact_count]
        for recent_count in range(len(recent_lines), -1, -1):
            shown_recent = recent_lines[:recent_count]
            lines = list(head)
            if fact_lines:
                lines.extend(shown_facts)
            if shown_recent:
                lines.append("最近对话：")
                lines.extend(shown_recent)
            lines.append(footer)
            block = "\n".join(lines)
            if len(block) <= MAX_CONTEXT_CHARS:
                return block
    # 极端情况：摘要/单条事实过长，直接截断且保留尾注。
    fallback = "\n".join(head + fact_lines + recent_lines + [footer])
    return fallback[: MAX_CONTEXT_CHARS - len(footer)] + footer


def _event_base(*, bot_id: str, platform: str, session_id: str) -> dict:
    return {
        "ts": now_ms(),
        "bot_id": bot_id,
        "platform": platform,
        "session_id": session_id,
        "trace_id": "",
        "level": "info",
    }


class PersonaMemory:
    def __init__(
        self,
        db: Database,
        writer: Writer,
        settings,
        *,
        emit: Callable[[list[dict]], Awaitable[Any]] | None = None,
        now_fn: Callable[[], int] = now_ms,
    ) -> None:
        self._db = db
        self._writer = writer
        self._settings = settings
        self._emit = emit
        self._now = now_fn
        self._role_names: dict[str, str] = {}
        self._last_prune = 0

    @property
    def enabled(self) -> bool:
        return bool(getattr(self._settings, "memory_enabled", False))

    # ---------------------------------------------------------------- persona
    async def persona(self, role_id: str) -> str:
        role_id = str(role_id or ROLE_XIAOMENG)
        row = await self._db.query_one(
            "SELECT persona FROM personas WHERE role_id = ?", [role_id]
        )
        if row and str(row.get("persona") or "").strip():
            return str(row["persona"]).strip()
        return DEFAULT_PERSONAS.get(role_id, {}).get("persona", "")

    async def role_name(self, role_id: str) -> str:
        return await self._role_name(role_id)

    async def _role_name(self, role_id: str) -> str:
        role_id = str(role_id or ROLE_XIAOMENG)
        cached = self._role_names.get(role_id)
        if cached:
            return cached
        row = await self._db.query_one(
            "SELECT name FROM personas WHERE role_id = ?", [role_id]
        )
        name = str((row or {}).get("name") or "").strip()
        if not name:
            name = str(DEFAULT_PERSONAS.get(role_id, {}).get("name") or "助手")
        self._role_names[role_id] = name
        return name

    async def seed_from_bot_personas(self) -> dict:
        """启动时迁移旧内置人设到真实拟人身份，并修正已失效的 wenrou 角色。

        只替换带旧内置标记的文本，用户手改过的人设保持不动。
        """
        changed: list[str] = []
        now = now_ms()
        for role_id, default in DEFAULT_PERSONAS.items():
            row = await self._db.query_one(
                "SELECT name, persona FROM personas WHERE role_id = ?", [role_id]
            )
            legacy = row is not None and self._is_legacy_persona(
                str(row.get("name") or ""), str(row.get("persona") or "")
            )
            if row is None:
                await self._writer.sql(
                    "INSERT INTO personas (role_id, name, persona, updated_at) VALUES (?, ?, ?, ?)",
                    [role_id, default["name"], default["persona"], now],
                )
                changed.append(role_id)
            elif legacy:
                await self._writer.sql(
                    "UPDATE personas SET name = ?, persona = ?, updated_at = ? WHERE role_id = ?",
                    [default["name"], default["persona"], now, role_id],
                )
                changed.append(role_id)

        # 每个 bot 自己保存的人设也要迁移；否则回复仍走旧「温柔豆包」。
        bots = await self._db.query("SELECT id, name, persona, config FROM bots")
        for bot in bots:
            old_text = str(bot.get("persona") or "")
            try:
                cfg = json.loads(str(bot.get("config") or "{}"))
            except (TypeError, ValueError):
                cfg = {}
            cfg = cfg if isinstance(cfg, dict) else {}
            original_role = str(cfg.get("role_id") or "")
            role_id = original_role or ROLE_XIAOMENG
            if role_id not in DEFAULT_PERSONAS:
                role_id = ROLE_XIAOMENG
            legacy = (
                self._is_legacy_persona(str(bot.get("name") or ""), old_text)
                or not old_text.strip()
                or original_role == "wenrou"
            )
            if not legacy:
                continue
            default = DEFAULT_PERSONAS[role_id]
            cfg["role_id"] = role_id
            await self._writer.sql(
                "UPDATE bots SET persona = ?, config = ?, updated_at = ? WHERE id = ?",
                [default["persona"], json.dumps(cfg, ensure_ascii=False), now, bot["id"]],
            )
            await self._writer.sql(
                "UPDATE personas SET persona = ?, updated_at = ? WHERE bot_id = ?",
                [default["persona"], now, bot["id"]],
            )
            changed.append("bot:" + str(bot["id"]))

        await self._writer.sql(
            "UPDATE role_switch_state SET last_role_id = ? WHERE last_role_id = ?",
            [ROLE_XIAOMENG, "wenrou"],
        )
        return {
            "ok": True,
            "seeded": changed,
            "reason": "fixed_shift_personas_v112",
            "roles": list(SHIFT_ROLE_IDS),
        }

    @staticmethod
    def _is_legacy_persona(name: str, persona: str) -> bool:
        haystack = str(name or "") + "\n" + str(persona or "")
        return any(marker in haystack for marker in _LEGACY_PERSONA_MARKERS)

    async def list_personas(self) -> list[dict]:
        rows = await self._db.query(
            "SELECT role_id, name, persona, updated_at, nickname, group_card, notify,"
            " shift_start, shift_end, shift_label FROM personas"
            " WHERE role_id IN ('xiaomeng','xiaofen')"
            " ORDER BY role_id"
        )
        seen = {str(row.get("role_id")) for row in rows}
        items = [
            {
                "role_id": row["role_id"],
                "name": str(row.get("name") or DEFAULT_PERSONAS.get(str(row["role_id"]), {}).get("name") or row["role_id"]),
                "persona": row["persona"],
                "updated_at": row["updated_at"],
                "nickname": row.get("nickname") or "",
                "group_card": row.get("group_card") or "",
                "notify": bool(row.get("notify", 1)),
                "shift_start": row.get("shift_start") or "",
                "shift_end": row.get("shift_end") or "",
                "shift_label": row.get("shift_label") or "",
            }
            for row in rows
        ]
        for role_id, default in DEFAULT_PERSONAS.items():
            if role_id not in seen:
                items.append(
                    {
                        "role_id": role_id,
                        "name": default["name"],
                        "persona": default["persona"],
                        "updated_at": 0,
                        "nickname": default["name"],
                        "group_card": default["name"],
                        "notify": True,
                        "shift_start": "",
                        "shift_end": "",
                        "shift_label": "",
                    }
                )
        return items

    async def upsert_persona(self, *, role_id: str, name: str = "", persona: str) -> dict:
        role_id = str(role_id or "").strip()
        # 人设按原文保存：不 strip，末尾换行也属于原文（cyber-gf 736 字符）。
        text = str(persona or "")
        if not role_id:
            raise ValueError("role_id_required")
        if not text.strip():
            raise ValueError("persona_text_required")
        if len(text) > 4000:
            raise ValueError("persona_too_long")
        label = str(name or DEFAULT_PERSONAS.get(role_id, {}).get("name") or role_id).strip()[:40]
        now = self._now()
        await self._writer.sql(
            """
            INSERT INTO personas (role_id, name, persona, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(role_id) DO UPDATE SET
              name = excluded.name,
              persona = excluded.persona,
              updated_at = excluded.updated_at
            """,
            [role_id, label, text, now],
        )
        return {"role_id": role_id, "name": label, "persona": text, "updated_at": now}

    # ------------------------------------------------------------------ read
    async def mentioned_context(self, role_id: str, person_ids: list[str]) -> str:
        """把消息里 @ 到的人翻译成可读的“已知群友”上下文。"""
        role_id = str(role_id or ROLE_XIAOMENG)
        lines: list[str] = []
        seen: set[str] = set()
        for raw in person_ids:
            person_id = str(raw or "").strip()
            if not person_id or person_id in seen:
                continue
            seen.add(person_id)
            profile = await self._db.query_one(
                "SELECT * FROM person_profiles WHERE role_id = ? AND person_id = ?",
                [role_id, person_id],
            ) or {}
            facts = await self._db.query(
                "SELECT fact FROM person_facts WHERE role_id = ? AND person_id = ?"
                " ORDER BY confidence DESC, updated_at DESC LIMIT 4",
                [role_id, person_id],
            )
            nickname = str(profile.get("nickname") or "").strip()
            card = str(profile.get("card") or "").strip()
            name = nickname or card or ("QQ " + person_id)
            detail = "，".join(str(row.get("fact") or "").strip() for row in facts if row.get("fact"))
            line = "- " + name + "（QQ " + person_id + "）"
            if card and card != nickname:
                line += "，群名片：" + card
            if detail:
                line += "；已知：" + detail[:180]
            lines.append(line)
        if not lines:
            return ""
        return "【被 @ 的群友】\n" + "\n".join(lines)

    async def prepare(
        self,
        *,
        role_id: str,
        person_id: str,
        session_id: str,
        nickname: str = "",
        query: str = "",
        current_msg_id: str = "",
    ) -> tuple[str, dict]:
        """返回 (注入 system 的记忆块, 元数据)。"""
        role_id = str(role_id or ROLE_XIAOMENG)
        person_id = str(person_id or "")
        if not person_id:
            return "", {"facts": 0, "recent": 0, "chars": 0, "stage": 0, "elapsed_ms": 0}
        started = time.monotonic()
        now = int(self._now())
        await self._touch_profile(role_id, person_id, nickname, now)
        profile = await self._db.query_one(
            "SELECT * FROM person_profiles WHERE role_id = ? AND person_id = ?",
            [role_id, person_id],
        ) or {}
        rows = await self._db.query(
            """
            SELECT * FROM person_facts
            WHERE role_id = ? AND person_id = ?
            ORDER BY COALESCE(last_hit_at, updated_at) DESC, confidence DESC, hit_count DESC
            LIMIT ?
            """,
            [role_id, person_id, MAX_FACT_ROWS],
        )
        facts = rank_facts(rows, query, now)
        recent_rows = await self._db.query(
            """
            SELECT role, content, platform_msg_id, sender, meta FROM messages
            WHERE session_id = ? ORDER BY ts DESC LIMIT ?
            """,
            [session_id, MAX_RECENT_TURNS + 8],
        )
        recent_rows = [
            row
            for row in recent_rows
            if self._row_matches_person(row, person_id, nickname)
        ]
        if current_msg_id:
            recent_rows = [
                row for row in recent_rows if str(row.get("platform_msg_id") or "") != str(current_msg_id)
            ]
        recent = list(reversed(recent_rows[:MAX_RECENT_TURNS]))
        if facts:
            ids = [int(row["id"]) for row in facts if row.get("id") is not None]
            if ids:
                marks = ",".join("?" for _ in ids)
                try:
                    await self._writer.sql(
                        f"UPDATE person_facts SET last_hit_at = ?, hit_count = hit_count + 1"
                        f" WHERE id IN ({marks})",
                        [now, *ids],
                    )
                except Exception:
                    logger.debug("update fact hit stats failed", exc_info=True)
        stage = int(profile.get("relationship_stage") or 0)
        role_name = await self._role_name(role_id)
        colleague_lines: list[str] = []
        try:
            shift_rows = await self._db.query(
                "SELECT fact, fact_key FROM group_facts WHERE fact_key LIKE 'shift.%'"
                " ORDER BY id DESC LIMIT 4"
            )
            seen_roles: set[str] = set()
            for row in shift_rows:
                key = str(row.get("fact_key") or "")
                parts = key.split(".")
                other_role = parts[1] if len(parts) >= 2 else ""
                if not other_role or other_role == role_id or other_role in seen_roles:
                    continue
                text = str(row.get("fact") or "").strip()
                if text:
                    seen_roles.add(other_role)
                    colleague_lines.append(text)
                if len(colleague_lines) >= 2:
                    break
        except Exception:
            logger.debug("shift colleague lookup failed", exc_info=True)
        own_last = ""
        try:
            diary = await self._db.query_one(
                "SELECT fact FROM group_facts WHERE fact_key LIKE ? ORDER BY id DESC LIMIT 1",
                ["diary.%s.%%" % role_id],
            )
            own_last = str((diary or {}).get("fact") or "").strip()
        except Exception:
            logger.debug("shift diary lookup failed", exc_info=True)
        deleted_rows = await self._db.query(
            "SELECT fact FROM deleted_facts WHERE role_id = ? AND person_id = ?"
            " ORDER BY id DESC LIMIT 8",
            [role_id, person_id],
        )
        suppressed_terms: list[str] = []
        for row in deleted_rows:
            suppressed_terms.extend(_suppress_terms(str(row.get("fact") or "")))
        suppressed_terms = sorted(set(suppressed_terms), key=len, reverse=True)[:48]
        # 记忆块里的「最近对话」也必须过滤，否则删除的事实会从这里漏回 system。
        recent = self.filter_history(recent, suppressed_terms)
        block = _render_context(
            nickname=str(profile.get("nickname") or nickname or ""),
            stage=stage,
            summary=str(profile.get("summary") or ""),
            facts=facts,
            recent=recent,
            has_deleted=bool(deleted_rows),
            role_name=role_name,
            colleagues=colleague_lines,
            own_last=own_last,
        )
        meta = {
            "facts": len(facts),
            "recent": len(recent),
            "chars": len(block),
            "stage": stage,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "fact_ids": [int(row["id"]) for row in facts if row.get("id") is not None],
            "suppressed_terms": suppressed_terms,
        }
        return block, meta

    async def _touch_profile(
        self,
        role_id: str,
        person_id: str,
        nickname: str,
        now: int,
        *,
        count_message: bool = True,
        source: str = "message",
        retention_days: int | None = None,
    ) -> None:
        clean = str(nickname or "").strip()[:40]
        if sensitive_reason(clean):
            clean = "群友"
        row = await self._db.query_one(
            "SELECT nickname, aliases FROM person_profiles WHERE role_id = ? AND person_id = ?",
            [role_id, person_id],
        )
        aliases = _loads((row or {}).get("aliases"), [])
        old = str((row or {}).get("nickname") or "").strip()
        if clean and old and clean != old and old not in aliases:
            aliases.append(old[:40])
        aliases = aliases[-8:]
        display = clean or old or "群友"
        await self._writer.sql(
            """
            INSERT INTO person_profiles
              (role_id, person_id, nickname, aliases, first_seen, last_seen, msg_count, relationship_stage, summary, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, '', ?)
            ON CONFLICT(role_id, person_id) DO UPDATE SET
              nickname = excluded.nickname,
              aliases = excluded.aliases,
              last_seen = excluded.last_seen,
              msg_count = person_profiles.msg_count + ?,
              source = CASE WHEN excluded.source <> '' THEN excluded.source ELSE person_profiles.source END
            """,
            [
                role_id,
                person_id,
                display,
                json.dumps(aliases, ensure_ascii=False),
                now,
                now,
                1 if count_message else 0,
                source,
                1 if count_message else 0,
            ],
        )
        if retention_days is None:
            # prepare() 的普通 touch 不覆盖 remember_user 写入的 TTL。
            return
        days = max(0, min(3650, int(retention_days)))
        expires = now + days * 86_400_000 if days > 0 else None
        await self._writer.sql(
            "UPDATE person_profiles SET expires_at = ? WHERE role_id = ? AND person_id = ?",
            [expires, role_id, person_id],
        )

    async def remember_user(
        self,
        *,
        role_id: str,
        person_id: str,
        nickname: str = "",
        source: str = "message",
        profile: dict | None = None,
        count_message: bool = False,
        retention_days: int | None = None,
    ) -> None:
        """记录 QQ 号 + 昵称；@ 提及时也落一条，不要求 bot 回复。"""
        role_id = str(role_id or ROLE_XIAOMENG)
        person_id = str(person_id or "").strip()
        if not person_id:
            return
        now = int(self._now())
        await self._touch_profile(
            role_id,
            person_id,
            nickname,
            now,
            count_message=count_message,
            source=source,
            retention_days=retention_days,
        )
        if isinstance(profile, dict) and profile:
            row = await self._db.query_one(
                "SELECT profile_json FROM person_profiles WHERE role_id = ? AND person_id = ?",
                [role_id, person_id],
            )
            current = _loads((row or {}).get("profile_json"), {})
            current = current if isinstance(current, dict) else {}
            current.update({k: v for k, v in profile.items() if v not in (None, "")})
            await self._writer.sql(
                "UPDATE person_profiles SET profile_json = ?, last_enriched_at = ? WHERE role_id = ? AND person_id = ?",
                [json.dumps(current, ensure_ascii=False), now, role_id, person_id],
            )
        if now - int(self._last_prune or 0) >= 3_600_000:
            await self.prune_users()

    async def prune_users(self, days: int | None = None) -> dict:
        """按最后活跃时间清理群友档案；默认读取 user_memory_days（默认 30 天）。"""
        if days is None:
            days = int(getattr(self._settings, "user_memory_days", 30) or 0)
        days = max(0, min(3650, int(days)))
        if days <= 0:
            self._last_prune = int(self._now())
            return {"days": 0, "profiles": 0, "facts": 0}
        cutoff = int(self._now()) - days * 86_400_000
        facts = await self._writer.sql("DELETE FROM person_facts WHERE updated_at < ?", [cutoff])
        now = int(self._now())
        profiles = await self._writer.sql(
            "DELETE FROM person_profiles WHERE (expires_at IS NOT NULL AND expires_at < ?)"
            " OR (expires_at IS NULL AND last_seen < ?)",
            [now, cutoff],
        )
        self._last_prune = int(self._now())
        return {"days": days, "profiles": int(profiles or 0), "facts": int(facts or 0)}

    # ----------------------------------------------------------------- write
    async def extract_and_store(
        self,
        *,
        role_id: str,
        person_id: str,
        group_id: str,
        session_id: str,
        nickname: str = "",
        source_msg_id: str = "",
        transcript: list[dict],
        llm_cfg: tuple[str, str, str],
        bot_id: str = "",
        platform: str = "qq",
    ) -> dict:
        if not self.enabled:
            return {"ok": False, "skipped": "disabled"}
        role_id = str(role_id or ROLE_XIAOMENG)
        person_id = str(person_id or "")
        group_id = str(group_id or "")
        now = int(self._now())

        if group_id:
            limited = await self._rate_limited(group_id, now)
            if limited:
                logger.info("memory extract skipped group=%s reason=%s", group_id, limited)
                await self._emit_event(
                    {
                        "ts": now_ms(),
                        "bot_id": bot_id,
                        "platform": platform,
                        "kind": "memory.extract.skipped",
                        "session_id": session_id,
                        "trace_id": "",
                        "level": "info",
                        "payload": {"reason": limited, "group_id": group_id},
                    }
                )
                return {"ok": False, "skipped": limited}

        run_id = await self._writer.sql(
            """
            INSERT INTO memory_extract_runs
              (role_id, group_id, person_id, session_id, status, facts_written, error, created_at)
            VALUES (?, ?, ?, ?, 'running', 0, NULL, ?)
            """,
            [role_id, group_id, person_id, session_id, now],
        )
        started = time.monotonic()
        clean = []
        for row in transcript[-10:]:
            content = scrub_sensitive(str(row.get("content") or ""))[:500]
            if content.strip():
                clean.append({"role": str(row.get("role") or "user"), "content": content})
        try:
            raw = await self._call_extractor(clean, llm_cfg, await self._role_name(role_id))
            parsed = parse_extraction(raw) if str(raw or "").strip() else {}
            if not (parsed.get("person_facts") or parsed.get("group_facts")):
                parsed = _heuristic_facts(clean, nickname)
            result = await self._apply_extraction(
                parsed=parsed,
                role_id=role_id,
                person_id=person_id,
                group_id=group_id,
                session_id=session_id,
                nickname=nickname,
                source_msg_id=source_msg_id,
                transcript=clean,
                now=now,
            )
            elapsed = int((time.monotonic() - started) * 1000)
            await self._writer.sql(
                "UPDATE memory_extract_runs SET status = 'ok', facts_written = ? WHERE id = ?",
                [result["facts_written"], run_id],
            )
            await self._emit_event(
                {
                    "ts": now_ms(),
                    "bot_id": bot_id,
                    "platform": platform,
                    "kind": "memory.extracted",
                    "session_id": session_id,
                    "trace_id": "",
                    "level": "info",
                    "payload": {
                        "role_id": role_id,
                        "facts": result["person_facts"],
                        "group_facts": result["group_facts"],
                        "sensitive_dropped": result["sensitive_dropped"],
                        "elapsed_ms": elapsed,
                    },
                }
            )
            return {"ok": True, **result, "elapsed_ms": elapsed}
        except Exception as exc:
            # 失败只记日志/状态，不抛出、不影响已经发出的回复。
            logger.warning("memory extract failed: %s", exc)
            try:
                await self._writer.sql(
                    "UPDATE memory_extract_runs SET status = 'failed', error = ? WHERE id = ?",
                    [type(exc).__name__[:80], run_id],
                )
            except Exception:
                logger.debug("mark memory run failed: db error", exc_info=True)
            await self._emit_event(
                {
                    "ts": now_ms(),
                    "bot_id": bot_id,
                    "platform": platform,
                    "kind": "memory.extract.failed",
                    "session_id": session_id,
                    "trace_id": "",
                    "level": "warn",
                    "payload": {"error": type(exc).__name__[:80]},
                }
            )
            return {"ok": False, "error": type(exc).__name__}

    async def _rate_limited(self, group_id: str, now: int) -> str:
        hour = await self._db.query_one(
            "SELECT COUNT(*) AS n FROM memory_extract_runs"
            " WHERE group_id = ? AND created_at >= ?",
            [group_id, now - 3600_000],
        )
        if int((hour or {}).get("n") or 0) >= HOURLY_PER_GROUP:
            return "hourly_cap"
        day = await self._db.query_one(
            "SELECT COUNT(*) AS n FROM memory_extract_runs"
            " WHERE group_id = ? AND created_at >= ?",
            [group_id, now - 86400_000],
        )
        if int((day or {}).get("n") or 0) >= DAILY_PER_GROUP:
            return "daily_cap"
        return ""

    async def _call_extractor(
        self, transcript: list[dict], llm_cfg: tuple[str, str, str], role_name: str = "小梦"
    ) -> str:
        base, model, key = llm_cfg
        if not key:
            raise RuntimeError("no_llm_key")
        assistant_name = str(role_name or "助手")
        prompt = _extractor_prompt(transcript, assistant_name)
        reasoning_model = "kimi-k3" in str(model).lower() or "kimi-k3-1" in str(model).lower()
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": "你是严格的记忆抽取器，只输出合法 JSON。"},
                {"role": "user", "content": prompt},
            ],
            "temperature": 1.0 if reasoning_model else 0.1,
            "max_tokens": 1800 if reasoning_model else 600,
            "response_format": {"type": "json_object"},
        }
        url = f"{base.rstrip('/')}/chat/completions"
        headers = {"content-type": "application/json", "authorization": f"Bearer {key}"}
        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 400:
                    payload.pop("response_format", None)
                    resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPError:
                raise
        choices = data.get("choices") or [{}]
        message = (choices[0] or {}).get("message") or {}
        content = str(message.get("content") or "").strip()
        if not content and reasoning_model:
            payload["max_tokens"] = 3000
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            choices = data.get("choices") or [{}]
            message = (choices[0] or {}).get("message") or {}
            content = str(message.get("content") or "").strip()
        return content

    async def _apply_extraction(
        self,
        *,
        parsed: dict,
        role_id: str,
        person_id: str,
        group_id: str,
        session_id: str,
        nickname: str,
        source_msg_id: str,
        transcript: list[dict],
        now: int,
    ) -> dict:
        sensitive_dropped = 0
        written = 0
        person_facts = 0
        group_facts = 0

        clean_nick = str(parsed.get("nickname") or "").strip()[:40]
        if clean_nick and sensitive_reason(clean_nick):
            sensitive_dropped += 1
            clean_nick = ""

        for item in parsed.get("person_facts") or []:
            if sensitive_reason(item["fact"]) or sensitive_reason(" ".join(item.get("tags") or [])):
                sensitive_dropped += 1
                continue
            written += 1
            person_facts += await self._upsert_person_fact(
                role_id=role_id,
                person_id=person_id,
                fact=item["fact"],
                fact_key=item["fact_key"],
                tags=item.get("tags") or [],
                confidence=item["confidence"],
                source_msg_id=source_msg_id,
                now=now,
            )

        for item in parsed.get("group_facts") or []:
            if not group_id:
                continue
            if sensitive_reason(item["fact"]) or sensitive_reason(" ".join(item.get("tags") or [])):
                sensitive_dropped += 1
                continue
            written += 1
            group_facts += await self._upsert_group_fact(
                group_id=group_id,
                fact=item["fact"],
                fact_key=item["fact_key"],
                tags=item.get("tags") or [],
                confidence=item["confidence"],
                now=now,
            )

        delta = int(parsed.get("relationship_delta") or 0)
        if delta:
            await self._writer.sql(
                """
                UPDATE person_profiles
                SET relationship_stage = MAX(0, MIN(3, relationship_stage + ?)), last_seen = ?
                WHERE role_id = ? AND person_id = ?
                """,
                [delta, now, role_id, person_id],
            )

        if clean_nick and not sensitive_reason(clean_nick):
            await self._writer.sql(
                """
                UPDATE person_profiles SET nickname = ?, last_seen = ?
                WHERE role_id = ? AND person_id = ?
                """,
                [clean_nick, now, role_id, person_id],
            )

        summary = ""
        for row in reversed(transcript):
            if row.get("role") != "user":
                continue
            text = re.sub(r"\s+", " ", scrub_sensitive(str(row.get("content") or ""))).strip()
            if text:
                summary = "用户：" + text[:230]
                break
        if summary:
            await self._writer.sql(
                """
                INSERT INTO interaction_summaries (role_id, session_id, person_id, summary, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [role_id, session_id, person_id, summary, now],
            )

        return {
            "facts_written": written,
            "person_facts": person_facts,
            "group_facts": group_facts,
            "sensitive_dropped": sensitive_dropped,
            "nickname": clean_nick,
        }

    async def _upsert_person_fact(
        self,
        *,
        role_id: str,
        person_id: str,
        fact: str,
        fact_key: str,
        tags: list[str],
        confidence: float,
        source_msg_id: str,
        now: int,
    ) -> int:
        """返回 1 表示新增，0 表示命中去重后更新。"""
        await self._clear_deleted(role_id, person_id, fact)
        rows = await self._db.query(
            "SELECT * FROM person_facts WHERE role_id = ? AND person_id = ? LIMIT 200",
            [role_id, person_id],
        )
        match = None
        for row in rows:
            if str(row.get("fact_key") or "") == fact_key:
                match = row
                break
            if similarity(str(row.get("fact") or ""), fact) > FACT_SIMILARITY:
                match = row
                break
        if match is not None:
            merged_tags = _clean_tags(_loads(match.get("tags_json"), []) + list(tags))
            next_fact = fact if len(fact) >= len(str(match.get("fact") or "")) else str(match.get("fact") or fact)
            await self._writer.sql(
                """
                UPDATE person_facts
                SET fact = ?, tags_json = ?, confidence = ?, source_msg_id = ?, updated_at = ?
                WHERE id = ?
                """,
                [
                    next_fact,
                    json.dumps(merged_tags, ensure_ascii=False),
                    max(_clamp_confidence(match.get("confidence")), _clamp_confidence(confidence)),
                    source_msg_id,
                    now,
                    int(match["id"]),
                ],
            )
            return 0
        await self._writer.sql(
            """
            INSERT INTO person_facts
              (role_id, person_id, fact, fact_key, tags_json, confidence, source_msg_id,
               created_at, updated_at, last_hit_at, hit_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0)
            """,
            [
                role_id,
                person_id,
                fact,
                fact_key,
                json.dumps(_clean_tags(tags), ensure_ascii=False),
                _clamp_confidence(confidence),
                source_msg_id,
                now,
                now,
            ],
        )
        return 1

    async def _clear_deleted(self, role_id: str, person_id: str, fact: str) -> None:
        rows = await self._db.query(
            "SELECT id, fact FROM deleted_facts WHERE role_id = ? AND person_id = ?"
            " ORDER BY id DESC LIMIT 40",
            [role_id, person_id],
        )
        for row in rows:
            if similarity(str(row.get("fact") or ""), fact) > FACT_SIMILARITY:
                await self._writer.execute("DELETE FROM deleted_facts WHERE id = ?", [int(row["id"])])

    async def _upsert_group_fact(
        self,
        *,
        group_id: str,
        fact: str,
        fact_key: str,
        tags: list[str],
        confidence: float,
        now: int,
    ) -> int:
        """返回 1 表示新增，0 表示命中去重后更新。"""
        rows = await self._db.query(
            "SELECT * FROM group_facts WHERE group_id = ? LIMIT 200", [group_id]
        )
        match = None
        for row in rows:
            if str(row.get("fact_key") or "") == fact_key:
                match = row
                break
            if similarity(str(row.get("fact") or ""), fact) > FACT_SIMILARITY:
                match = row
                break
        if match is not None:
            merged_tags = _clean_tags(_loads(match.get("tags_json"), []) + list(tags))
            await self._writer.sql(
                "UPDATE group_facts SET fact = ?, tags_json = ?, confidence = ? WHERE id = ?",
                [
                    fact,
                    json.dumps(merged_tags, ensure_ascii=False),
                    max(_clamp_confidence(match.get("confidence")), _clamp_confidence(confidence)),
                    int(match["id"]),
                ],
            )
            return 0
        await self._writer.sql(
            """
            INSERT INTO group_facts (group_id, fact, fact_key, tags_json, confidence, created_at, last_hit_at)
            VALUES (?, ?, ?, ?, ?, ?, NULL)
            """,
            [group_id, fact, fact_key, json.dumps(_clean_tags(tags), ensure_ascii=False), _clamp_confidence(confidence), now],
        )
        return 1

    # ------------------------------------------------------------------ admin
    @staticmethod
    def _row_meta(row: dict) -> dict:
        raw = row.get("meta")
        if isinstance(raw, dict):
            return raw
        try:
            value = json.loads(str(raw or "{}"))
            return value if isinstance(value, dict) else {}
        except (TypeError, ValueError):
            return {}

    @classmethod
    def _row_matches_person(cls, row: dict, person_id: str, nickname: str = "") -> bool:
        meta = cls._row_meta(row)
        pid = str(meta.get("user_id") or meta.get("person_id") or "")
        if pid:
            return pid == str(person_id)
        # 旧消息没有 user_id/person_id：昵称可能重名，宁可不用也不能串人。
        return False

    @classmethod
    def filter_person_history(
        cls, history: list[dict], person_id: str, nickname: str = ""
    ) -> list[dict]:
        """只保留当前群友的消息，以及明确回复当前群友的 assistant 消息。"""
        if not person_id:
            return history
        return [
            row for row in history if cls._row_matches_person(row, person_id, nickname)
        ]

    @staticmethod
    def filter_history(history: list[dict], terms: list[str]) -> list[dict]:
        """把提到被删事实的最近对话从 prompt 历史里剔除。"""
        if not terms:
            return history
        needles = [str(term) for term in terms if str(term)]
        out: list[dict] = []
        for row in history:
            content = str(row.get("content") or "")
            lower = content.lower()
            if any(term in content or term.lower() in lower for term in needles):
                continue
            out.append(row)
        return out

    async def list_profiles(self, *, role_id: str = "", limit: int = 100) -> list[dict]:
        role_id = str(role_id or "")
        if role_id:
            rows = await self._db.query(
                """
                SELECT p.*, (SELECT COUNT(*) FROM person_facts f
                             WHERE f.role_id = p.role_id AND f.person_id = p.person_id) AS fact_count
                FROM person_profiles p WHERE p.role_id = ?
                ORDER BY p.last_seen DESC LIMIT ?
                """,
                [role_id, max(1, min(int(limit), 500))],
            )
        else:
            rows = await self._db.query(
                """
                SELECT p.*, (SELECT COUNT(*) FROM person_facts f
                             WHERE f.role_id = p.role_id AND f.person_id = p.person_id) AS fact_count
                FROM person_profiles p
                ORDER BY p.last_seen DESC LIMIT ?
                """,
                [max(1, min(int(limit), 500))],
            )
        for row in rows:
            row["aliases"] = _loads(row.get("aliases"), [])
            row["profile"] = _loads(row.get("profile_json"), {})
        return rows

    async def list_facts(
        self,
        *,
        role_id: str = "",
        person_id: str = "",
        group_id: str = "",
        limit: int = 200,
    ) -> dict:
        cap = max(1, min(int(limit), 500))
        person_items: list[dict] = []
        group_items: list[dict] = []
        if group_id:
            group_items = await self._db.query(
                "SELECT * FROM group_facts WHERE group_id = ? ORDER BY created_at DESC LIMIT ?",
                [group_id, cap],
            )
        elif not person_id and not role_id:
            group_items = await self._db.query(
                "SELECT * FROM group_facts ORDER BY created_at DESC LIMIT ?", [cap]
            )
        where, params = [], []
        if role_id:
            where.append("role_id = ?")
            params.append(role_id)
        if person_id:
            where.append("person_id = ?")
            params.append(person_id)
        if group_id:
            where.append("0 = 1")
        sql = "SELECT * FROM person_facts"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        person_items = await self._db.query(sql, [*params, cap])
        for item in person_items + group_items:
            item["tags"] = _loads(item.get("tags_json"), [])
            item["kind"] = "person" if "person_id" in item else "group"
        return {"items": person_items, "group_items": group_items}

    async def list_extract_runs(self, *, limit: int = 20) -> list[dict]:
        """记忆抽取流水，按时间倒序；只读，不返回原始消息。"""
        cap = max(1, min(int(limit), 100))
        return await self._db.query(
            """
            SELECT id, role_id, group_id, person_id, session_id, status,
                   facts_written, error, created_at
            FROM memory_extract_runs
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            [cap],
        )

    async def delete_fact(self, fact_id: int, *, kind: str = "person") -> int:
        group = str(kind or "") == "group"
        table = "group_facts" if group else "person_facts"
        row = await self._db.query_one(f"SELECT * FROM {table} WHERE id = ?", [int(fact_id)])
        if row is None:
            return 0
        deleted = await self._writer.execute(f"DELETE FROM {table} WHERE id = ?", [int(fact_id)])
        if deleted and not sensitive_reason(str(row.get("fact") or "")):
            await self._writer.sql(
                """
                INSERT INTO deleted_facts
                  (kind, role_id, person_id, group_id, fact, deleted_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    "group" if group else "person",
                    str(row.get("role_id") or ""),
                    str(row.get("person_id") or ""),
                    str(row.get("group_id") or ""),
                    str(row.get("fact") or ""),
                    int(self._now()),
                ],
            )
        return int(deleted)

    # ----------------------------------------------------------------- helpers
    async def _emit_event(self, event: dict) -> None:
        if self._emit is None:
            return
        try:
            await self._emit([event])
        except Exception:
            logger.debug("memory event emit failed", exc_info=True)
