from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer

from .. import __version__
from .context import AppContext

GetContext = Callable[[], AppContext]

DASHBOARD_URI = "ui://control/dashboard.html"
WEB_DIR = Path(__file__).resolve().parents[1] / "web"

INSTRUCTIONS = """Chatbot Control Plane — 多平台机器人集群控制面。

Observe:
  fleet_list_bots / fleet_get_bot / fleet_health / fleet_overview / fleet_bot_chats,
  observe_query_events(bot_id, session_id, kinds, level, since_id, limit),
  observe_trace, observe_metrics, antirevoke_list, antirevoke_stats
Control:
  control_send_command({text:"@小梦 ..."} | {action, bot_ids, args}),
  control_get_command, control_list_commands,
  bot_set_work, bot_set_persona, bot_persona_history,
  fleet_create_bot, fleet_update_bot
Messaging:
  qq_send(session_id:"qq:group:984074316", text), qq_groups()
Gateway:
  gateway_status, gateway_restart
AI:
  ai_status, ai_chat(text)

约定：
- 指令是异步的：control_send_command 返回句柄，poll control_get_command；
- 目标逐台 queued -> dispatched -> acked/skipped/failed，整体收敛 done/partial/skipped/failed；
- 机器人工作状态 paused 时 message 类动作会被 skipped（不是 failed）；
- session_id 形如 qq:group:<群号> / qq:private:<QQ号>。
"""


def build_mcp(get_ctx: GetContext) -> MCPServer:
    mcp = MCPServer(name="chatbot-cp", version=__version__, instructions=INSTRUCTIONS)

    # --------------------------------------------------------------- app
    @mcp.resource(
        DASHBOARD_URI,
        name="员工总控台面板",
        title="员工总控台",
        description="Pop Art 风格的员工总控面板：员工、派活、防撤回。",
        mime_type="text/html;profile=mcp-app",
    )
    async def control_panel_resource() -> str:
        return (WEB_DIR / "pop.html").read_text(encoding="utf-8")

    @mcp.tool(
        description="打开员工总控台面板（渲染 Pop Art 控制台）。",
        meta={"ui": {"resourceUri": DASHBOARD_URI}},
    )
    async def control_panel() -> str:
        return "总控台面板已打开：员工 / 派活 / 防撤回。"

    @mcp.tool(description="员工列表（与面板同构）。", structured_output=True)
    async def control_employees() -> dict[str, Any]:
        items = await get_ctx().bots.list()
        return {"items": items, "total": len(items)}

    @mcp.tool(description="最近派活记录（与面板同构）。", structured_output=True)
    async def control_commands(limit: int = 30) -> dict[str, Any]:
        items = await get_ctx().commands.list(limit=max(1, min(limit, 100)))
        return {"items": items, "total": len(items)}

    @mcp.tool(description="派活：自然语言 + @员工，立即返回指令句柄。", structured_output=True)
    async def control_dispatch(text: str, bot_ids: list[str] | None = None) -> dict[str, Any]:
        return await get_ctx().commands.create(text=text, bot_ids=bot_ids, actor="mcp")

    @mcp.tool(description="打开或关闭某个员工的工作状态。", structured_output=True)
    async def control_set_work(bot_id: str, enabled: bool) -> dict[str, Any]:
        return await get_ctx().bots.set_work(bot_id, enabled, source="mcp")

    @mcp.tool(description="防撤回档案（与面板同构）。", structured_output=True)
    async def control_recall(limit: int = 100) -> dict[str, Any]:
        ctx = get_ctx()
        items = await ctx.antirevoke.list(limit=max(1, min(limit, 300)))
        return {"items": items, "stats": await ctx.antirevoke.stats()}

    # ------------------------------------------------------------- observe
    @mcp.tool(description="List managed bots with platform, work state, persona and 1m/5m stats.", structured_output=True)
    async def fleet_list_bots() -> dict[str, Any]:
        bots = await get_ctx().bots.list()
        return {"items": bots, "total": len(bots)}

    @mcp.tool(description="Get one managed bot by id (secrets are never returned).", structured_output=True)
    async def fleet_get_bot(bot_id: str) -> dict[str, Any]:
        bot = await get_ctx().bots.get(bot_id)
        if bot is None:
            raise ValueError(f"bot_not_found: {bot_id}")
        return bot

    @mcp.tool(description="Latest health probe for every managed bot.")
    async def fleet_health(bot_id: str | None = None) -> dict[str, Any]:
        items = await get_ctx().fleet.health(bot_id=bot_id)
        return {"items": items, "total": len(items)}

    @mcp.tool(description="Query the append-only event log. kinds are prefixes, e.g. ['llm','error','command'].")
    async def observe_query_events(
        bot_id: str | None = None,
        kinds: list[str] | None = None,
        level: str | None = None,
        since_id: int | None = None,
        session_id: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        items, cursor = await get_ctx().observe.events(
            bot_id=bot_id,
            kinds=kinds,
            level=level,
            since_id=since_id,
            session_id=session_id,
            limit=min(limit, 500),
        )
        return {"items": items, "next_cursor": cursor}

    @mcp.tool(description="All events that share one trace id, oldest first.", structured_output=True)
    async def observe_trace(trace_id: str) -> dict[str, Any]:
        return {"trace_id": trace_id, "items": await get_ctx().observe.trace(trace_id)}

    @mcp.tool(description="Bucketed event/error/latency/token metrics for a time window.", structured_output=True)
    async def observe_metrics(window_min: int = 15, bucket_min: int = 1) -> dict[str, Any]:
        return await get_ctx().observe.metrics(window_min=window_min, bucket_min=bucket_min)

    @mcp.tool(description="Fleet KPI snapshot (bots online, events, errors, latency, tokens).", structured_output=True)
    async def observe_overview() -> dict[str, Any]:
        return await get_ctx().fleet.overview()

    # ------------------------------------------------------------- control
    @mcp.tool(description="Dispatch a task to bots. Use text with @mentions, or action + bot_ids + args.")
    async def control_send_command(
        text: str | None = None,
        action: str | None = None,
        bot_ids: list[str] | None = None,
        args: dict | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return await get_ctx().commands.create(
            text=text,
            action=action,
            bot_ids=bot_ids,
            args=args,
            idempotency_key=idempotency_key,
            actor="mcp",
        )

    @mcp.tool(description="Read a command with per-target states.")
    async def control_get_command(command_id: str) -> dict[str, Any]:
        command = await get_ctx().commands.get(command_id)
        if command is None:
            raise ValueError(f"command_not_found: {command_id}")
        return command

    @mcp.tool(description="Turn a bot's work on or off.")
    async def bot_set_work(bot_id: str, enabled: bool) -> dict[str, Any]:
        return await get_ctx().bots.set_work(bot_id, enabled, source="mcp")

    @mcp.tool(description="Replace a bot's persona (new immutable memory revision).")
    async def bot_set_persona(bot_id: str, text: str, base_revision: int | None = None) -> dict[str, Any]:
        return await get_ctx().bots.set_persona(bot_id, text, base_revision=base_revision, source="mcp")

    @mcp.tool(description="List archived recalled messages (anti-revoke).")
    async def antirevoke_list(limit: int = 50, bot_id: str | None = None) -> dict[str, Any]:
        items = await get_ctx().antirevoke.list(limit=min(limit, 200), bot_id=bot_id)
        return {"items": items, "total": len(items)}


    # ------------------------------------------------------------- fleet ops
    @mcp.tool(description="集群 KPI 总览：在线数、事件、错误、延迟、tokens。", structured_output=True)
    async def fleet_overview() -> dict[str, Any]:
        return await get_ctx().fleet.overview()

    @mcp.tool(description="某个机器人的会话列表（群/私聊），带最近事件数与时间。", structured_output=True)
    async def fleet_bot_chats(bot_id: str) -> dict[str, Any]:
        import json as _json

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError(f"bot_not_found: {bot_id}")
        rows = await ctx.db.query(
            "SELECT session_id, COUNT(*) AS n, MAX(ts) AS last_ts"
            " FROM events WHERE bot_id = ? AND session_id IS NOT NULL"
            " GROUP BY session_id ORDER BY last_ts DESC LIMIT 100",
            [bot_id],
        )
        row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        try:
            cfg = _json.loads((row or {}).get("config") or "{}")
        except Exception:
            cfg = {}
        names = cfg.get("group_names") or {}
        allowed = {
            str(item.get("group_id"))
            for item in (await ctx.groups.list(bot_id=bot["id"]) if ctx.groups is not None else [])
            if item.get("enabled")
        }
        items = []
        seen = set()
        for r in rows:
            sid = r["session_id"] or ""
            if sid.startswith("qq:group:") and sid.rsplit(":", 1)[-1] not in allowed:
                continue
            seen.add(sid)
            items.append(
                {
                    "session_id": sid,
                    "kind": sid.split(":")[1] if sid.count(":") >= 2 else "chat",
                    "name": names.get(sid.rsplit(":", 1)[-1], sid.rsplit(":", 1)[-1]),
                    "count": int(r["n"] or 0),
                    "last_ts": int(r["last_ts"] or 0),
                }
            )
        return {"items": items, "total": len(items)}

    @mcp.tool(description="重新同步 OneBot 账号信息（昵称、群列表），返回对应员工。", structured_output=True)
    async def fleet_sync() -> dict[str, Any]:
        from ..services.onebot_sync import sync_account

        ctx = get_ctx()
        bot = await sync_account(
            db=ctx.db,
            bots=ctx.bots,
            base_url=ctx.settings.onebot_url,
            token=ctx.settings.onebot_token,
        )
        if bot is None:
            raise ValueError("onebot_not_ready")
        return bot

    @mcp.tool(description="新建员工（平台适配器可由 MengBot 指定）。", structured_output=True)
    async def fleet_create_bot(
        name: str,
        platform: str = "qq",
        title: str = "",
        persona: str = "",
        transport: str = "mock",
        config: dict | None = None,
    ) -> dict[str, Any]:
        ctx = get_ctx()
        bot = await ctx.bots.create(
            platform=platform,
            name=name,
            title=title,
            persona=persona,
            transport=transport,
            config=config or {},
            actor="mcp",
        )
        if transport == "official" and ctx.official is not None:
            await ctx.official.register_bot(bot["id"])
            bot = await ctx.bots.get(bot["id"]) or bot
        return bot

    @mcp.tool(description="移除员工（同时停掉没有梦神机器人时的内置驱动）。", structured_output=True)
    async def fleet_delete_bot(bot_id: str) -> dict[str, Any]:
        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError(f"bot_not_found: {bot_id}")
        if bot.get("transport") == "official" and ctx.official is not None:
            await ctx.official.remove_bot(bot_id)
        await ctx.bots.delete(bot_id)
        # 删除员工不停共享驱动：驱动只由显式 gateway.stop 工具停止。
        return {"ok": True, "deleted": bot_id, "gateway_stopped": False}

    @mcp.tool(description="切换梦神机器人绑定的 QQ 账号（自动注入并同步群列表）。", structured_output=True)
    async def bot_switch_account(bot_id: str, uin: str) -> dict[str, Any]:
        import json as _json

        import httpx as _httpx

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError(f"bot_not_found: {bot_id}")
        base = (ctx.settings.gateway_admin_url or "http://127.0.0.1:5099").rstrip("/")
        async with _httpx.AsyncClient(timeout=30.0) as client:
            login = await client.post(
                f"{base}/api/login",
                json={"username": ctx.settings.gateway_admin_user, "password": ctx.settings.gateway_admin_password},
            )
            tok = str((login.json() or {}).get("token") or "")
            if not tok:
                raise ValueError("driver_admin_login_failed")
            procs = await client.get(f"{base}/api/processes", headers={"authorization": f"Bearer {tok}"})
            items = (procs.json() or {}).get("list") or []
            target = next((p for p in items if str((p.get("account") or {}).get("uin")) == str(uin)), None)
            if target is None:
                raise ValueError(f"account_not_found: {uin}")
            if not (target.get("injected") and target.get("connected")):
                await client.post(
                    f"{base}/api/processes/{target.get('pid')}/load",
                    headers={"authorization": f"Bearer {tok}"},
                    json={},
                )
        row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        try:
            cfg = _json.loads((row or {}).get("config") or "{}")
        except Exception:
            cfg = {}
        cfg["uin"] = uin
        cfg["self_id"] = uin
        updated = await ctx.bots.update(bot_id, {"config": cfg})
        return {"ok": True, "bot": updated}

    @mcp.tool(description="更新员工名称/标题/标签/配置（群列表等）。", structured_output=True)
    async def fleet_update_bot(
        bot_id: str,
        name: str | None = None,
        title: str | None = None,
        tags: list[str] | None = None,
        config: dict | None = None,
    ) -> dict[str, Any]:
        patch: dict[str, Any] = {}
        if name is not None:
            patch["name"] = name
        if title is not None:
            patch["title"] = title
        if tags is not None:
            patch["tags"] = tags
        if config is not None:
            patch["config"] = config
        ctx = get_ctx()
        before = await ctx.bots.get(bot_id)
        updated = await ctx.bots.update(bot_id, patch)
        if updated.get("transport") == "official" and ctx.official is not None:
            if config is None:
                await ctx.official.track_bot(bot_id)
            else:
                old_cfg = (before or {}).get("config") or {}
                new_cfg = updated.get("config") or {}
                changed_secret = any(
                    key in (config or {}) for key in ("app_secret", "client_secret", "secret")
                )
                if (
                    changed_secret
                    or old_cfg.get("app_id") != new_cfg.get("app_id")
                    or bool(old_cfg.get("sandbox")) != bool(new_cfg.get("sandbox"))
                ):
                    await ctx.official.register_bot(bot_id)
                    updated = await ctx.bots.get(bot_id) or updated
                else:
                    await ctx.official.track_bot(bot_id)
        return updated

    # ------------------------------------------------------------ gateway
    @mcp.tool(description="内置驱动状态：模式、是否就绪、端口、日志尾部。", structured_output=True)
    async def gateway_status() -> dict[str, Any]:
        ctx = get_ctx()
        sup = ctx.gateway
        base = {"provider": ctx.settings.provider, "onebot_url": ctx.settings.onebot_url or None}
        if sup is None:
            base["mode"] = "external"
            return base
        base["mode"] = "embedded"
        base.update(sup.status())
        base["log_tail"] = sup.log_tail(20)
        if ctx.watchdog is not None:
            base["watchdog"] = True
        return base

    @mcp.tool(description="重启内置驱动（协议端）。", structured_output=True)
    async def gateway_restart() -> dict[str, Any]:
        ctx = get_ctx()
        sup = ctx.gateway
        if sup is None:
            raise ValueError("gateway_not_embedded")
        await sup.stop()
        import asyncio as _asyncio

        _asyncio.create_task(sup.start(), name="ccp-gateway-restart")
        return {"ok": True, "restarting": True}

    # -------------------------------------------------------------- ai
    @mcp.tool(description="AI 回复开关/模型/是否有密钥。", structured_output=True)
    async def ai_status() -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.ai is None:
            return {"enabled": False, "reason": "no_onebot_adapter"}
        return ctx.ai.status()

    @mcp.tool(description="试跑一次 LLM 回复（不发送到 QQ）。", structured_output=True)
    async def ai_chat(text: str, bot_id: str | None = None) -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.ai is None:
            raise ValueError("ai_not_configured")
        bot = await ctx.bots.get(bot_id) if bot_id else None
        if bot is None:
            bots = await ctx.bots.list()
            real = [b for b in bots if b.get("transport") != "mock"]
            bot = (real or bots)[0] if (real or bots) else None
        if bot is None:
            raise ValueError("bot_not_found")
        import time as _time

        started = _time.monotonic()
        reply, tin, tout = await ctx.ai._chat(bot, [], text)
        return {
            "reply": reply,
            "latency_ms": int((_time.monotonic() - started) * 1000),
            "tokens_in": tin,
            "tokens_out": tout,
        }

    # ---------------------------------------------------------- messaging
    @mcp.tool(
        description="直接往某个会话发文本。session_id 形如 qq:group:984074316 / qq:private:2472674814。",
        structured_output=True,
    )
    async def qq_send(session_id: str, text: str, bot_id: str | None = None) -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.onebot is None:
            raise ValueError("onebot_not_configured")
        bot = await ctx.bots.get(bot_id) if bot_id else None
        if bot is None:
            bots = await ctx.bots.list()
            pool = [b for b in bots if b.get("transport") == "onebot"]
            bot = pool[0] if pool else None
        if bot is None:
            raise ValueError("onebot_bot_not_found")
        if str(session_id).startswith("qq:group:"):
            from ..services.groups import effective_policy

            gid = str(session_id).rsplit(":", 1)[-1]
            if await effective_policy(ctx.groups, bot, gid) is None:
                raise ValueError("group_not_allowed")
        from ..services.messaging import send_text

        return await send_text(ctx, bot, session_id, text)

    @mcp.tool(description="机器人已加入的群（来自账号同步）。", structured_output=True)
    async def qq_groups(bot_id: str | None = None) -> dict[str, Any]:
        import json as _json

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id) if bot_id else None
        if bot is None:
            bots = await ctx.bots.list()
            pool = [b for b in bots if b.get("transport") == "onebot"]
            bot = pool[0] if pool else None
        if bot is None:
            return []
        row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot["id"]])
        try:
            cfg = _json.loads((row or {}).get("config") or "{}")
        except Exception:
            cfg = {}
        names = cfg.get("group_names") or {}
        rows = await ctx.groups.list(bot_id=bot["id"]) if ctx.groups is not None else []
        items = [
            {
                "group_id": int(item["group_id"]),
                "name": names.get(str(item["group_id"]), item.get("name") or str(item["group_id"])),
                "enabled": bool(item.get("enabled")),
            }
            for item in rows
            if str(item.get("group_id") or "").isdigit()
        ]
        return {"items": items, "total": len(items)}

    # ----------------------------------------------------- misc extenders
    @mcp.tool(description="最近指令列表（含每条的目标与状态）。", structured_output=True)
    async def control_list_commands(limit: int = 30) -> dict[str, Any]:
        items = await get_ctx().commands.list(limit=max(1, min(limit, 100)))
        return {"items": items, "total": len(items)}

    @mcp.tool(description="员工人设版本历史。", structured_output=True)
    async def bot_persona_history(bot_id: str, limit: int = 20) -> dict[str, Any]:
        ctx = get_ctx()
        items = await ctx.bots._memory.history(bot_id, "persona", "persona", max(1, min(limit, 100)))
        return {"items": items, "total": len(items)}

    @mcp.tool(description="防撤回统计。", structured_output=True)
    async def antirevoke_stats() -> dict[str, Any]:
        return await get_ctx().antirevoke.stats()


    # --------------------------------------------------------------- duty
    @mcp.tool(description="设置/交接值班人（轮值）。duty 传空字符串表示清空。", structured_output=True)
    async def duty_set(bot_id: str, duty: str, since: int | None = None) -> dict[str, Any]:
        patch: dict[str, Any] = {"duty": duty}
        if since is not None:
            patch["duty_since"] = int(since)
        return await get_ctx().bots.update(bot_id, patch)

    @mcp.tool(description="查看集群值班状态：每个机器人的值班人、开始时间、工作状态。", structured_output=True)
    async def duty_status() -> dict[str, Any]:
        bots = await get_ctx().bots.list()
        items = [
            {
                "bot_id": b["id"],
                "name": b["name"],
                "duty": b.get("duty") or "",
                "duty_since": b.get("duty_since"),
                "work_state": b["work_state"],
                "status": b["status"],
                "transport": b.get("transport") or "",
            }
            for b in bots
        ]
        return {"items": items, "total": len(items)}

    # --------------------------------------------------------------- chat
    @mcp.tool(description="读取某个会话的历史消息（role: user/assistant）。", structured_output=True)
    async def chat_messages(session_id: str, limit: int = 80) -> dict[str, Any]:
        ctx = get_ctx()
        rows = await ctx.db.query(
            "SELECT role, sender, content, ts FROM messages WHERE session_id = ?"
            " ORDER BY ts DESC LIMIT ?",
            [session_id, max(1, min(limit, 300))],
        )
        rows.reverse()
        return {"items": rows, "total": len(rows)}

    @mcp.tool(description="往某个会话直接发文本（会落 messages，UI 可见）。", structured_output=True)
    async def chat_send(session_id: str, text: str, bot_id: str | None = None) -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.onebot is None:
            raise ValueError("onebot_not_configured")
        bot = await ctx.bots.get(bot_id) if bot_id else None
        if bot is None:
            bots = await ctx.bots.list()
            pool = [b for b in bots if b.get("transport") == "onebot"]
            bot = pool[0] if pool else None
        if bot is None:
            raise ValueError("onebot_bot_not_found")
        from ..services.messaging import send_text

        return await send_text(ctx, bot, session_id, text)

    # -------------------------------------------------------------- config
    @mcp.tool(description="读取运行配置（AI 开关/模型/冷却、网关状态）。", structured_output=True)
    async def config_get() -> dict[str, Any]:
        ctx = get_ctx()
        s = ctx.settings
        return {
            "provider": s.provider,
            "onebot_url": s.onebot_url,
            "ai": {
                "enabled": s.ai_enabled,
                "base": s.llm_base,
                "model": s.llm_model,
                "cooldown": s.ai_cooldown,
                "require_mention": s.ai_require_mention,
                "max_tokens": s.ai_max_tokens,
            },
            "gateway": ctx.gateway.status() if ctx.gateway is not None else None,
        }

    @mcp.tool(description="修改运行配置并持久化（data/runtime.json）。", structured_output=True)
    async def config_set(
        ai_enabled: bool | None = None,
        llm_model: str | None = None,
        ai_cooldown: int | None = None,
        ai_require_mention: bool | None = None,
        ai_max_tokens: int | None = None,
    ) -> dict[str, Any]:
        ctx = get_ctx()
        values = {}
        if ai_enabled is not None:
            values["ai_enabled"] = ai_enabled
        if llm_model is not None:
            values["llm_model"] = llm_model
        if ai_cooldown is not None:
            values["ai_cooldown"] = int(ai_cooldown)
        if ai_require_mention is not None:
            values["ai_require_mention"] = ai_require_mention
        if ai_max_tokens is not None:
            values["ai_max_tokens"] = int(ai_max_tokens)
        if not values:
            raise ValueError("no_fields")
        ctx.settings.save_runtime_overrides(values)
        return {"ok": True, "applied": values}

    # ------------------------------------------------------------- official
    @mcp.tool(description="QQ 官方机器人通道状态（是否配置/已连接）。", structured_output=True)
    async def official_status() -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.official is None:
            return {"configured": False, "reason": "not_configured"}
        return ctx.official.status()

    @mcp.tool(description="配置 QQ 官方机器人（AppID/AppSecret）并立即重连；多 AppID 时用 bot_id 指定。", structured_output=True)
    async def official_config(
        app_id: str,
        secret: str,
        sandbox: bool = False,
        bot_id: str | None = None,
    ) -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.official is None:
            raise ValueError("official_registry_unavailable")
        result = await ctx.official.configure(
            app_id=app_id, secret=secret, sandbox=sandbox, bot_id=bot_id
        )
        return {"ok": True, "bot_id": result["bot_id"], "status": result["status"]}

    # ------------------------------------------------------------ models / ai
    @mcp.tool(description="AI 厂商列表：内置/本地、是否已配置密钥（掩码）。", structured_output=True)
    async def providers_list() -> dict[str, Any]:
        from .routes import AI_PROVIDERS, _mask_key

        ctx = get_ctx()
        keys = getattr(ctx.settings, "provider_keys", {}) or {}
        items = []
        for p in AI_PROVIDERS:
            item = dict(p)
            base_l = (p.get("base") or "").lower()
            item["builtin"] = p["id"] == "ollama" or "127.0.0.1" in base_l or "localhost" in base_l
            k = keys.get(p["id"], "")
            item["has_key"] = bool(k)
            item["key_hint"] = _mask_key(k)
            items.append(item)
        return {"items": items}

    @mcp.tool(description="读取 AI 配置（当前厂商、模型、密钥状态、策略开关）。", structured_output=True)
    async def ai_config_get() -> dict[str, Any]:
        ctx = get_ctx()
        s = ctx.settings
        keys = getattr(s, "provider_keys", {}) or {}
        return {
            "provider": s.llm_provider,
            "base": s.llm_base,
            "model": s.llm_model,
            "has_key": bool(keys.get(s.llm_provider or "") or s.llm_key),
            "enabled": s.ai_enabled,
            "cooldown": s.ai_cooldown,
            "require_mention": s.ai_require_mention,
            "max_tokens": s.ai_max_tokens,
        }

    @mcp.tool(description="修改 AI 配置并立即生效（厂商/模型/密钥/开关/冷却等）。", structured_output=True)
    async def ai_config_set(
        provider: str | None = None,
        base: str | None = None,
        model: str | None = None,
        key: str | None = None,
        enabled: bool | None = None,
        cooldown: int | None = None,
        require_mention: bool | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        ctx = get_ctx()
        values: dict[str, Any] = {}
        if provider:
            values["llm_provider"] = provider
        if base:
            values["llm_base"] = base
        if model:
            values["llm_model"] = model
        if key:
            values["llm_key"] = key
        if enabled is not None:
            values["ai_enabled"] = enabled
        if cooldown is not None:
            values["ai_cooldown"] = int(cooldown)
        if require_mention is not None:
            values["ai_require_mention"] = require_mention
        if max_tokens is not None:
            values["ai_max_tokens"] = int(max_tokens)
        if not values:
            raise ValueError("no_fields")
        ctx.settings.save_ai_overrides(values)
        return {"ok": True, "applied": {k: (v if k != "llm_key" else "***") for k, v in values.items()}}

    @mcp.tool(description="用当前（或指定）配置真实请求一次模型，返回回复与回执模型。", structured_output=True)
    async def ai_test(provider: str = "", base: str = "", model: str = "", key: str = "") -> dict[str, Any]:
        import time as _t

        import httpx as _httpx

        ctx = get_ctx()
        s = ctx.settings
        provider = provider or s.llm_provider or ""
        base = base or s.llm_base or ""
        model = model or s.llm_model or ""
        keys = getattr(s, "provider_keys", {}) or {}
        key = key or keys.get(provider, "") or s.llm_key
        if not base or not model:
            raise ValueError("base_and_model_required")
        if not key:
            raise ValueError("key_required")
        started = _t.monotonic()
        async with _httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                base.rstrip("/") + "/chat/completions",
                headers={"authorization": f"Bearer {key}"},
                json={"model": model, "messages": [{"role": "user", "content": "reply: OK"}], "max_tokens": 16},
            )
        if resp.status_code >= 400:
            raise ValueError(f"upstream_{resp.status_code}: {resp.text[:160]}")
        data = resp.json() or {}
        reply = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")
        return {
            "ok": True,
            "reply": reply,
            "model": data.get("model"),
            "response_id": data.get("id"),
            "latency_ms": int((_t.monotonic() - started) * 1000),
        }

    @mcp.tool(description="最近一次真实模型调用回执（模型、响应 id、时间）。", structured_output=True)
    async def ai_last_call() -> dict[str, Any]:
        ctx = get_ctx()
        meta = dict(getattr(ctx.ai, "last_call", None) or {}) if ctx.ai is not None else {}
        return {"last": meta}

    @mcp.tool(description="把机器人切到指定厂商/模型（按机器人覆盖全局）。", structured_output=True)
    async def bot_set_model(bot_id: str, provider: str, model: str) -> dict[str, Any]:
        import json as _json

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError("bot_not_found")
        row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        cfg = _json.loads((row or {}).get("config") or "{}")
        cfg["llm_provider"] = provider
        cfg["llm_model"] = model
        return await ctx.bots.update(bot_id, {"config": cfg})

    # -------------------------------------------------------------- qq / account
    @mcp.tool(description="当前驱动里已登录的 QQ 账号（uin/昵称/是否注入）。", structured_output=True)
    async def accounts_list() -> dict[str, Any]:
        from ..services.qq_accounts import QqAccounts

        ctx = get_ctx()
        items = await QqAccounts(ctx.settings).accounts()
        return {"items": items, "total": len(items)}

    # --------------------------------------------------------------- strategies
    @mcp.tool(description="策略库（静默/被动@/全量/主动答疑/值班活跃）及参数。", structured_output=True)
    async def strategies_list() -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.ai is None:
            return {"items": []}
        return {"items": ctx.ai._strategies.list()}

    @mcp.tool(description="调整某条策略的参数（冷却/概率/上限/生效时段）。", structured_output=True)
    async def strategy_update(
        strategy_id: str,
        cooldown_s: int | None = None,
        prob: float | None = None,
        hourly_cap: int | None = None,
        daily_cap: int | None = None,
        active_hours: str | None = None,
    ) -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.ai is None:
            raise ValueError("ai_not_configured")
        values: dict[str, Any] = {}
        if cooldown_s is not None:
            values["cooldown_s"] = int(cooldown_s)
        if prob is not None:
            values["prob"] = float(prob)
        if hourly_cap is not None:
            values["hourly_cap"] = int(hourly_cap)
        if daily_cap is not None:
            values["daily_cap"] = int(daily_cap)
        if active_hours is not None:
            values["active_hours"] = active_hours
        item = ctx.ai._strategies.update(strategy_id, values)
        if item is None:
            raise ValueError("strategy_not_found")
        return item

    @mcp.tool(description="给机器人绑定被动/主动策略（passive: quiet|mention|open，proactive: off|faq|ambient|companion）。", structured_output=True)
    async def bot_set_strategies(bot_id: str, passive: str = "", proactive: str = "") -> dict[str, Any]:
        import json as _json

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError("bot_not_found")
        row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        cfg = _json.loads((row or {}).get("config") or "{}")
        if passive:
            cfg["strategy_passive"] = passive
        if proactive == "":
            cfg.pop("strategy_proactive", None)
        else:
            cfg["strategy_proactive"] = proactive
        return await ctx.bots.update(bot_id, {"config": cfg})

    # -------------------------------------------------------------------- roles
    @mcp.tool(description="角色模板：管家 / 值班客服（人设+策略+值班）。", structured_output=True)
    async def roles_list() -> dict[str, Any]:
        from ..services.roles import ROLES

        return {"items": ROLES}

    @mcp.tool(description="给机器人套用角色模板（联动人设、策略与值班）。", structured_output=True)
    async def bot_set_role(bot_id: str, role_id: str, apply_persona: bool = True) -> dict[str, Any]:
        import json as _json

        from ..services.roles import find as find_role

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError("bot_not_found")
        role = find_role(role_id)
        if role is None:
            raise ValueError("role_not_found")
        row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        cfg = _json.loads((row or {}).get("config") or "{}")
        cfg["role_id"] = role_id
        cfg["strategy_passive"] = role["passive"]
        cfg["strategy_proactive"] = role["proactive"]
        cfg["duty"] = role.get("duty") or {}
        updated = await ctx.bots.update(bot_id, {"config": cfg, "title": role["title"]})
        if apply_persona:
            await ctx.bots.set_persona(bot_id, role["persona"])
            updated = await ctx.bots.get(bot_id)
        return updated

    @mcp.tool(description="设置机器人值班时段（主动策略只在该时段生效）。", structured_output=True)
    async def bot_set_duty_hours(bot_id: str, start: int, end: int, weekdays: str = "1,2,3,4,5,6,7") -> dict[str, Any]:
        import json as _json

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError("bot_not_found")
        row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        cfg = _json.loads((row or {}).get("config") or "{}")
        days = [int(x) for x in str(weekdays).split(",") if str(x).strip().isdigit()]
        cfg["duty"] = {"start": int(start), "end": int(end), "weekdays": days or [1, 2, 3, 4, 5, 6, 7]}
        return await ctx.bots.update(bot_id, {"config": cfg})

    # --------------------------------------------------------------- announce
    @mcp.tool(description="设置机器人定时公告（每天 HH:MM 向指定会话发送）。", structured_output=True)
    async def announce_schedule(bot_id: str, enabled: bool, time: str, sessions: str, text: str) -> dict[str, Any]:
        import json as _json

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError("bot_not_found")
        row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        cfg = _json.loads((row or {}).get("config") or "{}")
        cfg["announce"] = {
            "enabled": bool(enabled),
            "time": time,
            "sessions": [s.strip() for s in str(sessions).split(",") if s.strip()],
            "text": text,
            "weekdays": [1, 2, 3, 4, 5, 6, 7],
        }
        return await ctx.bots.update(bot_id, {"config": cfg})

    @mcp.tool(description="立即向指定会话发送公告（走 OneBot 并落库）。", structured_output=True)
    async def announce_send(bot_id: str, session_id: str, text: str) -> dict[str, Any]:
        from ..services.messaging import send_text

        ctx = get_ctx()
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise ValueError("bot_not_found")
        return await send_text(ctx, bot, session_id, text)

    # ---------------------------------------------------------------- insights
    @mcp.tool(description="效果看板：近 N 天收发量、AI 调用、延迟、策略与模型分布。", structured_output=True)
    async def insights(days: int = 7) -> dict[str, Any]:
        from ..services.insights import build

        ctx = get_ctx()
        return await build(ctx.db, max(1, min(int(days), 30)))


    # ------------------------------------------------------------------ driver
    @mcp.tool(description="内置驱动状态（是否安装、版本、大小、端口、是否随包内置）。", structured_output=True)
    async def driver_status() -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.driver is None:
            raise ValueError("driver_not_available")
        return ctx.driver.status()

    @mcp.tool(description="一键安装内置驱动（从安装包载荷复制到用户目录）。", structured_output=True)
    async def driver_install(source: str = "") -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.driver is None:
            raise ValueError("driver_not_available")
        return await ctx.driver.install(source)

    @mcp.tool(description="启动内置驱动（协议端）。", structured_output=True)
    async def driver_start() -> dict[str, Any]:
        import asyncio as _asyncio

        ctx = get_ctx()
        if ctx.gateway is None:
            raise ValueError("gateway_not_embedded")
        _asyncio.create_task(ctx.gateway.start(), name="ccp-mcp-gateway-start")
        return {"ok": True, "starting": True}

    @mcp.tool(description="停止内置驱动。", structured_output=True)
    async def driver_stop() -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.gateway is None:
            raise ValueError("gateway_not_embedded")
        await ctx.gateway.stop()
        return {"ok": True, "stopped": True}

    @mcp.tool(description="卸载内置驱动副本（不影响安装包）。", structured_output=True)
    async def driver_uninstall(confirm: bool = False) -> dict[str, Any]:
        ctx = get_ctx()
        if ctx.driver is None:
            raise ValueError("driver_not_available")
        if not confirm:
            raise ValueError("confirm_required")
        return await ctx.driver.uninstall()

    # ------------------------------------------------------------ chat settings
    @mcp.tool(description="读取某个会话的 AI 开关与专属提示词。", structured_output=True)
    async def chat_settings_get(session_id: str) -> dict[str, Any]:
        ctx = get_ctx()
        row = await ctx.db.query_one(
            "SELECT ai_enabled, prompt FROM chat_settings WHERE session_id = ?", [session_id]
        )
        return {
            "session_id": session_id,
            "ai_enabled": bool(int((row or {}).get("ai_enabled") or 0)),
            "prompt": str((row or {}).get("prompt") or ""),
        }

    @mcp.tool(description="修改某个会话的 AI 开关与专属提示词。", structured_output=True)
    async def chat_settings_set(session_id: str, ai_enabled: bool = True, prompt: str = "") -> dict[str, Any]:
        ctx = get_ctx()
        await ctx.db.execute(
            "INSERT INTO chat_settings (session_id, ai_enabled, prompt) VALUES (?, ?, ?)"
            " ON CONFLICT(session_id) DO UPDATE SET ai_enabled = excluded.ai_enabled, prompt = excluded.prompt",
            [session_id, 1 if ai_enabled else 0, prompt],
        )
        return {"ok": True, "session_id": session_id, "ai_enabled": ai_enabled}


    # ------------------------------------------------------------ handoff meta
    TIER_MAP = {
        "read": [
            "fleet_list_bots", "fleet_get_bot", "fleet_health", "fleet_overview",
            "fleet_bot_chats", "observe_query_events", "observe_trace", "observe_metrics",
            "observe_overview", "insights", "accounts_list", "qq_groups", "chat_messages",
            "antirevoke_list", "antirevoke_stats", "duty_status", "control_list_commands",
            "control_get_command", "bot_persona_history", "driver_status", "gateway_status",
            "providers_list", "ai_config_get", "ai_last_call", "strategies_list", "roles_list",
            "ai_status", "official_status", "chat_settings_get",
            "server_info", "health", "mcp_manifest",
            "onebot_login_info", "onebot_status", "onebot_group_list",
            "onebot_group_member_list", "onebot_friend_list", "onebot_group_info",
            "onebot_can_send",
        ],
        "operate": [
            "chat_send", "qq_send", "announce_send", "announce_schedule",
            "bot_set_work", "bot_set_strategies", "strategy_update", "bot_set_role",
            "bot_set_duty_hours", "bot_set_model", "bot_switch_account", "fleet_sync",
            "duty_set", "chat_settings_set", "ai_config_set", "config_set",
            "driver_start", "driver_stop", "gateway_restart", "ai_test", "ai_chat",
            "bot_set_persona", "fleet_create_bot", "fleet_update_bot", "control_dispatch",
            "control_send_command", "control_set_work",
            "onebot_call", "onebot_send_group", "onebot_send_private",
            "onebot_delete_msg", "onebot_get_msg", "onebot_set_group_ban",
        ],
        "admin": [
            "driver_install", "driver_uninstall", "fleet_delete_bot", "official_config",
        ],
        "internal": [
            "ai_simulate", "dev_tool",
        ],
    }

    @mcp.tool(description="服务信息：版本、模式、工具数、权限分层。", structured_output=True)
    async def server_info() -> dict[str, Any]:
        from .. import __version__

        ctx = get_ctx()
        return {
            "name": "chatbot-mcp",
            "version": __version__,
            "provider": ctx.settings.provider,
            "mock": ctx.settings.mock,
            "tool_count": len(getattr(getattr(mcp, "_tool_manager", None), "_tools", {}) or {})
            or sum(len(v) for v in TIER_MAP.values()),
            "tiers": {k: len(v) for k, v in TIER_MAP.items()},
        }

    @mcp.tool(description="健康检查：数据库、驱动、OneBot、模型密钥。", structured_output=True)
    async def health() -> dict[str, Any]:
        ctx = get_ctx()
        db_ok = False
        try:
            await ctx.db.query_one("SELECT 1 AS ok")
            db_ok = True
        except Exception:
            pass
        gw = ctx.gateway.status() if ctx.gateway is not None else None
        keys = getattr(ctx.settings, "provider_keys", {}) or {}
        return {
            "ok": bool(db_ok and (gw is None or gw.get("ready"))),
            "db": db_ok,
            "gateway": gw,
            "llm": {
                "provider": ctx.settings.llm_provider,
                "model": ctx.settings.llm_model,
                "has_key": bool(keys.get(ctx.settings.llm_provider or "") or ctx.settings.llm_key),
            },
        }

    @mcp.tool(description="工具清单与权限分层（交接/白名单用）。", structured_output=True)
    async def mcp_manifest() -> dict[str, Any]:
        return {
            "tiers": TIER_MAP,
            "notes": {
                "read": "只读观测，可全量开放",
                "operate": "运营写操作，建议白名单开放",
                "admin": "高危（装/卸/删/密钥），需审批或禁用",
                "internal": "调试口，生产建议禁用",
            },
        }


    # ----------------------------------------------------------- OneBot passthrough
    async def _ob_call(action: str, params: dict | None = None) -> dict[str, Any]:
        import httpx as _httpx

        ctx = get_ctx()
        base = (ctx.settings.onebot_url or "").rstrip("/")
        if not base:
            raise ValueError("onebot_not_configured")
        headers = {"content-type": "application/json"}
        if ctx.settings.onebot_token:
            headers["authorization"] = "Bearer " + ctx.settings.onebot_token
        async with _httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(base + "/" + action, headers=headers, json=params or {})
        try:
            return resp.json()
        except Exception:
            return {"status": "failed", "http": resp.status_code, "body": resp.text[:500]}

    @mcp.tool(description="OneBot 全量透传：调任意 v11 action（send_group_msg/get_group_list/delete_msg/...）。", structured_output=True)
    async def onebot_call(action: str, params: dict | None = None) -> dict[str, Any]:
        return await _ob_call(action, params)

    @mcp.tool(description="OneBot：发群消息（text 或 segments 数组）。", structured_output=True)
    async def onebot_send_group(group_id: int, text: str = "", segments: list | None = None) -> dict[str, Any]:
        message = segments if segments is not None else [{"type": "text", "data": {"text": text}}]
        return await _ob_call("send_group_msg", {"group_id": int(group_id), "message": message})

    @mcp.tool(description="OneBot：发私聊消息。", structured_output=True)
    async def onebot_send_private(user_id: int, text: str = "", segments: list | None = None) -> dict[str, Any]:
        message = segments if segments is not None else [{"type": "text", "data": {"text": text}}]
        return await _ob_call("send_private_msg", {"user_id": int(user_id), "message": message})

    @mcp.tool(description="OneBot：撤回消息。", structured_output=True)
    async def onebot_delete_msg(message_id: int) -> dict[str, Any]:
        return await _ob_call("delete_msg", {"message_id": int(message_id)})

    @mcp.tool(description="OneBot：取消息详情。", structured_output=True)
    async def onebot_get_msg(message_id: int) -> dict[str, Any]:
        return await _ob_call("get_msg", {"message_id": int(message_id)})

    @mcp.tool(description="OneBot：登录账号信息。", structured_output=True)
    async def onebot_login_info() -> dict[str, Any]:
        return await _ob_call("get_login_info", {})

    @mcp.tool(description="OneBot：在线状态。", structured_output=True)
    async def onebot_status() -> dict[str, Any]:
        return await _ob_call("get_status", {})

    @mcp.tool(description="OneBot：群列表。", structured_output=True)
    async def onebot_group_list() -> dict[str, Any]:
        return await _ob_call("get_group_list", {})

    @mcp.tool(description="OneBot：群成员列表。", structured_output=True)
    async def onebot_group_member_list(group_id: int) -> dict[str, Any]:
        return await _ob_call("get_group_member_list", {"group_id": int(group_id)})

    @mcp.tool(description="OneBot：好友列表。", structured_output=True)
    async def onebot_friend_list() -> dict[str, Any]:
        return await _ob_call("get_friend_list", {})

    @mcp.tool(description="OneBot：群禁言（duration=0 解除）。", structured_output=True)
    async def onebot_set_group_ban(group_id: int, user_id: int, duration: int = 600) -> dict[str, Any]:
        return await _ob_call(
            "set_group_ban",
            {"group_id": int(group_id), "user_id": int(user_id), "duration": int(duration)},
        )

    @mcp.tool(description="OneBot：能否发图/发语音等能力位。", structured_output=True)
    async def onebot_can_send() -> dict[str, Any]:
        return {
            "image": await _ob_call("can_send_image", {}),
            "record": await _ob_call("can_send_record", {}),
        }

    @mcp.tool(description="OneBot：群信息（群名、人数）。", structured_output=True)
    async def onebot_group_info(group_id: int) -> dict[str, Any]:
        return await _ob_call("get_group_info", {"group_id": int(group_id)})

    return mcp