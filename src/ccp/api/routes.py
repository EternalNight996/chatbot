from __future__ import annotations
from pathlib import Path
import os

import asyncio
import hashlib
import json
import secrets
import time
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from .. import __version__
from ..adapters.official_registry import OfficialBindingConflict
from ..voice_catalog import load_tones, tone_version
from ..ids import now_ms
from ..models import BotListOut, BotOut, EventListOut, HealthListOut, OverviewOut
from ..services.memory import RevisionConflict
from ..services.personas_v112 import FINAL_PERSONAS
from ..services.v160 import (
    ConfigConflict,
    PersonaConflict,
    V160Error,
)
from ..services.shift_v2 import (
    DEFAULT_SHIFTS,
    ShiftError,
    coverage_for_account,
    find_account_shift_conflict,
    is_active_at,
    next_change_at,
    normalize_shift,
    shift_from_row,
)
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


def _actor(request: Request, *, required: bool = True) -> str:
    """会话 actor：管理端口用 X-CCP-Actor；请求体里的 approved_by 一律不认。"""
    actor = (request.headers.get("x-ccp-actor") or request.headers.get("x-actor") or "").strip()
    if not actor:
        if required:
            raise HTTPException(status_code=401, detail={"code": "actor_required"})
        return "loopback-admin"
    return actor


def _v160_response(exc: Exception):
    if isinstance(exc, ConfigConflict):
        return JSONResponse(
            status_code=409,
            content={"code": "config_revision_conflict", "current_revision": exc.current, "diff": exc.diff},
        )
    if isinstance(exc, PersonaConflict):
        return JSONResponse(
            status_code=409,
            content={"code": "persona_revision_conflict", "current_revision": exc.current},
        )
    if isinstance(exc, V160Error):
        return JSONResponse(status_code=exc.status, content=exc.detail)
    return None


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


@router.get("/observe/events")
async def observe_events(
    request: Request,
    bot_id: str = "",
    kind: str = "",
    level: str = "",
    since_id: int | None = None,
    session_id: str = "",
    limit: int = Query(200, ge=1, le=1000),
) -> dict:
    """实时动态/测试使用的只读事件流；kind 支持逗号分隔前缀。"""
    ctx = get_ctx(request)
    kinds = [item.strip() for item in str(kind or "").split(",") if item.strip()]
    items, cursor = await ctx.observe.events(
        bot_id=bot_id or None,
        kinds=kinds or None,
        level=level or None,
        since_id=since_id,
        session_id=session_id or None,
        limit=max(1, min(int(limit), 1000)),
    )
    return {"items": items, "cursor": cursor}


@router.get("/observe/metrics")
async def observe_metrics(
    request: Request,
    window_min: int = Query(15, ge=1, le=1440),
    bucket_min: int = Query(1, ge=1, le=1440),
) -> dict:
    ctx = get_ctx(request)
    return await ctx.observe.metrics(window_min=window_min, bucket_min=bucket_min)


@router.get("/observe/trace/{trace_id}")
async def observe_trace(request: Request, trace_id: str) -> dict:
    ctx = get_ctx(request)
    return {"items": await ctx.observe.trace(trace_id)}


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
    for item in items:
        item["bound"] = _bot_is_bound(item)
        cfg = item.get("config") or {}
        item["account"] = str(cfg.get("account") or cfg.get("wxid") or item.get("account") or "")
    return {"items": items, "total": len(items)}


_BULK_TOKENS: dict[str, dict] = {}
_BULK_ACTIONS = {"start", "stop", "shift", "announce"}


def _bot_self_id(bot: dict) -> str:
    cfg = bot.get("config") or {}
    return str(cfg.get("self_id") or cfg.get("uin") or "")


def _bot_is_bound(bot: dict) -> bool:
    transport = str(bot.get("transport") or "")
    cfg = bot.get("config") or {}
    if transport == "onebot":
        return bool(_bot_self_id(bot))
    if transport == "wechat":
        return bool(str(cfg.get("account") or cfg.get("wxid") or "").strip())
    if transport == "channel":
        return bool(cfg.get("channel") and cfg.get("channel_configured", True))
    return bool(bot.get("bound"))


def _shift_from_body(body, *, fallback: dict | None = None) -> dict:
    """把 POST/PUT 的 shift 字段规范化；非法时抛 ShiftError。"""
    role_id = ""
    cfg = getattr(body, "config", None)
    if isinstance(cfg, dict):
        role_id = str(cfg.get("role_id") or "")
    base = fallback or {}
    shift_id = getattr(body, "shift_id", None)
    start = getattr(body, "shift_start", None)
    end = getattr(body, "shift_end", None)
    label = getattr(body, "shift_label", None)
    if (
        shift_id is not None
        and start is None
        and end is None
        and str(shift_id) in DEFAULT_SHIFTS
    ):
        # 只换到日班/夜班：用该班次默认窗口，不继承旧自定义时间。
        start = ""
        end = ""
    return normalize_shift(
        shift_id=base.get("shift_id", "") if shift_id is None else shift_id,
        shift_start=base.get("shift_start", "") if start is None else start,
        shift_end=base.get("shift_end", "") if end is None else end,
        shift_label=base.get("shift_label", "") if label is None else label,
        role_id=role_id,
    )


async def _emit_shift_reject(ctx, bot_id: str, conflict: dict, shift: dict) -> None:
    """冲突也要留审计；不能因为写事件失败改变 409 结果。"""
    payload = dict(conflict)
    payload.update(
        {
            "bot_id": bot_id or None,
            "shift_start": shift.get("shift_start"),
            "shift_end": shift.get("shift_end"),
        }
    )
    try:
        await ctx.ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": bot_id or None,
                    "platform": "qq",
                    "kind": "bot.shift.reject",
                    "session_id": None,
                    "trace_id": "",
                    "level": "warn",
                    "payload": payload,
                }
            ]
        )
    except Exception:
        pass
    try:
        await ctx.writer.sql(
            "INSERT INTO audit_log (ts, actor, action, target, detail)"
            " VALUES (?, 'human', 'bot.shift.reject', ?, ?)",
            [now_ms(), bot_id or "", json.dumps(payload, ensure_ascii=False)],
        )
    except Exception:
        pass


def _conflict_response(conflict: dict) -> JSONResponse:
    if conflict.get("code") == "account_shift_conflict":
        # 保留 PRD 字段（account/shift_id/existing_bot），同时给前端一句人话。
        content = dict(conflict)
        content["detail"] = "该 QQ 已经绑定机器人，不能重复创建；要换机器人请先删除旧的。"
        return JSONResponse(status_code=409, content=content)
    return JSONResponse(status_code=409, content=conflict)


@router.get("/fleet/overview")
async def fleet_overview(request: Request) -> dict:
    """v1.3.0 全量矩阵；行数 = bots 数，异常行排前。"""
    ctx = get_ctx(request)
    bots = await ctx.bots.list()
    now = now_ms()
    local_midnight = int(
        datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000
    )
    rows: list[dict] = []
    for bot in bots:
        bot_id = str(bot.get("id") or "")
        cfg = bot.get("config") or {}
        groups = cfg.get("groups") or []
        today = await ctx.db.query_one(
            "SELECT COUNT(*) AS n FROM messages WHERE bot_id = ? AND ts >= ?",
            [bot_id, local_midnight],
        )
        errors = await ctx.db.query_one(
            "SELECT COUNT(*) AS n FROM events WHERE bot_id = ? AND level = 'error' AND ts >= ?",
            [bot_id, now - 300_000],
        )
        role = str(cfg.get("role_id") or "")
        last_switch = None
        try:
            state = await ctx.db.query_one(
                "SELECT last_role_id, last_switch_ts FROM role_switch_state WHERE bot_id = ?",
                [bot_id],
            )
            if state:
                role = str(state.get("last_role_id") or role)
                last_switch = state.get("last_switch_ts")
        except Exception:
            pass
        online = bot.get("status") == "online" and bot.get("work_state") != "stopped"
        bound = _bot_is_bound(bot)
        anomaly = (not bound) or (not online)
        rows.append(
            {
                "bot_id": bot_id,
                "name": bot.get("name") or "",
                "platform": bot.get("platform") or "qq",
                "online": bool(online),
                "gateway_ready": bool(bound and online),
                "group_count": len(groups),
                "current_role": role,
                "shift_id": bot.get("shift_id") or "",
                "shift_label": bot.get("shift_label") or "",
                "shift_start": bot.get("shift_start") or "",
                "shift_end": bot.get("shift_end") or "",
                "shift_active": bool(bot.get("shift_active")),
                "today_messages": int((today or {}).get("n") or 0),
                "errors_5m": int((errors or {}).get("n") or 0),
                "last_switch_at": last_switch,
                "last_seen": bot.get("last_seen_at"),
                "status": bot.get("status") or "unknown",
                "anomaly": bool(anomaly),
            }
        )
    rows.sort(key=lambda item: (not item["anomaly"], item["name"]))
    return {
        "updated_at": now,
        "anomaly_count": sum(1 for item in rows if item["anomaly"]),
        "items": rows,
    }


async def _bulk_preview(ctx, body: dict) -> dict:
    action = str(body.get("action") or "").strip().lower()
    if action not in _BULK_ACTIONS:
        raise HTTPException(status_code=400, detail={"code": "invalid_action"})
    raw_ids = body.get("bot_ids") or []
    if not isinstance(raw_ids, list) or not raw_ids:
        raise HTTPException(status_code=400, detail={"code": "no_bots_selected"})
    by_id = {str(item["id"]): item for item in await ctx.bots.list()}
    bot_ids = [str(item) for item in raw_ids]
    affected: list[str] = []
    skipped_unbound = 0
    skipped_offline = 0
    missing = 0
    group_ids: set[int] = set()
    work_state_before: dict[str, str] = {}
    for bot_id in bot_ids:
        bot = by_id.get(bot_id)
        if bot is None:
            missing += 1
            continue
        work_state_before[bot_id] = str(bot.get("work_state") or "")
        if not _bot_is_bound(bot):
            skipped_unbound += 1
            continue
        if bot.get("status") == "offline":
            skipped_offline += 1
            continue
        affected.append(bot_id)
        for group in (bot.get("config") or {}).get("groups") or []:
            try:
                group_ids.add(int(group))
            except (TypeError, ValueError):
                continue
    skipped = skipped_unbound + skipped_offline + missing
    if not affected and skipped_unbound:
        # 只选未接入 bot 时直接 400；A+B 混合选择仍按 AC-07 跳过 B。
        raise HTTPException(status_code=400, detail={"code": "bot_unbound"})
    confirm_word = f"{action.upper()} {len(bot_ids)}"
    token = secrets.token_hex(16)
    ttl = body.get("ttl_seconds", 300)
    try:
        ttl_seconds = max(0.05, min(300.0, float(ttl)))
    except (TypeError, ValueError):
        ttl_seconds = 300.0
    data = {
        "ok": True,
        "action": action,
        "selected": len(bot_ids),
        "affected_bots": len(affected),
        "affected_groups": len(group_ids),
        "skipped": skipped,
        "skipped_unbound": skipped_unbound,
        "skipped_offline": skipped_offline,
        "selected_bot_ids": bot_ids,
        "affected_bot_ids": affected,
        "affected_group_ids": sorted(group_ids),
        "requires_confirm": True,
        "preview_token": token,
        "confirm_word": confirm_word,
        "work_state_unchanged": True,
        "work_state_before": work_state_before,
    }
    _BULK_TOKENS[token] = {
        "action": action,
        "bot_ids": bot_ids,
        "affected": affected,
        "group_ids": sorted(group_ids),
        "confirm_word": confirm_word,
        "expires_at": time.time() + ttl_seconds,
        "used": False,
    }
    data["preview"] = dict(data)
    return data


@router.post("/fleet/bulk/preview")
async def fleet_bulk_preview(request: Request, body: dict | None = None) -> dict:
    return await _bulk_preview(get_ctx(request), body or {})


@router.post("/fleet/bulk/execute")
async def fleet_bulk_execute(request: Request, body: dict | None = None) -> dict:
    ctx = get_ctx(request)
    body = body or {}
    token = str(body.get("preview_token") or "")
    stored = _BULK_TOKENS.get(token)
    if stored is None or stored.get("used"):
        raise HTTPException(status_code=400, detail={"code": "token_invalid"})
    if time.time() > float(stored.get("expires_at") or 0):
        raise HTTPException(status_code=400, detail={"code": "token_invalid"})
    if str(body.get("confirm") or "") != str(stored.get("confirm_word") or ""):
        raise HTTPException(status_code=400, detail={"code": "confirm_mismatch"})
    stored["used"] = True
    results: list[dict] = []
    executed = 0
    skipped = 0
    action = str(stored.get("action") or "")
    for bot_id in stored.get("affected") or []:
        try:
            if action == "stop":
                await ctx.bots.set_work(bot_id, False)
            elif action == "start":
                await ctx.bots.set_work(bot_id, True)
            else:
                raise ValueError("unsupported_action")
            executed += 1
            results.append({"bot_id": bot_id, "state": "executed"})
        except Exception as exc:
            skipped += 1
            results.append({"bot_id": bot_id, "state": "skipped", "reason": type(exc).__name__})
    skipped += int(
        max(0, len(stored.get("bot_ids") or []) - len(stored.get("affected") or []))
    )
    data = {
        "ok": True,
        "action": action,
        "affected_group_ids": list(stored.get("group_ids") or []),
        "executed": executed,
        "skipped": skipped,
        "results": results,
        "requires_confirm": True,
        "preview_token": token,
        "confirm_word": stored.get("confirm_word"),
    }
    data["execute"] = dict(data)
    try:
        await ctx.ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": None,
                    "platform": "qq",
                    "kind": "fleet.bulk.executed",
                    "session_id": None,
                    "trace_id": "",
                    "level": "info",
                    "payload": data,
                }
            ]
        )
    except Exception:
        pass
    return data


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
    if str(bot.get("transport") or "") == "wechat":
        rows = await ctx.db.query(
            "SELECT session_id, COUNT(*) AS n, MAX(ts) AS last_ts"
            " FROM messages WHERE bot_id = ? AND session_id LIKE 'wechat:%'"
            " GROUP BY session_id ORDER BY last_ts DESC LIMIT 100",
            [bot_id],
        )
    else:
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
    private_chats = {str(x) for x in (cfg.get("private_chats") or [])}
    wx_names: dict[str, str] = {}
    if str(bot.get("transport") or "") == "wechat":
        try:
            import httpx as _httpx

            _url, _token = await _wechat_bridge_target(ctx, bot_id)
            async with _httpx.AsyncClient(timeout=20.0) as _client:
                _resp = await _client.get(_url + "/sessions", params={"limit": 50}, headers={"X-Bridge-Token": _token})
                if _resp.status_code == 200:
                    wx_names = {
                        str(x.get("username") or ""): str(x.get("nickname") or x.get("username") or "")
                        for x in (_resp.json().get("items") or [])
                    }
        except Exception:
            wx_names = {}
    items = []
    seen = set()
    allowed_groups = {str(g) for g in (cfg.get("groups") or [])}
    try:
        policies = await ctx.groups.list(bot_id=bot_id) if ctx.groups is not None else []
        allowed_groups |= {str(p.get("group_id")) for p in policies if p.get("enabled")}
    except Exception:
        pass
    for row in rows:
        sid = row["session_id"] or ""
        if sid.startswith("qq:group:") and allowed_groups:
            if sid.rsplit(":", 1)[-1] not in allowed_groups:
                continue  # 过滤掉旧配置（演示群 111/222）留下的会话
        seen.add(sid)
        last = sid.split(":")[-1]
        kind = ("group" if sid.split(":")[1] == "chat" else sid.split(":")[1]) if sid.count(":") >= 2 else "chat"
        if last in private_chats:
            kind = "private"
        items.append(
            {
                "session_id": sid,
                "kind": kind,
                "name": names.get(last, wx_names.get(last, last)),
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


@router.get("/bots/{bot_id}/shift")
async def get_bot_shift(request: Request, bot_id: str) -> dict:
    """固定班次 + 当前是否当班 + 下一次切换时间；不返回可切换人格入口。"""
    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    shift = shift_from_row(bot)
    now = datetime.now()
    state = await ctx.db.query_one(
        "SELECT last_role_id, last_shift_id, last_switch_ts"
        " FROM role_switch_state WHERE bot_id = ?",
        [bot_id],
    ) or {}
    return {
        "bot_id": bot_id,
        "name": bot.get("name") or "",
        "shift_id": shift["shift_id"],
        "shift_start": shift["shift_start"],
        "shift_end": shift["shift_end"],
        "shift_label": shift["shift_label"],
        "segments": [[a, b] for a, b in shift["segments"]],
        "active": is_active_at(shift, now),
        "shift_active": bool(bot.get("shift_active")),
        "work_state": bot.get("work_state") or "working",
        "next_change_at": int(next_change_at(shift, now).timestamp() * 1000),
        "last_shift_id": state.get("last_shift_id"),
        "last_switch_ts": state.get("last_switch_ts"),
        "persona_role_id": bot.get("persona_role_id") or "",
    }


@router.get("/shifts/coverage")
async def shifts_coverage(request: Request, account: str = "") -> dict:
    """账号级 00–24 覆盖、空档与重叠；同班不同账号在前端用颜色区分。"""
    ctx = get_ctx(request)
    if not str(account or "").strip():
        raise HTTPException(status_code=400, detail={"code": "account_required"})
    bots = await ctx.bots.list()
    return coverage_for_account(bots, account)


@router.get("/fleet/bots/{bot_id}", response_model=BotOut)
async def get_bot(request: Request, bot_id: str) -> dict:
    bot = await get_ctx(request).bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    return bot


@router.post("/bots", response_model=BotOut, status_code=201)
async def create_bot(request: Request, body: CreateBotIn) -> dict:
    ctx = get_ctx(request)
    try:
        shift = _shift_from_body(body)
    except ShiftError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code}) from exc
    shift_explicit = 1 if any(
        str(getattr(body, key, "") or "").strip()
        for key in ("shift_id", "shift_start", "shift_end", "shift_label")
    ) else 0
    conflict = await find_account_shift_conflict(
        ctx,
        bot_id="",
        config=body.config,
        shift=shift,
        transport=body.transport,
    )
    if conflict is not None:
        await _emit_shift_reject(ctx, "", conflict, shift)
        return _conflict_response(conflict)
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
            shift_id=shift["shift_id"],
            shift_start=shift["shift_start"],
            shift_end=shift["shift_end"],
            shift_label=shift["shift_label"],
            shift_explicit=shift_explicit,
        )
    except Exception as exc:
        _raise(exc)
        raise
    if ctx.groups is not None:
        # 新建时若仍带旧 config.groups，立即迁进群授权表，避免两套白名单并存。
        await ctx.groups.migrate_legacy()
        bot = await ctx.bots.get(bot["id"]) or bot
    if body.transport == "official" and ctx.official is not None:
        # config 带 app_secret 时立刻建立该 bot 的独立官方连接；
        # 只有 app_id 的旧建号流程会等到 PUT /api/official/config 再连。
        await ctx.official.register_bot(bot["id"])
        bot = await ctx.bots.get(bot["id"]) or bot
    if body.transport == "channel" and getattr(ctx, "channels", None) is not None:
        await ctx.channels.refresh_bot(bot["id"])
        bot = await ctx.bots.get(bot["id"]) or bot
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
async def delete_bot(request: Request, bot_id: str, delete_instance: bool = False) -> dict:
    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    if delete_instance:
        cfg = bot.get("config") or {}
        iid = str(cfg.get("instance_id") or "")
        if not iid:
            raise HTTPException(status_code=400, detail={"code": "instance_not_linked"})
        if iid == "snowcat-a":
            raise HTTPException(status_code=400, detail={"code": "protected_template_instance"})
        others = [
            b for b in await ctx.bots.list()
            if str((b.get("config") or {}).get("instance_id") or "") == iid and b.get("id") != bot_id
        ]
        if others:
            raise HTTPException(status_code=409, detail={"code": "instance_in_use", "bots": [b.get("name") for b in others]})
        if str(bot.get("transport") or "") == "wechat" or iid.startswith("wechat-"):
            from ..services.wechat_instances import get_wechat_instances

            await get_wechat_instances().remove(iid, delete_root=True)
        elif ctx.instances is not None:
            try:
                ctx.instances.stop(iid)
            except Exception:
                pass
            ctx.instances.remove(iid, delete_root=True)
    if bot.get("transport") == "official" and ctx.official is not None:
        # 先停掉这个 AppID 的独立 WS/客户端，再删记录。
        await ctx.official.remove_bot(bot_id)
    if bot.get("transport") == "channel" and getattr(ctx, "channels", None) is not None:
        await ctx.channels.remove_bot(bot_id)
    await ctx.bots.delete(bot_id)
    # 删除员工不停共享驱动：驱动只由显式 /gateway/stop 或驱动管理操作停止。
    return {"ok": True, "deleted": bot_id, "gateway_stopped": False}


@router.patch("/bots/{bot_id}", response_model=BotOut)
@router.put("/bots/{bot_id}", response_model=BotOut)
async def patch_bot(request: Request, bot_id: str, body: PatchBotIn) -> dict:
    ctx = get_ctx(request)
    before = await ctx.bots.get(bot_id)
    if before is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    patch_data = body.model_dump(exclude_unset=True)
    effective_config = body.config
    if body.config is not None and before.get("transport") in {"official", "channel"}:
        # PATCH 的 config 是整块替换；必须保留官方密钥 / 渠道凭证密文。
        effective_config = {**(before.get("config") or {}), **body.config}
        if before.get("transport") == "channel":
            raw_row = await ctx.db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
            try:
                raw_config = json.loads((raw_row or {}).get("config") or "{}")
            except (TypeError, ValueError):
                raw_config = {}
            effective_config = {**raw_config, **body.config}
            if "credentials" not in body.config:
                effective_config["credentials"] = raw_config.get("credentials") or {}
        patch_data["config"] = effective_config
    try:
        shift = _shift_from_body(
            body,
            fallback={
                "shift_id": before.get("shift_id") or "",
                "shift_start": before.get("shift_start") or "",
                "shift_end": before.get("shift_end") or "",
                "shift_label": before.get("shift_label") or "",
            },
        )
    except ShiftError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code}) from exc
    conflict = await find_account_shift_conflict(
        ctx,
        bot_id=bot_id,
        config=effective_config if effective_config is not None else before.get("config"),
        shift=shift,
        transport=str(before.get("transport") or ""),
    )
    if conflict is not None:
        await _emit_shift_reject(ctx, bot_id, conflict, shift)
        return _conflict_response(conflict)
    if any(
        key in patch_data
        for key in ("shift_id", "shift_start", "shift_end", "shift_label")
    ):
        patch_data.update(
            {
                "shift_id": shift["shift_id"],
                "shift_start": shift["shift_start"],
                "shift_end": shift["shift_end"],
                "shift_label": shift["shift_label"],
            }
        )
    try:
        updated = await ctx.bots.update(bot_id, patch_data)
    except Exception as exc:
        _raise(exc)
        raise
    if ctx.groups is not None and isinstance(body.config, dict) and "groups" in body.config:
        await ctx.groups.migrate_legacy()
    if updated.get("transport") == "official" and ctx.official is not None:
        changed_secret = any(
            key in (body.config or {}) for key in ("app_secret", "client_secret", "secret")
        )
        changed = (
            (before.get("config") or {}).get("app_id")
            != (updated.get("config") or {}).get("app_id")
            or bool((before.get("config") or {}).get("sandbox"))
            != bool((updated.get("config") or {}).get("sandbox"))
            or changed_secret
        )
        if changed:
            await ctx.official.register_bot(bot_id)
        else:
            await ctx.official.track_bot(bot_id)
        updated = await ctx.bots.get(bot_id) or updated
    if updated.get("transport") == "channel" and getattr(ctx, "channels", None) is not None:
        await ctx.channels.refresh_bot(bot_id)
        updated = await ctx.bots.get(bot_id) or updated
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
    ctx = get_ctx(request)
    if ctx.persona_profile is not None:
        try:
            return await ctx.persona_profile.get(bot_id)
        except Exception as exc:
            response = _v160_response(exc)
            if response is not None:
                return response
            raise
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    return {"text": bot["persona"], "persona": bot["persona"], "revision": bot["persona_revision"]}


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


@router.put("/bots/{bot_id}/persona")
async def put_persona(request: Request, bot_id: str, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.persona_profile is None:
        raise HTTPException(status_code=503, detail="persona_profile_unavailable")
    try:
        return await ctx.persona_profile.update(bot_id, body or {}, actor=_actor(request, required=False))
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


@router.post("/bots/{bot_id}/persona/preview")
async def preview_persona(request: Request, bot_id: str, body: dict | None = None) -> dict:
    ctx = get_ctx(request)
    if ctx.persona_profile is None:
        raise HTTPException(status_code=503, detail="persona_profile_unavailable")
    try:
        return await ctx.persona_profile.preview(bot_id, body or {})
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


@router.get("/bots/{bot_id}/persona/history")
async def persona_history(request: Request, bot_id: str, limit: int = 20) -> dict:
    ctx = get_ctx(request)
    if ctx.persona_profile is not None:
        return {"items": await ctx.persona_profile.history(bot_id, limit)}
    return {"items": await ctx.bots._memory.history(bot_id, "persona", "persona", limit)}


# ------------------------------------------------------ v1.6 bot config
@router.get("/bots/{bot_id}/config")
async def get_bot_config(request: Request, bot_id: str) -> dict:
    ctx = get_ctx(request)
    if ctx.bot_config is None:
        raise HTTPException(status_code=503, detail="bot_config_unavailable")
    try:
        return await ctx.bot_config.get(bot_id)
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


@router.put("/bots/{bot_id}/config")
async def put_bot_config(request: Request, bot_id: str, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.bot_config is None:
        raise HTTPException(status_code=503, detail="bot_config_unavailable")
    try:
        return await ctx.bot_config.put(bot_id, body or {}, actor=_actor(request, required=False))
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


@router.get("/bots/{bot_id}/config/versions")
async def bot_config_versions(
    request: Request, bot_id: str, limit: int = 20, offset: int = 0
) -> dict:
    ctx = get_ctx(request)
    if ctx.bot_config is None:
        raise HTTPException(status_code=503, detail="bot_config_unavailable")
    return {"items": await ctx.bot_config.versions(bot_id, limit, offset)}


@router.get("/bots/{bot_id}/config/diff")
async def bot_config_diff(
    request: Request, bot_id: str, from_: int = Query(0, alias="from"), to: int = 0
) -> dict:
    ctx = get_ctx(request)
    if ctx.bot_config is None:
        raise HTTPException(status_code=503, detail="bot_config_unavailable")
    try:
        return await ctx.bot_config.diff(bot_id, from_, to)
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


@router.post("/bots/{bot_id}/config/rollback")
async def bot_config_rollback(request: Request, bot_id: str, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.bot_config is None:
        raise HTTPException(status_code=503, detail="bot_config_unavailable")
    try:
        return await ctx.bot_config.rollback(bot_id, body or {}, actor=_actor(request, required=False))
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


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


@router.post("/event")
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


_PROVIDER_MODEL_CACHE: dict[str, tuple[float, list[str]]] = {}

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
        "id": "ark",
        "name": "火山方舟（豆包 + DeepSeek）",
        "group": "国内",
        "base": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "deepseek-v4-flash-ga-260731",
        "models": [
            "deepseek-v4-flash-ga-260731",
            "deepseek-v4-pro-ga-260813",
            "doubao-seed-character-251128",
            "doubao-seed-2-1-pro-260915",
            "doubao-seed-2-0-mini-260428",
            "doubao-seed-2-0-lite-260428",
        ],
        "key_url": "https://console.volcengine.com/ark",
    },
    {
        "id": "mengbot",
        "name": "MengBot 聚合",
        "group": "聚合",
        "base": "https://apikey.mengbot.vip/v1",
        "model": "mengbot-deepseek-flash",
        "models": ["mengbot-deepseek-flash", "mengbot-deepseek-pro", "mengbot-hunyuan", "mengbot-hunyuan-flash"],
        "key_url": "https://apikey.mengbot.vip",
    },
    {
        "id": "ark-deepseek",
        "name": "DeepSeek（火山方舟）",
        "group": "国内",
        "base": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "deepseek-v4-flash-ga-260731",
        "models": ["deepseek-v4-flash-ga-260731", "deepseek-v4-pro-ga-260813"],
        "key_url": "https://console.volcengine.com/ark",
    },
    {
        "id": "ark-doubao",
        "name": "豆包（火山方舟）",
        "group": "国内",
        "base": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-seed-character-251128",
        "models": ["doubao-seed-character-251128", "doubao-seed-2-1-pro-260915", "doubao-seed-2-0-mini-260428", "doubao-seed-2-0-lite-260428"],
        "key_url": "https://console.volcengine.com/ark",
    },
    {
        "id": "custom",
        "name": "自定义 / 火山方舟",
        "group": "其他",
        "base": "",
        "model": "doubao-seed-character-251128",
        "models": [
            "doubao-seed-character-251128",
            "doubao-seed-2-1-pro-260915",
            "doubao-seed-2-0-mini-260428",
            "doubao-seed-2-0-lite-260428",
            "deepseek-v4-flash-ga-260731",
        ],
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


def _mengbot_local_key() -> str:
    """从本机 MengBot 配置读取聚合 Key，仅用于本地请求，不回显。"""
    try:
        from pathlib import Path as _Path
        import json as _json

        token = str(os.environ.get("MB_ACCOUNT_TOKEN") or "").strip()
        if token:
            return token
        cfg = _Path.home() / ".mengbot" / "config.json"
        data = _json.loads(cfg.read_text(encoding="utf-8", errors="ignore"))
        for value in (data.get("instances") or data.get("providers") or {}).values():
            conf = (value or {}).get("config") or {}
            if "apikey.mengbot.vip" in str(conf.get("url") or ""):
                return str(conf.get("key") or "")
    except Exception:
        pass
    return ""


def _effective_provider_key(settings, provider_id: str) -> str:
    """与 /ai/config 一致的密钥判断：provider_keys、当前 llm_key、env 文件。"""
    keys = getattr(settings, "provider_keys", {}) or {}
    key = str(keys.get(provider_id) or "")
    if key:
        return key
    if provider_id in {"ark-deepseek", "ark-doubao", "ark"}:
        return str(getattr(settings, "llm_key", "") or "")
    if provider_id == "mengbot":
        return _mengbot_local_key()
    if str(getattr(settings, "llm_provider", "") or "") != provider_id:
        return ""
    key = str(getattr(settings, "llm_key", "") or "")
    if key:
        return key
    try:
        from ..services.autoreply import _read_env_key

        return str(
            _read_env_key(
                getattr(settings, "llm_key_file", ""),
                getattr(settings, "llm_key_name", ""),
            )
            or ""
        )
    except Exception:
        return ""


@router.get("/ai/providers/{provider_id}/models")
async def ai_provider_models(request: Request, provider_id: str) -> dict:
    """实时拉取供应商 /models，避免只依赖硬编码列表。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    preset = next((p for p in AI_PROVIDERS if p.get("id") == provider_id), None)
    if preset is None:
        raise HTTPException(status_code=404, detail={"code": "provider_not_found"})
    base = str(preset.get("base") or ctx.settings.llm_base or "").rstrip("/")
    key = _effective_provider_key(ctx.settings, provider_id)
    if not base:
        return {"items": [], "reason": "base_missing"}
    if not key and provider_id not in {"ollama", "mengbot"}:
        return {"items": [], "reason": "key_missing"}
    import httpx

    try:
        headers = {"Authorization": "Bearer " + key} if key else {}
        r = httpx.get(base + "/models", headers=headers, timeout=15)
        if r.status_code >= 400 and provider_id == "mengbot":
            # 聚合站目录是公开的；本地旧 key 失效时退回匿名目录，至少能选模型。
            r = httpx.get(base + "/models", timeout=15)
        if r.status_code >= 400:
            return {"items": [], "reason": "http_" + str(r.status_code), "detail": r.text[:200]}
        data = r.json()
        rows = data.get("data") if isinstance(data, dict) else data
        items = []
        for row in rows or []:
            if isinstance(row, dict):
                mid = row.get("id") or row.get("name")
            else:
                mid = str(row)
            if mid:
                items.append(str(mid))
        return {"items": sorted(set(items)), "reason": "ok"}
    except Exception as exc:
        return {"items": [], "reason": type(exc).__name__, "detail": str(exc)[:200]}


@router.get("/tts/models")
async def tts_models(request: Request, vendor: str = "") -> dict:
    """语音模型目录：厂商优先实时拉取，失败回退常用模型。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    v = (vendor or "").strip().lower()
    if v == "edge":
        return {"items": [
            "zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural", "zh-CN-YunjianNeural",
            "zh-CN-XiaoyiNeural", "zh-CN-YunyangNeural", "zh-TW-HsiaoChenNeural",
            "en-US-AriaNeural", "en-US-GuyNeural",
        ], "reason": "ok", "source": "edge"}
    if v == "mengbot":
        base = "https://api.mengbot.ai/v1"
        try:
            import httpx
            r = httpx.get(base + "/models", timeout=12)
            rows = (r.json().get("data") if isinstance(r.json(), dict) else r.json()) or []
            items = [str(x.get("id") if isinstance(x, dict) else x) for x in rows]
            items = [x for x in items if x and any(k in x.lower() for k in ("tts", "audio", "speech", "voice"))]
            if items:
                return {"items": sorted(set(items)), "reason": "ok", "source": "mengbot"}
        except Exception:
            pass
        return {"items": ["mengbot-tts"], "reason": "fallback", "source": "mengbot"}
    if v == "volcengine":
        # 火山方舟官方语音/音频模型（文档公开 ID）；实时 /models 有新增时合并。
        official = [
            "doubao-seed-audio-1-5-261128",
            "doubao-seed-tts-3.0",
            "doubao-seed-tts-2.0",
            "doubao-seed-tts-1.5",
        ]
        base = str(getattr(ctx.settings, "llm_base", "") or "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
        key = str(getattr(ctx.settings, "llm_key", "") or "")
        items = list(official)
        try:
            import httpx
            r = httpx.get(base + "/models", headers={"Authorization": "Bearer " + key} if key else {}, timeout=12)
            rows = (r.json().get("data") if isinstance(r.json(), dict) else r.json()) or []
            fetched = [str(x.get("id") if isinstance(x, dict) else x) for x in rows]
            fetched = [x for x in fetched if x and any(k in x.lower() for k in ("tts", "audio", "speech", "voice"))]
            items += fetched
        except Exception:
            pass
        return {"items": sorted(set(items)), "reason": "ok", "source": "volcengine"}
    # custom / cloud: fetch the configured OpenAI-compatible /models
    base = str(getattr(ctx.settings, "tts_base", "") or "").rstrip("/")
    key = str(getattr(ctx.settings, "tts_key", "") or "")
    if base:
        try:
            import httpx
            r = httpx.get(base + "/models", headers={"Authorization": "Bearer " + key} if key else {}, timeout=12)
            rows = (r.json().get("data") if isinstance(r.json(), dict) else r.json()) or []
            items = [str(x.get("id") if isinstance(x, dict) else x) for x in rows]
            if items:
                return {"items": sorted(set(items)), "reason": "ok", "source": "custom"}
        except Exception:
            pass
    return {"items": [], "reason": "not_configured", "source": v or "custom"}


# 音色世代判定统一放在 ccp.voice_catalog，这里保留同名入口给旧调用方。
_tone_version = tone_version


@router.get("/wechat/bridge/status")
async def wechat_bridge_status(request: Request) -> dict:
    _require_loopback(request)
    from ..services.wechat_bridge import get_wechat_bridge

    return await get_wechat_bridge().status()


@router.get("/wechat/runtime")
async def wechat_runtime(request: Request) -> dict:
    _require_loopback(request)
    from pathlib import Path
    import subprocess

    candidates = [
        Path(r"C:\Program Files\Tencent\Weixin\Weixin.exe"),
        Path(r"C:\Program Files (x86)\Tencent\Weixin\Weixin.exe"),
        Path(r"C:\Program Files\Tencent\WeChat\WeChat.exe"),
        Path(r"C:\Program Files (x86)\Tencent\WeChat\WeChat.exe"),
    ]
    exe = next((p for p in candidates if p.is_file()), None)
    version = ""
    if exe is not None:
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"(Get-Item '{exe}').VersionInfo.FileVersion"],
                capture_output=True, text=True, timeout=8,
            ).stdout.strip()
            version = out
        except Exception:
            version = ""
    def _tuple(v: str) -> tuple[int, ...]:
        parts = []
        for piece in str(v or "").split("."):
            try:
                parts.append(int(piece))
            except ValueError:
                break
        return tuple(parts)

    compatible = exe is not None and _tuple(version) >= (4, 1, 12)
    tested_versions = {"4.1.15.53", "4.2.0.11", "4.2.0.53", "4.2.1.11"}
    tested = version in tested_versions
    bridge_root = Path(os.environ.get("CCP_WECHAT_BRIDGE_DIR") or "")
    if not str(bridge_root):
        from ..services.wechat_bridge import get_wechat_bridge

        bridge_root = get_wechat_bridge().root
    server_ready = (bridge_root / "server.py").is_file()
    venv_ready = (bridge_root / ".venv" / "Scripts" / "python.exe").is_file()
    return {
        "ok": True,
        "installed": exe is not None,
        "path": str(exe) if exe else "",
        "version": version,
        "compatible": compatible,
        "tested": tested,
        "tested_versions": sorted(tested_versions),
        "supported": "4.1.12+ / 实测 4.1.15.53 / 4.2.0.11 / 4.2.0.53 / 4.2.1.11",
        "protocol_ready": bool(server_ready and venv_ready),
        "protocol_root": str(bridge_root),
        "protocol_server": bool(server_ready),
        "protocol_venv": bool(venv_ready),
        "runtime_ready": bool(exe is not None and compatible),
    }


@router.post("/bots/{bot_id}/wechat/deploy")
async def wechat_deploy_instance(request: Request, bot_id: str) -> dict:
    _require_loopback(request)
    from ..services.wechat_instances import get_wechat_instances

    ctx = get_ctx(request)
    before = await ctx.bots.get(bot_id)
    if before is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    if str(before.get("transport") or "") != "wechat":
        raise HTTPException(status_code=400, detail="bot_not_wechat")
    if (before.get("config") or {}).get("instance_id"):
        return {"ok": True, "instance_id": before["config"]["instance_id"], "deployed": False}
    instance = await get_wechat_instances().create(name=str(before.get("name") or "微信实例"))
    cfg = dict(before.get("config") or {})
    cfg.update({
        "instance_id": instance["id"],
        "bridge_port": instance["port"],
        "bridge_url": f"http://127.0.0.1:{instance['port']}",
        "bridge_token": instance["token"],
        "send_mode": cfg.get("send_mode") or "readonly",
    })
    cfg.pop("deploy_pending", None)
    await ctx.bots.update(bot_id, {"config": cfg})
    return {"ok": True, "deployed": True, "instance": instance}


@router.post("/bots/{bot_id}/wechat/sync")
async def wechat_sync_account(request: Request, bot_id: str) -> dict:
    _require_loopback(request)
    from ..services.wechat_instances import get_wechat_instances

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    iid = str((bot.get("config") or {}).get("instance_id") or "")
    if not iid:
        raise HTTPException(status_code=400, detail={"code": "instance_not_linked"})
    registry = get_wechat_instances()
    # 换号后实例可能还绑着旧账号：以桥返回的最近活跃账号为准，自动改绑再读取。
    try:
        import httpx

        url, token = await _wechat_bridge_target(ctx, bot_id)
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.get(url + "/accounts", headers={"X-Bridge-Token": token})
            accounts = list((resp.json() if resp.status_code == 200 else {}).get("items") or [])
        latest = max(accounts, key=lambda a: float(a.get("last_activity") or 0), default=None)
        current = next((x for x in await registry.list() if x.get("id") == iid), None)
        old_account = str((current or {}).get("account") or "")
        new_account = str((latest or {}).get("account") or "")
        if new_account and new_account != old_account:
            # 换号场景先回到 auto：显式 account 在部分微信构建会触发 _try_other_accounts 回退到旧号。
            await registry.stop(iid)
            await registry.bind_account(iid, "")
            await registry.start(iid)
    except Exception:
        pass
    items = await get_wechat_instances().list()
    inst = next((x for x in items if x.get("id") == iid), None)
    health = (inst or {}).get("health") or {}
    claimed = str((inst or {}).get("account") or "")
    live_wxid = str((health.get("account") or {}).get("username") or "")
    if claimed and live_wxid and live_wxid != claimed.rsplit("_", 1)[0]:
        # 显式账号被 wechatauto 自动回退到别的号：改回 auto 再读一次。
        await registry.stop(iid)
        await registry.bind_account(iid, "")
        await registry.start(iid)
        items = await get_wechat_instances().list()
        inst = next((x for x in items if x.get("id") == iid), None)
        health = (inst or {}).get("health") or {}
    account = health.get("account") or {}
    nick = str(account.get("nick_name") or account.get("nickname") or "")
    wxid = str(account.get("username") or account.get("wxid") or "")
    if not nick and not wxid:
        raise HTTPException(status_code=400, detail={"code": "wechat_not_logged_in"})
    cfg = dict(bot.get("config") or {})
    cfg["account"] = nick or wxid
    cfg["wxid"] = wxid
    cfg["avatar_url"] = f"http://127.0.0.1:{int(cfg.get('bridge_port') or 19501)}/avatar"
    updated = await ctx.bots.update(bot_id, {"name": nick or wxid, "config": cfg})
    return {"ok": True, "account": account, "bot": updated}


@router.post("/wechat/instances/{instance_id}/send-mode")
async def wechat_send_mode(request: Request, instance_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    from ..services.wechat_instances import get_wechat_instances

    mode = "send" if str((body or {}).get("mode") or "") == "send" else "readonly"
    registry = get_wechat_instances()
    try:
        await registry.stop(instance_id)
        await registry.set_send_mode(instance_id, mode)
        result = await registry.start(instance_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"error": "wechat_instance_not_found"}) from exc
    return {"ok": True, "send_mode": mode, "instance": result}


@router.get("/wechat/accounts")
async def wechat_accounts(request: Request, bot_id: str = "") -> dict:
    _require_loopback(request)
    import httpx

    ctx = get_ctx(request)
    url, token = await _wechat_bridge_target(ctx, bot_id)
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.get(url + "/accounts", headers={"X-Bridge-Token": token})
            resp.raise_for_status()
            return {"ok": True, "items": list(resp.json().get("items") or [])}
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"error": "wechat_bridge_unavailable", "message": str(exc)[:200]})


@router.post("/wechat/instances/{instance_id}/account")
async def wechat_bind_account(request: Request, instance_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    from ..services.wechat_instances import get_wechat_instances

    payload = body or {}
    account = str(payload.get("account") or "").strip()
    hwnd = str(payload.get("hwnd") or "").strip()
    # 空 account 表示 auto：由 wechatauto 选择当前登录账号。
    registry = get_wechat_instances()
    try:
        await registry.stop(instance_id)
        await registry.bind_account(instance_id, account, hwnd)
        result = await registry.start(instance_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"error": "wechat_instance_not_found"}) from exc
    return {"ok": True, "instance": result, "account": account}


@router.get("/wechat/instances")
async def wechat_instances(request: Request) -> dict:
    _require_loopback(request)
    from ..services.wechat_instances import get_wechat_instances

    return {"ok": True, "items": await get_wechat_instances().list()}


@router.post("/wechat/instances")
async def wechat_instance_create(request: Request, body: dict | None = None) -> dict:
    _require_loopback(request)
    from ..services.wechat_instances import get_wechat_instances

    payload = body or {}
    return {"ok": True, "instance": await get_wechat_instances().create(
        name=str(payload.get("name") or ""),
        account=str(payload.get("account") or ""),
        hwnd=str(payload.get("hwnd") or ""),
    )}


@router.post("/wechat/instances/{instance_id}/start")
async def wechat_instance_start(request: Request, instance_id: str) -> dict:
    _require_loopback(request)
    from ..services.wechat_instances import get_wechat_instances

    try:
        return await get_wechat_instances().start(instance_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"error": "wechat_instance_not_found"}) from exc


@router.post("/wechat/instances/{instance_id}/stop")
async def wechat_instance_stop(request: Request, instance_id: str) -> dict:
    _require_loopback(request)
    from ..services.wechat_instances import get_wechat_instances

    return await get_wechat_instances().stop(instance_id)


@router.get("/wechat/protocols")
async def wechat_protocols(request: Request) -> dict:
    _require_loopback(request)
    from ..services.wechat_protocols import list_protocols

    return {"ok": True, "items": list_protocols()}


@router.post("/wechat/client/start")
async def wechat_client_start(request: Request) -> dict:
    _require_loopback(request)
    import subprocess
    from pathlib import Path

    candidates = [
        Path(r"C:\Program Files\Tencent\Weixin\Weixin.exe"),
        Path(r"C:\Program Files (x86)\Tencent\Weixin\Weixin.exe"),
        Path(r"C:\Program Files\Tencent\WeChat\WeChat.exe"),
        Path(r"C:\Program Files (x86)\Tencent\WeChat\WeChat.exe"),
    ]
    exe = next((p for p in candidates if p.is_file()), None)
    if exe is None:
        raise HTTPException(status_code=404, detail={"error": "wechat_client_missing"})
    subprocess.Popen([str(exe)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "path": str(exe)}


async def _wechat_bridge_target(ctx, bot_id: str = "") -> tuple[str, str]:
    if bot_id:
        bot = await ctx.bots.get(bot_id)
        if bot is None:
            raise HTTPException(status_code=404, detail="bot_not_found")
        cfg = bot.get("config") or {}
        return (
            str(cfg.get("bridge_url") or f"http://127.0.0.1:{cfg.get('bridge_port') or 19501}").rstrip("/"),
            str(cfg.get("bridge_token") or "local-only"),
        )
    for bot in await ctx.bots.list():
        if str(bot.get("transport") or "") != "wechat":
            continue
        cfg = bot.get("config") or {}
        if cfg.get("bridge_url") or cfg.get("bridge_port"):
            return (
                str(cfg.get("bridge_url") or f"http://127.0.0.1:{cfg.get('bridge_port')}").rstrip("/"),
                str(cfg.get("bridge_token") or "local-only"),
            )
    from ..services.wechat_bridge import get_wechat_bridge

    bridge = get_wechat_bridge()
    return bridge.url, bridge.token


@router.post("/wechat/send")
async def wechat_send(request: Request, body: dict | None = None) -> dict:
    _require_loopback(request)
    import httpx

    payload = body or {}
    bot_id = str(payload.get("bot_id") or "")
    chat = str(payload.get("chat") or "").strip()
    text = str(payload.get("text") or "")
    if not chat or not text:
        raise HTTPException(status_code=400, detail="chat_and_text_required")
    ctx = get_ctx(request)
    queue = getattr(ctx, "wechat_queue", None)
    if queue is not None:
        item = await queue.enqueue(bot_id, chat, "text", {"text": text}, dedupe_key=str(payload.get("dedupe_key") or ""))
        return {"ok": True, "queued": True, "queue": item}
    url, token = await _wechat_bridge_target(ctx, bot_id)
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url + "/send", json={"chat": chat, "text": text}, headers={"X-Bridge-Token": token})
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"ok": False}
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=data)
            return data
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"error": "wechat_bridge_unavailable", "message": str(exc)[:200]})


@router.post("/wechat/send-file")
async def wechat_send_file(request: Request, body: dict | None = None) -> dict:
    _require_loopback(request)
    import httpx

    payload = body or {}
    bot_id = str(payload.get("bot_id") or "")
    chat = str(payload.get("chat") or "").strip()
    path = str(payload.get("path") or "").strip()
    if not chat or not path:
        raise HTTPException(status_code=400, detail="chat_and_path_required")
    ctx = get_ctx(request)
    queue = getattr(ctx, "wechat_queue", None)
    if queue is not None:
        item = await queue.enqueue(bot_id, chat, "file", {"path": path}, dedupe_key=str(payload.get("dedupe_key") or ""))
        return {"ok": True, "queued": True, "queue": item}
    url, token = await _wechat_bridge_target(ctx, bot_id)
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(url + "/send-file", json={"chat": chat, "path": path}, headers={"X-Bridge-Token": token})
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"ok": False}
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=data)
            return data
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"error": "wechat_bridge_unavailable", "message": str(exc)[:200]})


@router.get("/wechat/watcher")
async def wechat_watcher_status(request: Request) -> dict:
    _require_loopback(request)
    w = getattr(request.app.state, "wechat_watcher", None)
    if w is None:
        return {"ok": True, "started": False}
    return {
        "ok": True,
        "started": bool(getattr(w, "_task", None) and not w._task.done()),
        "initialized": len(getattr(w, "_initialized", set())),
        "cursors": dict(getattr(w, "_cursor", {})),
    }


@router.get("/wechat/queue")
async def wechat_queue(request: Request, limit: int = 50) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    queue = getattr(ctx, "wechat_queue", None)
    if queue is None:
        return {"ok": True, "items": []}
    return {"ok": True, "items": await queue.list(limit)}


@router.get("/wechat/voice")
async def wechat_voice(request: Request, bot_id: str = "", chat: str = "", local_id: str = "") -> dict:
    _require_loopback(request)
    import httpx

    if not chat or not local_id:
        raise HTTPException(status_code=400, detail="chat_and_local_id_required")
    ctx = get_ctx(request)
    url, token = await _wechat_bridge_target(ctx, bot_id)
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.get(
                url + "/voice", params={"chat": chat, "local_id": local_id}, headers={"X-Bridge-Token": token}
            )
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"ok": False}
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=data)
            return data
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"error": "wechat_bridge_unavailable", "message": str(exc)[:200]})


@router.get("/wechat/media")
async def wechat_media(request: Request, bot_id: str = "", chat: str = "", local_id: str = "") -> dict:
    _require_loopback(request)
    import httpx

    if not chat or not local_id:
        raise HTTPException(status_code=400, detail="chat_and_local_id_required")
    ctx = get_ctx(request)
    url, token = await _wechat_bridge_target(ctx, bot_id)
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.get(
                url + "/media",
                params={"chat": chat, "local_id": local_id},
                headers={"X-Bridge-Token": token},
            )
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"ok": False}
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=data)
            return data
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"error": "wechat_bridge_unavailable", "message": str(exc)[:200]})


@router.post("/wechat/backfill")
async def wechat_backfill(request: Request, body: dict | None = None) -> dict:
    _require_loopback(request)
    import httpx
    import json as _json
    import time as _time

    payload = body or {}
    bot_id = str(payload.get("bot_id") or "")
    limit = max(20, min(500, int(payload.get("limit") or 200)))
    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    url, token = await _wechat_bridge_target(ctx, bot_id)
    headers = {"X-Bridge-Token": token}
    imported = 0
    scanned = 0
    before_row = await ctx.db.query_one("SELECT COUNT(*) AS n FROM messages WHERE bot_id = ?", [bot_id])
    before = int((before_row or {}).get("n") or 0)
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            sresp = await client.get(url + "/sessions", params={"limit": 50}, headers=headers)
            sresp.raise_for_status()
            sessions = list(sresp.json().get("items") or [])
            for session in sessions:
                chat = str(session.get("username") or "")
                if not chat:
                    continue
                is_group = chat.endswith("@chatroom")
                session_id = f"wechat:{'group' if is_group else 'private'}:{chat}"
                mresp = await client.get(url + "/messages", params={"chat": chat, "limit": limit}, headers=headers)
                if mresp.status_code != 200:
                    continue
                for item in list(mresp.json().get("items") or []):
                    content = str(item.get("content") or "").strip()
                    if not content:
                        continue
                    sender = str(item.get("sender_nickname") or item.get("sender_username") or "")
                    kind = "assistant" if item.get("is_self") else "user"
                    ts = int(item.get("create_time") or 0) * 1000 or int(_time.time() * 1000)
                    await ctx.writer.sql(
                        """
                        INSERT OR IGNORE INTO messages
                          (bot_id, session_id, platform_msg_id, role, sender, content, content_type, ts, meta)
                        VALUES (?, ?, ?, ?, ?, ?, 'text', ?, ?)
                        """,
                        [
                            bot_id,
                            session_id,
                            str(item.get("local_id") or item.get("server_id") or ""),
                            kind,
                            sender,
                            content,
                            ts,
                            _json.dumps({"chat": {"id": chat, "type": "group" if is_group else "private"}}, ensure_ascii=False),
                        ],
                    )
                    scanned += 1
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"error": "wechat_backfill_failed", "message": str(exc)[:200]})
    after_row = await ctx.db.query_one("SELECT COUNT(*) AS n FROM messages WHERE bot_id = ?", [bot_id])
    after = int((after_row or {}).get("n") or 0)
    return {"ok": True, "sessions": len(sessions), "scanned": scanned, "imported": max(0, after - before)}


@router.get("/wechat/sessions")
async def wechat_sessions(request: Request, limit: int = 20, bot_id: str = "") -> dict:
    _require_loopback(request)
    import httpx

    ctx = get_ctx(request)
    url, token = await _wechat_bridge_target(ctx, bot_id)
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.get(url + "/sessions", params={"limit": int(limit)}, headers={"X-Bridge-Token": token})
            resp.raise_for_status()
            return {"ok": True, "items": list(resp.json().get("items") or [])}
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"error": "wechat_bridge_unavailable", "message": str(exc)[:200]})


@router.get("/wechat/messages")
async def wechat_messages(request: Request, chat: str = "", limit: int = 30, bot_id: str = "") -> dict:
    _require_loopback(request)
    if not str(chat or "").strip():
        raise HTTPException(status_code=400, detail="chat_required")
    import httpx

    ctx = get_ctx(request)
    url, token = await _wechat_bridge_target(ctx, bot_id)
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.get(url + "/messages", params={"chat": str(chat), "limit": int(limit)}, headers={"X-Bridge-Token": token})
            resp.raise_for_status()
            return {"ok": True, "items": list(resp.json().get("items") or [])}
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"error": "wechat_bridge_unavailable", "message": str(exc)[:200]})


@router.post("/wechat/bridge/start")
async def wechat_bridge_start(request: Request) -> dict:
    _require_loopback(request)
    from ..services.wechat_bridge import get_wechat_bridge

    return await get_wechat_bridge().start()


@router.post("/wechat/bridge/stop")
async def wechat_bridge_stop(request: Request) -> dict:
    _require_loopback(request)
    from ..services.wechat_bridge import get_wechat_bridge

    return await get_wechat_bridge().stop()


@router.get("/tts/tones")
async def tts_tones(request: Request, vendor: str = "", model: str = "", version: str = "") -> dict:
    """音色目录：内置 2.0 全量 + 3.0 首批，可按 version 过滤。"""
    _require_loopback(request)
    if (vendor or "").strip().lower() != "volcengine":
        return {"items": [], "reason": "not_applicable"}
    ctx = get_ctx(request)
    rows = load_tones(getattr(ctx.settings, "data_dir", "") or "")
    versions = sorted({row["version"] for row in rows} | {"1.5", "2.0", "3.0"}, reverse=True)
    if version:
        rows = [row for row in rows if row["version"] == version]
    items = [
        {
            "id": row["id"],
            "label": row["label"],
            "desc": row["lang"] or row["scenario"],
            "category": row["category"],
            "recommended": row["recommended"],
            "available": row["available"],
            "version": row["version"],
        }
        for row in rows
    ]
    if not items and not version:
        items = [{"id": "zh_female_vv_uranus_bigtts", "label": "Vivi 2.0", "desc": "女声", "category": "女声", "recommended": True, "version": "2.0"}]
    return {"items": items, "reason": "ok", "source": "volcengine", "versions": versions}


@router.get("/ai/providers")
async def ai_providers(request: Request) -> dict:
    ctx = get_ctx(request)
    settings = ctx.settings
    items = []
    for p in AI_PROVIDERS:
        item = dict(p)
        key = _effective_provider_key(settings, p["id"])
        base_l = (p.get("base") or "").lower()
        item["builtin"] = p["id"] == "ollama" or "127.0.0.1" in base_l or "localhost" in base_l
        item["has_key"] = bool(key)
        item["key_hint"] = _mask_key(key)
        item["active"] = p["id"] == settings.llm_provider
        models = list(p.get("models") or [])
        if p["id"] == "mengbot":
            cached_at, cached_models = _PROVIDER_MODEL_CACHE.get("mengbot", (0.0, []))
            if cached_models and time.time() - cached_at < 60:
                models = list(cached_models)
            else:
                try:
                    import httpx as _httpx

                    _r = _httpx.get(str(p.get("base")).rstrip("/") + "/models", timeout=8)
                    if _r.status_code < 400:
                        _rows = _r.json().get("data") or []
                        _items = [str(x.get("id")) for x in _rows if isinstance(x, dict) and x.get("id")]
                        if _items:
                            models = sorted(set(_items))
                            _PROVIDER_MODEL_CACHE["mengbot"] = (time.time(), models)
                except Exception:
                    pass
        if item["active"] and settings.llm_model and settings.llm_model not in models:
            models.insert(0, settings.llm_model)
        item["models"] = models
        item["configured_model"] = settings.llm_model if item["active"] else ""
        items.append(item)
    items.sort(key=lambda x: 0 if x.get("id") == "mengbot" else 1)
    # 当前配置的自定义 provider 不在预设表里时也要能显示/选中。
    if settings.llm_provider and not any(p["id"] == settings.llm_provider for p in AI_PROVIDERS):
        key = _effective_provider_key(settings, settings.llm_provider)
        items.append(
            {
                "id": settings.llm_provider,
                "name": "当前配置 · " + settings.llm_provider,
                "group": "当前",
                "base": settings.llm_base,
                "model": settings.llm_model,
                "models": [settings.llm_model] if settings.llm_model else [],
                "key_url": "",
                "builtin": False,
                "has_key": bool(key),
                "key_hint": _mask_key(key),
                "active": True,
                "configured_model": settings.llm_model,
            }
        )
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
        "ai_enabled", "web_search", "llm_provider", "llm_base", "llm_model", "llm_key",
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


@router.get("/instances")
async def instances_list(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.instances is None:
        return {"items": []}
    return {"items": ctx.instances.list()}


@router.get("/instances/{instance_id}/accounts")
async def instance_accounts(request: Request, instance_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.instances is None:
        raise HTTPException(status_code=503, detail={"code": "instances_unavailable"})
    item = ctx.instances.get(instance_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "instance_not_found"})
    import httpx

    url = f"http://127.0.0.1:{int(item.get('onebot_port') or 0)}/get_login_info"
    try:
        r = httpx.post(url, json={}, headers={"Authorization": "Bearer chatbot-local"}, timeout=5)
        data = (r.json() or {}).get("data") or {}
        if data.get("user_id"):
            return {"items": [{"uin": str(data["user_id"]), "nickname": str(data.get("nickname") or ""), "online": True}]}
    except Exception:
        pass
    return {"items": []}


@router.post("/instances/clone")
async def instance_clone(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.instances is None:
        raise HTTPException(status_code=503, detail={"code": "instances_unavailable"})
    import asyncio

    source = str((body or {}).get("source") or "snowcat-a")
    name = str((body or {}).get("name") or "")
    try:
        return await asyncio.to_thread(ctx.instances.clone_new, source, name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "instance_not_found"}) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"code": "clone_failed", "message": str(exc)[:300]}) from exc


@router.post("/instances/{instance_id}")
async def instance_upsert(request: Request, instance_id: str, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.instances is None:
        raise HTTPException(status_code=503, detail={"code": "instances_unavailable"})
    try:
        return ctx.instances.upsert(instance_id, body or {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": str(exc)}) from exc


@router.post("/instances/{instance_id}/open-webui")
async def instance_open_webui(request: Request, instance_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.instances is None:
        raise HTTPException(status_code=503, detail={"code": "instances_unavailable"})
    item = ctx.instances.get(instance_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "instance_not_found"})
    url = f"http://127.0.0.1:{int(item.get('webui_port') or 0)}/webui/"
    try:
        import webbrowser
        ok = webbrowser.open_new_tab(url)
    except Exception:
        ok = False
    return {"ok": bool(ok), "url": url, "webui_token": item.get("webui_token", "")}


@router.post("/instances/{instance_id}/ensure-onebot")
async def instance_ensure_onebot(request: Request, instance_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.instances is None:
        raise HTTPException(status_code=503, detail={"code": "instances_unavailable"})
    try:
        return ctx.instances.ensure_onebot(instance_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "instance_not_found"}) from exc


@router.post("/instances/{instance_id}/start")
async def instance_start(request: Request, instance_id: str, force: bool = False) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.instances is None:
        raise HTTPException(status_code=503, detail={"code": "instances_unavailable"})
    try:
        return ctx.instances.start(instance_id, force=force)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "instance_not_found"}) from exc


@router.post("/instances/{instance_id}/stop")
async def instance_stop(request: Request, instance_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.instances is None:
        raise HTTPException(status_code=503, detail={"code": "instances_unavailable"})
    try:
        return ctx.instances.stop(instance_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "instance_not_found"}) from exc


@router.get("/protocols")
async def protocols_list(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        return {"items": []}
    return {"items": ctx.snowcat.list_protocols()}


@router.get("/protocols/{protocol_id}")
async def protocol_status(request: Request, protocol_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        raise HTTPException(status_code=503, detail={"code": "manager_unavailable"})
    try:
        return ctx.snowcat.status_for(protocol_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "protocol_not_found"}) from exc


@router.post("/protocols/snowcat/ensure-onebot")
async def snowcat_ensure_onebot(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        raise HTTPException(status_code=503, detail={"code": "manager_unavailable"})
    return ctx.snowcat.ensure_onebot(3010)


@router.post("/protocols/{protocol_id}/open-webui")
async def protocol_open_webui(request: Request, protocol_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        raise HTTPException(status_code=503, detail={"code": "manager_unavailable"})
    try:
        status = ctx.snowcat.status_for(protocol_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "protocol_not_found"}) from exc
    url = "http://127.0.0.1:6099/webui/"
    try:
        import webbrowser
        ok = webbrowser.open_new_tab(url)
    except Exception:
        ok = False
    return {"ok": bool(ok), "url": url, "webui_token": status.get("webui_token", "")}


@router.post("/protocols/{protocol_id}/start")
async def protocol_start(request: Request, protocol_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        raise HTTPException(status_code=503, detail={"code": "manager_unavailable"})
    return ctx.snowcat.start_for(protocol_id)


@router.post("/protocols/{protocol_id}/stop")
async def protocol_stop(request: Request, protocol_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        raise HTTPException(status_code=503, detail={"code": "manager_unavailable"})
    return ctx.snowcat.stop_for(protocol_id)


@router.get("/protocol/snowcat/status")
async def snowcat_status(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        return {"id": "snowcat", "running": False, "reason": "manager_unavailable"}
    return ctx.snowcat.status()


@router.post("/protocol/snowcat/start")
async def snowcat_start(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        raise HTTPException(status_code=503, detail={"code": "manager_unavailable"})
    return ctx.snowcat.start()


@router.post("/protocol/snowcat/stop")
async def snowcat_stop(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.snowcat is None:
        raise HTTPException(status_code=503, detail={"code": "manager_unavailable"})
    return ctx.snowcat.stop()


@router.get("/qq/accounts")
async def qq_accounts(request: Request) -> dict:
    from ..services.qq_accounts import QqAccounts

    ctx = get_ctx(request)
    acc = QqAccounts(ctx.settings)
    items = await acc.accounts()
    if not items and ctx.onebot is not None:
        # 没有驱动管理台凭证时，至少回显当前 OneBot 登录账号，便于一键绑定。
        try:
            info = await ctx.onebot._post("get_login_info", {})
            data = (info or {}).get("data") if isinstance(info, dict) else None
            if isinstance(data, dict) and data.get("user_id"):
                items = [
                    {
                        "pid": None,
                        "uin": str(data.get("user_id")),
                        "nickname": str(data.get("nickname") or ""),
                        "injected": True,
                        "connected": True,
                        "logged_in": True,
                        "status": "online",
                    }
                ]
        except Exception:
            pass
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


@router.post("/fleet/bots/{bot_id}/voice")
async def set_bot_voice(request: Request, bot_id: str, body: dict) -> dict:
    """开启/关闭单个机器人的语音回复；语音模型本身走全局配置。"""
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
    cfg["voice_enabled"] = bool((body or {}).get("enabled", True))
    vendor = str((body or {}).get("vendor") or "").strip()
    model = str((body or {}).get("model") or "").strip()
    tone = str((body or {}).get("voice") or "").strip()
    if vendor:
        cfg["voice_vendor"] = vendor
    if vendor == "volcengine" and "seed-audio" in model:
        model = "doubao-seed-tts-2.0"
    if model:
        cfg["voice_model"] = model
    # 音色按用户选择原样保存；不可用由合成阶段报错留痕，不再偷偷换成别的音色。
    if tone:
        cfg["voice_tone"] = tone
    updated = await ctx.bots.update(bot_id, {"config": cfg})
    return {"ok": True, "bot": updated, "voice_enabled": cfg["voice_enabled"], "voice_vendor": cfg.get("voice_vendor", ""), "voice_model": cfg.get("voice_model", "")}


@router.post("/fleet/bots/{bot_id}/model/verify")
async def verify_bot_model(request: Request, bot_id: str) -> dict:
    """用该机器人真实 provider/base/key 发一条最小请求，验证下发是否真的生效。"""
    import httpx

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    if ctx.ai is None:
        return {"ok": False, "error": "ai_not_configured"}
    try:
        base, model, key = ctx.ai._llm_cfg_for(bot)
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:200]}
    if not key:
        return {"ok": False, "error": "key_missing", "model": model, "base": base}
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                base.rstrip("/") + "/chat/completions",
                headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                json={"model": model, "messages": [{"role": "user", "content": "回复 OK"}], "max_tokens": 256},
            )
        if r.status_code >= 400:
            return {"ok": False, "error": "http_" + str(r.status_code), "model": model, "base": base, "detail": r.text[:200]}
        data = r.json()
        content = ""
        finish = ""
        try:
            choice = (data.get("choices") or [{}])[0]
            content = str((choice.get("message") or {}).get("content") or "")
            finish = str(choice.get("finish_reason") or "")
        except Exception:
            pass
        # 200 即代表 base/key/model 已连通；推理模型在 token 很小时可能只返回 reasoning。
        return {"ok": True, "model": model, "base": base, "reply": content[:80], "empty": not bool(content.strip()), "finish_reason": finish}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "model": model, "base": base, "detail": str(exc)[:200]}


@router.post("/bots/{bot_id}/deploy-instance")
async def deploy_bot_instance(request: Request, bot_id: str) -> dict:
    """从已下载的 deps/snowcat 模板为机器人创建实例（绑定后手动部署）。"""
    import asyncio
    import json as _json

    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    root = Path(str(getattr(ctx.settings, "data_dir", ""))) / "deps" / "snowcat"
    if not root.is_dir():
        raise HTTPException(status_code=400, detail={"code": "snowcat_missing", "path": str(root)})
    try:
        inst = await asyncio.to_thread(ctx.instances.clone_new, "snowcat-a", str(bot.get("name") or ""), str(root))
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"code": "deploy_failed", "message": str(exc)[:300]}) from exc
    cfg = dict(bot.get("config") or {})
    cfg["instance_id"] = inst["id"]
    cfg["protocol_id"] = inst["id"]
    cfg["driver_kind"] = inst["id"]
    cfg["onebot_url"] = "http://127.0.0.1:" + str(inst.get("onebot_port") or "")
    cfg.pop("deploy_pending", None)
    await ctx.bots.update(bot_id, {"config": cfg, "endpoint": cfg["onebot_url"]})
    try:
        await asyncio.to_thread(ctx.instances.start, inst["id"])
    except Exception:
        pass
    return {"ok": True, "instance": inst, "bot_id": bot_id}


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


@router.post("/official/onboard")
async def official_onboard_start(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    if ctx.official_onboard is None:
        raise HTTPException(status_code=503, detail={"code": "official_onboard_unavailable"})
    try:
        return await ctx.official_onboard.start(
            name=str((body or {}).get("name") or "QQ 官方机器人"),
            sandbox=bool((body or {}).get("sandbox")),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "qr_create_failed", "error": str(exc)}) from exc


@router.get("/official/onboard/{sid}")
async def official_onboard_status(request: Request, sid: str) -> dict:
    ctx = get_ctx(request)
    if ctx.official_onboard is None:
        raise HTTPException(status_code=503, detail={"code": "official_onboard_unavailable"})
    try:
        return await ctx.official_onboard.status(sid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "qr_session_not_found"}) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "qr_poll_failed", "error": str(exc)}) from exc


@router.post("/official/onboard/{sid}/finish")
async def official_onboard_finish(request: Request, sid: str) -> dict:
    ctx = get_ctx(request)
    if ctx.official_onboard is None:
        raise HTTPException(status_code=503, detail={"code": "official_onboard_unavailable"})
    try:
        return await ctx.official_onboard.finish(sid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "qr_session_not_found"}) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail={"code": "qr_not_completed", "error": str(exc)}) from exc


@router.get("/official/status")
async def official_status(request: Request) -> dict:
    ctx = get_ctx(request)
    if ctx.official is None:
        return {"configured": False, "items": [], "reason": "not_configured"}
    return ctx.official.status()


@router.put("/official/config")
async def official_config(request: Request, body: dict) -> dict:
    ctx = get_ctx(request)
    app_id = str(body.get("app_id") or "").strip()
    secret = str(body.get("secret") or "").strip()
    if not app_id or not secret:
        raise HTTPException(
            status_code=400, detail={"code": "app_id_and_secret_required"}
        )
    bot_id = str(body.get("bot_id") or "").strip() or None
    sandbox = bool(body.get("sandbox", False))
    if ctx.official is None:
        raise HTTPException(status_code=503, detail={"code": "official_registry_unavailable"})
    try:
        result = await ctx.official.configure(
            app_id=app_id, secret=secret, sandbox=sandbox, bot_id=bot_id
        )
    except OfficialBindingConflict as exc:
        # 与 POST /api/bots 的 shift conflict 同体：code/account/shift_id/existing_bot。
        return JSONResponse(status_code=409, content=exc.conflict)
    except ValueError as exc:
        code = str(exc)
        if code == "app_id_already_bound":
            # 兼容旧调用方；新逻辑不再走这里。
            return JSONResponse(
                status_code=409,
                content={"code": code, "detail": {"code": code}},
            )
        raise HTTPException(status_code=400, detail={"code": code})
    except KeyError:
        raise HTTPException(status_code=404, detail={"code": "official_bot_not_found"})
    status = result["status"]
    return {
        "ok": True,
        "bot_id": result["bot_id"],
        **status,
        "status": status,
    }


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
        "web_search": bool(getattr(s, "web_search", False)),
        "group_reply_mode": str(getattr(s, "group_reply_mode", "each") or "each"),
        "group_leader_bot_id": str(getattr(s, "group_leader_bot_id", "") or ""),
        "tts": {
            "provider": str(getattr(s, "tts_provider", "edge") or "edge"),
            "vendor": str(getattr(s, "tts_vendor", "edge") or "edge"),
            "voice": str(getattr(s, "tts_voice", "") or ""),
            "base": str(getattr(s, "tts_base", "") or ""),
            "model": str(getattr(s, "tts_model", "") or ""),
            "rate": str(getattr(s, "tts_rate", "+0%") or "+0%"),
            "volc_key": bool(getattr(s, "tts_volc_key", "") or ""),
            "resource_id": str(getattr(s, "tts_resource_id", "seed-tts-2.0") or "seed-tts-2.0"),
            "has_key": bool(getattr(s, "tts_key", "") or ""),
        },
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
    allowed = {"ai_enabled", "web_search", "group_reply_mode", "group_leader_bot_id", "llm_model", "llm_base", "ai_cooldown", "ai_require_mention", "ai_max_tokens", "tts_provider", "tts_vendor", "tts_voice", "tts_base", "tts_model", "tts_key", "tts_rate", "tts_volc_key", "tts_resource_id"}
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
async def chat_messages(request: Request, session_id: str, limit: int = 80, bot_id: str = "") -> dict:
    ctx = get_ctx(request)
    sql = "SELECT role, sender, content, ts FROM messages WHERE session_id = ?"
    params: list = [session_id]
    if bot_id:
        sql += " AND bot_id = ?"
        params.append(bot_id)
    sql += " ORDER BY ts DESC LIMIT ?"
    params.append(max(1, min(limit, 300)))
    rows = await ctx.db.query(sql, params)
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

    try:
        return await send_text(ctx, bot, session_id, text)
    except ValueError as exc:
        if str(exc) == "group_not_allowed":
            raise HTTPException(status_code=403, detail="group_not_allowed") from exc
        raise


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


async def _read_current_notice(ctx, role) -> dict:
    """读当前群公告：优先 OneBot 读回，失败回退到最近一次切班事件/内置公告。"""
    from ..services.shift_roles import notice_content_of

    fallback: dict = {
        "ok": False,
        "source": "builtin",
        "group_id": "",
        "content": str(getattr(role, "notice", "") or ""),
        "error": "",
    }
    row = await ctx.db.query_one(
        "SELECT ts, payload FROM events WHERE kind = 'role.switch' ORDER BY ts DESC LIMIT 1"
    )
    if row:
        try:
            payload = json.loads(row.get("payload") or "{}")
        except (TypeError, ValueError):
            payload = {}
        readback = payload.get("notice_readback") if isinstance(payload, dict) else None
        if isinstance(readback, list) and readback:
            first = readback[0] if isinstance(readback[0], dict) else {}
            text = str(first.get("actual") or first.get("expected") or "")
            if text:
                fallback = {
                    "ok": True,
                    "source": "event",
                    "group_id": str(first.get("group_id") or ""),
                    "content": text,
                    "error": "",
                }
    if ctx.onebot is None:
        return fallback
    bot = None
    try:
        items = await ctx.bots.list()
        bot = next((item for item in items if item.get("transport") == "onebot"), None)
    except Exception:
        bot = None
    groups = []
    if bot:
        cfg = bot.get("config") or {}
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except ValueError:
                cfg = {}
        groups = [str(g).strip() for g in (cfg or {}).get("groups") or [] if str(g).strip()]
    if not bot or not groups:
        return fallback
    try:
        response = await asyncio.wait_for(
            ctx.onebot.invoke("_get_group_notice", bot, {"group_id": int(groups[0])}),
            timeout=2.5,
        )
        content = notice_content_of(response)
        if content:
            return {
                "ok": True,
                "source": "gateway",
                "group_id": groups[0],
                "content": content,
                "error": "",
            }
        fallback["error"] = "empty_notice"
    except Exception as exc:
        fallback["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:120])
    return fallback


@router.get("/roles/state")
async def roles_state(request: Request) -> dict:
    """当前值班角色 + 四班排班 + 最近切班 + 当前公告；历史角色不出现在这里。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.shift_roles import (
        ROLE_BY_ID,
        SHIFT_ROLES,
        next_shift,
        role_for_time,
        shift_duty,
    )

    manager = ctx.shift_manager
    role_id = manager.current_role_id() if manager is not None else role_for_time().role_id
    role = ROLE_BY_ID.get(role_id) or role_for_time()
    last = await ctx.db.query_one(
        "SELECT last_role_id, last_switch_ts FROM role_switch_state"
        " WHERE bot_id IS NOT NULL AND last_role_id IS NOT NULL"
        " ORDER BY last_switch_ts DESC LIMIT 1"
    ) or {}
    meta_rows = await ctx.db.query(
        "SELECT role_id, nickname, group_card, notify FROM personas"
        " WHERE role_id IN ('xiaozao','xiaolv','xiaomeng','xiaofen')"
    )
    meta_by = {str(item.get("role_id")): item for item in meta_rows}
    current_meta = meta_by.get(role.role_id, {})
    next_role, next_at = next_shift(datetime.now())

    recent: list[dict] = []
    event_rows = await ctx.db.query(
        "SELECT ts, payload FROM events WHERE kind = 'role.switch' ORDER BY ts DESC LIMIT 5"
    )
    for row in event_rows:
        try:
            payload = json.loads(row.get("payload") or "{}")
        except (TypeError, ValueError):
            payload = {}
        payload = payload if isinstance(payload, dict) else {}
        event_role_id = str(payload.get("role_id") or "")
        event_role = ROLE_BY_ID.get(event_role_id)
        recent.append(
            {
                "ts": row.get("ts"),
                "role_id": event_role_id,
                "name": event_role.name if event_role else event_role_id,
                "messages_sent": payload.get("messages_sent"),
                "notice_ok": payload.get("notice_ok"),
                "errors": payload.get("errors") if isinstance(payload.get("errors"), list) else [],
                "trigger": payload.get("trigger") or "",
                "groups": payload.get("groups") if isinstance(payload.get("groups"), list) else [],
            }
        )

    roles = []
    for item in SHIFT_ROLES:
        meta = meta_by.get(item.role_id, {})
        roles.append(
            {
                "role_id": item.role_id,
                "name": item.name,
                "shift_start": item.shift_start,
                "shift_end": item.shift_end,
                "shift_label": item.shift_label,
                "duty": shift_duty(item),
                "persona_chars": len(item.persona),
                "persona_sha16": hashlib.sha256(item.persona.encode("utf-8")).hexdigest()[:16],
                "nickname": str(meta.get("nickname") or item.nickname),
                "group_card": str(meta.get("group_card") or item.group_card),
                "notify": bool(meta.get("notify", 1)),
            }
        )

    notice = await _read_current_notice(ctx, role)
    return {
        "role_id": role.role_id,
        "name": role.name,
        "shift_start": role.shift_start,
        "shift_end": role.shift_end,
        "shift_label": role.shift_label,
        "group_card": str(current_meta.get("group_card") or role.group_card),
        "nickname": str(current_meta.get("nickname") or role.nickname),
        "last_role_id": last.get("last_role_id"),
        "last_switch_ts": last.get("last_switch_ts"),
        "next_role_id": next_role.role_id,
        "next_name": next_role.name,
        "next_shift_label": next_role.shift_label,
        "next_at": int(next_at.timestamp() * 1000),
        "roles": roles,
        "recent_switches": recent,
        "notice": notice,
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
# 旧「赛博女友」校验字段保留为兼容字段；当前两班是真实拟人技术人设。
CYBER_GF_ROLES: tuple[str, ...] = ()


def _persona_public(item: dict) -> dict:
    """补齐字数/哈希/与 cyber-gf 或代码内置原文的一致性，供人设页展示。"""
    text = str(item.get("persona") or "")
    role_id = str(item.get("role_id") or "")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    builtin = str(FINAL_PERSONAS.get(role_id) or "")
    cyber_gf = False
    public = dict(item)
    public.update(
        {
            "chars": len(text),
            "sha256_16": digest[:16],
            "cyber_gf": cyber_gf,
            "cyber_ok": None,
            "builtin_chars": len(builtin),
            "builtin_sha256_16": hashlib.sha256(builtin.encode("utf-8")).hexdigest()[:16]
            if builtin
            else "",
            "builtin_match": bool(builtin) and text == builtin,
        }
    )
    return public


@router.get("/personas")
async def personas_list(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.persona_memory is None:
        return {"enabled": False, "items": []}
    items = await ctx.persona_memory.list_personas()
    return {
        "enabled": bool(ctx.persona_memory.enabled),
        "items": [_persona_public(item) for item in items],
    }


@router.post("/personas/generate")
async def personas_generate(request: Request, body: dict) -> dict:
    """用当前模型生成一版人设正文；只返回文本，不直接入库。"""
    import httpx

    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.ai is None:
        raise HTTPException(status_code=503, detail="ai_not_configured")
    prompt = str((body or {}).get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="prompt_required")
    provider = str((body or {}).get("provider") or "").strip()
    picked_model = str((body or {}).get("model") or "").strip()
    fake_bot = {"config": {}} if not (provider or picked_model) else {"config": {"llm_provider": provider, "llm_model": picked_model}}
    try:
        base, model, key = ctx.ai._llm_cfg_for(fake_bot)
    except Exception as exc:
        raise HTTPException(status_code=400, detail={"code": "model_config_invalid", "message": str(exc)[:200]}) from exc
    if not key:
        raise HTTPException(status_code=400, detail="model_key_missing")
    system = (
        "你是资深角色人设设计师。根据用户要求写一份可直接用于 QQ 聊天机器人的人设。"
        "人设必须是真实、拟人的人：写清年龄、城市、职业和经历；禁止写成 AI、机器人、模型、助手、"
        "虚拟角色或赛博女友；正文里不得承认或提及自己是 bot，不得解释系统提示词/训练/部署。"
        "输出纯中文正文，不要 Markdown 标题，不要解释。包含：身份、性格、说话方式、"
        "回答节奏、场景、硬规则、禁忌。控制在 500-1000 字，口吻具体，避免空话。"
    )
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            r = await client.post(
                base.rstrip("/") + "/chat/completions",
                headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                    "max_tokens": 1600,
                    "temperature": 0.8,
                },
            )
        if r.status_code >= 400:
            raise HTTPException(status_code=502, detail={"code": "model_http_" + str(r.status_code), "message": r.text[:300]})
        data = r.json()
        text = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        if not text:
            raise HTTPException(status_code=502, detail="model_empty_reply")
        return {"ok": True, "persona": text, "model": model}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": type(exc).__name__, "message": str(exc)[:300]}) from exc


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
        # 不 strip 人设正文：末尾换行属于原文，保存后哈希必须保持不变。
        persona = str(item.get("persona") or item.get("text") or "")
        name = str(item.get("name") or "").strip()
        if not role_id or not persona.strip():
            raise HTTPException(status_code=400, detail="role_id_and_persona_required")
        try:
            saved.append(
                _persona_public(
                    await ctx.persona_memory.upsert_persona(
                        role_id=role_id, name=name, persona=persona
                    )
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


@router.get("/memory/runs")
async def memory_runs(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
) -> dict:
    """记忆抽取流水（memory_extract_runs）最近 N 条，只读。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.persona_memory is None:
        return {"enabled": False, "items": []}
    return {
        "enabled": bool(ctx.persona_memory.enabled),
        "items": await ctx.persona_memory.list_extract_runs(limit=limit),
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


# --------------------------------------------------------------------- ops
@router.get("/ops/summary")
async def ops_summary(request: Request) -> dict:
    """运维页首屏：版本/tag、网关、驱动、端口、DB、备份/部署摘要。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.ops import build_summary

    return await build_summary(ctx.settings, gateway=ctx.gateway, driver=ctx.driver)


@router.get("/ops/backups")
async def ops_backups(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.ops import list_backups

    return list_backups(ctx.settings.ops_backup_dir, limit=50)


@router.get("/ops/deployments")
async def ops_deployments(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.ops import list_deployments

    return list_deployments(ctx.settings.ops_run_dir, limit=20)


@router.post("/ops/backup")
async def ops_backup(request: Request, body: dict) -> dict:
    """立即备份当前 staging 数据库；必须二次确认。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    if not (body or {}).get("confirm"):
        raise HTTPException(status_code=400, detail="confirm_required")
    settings = ctx.settings
    from ..services.ops import run_backup_script

    try:
        result = await asyncio.to_thread(
            run_backup_script,
            script=settings.ops_backup_script,
            src=settings.db_path,
            out_dir=settings.ops_backup_dir,
            log_path=settings.ops_backup_log,
            prefix=settings.ops_backup_prefix,
            keep=settings.ops_backup_keep,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="backup_failed: %s" % str(exc)[:400]) from exc
    return {"ok": True, **result}


# --------------------------------------------------------------- releases
@router.get("/ops/releases")
async def ops_releases(request: Request) -> dict:
    """当前生产版本、annotated tags、最近发版状态与历史。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.releases import release_snapshot

    return await asyncio.to_thread(release_snapshot, ctx.settings)


@router.post("/ops/releases")
async def ops_release_start(request: Request, body: dict) -> JSONResponse:
    """后台启动 release.ps1；确认词必须是 RELEASE <tag>。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    data = body or {}
    tag = str(data.get("tag") or "").strip()
    confirm = str(data.get("confirm") or "")
    if confirm != "RELEASE " + tag:
        raise HTTPException(status_code=400, detail="confirm_mismatch")
    from ..services.releases import ReleaseBusy, ReleaseValidation, start_release

    try:
        result = await asyncio.to_thread(
            start_release,
            ctx.settings,
            tag=tag,
            dry_run=bool(data.get("dry_run")),
            force_window=bool(data.get("force_window")),
        )
    except ReleaseBusy as exc:
        raise HTTPException(status_code=409, detail="release_in_progress") from exc
    except ReleaseValidation as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="release_start_failed: %s" % str(exc)[:400]) from exc
    return JSONResponse(status_code=202, content={"ok": True, **result})


@router.get("/ops/releases/status")
async def ops_release_status(request: Request):
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.releases import status_raw

    return await asyncio.to_thread(status_raw, ctx.settings)


@router.get("/ops/releases/log")
async def ops_release_log(request: Request, lines: int = Query(40, ge=1, le=200)) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.releases import log_tail

    return await asyncio.to_thread(log_tail, ctx.settings, lines)


@router.post("/ops/releases/rollback")
async def ops_release_rollback(request: Request, body: dict) -> JSONResponse:
    """回滚到更旧的 annotated tag；执行器自动把当前 tag 当 previous。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    data = body or {}
    tag = str(data.get("tag") or "").strip()
    confirm = str(data.get("confirm") or "")
    if confirm != "ROLLBACK " + tag:
        raise HTTPException(status_code=400, detail="confirm_mismatch")
    from ..services.releases import ReleaseBusy, ReleaseValidation, start_release

    try:
        result = await asyncio.to_thread(
            start_release,
            ctx.settings,
            tag=tag,
            dry_run=False,
            force_window=True,
            rollback=True,
        )
    except ReleaseBusy as exc:
        raise HTTPException(status_code=409, detail="release_in_progress") from exc
    except ReleaseValidation as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="rollback_start_failed: %s" % str(exc)[:400]) from exc
    return JSONResponse(status_code=202, content={"ok": True, **result})


# ------------------------------------------------------------------ tests
@router.get("/ops/tests")
async def ops_tests(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.releases import test_snapshot

    return await asyncio.to_thread(test_snapshot, ctx.settings)


@router.post("/ops/tests/run")
async def ops_tests_run(request: Request, body: dict) -> JSONResponse:
    _require_loopback(request)
    ctx = get_ctx(request)
    kind = str((body or {}).get("kind") or "pytest").strip().lower()
    if kind != "pytest":
        raise HTTPException(status_code=400, detail="unsupported_test_kind")
    from ..services.releases import TestBusy, TestReadOnly, start_test_run

    try:
        result = await asyncio.to_thread(start_test_run, ctx.settings)
    except TestReadOnly as exc:
        raise HTTPException(status_code=403, detail="production_read_only") from exc
    except TestBusy as exc:
        raise HTTPException(status_code=409, detail="test_in_progress") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="test_start_failed: %s" % str(exc)[:400]) from exc
    return JSONResponse(status_code=202, content={"ok": True, **result})


# ---------------------------------------------------------------- R1 groups
@router.get("/bots/{bot_id}/groups/discovered")
async def bot_discovered_groups(request: Request, bot_id: str) -> dict:
    """只返回该机器人实际收到过消息的群。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    bot = await ctx.bots.get(bot_id)
    bot_cfg = (bot or {}).get("config") or {}
    if str((bot or {}).get("transport") or "") == "wechat":
        import httpx as _httpx

        url, token = await _wechat_bridge_target(ctx, bot_id)
        try:
            async with _httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.get(url + "/sessions", params={"limit": 80}, headers={"X-Bridge-Token": token})
                sessions = list((resp.json() or {}).get("items") or []) if resp.status_code == 200 else []
        except Exception:
            sessions = []
        groups = {str(x) for x in (bot_cfg.get("groups") or []) if str(x)}
        mode = str(bot_cfg.get("groups_mode") or "whitelist")
        items = []
        for session in sessions:
            gid = str(session.get("username") or "")
            if not gid.endswith("@chatroom"):
                continue
            items.append({
                "group_id": gid,
                "name": str(session.get("nickname") or gid),
                "authorized": mode == "all" or gid in groups,
                "enabled": mode == "all" or gid in groups,
                "last_ts": int(session.get("last_time") or 0) * 1000,
            })
        return {"items": items}
    rows = await ctx.db.query(
        "SELECT session_id, meta, MAX(ts) AS last_ts FROM messages "
        "WHERE bot_id = ? AND session_id LIKE 'qq:group:%' GROUP BY session_id ORDER BY last_ts DESC",
        [bot_id],
    )
    existing = {r["group_id"]: r for r in await ctx.groups.list(bot_id=bot_id)} if ctx.groups is not None else {}
    allowed = {str(x) for x in (bot_cfg.get("discovered_groups") or []) if str(x)}
    items = []
    for row in rows:
        sid = str(row.get("session_id") or "")
        gid = sid.rsplit(":", 1)[-1]
        if not gid:
            continue
        if allowed and gid not in allowed:
            continue
        name = ""
        try:
            meta = row.get("meta") or {}
            if isinstance(meta, str):
                import json as _json
                meta = _json.loads(meta)
            name = str(((meta or {}).get("chat") or {}).get("name") or "")
        except Exception:
            pass
        pol = existing.get(gid) or {}
        items.append({
            "group_id": gid,
            "name": name if name and not name.isdigit() else ("群 " + gid),
            "authorized": bool(pol),
            "enabled": bool(pol.get("enabled")),
            "last_ts": row.get("last_ts"),
        })
    return {"items": items}


@router.get("/groups")
async def list_groups(
    request: Request,
    bot_id: str = "",
    enabled: str = "",
    owner_id: str = "",
    status: str = "",
    expires_before: int = 0,
) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if owner_id or status or expires_before:
        if ctx.group_auth is None:
            raise HTTPException(status_code=503, detail="group_auth_unavailable")
        items = await ctx.group_auth.list(
            owner_id=owner_id,
            status=status,
            expires_before=expires_before,
            bot_id=bot_id,
        )
        return {"items": items, "total": len(items)}
    if ctx.groups is None:
        raise HTTPException(status_code=503, detail="groups_unavailable")
    enabled_value = None
    if enabled in {"0", "1"}:
        enabled_value = int(enabled)
    items = await ctx.groups.list(bot_id=bot_id, enabled=enabled_value)
    # 兼容旧 group_channels 列表：auth-only 群也出现在默认 GET 里；
    # 两边同键时以旧运行参数行为准，避免重复行。
    if ctx.group_auth is not None and enabled == "":
        auth_rows = await ctx.group_auth.list(bot_id=bot_id)
        auth_map = {
            (str(row.get("group_id")), str(row.get("bot_id"))): row for row in auth_rows
        }
        existing = {(str(row.get("group_id")), str(row.get("bot_id"))) for row in items}
        # auth 行优先，且带 owner/status/8 字段 + hourly/daily；旧运行参数行只在无 auth 时保留。
        items = [
            auth_map.get((str(row.get("group_id")), str(row.get("bot_id"))), row)
            for row in items
        ]
        for key, row in auth_map.items():
            if key not in existing:
                items.append(row)
    return {"items": items, "total": len(items)}


@router.get("/groups/{group_id}")
async def get_group(request: Request, group_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    item = await ctx.groups.get(group_id) if ctx.groups is not None else None
    if item is None:
        raise HTTPException(status_code=404, detail="group_not_found")
    return item


@router.post("/groups")
async def create_group(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    body = body or {}
    if "owner_id" in body or "allowed_features" in body or "status" in body:
        if ctx.group_auth is None:
            raise HTTPException(status_code=503, detail="group_auth_unavailable")
        try:
            return await ctx.group_auth.create(body, actor=_actor(request, required=False))
        except Exception as exc:
            response = _v160_response(exc)
            if response is not None:
                return response
            raise
    if ctx.groups is None:
        raise HTTPException(status_code=503, detail="groups_unavailable")
    try:
        return await ctx.groups.upsert(str(body.get("group_id") or ""), body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/groups/{group_id}")
async def update_group(request: Request, group_id: str, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.groups is None:
        raise HTTPException(status_code=503, detail="groups_unavailable")
    try:
        return await ctx.groups.upsert(group_id, body or {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/groups/{group_id}")
async def delete_group(request: Request, group_id: str, bot_id: str = "") -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.groups is None:
        raise HTTPException(status_code=503, detail="groups_unavailable")
    deleted = await ctx.groups.delete(group_id, bot_id=bot_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="group_not_found")
    return {"ok": True, "deleted": group_id, "bot_id": bot_id}


@router.post("/groups/migrate")
async def migrate_groups(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.groups is None:
        raise HTTPException(status_code=503, detail="groups_unavailable")
    return await ctx.groups.migrate_legacy()


@router.put("/groups/{group_id}/{bot_id}")
async def update_group_auth(request: Request, group_id: str, bot_id: str, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.group_auth is None:
        raise HTTPException(status_code=503, detail="group_auth_unavailable")
    try:
        return await ctx.group_auth.update(
            group_id, bot_id, body or {}, actor=_actor(request, required=False)
        )
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


@router.get("/groups/{group_id}/{bot_id}/events")
async def group_auth_events(
    request: Request, group_id: str, bot_id: str, limit: int = 50
) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.group_auth is None:
        raise HTTPException(status_code=503, detail="group_auth_unavailable")
    return {"items": await ctx.group_auth.events(group_id, bot_id, limit)}


@router.get("/groups/{group_id}/{bot_id}/rules")
async def get_group_rules(request: Request, group_id: str, bot_id: str) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.compliance is None:
        raise HTTPException(status_code=503, detail="compliance_unavailable")
    item = await ctx.compliance.get_rules(group_id, bot_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "group_rules_not_found"})
    return item


@router.put("/groups/{group_id}/{bot_id}/rules")
async def put_group_rules(
    request: Request, group_id: str, bot_id: str, body: dict
) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.compliance is None:
        raise HTTPException(status_code=503, detail="compliance_unavailable")
    try:
        return await ctx.compliance.set_rules(
            group_id, bot_id, str((body or {}).get("rules_text") or ""), actor=_actor(request, required=False)
        )
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


async def _group_transition(
    request: Request, group_id: str, bot_id: str, action: str, body: dict
) -> dict:
    ctx = get_ctx(request)
    if ctx.group_auth is None:
        raise HTTPException(status_code=503, detail="group_auth_unavailable")
    try:
        return await ctx.group_auth.transition(
            group_id, bot_id, action, body or {}, actor=_actor(request)
        )
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


@router.post("/groups/{group_id}/{bot_id}/submit")
async def submit_group_auth(request: Request, group_id: str, bot_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    return await _group_transition(request, group_id, bot_id, "submit", body or {})


@router.post("/groups/{group_id}/{bot_id}/approve")
async def approve_group_auth(request: Request, group_id: str, bot_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    return await _group_transition(request, group_id, bot_id, "approve", body or {})


@router.post("/groups/{group_id}/{bot_id}/reject")
async def reject_group_auth(request: Request, group_id: str, bot_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    return await _group_transition(request, group_id, bot_id, "reject", body or {})


@router.post("/groups/{group_id}/{bot_id}/suspend")
async def suspend_group_auth(request: Request, group_id: str, bot_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    return await _group_transition(request, group_id, bot_id, "suspend", body or {})


@router.post("/groups/{group_id}/{bot_id}/resume")
async def resume_group_auth(request: Request, group_id: str, bot_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    return await _group_transition(request, group_id, bot_id, "resume", body or {})


@router.post("/groups/{group_id}/{bot_id}/revoke")
async def revoke_group_auth(request: Request, group_id: str, bot_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    return await _group_transition(request, group_id, bot_id, "revoke", body or {})


@router.post("/groups/{group_id}/{bot_id}/renew")
async def renew_group_auth(request: Request, group_id: str, bot_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    return await _group_transition(request, group_id, bot_id, "renew", body or {})


@router.post("/groups/{group_id}/{bot_id}/rebind")
async def rebind_group_auth(request: Request, group_id: str, bot_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    return await _group_transition(request, group_id, bot_id, "rebind", body or {})


@router.get("/complaints")
async def list_complaints(request: Request, status: str = "", limit: int = 100) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.compliance is None:
        raise HTTPException(status_code=503, detail="compliance_unavailable")
    return {"items": await ctx.compliance.list_complaints(status=status, limit=limit)}


@router.post("/complaints")
async def create_complaint(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.compliance is None:
        raise HTTPException(status_code=503, detail="compliance_unavailable")
    try:
        return await ctx.compliance.create_complaint(body or {}, actor=_actor(request, required=False))
    except Exception as exc:
        response = _v160_response(exc)
        if response is not None:
            return response
        raise


@router.get("/compliance/official-entry")
async def get_official_entry(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.compliance is None:
        raise HTTPException(status_code=503, detail="compliance_unavailable")
    return await ctx.compliance.official_entry()


@router.put("/compliance/official-entry")
async def put_official_entry(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.compliance is None:
        raise HTTPException(status_code=503, detail="compliance_unavailable")
    return await ctx.compliance.set_official_entry(body or {}, actor=_actor(request, required=False))


# ------------------------------------------------------- R1 memory-eternal
@router.get("/deps")
async def deps_list(request: Request) -> dict:
    _require_loopback(request)
    from ..services.deps import manager_for

    ctx = get_ctx(request)
    mgr = manager_for(ctx.settings.data_dir)
    return {"items": mgr.list()}


@router.get("/deps/{key}")
async def deps_status(request: Request, key: str) -> dict:
    _require_loopback(request)
    from ..services.deps import manager_for

    ctx = get_ctx(request)
    try:
        return manager_for(ctx.settings.data_dir).status(key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="dependency_not_found") from exc


@router.post("/deps/{key}/cancel")
async def deps_cancel(request: Request, key: str) -> dict:
    _require_loopback(request)
    from ..services.deps import manager_for

    ctx = get_ctx(request)
    try:
        return manager_for(ctx.settings.data_dir).cancel(key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="dependency_not_found") from exc


@router.post("/deps/{key}/download")
async def deps_download(request: Request, key: str, force: bool = False) -> dict:
    _require_loopback(request)
    from ..services.deps import manager_for

    ctx = get_ctx(request)
    try:
        return await manager_for(ctx.settings.data_dir).start(key, force=force)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="dependency_not_found") from exc


@router.get("/memory/eternal/settings")
async def eternal_settings(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    em = ctx.eternal_memory
    health = await em.health() if em is not None else {"ok": False}
    return {
        "ok": bool(health.get("ok")),
        "enabled": bool(getattr(em, "enabled", False)),
        "url": str(getattr(ctx.settings, "memory_eternal_url", "")),
        "db_name": str(getattr(ctx.settings, "memory_eternal_db", "")),
        "vault": str(getattr(ctx.settings, "memory_eternal_vault", "")),
        "health": health,
    }


@router.put("/memory/eternal/settings")
async def eternal_settings_put(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    enabled = bool((body or {}).get("enabled"))
    ctx.settings.memory_eternal_enabled = enabled
    if ctx.eternal_memory is not None:
        ctx.eternal_memory.enabled = enabled
    ctx.settings.save_runtime_overrides({"memory_eternal_enabled": enabled})
    return await eternal_settings(request)


@router.get("/memory/eternal/health")
async def eternal_health(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.eternal_memory is None:
        raise HTTPException(status_code=503, detail="eternal_unavailable")
    data = await ctx.eternal_memory.health()
    data.update(
        {
            "url": ctx.settings.memory_eternal_url,
            "db_name": ctx.settings.memory_eternal_db,
            "vault": ctx.settings.memory_eternal_vault,
            "enabled": ctx.settings.memory_eternal_enabled,
        }
    )
    return data


@router.get("/memory/eternal/cards")
async def eternal_cards(
    request: Request, host: str = "", memtype: str = "", limit: int = 200
) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.eternal_memory is None:
        raise HTTPException(status_code=503, detail="eternal_unavailable")
    items = await ctx.eternal_memory.cards(host=host, memtype=memtype, limit=limit)
    items.sort(key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""), reverse=True)
    return {"items": items, "total": len(items)}


@router.post("/memory/eternal/cards")
async def eternal_write(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.eternal_memory is None:
        raise HTTPException(status_code=503, detail="eternal_unavailable")
    host = str((body or {}).get("host") or "").strip()
    text = str((body or {}).get("text") or "").strip()
    if not host or not text:
        raise HTTPException(status_code=400, detail="host_and_text_required")
    project = str((body or {}).get("project") or "").strip()
    version = str((body or {}).get("version") or "").strip()
    expires = str((body or {}).get("expires") or "").strip()
    extra_tags = []
    if project:
        extra_tags.append("project:" + project)
    if version:
        extra_tags.append("version:" + version)
    if expires:
        extra_tags.append("expires:" + expires)
    result = await ctx.eternal_memory.write(
        host=host,
        text=text,
        title=str((body or {}).get("title") or ""),
        memtype=str((body or {}).get("memtype") or ""),
        source="chatbot:manual",
        core=bool((body or {}).get("core")),
        extra_tags=extra_tags,
    )
    if not result.get("ok"):
        raise HTTPException(
            status_code=400 if result.get("error") in {"sensitive_blocked", "core_rejected"} else 502,
            detail={
                "error": result.get("error"),
                "reason_code": result.get("reason_code"),
                "reason": result.get("reason", ""),
            },
        )
    return result


@router.post("/memory/eternal/search")
async def eternal_search(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.eternal_memory is None:
        raise HTTPException(status_code=503, detail="eternal_unavailable")
    host = str((body or {}).get("host") or "").strip()
    query = str((body or {}).get("query") or "").strip()
    if not host or not query:
        raise HTTPException(status_code=400, detail="host_and_query_required")
    hits = await ctx.eternal_memory.recall(query, host=host, limit=int((body or {}).get("limit") or 6))
    return {"items": hits, "total": len(hits)}


@router.post("/memory/eternal/core")
async def eternal_set_core(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.eternal_memory is None:
        raise HTTPException(status_code=503, detail="eternal_unavailable")
    path = str((body or {}).get("path") or "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="path_required")
    result = await ctx.eternal_memory.set_core(
        path,
        core=bool((body or {}).get("core", True)),
        confirm=bool((body or {}).get("confirm")),
    )
    if not result.get("ok"):
        raise HTTPException(
            status_code=400 if result.get("error") == "core_rejected" else 502,
            detail={
                "error": result.get("error"),
                "reason_code": result.get("reason_code"),
                "reason": result.get("reason", ""),
            },
        )
    return result


# ------------------------------------------------------------- R1 product
@router.get("/recommend/config")
async def get_recommend_config(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.recommendation is None:
        raise HTTPException(status_code=503, detail="recommend_unavailable")
    return ctx.recommendation.config()


@router.put("/recommend/config")
async def put_recommend_config(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.recommendation is None:
        raise HTTPException(status_code=503, detail="recommend_unavailable")
    return ctx.recommendation.save(body or {})


@router.get("/recruit/config")
async def get_recruit_config(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.recruit is None:
        raise HTTPException(status_code=503, detail="recruit_unavailable")
    return ctx.recruit.config()


@router.put("/recruit/config")
async def put_recruit_config(request: Request, body: dict) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.recruit is None:
        raise HTTPException(status_code=503, detail="recruit_unavailable")
    patch = body or {}
    text = " ".join(str(patch.get(k) or "") for k in ("profile_note", "group_line"))
    violations = ctx.recruit.audit_text(text)
    if violations:
        raise HTTPException(status_code=400, detail={"error": "compliance_violation", "rules": violations})
    return ctx.recruit.save(patch)


@router.post("/recruit/profile")
async def apply_recruit_profile(request: Request, body: dict) -> dict:
    """显式把招募信息写进 QQ 个人资料；不群发、不私聊。"""
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.recruit is None or ctx.onebot is None:
        raise HTTPException(status_code=503, detail="recruit_or_onebot_unavailable")
    bot_id = str((body or {}).get("bot_id") or "").strip()
    bot = await ctx.bots.get(bot_id) if bot_id else None
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    fields = ctx.recruit.profile_fields()
    violations = ctx.recruit.audit_text(" ".join(str(v) for v in fields.values()))
    if violations:
        raise HTTPException(status_code=400, detail={"error": "compliance_violation", "rules": violations})
    ack = await ctx.onebot.invoke("set_qq_profile", bot, fields, command_id=None)
    return {"ok": True, "bot_id": bot_id, "fields": fields, "ack": ack}
