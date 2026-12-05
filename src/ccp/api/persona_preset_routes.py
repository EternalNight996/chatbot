"""预设人设接口：列出、预览、应用到某个 bot。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .routes import _require_loopback, get_ctx

router = APIRouter(prefix="/personas/presets", tags=["personas"])


@router.get("")
async def persona_presets() -> dict:
    from ..services.persona_presets import list_presets

    items = list_presets()
    return {"ok": True, "items": items, "total": len(items)}


@router.post("/{preset_id}/apply")
async def persona_preset_apply(request: Request, preset_id: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    ctx = get_ctx(request)
    from ..services.persona_presets import get_preset

    preset = get_preset(preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail="preset_not_found")
    bot_id = str((body or {}).get("bot_id") or "").strip()
    if not bot_id:
        raise HTTPException(status_code=400, detail="bot_id_required")
    if ctx.bots is None:
        raise HTTPException(status_code=503, detail="bots_unavailable")
    bot = await ctx.bots.get(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="bot_not_found")
    result = await ctx.bots.set_persona(bot_id, preset["prompt"], source="preset")
    return {"ok": True, "preset_id": preset_id, "name": preset["name"], "result": result}
