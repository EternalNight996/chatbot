"""渠道注册表：按 bot 管理适配器、加密凭证、连接测试与入站落事件。

与 QQ 官方注册表同构：一个 bot 一个适配器实例，配置变更时替换旧实例；
凭证从 ``bots.config.credentials``（Fernet 密文）读取，任何状态输出只给
last4 + configured，不返回 token。
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable

import httpx

from ..db import Database
from ..ingest import Ingest
from ..services.bots import BotService
from .base import (
    ChannelAdapter,
    ChannelCapability,
    ChannelError,
    InboundMessage,
)
from .capabilities import CAPABILITIES, capability_of, matrix_json, normalize_platform
from .discord import DiscordAdapter
from .douyin import DouyinAdapter
from .feishu import FeishuAdapter
from .kuaishou import KuaishouAdapter
from .security import (
    SCREDENTIALS,
    CredentialVault,
    RetryPolicy,
    public_credential_fields,
)
from .telegram import TelegramAdapter
from .wechat_mp import WechatMpAdapter
from .wecom import WecomAdapter
from .wecom_aibot import WecomAibotAdapter
from .xiaohongshu import XiaohongshuAdapter

PLATFORM_ADAPTERS: dict[str, type[ChannelAdapter]] = {
    "telegram": TelegramAdapter,
    "discord": DiscordAdapter,
    "feishu": FeishuAdapter,
    "wecom": WecomAdapter,
    "wecom_aibot": WecomAibotAdapter,
    "wecom_bot": WecomAdapter,
    "wechat_mp": WechatMpAdapter,
    "douyin": DouyinAdapter,
    "kuaishou": KuaishouAdapter,
    "xiaohongshu": XiaohongshuAdapter,
}

SECRET_FIELDS: dict[str, tuple[str, ...]] = {
    "telegram": ("bot_token", "webhook_secret"),
    "discord": ("bot_token",),
    "feishu": ("app_secret", "encrypt_key", "verification_token"),
    "wecom": ("secret", "token", "encoding_aes_key", "webhook_url"),
    "wecom_aibot": ("secret",),
    "wecom_bot": ("webhook_url",),
    "wechat_mp": ("app_secret", "token", "encoding_aes_key"),
    "douyin": ("access_token", "client_secret"),
    "kuaishou": ("access_token", "client_secret"),
    "xiaohongshu": ("access_token", "client_secret"),
}

# 非敏感字段白名单；其余字段一律忽略，避免把任意内容塞进 bots.config。
PUBLIC_FIELDS = {
    "api_base",
    "mode",
    "app_id",
    "corp_id",
    "agent_id",
    "event_ws_url",
    "feishu_impl",
    "transport",
    "connect_timeout",
    "poll_timeout",
    "timeout",
    "gateway_url",
    "user_id",
    "bot_open_id",
    "bot_username",
    "bot_id",
    "intents",
    "rate_per_sec",
    "approved",
    "live",
    "via",
}

REQUIRED_CREDENTIALS: dict[str, tuple[str, ...]] = {
    "telegram": ("bot_token",),
    "discord": ("bot_token",),
    "feishu": ("app_id", "app_secret"),
    "wecom_aibot": ("bot_id", "secret"),
    "wechat_mp": ("app_id", "app_secret", "token"),
}

DEFAULT_NAMES = {
    "telegram": "Telegram 机器人",
    "discord": "Discord 机器人",
    "feishu": "飞书机器人",
    "wecom": "企业微信机器人",
    "wecom_aibot": "企业微信智能机器人",
    "wecom_bot": "企业微信群机器人",
    "wechat_mp": "微信公众号",
    "douyin": "抖音企业号",
    "kuaishou": "快手企业号",
    "xiaohongshu": "小红书专业号",
}

SUPPORTED = tuple(PLATFORM_ADAPTERS)


def _cfg_of(row: dict) -> dict:
    raw = (row or {}).get("config")
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        try:
            value = json.loads(raw or "{}")
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}
    return {}


class ChannelRegistry:
    name = "channel"

    def __init__(
        self,
        ingest: Ingest,
        db: Database,
        bots: BotService,
        vault: CredentialVault,
        *,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
        now_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ingest = ingest
        self._db = db
        self._bots = bots
        self._vault = vault
        self._client_factory = client_factory
        self._sleep = sleep
        self._now = now_fn
        self._adapters: dict[str, ChannelAdapter] = {}
        self._meta: dict[str, dict] = {}

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        rows = await self._db.query(
            "SELECT * FROM bots WHERE transport = 'channel' ORDER BY created_at ASC, id ASC"
        )
        for row in rows:
            platform = normalize_platform(row.get("platform") or "")
            if platform not in PLATFORM_ADAPTERS:
                continue
            self._meta[str(row["id"])] = {"platform": platform, "name": row.get("name")}
            if _cfg_of(row).get(SCREDENTIALS):
                await self._install(row)

    async def stop(self) -> None:
        seen: set[int] = set()
        for adapter in list(self._adapters.values()):
            if id(adapter) in seen:
                continue
            seen.add(id(adapter))
            try:
                await adapter.stop()
            except Exception:  # pragma: no cover - defensive
                pass
        self._adapters.clear()

    async def remove_bot(self, bot_id: str) -> None:
        self._meta.pop(str(bot_id), None)
        adapter = self._adapters.pop(str(bot_id), None)
        if adapter is not None:
            try:
                await adapter.stop()
            except Exception:  # pragma: no cover
                pass

    async def refresh_bot(self, bot_id: str) -> ChannelAdapter | None:
        row = await self._db.query_one("SELECT * FROM bots WHERE id = ?", [bot_id])
        if row is None or row.get("transport") != "channel":
            await self.remove_bot(bot_id)
            return None
        platform = normalize_platform(row.get("platform") or "")
        if platform not in PLATFORM_ADAPTERS:
            await self.remove_bot(bot_id)
            return None
        self._meta[str(bot_id)] = {"platform": platform, "name": row.get("name")}
        return await self._install(row)

    # ------------------------------------------------------------- configure
    async def configure(
        self,
        platform: str,
        values: dict[str, Any],
        *,
        bot_id: str | None = None,
        name: str | None = None,
    ) -> dict:
        key = self._require_supported(platform)
        values = dict(values or {})
        bot = await self._find_bot(key, bot_id=bot_id)
        if bot is None:
            cfg: dict[str, Any] = {}
            if key in {"wecom_bot"}:
                cfg["mode"] = "bot"
            bot = await self._bots.create(
                platform=key,
                name=str(name or values.get("name") or DEFAULT_NAMES.get(key, key)),
                title=CAPABILITIES[key].label,
                transport="channel",
                endpoint="channel",
                config=cfg,
                mode="official",
            )
            bot = await self._db.query_one("SELECT * FROM bots WHERE id = ?", [bot["id"]])
            if bot is None:
                raise RuntimeError("channel_bot_create_failed")
        cfg = _cfg_of(bot)
        if name:
            await self._bots.update(bot["id"], {"name": str(name)})
            cfg = _cfg_of(await self._db.query_one("SELECT * FROM bots WHERE id = ?", [bot["id"]]) or bot)

        for field in PUBLIC_FIELDS:
            if field in values:
                cfg[field] = values[field]
        if key == "wecom_bot":
            cfg["mode"] = "bot"

        stored = cfg.get(SCREDENTIALS)
        stored = dict(stored) if isinstance(stored, dict) else {}
        for field, value in values.items():
            if field in SECRET_FIELDS.get(key, ()) and str(value or "").strip():
                stored[field] = self._vault.encrypt(str(value).strip())
        if stored:
            cfg[SCREDENTIALS] = stored
        cfg["channel"] = True
        cfg["channel_platform"] = key
        # 渠道机器人默认按私聊必回、群聊 @ 回复；否则空配置会在 strategy 层被判为 quiet。
        cfg.setdefault("auto", True)
        cfg.setdefault("ai_enabled", True)
        cfg.setdefault("strategy_passive", "mention")
        cfg.setdefault("strategy_proactive", "mention")
        cfg.setdefault("history_limit", 8)

        missing = await self._missing_credentials(key, cfg)
        cfg["channel_configured"] = not missing
        await self._bots.update(bot["id"], {"config": cfg})
        refreshed = await self._db.query_one("SELECT * FROM bots WHERE id = ?", [bot["id"]])
        if refreshed is not None:
            self._meta[str(refreshed["id"])] = {"platform": key, "name": refreshed.get("name")}
            await self._install(refreshed, require_complete=True)
        return await self.status(key)

    async def _missing_credentials(self, platform: str, cfg: dict) -> list[str]:
        stored = cfg.get(SCREDENTIALS) if isinstance(cfg.get(SCREDENTIALS), dict) else {}
        plain = {k: v for k, v in cfg.items() if k != SCREDENTIALS and v not in (None, "")}
        missing: list[str] = []
        for field in REQUIRED_CREDENTIALS.get(platform, ()):
            if field in SECRET_FIELDS.get(platform, ()):
                if not stored.get(field):
                    missing.append(field)
            elif not plain.get(field):
                missing.append(field)
        if platform == "wecom" and not (plain.get("webhook_url") or stored.get("webhook_url")):
            if not (plain.get("corp_id") and plain.get("agent_id") and stored.get("secret")):
                missing = sorted(set(missing + ["corp_id", "agent_id", "secret"]))
        if platform == "wecom_bot" and not stored.get("webhook_url"):
            missing.append("webhook_url")
        return missing

    # ------------------------------------------------------------- bot helpers
    async def _find_bot(self, platform: str, *, bot_id: str | None = None) -> dict | None:
        if bot_id:
            row = await self._db.query_one("SELECT * FROM bots WHERE id = ?", [bot_id])
            if row is None:
                raise KeyError("channel_bot_not_found")
            if normalize_platform(row.get("platform") or "") != platform:
                raise ValueError("bot_platform_mismatch")
            return row
        rows = await self._db.query(
            "SELECT * FROM bots WHERE platform = ? AND transport = 'channel'"
            " ORDER BY created_at ASC, id ASC",
            [platform],
        )
        return rows[0] if rows else None

    def _adapter_inputs(self, bot: dict) -> tuple[str, dict]:
        cfg = _cfg_of(bot)
        platform = normalize_platform(bot.get("platform") or cfg.get("channel_platform") or "")
        secrets = self._vault.decrypt_fields(cfg.get(SCREDENTIALS) or {})
        merged = {k: v for k, v in cfg.items() if k != SCREDENTIALS}
        merged.update(secrets)
        if platform == "wecom_bot":
            merged["mode"] = "bot"
        return platform, merged

    def build_adapter(self, bot: dict) -> ChannelAdapter | None:
        platform, config = self._adapter_inputs(bot)
        cls = PLATFORM_ADAPTERS.get(platform)
        if cls is None:
            return None
        client = self._client_factory() if self._client_factory else None
        try:
            try:
                adapter = cls(config, bot_id=str(bot.get("id") or ""), client=client)
            except TypeError:
                adapter = cls(config, bot_id=str(bot.get("id") or ""))
        except ChannelError as exc:
            if exc.code == "credential_missing":
                return None
            raise
            raise
        return adapter

    async def _install(self, bot: dict, *, require_complete: bool = False) -> ChannelAdapter | None:
        bot_id = str(bot.get("id") or "")
        old = self._adapters.pop(bot_id, None)
        if old is not None:
            try:
                await old.stop()
            except Exception:  # pragma: no cover
                pass
        cfg = _cfg_of(bot)
        if require_complete and not cfg.get("channel_configured"):
            return None
        adapter = self.build_adapter(bot)
        if adapter is None:
            return None
        bot_row = dict(bot)

        async def _sink(messages: list[InboundMessage]) -> None:
            await self._emit(bot_row, messages)

        async def _event_sink(event: dict) -> None:
            item = dict(event or {})
            item.setdefault("bot_id", bot_id)
            item.setdefault("platform", adapter.platform)
            await self._ingest.emit([item])

        adapter.on_inbound = _sink
        adapter.on_event = _event_sink
        self._adapters[bot_id] = adapter
        asyncio.create_task(adapter.start(), name=f"ccp-channel-{adapter.platform}-{bot_id}")
        return adapter

    async def _emit(self, bot: dict, messages: list[InboundMessage]) -> None:
        if not messages:
            return
        await self._ingest.emit([message.event(bot) for message in messages])

    # ---------------------------------------------------------------- inbound
    def adapter_for(self, bot: dict) -> ChannelAdapter | None:
        return self._adapters.get(str((bot or {}).get("id") or "")) or self.build_adapter(bot)

    async def handle_inbound(
        self,
        platform: str,
        payload: dict,
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        raw_body: str | bytes | None = None,
    ) -> dict:
        key = self._require_supported(platform)
        bot = await self._find_bot(key)
        if bot is None:
            raise ChannelError("channel_not_configured", detail={"platform": key})
        adapter = self._adapters.get(str(bot["id"])) or self.build_adapter(bot)
        if adapter is None:
            raise ChannelError("channel_not_configured", detail={"platform": key})
        try:
            messages = await adapter.on_message(
                payload, headers=headers, query=query, raw_body=raw_body
            )
        except TypeError:
            messages = await adapter.on_message(payload, headers=headers, query=query)
        await self._emit(bot, messages)
        return {"ok": True, "platform": key, "accepted": len(messages)}

    async def verify_url(self, platform: str, query: dict[str, str]) -> str | None:
        key = self._require_supported(platform)
        bot = await self._find_bot(key)
        if bot is None:
            raise ChannelError("channel_not_configured", detail={"platform": key})
        adapter = self._adapters.get(str(bot["id"])) or self.build_adapter(bot)
        if adapter is None or not hasattr(adapter, "verify_url"):
            return None
        return await adapter.verify_url(query)

    # ----------------------------------------------------------------- status
    async def status(self, platform: str | None = None) -> dict:
        rows = await self._db.query(
            "SELECT * FROM bots WHERE transport = 'channel' ORDER BY created_at ASC, id ASC"
        )
        items: list[dict] = []
        for row in rows:
            key = normalize_platform(row.get("platform") or "")
            if key not in CAPABILITIES:
                continue
            if platform is not None and key != normalize_platform(platform):
                continue
            cfg = _cfg_of(row)
            cap = CAPABILITIES[key]
            missing = await self._missing_credentials(key, cfg)
            fields = public_credential_fields(cfg, SECRET_FIELDS.get(key, ()), self._vault)
            adapter = self._adapters.get(str(row["id"]))
            items.append(
                {
                    "platform": key,
                    "label": cap.label,
                    "bot_id": row["id"],
                    "name": row.get("name"),
                    "configured": bool(cfg.get(SCREDENTIALS)) and not missing,
                    "missing": missing,
                    "live": cap.live,
                    "requires_approval": cap.requires_approval,
                    "connected": bool(adapter is not None and getattr(adapter, "_started", False)),
                    "credentials": fields,
                    "capability": cap.as_dict(),
                }
            )
        if platform is not None:
            key = normalize_platform(platform)
            for item in items:
                if item["platform"] == key:
                    return item
            cap = capability_of(key)
            return {
                "platform": key,
                "label": cap.label,
                "bot_id": None,
                "name": None,
                "configured": False,
                "missing": list(REQUIRED_CREDENTIALS.get(key, ())),
                "live": cap.live,
                "requires_approval": cap.requires_approval,
                "connected": False,
                "credentials": {},
                "capability": cap.as_dict(),
            }
        return {"items": items, "matrix": matrix_json()}

    # ------------------------------------------------------------------ test
    async def test(self, platform: str, *, bot_id: str | None = None) -> dict:
        key = self._require_supported(platform)
        cap = CAPABILITIES[key]
        started = self._now()
        if not cap.live:
            return {
                "ok": False,
                "platform": key,
                "error_code": "requires_approval" if cap.status == "requires_approval" else "not_supported",
                "latency_ms": 0,
                "detail": {"live": False, "requires_approval": cap.requires_approval},
            }
        bot = await self._find_bot(key, bot_id=bot_id)
        if bot is None:
            return {
                "ok": False,
                "platform": key,
                "error_code": "not_configured",
                "latency_ms": 0,
                "detail": {"missing": list(REQUIRED_CREDENTIALS.get(key, ()))},
            }
        cfg = _cfg_of(bot)
        missing = await self._missing_credentials(key, cfg)
        if missing:
            return {
                "ok": False,
                "platform": key,
                "error_code": "not_configured",
                "latency_ms": 0,
                "detail": {"missing": missing},
            }
        # Reuse the live adapter (same rule as handle_inbound). Building a
        # fresh adapter here creates a channel whose SDK never started, so
        # Feishu always reports feishu_not_ready regardless of credentials.
        adapter = self._adapters.get(str(bot["id"]))
        if adapter is None:
            return {
                "ok": False,
                "platform": key,
                "error_code": "channel_not_started",
                "latency_ms": 0,
                "detail": {"bot_id": bot["id"]},
            }
        try:
            result = await asyncio.wait_for(adapter.health(), timeout=float(self.config_timeout(bot)))
        except asyncio.TimeoutError:
            return {
                "ok": False,
                "platform": key,
                "error_code": "timeout",
                "latency_ms": self._elapsed_ms(started),
                "detail": {},
            }
        except ChannelError as exc:
            return {
                "ok": False,
                "platform": key,
                "error_code": exc.code,
                "latency_ms": self._elapsed_ms(started),
                "detail": exc.detail,
            }
        ok = bool((result or {}).get("ok"))
        return {
            "ok": ok,
            "platform": key,
            "error_code": None if ok else str((result or {}).get("error_code") or "health_failed"),
            "latency_ms": self._elapsed_ms(started),
            "detail": self._sanitize_detail(result or {}),
        }

    @staticmethod
    def config_timeout(bot: dict) -> float:
        try:
            return min(30.0, max(2.0, float(_cfg_of(bot).get("timeout") or 10.0)))
        except (TypeError, ValueError):
            return 10.0

    @staticmethod
    def _sanitize_detail(detail: dict) -> dict:
        """响应里绝不出现 token / secret；只保留可读状态。"""
        banned = {
            "token",
            "secret",
            "app_secret",
            "bot_token",
            "access_token",
            "encoding_aes_key",
            "webhook_url",
            "authorization",
        }
        out: dict[str, Any] = {}
        for key, value in (detail or {}).items():
            if str(key).lower() in banned:
                continue
            if isinstance(value, dict):
                out[key] = ChannelRegistry._sanitize_detail(value)
            else:
                out[key] = value
        return out

    def _elapsed_ms(self, started: float) -> int:
        return max(0, int((self._now() - started) * 1000))

    # ---------------------------------------------------------------- routing
    async def invoke(self, action: str, bot: dict, args: dict, *, command_id: str | None = None) -> dict:
        if action not in {"message.send", "news.publish"}:
            raise ValueError(f"unsupported_action: {action}")
        adapter = self._adapters.get(str(bot.get("id") or "")) or self.build_adapter(bot)
        if adapter is None:
            raise RuntimeError("channel_not_configured")
        text = str(args.get("text") or "")
        if action == "news.publish":
            text = f"【今日新闻】{args.get('headline') or ''}"
        session_id = str(args.get("session_id") or "")
        if not session_id:
            raise ValueError("channel_requires_session_id")
        result = await adapter.send_text(session_id, text)
        if not result.ok:
            raise RuntimeError(result.error_code or "channel_send_failed")
        return {
            "ok": True,
            "sent": 1,
            "chats": [session_id],
            "receipts": [{"chat": session_id, "message_id": result.message_id}],
            "text": text[:80],
        }

    # ---------------------------------------------------------------- helpers
    def _require_supported(self, platform: str) -> str:
        key = normalize_platform(platform)
        if key in {"wechat_personal"}:
            raise ChannelError("not_supported", detail={"reason": "wechat_personal_no_official_api"})
        if key in {"qq_onebot", "qq_official", "mock"}:
            raise ChannelError("not_implemented", detail={"platform": key})
        if key not in PLATFORM_ADAPTERS:
            raise ChannelError("unsupported_platform", detail={"platform": key})
        return key

    def capability(self, platform: str) -> ChannelCapability:
        return capability_of(platform)
