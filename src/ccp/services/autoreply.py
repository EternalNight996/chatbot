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
import json
import logging
import random
import time
from pathlib import Path

import httpx

from ..ids import new_id, now_ms
from .humanize import build_segments, split_reply
from .websurf import build_web_context, needs_web, research
from .strategies import RateLimiter, StrategyStore, decide, is_question

logger = logging.getLogger(__name__)

NEED_WEB_MARKERS = (
    "查不到", "无法联网", "没有实时", "不知道最新", "没有联网",
    "无法查看实时", "无法获取实时", "没有最新",
)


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
    def __init__(self, *, db, ingest, bots, settings, adapter_getter) -> None:
        self._db = db
        self._ingest = ingest
        self._bots = bots
        self._settings = settings
        self._adapter_getter = adapter_getter
        self._last_reply_at: dict[str, int] = {}
        self._strategies = StrategyStore(settings.data_dir / "strategies.json")
        self._limiter = RateLimiter()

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

    async def handle(self, event: dict) -> None:
        if not self.enabled:
            return
        payload = event.get("payload") or {}
        if payload.get("skipped") == "paused":
            # paused 期间入站只落库留痕，绝不能补回复。
            return
        chat = payload.get("chat") or {}
        text = str(payload.get("text") or "").strip()
        if not text:
            return
        is_group = chat.get("type") == "group"
        if payload.get("user", {}).get("id") == str((payload.get("self_id") or "")):
            return

        session_id = event.get("session_id") or ""
        bot = await self._bots.get(event.get("bot_id"))
        if bot is None or bot.get("work_state") == "paused":
            return

        settings_row = await self._db.query_one(
            "SELECT ai_enabled, prompt FROM chat_settings WHERE session_id = ?", [session_id]
        )
        chat_prompt = ""
        if settings_row is not None:
            if not int(settings_row.get("ai_enabled") or 0):
                return
            chat_prompt = str(settings_row.get("prompt") or "")

        allowed, strategy_id = decide(
            bot=bot,
            event=event,
            text=text,
            is_group=is_group,
            at_me=bool(payload.get("at_me")),
            mentions=list(payload.get("mentions") or []),
            store=self._strategies,
            limiter=self._limiter,
            fallback_mention=self._settings.ai_require_mention,
        )
        if not allowed:
            return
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
            "SELECT role, sender, content FROM messages WHERE session_id = ?"
            " ORDER BY ts DESC LIMIT ?",
            [session_id, self._settings.ai_history],
        )
        history.reverse()

        started = time.monotonic()
        try:
            reply, tokens_in, tokens_out = await self._chat(bot, history, text, chat_prompt)
        except Exception:
            logger.exception("ai reply failed")
            return
        latency_ms = int((time.monotonic() - started) * 1000)
        if not reply:
            return
        if is_group and is_question(text):
            cfg = bot.get("config") or {}
            web_on = bool(getattr(self._settings, "web_search", False))
            if isinstance(cfg.get("web_search"), bool):
                web_on = bool(cfg["web_search"])
            if web_on and any(marker in reply for marker in NEED_WEB_MARKERS):
                retry = await self._chat(bot, history, text, chat_prompt, force_web=True)
                if retry:
                    reply = retry

        adapter = self._adapter_getter()
        if adapter is None:
            return
        parts = split_reply(reply) if is_group else [reply]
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
        except Exception:
            logger.exception("ai reply send failed")
            return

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
                    "payload": {
                        "model": self._settings.llm_model,
                        "meta": getattr(self, "last_call", None) or {},
                        "latency_ms": latency_ms,
                        "tokens_in": tokens_in,
                        "tokens_out": tokens_out,
                        "reply": reply[:200],
                        "sent": ack.get("sent") if isinstance(ack, dict) else None,
                    },
                }
            ]
        )
        try:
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
                    json.dumps({"model": self._settings.llm_model}, ensure_ascii=False),
                ],
            )
        except Exception:
            logger.debug("store assistant message failed", exc_info=True)

    def _llm_cfg_for(self, bot: dict | None) -> tuple[str, str, str]:
        cfg = (bot or {}).get("config") or {}
        prov = str(cfg.get("llm_provider") or self._settings.llm_provider or "")
        if not prov or prov == self._settings.llm_provider:
            base, model, key = self._llm_cfg()
            model = str(cfg.get("llm_model") or model)
            return base, model, key
        from ..ai_presets import find

        preset = find(prov) or {}
        base = str(preset.get("base") or self._settings.llm_base or "")
        model = str(cfg.get("llm_model") or preset.get("model") or self._settings.llm_model or "")
        keys = getattr(self._settings, "provider_keys", {}) or {}
        key = keys.get(prov) or self._settings.llm_key or _read_env_key(
            self._settings.llm_key_file, self._settings.llm_key_name
        )
        return base, model, key

    async def _chat(
        self,
        bot: dict,
        history: list[dict],
        text: str,
        extra_prompt: str = "",
        *,
        force_web: bool = False,
    ) -> tuple[str, int, int]:
        base, model, key = self._llm_cfg_for(bot)
        base = base.rstrip("/")
        persona = bot.get("persona") or "你是 QQ 群里的助手。"
        system = (
            persona
            + "\n\n你在 QQ 群/私聊里回复消息：先给结论，1-3 句，口语化，"
            "不要用 Markdown 标题、不要列举编号，不要自我介绍。"
            + "\n你由后台配置的 " + model + " 模型驱动；如果被问到模型，"
            "直接回答 " + model + "，不要声称是其他厂商的模型。"
        )
        if extra_prompt:
            system += "\n\n会话专属要求：" + extra_prompt
        weather_used = False
        try:
            from .weather import guess_city, wants_weather, weather_report

            if wants_weather(text):
                weather_used = True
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
        web_sources: list[dict] = []
        use_web = bool(getattr(self._settings, "web_search", False))
        bot_cfg = bot.get("config") or {}
        if isinstance(bot_cfg.get("web_search"), bool):
            use_web = bool(bot_cfg["web_search"])
        if use_web and not weather_used and (force_web or needs_web(text)):
            try:
                result = await research(text, budget_seconds=8.0, api_key=key, api_base=base)
                system += build_web_context(result)
                web_sources = list(result.get("sources") or [])
                await self._ingest.emit(
                    [
                        {
                            "ts": now_ms(),
                            "bot_id": bot["id"],
                            "platform": bot.get("platform") or "qq",
                            "kind": "web.search",
                            "session_id": "",
                            "level": "info",
                            "payload": {
                                "query": str(result.get("query") or "")[:120],
                                "ok": bool(result.get("ok")),
                                "engine": result.get("engine") or "",
                                "sources": len(result.get("sources") or []),
                                "elapsed_ms": result.get("elapsed_ms"),
                                "error": result.get("error") or "",
                            },
                        }
                    ]
                )
            except Exception:
                logger.exception("web research failed")
        messages = [{"role": "system", "content": system}]
        for row in history[-self._settings.ai_history :]:
            role = "assistant" if row.get("role") == "assistant" else "user"
            content = str(row.get("content") or "").strip()
            if content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": text})

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{base}/chat/completions",
                headers={
                    "content-type": "application/json",
                    "authorization": f"Bearer {key}",
                },
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": 0.8,
                    "max_tokens": self._settings.ai_max_tokens,
                },
            )
            resp.raise_for_status()
            data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        reply = str((choice.get("message") or {}).get("content") or "").strip()
        usage = data.get("usage") or {}
        import time as _time

        self.last_call = {
            "ts": int(_time.time() * 1000),
            "reply": reply[:80],
            "base": base,
            "request_model": model,
            "response_model": data.get("model"),
            "response_id": data.get("id"),
            "system_fingerprint": data.get("system_fingerprint"),
            "latency_ms": None,
        }
        logger.info(
            "llm call base=%s request_model=%s response_model=%s id=%s",
            base,
            model,
            data.get("model"),
            data.get("id"),
        )
        if web_sources and reply:
            urls = [str(item.get("url") or "") for item in web_sources[:2] if item.get("url")]
            if urls and not any(url in reply for url in urls):
                reply = reply.rstrip() + "\n来源：" + " ".join(urls)
        return reply, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)


    # ---------------------------------------------------------- proactive
    async def generate_proactive(self, bot: dict) -> str | None:
        if not self.enabled or bot.get("work_state") == "paused":
            return None
        style = self._settings.ai_proactive_prompt or "先说一句自然的关心或进度询问，不要重复上一次的话。"
        text = f"{bot.get('name') or '机器人'} 现在要主动给会话发一条消息。{style}"
        try:
            reply, _tin, _tout = await self._chat(bot, [], text, "")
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
            reply, _tin, _tout = await self._chat(bot, [], "说一句。", brief)
        except Exception:
            logger.exception("idle topic generation failed")
            return ""
        return str(reply or "").strip()
