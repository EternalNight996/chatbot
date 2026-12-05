"""QQ 空间授权/只读说说接口。"""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, HTTPException, Request

from .routes import _require_loopback, get_ctx

router = APIRouter(prefix="/qzone", tags=["qzone"])


@router.get("/auth/status")
async def qzone_auth_status(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.qzone_auth is None:
        return {"state": "unavailable", "authorized": False, "message": "qzone auth unavailable"}
    return ctx.qzone_auth.status()


@router.post("/auth/start")
async def qzone_auth_start(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.qzone_auth is None:
        raise HTTPException(status_code=503, detail="qzone_auth_unavailable")
    return await ctx.qzone_auth.start()


@router.post("/auth/revoke")
async def qzone_auth_revoke(request: Request) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.qzone_auth is None:
        raise HTTPException(status_code=503, detail="qzone_auth_unavailable")
    return await ctx.qzone_auth.revoke()


@router.post("/collect")
async def qzone_collect(request: Request, body: dict | None = None) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.qzone_provider is None or ctx.qzone_auth is None:
        raise HTTPException(status_code=503, detail="qzone_unavailable")
    data = body or {}
    person_id = str(data.get("user_id") or "").strip()
    if not person_id.isdigit():
        raise HTTPException(status_code=400, detail="user_id_required")
    role_id = str(data.get("role_id") or "xiaomeng").strip() or "xiaomeng"
    try:
        limit = max(1, min(int(data.get("limit") or 20), 50))
    except (TypeError, ValueError):
        limit = 20
    try:
        from ..services.qzone import QzoneError

        moments = await ctx.qzone_provider.fetch_moments(person_id, limit=limit)
    except QzoneError as exc:
        code = 409 if exc.code in {"qzone_not_authorized", "qzone_no_skey"} else 502
        raise HTTPException(status_code=code, detail={"code": exc.code, "message": exc.message}) from exc
    profile = {
        "moments": moments,
        "moments_checked_at": int(time.time() * 1000),
        "moments_source": "qzone",
    }
    retention_days = int(data.get("retention_days") or getattr(ctx.settings, "user_memory_days", 30) or 30)
    if ctx.persona_memory is not None:
        await ctx.persona_memory.remember_user(
            role_id=role_id,
            person_id=person_id,
            nickname=str(data.get("nickname") or "").strip(),
            source="qzone",
            profile=profile,
            retention_days=retention_days,
        )
    return {"ok": True, "user_id": person_id, "count": len(moments), "moments": moments}


@router.get("/moments")
async def qzone_moments(request: Request, user_id: str = "", role_id: str = "xiaomeng") -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    person_id = str(user_id or "").strip()
    if not person_id.isdigit():
        raise HTTPException(status_code=400, detail="user_id_required")
    row = await ctx.db.query_one(
        "SELECT nickname, profile_json, last_seen FROM person_profiles"
        " WHERE role_id = ? AND person_id = ?",
        [str(role_id or "xiaomeng"), person_id],
    )
    if row is None:
        return {"ok": True, "user_id": person_id, "nickname": "", "moments": []}
    try:
        profile = json.loads(str(row.get("profile_json") or "{}"))
    except (TypeError, ValueError):
        profile = {}
    return {
        "ok": True,
        "user_id": person_id,
        "nickname": str(row.get("nickname") or ""),
        "last_seen": row.get("last_seen"),
        "moments": profile.get("moments") or [],
        "checked_at": profile.get("moments_checked_at") or 0,
    }
