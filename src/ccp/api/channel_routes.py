"""渠道接入 API：配置、状态、连接测试与四个平台的入站回调。

管理端点只允许回环地址；平台回调必须公网可达，因此靠各自签名校验，
不套 loopback 限制。任何响应都不返回 token / secret / webhook key。
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from ..channels.base import ChannelError
from ..channels.capabilities import matrix_json
from ..channels.registry import PLATFORM_ADAPTERS

router = APIRouter(prefix="/api/channels", tags=["channels"])

_STATUS = {
    "signature_invalid": 401,
    "credential_decrypt_failed": 500,
    "channel_not_configured": 404,
    "not_supported": 400,
    "not_implemented": 409,
    "unsupported_platform": 404,
    "bad_payload": 400,
    "payload_too_large": 413,
    "decrypt_failed": 400,
    "requires_approval": 409,
    "credential_missing": 400,
    "bot_platform_mismatch": 409,
    "channel_bot_not_found": 404,
}


def _ctx(request: Request):
    return request.app.state.ctx


def _registry(request: Request):
    registry = getattr(_ctx(request), "channels", None)
    if registry is None:
        raise HTTPException(status_code=503, detail={"code": "channel_registry_unavailable"})
    return registry


def _require_loopback(request: Request) -> None:
    host = (request.client.host if request.client else "") or ""
    if host not in {"127.0.0.1", "::1", "localhost"}:
        raise HTTPException(status_code=403, detail={"code": "loopback_only"})


def _error_response(exc: ChannelError) -> JSONResponse:
    return JSONResponse(
        {"ok": False, "error_code": exc.code, "detail": exc.detail},
        status_code=_STATUS.get(exc.code, 400),
    )


# ---------------------------------------------------------------- capabilities


@router.get("/matrix")
async def channel_matrix(request: Request) -> dict:
    _require_loopback(request)
    data = matrix_json()
    data["implemented"] = sorted(PLATFORM_ADAPTERS)
    return data


@router.get("")
async def channel_list(request: Request, platform: str | None = None) -> dict:
    _require_loopback(request)
    return await _registry(request).status(platform)


@router.get("/{platform}")
async def channel_detail(request: Request, platform: str) -> dict:
    _require_loopback(request)
    try:
        return await _registry(request).status(platform)
    except KeyError:
        raise HTTPException(status_code=404, detail={"code": "unsupported_platform"}) from None


# ------------------------------------------------------------------- configure


@router.put("/{platform}/config")
async def channel_config(request: Request, platform: str, body: dict) -> dict:
    _require_loopback(request)
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail={"code": "bad_payload"})
    values = body.get("config") if isinstance(body.get("config"), dict) else body
    bot_id = str(body.get("bot_id") or "") or None
    name = str(body.get("name") or "") or None
    try:
        return await _registry(request).configure(platform, values, bot_id=bot_id, name=name)
    except ChannelError as exc:
        return _error_response(exc)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "unsupported_platform"}) from exc
    except ValueError as exc:
        if str(exc) == "bot_platform_mismatch":
            raise HTTPException(status_code=409, detail={"code": "bot_platform_mismatch"}) from None
        raise HTTPException(status_code=400, detail={"code": str(exc)}) from None


# ------------------------------------------------------------------------ test


@router.post("/{platform}/test")
async def channel_test(request: Request, platform: str, body: dict | None = None) -> dict:
    _require_loopback(request)
    body = body or {}
    bot_id = str(body.get("bot_id") or "") or None
    try:
        return await _registry(request).test(platform, bot_id=bot_id)
    except ChannelError as exc:
        return _error_response(exc)
    except KeyError:
        raise HTTPException(status_code=404, detail={"code": "unsupported_platform"}) from None


# --------------------------------------------------------------------- webhooks


@router.post("/telegram/webhook")
async def telegram_webhook(request: Request) -> dict:
    payload = await _json_body(request)
    try:
        return await _registry(request).handle_inbound(
            "telegram", payload, headers=dict(request.headers)
        )
    except ChannelError as exc:
        return _error_response(exc)


@router.post("/feishu/event")
async def feishu_event(request: Request) -> dict:
    raw = await request.body()
    payload = await _json_body(request, raw=raw)
    if isinstance(payload, dict) and payload.get("challenge"):
        return {"challenge": payload["challenge"]}
    try:
        return await _registry(request).handle_inbound(
            "feishu",
            payload,
            headers=dict(request.headers),
            raw_body=raw,
        )
    except ChannelError as exc:
        return _error_response(exc)


@router.api_route("/wecom/callback", methods=["GET", "POST"])
async def wecom_callback(request: Request):
    query = dict(request.query_params)
    registry = _registry(request)
    if request.method == "GET":
        try:
            echo = await registry.verify_url("wecom", query)
        except ChannelError as exc:
            return _error_response(exc)
        if echo is None:
            return PlainTextResponse("ok")
        return PlainTextResponse(echo)
    raw = await request.body()
    try:
        return await registry.handle_inbound(
            "wecom", {}, headers=dict(request.headers), query=query, raw_body=raw
        )
    except ChannelError as exc:
        return _error_response(exc)


@router.api_route("/wechat_mp/callback", methods=["GET", "POST"])
async def wechat_mp_callback(request: Request):
    query = dict(request.query_params)
    registry = _registry(request)
    if request.method == "GET":
        try:
            echo = await registry.verify_url("wechat_mp", query)
        except ChannelError as exc:
            return _error_response(exc)
        return PlainTextResponse(echo or "ok")
    raw = await request.body()
    try:
        result = await registry.handle_inbound(
            "wechat_mp", {}, headers=dict(request.headers), query=query, raw_body=raw
        )
    except ChannelError as exc:
        return _error_response(exc)
    return PlainTextResponse("success", media_type="text/plain") if result.get("ok") else result


# ---------------------------------------------------------------------- replay


@router.post("/{platform}/replay")
async def channel_replay(request: Request, platform: str, body: dict) -> dict:
    """半适配器夹具回放：只验解析与入站落库，不发任何外网请求。"""
    _require_loopback(request)
    fixture = body.get("fixture") if isinstance(body.get("fixture"), dict) else body
    try:
        result = await _registry(request).handle_inbound(platform, fixture)
    except ChannelError as exc:
        return _error_response(exc)
    return {**result, "replayed": True, "live": False}


async def _json_body(request: Request, *, raw: bytes | None = None) -> Any:
    data = raw if raw is not None else await request.body()
    if not data:
        return {}
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(status_code=400, detail={"code": "bad_payload"}) from None
