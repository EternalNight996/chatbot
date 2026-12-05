"""QQ 原生表情目录接口。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .routes import _require_loopback, get_ctx

router = APIRouter(prefix="/native-faces", tags=["native-faces"])


@router.get("")
async def native_faces_list(request: Request, bot_id: str = "", kind: str = "", limit: int = 200) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.native_faces is None:
        return {"ok": False, "items": []}
    return {
        "ok": True,
        "items": await ctx.native_faces.list(str(bot_id or ""), kind=str(kind or ""), limit=limit),
    }


@router.get("/search")
async def native_faces_search(request: Request, bot_id: str = "", q: str = "", limit: int = 5) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.native_faces is None:
        return {"ok": False, "items": []}
    return {"ok": True, "items": await ctx.native_faces.search(str(bot_id or ""), str(q or ""), limit=limit)}


@router.get("/media")
async def native_media_list(request: Request, bot_id: str = "", limit: int = 100) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.native_faces is None:
        return {"ok": False, "items": []}
    return {"ok": True, "items": await ctx.native_faces.list_media(str(bot_id or ""), limit=limit)}


@router.delete("/media/{media_id}")
async def native_media_delete(request: Request, media_id: int, bot_id: str = "") -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    if ctx.native_faces is None:
        return {"ok": False}
    return {"ok": await ctx.native_faces.delete_media(str(bot_id or ""), int(media_id))}


@router.post("/refresh")
async def native_faces_refresh(request: Request, body: dict | None = None) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    bot_id = str((body or {}).get("bot_id") or "").strip()
    if not bot_id:
        raise HTTPException(status_code=400, detail="bot_id_required")
    if ctx.native_faces is None or ctx.bots is None:
        raise HTTPException(status_code=503, detail="native_faces_unavailable")
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    result = await ctx.native_faces.refresh_favorites(bot, getattr(ctx, "onebot", None))
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result)
    return result
