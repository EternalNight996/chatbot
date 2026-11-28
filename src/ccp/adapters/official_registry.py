"""QQ 官方机器人多 AppID 注册表。

每个 ``transport == "official"`` 的 bot 拥有一个独立的 ``OfficialAdapter``
实例（独立 app_id / secret / token / WebSocket / 发送客户端）。注册表负责：

- 启动时为 DB 里已有的 official bot 各起一条连接；
- 新增 / 修改配置时替换旧实例并停掉旧连接；
- 删除 bot 时停掉对应连接；
- 作为 commands 的 ``official`` 路由适配器，按 bot 的 config.app_id 分发 invoke；
- ``status()`` 保持同步，并保留旧的 ``configured / app_id / connected / sandbox`` 字段。

密钥只从 DB 原始 config 读取，不进入 ``status()`` 或任何 API 响应。
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Callable

from ..db import Database
from ..ingest import Ingest
from ..services.bots import BotService
from ..services.shift_v2 import select_active_bot, shift_from_row, windows_overlap
from .official import OfficialAdapter

logger = logging.getLogger(__name__)

_SECRET_KEYS = ("app_secret", "client_secret", "secret")


def mask_app_id(app_id: str) -> str:
    return app_id[:5] + "***" if app_id else ""


def _config_of(item: dict) -> dict:
    raw = (item or {}).get("config")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _secret_of(cfg: dict) -> str:
    for key in _SECRET_KEYS:
        value = str(cfg.get(key) or "")
        if value:
            return value
    return ""


class OfficialBindingConflict(ValueError):
    """同 AppID 绑定兄弟 bot 时的班次冲突；携带与 POST /api/bots 一致的错误体。"""

    def __init__(self, conflict: dict) -> None:
        self.conflict = dict(conflict)
        super().__init__(str(conflict.get("code") or "shift_conflict"))


class OfficialRegistry:
    """official transport 的路由适配器 + 生命周期管理。"""

    name = "official"

    def __init__(
        self,
        ingest: Ingest,
        db: Database,
        bots: BotService,
        *,
        token_url: str,
        api_base: str,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._ingest = ingest
        self._db = db
        self._bots = bots
        self._token_url = token_url
        self._api_base = api_base
        self._now_fn = now_fn or datetime.now
        self._meta: dict[str, dict] = {}
        self._adapters: dict[str, OfficialAdapter] = {}

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        """为 DB 中已有的 official bot 各起一条连接。"""
        rows = await self._db.query(
            "SELECT * FROM bots WHERE transport = 'official' ORDER BY created_at ASC"
        )
        for row in rows:
            cfg = _config_of(row)
            self._remember(row["id"], row.get("name"), cfg)
            if str(cfg.get("app_id") or "") and _secret_of(cfg):
                await self._install(row["id"], row.get("name"), cfg)

    async def stop(self) -> None:
        seen: set[int] = set()
        for adapter in list(self._adapters.values()):
            if id(adapter) in seen:
                continue
            seen.add(id(adapter))
            try:
                await adapter.stop()
            except Exception:  # pragma: no cover - defensive
                logger.debug("official: stop shared adapter failed", exc_info=True)
        self._adapters.clear()
        self._meta.clear()

    async def remove_bot(self, bot_id: str) -> None:
        self._meta.pop(bot_id, None)
        await self._stop_adapter(bot_id)

    async def track_bot(self, bot_id: str) -> dict | None:
        """把 DB 里的最新 bot 记录同步进 status 缓存（不建立连接）。"""
        row = await self._db.query_one("SELECT * FROM bots WHERE id = ?", [bot_id])
        if row is None or row.get("transport") != "official":
            self._meta.pop(bot_id, None)
            return None
        self._remember(row["id"], row.get("name"), _config_of(row))
        return row

    async def register_bot(self, bot_id: str) -> OfficialAdapter | None:
        """按 bot 当前 DB config 建立/替换连接；缺 secret 时只停旧连接。"""
        row = await self.track_bot(bot_id)
        if row is None:
            await self._stop_adapter(bot_id)
            return None
        cfg = _config_of(row)
        app_id = str(cfg.get("app_id") or "")
        if not app_id or not _secret_of(cfg):
            await self._stop_adapter(bot_id)
            return None
        return await self._install(bot_id, row.get("name"), cfg)

    async def configure(
        self,
        *,
        app_id: str,
        secret: str,
        sandbox: bool = False,
        bot_id: str | None = None,
    ) -> dict:
        """PUT /api/official/config 的核心：写指定 bot 并重连。

        - 有 bot_id：只配置该 official bot；
        - 无 bot_id：仅一个 official bot 时作用于它，多个时 ValueError("bot_id_required")；
        - 一个都没有：沿用旧行为创建一个「官方机器人」再配置。
        """
        app_id = str(app_id or "").strip()
        secret = str(secret or "").strip()
        if not app_id or not secret:
            raise ValueError("app_id_and_secret_required")

        if bot_id:
            row = await self._db.query_one("SELECT * FROM bots WHERE id = ?", [bot_id])
            if row is None or row.get("transport") != "official":
                raise KeyError("official_bot_not_found")
        else:
            rows = await self._db.query(
                "SELECT * FROM bots WHERE transport = 'official' ORDER BY created_at ASC"
            )
            if len(rows) > 1:
                raise ValueError("bot_id_required")
            if rows:
                row = rows[0]
            else:
                created = await self._bots.create(
                    platform="qq",
                    name="官方机器人",
                    title="QQ 官方机器人",
                    transport="official",
                    endpoint="official",
                    config={"app_id": app_id},
                    mode="official",
                )
                row = await self._db.query_one("SELECT * FROM bots WHERE id = ?", [created["id"]])
                if row is None:
                    raise KeyError("official_bot_not_found")

        # 同 AppID 允许不同班次（两班倒），但同班/时间重叠必须拒绝；
        # 错误体与 POST /api/bots 的 shift conflict 保持一致。
        target_shift = shift_from_row(row)
        others = await self._db.query(
            "SELECT id, name, config, shift_id, shift_start, shift_end, shift_label"
            " FROM bots WHERE transport = 'official'"
        )
        for other in others:
            if other["id"] == row["id"]:
                continue
            if str(_config_of(other).get("app_id") or "") != app_id:
                continue
            other_shift = shift_from_row(other)
            if other_shift["shift_id"] == target_shift["shift_id"]:
                raise OfficialBindingConflict(
                    {
                        "code": "account_shift_conflict",
                        "account": app_id,
                        "shift_id": target_shift["shift_id"],
                        "existing_bot": other["id"],
                    }
                )
            if windows_overlap(other_shift, target_shift):
                raise OfficialBindingConflict(
                    {
                        "code": "shift_overlap",
                        "account": app_id,
                        "shift_id": target_shift["shift_id"],
                        "existing_bot": other["id"],
                    }
                )

        cfg = _config_of(row)
        cfg.update({"app_id": app_id, "app_secret": secret, "sandbox": bool(sandbox)})
        cfg.setdefault("auto", True)
        await self._bots.update(row["id"], {"config": cfg})
        self._remember(row["id"], row.get("name"), cfg)
        await self._install(row["id"], row.get("name"), cfg)
        return {"bot_id": row["id"], "status": self.status()}

    # --------------------------------------------------------------- routing
    async def _siblings_for_app(self, app_id: str) -> list[dict]:
        if not app_id:
            return []
        rows = await self._db.query(
            "SELECT * FROM bots WHERE transport = 'official' ORDER BY created_at ASC, id ASC"
        )
        return [
            row for row in rows if str(_config_of(row).get("app_id") or "") == app_id
        ]

    async def invoke(
        self, action: str, bot: dict, args: dict, *, command_id: str | None = None
    ) -> dict:
        app_id = str(_config_of(bot).get("app_id") or "")
        siblings = await self._siblings_for_app(app_id)
        if len(siblings) > 1:
            active, state = select_active_bot(siblings, self._now_fn())
            if state != "active" or active is None or str(active.get("id")) != str(bot.get("id")):
                raise RuntimeError("official_off_shift")
        adapter = self._adapter_for(bot)
        if adapter is None:
            # bot 可能是启动后新建的，或配置刚变更过。
            await self.register_bot(str((bot or {}).get("id") or ""))
            adapter = self._adapter_for(bot)
        if adapter is None:
            raise RuntimeError("official_not_configured")
        return await adapter.invoke(action, bot, args, command_id=command_id)

    def _adapter_for(self, bot: dict) -> OfficialAdapter | None:
        bot_id = str((bot or {}).get("id") or "")
        app_id = str(_config_of(bot).get("app_id") or "")
        adapter = self._adapters.get(bot_id)
        if adapter is not None and (not app_id or adapter.app_id == app_id):
            return adapter
        if app_id:
            for item in self._adapters.values():
                if item.app_id == app_id:
                    return item
        return None

    # ---------------------------------------------------------------- status
    def status(self) -> dict:
        """同步状态：items 按 bot 列出，同时保留旧的单实例字段。"""
        items: list[dict] = []
        for bot_id, meta in self._meta.items():
            adapter = self._adapters.get(bot_id)
            app_id = str(meta.get("app_id") or "")
            items.append(
                {
                    "bot_id": bot_id,
                    "name": str(meta.get("name") or ""),
                    "app_id": mask_app_id(app_id),
                    "connected": bool(adapter.connected) if adapter is not None else False,
                    "sandbox": bool(meta.get("sandbox", False)),
                    "configured": bool(app_id and meta.get("has_secret")),
                }
            )
        items.sort(key=lambda item: (item["name"], item["bot_id"]))
        first = items[0] if items else {}
        primary = next((item for item in items if item["configured"]), first)
        return {
            "configured": any(item["configured"] for item in items),
            "items": items,
            # 旧字段：单实例时代的选择器 / 状态页仍可读。
            "app_id": primary.get("app_id", ""),
            "connected": any(item["connected"] for item in items),
            "sandbox": bool(primary.get("sandbox", False)),
        }

    # --------------------------------------------------------------- helpers
    def _remember(self, bot_id: str, name: Any, cfg: dict) -> None:
        self._meta[bot_id] = {
            "name": str(name or ""),
            "app_id": str(cfg.get("app_id") or ""),
            "sandbox": bool(cfg.get("sandbox", False)),
            "has_secret": bool(_secret_of(cfg)),
        }

    async def _install(self, bot_id: str, name: Any, cfg: dict) -> OfficialAdapter:
        app_id = str(cfg.get("app_id") or "")
        # 同 AppID 的多班 bot 共用一个 adapter：只保留一条 WS，事件按当班路由。
        shared = next(
            (
                adapter
                for owner, adapter in self._adapters.items()
                if owner != bot_id and app_id and adapter.app_id == app_id
            ),
            None,
        )
        if shared is not None:
            self._adapters[bot_id] = shared
            self._remember(bot_id, name, cfg)
            logger.info("official: reuse adapter app_id=%s for bot=%s", app_id, bot_id)
            return shared
        old = self._adapters.pop(bot_id, None)
        if old is not None and not any(item is old for item in self._adapters.values()):
            try:
                await old.stop()
            except Exception:  # pragma: no cover - defensive
                logger.debug("official: stop old adapter %s failed", bot_id, exc_info=True)
        adapter = OfficialAdapter(
            self._ingest,
            self._db,
            self._bots,
            app_id=app_id,
            client_secret=_secret_of(cfg),
            sandbox=bool(cfg.get("sandbox", False)),
            token_url=self._token_url,
            api_base=self._api_base,
            bot_id=bot_id,
            now_fn=self._now_fn,
        )
        self._adapters[bot_id] = adapter
        self._remember(bot_id, name, cfg)
        asyncio.create_task(adapter.start(), name=f"ccp-official-{bot_id}")
        return adapter

    async def _stop_adapter(self, bot_id: str) -> None:
        adapter = self._adapters.pop(bot_id, None)
        if adapter is None:
            return
        if any(item is adapter for item in self._adapters.values()):
            # 同 AppID 还有别的班次 bot 在用同一个连接，不能停。
            return
        try:
            await adapter.stop()
        except Exception:  # pragma: no cover - defensive
            logger.debug("official: stop adapter %s failed", bot_id, exc_info=True)
