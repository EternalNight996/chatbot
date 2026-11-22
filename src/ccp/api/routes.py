from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from .. import __version__
from ..ids import now_ms
from ..models import BotListOut, BotOut, EventListOut, HealthListOut, OverviewOut
from ..services.memory import RevisionConflict
from .context import AppContext
from .schemas import (
    CommandIn,
    DevToolIn,
    CreateBotIn,
    PatchBotIn,
    PersonaIn,
    QrIn,
    TokenIn,
    WorkIn,
)

router = APIRouter()


async def _activate_driver_account(ctx, uin: str) -> bool:
    """把驱动切到指定账号：写 per-uin 配置并重启，只让该账号开 OneBot 端口。"""
    import asyncio as _asyncio

    ctx.settings.save_driver_overrides({"uin": uin})
    sup = ctx.gateway
    if sup is None:
        return False
    try:
        await sup.stop()
    except Exception:
        pass
    _asyncio.create_task(sup.start(), name="ccp-gateway-account")
    for _ in range(25):
        await _asyncio.sleep(1.0)
        try:
            if await sup.probe():
                return True
        except Exception:
            continue
    return False


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def _require_loopback(request: Request) -> None:
    """管理 API 只允许本机回环访问；公网/局域网来源一律 403。"""
    host = (request.client.host if request.client else "") or ""
    if host not in {"127.0.0.1", "::1", "localhost"}:
        raise HTTPException(status_code=403, detail="loopback_only")


def _raise(exc: Exception) -> None:
    text = str(exc)
    if isinstance(exc, RevisionConflict):
        raise HTTPException(status_code=409, detail={"error": "revision_conflict", "current_revision": exc.current})
    if isinstance(exc, KeyError):
        raise HTTPException(status_code=404, detail="not_found")
    if text.startswith("unsupported_platform") or text in {
        "name_required", "session_expired", "invalid_token", "persona_text_required"
    }:
        raise HTTPException(status_code=400, detail=text)
    if text == "session_not_found":
        raise HTTPException(status_code=404, detail=text)
    if text.startswith("login_not_ready"):
        raise HTTPException(status_code=409, detail=text)
    raise HTTPException(status_code=400, detail=text)


# ------------------------------------------------------------------ system
def _web_version(web_dir) -> str:
    try:
        st = (web_dir / "app.js").stat()
        return f"{int(st.st_mtime)}-{st.st_size}"
    except OSError:
        return ""


@router.get("/system/info")
async def system_info(request: Request) -> dict:
    ctx = get_ctx(request)
    return {
        "name": "chatbot-cp",
        "version": __version__,
        "started_at": ctx.started_at,
        "server_time": now_ms(),
        "mock": ctx.settings.mock,
        "db_path": str(ctx.settings.db_path),
        "mcp_endpoint": "/mcp",
        "web_version": _web_version(ctx.settings.web_dir),
    }


@router.get("/logs")
async def system_logs(limit: int = 200, level: str = "", since: int = 0) -> dict:
    from ..logbuffer import LOG_BUFFER

    return {"items": LOG_BUFFER.query(max(1, min(limit, 1000)), level, since)}


@router.get("/insights")
async def insights(request: Request, days: int = 7) -> dict:
    from ..services.insights import build

    ctx = get_ctx(request)
    return await build(ctx.db, max(1, min(days, 30)))


@router.get("/platforms")
async def platforms(request: Request) -> dict:
    return {"items": get_ctx(request).onboarding.platforms()}


# --------------------------------------------------------------- onboarding
@router.post("/onboarding/qr")
async def onboarding_qr(request: Request, body: QrIn) -> dict:
    try:
        return get_ctx(request).onboarding.start_qr(body.platform)
    except Exception as exc:
        _raise(exc)
        raise


@router.get("/onboarding/qr/{sid}")
async def onboarding_qr_status(request: Request, sid: str) -> dict:
    try:
        return get_ctx(request).onboarding.status(sid)
    except Exception as exc:
        _raise(exc)
        raise


@router.post("/onboarding/qr/{sid}/scan")
async def onboarding_qr_scan(request: Request, sid: str) -> dict:
    try:
        return get_ctx(request).onboarding.scan(sid)
    except Exception as exc:
        _raise(exc)
        raise


@router.post("/onboarding/token")
async def onboarding_token(request: Request, body: TokenIn) -> dict:
    try:
        return get_ctx(request).onboarding.connect_token(body.platform, body.token)
    except Exception as exc:
        _raise(exc)
        raise


# -------------------------------------------------------------------- bots
@router.get("/fleet/bots", response_model=BotListOut)
async def list_bots(request: Request) -> dict:
    items = await get_ctx(request).bots.list()
    return {"items": items, "total": len(items)}


@router.post("/fleet/sync")
async def fleet_sync(request: Request, body: dict | None = None) -> dict:
    from ..services.onebot_sync import sync_account

    ctx = get_ctx(request)
    if not ctx.settings.onebot_url:
        raise HTTPException(status_code=400, detail="onebot_not_configured")
    target_bot = None
    if body and body.get("bot_id"):
        target_bot = await ctx.bots.get(str(body["bot_id"]))
    if target_bot is not None:
        cfg = target_bot.get("config") or {}
        uin = str(cfg.get("uin") or cfg.get("self_id") or "")
        if uin:
            await _activate_driver_account(ctx, uin)
    bot = await sync_account(
        db=ctx.db,
        bots=ctx.bots,
        base_url=ctx.settings.onebot_url,
        token=ctx.settings.onebot_token,
    )
    if bot is None:
        raise HTTPException(status_code=503, detail="onebot_not_ready")
    if target_bot is not None and bot.get("id") != target_bot.get("id"):
        # OneBot 当前账号与目标不一致：不覆盖目标机器人的群列表
        merged = dict(target_bot)
        merged["groups_synced"] = False
        merged["synced_account"] = (bot.get("config") or {}).get("self_id")
        return merged
    bot["groups_synced"] = True
    return bot


@router.get("/fleet/bots/{bot_id}/chats")
async def fleet_bot_chats(request: Request, bot_id: str) -> dict:
    import json as _json

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    rows = await ctx.db.query(
        "SELECT session_id, COUNT(*) AS n, MAX(ts) AS last_ts"
        " FROM events WHERE bot_id = ? AND session_id IS NOT NULL"
        " GROUP BY session_id ORDER BY last_ts DESC LIMIT 100",
        [bot_id],
    )
    cfg_row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
    try:
        cfg = _json.loads((cfg_row or {}).get("config") or "{}")
    except Exception:
        cfg = {}
    names = cfg.get("group_names") or {}
    items = []
    seen = set()
    allowed_groups = {str(g) for g in (cfg.get("groups") or [])}
    for row in rows:
        sid = row["session_id"] or ""
        if sid.startswith("qq:group:") and allowed_groups:
            if sid.rsplit(":", 1)[-1] not in allowed_groups:
                continue  # 过滤掉旧配置（演示群 111/222）留下的会话
        seen.add(sid)
        items.append(
            {
                "session_id": sid,
                "kind": sid.split(":")[1] if sid.count(":") >= 2 else "chat",
                "name": names.get(sid.split(":")[-1], sid.split(":")[-1]),
                "count": int(row["n"] or 0),
                "last_ts": int(row["last_ts"] or 0),
            }
        )
    for gid in cfg.get("groups") or []:
        sid = f"qq:group:{gid}"
        if sid in seen:
            continue
        items.append(
            {
                "session_id": sid,
                "kind": "group",
                "name": names.get(str(gid), str(gid)),
                "count": 0,
                "last_ts": 0,
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/fleet/bots/{bot_id}", response_model=BotOut)
async def get_bot(request: Request, bot_id: str) -> dict:
    bot = await get_ctx(request).bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    return bot


@router.post("/bots", response_model=BotOut)
async def create_bot(request: Request, body: CreateBotIn) -> dict:
    ctx = get_ctx(request)
    try:
        bot = await ctx.bots.create(
            platform=body.platform,
            name=body.name,
            title=body.title,
            persona=body.persona,
            tags=body.tags,
            antirevoke_enabled=body.antirevoke_enabled,
            work_state=body.work_state,
            transport=body.transport,
            endpoint=body.endpoint,
            config=body.config,
            mode=body.mode,
        )
    except Exception as exc:
        _raise(exc)
        raise
    driver_auto = True
    uin = ""
    if isinstance(body.config, dict):
        driver_auto = body.config.get("driver_auto", True) is not False
        uin = str(body.config.get("uin") or body.config.get("self_id") or "")
    if (
        body.mode == "dream"
        and driver_auto
        and ctx.gateway is not None
        and not getattr(ctx.gateway, "started", False)
    ):
        import asyncio as _asyncio

        _asyncio.create_task(ctx.gateway.start(), name="ccp-gateway-start")
    if uin:
        import asyncio as _asyncio2

        from ..services.qq_accounts import QqAccounts

        async def _activate_later() -> None:
            import asyncio as _a

            await _a.sleep(2)
            try:
                await QqAccounts(ctx.settings).inject(uin)
                await _activate_driver_account(ctx, uin)
            except Exception:
                pass

        _asyncio2.create_task(_activate_later(), name="ccp-qq-activate")
    return bot


@router.delete("/bots/{bot_id}")
async def delete_bot(request: Request, bot_id: str) -> dict:
    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    await ctx.bots.delete(bot_id)
    # 删除员工不停共享驱动：驱动只由显式 /gateway/stop 或驱动管理操作停止。
    return {"ok": True, "deleted": bot_id, "gateway_stopped": False}


@router.patch("/bots/{bot_id}", response_model=BotOut)
async def patch_bot(request: Request, bot_id: str, body: PatchBotIn) -> dict:
    ctx = get_ctx(request)
    try:
        updated = await ctx.bots.update(bot_id, body.model_dump(exclude_unset=True))
    except Exception as exc:
        _raise(exc)
        raise
    if updated.get("mode") == "dream" and ctx.gateway is not None and not getattr(ctx.gateway, "started", False):
        import asyncio as _asyncio

        _asyncio.create_task(ctx.gateway.start(), name="ccp-gateway-start")
    return updated


@router.post("/bots/{bot_id}/work", response_model=BotOut)
async def set_work(request: Request, bot_id: str, body: WorkIn) -> dict:
    try:
        return await get_ctx(request).bots.set_work(bot_id, body.enabled)
    except Exception as exc:
        _raise(exc)
        raise


@router.get("/bots/{bot_id}/persona")
async def get_persona(request: Request, bot_id: str) -> dict:
    bot = await get_ctx(request).bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    return {"text": bot["persona"], "revision": bot["persona_revision"]}


@router.post("/bots/{bot_id}/persona")
async def set_persona(request: Request, bot_id: str, body: PersonaIn) -> dict:
    try:
        result = await get_ctx(request).bots.set_persona(
            bot_id, body.text, base_revision=body.base_revision
        )
        return {"text": body.text, "revision": result["revision"]}
    except Exception as exc:
        _raise(exc)
        raise


@router.get("/bots/{bot_id}/persona/history")
async def persona_history(request: Request, bot_id: str, limit: int = 20) -> dict:
    return {"items": await get_ctx(request).bots._memory.history(bot_id, "persona", "persona", limit)}


# ---------------------------------------------------------------- commands
@router.post("/commands")
async def create_command(request: Request, body: CommandIn) -> dict:
    try:
        return await get_ctx(request).commands.create(
            text=body.text,
            action=body.action,
            bot_ids=body.bot_ids,
            args=body.args,
            idempotency_key=body.idempotency_key,
        )
    except Exception as exc:
        _raise(exc)
        raise


@router.get("/commands")
async def list_commands(request: Request, limit: int = 30) -> dict:
    items = await get_ctx(request).commands.list(limit=max(1, min(limit, 100)))
    return {"items": items, "total": len(items)}


@router.get("/commands/{command_id}")
async def get_command(request: Request, command_id: str) -> dict:
    command = await get_ctx(request).commands.get(command_id)
    if command is None:
        raise HTTPException(status_code=404, detail="command_not_found")
    return command


# -------------------------------------------------------------- antirevoke
@router.get("/antirevoke")
async def antirevoke_list(request: Request, limit: int = 100, bot_id: str | None = None) -> dict:
    ctx = get_ctx(request)
    items = await ctx.antirevoke.list(limit=max(1, min(limit, 300)), bot_id=bot_id)
    return {"items": items, "stats": await ctx.antirevoke.stats()}


@router.get("/antirevoke/stats")
async def antirevoke_stats(request: Request) -> dict:
    return await get_ctx(request).antirevoke.stats()


# ------------------------------------------------------- dev host harness
@router.post("/dev/tool")
async def dev_tool(request: Request, body: DevToolIn) -> dict:
    """Tool dispatcher for the local MCP Apps host harness (not for production)."""
    import json as _json

    ctx = get_ctx(request)
    name = body.name
    args = body.arguments or {}
    if name == "control_employees":
        out = {"items": await ctx.bots.list()}
        out["total"] = len(out["items"])
    elif name == "control_commands":
        items = await ctx.commands.list(limit=int(args.get("limit", 30)))
        out = {"items": items, "total": len(items)}
    elif name == "control_dispatch":
        out = await ctx.commands.create(
            text=str(args.get("text") or ""), bot_ids=args.get("bot_ids"), actor="host-harness"
        )
    elif name == "control_set_work":
        out = await ctx.bots.set_work(str(args.get("bot_id")), bool(args.get("enabled")))
    elif name == "control_recall":
        items = await ctx.antirevoke.list(limit=int(args.get("limit", 100)))
        out = {"items": items, "stats": await ctx.antirevoke.stats()}
    elif name == "observe_query_events":
        items, cursor = await ctx.observe.events(limit=int(args.get("limit", 40)))
        out = {"items": items, "next_cursor": cursor}
    else:
        raise HTTPException(status_code=404, detail=f"unknown_tool: {name}")
    return {"content": [{"type": "text", "text": _json.dumps(out, ensure_ascii=False)}], "structuredContent": out}


# ---------------------------------------------------------------- onebot
async def _dispatch_onebot(adapter, payload: dict) -> dict:
    """入站事件已解耦：adapter 只做入队；队列满时用 503 让 OneBot 侧重试。"""
    result = await adapter.handle_event(payload)
    if isinstance(result, dict) and result.get("busy"):
        raise HTTPException(status_code=503, detail="onebot_ingest_busy")
    return result


@router.post("/onebot/event")
async def onebot_event(request: Request, payload: dict) -> dict:
    ctx = get_ctx(request)
    adapter = ctx.onebot
    if adapter is None:
        raise HTTPException(status_code=503, detail="onebot_not_configured")
    expected = ctx.settings.onebot_token
    if expected:
        supplied = request.headers.get("x-onebot-token") or ""
        auth = request.headers.get("authorization") or ""
        if not supplied and auth.lower().startswith("bearer "):
            supplied = auth[7:]
        if not supplied:
            supplied = str(payload.get("secret") or "")
        if supplied != expected:
            # 兼容 OneBot HTTP POST 的 HMAC 签名：X-Signature: sha1=<hmac-sha1(body)>
            signature = request.headers.get("x-signature") or ""
            if signature.lower().startswith("sha1="):
                import hashlib
                import hmac as _hmac

                raw = await request.body()
                digest = _hmac.new(expected.encode(), raw, hashlib.sha1).hexdigest()
                if _hmac.compare_digest(signature[5:].strip().lower(), digest):
                    return await _dispatch_onebot(adapter, payload)
            raise HTTPException(status_code=401, detail="invalid_onebot_token")
    return await _dispatch_onebot(adapter, payload)


@router.get("/qq/window.png", include_in_schema=False)
async def qq_window() -> Response:
    from fastapi.responses import Response as _Response

    from ..services.qqview import capture_qq_window

    shot = capture_qq_window()
    if shot is None:
        raise HTTPException(status_code=404, detail="qq_window_not_found")
    data, _size = shot
    return _Response(content=data, media_type="image/png", headers={"cache-control": "no-store"})


@router.post("/qq/focus")
async def qq_focus() -> dict:
    import asyncio as _asyncio

    from ..services.qqview import focus_qq_window

    try:
        ok = await _asyncio.wait_for(_asyncio.to_thread(focus_qq_window), timeout=25)
    except _asyncio.TimeoutError:
        return {"ok": False, "hint": "调出 QQ 超时，请手动点任务栏 QQ 图标"}
    return {
        "ok": ok,
        "hint": "已尝试调出 QQ 窗口" if ok else "QQ 窗口没响应，可能被最小化到托盘：请右键托盘图标打开，或重启 QQ",
    }


@router.get("/qr.png", include_in_schema=False)
async def qr_png(data: str) -> Response:
    from fastapi.responses import Response as _Response

    from ..services.qr import render_qr

    if not data.strip():
        raise HTTPException(status_code=400, detail="data_required")
    png = render_qr(data.strip())
    return _Response(content=png, media_type="image/png", headers={"cache-control": "no-store"})


@router.get("/official/qr", include_in_schema=False)
async def official_qr(request: Request, app_id: str = "") -> Response:
    from fastapi.responses import Response as _Response

    from ..services.qr import render_qr

    ctx = get_ctx(request)
    target = ctx.settings.official_qr_url.replace("{appid}", app_id or "")
    if not app_id:
        target = "https://q.qq.com/"
    png = render_qr(target)
    return _Response(content=png, media_type="image/png", headers={"cache-control": "no-store"})


AI_PROVIDERS = [
    {
        "id": "deepseek",
        "name": "DeepSeek 深度求索",
        "group": "国内",
        "base": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "models": ["deepseek-flash", "deepseek-v4-pro"],
        "key_url": "https://platform.deepseek.com/api_keys",
    },
    {
        "id": "kimi",
        "name": "Kimi（Moonshot）",
        "group": "国内",
        "base": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "models": ["moonshot-v1-8k", "moonshot-v1-32k", "kimi-latest"],
        "key_url": "https://platform.moonshot.cn/console/api-keys",
    },
    {
        "id": "tencent",
        "name": "腾讯 TokenHub（混元）",
        "group": "国内",
        "base": "https://api.hunyuan.cloud.tencent.com/v1",
        "model": "hunyuan-turbos-latest",
        "models": ["hunyuan-turbos-latest", "hunyuan-lite"],
        "key_url": "https://console.cloud.tencent.com/hunyuan",
    },
    {
        "id": "qwen",
        "name": "通义千问 Qwen",
        "group": "国内",
        "base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "models": ["qwen-plus", "qwen-max", "qwen-turbo"],
        "key_url": "https://bailian.console.aliyun.com/",
    },
    {
        "id": "teamorouter",
        "name": "TeamRouter（聚合）",
        "group": "聚合",
        "base": "https://api.teamorouter.cn/v1",
        "model": "deepseek-v4-flash",
        "models": ["deepseek-v4-flash"],
        "key_url": "",
    },
    {
        "id": "claude",
        "name": "Claude（OpenAI 兼容网关）",
        "group": "海外",
        "base": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-4-5",
        "models": ["claude-sonnet-4-5", "claude-opus-4-1"],
        "key_url": "https://console.anthropic.com/",
    },
    {
        "id": "openai",
        "name": "OpenAI / Codex",
        "group": "海外",
        "base": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4.1", "o4-mini"],
        "key_url": "https://platform.openai.com/api-keys",
    },
    {
        "id": "ollama",
        "name": "Ollama（本地）",
        "group": "本地",
        "base": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "models": ["qwen2.5:7b", "llama3.1:8b"],
        "key_url": "",
    },
    {
        "id": "custom",
        "name": "自定义",
        "group": "其他",
        "base": "",
        "model": "",
        "models": [],
        "key_url": "",
    },
]


def _mask_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:4] + "****" + key[-4:]


@router.get("/ai/providers")
async def ai_providers(request: Request) -> dict:
    ctx = get_ctx(request)
    keys = getattr(ctx.settings, "provider_keys", {}) or {}
    items = []
    for p in AI_PROVIDERS:
        item = dict(p)
        k = keys.get(p["id"], "")
        base_l = (p.get("base") or "").lower()
        item["builtin"] = p["id"] == "ollama" or "127.0.0.1" in base_l or "localhost" in base_l
        item["has_key"] = bool(k)
        item["key_hint"] = _mask_key(k)
        items.append(item)
    return {"items": items}


@router.get("/ai/config")
async def ai_config_get(request: Request) -> dict:
    ctx = get_ctx(request)
    s = ctx.settings
    keys = getattr(s, "provider_keys", {}) or {}
    env_key = ""
    try:
        from ..services.autoreply import _read_env_key

        env_key = _read_env_key(s.llm_key_file, s.llm_key_name)
    except Exception:
        env_key = ""
    provider_key = keys.get(s.llm_provider or "") or s.llm_key or env_key
    has_key = bool(provider_key)
    return {
        "provider": s.llm_provider,
        "base": s.llm_base,
        "model": s.llm_model,
        "has_key": has_key,
        "key_hint": _mask_key(provider_key),
        "enabled": s.ai_enabled,
        "cooldown": s.ai_cooldown,
        "require_mention": s.ai_require_mention,
        "max_tokens": s.ai_max_tokens,
        "proactive": {
            "enabled": s.ai_proactive_enabled,
            "interval": s.ai_proactive_interval,
            "sessions": s.ai_proactive_sessions,
            "prompt": s.ai_proactive_prompt,
        },
        "qr_mode": s.qr_mode,
    }


@router.put("/ai/config")
async def ai_config_put(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    allowed = {
        "ai_enabled", "llm_provider", "llm_base", "llm_model", "llm_key",
        "ai_cooldown", "ai_require_mention", "ai_max_tokens",
        "ai_proactive_enabled", "ai_proactive_interval", "ai_proactive_sessions", "ai_proactive_prompt",
        "qr_mode", "official_qr_url",
    }
    values = {k: v for k, v in (body or {}).items() if k in allowed and v is not None}
    if not values:
        raise HTTPException(status_code=400, detail="no_valid_fields")
    ctx.settings.save_ai_overrides(values)
    return await ai_config_get(request)


@router.post("/ai/proactive/test")
async def ai_proactive_test(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.ai is None:
        raise HTTPException(status_code=400, detail="ai_not_configured")
    session_id = str((body or {}).get("session_id") or ctx.settings.ai_proactive_sessions.split(",")[0] or "").strip()
    if not session_id:
        raise HTTPException(status_code=400, detail="session_required")
    bots = await ctx.bots.list()
    pool = [b for b in bots if b.get("transport") == "onebot"]
    if not pool:
        raise HTTPException(status_code=400, detail="bot_not_found")
    bot = pool[0]
    text = await ctx.ai.generate_proactive(bot)
    if not text:
        raise HTTPException(status_code=503, detail="generation_failed")
    from ..services.messaging import send_text

    try:
        ack = await send_text(ctx, bot, session_id, text)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"send_failed: {exc}") from exc
    return {"ok": True, "text": text, "session_id": session_id, "ack": ack}


@router.get("/qq/accounts")
async def qq_accounts(request: Request) -> dict:
    from ..services.qq_accounts import QqAccounts

    ctx = get_ctx(request)
    acc = QqAccounts(ctx.settings)
    items = await acc.accounts()
    return {"items": items, "total": len(items)}


@router.post("/qq/select")
async def qq_select(request: Request, body: dict) -> dict:
    from ..services.qq_accounts import QqAccounts

    ctx = get_ctx(request)
    uin = str((body or {}).get("uin") or "").strip()
    if not uin:
        raise HTTPException(status_code=400, detail="uin_required")
    ok = await QqAccounts(ctx.settings).inject(uin)
    return {"ok": ok, "uin": uin}


@router.get("/qq/login")
async def qq_login(request: Request) -> dict:
    ctx = get_ctx(request)
    if ctx.onebot is None:
        return {"logged_in": False, "reason": "onebot_not_configured"}
    try:
        info = await ctx.onebot._post("get_login_info", {})
    except Exception as exc:
        return {"logged_in": False, "error": repr(exc)}
    data = (info or {}).get("data") if isinstance(info, dict) else None
    if not data or not data.get("user_id"):
        return {"logged_in": False}
    return {
        "logged_in": True,
        "uin": str(data.get("user_id")),
        "nickname": data.get("nickname") or "",
    }


@router.get("/qq/friends")
async def qq_friends(request: Request, bot_id: str | None = None) -> dict:
    ctx = get_ctx(request)
    if ctx.onebot is None:
        raise HTTPException(status_code=400, detail="onebot_not_configured")
    bot = await ctx.bots.get(bot_id) if bot_id else None
    if bot is None:
        bots = await ctx.bots.list()
        pool = [b for b in bots if b.get("transport") == "onebot"]
        bot = pool[0] if pool else None
    if bot is None:
        raise HTTPException(status_code=400, detail="onebot_bot_not_found")
    data = await ctx.onebot.invoke("get_friend_list", bot, {})
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        items = []
    return {
        "items": [
            {
                "user_id": str(f.get("user_id") or ""),
                "nickname": f.get("nickname") or "",
                "remark": f.get("remark") or "",
            }
            for f in items
        ],
        "total": len(items),
    }


@router.post("/fleet/bots/{bot_id}/model")
async def set_bot_model(request: Request, bot_id: str, body: dict) -> dict:
    import json as _json

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    model = str((body or {}).get("model") or "").strip()
    provider = str((body or {}).get("provider") or "").strip()
    row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
    try:
        cfg = _json.loads((row or {}).get("config") or "{}")
    except Exception:
        cfg = {}
    if provider:
        cfg["llm_provider"] = provider
    if model:
        cfg["llm_model"] = model
    elif provider:
        cfg.pop("llm_model", None)
    updated = await ctx.bots.update(bot_id, {"config": cfg})
    return {"ok": True, "bot": updated, "model": model or None}


@router.post("/fleet/bots/{bot_id}/account")
async def switch_bot_account(request: Request, bot_id: str, body: dict) -> dict:
    import json as _json

    from ..services.qq_accounts import QqAccounts

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    uin = str((body or {}).get("uin") or "").strip()
    if not uin:
        raise HTTPException(status_code=400, detail="uin_required")
    acc = QqAccounts(ctx.settings)
    try:
        accounts = await acc.accounts()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"driver_unavailable: {exc}") from exc
    target = next((a for a in accounts if a["uin"] == uin), None)
    if target is None:
        raise HTTPException(status_code=404, detail="account_not_found")
    row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
    try:
        cfg = _json.loads((row or {}).get("config") or "{}")
    except Exception:
        cfg = {}
    old_uin = str(cfg.get("uin") or cfg.get("self_id") or "")
    cfg["uin"] = uin
    cfg["self_id"] = uin
    cfg["nickname"] = target.get("nickname") or ""
    updated = await ctx.bots.update(bot_id, {"config": cfg})
    # 默认不卸载旧账号：卸载可能导致该 QQ 客户端退出，切回时账号就消失了
    try:
        ok = await acc.inject(uin)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"inject_failed: {exc}") from exc
    if not ok:
        raise HTTPException(status_code=503, detail="inject_failed")
    return {"ok": True, "bot": updated, "uin": uin, "nickname": target.get("nickname") or ""}


@router.get("/chat/settings")
async def chat_settings_get(request: Request, session_id: str) -> dict:
    ctx = get_ctx(request)
    row = await ctx.db.query_one(
        "SELECT ai_enabled, prompt, updated_at FROM chat_settings WHERE session_id = ?", [session_id]
    )
    if row is None:
        return {"session_id": session_id, "ai_enabled": True, "prompt": "", "updated_at": None}
    return {
        "session_id": session_id,
        "ai_enabled": bool(row.get("ai_enabled")),
        "prompt": row.get("prompt") or "",
        "updated_at": row.get("updated_at"),
    }


@router.put("/chat/settings")
async def chat_settings_put(request: Request, body: dict) -> dict:
    from ..ids import now_ms

    ctx = get_ctx(request)
    session_id = str(body.get("session_id") or "")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id_required")
    ai_enabled = 1 if body.get("ai_enabled", True) else 0
    prompt = str(body.get("prompt") or "")
    await ctx.ingest._writer.sql(
        "INSERT INTO chat_settings (session_id, ai_enabled, prompt, updated_at) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(session_id) DO UPDATE SET ai_enabled = excluded.ai_enabled,"
        " prompt = excluded.prompt, updated_at = excluded.updated_at",
        [session_id, ai_enabled, prompt, now_ms()],
    )
    return await chat_settings_get(request, session_id)


@router.get("/official/status")
async def official_status(request: Request) -> dict:
    ctx = get_ctx(request)
    if ctx.official is None:
        return {"configured": False, "reason": "not_configured"}
    return ctx.official.status()


@router.put("/official/config")
async def official_config(request: Request, body: dict) -> dict:
    from ..adapters.official import OfficialAdapter

    ctx = get_ctx(request)
    app_id = str(body.get("app_id") or "").strip()
    secret = str(body.get("secret") or "").strip()
    if not app_id or not secret:
        raise HTTPException(status_code=400, detail="app_id_and_secret_required")
    sandbox = bool(body.get("sandbox", False))
    ctx.settings.save_official_overrides(
        {"official_appid": app_id, "official_secret": secret, "official_sandbox": sandbox}
    )
    old = ctx.official
    new = OfficialAdapter(
        ctx.ingest,
        ctx.db,
        ctx.bots,
        app_id=app_id,
        client_secret=secret,
        sandbox=sandbox,
        token_url=ctx.settings.official_token_url,
        api_base=ctx.settings.official_api_base,
    )
    if old is not None:
        try:
            await old.stop()
        except Exception:
            pass
    ctx.official = new
    ctx.commands.register_adapter("official", new)
    import asyncio

    asyncio.create_task(new.start(), name="ccp-official-reload")
    return {"ok": True, "status": new.status()}


@router.post("/official/test")
async def official_test(request: Request, body: dict) -> dict:
    app_id = str(body.get("app_id") or "").strip()
    secret = str(body.get("secret") or "").strip()
    if not app_id or not secret:
        raise HTTPException(status_code=400, detail="app_id_and_secret_required")
    import httpx as _httpx

    ctx = get_ctx(request)
    try:
        async with _httpx.AsyncClient(timeout=10.0) as client:
            token_resp = await client.post(
                ctx.settings.official_token_url,
                json={"appId": app_id, "clientSecret": secret},
            )
            if token_resp.status_code >= 300:
                return {"ok": False, "error": f"token HTTP {token_resp.status_code}"}
            token = (token_resp.json() or {}).get("access_token")
            if not token:
                return {"ok": False, "error": "no access_token", "raw": token_resp.text[:200]}
            me = await client.get(
                f"{ctx.settings.official_api_base.rstrip('/')}/users/@me",
                headers={"authorization": f"QQBot {token}"},
            )
            return {
                "ok": me.status_code < 300,
                "status": me.status_code,
                "bot": (me.json() if me.status_code < 300 else me.text[:200]),
            }
    except Exception as exc:
        return {"ok": False, "error": repr(exc)}


@router.get("/config")
async def get_config(request: Request) -> dict:
    ctx = get_ctx(request)
    s = ctx.settings
    gateway = None
    if ctx.gateway is not None:
        gateway = ctx.gateway.status()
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
            "has_key": bool(getattr(ctx.ai, "enabled", False)) if ctx.ai is not None else False,
        },
        "gateway": gateway,
    }


@router.put("/config")
async def put_config(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    allowed = {"ai_enabled", "llm_model", "llm_base", "ai_cooldown", "ai_require_mention", "ai_max_tokens"}
    values = {k: v for k, v in (body or {}).items() if k in allowed}
    if not values:
        raise HTTPException(status_code=400, detail="no_valid_fields")
    ctx.settings.save_runtime_overrides(values)
    return await get_config(request)


@router.post("/fleet/bots/{bot_id}/duty")
async def set_duty(request: Request, bot_id: str, body: dict) -> dict:
    ctx = get_ctx(request)
    duty = str(body.get("duty") or "").strip()
    patch: dict = {"duty": duty}
    if body.get("since"):
        patch["duty_since"] = int(body["since"])
    return await ctx.bots.update(bot_id, patch)


@router.get("/chat/messages")
async def chat_messages(request: Request, session_id: str, limit: int = 80) -> dict:
    ctx = get_ctx(request)
    rows = await ctx.db.query(
        "SELECT role, sender, content, ts FROM messages WHERE session_id = ?"
        " ORDER BY ts DESC LIMIT ?",
        [session_id, max(1, min(limit, 300))],
    )
    rows.reverse()
    return {"items": rows, "total": len(rows)}


@router.post("/chat/send")
async def chat_send(request: Request, body: dict) -> dict:
    import json as _json

    from ..ids import new_id, now_ms

    ctx = get_ctx(request)
    if ctx.onebot is None:
        raise HTTPException(status_code=400, detail="onebot_not_configured")
    session_id = str(body.get("session_id") or "")
    text = str(body.get("text") or "").strip()
    if not session_id or not text:
        raise HTTPException(status_code=400, detail="session_and_text_required")
    bot = None
    if body.get("bot_id"):
        bot = await ctx.bots.get(str(body["bot_id"]))
    if bot is None:
        bots = await ctx.bots.list()
        pool = [b for b in bots if b.get("transport") == "onebot"]
        bot = pool[0] if pool else None
    if bot is None:
        raise HTTPException(status_code=400, detail="onebot_bot_not_found")
    from ..services.messaging import send_text

    return await send_text(ctx, bot, session_id, text)


@router.get("/ai/status")
async def ai_status(request: Request) -> dict:
    ctx = get_ctx(request)
    if ctx.ai is None:
        return {"enabled": False, "reason": "no_onebot_adapter"}
    return ctx.ai.status()


@router.post("/ai/chat")
async def ai_chat(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.ai is None:
        raise HTTPException(status_code=400, detail="ai_not_configured")
    text = str(body.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="text_required")
    bot_id = body.get("bot_id")
    bot = await ctx.bots.get(bot_id) if bot_id else None
    if bot is None:
        bots = await ctx.bots.list()
        bot = bots[0] if bots else None
    if bot is None:
        raise HTTPException(status_code=400, detail="bot_not_found")
    import time as _t

    started = _t.monotonic()
    reply, tin, tout = await ctx.ai._chat(bot, [], text)
    meta = dict(getattr(ctx.ai, "last_call", None) or {})
    return {
        "reply": reply,
        "latency_ms": int((_t.monotonic() - started) * 1000),
        "tokens_in": tin,
        "tokens_out": tout,
        "provider": ctx.settings.llm_provider,
        "base": meta.get("base") or ctx.settings.llm_base,
        "request_model": meta.get("request_model") or ctx.settings.llm_model,
        "response_model": meta.get("response_model"),
        "response_id": meta.get("response_id"),
        "system_fingerprint": meta.get("system_fingerprint"),
    }


@router.get("/roles")
async def roles_list() -> dict:
    from ..services.roles import ROLES

    return {"items": ROLES}


@router.get("/roles/state")
async def roles_state(request: Request) -> dict:
    """当前值班角色 + 四班排班；alan/xiaoye 等历史行不出现在这里。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.shift_roles import ROLE_BY_ID, SHIFT_ROLES, role_for_time

    manager = ctx.shift_manager
    role_id = manager.current_role_id() if manager is not None else role_for_time().role_id
    role = ROLE_BY_ID.get(role_id) or role_for_time()
    last = await ctx.db.query_one(
        "SELECT last_role_id, last_switch_ts FROM role_switch_state WHERE id = 1"
    ) or {}
    return {
        "role_id": role.role_id,
        "name": role.name,
        "shift_start": role.shift_start,
        "shift_end": role.shift_end,
        "shift_label": role.shift_label,
        "last_role_id": last.get("last_role_id"),
        "last_switch_ts": last.get("last_switch_ts"),
        "roles": [
            {
                "role_id": item.role_id,
                "name": item.name,
                "shift_start": item.shift_start,
                "shift_end": item.shift_end,
                "shift_label": item.shift_label,
            }
            for item in SHIFT_ROLES
        ],
    }


@router.post("/roles/switch")
async def switch_shift_role(request: Request, body: dict) -> dict:
    """手动切班（仅本机）；notify=false 只改名/名片，供 staging 验收。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.shift_manager is None:
        raise HTTPException(status_code=400, detail="shift_manager_not_configured")
    role_id = str((body or {}).get("role_id") or "").strip()
    if not role_id:
        raise HTTPException(status_code=400, detail="role_id_required")
    notify = bool((body or {}).get("notify", True))
    try:
        return await ctx.shift_manager.switch_to(role_id, notify=notify)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="role_not_found") from exc


# ---------------------------------------------------------------- personas
@router.get("/personas")
async def personas_list(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.persona_memory is None:
        return {"enabled": False, "items": []}
    return {
        "enabled": bool(ctx.persona_memory.enabled),
        "items": await ctx.persona_memory.list_personas(),
    }


@router.put("/personas")
async def personas_put(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.persona_memory is None:
        raise HTTPException(status_code=400, detail="memory_not_configured")
    raw_items = (body or {}).get("items")
    items = raw_items if isinstance(raw_items, list) else [body or {}]
    saved: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        role_id = str(item.get("role_id") or "").strip()
        persona = str(item.get("persona") or item.get("text") or "").strip()
        name = str(item.get("name") or "").strip()
        if not role_id or not persona:
            raise HTTPException(status_code=400, detail="role_id_and_persona_required")
        try:
            saved.append(
                await ctx.persona_memory.upsert_persona(
                    role_id=role_id, name=name, persona=persona
                )
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not saved:
        raise HTTPException(status_code=400, detail="no_valid_items")
    return {"ok": True, "items": saved, "enabled": bool(ctx.persona_memory.enabled)}


# ------------------------------------------------------------------ memory
@router.get("/memory/persons")
async def memory_persons(
    request: Request,
    role_id: str = "",
    limit: int = Query(100, ge=1, le=500),
) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.persona_memory is None:
        return {"enabled": False, "items": []}
    return {
        "enabled": bool(ctx.persona_memory.enabled),
        "items": await ctx.persona_memory.list_profiles(role_id=role_id, limit=limit),
    }


@router.get("/memory/facts")
async def memory_facts(
    request: Request,
    role_id: str = "",
    person_id: str = "",
    group_id: str = "",
    limit: int = Query(200, ge=1, le=500),
) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.persona_memory is None:
        return {"enabled": False, "items": [], "group_items": []}
    result = await ctx.persona_memory.list_facts(
        role_id=role_id, person_id=person_id, group_id=group_id, limit=limit
    )
    return {
        "enabled": bool(ctx.persona_memory.enabled),
        "items": result["items"],
        "group_items": result["group_items"],
    }


@router.delete("/memory/facts/{fact_id}")
async def memory_fact_delete(
    request: Request,
    fact_id: int,
    kind: str = Query("person", pattern="^(person|group)$"),
) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.persona_memory is None:
        raise HTTPException(status_code=400, detail="memory_not_configured")
    deleted = await ctx.persona_memory.delete_fact(fact_id, kind=kind)
    if not deleted:
        raise HTTPException(status_code=404, detail="fact_not_found")
    return {"ok": True, "deleted": int(deleted), "id": fact_id, "kind": kind}


@router.post("/fleet/bots/{bot_id}/role")
async def set_bot_role(request: Request, bot_id: str, body: dict) -> dict:
    import json as _json

    from ..services.roles import find as find_role

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    role_id = str((body or {}).get("role_id") or "").strip()
    row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
    try:
        cfg = _json.loads((row or {}).get("config") or "{}")
    except Exception:
        cfg = {}
    if not role_id:
        cfg.pop("role_id", None)
        updated = await ctx.bots.update(bot_id, {"config": cfg})
        return {"ok": True, "bot": updated}
    role = find_role(role_id)
    if role is None:
        raise HTTPException(status_code=404, detail="role_not_found")
    cfg["role_id"] = role_id
    cfg["strategy_passive"] = role["passive"]
    cfg["strategy_proactive"] = role["proactive"]
    cfg["duty"] = role.get("duty") or {}
    updated = await ctx.bots.update(bot_id, {"config": cfg, "title": role["title"]})
    if (body or {}).get("apply_persona", True):
        try:
            await ctx.bots.set_persona(bot_id, role["persona"])
            updated = await ctx.bots.get(bot_id)
        except Exception:
            pass
    return {"ok": True, "bot": updated, "role": role}


@router.post("/fleet/bots/{bot_id}/duty")
async def set_bot_duty(request: Request, bot_id: str, body: dict) -> dict:
    import json as _json

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
    try:
        cfg = _json.loads((row or {}).get("config") or "{}")
    except Exception:
        cfg = {}
    cfg["duty"] = {
        "start": int((body or {}).get("start", 9)),
        "end": int((body or {}).get("end", 23)),
        "weekdays": (body or {}).get("weekdays") or [1, 2, 3, 4, 5, 6, 7],
    }
    updated = await ctx.bots.update(bot_id, {"config": cfg})
    return {"ok": True, "bot": updated}


@router.post("/fleet/bots/{bot_id}/announce_schedule")
async def set_announce_schedule(request: Request, bot_id: str, body: dict) -> dict:
    import json as _json

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
    try:
        cfg = _json.loads((row or {}).get("config") or "{}")
    except Exception:
        cfg = {}
    plan = {
        "enabled": bool((body or {}).get("enabled")),
        "time": str((body or {}).get("time") or "09:00"),
        "sessions": [str(s).strip() for s in ((body or {}).get("sessions") or []) if str(s).strip()],
        "text": str((body or {}).get("text") or ""),
        "weekdays": (body or {}).get("weekdays") or [1, 2, 3, 4, 5, 6, 7],
    }
    cfg["announce"] = plan
    updated = await ctx.bots.update(bot_id, {"config": cfg})
    return {"ok": True, "bot": updated, "announce": plan}


@router.post("/fleet/bots/{bot_id}/announce")
async def bot_announce(request: Request, bot_id: str, body: dict) -> dict:
    from ..services.messaging import send_text

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    session_id = str((body or {}).get("session_id") or "").strip()
    text = str((body or {}).get("text") or "").strip()
    if not session_id or not text:
        raise HTTPException(status_code=400, detail="session_and_text_required")
    try:
        ack = await send_text(ctx, bot, session_id, text)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"send_failed: {exc}") from exc
    return {"ok": True, "session_id": session_id, "ack": ack}


@router.get("/strategies")
async def strategies_list(request: Request) -> dict:
    ctx = get_ctx(request)
    items = ctx.ai._strategies.list() if ctx.ai is not None else []
    return {"items": items}


@router.put("/strategies/{sid}")
async def strategy_update(request: Request, sid: str, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.ai is None:
        raise HTTPException(status_code=400, detail="ai_not_configured")
    item = ctx.ai._strategies.update(sid, body or {})
    if item is None:
        raise HTTPException(status_code=404, detail="strategy_not_found")
    return item


@router.post("/fleet/bots/{bot_id}/strategies")
async def set_bot_strategies(request: Request, bot_id: str, body: dict) -> dict:
    import json as _json

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
    try:
        cfg = _json.loads((row or {}).get("config") or "{}")
    except Exception:
        cfg = {}
    passive = str((body or {}).get("passive") or "").strip()
    proactive = str((body or {}).get("proactive") or "").strip()
    if passive:
        cfg["strategy_passive"] = passive
    if proactive:
        cfg["strategy_proactive"] = proactive
    if (body or {}).get("proactive") == "":
        cfg.pop("strategy_proactive", None)
    updated = await ctx.bots.update(bot_id, {"config": cfg})
    return {"ok": True, "bot": updated}


@router.get("/ai/last_call")
async def ai_last_call(request: Request) -> dict:
    ctx = get_ctx(request)
    meta = dict(getattr(ctx.ai, "last_call", None) or {}) if ctx.ai is not None else {}
    return {"provider": ctx.settings.llm_provider, "enabled": ctx.settings.ai_enabled, "last": meta}


@router.post("/ai/test")
async def ai_test(request: Request, body: dict) -> dict:
    """用当前草稿（可覆盖 provider/base/model/key）真实请求一次，不落库。"""
    import time as _t

    from ..services.autoreply import AutoReply

    ctx = get_ctx(request)
    s = ctx.settings
    provider = str((body or {}).get("provider") or s.llm_provider or "")
    base = str((body or {}).get("base") or s.llm_base or "")
    model = str((body or {}).get("model") or s.llm_model or "")
    key = str((body or {}).get("key") or "").strip()
    if not key:
        keys = getattr(s, "provider_keys", {}) or {}
        key = keys.get(provider, "") or s.llm_key
    if not base or not model:
        raise HTTPException(status_code=400, detail="base_and_model_required")
    if not key:
        raise HTTPException(status_code=400, detail="key_required")
    import httpx as _httpx

    started = _t.monotonic()
    try:
        async with _httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                base.rstrip("/") + "/chat/completions",
                headers={"authorization": f"Bearer {key}"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "reply with: OK"}],
                    "max_tokens": 16,
                    "temperature": 0,
                },
            )
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"upstream_{resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        reply = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")
        usage = data.get("usage") or {}
        return {
            "ok": True,
            "reply": reply,
            "latency_ms": int((_t.monotonic() - started) * 1000),
            "tokens_in": usage.get("prompt_tokens"),
            "tokens_out": usage.get("completion_tokens"),
            "provider": provider,
            "model": model,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"request_failed: {exc}") from exc


@router.post("/ai/simulate")
async def ai_simulate(request: Request, body: dict) -> dict:
    """本地自测：伪造一条入站消息，走完整 Ingest → AI 回复链路。"""
    ctx = get_ctx(request)
    session_id = str(body.get("session_id") or "qq:private:2472674814")
    text = str(body.get("text") or "自测：在吗")
    at_me = bool(body.get("at_me", False))
    pmid = body.get("platform_msg_id")
    bot_id = body.get("bot_id")
    if not bot_id:
        bots = await ctx.bots.list()
        real = [b for b in bots if b.get("transport") != "mock"]
        if not real:
            raise HTTPException(status_code=400, detail="bot_not_found")
        bot_id = real[0]["id"]
    chat_type = "group" if ":group:" in session_id else "private"
    from ..ids import new_id, now_ms

    try:
        await ctx.ingest.emit(
            [
            {
                "ts": now_ms(),
                "bot_id": bot_id,
                "platform": "qq",
                "kind": "message.received",
                "session_id": session_id,
                "trace_id": new_id("tr"),
                "level": "info",
                "payload": {
                    "text": text,
                    "platform_msg_id": str(pmid) if pmid else new_id("sim"),
                    "at_me": at_me,
                    "mentions": [],
                    "user": {"id": "2472674814", "name": "自测"},
                    "chat": {"type": chat_type},
                },
                }
            ]
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"simulate_failed: {exc}") from exc
    return {"ok": True, "session_id": session_id, "bot_id": bot_id}


@router.get("/gateway/status")
async def gateway_status(request: Request) -> dict:
    ctx = get_ctx(request)
    sup = ctx.gateway
    base = {
        "provider": ctx.settings.provider,
        "onebot_url": ctx.settings.onebot_url or None,
    }
    if sup is None:
        base["mode"] = "external"
        return base
    base["mode"] = "embedded"
    base.update(sup.status())
    base["log_tail"] = sup.log_tail(20)
    return base


@router.get("/desktop/update")
async def desktop_update() -> dict:
    import os as _os

    current = _os.environ.get("CCP_DESKTOP_VERSION", "0.3.0")
    latest = _os.environ.get("CCP_DESKTOP_LATEST", current)
    url = _os.environ.get("CCP_DESKTOP_URL", "")
    def _tuple(v: str) -> tuple:
        parts = []
        for p in v.split("."):
            digits = "".join(ch for ch in p if ch.isdigit())
            parts.append(int(digits or 0))
        return tuple(parts + [0] * (4 - len(parts)))
    return {
        "current": current,
        "latest": latest,
        "newer": _tuple(latest) > _tuple(current),
        "url": url,
    }


@router.get("/driver/status")
async def driver_status(request: Request) -> dict:
    ctx = get_ctx(request)
    if ctx.driver is None:
        raise HTTPException(status_code=400, detail="driver_not_embedded")
    return ctx.driver.status()


@router.post("/driver/install")
async def driver_install(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.driver is None:
        raise HTTPException(status_code=400, detail="driver_not_embedded")
    source = str((body or {}).get("source") or "").strip()
    try:
        return await __import__("asyncio").to_thread(ctx.driver.install, source)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/driver/uninstall")
async def driver_uninstall(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.driver is None:
        raise HTTPException(status_code=400, detail="driver_not_embedded")
    if not (body or {}).get("confirm"):
        raise HTTPException(status_code=400, detail="confirm_required")
    if ctx.gateway is not None:
        try:
            await ctx.gateway.stop()
        except Exception:
            pass
    import asyncio as _asyncio

    return await _asyncio.to_thread(ctx.driver.uninstall)


@router.get("/driver/config")
async def driver_config_get(request: Request) -> dict:
    ctx = get_ctx(request)
    s = ctx.settings
    return {
        "auto_start": bool(s.driver_auto_start),
        "install_path": s.gateway_cwd or "",
        "http_port": s.gateway_http_port,
        "ws_port": s.gateway_ws_port,
        "admin_url": s.gateway_admin_url,
    }


@router.put("/driver/config")
async def driver_config_put(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    values = {}
    if "auto_start" in (body or {}):
        values["auto_start"] = bool(body["auto_start"])
    if "install_path" in (body or {}):
        values["install_path"] = str(body["install_path"] or "")
    if not values:
        raise HTTPException(status_code=400, detail="no_valid_fields")
    ctx.settings.save_driver_overrides(values)
    return await driver_config_get(request)


@router.post("/gateway/stop")
async def gateway_stop(request: Request) -> dict:
    ctx = get_ctx(request)
    if ctx.gateway is None:
        raise HTTPException(status_code=400, detail="gateway_not_embedded")
    await ctx.gateway.stop()
    return {"ok": True, "stopped": True}


@router.post("/gateway/start")
async def gateway_start(request: Request) -> dict:
    ctx = get_ctx(request)
    if ctx.gateway is None:
        raise HTTPException(status_code=400, detail="gateway_not_embedded")
    if getattr(ctx.gateway, "started", False) and ctx.gateway.running:
        return {"ok": True, "started": False, "already_running": True, "status": ctx.gateway.status()}
    ready = await ctx.gateway.start(wait=True)
    return {"ok": True, "started": True, "ready": bool(ready), "status": ctx.gateway.status()}
