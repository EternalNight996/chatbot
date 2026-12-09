"""AI 自动回复：群里 @ 机器人 / 私聊机器人时，用 LLM 生成回复并回发到同一会话。

配置（环境变量）：
    CCP_AI_ENABLED=1               # 总开关
    CCP_LLM_BASE=https://api.teamorouter.cn/v1
    CCP_LLM_MODEL=deepseek-v4-flash
    CCP_LLM_KEY=...                # 或 CCP_LLM_KEY_FILE 指向 .env，读 CCP_LLM_KEY_NAME 指定的键
    CCP_AI_MAX_TOKENS=300
    CCP_AI_COOLDOWN=8              # 同一会话最小回复间隔（秒）
    CCP_AI_REQUIRE_MENTION=1       # 群聊是否必须 @
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import random
import re
import time
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx

from ..cost_control import (
    CostControl,
    CostControlError,
    CostDecision,
    compress_messages,
    estimate_messages_tokens,
    event_for_decision,
)
from ..cost_control_runtime import (
    BudgetApprovalRequired,
    BudgetGate,
    build_budget_gate,
    estimate_call_cost_cny,
    estimate_usage_cost_cny,
)
from ..ids import new_id, now_ms
from .humanize import build_segments, finalize_reply, is_step_answer, split_reply
from ..config_layers import resolve_config
from .eternal_memory import classify as classify_memory
from .voice import voice_intent
from .native_faces import (
    STICKER_TRIGGER_RULES,
    emoji_intent,
    emotion_intent,
    imitate_intent,
    inventory_intent,
    show_favorite_intent,
)
from .websurf import (
    URL_RE,
    build_web_context,
    deepseek_fetch,
    needs_web,
    read_url_content,
    research,
)
from .strategies import CQ_MEDIA_RE, RateLimiter, StrategyStore, decide, is_question

logger = logging.getLogger(__name__)

_GROUP_REPLY_LOCK: dict[str, float] = {}
_BURST_STATE: dict[str, dict] = {}
_BOT_MSG_TIMES: dict[str, list[float]] = {}

# 用户明确让 bot 闭嘴后，对这个用户静默 30 分钟（跨群/私聊生效）。
SILENCE_SECONDS = 30 * 60
_STOP_REQUEST_RE = re.compile(
    r"(?:不要|别|不用|停止|不要再|别再)\s*(?:说话|说|回复|回|发)|"
    r"闭嘴|安静(?:点|一下)|禁言"
)


def is_stop_request(text: str) -> bool:
    return bool(_STOP_REQUEST_RE.search(str(text or "")))


def _error_decision(exc: CostControlError) -> CostDecision:
    return CostDecision(
        False,
        exc.code,
        exc.message,
        action="reject",
        details=dict(exc.details),
    )


def persona_with_identity(persona: str, role_name: str) -> str:
    """在 system prompt 最前面锚定当前角色名，避免共享账号把人设认成另一个班次。"""
    name = str(role_name or "").strip()
    if not name:
        return persona
    return (
        "你的名字是「" + name + "」，群里的人叫你" + name + "。"
        "有人问你是谁，就回答" + name + "，不要自称别的角色。\n\n" + persona
    )


# DeepSeek Chat Completions 服务端工具：搜索与读链接均不计费，只算 token。
SERVER_TOOLS = (
    {"type": "deepseek_web_search", "name": "deepseek_web_search"},
    {"type": "deepseek_read_url", "name": "deepseek_read_url"},
)
READ_URL_TOOLS = ({"type": "deepseek_read_url", "name": "deepseek_read_url"},)
def _llm_temperature(model: str, default: float) -> float:
    # Kimi K3.1 Pro 只接受 temperature=1；0.8/0.3 会直接 400。
    return 1.0 if "kimi-k3" in str(model or "").lower() else default


WEB_NOTICE_SECONDS = 3.0
WEB_DEADLINE_SECONDS = 45.0  # DeepSeek 上游首字 7-10s 时，15s 会砍掉正常请求
WEB_NOTICE_TEXT = "正在联网搜索，请耐心等待"
WEB_TIMEOUT_TEXT = "这次联网查询超时了，我先不编造；你稍后再问我一次。"
WEB_TIMEOUT_PLAIN = "这次回复超时了，稍后再试。"

_URL_TRAIL = ".,;:!?)]}'\"，。；：！？）】》"
_READ_FAIL_STATUS = {"failed", "error", "cancelled", "canceled", "timeout", "blocked"}
_FETCH_FAIL_MARKERS = (
    "查不到",
    "搜不到",
    "无法访问",
    "无法读取",
    "无法打开",
    "打不开",
    "抓不到",
    "链接失效",
    "没有权限",
    "不能访问",
    "没读到",
    "读不到",
    "404",
    "不存在",
    "没有这个仓库",
    "页面不存在",
    "没联网",
    "未联网",
)

_FOLLOWUP_HINTS = (
    "看", "读", "打开", "链接", "页面", "仓库", "404", "访问",
    "不对", "不是", "没有", "？", "?", "再", "试试", "这个", "贴",
    "功能", "分析", "更新", "版本", "介绍", "项目",
)
_OFFTARGET_MARKERS = ("ok-wuthering-waves", "ok-wuthering-wave", "bilibili", "b23.tv")
_UNREACHABLE_RE = re.compile(r"(404|页面不存在|仓库不存在|打不开|链接失效)")
_SAFETY_RE = re.compile(r"<ds_safety>[\s\S]*$")
_PROMISE_RE = re.compile(r"(先读|读下|我读|读一下|查一下|我去看|等我看|稍等|马上看|这就去)")


def sanitize_reply(reply: str) -> str:
    """去掉模型偶发带出的安全分类块，避免漏到群里。"""
    return _SAFETY_RE.sub("", str(reply or "")).strip()


def looks_like_promise(reply: str) -> bool:
    """只说“我去读/查一下”但没有结果，属于空头承诺。"""
    return bool(_PROMISE_RE.search(str(reply or "")))


def recent_url_from_history(history: list[dict], text: str) -> str:
    """短追问（“你自己看看”“？”）没有链接时，复用最近一条用户消息里的链接。"""
    t = str(text or "").strip()
    if not t or extract_urls(t, 1):
        return ""
    if len(t) > 40 or not any(hint in t for hint in _FOLLOWUP_HINTS):
        return ""
    for row in reversed(list(history or [])[-6:]):
        if str(row.get("role") or "") != "user":
            continue
        found = extract_urls(str(row.get("content") or ""), 1)
        if found:
            return found[0]
    return ""


def claims_unreachable(reply: str) -> bool:
    return bool(_UNREACHABLE_RE.search(str(reply or "")))


def page_snippet(body: str, limit: int = 200) -> str:
    text = re.sub(r"\{\{.*?\}\}", " ", str(body or ""))
    text = re.sub(r"[#*`>|]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    for noise in ("Skip to content", "Navigation Menu", "Repository navigation", "Search or jump to"):
        text = text.replace(noise, " ")
    return re.sub(r"\s+", " ", text).strip()[:limit]
_CURRENT_SESSION: ContextVar[str] = ContextVar("ccp_ai_session", default="")


def extract_urls(text: str, limit: int = 3) -> list[str]:
    """提取消息里的 http(s) 链接，去掉尾标点，最多保留前 ``limit`` 个。"""
    out: list[str] = []
    for match in URL_RE.finditer(str(text or "")):
        # URL_RE 会吞掉紧跟的中文，先在中文字符/中文标点处截断。
        url = re.split(r"[\u4e00-\u9fff，。；：！？、）】》]", match.group(0), maxsplit=1)[0]
        url = url.rstrip(_URL_TRAIL)
        if url and url not in out:
            out.append(url)
        if len(out) >= limit:
            break
    return out


def _normalize_url(url: str) -> str:
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path.rstrip('/')}"


_JUNK_SOURCE_HOSTS = ("qlogo.cn", "qpic.cn", "gtimg.cn", "gchat.qpic.cn")


def source_allowed(url: str) -> bool:
    """头像、图片 CDN 不是可引用来源。"""
    parsed = urlparse(str(url or ""))
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if any(host == h or host.endswith("." + h) for h in _JUNK_SOURCE_HOSTS):
        return False
    if re.search(r"\.(?:png|jpe?g|gif|webp|bmp|svg|ico)$", parsed.path, re.I):
        return False
    return True


def reply_cites(reply: str, url: str) -> bool:
    """正文是否已写出该 URL（忽略 query/fragment 与 http/https）。"""
    clean = _normalize_url(url)
    if not clean:
        return False
    if clean in (reply or ""):
        return True
    alt = clean.replace("https://", "http://", 1) if clean.startswith("https://") else clean.replace("http://", "https://", 1)
    return alt in (reply or "")


def _github_repo_parts(url: str) -> tuple[str, str] | None:
    """``github.com/<owner>/<repo>`` → ``(owner, repo)``；非仓库页返回空。"""
    parsed = urlparse(str(url or ""))
    host = (parsed.hostname or "").lower()
    if host not in {"github.com", "www.github.com"}:
        return None
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    if owner.lower() in {
        "features", "topics", "trending", "search", "settings", "marketplace",
        "sponsors", "orgs", "collections", "events", "about", "pricing",
    }:
        return None
    return (owner, repo) if owner and repo else None


def source_matches_target(source_url: str, target_url: str) -> bool:
    """来源是否与用户给出的目标链接同一仓库/同一站点。"""
    source = str(source_url or "")
    target = str(target_url or "")
    source_key = _normalize_url(source)
    target_key = _normalize_url(target)
    if not source_key or not target_key:
        return False
    if source_key == target_key:
        return True
    source_repo = _github_repo_parts(source)
    target_repo = _github_repo_parts(target)
    if target_repo is not None:
        return source_repo == target_repo
    source_host = (urlparse(source).hostname or "").lower().removeprefix("www.")
    target_host = (urlparse(target).hostname or "").lower().removeprefix("www.")
    if not source_host or source_host != target_host:
        return False
    base_path = urlparse(target).path.rstrip("/")
    source_path = urlparse(source).path.rstrip("/")
    return not base_path or source_path.startswith(base_path)


def filter_sources(sources: list[dict], targets: list[str] | None) -> list[dict]:
    """有目标链接时，只保留目标仓库/目标站点内的来源。"""
    if not targets:
        return list(sources or [])
    out: list[dict] = []
    for item in sources or []:
        url = str(item.get("url") or "")
        if url and any(source_matches_target(url, target) for target in targets):
            out.append(item)
    return out


def _clean_query_text(text: str) -> str:
    raw = str(text or "")
    for url in extract_urls(raw, 99):
        raw = raw.replace(url, " ")
    raw = re.sub(r"[@＠]\s*[^\s@，。；：！？、）】》]+", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip(" \t\r\n,.;:!?，。；：！？、")
    return raw[:200]


def build_query(text: str, urls: list[str] | None = None) -> str:
    """检索词：优先仓库名/版本号，再拼用户问题；剔除 URL 与 @昵称。"""
    targets = extract_urls(text) if urls is None else list(urls)
    raw = _clean_query_text(text)
    if targets:
        repo = _github_repo_parts(targets[0])
        if repo is not None:
            pieces = [f"{repo[0]}/{repo[1]}"]
            tag = re.search(r"/releases/tag/([^/?#]+)", targets[0])
            if tag:
                pieces.append(unquote(tag.group(1)))
            if raw:
                pieces.append(raw)
            return " ".join(pieces)[:200]
        return raw or targets[0][:200]
    return raw


def successful_reads(calls: list[dict], targets: list[str] | None = None) -> list[dict]:
    """工具调用里真正读完、且命中用户目标链接的 read_link。"""
    out: list[dict] = []
    for call in calls or []:
        if call.get("kind") != "read_link":
            continue
        status = str(call.get("status") or "").lower()
        if status in _READ_FAIL_STATUS:
            continue
        url = str(call.get("url") or "")
        if not url:
            continue
        if targets and not any(source_matches_target(url, target) for target in targets):
            continue
        out.append(call)
    return out


def looks_like_fetch_failure(reply: str) -> bool:
    text = str(reply or "")
    return any(marker in text for marker in _FETCH_FAIL_MARKERS)


def url_fetch_failed(reason: str) -> str:
    """直读和按名搜索都失败时的明确降级，不允许编内容。"""
    raw = str(reason or "").lower()
    if "timeout" in raw:
        detail = "读取超时"
    elif "404" in raw:
        detail = "页面不存在（404）"
    elif "403" in raw:
        detail = "页面拒绝访问（403）"
    elif "no_results" in raw or "no_relevant_source" in raw:
        detail = "按仓库名搜索也没有找到对应页面"
    elif "unsafe" in raw or "dns" in raw:
        detail = "链接地址无法安全访问"
    else:
        detail = "页面直读没有返回内容"
    return f"这个链接我抓不到，原因是{detail}。我先不编内容；你把仓库名或页面标题发我，我再按名字搜。"


def narrow_research(result: dict, targets: list[str] | None) -> dict:
    """把检索结果收敛到目标仓库/站点；不相关的结果一律不进上下文。"""
    if not targets or not result:
        return result or {}
    narrowed = dict(result)
    sources = filter_sources(list(result.get("sources") or []), targets)
    if not sources:
        narrowed.update(
            {
                "ok": False,
                "sources": [],
                "body": "",
                "block": "",
                "error": ";".join(
                    part
                    for part in (str(result.get("error") or ""), "no_relevant_source")
                    if part
                ),
            }
        )
        return narrowed
    narrowed["sources"] = sources[:3]
    narrowed["body"] = ""
    narrowed["block"] = strict_source_block(str(result.get("query") or ""), sources)
    return narrowed


def strict_source_block(query: str, sources: list[dict]) -> str:
    lines = ["【联网检索结果】", "查询词：%s" % query, "来源："]
    for index, item in enumerate(sources[:3], 1):
        lines.append("%d. %s" % (index, item.get("title") or item.get("url")))
        lines.append("   %s" % item.get("url"))
        snippet = str(item.get("snippet") or "")
        if snippet:
            lines.append("   %s" % snippet[:300])
    return "\n".join(lines)


def parse_server_tool_calls(message: dict) -> list[dict]:
    """把 ``message.server_tool_calls`` 展平成可测试的 call 列表。"""
    calls: list[dict] = []
    for group in (message or {}).get("server_tool_calls") or []:
        if not isinstance(group, dict):
            continue
        for raw in group.get("calls") or []:
            if not isinstance(raw, dict):
                continue
            page = raw.get("page") if isinstance(raw.get("page"), dict) else {}
            action = raw.get("action") if isinstance(raw.get("action"), dict) else {}
            sources: list[dict] = []
            for src in raw.get("sources") or []:
                if isinstance(src, dict) and src.get("url"):
                    sources.append(
                        {
                            "url": str(src.get("url") or ""),
                            "title": str(src.get("title") or ""),
                            "published_at": src.get("published_at"),
                        }
                    )
            calls.append(
                {
                    "type": str(raw.get("type") or ""),
                    "kind": str(raw.get("kind") or ""),
                    "status": str(raw.get("status") or ""),
                    "action": action,
                    "page": page,
                    "url": str(page.get("url") or action.get("url") or ""),
                    "title": str(page.get("title") or ""),
                    "published_at": page.get("published_at"),
                    "sources": sources,
                }
            )
    return calls


def sources_from_tool_calls(
    calls: list[dict], reply: str, targets: list[str] | None = None
) -> list[dict]:
    """来源只取实际读过的目标 URL，或正文真正引用且与目标相关的 search 命中。"""
    out: list[dict] = []
    seen: set[str] = set()
    for call in calls:
        if call.get("kind") == "read_link":
            url = str(call.get("url") or "")
            key = _normalize_url(url)
            if (
                url
                and key
                and str(call.get("status") or "").lower() not in _READ_FAIL_STATUS
                and source_allowed(url)
                and key not in seen
                and (not targets or any(source_matches_target(url, target) for target in targets))
            ):
                seen.add(key)
                out.append({"url": url, "title": str(call.get("title") or "")})
        elif call.get("kind") == "search":
            for src in call.get("sources") or []:
                url = str(src.get("url") or "")
                key = _normalize_url(url)
                if (
                    url
                    and key
                    and source_allowed(url)
                    and key not in seen
                    and reply_cites(reply, url)
                    and (not targets or any(source_matches_target(url, target) for target in targets))
                ):
                    seen.add(key)
                    out.append({"url": url, "title": str(src.get("title") or "")})
    return filter_sources(out, targets)[:3]


def sources_from_research(
    result: dict, reply: str, targets: list[str] | None = None
) -> list[dict]:
    """降级路径只回填正文真正引用、且与目标链接相关的搜索命中。"""
    out: list[dict] = []
    seen: set[str] = set()
    for item in (result or {}).get("sources") or []:
        url = str(item.get("url") or "")
        key = _normalize_url(url)
        if (
            url
            and key
            and source_allowed(url)
            and key not in seen
            and reply_cites(reply, url)
            and (not targets or any(source_matches_target(url, target) for target in targets))
        ):
            seen.add(key)
            out.append({"url": url, "title": str(item.get("title") or "")})
    return filter_sources(out, targets)[:3]


def strip_source_lines(reply: str) -> str:
    """删掉模型自己写的来源行，统一由代码按实际工具结果回填。"""
    lines = [
        line
        for line in str(reply or "").splitlines()
        if not re.match(
            r"^\s*(?:来源|参考|参考资料|引用|sources?)\s*[:：]", line, re.I
        )
    ]
    return "\n".join(lines).strip()


def append_sources(reply: str, sources: list[dict]) -> str:
    if not sources:
        return reply
    urls: list[str] = []
    seen: set[str] = set()
    for item in sources:
        url = str(item.get("url") or "")
        key = _normalize_url(url)
        if url and key and source_allowed(url) and key not in seen:
            seen.add(key)
            urls.append(url)
    fresh = [url for url in urls if not reply_cites(reply, url)]
    if not fresh:
        return reply
    return reply.rstrip() + "\n来源：" + " ".join(fresh[:3])


def _read_env_key(path: str, name: str) -> str:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == name:
            return v.strip().strip('"').strip("'")
    return ""


class AutoReply:
    def __init__(
        self,
        *,
        db,
        ingest,
        bots,
        settings,
        adapter_getter,
        persona_memory=None,
        role_provider=None,
        cost_control: CostControl | None = None,
        budget_gate: BudgetGate | None = None,
        groups=None,
        group_auth=None,
        eternal=None,
        native_faces=None,
        voice=None,
        recommend=None,
        recruit=None,
    ) -> None:
        self._db = db
        self._ingest = ingest
        self._bots = bots
        self._settings = settings
        self._adapter_getter = adapter_getter
        self._persona_memory = persona_memory
        self._role_provider = role_provider
        self._cost = cost_control or CostControl.from_settings(settings)
        self._budget = budget_gate or build_budget_gate(settings, self._cost)
        self._pending_cost_events: list[dict] = []
        self._memory_tasks: set[asyncio.Task] = set()
        self._last_reply_at: dict[str, int] = {}
        self._strategies = StrategyStore(settings.data_dir / "strategies.json")
        self._limiter = RateLimiter()
        self._groups = groups
        self._group_auth = group_auth
        self._eternal = eternal
        self._native_faces = native_faces
        self._voice = voice
        self._recommend = recommend
        self._recruit = recruit
        data_dir = Path(getattr(settings, "data_dir", ".") or ".")
        self._silence_path = data_dir / "user_silence.json"
        self._silence: dict[str, float] | None = None
        self._profile_tasks: set[asyncio.Task] = set()
        self._profile_enrich_at: dict[str, float] = {}
        self._native_last: dict[str, str] = {}
        self._native_inventory_at: dict[str, float] = {}

    def _silence_key(self, bot_id: str, session_id: str, user_id: str) -> str:
        # 按「bot + 用户」全局静默；用户说闭嘴后换群也不追着回。
        return "|".join((str(bot_id or ""), str(user_id or "")))

    def _silence_store(self) -> dict[str, float]:
        if self._silence is not None:
            return self._silence
        data: dict[str, float] = {}
        try:
            raw = json.loads(self._silence_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                now = time.time()
                data = {
                    str(key): float(value)
                    for key, value in raw.items()
                    if isinstance(value, (int, float)) and float(value) > now
                }
        except (OSError, ValueError, TypeError):
            data = {}
        self._silence = data
        return data

    def _save_silence(self) -> None:
        if self._silence is None:
            return
        try:
            self._silence_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._silence_path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(self._silence, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self._silence_path)
        except OSError:
            logger.warning("silence state save failed", exc_info=True)

    def _is_silenced(self, bot_id: str, session_id: str, user_id: str) -> bool:
        if not user_id:
            return False
        key = self._silence_key(bot_id, session_id, user_id)
        until = self._silence_store().get(key, 0.0)
        if until <= time.time():
            if key in self._silence:
                self._silence.pop(key, None)
                self._save_silence()
            return False
        return True

    def _silence_user(self, bot_id: str, session_id: str, user_id: str) -> None:
        if not user_id:
            return
        key = self._silence_key(bot_id, session_id, user_id)
        self._silence_store()[key] = time.time() + SILENCE_SECONDS
        self._save_silence()
        logger.info("user silenced for %ss bot=%s session=%s user=%s", SILENCE_SECONDS, bot_id, session_id, user_id)

    async def _recall_later(self, adapter, bot: dict, receipts: list[dict], delay: float) -> None:
        try:
            await asyncio.sleep(max(1.0, float(delay)))
            for item in receipts:
                message_id = str((item or {}).get("message_id") or "").strip()
                if not message_id:
                    continue
                try:
                    await adapter.invoke("message.recall", bot, {"message_id": message_id}, command_id=None)
                except Exception:
                    logger.debug("delayed recall failed", exc_info=True)
        except asyncio.CancelledError:
            raise

    @staticmethod
    def _raw_bot_config(bot: dict) -> dict:
        raw = (bot or {}).get("config")
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str) and raw.strip():
            try:
                parsed = json.loads(raw)
            except (ValueError, TypeError):
                return {}
            return parsed if isinstance(parsed, dict) else {}
        return {}

    def _voice_overrides(self, bot: dict) -> dict:
        """机器人显式写过的音色相关键，不含 resolve_config 补进来的默认值。"""
        return {
            str(key): value
            for key, value in self._raw_bot_config(bot).items()
            if str(key).startswith("voice_") or str(key).startswith("tts_")
        }

    @staticmethod
    def _finalize_reply(text: str, *, max_chars: int | None = None, profile: dict | None = None, pretty: bool = False) -> str:
        if isinstance(profile, dict) and profile.get("humanize_enabled") is False:
            return str(text or "")
        return finalize_reply(text, max_chars=max_chars, pretty=pretty)

    def _llm_cfg(self) -> tuple[str, str, str]:
        s = self._settings
        key = (
            (getattr(s, "provider_keys", {}) or {}).get(s.llm_provider or "")
            or s.llm_key
            or _read_env_key(s.llm_key_file, s.llm_key_name)
        )
        return s.llm_base, s.llm_model, key

    @property
    def enabled(self) -> bool:
        return bool(self._settings.ai_enabled and self._llm_cfg()[2])

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "model": self._settings.llm_model,
            "base": self._settings.llm_base,
            "has_key": bool(self._llm_cfg()[2]),
            "require_mention": self._settings.ai_require_mention,
            "cooldown_seconds": self._settings.ai_cooldown,
        }

    async def _remember_event_users(self, *, bot: dict, payload: dict, group_id: str, is_group: bool) -> None:
        """记录发言人 QQ 号/昵称，以及被 @ 的其他群友；不阻塞回复。"""
        if self._persona_memory is None:
            return
        user = payload.get("user") or {}
        user_id = str(user.get("id") or "")
        nickname = str(user.get("name") or "")
        role_id = self._role_id(bot)
        cfg = bot.get("config") or {}
        days = int(cfg.get("memory_keep_days") or getattr(getattr(self, "_settings", None), "user_memory_days", 30) or 30)
        if days < 0:
            days = 0
        if user_id and user_id != str(payload.get("self_id") or ""):
            await self._persona_memory.remember_user(
                role_id=role_id,
                person_id=user_id,
                nickname=nickname,
                source="message",
                retention_days=days,
            )
        mentions = [str(x) for x in (payload.get("mentions") or []) if str(x).strip()]
        own_ids = {str(payload.get("self_id") or "")}
        own_ids.update(str(cfg.get(k) or "") for k in ("uin", "self_id"))
        mention_ids = [x for x in mentions if x not in own_ids and x != user_id]
        for mid in mention_ids:
            await self._persona_memory.remember_user(
                role_id=role_id,
                person_id=mid,
                nickname="",
                source="mention",
                retention_days=days,
            )
        if is_group and group_id and mention_ids:
            key = str(bot.get("id") or "") + ":" + str(group_id)
            if time.time() - float(self._profile_enrich_at.get(key, 0) or 0) > 600:
                self._profile_enrich_at[key] = time.time()
                task = asyncio.create_task(
                    self._enrich_group_profiles(bot, group_id, set(mention_ids)),
                    name="ccp-profile-enrich",
                )
                self._profile_tasks.add(task)
                task.add_done_callback(self._profile_tasks.discard)

    async def _enrich_group_profiles(self, bot: dict, group_id: str, wanted: set[str]) -> None:
        """闲时补全被 @ 群友的名片/基础资料；QZone 说说需要额外授权，不在这里抓。"""
        await asyncio.sleep(8)
        try:
            adapter = self._adapter_getter()
            result = await adapter.invoke(
                "get_group_member_list", bot, {"group_id": str(group_id)}, command_id=None
            )
            rows = []
            if isinstance(result, dict):
                rows = result.get("data") or result.get("members") or result.get("items") or []
            if not isinstance(rows, list):
                return
            role_id = self._role_id(bot)
            for item in rows:
                if not isinstance(item, dict):
                    continue
                user_id = str(item.get("user_id") or "")
                if user_id not in wanted:
                    continue
                profile = {
                    "nickname": str(item.get("nickname") or ""),
                    "card": str(item.get("card") or ""),
                    "sex": str(item.get("sex") or ""),
                    "age": item.get("age"),
                    "area": str(item.get("area") or ""),
                    "group_role": str(item.get("role") or ""),
                    "join_time": item.get("join_time"),
                    "last_sent_time": item.get("last_sent_time"),
                    "source": "group_member_list",
                }
                await self._persona_memory.remember_user(
                    role_id=role_id,
                    person_id=user_id,
                    nickname=str(item.get("card") or item.get("nickname") or ""),
                    source="profile_enrich",
                    profile=profile,
                    retention_days=int((bot.get("config") or {}).get("memory_keep_days") or getattr(getattr(self, "_settings", None), "user_memory_days", 30) or 30),
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("profile enrichment failed", exc_info=True)

    async def handle(self, event: dict) -> None:
        if not self.enabled:
            return
        payload = event.get("payload") or {}
        if payload.get("skipped") in {"paused", "off_shift"}:
            # paused/off_shift 期间入站只落库留痕，绝不能补回复或调 LLM。
            return
        chat = payload.get("chat") or {}
        raw_text = str(payload.get("text") or "")
        if "<img" in raw_text:
            # QQ 客户端偶尔把本地表情图塞成 <img src="file://...">，
            # 不能把整段 HTML 当正文丢给模型。
            raw_text = re.sub(r"<img[^>]*>", "[图片]", raw_text, flags=re.I)
        text = raw_text.strip()
        if not text and not bool(payload.get("at_me")):
            return
        if not text:
            text = "（对方@了你，但没有写正文，请结合上下文自然回应）"
        is_group = chat.get("type") == "group"
        if payload.get("user", {}).get("id") == str((payload.get("self_id") or "")):
            return
        if is_group:
            if text.startswith("[CQ:") and CQ_MEDIA_RE.match(text):
                return
            if bool(payload.get("is_bot")):
                return

        session_id = event.get("session_id") or ""
        bot = await self._bots.get(event.get("bot_id"))
        if bot is None or bot.get("work_state") == "paused":
            return
        if self._native_faces is not None:
            try:
                await self._native_faces.capture(
                    bot, payload,
                    session_id=session_id,
                    user_id=str((payload.get("user") or {}).get("id") or ""),
                )
                await self._native_faces.feedback_on_text(
                    bot, session_id, text, self._adapter_getter()
                )
            except Exception:
                logger.debug("native face capture/feedback failed", exc_info=True)

        if not is_group:
            cfg_p = bot.get("config") or {}
            sender = str((payload.get("user") or {}).get("id") or "")
            blacklist = {str(x) for x in (cfg_p.get("private_blacklist") or []) if str(x).strip()}
            if sender and sender in blacklist:
                return
            if str(cfg_p.get("private_mode") or "all") == "whitelist":
                allow = {str(x) for x in (cfg_p.get("private_uins") or []) if str(x).strip()}
                if sender not in allow:
                    return
        try:
            uid = str((payload.get("user") or {}).get("id") or "")
            known = set()
            for other in await self._bots.list():
                c = other.get("config") or {}
                for key in ("uin", "self_id"):
                    if c.get(key):
                        known.add(str(c[key]))
            if uid and uid in known:
                if not is_group:
                    return
                gkey = str(chat.get("id") or "")
                now = time.time()
                times = [x for x in _BOT_MSG_TIMES.get(gkey, []) if now - x < 300]
                if len(times) >= 5:
                    return
                times.append(now)
                _BOT_MSG_TIMES[gkey] = times
        except Exception:
            pass

        # 群聊里直接叫名字（不带 @）也视为点名，避免用户必须每次 @。
        if is_group and not bool(payload.get("at_me")):
            bot_name = str(bot.get("name") or (bot.get("config") or {}).get("nickname") or "").strip()
            if bot_name and bot_name in text:
                payload["at_me"] = True
                payload["at_me_by_name"] = True

        group_id = self._group_id(session_id)
        user_id = str((payload.get("user") or {}).get("id") or "")
        try:
            await self._remember_event_users(bot=bot, payload=payload, group_id=group_id, is_group=is_group)
        except Exception:
            logger.debug("remember event users failed", exc_info=True)
        if self._is_silenced(str(bot.get("id") or ""), session_id, user_id):
            return
        # 被 @ 后明确说“不要说话”：静默 30 分钟，连“好”都不回。
        if user_id and (bool(payload.get("at_me")) or not is_group) and is_stop_request(text):
            self._silence_user(str(bot.get("id") or ""), session_id, user_id)
            return
        group_policy: dict | None = None
        if is_group:
            cfg0 = bot.get("config") or {}
            blacklist = {str(x) for x in (cfg0.get("group_blacklist") or []) if str(x)}
            if group_id and group_id in blacklist:
                return
            mode = str(cfg0.get("groups_mode") or "whitelist")
            allowed = {str(x) for x in (cfg0.get("groups") or []) if str(x)}
            if mode == "whitelist":
                if session_id.startswith("wechat:group:") and (not allowed or group_id not in allowed):
                    return
                if allowed and group_id not in allowed:
                    return
            if mode == "all" or session_id.startswith("wechat:group:") or session_id.startswith("wecom_aibot:group:"):
                group_policy = {
                    "enabled": True,
                    "proactive_enabled": True,
                    "hourly_cap": 20,
                    "daily_cap": 200,
                }
        if is_group and group_policy is None:
            group_policy = await self._group_policy_for(bot, session_id, is_group=True)
            if group_policy is None:
                # 机器人配置里已发现的群，首次收到消息时自动授权，避免群聊被静默丢弃。
                cfg0 = bot.get("config") or {}
                known = {str(x) for x in (cfg0.get("discovered_groups") or [])}
                if group_id and group_id in known and self._groups is not None:
                    try:
                        await self._groups.upsert(
                            group_id,
                            {
                                "bot_id": str(bot.get("id") or ""),
                                "name": str((cfg0.get("group_names") or {}).get(group_id) or ""),
                                "enabled": True,
                                "proactive_enabled": True,
                                "hourly_cap": 20,
                                "daily_cap": 200,
                            },
                            actor="system",
                        )
                        group_policy = await self._group_policy_for(bot, session_id, is_group=True)
                    except Exception:
                        logger.exception("auto authorize group failed: %s", group_id)
                if group_policy is None:
                    return
        cfg = resolve_config(bot, group_policy)
        # 音色只认机器人显式写过的 voice_*/tts_* 键；resolve_config 会补上代码默认的
        # tts_voice，若直接拿它判断音色，全局选好的音色会被默认值压掉。
        voice_cfg = self._voice_overrides(bot)
        if not cfg.get("ai_enabled", True):
            return
        hist_limit = max(2, min(100, int(cfg.get("history_limit") or self._settings.ai_history)))
        # 单 bot 能力开关：@回复关闭时，群内被 @ 也不回；私聊不受此开关影响。
        if is_group and bool(payload.get("at_me")) and not bool(
            cfg.get("mention_reply_enabled", True)
        ):
            return
        # 识图关闭时丢弃图片，避免把图片交给不支持视觉的模型；视觉接入后再打开。
        if not bool(cfg.get("vision_enabled", False)):
            payload.pop("images", None)
            payload.pop("image_urls", None)
        bot = {
            **bot,
            "config": cfg,
            "persona": str(cfg.get("persona") or bot.get("persona") or ""),
        }
        missed = payload.get("missed_call") if isinstance(payload.get("missed_call"), dict) else None
        if missed and not is_group and bool(cfg.get("missed_call_enabled", True)):
            reply = str(cfg.get("missed_call_reply") or "刚才没接到，稍后回你。").strip()
            if reply:
                adapter = self._adapter_getter()
                if adapter is not None:
                    try:
                        await adapter.invoke(
                            "message.send",
                            bot,
                            {"text": reply, "session_id": session_id,
                             "segments": [{"type": "text", "data": {"text": reply}}]},
                            command_id=None,
                        )
                    except Exception:
                        logger.info("missed call reply failed", exc_info=True)
                return

        settings_row = await self._db.query_one(
            "SELECT ai_enabled, prompt FROM chat_settings WHERE session_id = ?", [session_id]
        )
        chat_prompt = ""
        if settings_row is not None:
            if not int(settings_row.get("ai_enabled") or 0):
                return
            chat_prompt = str(settings_row.get("prompt") or "")

        if (
            self._native_faces is not None
            and bool(cfg.get("emoji_enabled"))
            and (not is_group or bool(payload.get("at_me")))
            and imitate_intent(text)
        ):
            media = await self._native_faces.pick_image(
                bot["id"], session_id=session_id, user_id=user_id
            )
            segment = self._native_faces.segment(media) if media else None
            if segment is not None:
                adapter = self._adapter_getter()
                if adapter is not None:
                    try:
                        await adapter.invoke(
                            "message.send",
                            bot,
                            {"text": "", "session_id": session_id, "segments": [segment]},
                            command_id=None,
                        )
                    except Exception:
                        logger.info("imitate image send failed", exc_info=True)
                    return
        if (
            self._native_faces is not None
            and bool(cfg.get("emoji_enabled"))
            and (not is_group or bool(payload.get("at_me")))
            and inventory_intent(text)
        ):
            inv = await self._native_faces.inventory(bot["id"])
            line = (
                "收藏 " + str(inv.get("favorites") or 0) + " 个，"
                "本地 GIF/图 " + str(inv.get("media") or 0) + " 张，"
                "经典表情 " + str(inv.get("classic") or 0) + " 个。"
                "想看收藏说“发收藏”。"
            )
            adapter = self._adapter_getter()
            if adapter is not None:
                try:
                    await adapter.invoke(
                        "message.send", bot,
                        {"text": line, "session_id": session_id,
                         "segments": [{"type": "text", "data": {"text": line}}]},
                        command_id=None,
                    )
                    self._native_inventory_at[session_id] = time.monotonic()
                except Exception:
                    logger.info("inventory reply failed", exc_info=True)
            return
        if (
            self._native_faces is not None
            and bool(cfg.get("emoji_enabled"))
            and (not is_group or bool(payload.get("at_me")))
            and (
                show_favorite_intent(text)
                or (
                    time.monotonic() - self._native_inventory_at.get(session_id, 0) < 300
                    and re.search(r"发|看|收藏|来|要", text)
                )
            )
        ):
            picked = await self._native_faces.pick(bot["id"], prefer="favorite")
            seg = self._native_faces.segment(picked) if picked else None
            adapter = self._adapter_getter()
            if seg is not None and adapter is not None:
                try:
                    await adapter.invoke(
                        "message.send", bot,
                        {"text": "", "session_id": session_id, "segments": [seg]},
                        command_id=None,
                    )
                    await self._native_faces.record_sent(
                        bot["id"], session_id,
                        str((payload.get("user") or {}).get("id") or ""),
                        str(picked.get("kind") or ""), str(picked.get("id") or ""), text,
                    )
                    self._native_inventory_at.pop(session_id, None)
                except Exception:
                    logger.info("show favorite failed", exc_info=True)
            return
        if (
            self._native_faces is not None
            and bool(cfg.get("emoji_enabled"))
            and (not is_group or bool(payload.get("at_me")))
            and emoji_intent(text)
        ):
            prefer = "favorite" if "表情包" in text else "face"
            last_id = self._native_last.get(session_id, "")
            picked = await self._native_faces.pick(
                bot["id"], prefer=prefer, exclude={last_id} if last_id else None
            )
            native_segment = self._native_faces.segment(picked) if picked else None
            if native_segment is not None:
                adapter = self._adapter_getter()
                if adapter is not None:
                    # 收藏表情优先走 SnowLuma 的 send_custom_face，保留收藏样式；
                    # 失败再退回 mface / 经典 face。
                    if str(picked.get("kind") or "") == "favorite" and picked.get("emoji_id"):
                        favorite_args = {"emoji_id": str(picked.get("emoji_id") or "")}
                        if session_id.startswith("qq:group:"):
                            favorite_args["group_id"] = int(session_id.rsplit(":", 1)[-1])
                        elif session_id.startswith("qq:private:"):
                            favorite_args["user_id"] = int(session_id.rsplit(":", 1)[-1])
                        try:
                            await adapter.invoke("send_custom_face", bot, favorite_args, command_id=None)
                            await self._native_faces.record_sent(
                                bot["id"], session_id,
                                str((payload.get("user") or {}).get("id") or ""),
                                str(picked.get("kind") or ""), str(picked.get("id") or ""), text,
                            )
                            self._native_last[session_id] = str(picked.get("id") or "")
                            return
                        except Exception:
                            logger.info("send_custom_face failed; fallback to mface/face", exc_info=True)
                    try:
                        await adapter.invoke(
                            "message.send",
                            bot,
                            {
                                "text": "给你",
                                "session_id": session_id,
                                "segments": [
                                    {"type": "text", "data": {"text": "给你"}},
                                    native_segment,
                                ],
                            },
                            command_id=None,
                        )
                        await self._native_faces.record_sent(
                            bot["id"], session_id,
                            str((payload.get("user") or {}).get("id") or ""),
                            str(picked.get("kind") or ""), str(picked.get("id") or ""), text,
                        )
                    except Exception:
                        logger.info("explicit native face send failed; retry classic face", exc_info=True)
                        fallback = await self._native_faces.pick(bot["id"], prefer="face")
                        fallback_segment = self._native_faces.segment(fallback) if fallback else None
                        if fallback_segment is not None:
                            try:
                                await adapter.invoke(
                                    "message.send",
                                    bot,
                                    {"text": "", "session_id": session_id, "segments": [fallback_segment]},
                                    command_id=None,
                                )
                            except Exception:
                                logger.info("native face fallback failed", exc_info=True)
                    self._native_last[session_id] = str(picked.get("id") or "")
                    return
        allowed, strategy_id = decide(
            bot=bot,
            event=event,
            text=text,
            is_group=is_group,
            at_me=bool(payload.get("at_me")),
            mentions=list(payload.get("mentions") or []),
            store=self._strategies,
            limiter=self._limiter,
            fallback_mention=bool(cfg.get("ai_require_mention", True)),
            group_policy=group_policy,
        )
        if not allowed:
            return
        if strategy_id in {"faq", "ambient", "companion", "unlimited", "burst"} and cfg.get("proactive_enabled") is False:
            return
        # 连回两条后冷却：仅对未 @ / 未喊昵称的群消息生效。
        if is_group and str(cfg.get("strategy_proactive") or "") == "burst":
            burst_key = str(bot.get("id") or "") + ":" + str(group_id or "")
            now_burst = time.time()
            if bool(payload.get("at_me")):
                _BURST_STATE.pop(burst_key, None)
            else:
                try:
                    cooldown = max(5, min(3600, int(cfg.get("burst_cooldown_seconds") or 60)))
                except (TypeError, ValueError):
                    cooldown = 60
                st = _BURST_STATE.setdefault(burst_key, {"count": 0, "cooldown_until": 0.0})
                if now_burst < float(st.get("cooldown_until") or 0):
                    return
                if int(st.get("count") or 0) >= 2:
                    st["cooldown_until"] = now_burst + cooldown
                    st["count"] = 0
                    return
                st["count"] = int(st.get("count") or 0) + 1
        s = self._settings
        if is_group and str(getattr(s, "group_reply_mode", "each") or "each") == "leader":
            leader = str(getattr(s, "group_leader_bot_id", "") or "")
            if leader and str(bot.get("id") or "") != leader:
                return
        if is_group and not bool(payload.get("at_me")):
            now = time.time()
            if now - float(_GROUP_REPLY_LOCK.get(group_id, 0) or 0) < 15:
                return
            _GROUP_REPLY_LOCK[group_id] = now
        proactive_ids = {"faq", "ambient", "companion"}
        if (
            is_group
            and group_policy is not None
            and self._groups is not None
            and strategy_id in proactive_ids
        ):
            if not await self._groups.quota_allow(
                group_id,
                bot["id"],
                hourly_cap=int(group_policy.get("hourly_cap") or 0),
                daily_cap=int(group_policy.get("daily_cap") or 0),
            ):
                return
        role_id = self._role_id(bot)
        person_id = str((payload.get("user") or {}).get("id") or "")
        nickname = str((payload.get("user") or {}).get("name") or "")
        current_msg_id = str(payload.get("platform_msg_id") or "")
        if not str(bot.get("persona") or "").strip() and self._persona_memory is not None:
            # 迁移兜底：启动时 ensure_persona_per_bot 会把角色人设复制到每个 bot；
            # 这里只处理迁移前/新建但未填人设的空槽，避免回复变成无身份默认值。
            try:
                fallback_persona = await self._persona_memory.persona(role_id)
            except Exception:
                fallback_persona = ""
            if str(fallback_persona or "").strip():
                bot = {**bot, "persona": str(fallback_persona)}
        memory_meta: dict = {}
        memory_ms = 0
        bot_for_chat = bot
        eternal_on = bool(self._eternal is not None and getattr(self._eternal, "enabled", False))
        started_memory = time.monotonic()
        if eternal_on and person_id:
            try:
                core_text = await self._eternal.core_prompt(host=bot["id"])
                hits = await self._eternal.recall(text, host=bot["id"], scene="group" if is_group else "private")
                block = self._eternal.format_context(hits)
                if core_text:
                    block = core_text + ("\n\n" + block if block else "")
                if block:
                    chat_prompt = (chat_prompt + "\n\n" + block).strip()
                memory_meta = {
                    "engine": "memory-eternal",
                    "hits": len(hits),
                    "core": bool(core_text),
                    "knowledge": any(h.get("memtype") == "knowledge" for h in hits)
                    or classify_memory(text) == "knowledge",
                }
            except Exception:
                logger.warning("memory-eternal context failed", exc_info=True)
        # 即使 memory-eternal 在线，也同时读本地结构化人物/群事实；
        # 否则“记住某个人”只剩原始消息卡片，检索命中率接近 0。
        if self._memory_enabled() and person_id:
            try:
                local_block, local_meta = await self._persona_memory.prepare(
                    role_id=role_id,
                    person_id=person_id,
                    session_id=session_id,
                    nickname=nickname,
                    query=text,
                    current_msg_id=current_msg_id,
                )
                if local_block:
                    chat_prompt = (chat_prompt + "\n\n" + local_block).strip()
                if memory_meta:
                    memory_meta["facts"] = int(local_meta.get("facts") or 0)
                    memory_meta["recent"] = int(local_meta.get("recent") or 0)
                    memory_meta["local_engine"] = "persona-memory"
                    if local_meta.get("fact_ids"):
                        memory_meta["fact_ids"] = local_meta["fact_ids"]
                else:
                    memory_meta = dict(local_meta)
            except Exception:
                logger.warning("memory context build failed", exc_info=True)
        # @ 到别人时，不要等用户再 @ 一次才知道是谁；直接从人物库取资料。
        if self._persona_memory is not None:
            own = {str(payload.get("self_id") or "")}
            own.update(str((bot.get("config") or {}).get(k) or "") for k in ("uin", "self_id"))
            mentioned_ids = [
                str(x) for x in (payload.get("mentions") or [])
                if str(x) and str(x) not in own
            ]
            current_user = str((payload.get("user") or {}).get("id") or "")
            mentioned_ids = [x for x in mentioned_ids if x != current_user]
            if mentioned_ids:
                try:
                    mention_block = await self._persona_memory.mentioned_context(role_id, mentioned_ids)
                    if mention_block:
                        chat_prompt = (chat_prompt + "\n\n" + mention_block).strip()
                        if memory_meta:
                            memory_meta["mentioned"] = len(mentioned_ids)
                except Exception:
                    logger.debug("mentioned context failed", exc_info=True)
        memory_ms = int((time.monotonic() - started_memory) * 1000)
        self._last_reply_at[session_id] = now_ms()
        try:
            await self._ingest.emit([
                {
                    "ts": now_ms(),
                    "bot_id": bot["id"],
                    "platform": bot["platform"],
                    "kind": "strategy.hit",
                    "session_id": session_id,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {"strategy": strategy_id, "at_me": bool(payload.get("at_me"))},
                }
            ])
        except Exception:
            logger.debug("strategy.hit emit failed", exc_info=True)
        history = await self._db.query(
            "SELECT role, sender, content, platform_msg_id, meta FROM messages WHERE session_id = ?"
            " ORDER BY ts DESC LIMIT ?",
            [session_id, hist_limit],
        )
        history.reverse()
        if self._memory_enabled():
            history = self._persona_memory.filter_person_history(history, person_id, nickname)
            if memory_meta.get("suppressed_terms"):
                history = self._persona_memory.filter_history(
                    history, list(memory_meta.get("suppressed_terms") or [])
                )

        started = time.monotonic()
        web_expected = self._web_expected(bot, text)
        passive = (not is_group) or bool(payload.get("at_me")) or is_question(text)
        token = _CURRENT_SESSION.set(session_id)
        chat_task = asyncio.create_task(self._chat(bot_for_chat, history, text, chat_prompt, images=payload.get("image_urls") or payload.get("images") or []))
        logger.debug("chat task created session=%s history=%d", session_id, len(history))
        notice_sent = False
        try:
            done, _pending = await asyncio.wait({chat_task}, timeout=WEB_NOTICE_SECONDS)
            if not done and web_expected and passive:
                # 不发机器占位语；等最终结果。
                pass
            remaining = max(0.1, WEB_DEADLINE_SECONDS - (time.monotonic() - started))
            reply, tokens_in, tokens_out = await asyncio.wait_for(chat_task, timeout=remaining)
        except asyncio.TimeoutError:
            chat_task.cancel()
            try:
                await chat_task
            except (asyncio.CancelledError, Exception):
                pass
            reply = WEB_TIMEOUT_TEXT if web_expected else WEB_TIMEOUT_PLAIN
            tokens_in, tokens_out = 0, 0
            try:
                await self._ingest.emit(
                    [
                        {
                            "ts": now_ms(),
                            "bot_id": bot["id"],
                            "platform": bot["platform"],
                            "kind": "web.timeout",
                            "session_id": session_id,
                            "trace_id": new_id("tr"),
                            "level": "warn",
                            "payload": {
                                "query": build_query(text)[:120],
                                "deadline_seconds": WEB_DEADLINE_SECONDS,
                                "elapsed_ms": int((time.monotonic() - started) * 1000),
                            },
                        }
                    ]
                )
            except Exception:
                logger.debug("web.timeout emit failed", exc_info=True)
        except CostControlError as exc:
            logger.warning("cost control blocked ai reply: %s %s", exc.code, exc.message)
            return
        except Exception as exc:
            logger.exception("ai reply failed")
            try:
                await self._ingest.emit(
                    [
                        {
                            "ts": now_ms(),
                            "bot_id": bot["id"],
                            "platform": bot["platform"],
                            "kind": "llm.call.failed",
                            "session_id": session_id,
                            "trace_id": new_id("tr"),
                            "level": "error",
                            "payload": {
                                "error_type": type(exc).__name__,
                                "error": str(exc)[:500],
                                "model": str((bot.get("config") or {}).get("llm_model") or ""),
                            },
                        }
                    ]
                )
            except Exception:
                logger.debug("llm failure event emit failed", exc_info=True)
            if not notice_sent:
                try:
                    await self._send_notice(
                        bot,
                        session_id,
                        "刚才模型服务抖了一下，能再发一次吗？",
                    )
                except Exception:
                    logger.debug("generic fallback notice failed", exc_info=True)
            if notice_sent:
                try:
                    await self._send_notice(bot, session_id, WEB_TIMEOUT_TEXT)
                except Exception:
                    logger.debug("web fallback notice failed", exc_info=True)
            return
        finally:
            _CURRENT_SESSION.reset(token)
        latency_ms = int((time.monotonic() - started) * 1000)
        ai_sticker_query = ""
        sticker_marker = re.search(r"\[\[sticker[:：]\s*([^\]]{1,30})\]\]", reply or "")
        if sticker_marker:
            ai_sticker_query = sticker_marker.group(1).strip()
            reply = re.sub(r"\[\[sticker[:：][^\]]*\]\]", "", reply).strip()
        if not reply:
            if notice_sent:
                try:
                    await self._send_notice(bot, session_id, WEB_TIMEOUT_TEXT)
                except Exception:
                    logger.debug("web fallback notice failed", exc_info=True)
            return

        # B：拟人化收口 + 字数口径；D：知识类回答按窗口推荐一次。
        persona_profile = (
            cfg.get("persona_profile")
            if isinstance(cfg.get("persona_profile"), dict) and cfg.get("persona_profile")
            else (bot.get("persona_profile") if isinstance(bot.get("persona_profile"), dict) else {})
        )
        reply_policy = cfg.get("reply_policy") if isinstance(cfg.get("reply_policy"), dict) else {}
        configured_max = reply_policy.get("max_chars")
        if not isinstance(configured_max, int) or configured_max <= 0:
            configured_max = cfg.get("reply_max_chars")
        if not isinstance(configured_max, int) or configured_max <= 0:
            configured_max = persona_profile.get("length_max") if isinstance(persona_profile, dict) else None
        if not isinstance(configured_max, int) or configured_max <= 0:
            configured_max = 10000
        reply = self._finalize_reply(reply, max_chars=configured_max, profile=persona_profile, pretty=bool(cfg.get("pretty_reply", True)))
        knowledge = bool(memory_meta.get("knowledge")) or classify_memory(text) == "knowledge"
        if self._recommend is not None:
            reply, recommended = await self._recommend.maybe_append(
                reply, bot_id=bot["id"], group_id=group_id, knowledge=knowledge
            )
            if recommended:
                reply = self._finalize_reply(reply, max_chars=80, profile=persona_profile)
        # E：只在显式开启招募的授权群、被 @ 或话题相关时说一句；每小时 <= 2。
        if is_group and group_policy is not None and self._recruit is not None and self._groups is not None:
            line = self._recruit.line_for(
                text=text, at_me=bool(payload.get("at_me")), group_policy=group_policy
            )
            if line and await self._groups.recruit_allow(group_id, bot["id"]):
                reply = self._finalize_reply(
                    reply + "\n" + line, max_chars=80, profile=persona_profile
                )
                await self._groups.quota_record(group_id, bot["id"], kind="recruit")

        adapter = self._adapter_getter()
        if adapter is None:
            return
        voice_segment = None
        if (
            self._voice is not None
            and bool(cfg.get("voice_enabled"))
            and (not is_group or bool(payload.get("at_me")))
            and voice_intent(text)
        ):
            try:
                synth = await self._voice.synthesize(reply, {**bot, "config": voice_cfg})
                if synth.get("ok") and synth.get("path"):
                    if synth.get("fallback"):
                        logger.warning(
                            "voice fell back bot=%s wanted=%s reason=%s",
                            bot.get("id", ""), synth.get("wanted_voice", ""),
                            synth.get("fallback_reason", ""),
                        )
                    # NapCat/OneBot 的 record.file 需要 URL 或 base64://；
                    # 直接传 Windows 路径会报「识别URL失败」。
                    record_file = str(synth["path"])
                    try:
                        record_file = "base64://" + base64.b64encode(Path(record_file).read_bytes()).decode("ascii")
                    except OSError:
                        logger.warning("voice record read failed path=%s", synth.get("path"))
                    voice_segment = {"type": "record", "data": {"file": record_file}}
                elif synth.get("error"):
                    logger.warning("voice synth returned error bot=%s: %s", bot.get("id", ""), synth.get("error"))
            except Exception:
                logger.info("voice synth failed; fallback text", exc_info=True)
        native_segment: dict | None = None
        picked = None
        if voice_segment is None and (
            self._native_faces is not None
            and bool(cfg.get("emoji_enabled"))
            and (not is_group or bool(payload.get("at_me")))
            and emoji_intent(text)
        ):
            try:
                prefer = "favorite" if "表情包" in text else "face"
                last_id = self._native_last.get(session_id, "")
                picked = await self._native_faces.pick(
                    bot["id"], prefer=prefer, exclude={last_id} if last_id else None
                )
                native_segment = self._native_faces.segment(picked) if picked else None
            except Exception:
                logger.debug("native face pick failed", exc_info=True)
        if (
            native_segment is None
            and not ai_sticker_query
            and self._native_faces is not None
            and bool(cfg.get("emoji_enabled"))
            and (not is_group or bool(payload.get("at_me")))
            and emotion_intent(text)
        ):
            try:
                # 普通聊天情绪触发优先发账号收藏表情包；没有收藏再回退经典脸。
                last_id = self._native_last.get(session_id, "")
                picked = await self._native_faces.pick(
                    bot["id"], prefer="favorite", exclude={last_id} if last_id else None
                )
                if picked:
                    native_segment = self._native_faces.segment(picked)
                else:
                    hits = await self._native_faces.search(bot["id"], emotion_intent(text), limit=3)
                    if hits:
                        picked = hits[0]
                        native_segment = self._native_faces.segment(picked)
                    else:
                        picked = await self._native_faces.pick(bot["id"], prefer="face")
                        native_segment = self._native_faces.segment(picked) if picked else None
            except Exception:
                logger.debug("emotion sticker fallback failed", exc_info=True)
        if (
            native_segment is None
            and ai_sticker_query
            and self._native_faces is not None
            and bool(cfg.get("emoji_enabled"))
            and (not is_group or bool(payload.get("at_me")))
        ):
            try:
                last_id = self._native_last.get(session_id, "")
                picked = await self._native_faces.pick(
                    bot["id"], prefer="favorite", exclude={last_id} if last_id else None
                )
                if picked:
                    native_segment = self._native_faces.segment(picked)
                else:
                    hits = await self._native_faces.search(bot["id"], ai_sticker_query, limit=5)
                    if hits:
                        picked = hits[0]
                        native_segment = self._native_faces.segment(picked)
            except Exception:
                logger.debug("ai sticker search failed", exc_info=True)
        parts = [] if voice_segment is not None else (split_reply(reply) if is_group else [reply])
        ack: dict = {}
        try:
            for index, part in enumerate(parts):
                at_qq = ""
                if is_group and payload.get("at_me") and index == 0:
                    at_qq = str((payload.get("user") or {}).get("id") or "")
                reply_to = ""
                if is_group and index == 0 and (payload.get("at_me") or is_question(text)):
                    reply_to = str(payload.get("platform_msg_id") or "")
                args: dict = {
                    "text": part,
                    "session_id": session_id,
                    "segments": build_segments(part, at_qq=at_qq, reply_to=reply_to),
                }
                ack = await adapter.invoke(
                    "message.send",
                    bot,
                    args,
                    command_id=None,
                )
                if index < len(parts) - 1:
                    await asyncio.sleep(0.8 + random.random() * 0.7)
            if voice_segment is not None:
                try:
                    await adapter.invoke(
                        "message.send",
                        bot,
                        {"text": "", "session_id": session_id, "segments": [voice_segment]},
                        command_id=None,
                    )
                except Exception:
                    logger.info("voice send failed; fallback text", exc_info=True)
                    if reply:
                        await adapter.invoke(
                            "message.send", bot,
                            {"text": reply, "session_id": session_id,
                             "segments": build_segments(reply)},
                            command_id=None,
                        )
            if native_segment:
                try:
                    await adapter.invoke(
                        "message.send",
                        bot,
                        {"text": "", "session_id": session_id, "segments": [native_segment]},
                        command_id=None,
                    )
                    if picked:
                        await self._native_faces.record_sent(
                            bot["id"], session_id,
                            str((payload.get("user") or {}).get("id") or ""),
                            str(picked.get("kind") or ""), str(picked.get("id") or ""),
                            text,
                        )
                    self._native_last[session_id] = str((picked or {}).get("id") or "")
                except Exception:
                    logger.info("native face send failed; text already sent", exc_info=True)
        except Exception:
            logger.exception("ai reply send failed")
            return

        if is_group and not bool(payload.get("at_me")) and bool(cfg.get("recall_no_mention")):
            receipts = ack.get("receipts") if isinstance(ack, dict) else None
            if receipts:
                try:
                    task = asyncio.create_task(
                        self._recall_later(adapter, bot, receipts, float(cfg.get("recall_delay_seconds") or 30))
                    )
                    self._memory_tasks.add(task)
                    task.add_done_callback(self._memory_tasks.discard)
                except Exception:
                    logger.debug("schedule recall failed", exc_info=True)

        if (
            is_group
            and group_policy is not None
            and self._groups is not None
            and strategy_id in proactive_ids
        ):
            await self._groups.quota_record(group_id, bot["id"])

        event_payload = {
            "model": (getattr(self, "last_call", None) or {}).get("model")
            or cfg.get("llm_model")
            or self._settings.llm_model,
            "meta": getattr(self, "last_call", None) or {},
            "latency_ms": latency_ms,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "reply": reply[:200],
            "sent": ack.get("sent") if isinstance(ack, dict) else None,
        }
        if memory_meta:
            event_payload["memory_ms"] = memory_ms
            event_payload["memory"] = memory_meta
        await self._ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": bot["id"],
                    "platform": bot["platform"],
                    "kind": "llm.call.completed",
                    "session_id": session_id,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": event_payload,
                }
            ]
        )
        try:
            assistant_meta = {"model": self._settings.llm_model}
            if self._memory_enabled():
                assistant_meta["person_id"] = person_id
            await self._ingest._writer.sql(
                """
                INSERT INTO messages
                  (bot_id, session_id, platform_msg_id, role, sender, content, content_type, ts, meta)
                VALUES (?, ?, ?, 'assistant', ?, ?, 'text', ?, ?)
                """,
                [
                    bot["id"],
                    session_id,
                    new_id("ai"),
                    bot.get("name"),
                    reply,
                    now_ms(),
                    json.dumps(assistant_meta, ensure_ascii=False),
                ],
            )
        except Exception:
            logger.debug("store assistant message failed", exc_info=True)

        if eternal_on and person_id:
            self._spawn_eternal_write(
                host=bot["id"],
                text=text,
                session_id=session_id,
                group_id=group_id,
                person_id=person_id,
                bot_uin=str((bot.get("config") or {}).get("uin") or (bot.get("config") or {}).get("self_id") or ""),
                bot_name=str(bot.get("name") or ""),
                nickname=nickname,
                is_group=is_group,
                platform=str(bot.get("platform") or "qq"),
            )
        if self._memory_enabled() and person_id:
            # 本地结构化抽取与 memory-eternal 并行：原始卡片用于检索，
            # person_facts/group_facts 用于“记住这个人是谁”。
            transcript = [{"role": "user", "content": text}]
            self._spawn_memory_extract(
                role_id=role_id,
                person_id=person_id,
                group_id=self._group_id(session_id),
                session_id=session_id,
                nickname=nickname,
                source_msg_id=current_msg_id,
                transcript=transcript,
                llm_cfg=self._llm_cfg_for(bot),
                bot_id=bot["id"],
                platform=bot.get("platform") or "qq",
            )
            await self._emit_cost_events()

    def _spawn_eternal_write(self, **kwargs) -> None:
        task = asyncio.create_task(self._run_eternal_write(**kwargs))
        self._memory_tasks.add(task)
        task.add_done_callback(self._memory_tasks.discard)

    async def _run_eternal_write(self, *, host: str, text: str, **kwargs) -> None:
        value = str(text or "").strip()
        if len(value) < 8 or value.startswith(("/", "!")):
            return
        try:
            extra_tags = []
            extra_tags.append("platform:" + str(kwargs.get("platform") or "qq"))
            extra_tags.append("bot:" + str(host))
            if kwargs.get("bot_uin"):
                extra_tags.append("agent:qq:" + str(kwargs["bot_uin"]))
            if kwargs.get("person_id"):
                extra_tags.append("person:qq:" + str(kwargs["person_id"]))
            if kwargs.get("session_id"):
                extra_tags.append("session:" + str(kwargs["session_id"]))
            extra_tags.append("scope:" + ("group" if kwargs.get("is_group") else "private"))
            extra_tags.append("visibility:" + ("public" if kwargs.get("is_group") else "private"))
            if kwargs.get("person_id"):
                extra_tags.append("reply_to:" + str(kwargs["person_id"]))
            if kwargs.get("group_id"):
                extra_tags.append("group:" + str(kwargs["group_id"]))
            if kwargs.get("nickname"):
                extra_tags.append("from:" + str(kwargs["nickname"])[:40])
            result = await self._eternal.write(
                host=host,
                text=value,
                memtype=classify_memory(value),
                source="chatbot:auto",
                extra_tags=extra_tags,
            )
            await self._ingest.emit(
                [
                    {
                        "ts": now_ms(),
                        "bot_id": host,
                        "platform": "qq",
                        "kind": "memory.eternal.write",
                        "session_id": kwargs.get("session_id"),
                        "trace_id": new_id("tr"),
                        "level": "info" if result.get("ok") else "warn",
                        "payload": result,
                    }
                ]
            )
        except Exception:
            logger.warning("memory-eternal write task failed", exc_info=True)

    def _memory_enabled(self) -> bool:
        return bool(
            self._persona_memory is not None
            and getattr(self._persona_memory, "enabled", False)
        )

    def _role_id(self, bot: dict) -> str:
        if self._role_provider is not None:
            try:
                try:
                    provided = str(self._role_provider(bot) or "")
                except TypeError:
                    provided = str(self._role_provider() or "")
                if provided:
                    return provided
            except Exception:
                logger.debug("role provider failed", exc_info=True)
            persona_role = str((bot or {}).get("persona_role_id") or "")
            if persona_role:
                return persona_role
        cfg = (bot or {}).get("config") or {}
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except json.JSONDecodeError:
                cfg = {}
        return str((cfg or {}).get("role_id") or "xiaomeng")

    async def _group_policy_for(
        self, bot: dict, session_id: str, *, is_group: bool
    ) -> dict | None:
        """Return the effective group policy; None means the group stays silent."""
        if not is_group:
            return None
        from .groups import effective_policy

        group_id = self._group_id(session_id)
        if self._group_auth is not None:
            auth_row = await self._group_auth.get(group_id, bot["id"])
            if auth_row is not None:
                return await self._group_auth.policy(bot["id"], group_id)
        return await effective_policy(self._groups, bot, group_id)

    @staticmethod
    def _group_id(session_id: str) -> str:
        text = str(session_id or "")
        if text.startswith("qq:group:"):
            return text.rsplit(":", 1)[-1]
        if text.startswith("feishu:chat:"):
            return text.split(":", 2)[2]
        if text.startswith("wechat:group:") or text.startswith("wecom_aibot:group:"):
            return text.rsplit(":", 1)[-1]
        return ""

    def _spawn_memory_extract(self, **kwargs) -> None:
        task = asyncio.create_task(self._run_memory_extract(**kwargs))
        self._memory_tasks.add(task)
        task.add_done_callback(self._memory_tasks.discard)

    async def _run_memory_extract(self, **kwargs) -> None:
        try:
            await self._persona_memory.extract_and_store(**kwargs)
        except Exception:
            # 抽取是旁路，任何失败只记日志，不影响回复链路。
            logger.warning("memory extract task failed", exc_info=True)

    async def _chat_ark_web(self, base: str, key: str, model: str, system: str, messages: list[dict]) -> tuple[str, int, int]:
        """火山方舟 Responses API + web_search，返回最终文本和 token。"""
        import httpx

        lines = []
        for m in messages:
            role = "用户" if m.get("role") == "user" else ("助手" if m.get("role") == "assistant" else "系统")
            lines.append(role + "：" + str(m.get("content") or ""))
        payload = {
            "model": model,
            "instructions": system,
            "input": "\n".join(lines),
            "tools": [{"type": "web_search"}],
            "max_output_tokens": self._settings.ai_max_tokens,
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=10.0)) as client:
            r = await client.post(
                base.rstrip("/") + "/responses",
                headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                json=payload,
            )
            r.raise_for_status()
            data = r.json()
        texts = []
        for item in data.get("output") or []:
            if item.get("type") == "message":
                for c in item.get("content") or []:
                    if c.get("type") in ("output_text", "text"):
                        texts.append(str(c.get("text") or ""))
        usage = data.get("usage") or {}
        return (
            "".join(texts).strip(),
            int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0),
            int(usage.get("output_tokens") or usage.get("completion_tokens") or 0),
        )

    @staticmethod
    def _mengbot_key() -> str:
        try:
            import json
            from pathlib import Path

            cfg = Path.home() / ".mengbot" / "config.json"
            data = json.loads(cfg.read_text(encoding="utf-8", errors="ignore"))
            for value in (data.get("instances") or {}).values():
                conf = (value or {}).get("config") or {}
                if "apikey.mengbot.vip" in str(conf.get("url") or ""):
                    return str(conf.get("key") or "")
        except Exception:
            pass
        return ""

    def _llm_cfg_for(self, bot: dict | None) -> tuple[str, str, str]:
        cfg = (bot or {}).get("config") or {}
        prov = str(cfg.get("llm_provider") or self._settings.llm_provider or "")
        _ALIAS = {
            "deepseek": "deepseek-v4-flash-ga-260731",
            "deepseek-chat": "deepseek-v4-flash-ga-260731",
            "deepseek-flash": "deepseek-v4-flash-ga-260731",
            "deepseek-v4-flash": "deepseek-v4-flash-ga-260731",
        }
        def _norm(m: str) -> str:
            key = str(m or "").strip()
            return _ALIAS.get(key, key)
        cfg = {**cfg, "llm_model": _norm(str(cfg.get("llm_model") or cfg.get("model") or ""))}
        if not prov or prov == self._settings.llm_provider:
            base, model, key = self._llm_cfg()
            model = str(cfg.get("llm_model") or cfg.get("model") or model)
            return base, self._model_for_bot(bot, model), key
        from ..ai_presets import find

        preset = find(prov) or {}
        base = str(preset.get("base") or self._settings.llm_base or "")
        model = str(
            cfg.get("llm_model") or cfg.get("model") or preset.get("model")
            or self._settings.llm_model or ""
        )
        keys = getattr(self._settings, "provider_keys", {}) or {}
        key = keys.get(prov) or self._settings.llm_key or _read_env_key(
            self._settings.llm_key_file, self._settings.llm_key_name
        )
        if prov == "mengbot":
            key = self._mengbot_key() or key
        return base, self._model_for_bot(bot, model), key

    def _model_for_bot(self, bot: dict | None, model: str) -> str:
        """v4-pro 白名单在出站调用前收口；降级事件留给 _emit_cost_events。"""
        bot_id = str((bot or {}).get("id") or "")
        decision = self._cost.resolve_model(bot_id, model)
        if not decision.details.get("downgraded"):
            return model
        payload = event_for_decision(
            "cost.model.downgraded",
            decision,
            bot_id=bot_id,
            platform=(bot or {}).get("platform"),
            session_id=_CURRENT_SESSION.get() or None,
        )
        self._pending_cost_events.append(payload)
        logger.warning(
            "cost control downgraded model bot=%s requested=%s effective=%s",
            bot_id,
            decision.details.get("requested_model"),
            decision.details.get("effective_model"),
        )
        return str(decision.details.get("effective_model") or model)

    async def _emit_cost_events(self) -> None:
        events = self._pending_cost_events
        self._pending_cost_events = []
        if not events:
            return
        rows = []
        for payload in events:
            item = dict(payload)
            kind = str(item.pop("kind", "cost.event"))
            level = "warn" if kind in {
                "cost.model.downgraded",
                "cost.context.compressed",
                "cost.context.compression_failed",
                "cost.budget.approval_required",
            } else "info"
            rows.append(
                {
                    "ts": now_ms(),
                    "bot_id": item.get("bot_id"),
                    "platform": item.get("platform"),
                    "kind": kind,
                    "session_id": item.get("session_id"),
                    "trace_id": new_id("tr"),
                    "level": level,
                    "payload": item,
                }
            )
        try:
            await self._ingest.emit(rows)
        except Exception:
            logger.warning("cost control event emit failed", exc_info=True)

    async def _prepare_context_messages(self, messages: list[dict], bot: dict | None) -> list[dict]:
        """超过 400k 先确定性压缩；压缩失败终止本轮并记事件。"""
        if not self._cost.config.enabled:
            return messages
        bot_id = str((bot or {}).get("id") or "")
        turn_id = _CURRENT_SESSION.get() or ""
        before = estimate_messages_tokens(messages)
        try:
            decision = self._cost.check_context(before, bot_id=bot_id, turn_id=turn_id)
        except CostControlError as exc:
            if exc.code != "CONTEXT_COMPRESSION_REQUIRED":
                self._pending_cost_events.append(
                    event_for_decision(
                        "cost.context.compression_failed",
                        _error_decision(exc),
                        **exc.details,
                    )
                )
                raise
            decision = None
        if decision is not None:
            return messages
        compression = compress_messages(messages, self._cost.config.context_max_tokens)
        if not compression.ok:
            exc = CostControlError(
                "CONTEXT_COMPRESSION_FAILED",
                f"上下文 {compression.before_tokens} tokens 超过上限，且压缩后仍为 "
                f"{compression.after_tokens} tokens（{compression.reason}）；本轮终止",
                hint="不要发起模型调用；记录 cost.context.compression_failed 事件并收口",
                details={
                    "bot_id": bot_id,
                    "turn_id": turn_id,
                    "before_tokens": compression.before_tokens,
                    "after_tokens": compression.after_tokens,
                    "reason": compression.reason,
                },
            )
            self._pending_cost_events.append(
                event_for_decision("cost.context.compression_failed", _error_decision(exc), **exc.details)
            )
            raise exc
        try:
            compressed_decision = self._cost.check_context(
                before,
                bot_id=bot_id,
                turn_id=turn_id,
                compressed_tokens=compression.after_tokens,
            )
        except CostControlError as exc:
            self._pending_cost_events.append(
                event_for_decision("cost.context.compression_failed", _error_decision(exc), **exc.details)
            )
            raise
        self._pending_cost_events.append(
            event_for_decision(
                "cost.context.compressed",
                compressed_decision,
                bot_id=bot_id,
                session_id=turn_id or None,
                dropped_messages=compression.dropped_messages,
                reason=compression.reason,
            )
        )
        logger.warning(
            "cost control compressed context bot=%s before=%d after=%d dropped=%d",
            bot_id,
            compression.before_tokens,
            compression.after_tokens,
            compression.dropped_messages,
        )
        return compression.messages

    def _web_enabled(self, bot: dict | None) -> bool:
        cfg = (bot or {}).get("config") or {}
        value = bool(getattr(self._settings, "web_search", False))
        if isinstance(cfg.get("web_search"), bool):
            value = bool(cfg["web_search"])
        return value

    def _web_expected(self, bot: dict | None, text: str) -> bool:
        return bool(self._web_enabled(bot) and (extract_urls(text) or needs_web(text)))

    async def _send_notice(self, bot: dict, session_id: str, text: str) -> None:
        adapter = self._adapter_getter()
        if adapter is None:
            return
        try:
            await adapter.invoke(
                "message.send",
                bot,
                {
                    "text": text,
                    "session_id": session_id,
                    "segments": build_segments(text),
                },
                command_id=None,
            )
            await self._ingest.emit(
                [
                    {
                        "ts": now_ms(),
                        "bot_id": bot["id"],
                        "platform": bot.get("platform") or "qq",
                        "kind": "web.notice",
                        "session_id": session_id,
                        "trace_id": new_id("tr"),
                        "level": "info",
                        "payload": {"text": text},
                    }
                ]
            )
        except Exception:
            logger.debug("web notice send failed", exc_info=True)

    async def _post_chat(self, base: str, key: str, payload: dict) -> dict:
        # 3 次短重试：模型网关偶发 429/5xx 很常见，不能让它变成“私聊没回应”。
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    resp = await client.post(
                        f"{base}/chat/completions",
                        headers={
                            "content-type": "application/json",
                            "authorization": f"Bearer {key}",
                        },
                        json=payload,
                    )
                    resp.raise_for_status()
                    return resp.json()
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                    await asyncio.sleep(0.8 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("chat_retry_exhausted")

    async def _post_chat_gated(
        self,
        base: str,
        key: str,
        payload: dict,
        *,
        bot: dict | None,
    ) -> dict:
        """每次模型调用前过预算闸门；未放行时连 HTTP 请求都不发。"""
        bot_id = str((bot or {}).get("id") or "")
        turn_id = _CURRENT_SESSION.get() or ""
        messages = list(payload.get("messages") or [])
        estimated = estimate_call_cost_cny(
            messages,
            int(payload.get("max_tokens") or 0),
            input_price_per_1k_cny=self._cost.config.input_price_per_1k_cny,
            output_price_per_1k_cny=self._cost.config.output_price_per_1k_cny,
        )
        try:
            self._budget.authorize_model_call(
                bot_id=bot_id,
                turn_id=turn_id,
                estimated_cost_cny=estimated,
                model=str(payload.get("model") or ""),
            )
        except BudgetApprovalRequired as exc:
            decision = CostDecision(
                False,
                exc.code,
                exc.message,
                action="require_approval",
                approver=str(exc.details.get("approver") or "owner"),
                requires_approval=True,
                auto_action=False,
                details=dict(exc.details),
            )
            self._pending_cost_events.append(
                event_for_decision(
                    "cost.budget.approval_required",
                    decision,
                    bot_id=bot_id,
                    session_id=turn_id or None,
                )
            )
            await self._emit_cost_events()
            raise
        data = await self._post_chat(base, key, payload)
        usage = (data or {}).get("usage") or {}
        actual = estimate_usage_cost_cny(
            usage,
            input_price_per_1k_cny=self._cost.config.input_price_per_1k_cny,
            output_price_per_1k_cny=self._cost.config.output_price_per_1k_cny,
        )
        recorded = actual if (usage.get("prompt_tokens") or usage.get("completion_tokens")) else estimated
        self._budget.record_spend(bot_id, recorded)
        return data

    async def _emit_web_events(
        self,
        *,
        bot: dict,
        query: str,
        calls: list[dict],
        sources: list[dict],
        elapsed_ms: int,
        research_result: dict | None,
        expect_direct: bool = False,
        read_ok: bool = False,
        error: str = "",
        fallback_used: bool = False,
        engine: str = "",
    ) -> None:
        session_id = _CURRENT_SESSION.get()
        events: list[dict] = []
        for call in calls:
            events.append(
                {
                    "ts": now_ms(),
                    "bot_id": bot["id"],
                    "platform": bot.get("platform") or "qq",
                    "kind": "web.tool",
                    "session_id": session_id,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {
                        "tool": call.get("type") or "",
                        "kind": call.get("kind") or "",
                        "action": call.get("action") or {},
                        "url": call.get("url") or "",
                        "title": call.get("title") or "",
                        "published_at": call.get("published_at"),
                        "status": call.get("status") or "",
                        "sources": len(call.get("sources") or []),
                        "elapsed_ms": elapsed_ms,
                    },
                }
            )
        if fallback_used and research_result is not None:
            events.append(
                {
                    "ts": now_ms(),
                    "bot_id": bot["id"],
                    "platform": bot.get("platform") or "qq",
                    "kind": "web.search",
                    "session_id": session_id,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {
                        "query": str(research_result.get("query") or query)[:120],
                        "ok": bool(sources),
                        "engine": research_result.get("engine") or "websurf",
                        "sources": len(sources),
                        "tool_calls": len(calls),
                        "elapsed_ms": research_result.get("elapsed_ms") or elapsed_ms,
                        "error": error or research_result.get("error") or "",
                        "fallback": True,
                        "direct_read": bool(read_ok),
                    },
                }
            )
        elif calls or expect_direct:
            events.append(
                {
                    "ts": now_ms(),
                    "bot_id": bot["id"],
                    "platform": bot.get("platform") or "qq",
                    "kind": "web.search",
                    "session_id": session_id,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {
                        "query": query[:120],
                        "ok": bool(sources),
                        "engine": engine
                        or (
                            "direct_http"
                            if any(call.get("type") == "http_read" for call in calls)
                            else "deepseek_tools"
                        ),
                        "sources": len(sources),
                        "tool_calls": len(calls),
                        "elapsed_ms": elapsed_ms,
                        "error": error
                        or ("" if sources else ("direct_read_failed" if expect_direct else "no_cited_source")),
                        "direct_read": bool(read_ok),
                    },
                }
            )
        elif research_result is not None:
            events.append(
                {
                    "ts": now_ms(),
                    "bot_id": bot["id"],
                    "platform": bot.get("platform") or "qq",
                    "kind": "web.search",
                    "session_id": session_id,
                    "trace_id": new_id("tr"),
                    "level": "info",
                    "payload": {
                        "query": str(research_result.get("query") or query)[:120],
                        "ok": bool(research_result.get("ok")),
                        "engine": research_result.get("engine") or "websurf",
                        "sources": len(research_result.get("sources") or []),
                        "tool_calls": 0,
                        "elapsed_ms": research_result.get("elapsed_ms") or elapsed_ms,
                        "error": research_result.get("error") or "",
                        "fallback": True,
                    },
                }
            )
        if events:
            try:
                await self._ingest.emit(events)
            except Exception:
                logger.debug("web events emit failed", exc_info=True)

    async def _chat(
        self,
        bot: dict,
        history: list[dict],
        text: str,
        extra_prompt: str = "",
        *,
        force_web: bool = False,
        proactive: bool = False,
        images: list[str] | None = None,
    ) -> tuple[str, int, int]:
        base, model, key = self._llm_cfg_for(bot)
        await self._emit_cost_events()
        base = base.rstrip("/")
        hist_limit = max(2, min(100, int((bot.get("config") or {}).get("history_limit") or self._settings.ai_history)))
        persona = bot.get("persona") or "你是 QQ 群里的助手。"
        persona = persona_with_identity(persona, str(bot.get("role_name") or ""))
        use_web = self._web_enabled(bot)
        urls = extract_urls(text, 3)
        if use_web and not urls:
            recent_url = recent_url_from_history(history, text)
            if recent_url:
                urls = [recent_url]
                force_web = True
                logger.info("follow-up reuses recent url=%s text=%s", recent_url, text[:40])
        query = build_query(text, urls)
        # 主动说话不强制联网；普通聊天仍按需（URL/实时问题）联网。
        web_expected = bool(use_web and (urls or force_web or needs_web(text)))
        logger.debug(
            "chat start bot=%s base=%s model=%s urls=%d web=%s query=%s",
            (bot or {}).get("id"),
            base,
            model,
            len(urls),
            web_expected,
            query[:80],
        )
        system = (
            persona
            + "\n\n你在群里接话，不是在写客服答复。"
            "\n- 大多数回复 1-2 句，能一句就一句；技术问题最多 3-5 句，别写成教程。"
            "\n- 不总结、不分点、不用标题、不列编号、不主动给下一步。"
            "\n- 不每句都反问，不每次都给建议；不用「我可以帮你」「需要我」「希望对你有帮助」"
            "「首先/其次/总之」「好的，我来帮你」这类话。"
            "\n- 不确定就说不确定，不知道就说不知道；可以只回半句、一个词、一句语气词。"
            "\n- 允许口语、停顿、改口；不要演完美，不要客服腔，不要像 AI 助手。"
            "\n- 不自我介绍，不复述问题，不总结对方的话；一条最多一个表情，多数时候不用。"
            "\n- 只写说出口的话；不写括号动作、神态、心理、旁白，不用 * *，不要小说腔。"
            "\n- 不要为了显得懂而编简历、岗位描述、来源链接；用户没要来源就不要列来源。"
            "\n- 群聊默认不超过 80 字；用户明确要方案、代码或详细解释时才展开。"
            + "\n身份规则：你是一个有明确风格的角色，不是通用助手，也不冒充真实人物本人。"
            "不主动谈自己是不是 AI；被直接问就自然说这是角色/风格演绎，"
            "不要编造真实身份、私生活或本人没公开过的立场。"
            "不要把角色设定反复念出来；用角色的判断和语气说话。"
            "不知道就说不确定，不要用「作为AI我无法」当挡箭牌。"
        )
        if use_web:
            system += (
                "\n\n你可以上网查资料：能读取用户给出的链接、搜索最新信息。"
                "遇到需要实时信息时就去查，不要说自己不能联网。"
            )
        if bool((bot.get("config") or {}).get("emoji_enabled")):
            system += "\n" + STICKER_TRIGGER_RULES
        if proactive and use_web:
            system += (
                "\n你现在是主动发言；只有涉及实时信息时才先调用 deepseek_web_search，"
                "不得声称无法联网。"
            )
        direct: dict | None = None
        direct_engine = ""
        if urls and use_web:
            # 本机直读优先；被 hosts/SSRF 挡住时交给 DeepSeek 服务端 Fetch，
            # 服务端取页不受本机 DNS 影响。两者都失败才走搜索。
            try:
                direct = await read_url_content(urls[0], budget_seconds=5.0)
            except Exception:
                logger.debug("direct url read failed", exc_info=True)
                direct = None
            logger.info(
                "direct url read url=%s ok=%s engine=%s chars=%d error=%s",
                urls[0],
                bool(direct and direct.get("ok")),
                (direct or {}).get("engine"),
                len(str((direct or {}).get("body") or "")),
                (direct or {}).get("error"),
            )
            if not (direct and direct.get("ok")):
                fetched = await deepseek_fetch(urls[0], key, base, timeout=8.0)
                if not fetched.get("ok") and "timeout" in str(fetched.get("error") or ""):
                    logger.info("deepseek fetch timeout; retry once url=%s", urls[0])
                    fetched = await deepseek_fetch(urls[0], key, base, timeout=8.0)
                logger.info(
                    "deepseek fetch url=%s ok=%s chars=%d error=%s",
                    urls[0],
                    bool(fetched.get("ok")),
                    len(str(fetched.get("body") or "")),
                    fetched.get("error"),
                )
                if fetched.get("ok"):
                    direct = fetched
        direct_ok = bool(direct and direct.get("ok"))
        if direct_ok:
            # 事件层只区分本机直读与服务端 Fetch；本机具体是 github_api 还是
            # http_html 不影响来源归因。
            direct_engine = (
                "deepseek_fetch"
                if str(direct.get("engine") or "") == "deepseek_fetch"
                else "direct_http"
            )
        direct_call = (
            {
                "type": direct_engine or "http_read",
                "kind": "read_link",
                "status": "completed",
                "action": {"type": "read_link", "url": str(direct.get("url") or urls[0])},
                "page": {
                    "url": str(direct.get("url") or urls[0]),
                    "title": str(direct.get("title") or ""),
                },
                "url": str(direct.get("url") or urls[0]),
                "title": str(direct.get("title") or ""),
                "published_at": None,
                "sources": [],
            }
            if direct_ok
            else None
        )
        if urls and web_expected:
            if direct_ok:
                system += (
                    "\n用户消息里有 %d 个链接，服务端已直读第一个：%s。"
                    "正文已附在下面；只依据该页面回答，不要调用工具或搜索整条原文，"
                    "不要提无关仓库、视频或搜索命中。"
                    % (len(urls), urls[0])
                )
            else:
                system += (
                    "\n用户消息里有 %d 个链接，最多读取前 3 个：%s。"
                    "必须先调用 deepseek_read_url 读取页面；"
                    "禁止把整条消息或 URL 当搜索词，也不要在读到页面前改用网页搜索。"
                    % (len(urls), "、".join(urls))
                )
            if len(extract_urls(text, 99)) > 3:
                system += "\n其余链接不要读取。"
        elif urls:
            system += (
                "\n用户消息里有链接，但当前未开启联网；不要编造页面内容，"
                "明确说明本次没有联网读取。"
            )
        if web_expected:
            system += (
                "\n使用联网结果时，回答最后必须单独一行写「来源：<完整URL>」，"
                "URL 必须来自本次实际读取/搜索结果；没有实际来源就不要写「来源：」，不要编造来源。"
            )
            if urls:
                system += (
                    "\n如果这是 GitHub 链接，先用一句话说明项目名称与定位"
                    "（从页面标题/仓库简介提取），再列 2-3 条版本要点；不要说查不到。"
                    "\n只依据实际读到的这个页面回答，不要提无关仓库、视频或搜索命中。"
                )
        if extra_prompt:
            system += "\n\n会话专属要求（不得改变你的名字、身份和人设；与之冲突时以人设为准）：" + extra_prompt
        if self._memory_enabled():
            logger.debug(
                "memory system prompt role=%s chars=%d: %s",
                self._role_id(bot),
                len(system),
                system[:1200],
            )
            if os.environ.get("CCP_DEBUG_PROMPT") == "1":
                logger.info(
                    "memory system prompt role=%s chars=%d head=%s",
                    self._role_id(bot),
                    len(system),
                    system[:1200],
                )
        try:
            from .weather import guess_city, wants_weather, weather_report

            if wants_weather(text):
                city = guess_city(text)
                report = await weather_report(city) if city else ""
                if report:
                    system += (
                        "\n\n以下是刚查到的实时天气数据（Open-Meteo，可信，直接据此回答，不要编造）：\n"
                        + report
                    )
                elif city:
                    system += (
                        "\n\n已尝试查询 " + city + " 的天气但暂时取不到数据；"
                        "请如实说查不到，并建议看手机天气 App，不要编造数值。"
                    )
                else:
                    system += (
                        "\n\n用户问了天气但没说城市；先问清楚城市/区县，不要编造天气数据。"
                    )
        except Exception:
            logger.debug("weather tool failed", exc_info=True)
        if direct_ok:
            system += (
                "\n\n【已直读用户链接】\n标题："
                + str(direct.get("title") or "")
                + "\nURL："
                + str(direct.get("url") or urls[0])
                + "\n正文摘录：\n"
                + str(direct.get("body") or "")[:6000]
                + "\n\n回答要求：只依据以上页面内容；先用一句话说明项目/页面是什么，"
                "再给 2-3 条要点；不要提无关仓库、视频或搜索命中；不要再说查不到。"
                "历史里你此前说过“查不到/没读到/404/不存在”都是旧回答，已作废，禁止重复；"
                "不要要求用户再贴内容。"
            )
        if direct_ok:
            clean_history = []
            for row in history:
                if str(row.get("role") or "") != "assistant":
                    clean_history.append(row)
                    continue
                old = str(row.get("content") or "")
                if looks_like_fetch_failure(old):
                    continue
                if any(marker in old for marker in _OFFTARGET_MARKERS):
                    continue
                clean_history.append(row)
            history = clean_history
        messages = [{"role": "system", "content": system}]
        for row in history[-hist_limit:]:
            role = "assistant" if row.get("role") == "assistant" else "user"
            content = str(row.get("content") or "").strip()
            if content:
                messages.append({"role": role, "content": content})
        if images:
            content = [{"type": "text", "text": text}]
            for url in images[:4]:
                url = str(url or "")
                if url:
                    content.append({"type": "image_url", "image_url": {"url": url}})
            messages.append({"role": "user", "content": content})
        else:
            messages.append({"role": "user", "content": text})
        try:
            messages = await self._prepare_context_messages(messages, bot)
        except CostControlError:
            await self._emit_cost_events()
            raise

        # 火山方舟的联网工具必须走 Responses API；Chat Completions 不认 {type:web_search}。
        if web_expected and not direct_ok and "volces.com" in base:
            try:
                return await self._chat_ark_web(base, key, model, system, messages)
            except Exception:
                logger.exception("ark web responses failed; fallback to local surf")
                # 失败后继续走原有本地抓取/搜索兜底，不把 400 抛给用户。

        # Kimi K3.1 是推理模型，reasoning_content 也吃 max_tokens；给 300 时
        # 常见 finish_reason=length 且 content 为空，会被误判成“模型抖动”。
        token_budget = int(
            (bot.get("config") or {}).get("max_tokens") or self._settings.ai_max_tokens
        )
        if "kimi-k3" in str(model).lower() or "kimi-k3-1" in str(model).lower():
            token_budget = max(token_budget, 1500)
        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": _llm_temperature(model, 0.8),
            "max_tokens": token_budget,
        }
        if web_expected and not direct_ok:
            # 只在确实需要联网时下发 tools；普通私聊/群聊不带 tools，
            # 避免网关因 tools 结构直接 400。
            payload["tools"] = list(READ_URL_TOOLS if urls else SERVER_TOOLS)
            if urls:
                payload["tool_choice"] = "required"
        started = time.monotonic()
        research_result: dict | None = None
        web_mode = "direct" if direct_ok else "none"
        calls: list[dict] = [direct_call] if direct_call else []
        read_ok = direct_ok
        fetch_error = ""
        data: dict = {}
        logger.debug("chat posting tools=%d messages=%d", len(payload.get("tools") or []), len(payload.get("messages") or []))
        try:
            try:
                data = await self._post_chat_gated(base, key, payload, bot=bot)
                logger.debug("chat posted id=%s", data.get("id"))
            except httpx.HTTPStatusError as exc:
                body = ""
                try:
                    body = exc.response.text
                except Exception:
                    body = ""
                if (
                    exc.response.status_code == 400
                    and ("model_not_available" in body or "暂不可用" in body)
                    and str(payload.get("model") or "") != "deepseek-flash"
                ):
                    logger.warning("model unavailable; fallback deepseek-flash")
                    payload["model"] = "deepseek-flash"
                    data = await self._post_chat_gated(base, key, payload, bot=bot)
                elif not web_expected or exc.response.status_code != 400:
                    raise
                elif payload.pop("tool_choice", None) is not None:
                    # 老网关不认 tool_choice：去掉强制后再试一次；第二次仍 400
                    # 不允许抛出去，交给外层统一降级到 websurf。
                    logger.warning("deepseek tool_choice rejected (400); retry without force")
                    data = await self._post_chat_gated(base, key, payload, bot=bot)
                    logger.info("chat posted id=%s", data.get("id"))
                else:
                    raise
        except httpx.HTTPStatusError as exc:
            if not web_expected or exc.response.status_code != 400:
                raise
            logger.warning("deepseek server tools rejected (400); fallback to websurf")
            payload.pop("tools", None)
            research_result = narrow_research(
                await research(query, budget_seconds=4.0, api_key=key, api_base=base),
                urls,
            )
            if urls and not research_result.get("sources"):
                fetch_error = "server_tools_400;search:" + str(
                    research_result.get("error") or "no_results"
                )
                reply = url_fetch_failed(fetch_error)
                elapsed_ms = int((time.monotonic() - started) * 1000)
                await self._emit_web_events(
                    bot=bot,
                    query=query,
                    calls=[],
                    sources=[],
                    elapsed_ms=elapsed_ms,
                    research_result=research_result,
                    expect_direct=True,
                    read_ok=False,
                    error=fetch_error,
                    fallback_used=True,
                )
                self.last_call = self._last_call_payload(
                    base=base, model=model, data=data, reply=reply,
                    latency_ms=elapsed_ms, calls=[], web_mode="failed",
                )
                self.last_web = {
                    "mode": "failed",
                    "query": query,
                    "tool_calls": [],
                    "sources": [],
                    "error": fetch_error,
                    "elapsed_ms": elapsed_ms,
                }
                return reply, 0, 0
            context = (
                strict_source_block(query, list(research_result.get("sources") or []))
                if urls
                else build_web_context(research_result)
            )
            system += "\n\n" + context
            payload["messages"] = [{"role": "system", "content": system}] + messages[1:]
            payload["temperature"] = _llm_temperature(str(payload.get("model") or model), 0.3)
            data = await self._post_chat_gated(base, key, payload, bot=bot)
            web_mode = "fallback"

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        reply = str(message.get("content") or "").strip()
        if not reply and str(choice.get("finish_reason") or "") == "length" and (
            "kimi" in str(model).lower() or "reason" in str(model).lower()
        ):
            logger.warning("reasoning model returned empty content; retry with larger budget")
            retry_payload = dict(payload)
            retry_payload["max_tokens"] = max(2500, int(payload.get("max_tokens") or 0) * 2)
            data = await self._post_chat_gated(base, key, retry_payload, bot=bot)
            choice = (data.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            reply = str(message.get("content") or "").strip()
        parsed_calls = parse_server_tool_calls(message)
        calls = ([direct_call] if direct_call else []) + parsed_calls
        read_ok = bool(successful_reads(calls, urls)) if urls else False
        logger.info(
            "llm response id=%s reply_chars=%d calls=%s read_ok=%s",
            data.get("id"),
            len(reply),
            [str(call.get("kind") or call.get("type") or "") + ":" + str(call.get("status") or "") for call in calls],
            read_ok,
        )
        if direct_ok:
            web_mode = "direct"
        elif read_ok:
            web_mode = "tools"

        # 模型没读链接就作答：先按仓库名/标题搜，搜到只喂目标结果；连搜索也没有就明确报抓取失败。
        if urls and not read_ok and web_mode != "fallback":
            logger.info("url present but no read_link; fallback search query=%s", query)
            research_result = narrow_research(
                await research(query, budget_seconds=4.0, api_key=key, api_base=base),
                urls,
            )
            logger.info(
                "url fallback search query=%s ok=%s sources=%d error=%s",
                query,
                research_result.get("ok"),
                len(research_result.get("sources") or []),
                research_result.get("error"),
            )
            if research_result.get("sources"):
                context = strict_source_block(query, list(research_result["sources"]))
                retry_system = (
                    system
                    + "\n\n"
                    + context
                    + "\n必须只依据以上检索结果回答，并在最后单独一行写出「来源：<URL>」。"
                )
                retry_payload = dict(payload)
                retry_payload.pop("tools", None)
                retry_payload["messages"] = [
                    {"role": "system", "content": retry_system}
                ] + messages[1:]
                retry_payload["temperature"] = _llm_temperature(str(retry_payload.get("model") or model), 0.2)
                data2 = await self._post_chat_gated(base, key, retry_payload, bot=bot)
                reply2 = str(
                    ((data2.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                ).strip()
                if reply2:
                    data = data2
                    reply = reply2
                    calls2 = parse_server_tool_calls(
                        (data2.get("choices") or [{}])[0].get("message") or {}
                    )
                    if calls2:
                        calls.extend(calls2)
                web_mode = "fallback"
            else:
                fetch_error = "direct_read_failed;search:" + str(
                    research_result.get("error") or "no_results"
                )
                if looks_like_fetch_failure(reply):
                    # 只有模型自己说抓不到、且搜索也没有目标结果时才覆盖。
                    reply = url_fetch_failed(fetch_error)
                    web_mode = "failed"
                else:
                    # 模型已给出实质内容，只是没有可见的 read_link 证据：
                    # 保留原回复，不能用“抓不到”抹掉它。
                    logger.info(
                        "keep model reply without read evidence chars=%d", len(reply)
                    )
                    web_mode = "model_only"

        # 读到了页面但模型仍说“查不到”：带页面标题再给一次机会，禁止用查不到糊过去。
        if urls and read_ok and looks_like_fetch_failure(reply):
            read_call = successful_reads(calls, urls)[0]
            title = str(read_call.get("title") or read_call.get("url") or "")
            logger.info("read succeeded but reply looks failed; retry once title=%s", title)
            retry_system = (
                system
                + "\n\n注意：deepseek_read_url 已成功读取目标页面（标题："
                + title
                + "）。必须基于该页面内容回答；禁止说查不到，禁止改用搜索。"
            )
            retry_payload = dict(payload)
            retry_payload["messages"] = [
                {"role": "system", "content": retry_system}
            ] + messages[1:]
            retry_payload["temperature"] = _llm_temperature(str(retry_payload.get("model") or model), 0.2)
            data3 = await self._post_chat_gated(base, key, retry_payload, bot=bot)
            reply3 = str(
                ((data3.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            ).strip()
            if reply3:
                data = data3
                reply = reply3
                calls3 = parse_server_tool_calls(
                    (data3.get("choices") or [{}])[0].get("message") or {}
                )
                if calls3:
                    calls.extend(calls3)
            if looks_like_fetch_failure(reply):
                snippet = page_snippet(str(direct.get("body") or ""))
                reply = (
                    "页面已经读到（标题：" + title + "）。" + snippet
                    if snippet
                    else "页面已经读到（标题：" + title + "），但这次没整理出内容。"
                )
                fetch_error = "model_no_summary_after_read"

        if not web_expected and claims_unreachable(reply):
            # 不再用一句“我查一下”把回答吞掉；本轮必须给出结果。
            logger.warning("unverified unreachable claim without web: %s", reply[:80])
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if urls:
            read_sources = (
                sources_from_tool_calls(successful_reads(calls, urls), reply, targets=urls)
                if read_ok
                else []
            )
            if read_sources:
                sources = read_sources
            elif research_result is not None:
                sources = sources_from_research(research_result, reply, targets=urls)
                if not sources and research_result.get("sources") and web_mode == "fallback":
                    sources = list(research_result["sources"])[:1]
            else:
                sources = []
        elif calls:
            sources = sources_from_tool_calls(calls, reply)
        elif research_result is not None:
            sources = sources_from_research(research_result, reply)
        else:
            sources = []
        reply = sanitize_reply(reply)
        if web_expected and not read_ok and not sources and looks_like_promise(reply):
            logger.warning("dropped empty promise reply: %s", reply[:60])
            reply = url_fetch_failed(fetch_error or "direct_read_failed")
        if web_expected:
            reply = strip_source_lines(reply)
            if sources and not proactive:
                reply = append_sources(reply, sources)
        await self._emit_web_events(
            bot=bot,
            query=query,
            calls=calls,
            sources=sources,
            elapsed_ms=elapsed_ms,
            research_result=research_result,
            expect_direct=bool(urls),
            read_ok=read_ok,
            error=fetch_error,
            fallback_used=web_mode == "fallback",
            engine=direct_engine,
        )
        usage = data.get("usage") or {}
        self.last_call = self._last_call_payload(
            base=base, model=model, data=data, reply=reply,
            latency_ms=elapsed_ms, calls=calls, web_mode=web_mode,
            query=query, read_ok=read_ok,
        )
        self.last_web = {
            "mode": web_mode,
            "query": query,
            "read_ok": read_ok,
            "tool_calls": calls,
            "sources": sources,
            "error": fetch_error,
            "elapsed_ms": elapsed_ms,
        }
        logger.info(
            "llm call base=%s request_model=%s response_model=%s id=%s tools=%d web_mode=%s direct_read=%s query=%s",
            base,
            model,
            data.get("model"),
            data.get("id"),
            len(calls),
            web_mode,
            read_ok,
            query[:80],
        )
        return reply, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)

    def _last_call_payload(
        self,
        *,
        base: str,
        model: str,
        data: dict,
        reply: str,
        latency_ms: int,
        calls: list[dict],
        web_mode: str,
        query: str = "",
        read_ok: bool = False,
    ) -> dict:
        usage = (data or {}).get("usage") or {}
        return {
            "ts": int(time.time() * 1000),
            "reply": reply[:80],
            "base": base,
            "request_model": model,
            "response_model": (data or {}).get("model"),
            "response_id": (data or {}).get("id"),
            "system_fingerprint": (data or {}).get("system_fingerprint"),
            "latency_ms": latency_ms,
            "tool_calls": len(calls),
            "web_mode": web_mode,
            "query": query[:120],
            "direct_read": bool(read_ok),
            "server_tool_use": usage.get("server_tool_use") or {},
        }


    # ---------------------------------------------------------- proactive
    async def generate_proactive(self, bot: dict) -> str | None:
        if not self.enabled or bot.get("work_state") == "paused":
            return None
        style = self._settings.ai_proactive_prompt or "先说一句自然的关心或进度询问，不要重复上一次的话。"
        text = f"{bot.get('name') or '机器人'} 现在要主动给会话发一条消息。{style}"
        try:
            reply, _tin, _tout = await self._chat(bot, [], text, "", proactive=True)
        except Exception:
            logger.exception("proactive generation failed")
            return None
        return reply or None

    async def generate_idle_topic(
        self,
        bot: dict,
        *,
        session_id: str,
        recent: list[str],
        idle_min: int,
        avoid: list[str],
    ) -> str:
        """冷场开场：优先接最近聊天，退回句池前先把客服腔挡掉。"""
        if not self.enabled or bot.get("work_state") == "paused":
            return ""
        row = await self._db.query_one(
            "SELECT prompt FROM chat_settings WHERE session_id = ?", [session_id]
        )
        chat_prompt = str((row or {}).get("prompt") or "")
        context = "\n".join(recent[-8:]) or "（没有可用上下文）"
        brief = (
            f"现在群里已经安静了 {idle_min} 分钟，你要主动发一句话把话题接起来。"
            "可以接最近聊天里的某一句，或说你自己的一个小发现，或问一个具体问题。"
            "1-2 句，40 字内，口语；不要「大家好/在吗/有人吗」，不要总结，不要客服腔，"
            "不要表情，只输出这句话，不要解释。"
            f"\n最近聊天：\n{context}"
        )
        if avoid:
            brief += "\n不要重复这些最近说过的话：\n" + "\n".join(f"- {x}" for x in avoid[-5:])
        if chat_prompt:
            brief = chat_prompt + "\n\n" + brief
        try:
            reply, _tin, _tout = await self._chat(bot, [], "说一句。", brief, proactive=True)
        except Exception:
            logger.exception("idle topic generation failed")
            return ""
        return str(reply or "").strip()
