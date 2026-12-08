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






# ------------------------------------------------------ WeCom AI Bot QR login
_WECOM_AIBOT_QR: dict[str, dict[str, Any]] = {}


def _find_cred(data: Any) -> tuple[str, str]:
    """从企微授权结果里找 bot_id / secret（字段名可能嵌套）。"""
    found: dict[str, str] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                low = str(key).lower()
                if low in {"bot_id", "botid", "bot-id"} and isinstance(value, str):
                    found.setdefault("bot_id", value)
                elif low in {"secret", "bot_secret", "botsecret"} and isinstance(value, str):
                    found.setdefault("secret", value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return found.get("bot_id", ""), found.get("secret", "")


@router.post("/wecom_aibot/qr/start")
async def wecom_aibot_qr_start(request: Request) -> dict:
    _require_loopback(request)
    import base64
    import io
    import secrets
    from urllib.parse import quote

    import httpx
    import qrcode

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(
            "https://work.weixin.qq.com/ai/qc/generate",
            params={"source": "chatbot", "plat": "3"},
        )
    data = resp.json() if resp.status_code == 200 else {}
    payload = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    scode = str(payload.get("scode") or payload.get("code") or "")
    auth_url = str(payload.get("auth_url") or payload.get("url") or "")
    if not scode or not auth_url:
        raise HTTPException(status_code=502, detail={"code": "wecom_aibot_qr_generate_failed", "detail": data})
    state = secrets.token_urlsafe(18)
    _WECOM_AIBOT_QR[state] = {"scode": scode, "status": "pending", "bot_id": "", "secret": "", "error": ""}
    img = qrcode.make(auth_url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qr = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return {"ok": True, "state": state, "scode": scode, "url": auth_url, "qr": qr}


@router.get("/wecom_aibot/qr/status")
async def wecom_aibot_qr_status(request: Request, state: str = "") -> dict:
    _require_loopback(request)
    row = _WECOM_AIBOT_QR.get(str(state or ""))
    if not row:
        raise HTTPException(status_code=404, detail={"code": "qr_state_not_found"})
    if row.get("status") == "authorized":
        return {"ok": True, "state": state, "status": "authorized", "bot_id": row.get("bot_id", ""), "error": ""}
    import httpx

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                "https://work.weixin.qq.com/ai/qc/query_result",
                params={"scode": row.get("scode", "")},
            )
        data = resp.json() if resp.status_code == 200 else {}
        payload = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
        bot_id, secret = _find_cred(payload)
        if bot_id and secret:
            row["bot_id"], row["secret"] = bot_id, secret
            registry = getattr(getattr(request.app.state, "ctx", None), "channels", None)
            if registry is not None:
                result = await registry.configure(
                    "wecom_aibot", {"bot_id": bot_id, "secret": secret}, name="企业微信智能机器人"
                )
                items = list((result or {}).get("items") or [])
                row["bot_id"] = str(items[0].get("bot_id") or bot_id) if items else bot_id
            row["status"] = "authorized"
        else:
            status = str(data.get("status") or data.get("state") or "").lower()
            if any(x in status for x in ("expire", "cancel", "fail", "error")):
                row["status"] = "denied"
                row["error"] = str(data.get("errmsg") or data.get("message") or status)
    except Exception as exc:
        row["error"] = str(exc)[:200]
    return {"ok": True, "state": state, "status": row.get("status", "pending"), "bot_id": row.get("bot_id", ""), "error": row.get("error", "")}


# ---------------------------------------------------------------- WeCom QR login
# 只做“扫码授权/账号确认”，消息收发仍走 WeCom 官方回调与应用消息 API。
_WECOM_QR: dict[str, dict[str, Any]] = {}


async def _wecom_saved_config(request: Request) -> dict[str, Any]:
    ctx = getattr(request.app.state, "ctx", None)
    registry = getattr(ctx, "channels", None) if ctx is not None else None
    bots = getattr(ctx, "bots", None) if ctx is not None else None
    if registry is None or bots is None:
        return {}
    rows = await bots.list()
    for bot in rows:
        cfg = dict(bot.get("config") or {})
        if str(cfg.get("channel_platform") or "") != "wecom":
            continue
        out = {k: v for k, v in cfg.items() if k not in {"credentials", "channel", "channel_platform"}}
        try:
            out.update(registry._vault.decrypt_fields(cfg.get("credentials") or {}))
        except Exception:
            pass
        return out
    return {}


def _public_base(request: Request) -> str:
    import os

    base = str(os.getenv("CCP_PUBLIC_URL") or "").strip().rstrip("/")
    if base:
        return base
    return str(request.base_url).rstrip("/")


@router.post("/wecom/qr/start")
async def wecom_qr_start(request: Request, body: dict | None = None) -> dict:
    _require_loopback(request)
    import base64
    import io
    import secrets
    from urllib.parse import quote

    import qrcode

    body = dict(body or {})
    saved = await _wecom_saved_config(request)
    for field in ("corp_id", "agent_id", "secret", "token", "encoding_aes_key", "api_base", "webhook_url"):
        if not str(body.get(field) or "").strip() and str(saved.get(field) or "").strip():
            body[field] = saved.get(field)
    corp_id = str(body.get("corp_id") or "").strip()
    agent_id = str(body.get("agent_id") or "").strip()
    secret = str(body.get("secret") or "").strip()
    if not corp_id or not agent_id:
        raise HTTPException(status_code=400, detail={"code": "corp_id_agent_id_required"})
    state = secrets.token_urlsafe(18)
    redirect_uri = _public_base(request) + "/api/channels/wecom/qr/callback"
    url = (
        "https://open.work.weixin.qq.com/wwopen/sso/qrConnect"
        "?appid=" + quote(corp_id, safe="")
        + "&agentid=" + quote(agent_id, safe="")
        + "&redirect_uri=" + quote(redirect_uri, safe="")
        + "&state=" + quote(state, safe="")
    )
    _WECOM_QR[state] = {
        "status": "pending",
        "corp_id": corp_id,
        "agent_id": agent_id,
        "secret": secret,
        "config": {k: v for k, v in body.items() if v not in (None, "")},
        "redirect_uri": redirect_uri,
        "userid": "",
        "bot_id": "",
        "error": "",
    }
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    data = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return {"ok": True, "state": state, "url": url, "qr": data, "redirect_uri": redirect_uri}


@router.get("/wecom/qr/status")
async def wecom_qr_status(request: Request, state: str = "") -> dict:
    _require_loopback(request)
    row = _WECOM_QR.get(str(state or ""))
    if not row:
        raise HTTPException(status_code=404, detail={"code": "qr_state_not_found"})
    return {
        "ok": True,
        "state": state,
        "status": row.get("status"),
        "userid": row.get("userid", ""),
        "bot_id": row.get("bot_id", ""),
        "error": row.get("error", ""),
        "redirect_uri": row.get("redirect_uri", ""),
    }


@router.get("/wecom/qr/callback")
async def wecom_qr_callback(request: Request, code: str = "", state: str = "") -> Any:
    import httpx
    from fastapi.responses import HTMLResponse

    row = _WECOM_QR.get(str(state or ""))
    if not row:
        return HTMLResponse("<h3>授权状态已失效，请回到 Chatbot 重新生成二维码。</h3>", status_code=400)
    if not code:
        row["status"] = "denied"
        return HTMLResponse("<h3>已取消或未授权。可关闭此页。</h3>", status_code=400)
    userid = ""
    detail = ""
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            tok = await client.get(
                "https://qyapi.weixin.qq.com/cgi-bin/gettoken",
                params={"corpid": row["corp_id"], "corpsecret": row["secret"]},
            )
            td = tok.json() or {}
            if td.get("errcode") not in (0, None):
                detail = str(td.get("errmsg") or "gettoken_failed")
            else:
                info = await client.get(
                    "https://qyapi.weixin.qq.com/cgi-bin/auth/getuserinfo",
                    params={"access_token": td.get("access_token", ""), "code": code},
                )
                data = info.json() or {}
                userid = str(data.get("userid") or data.get("UserId") or "")
                if data.get("errcode") not in (0, None):
                    detail = str(data.get("errmsg") or "getuserinfo_failed")
    except Exception as exc:
        detail = str(exc)
    if userid:
        row["userid"] = userid
        try:
            ctx = getattr(request.app.state, "ctx", None)
            registry = getattr(ctx, "channels", None) if ctx is not None else None
            if registry is not None:
                result = await registry.configure(
                    "wecom", dict(row.get("config") or {}), name="企业微信"
                )
                items = list((result or {}).get("items") or [])
                if items:
                    row["bot_id"] = str(items[0].get("bot_id") or "")
                row["status"] = "authorized"
            else:
                row["status"] = "scanned"
                row["error"] = "channel_registry_unavailable"
        except Exception as exc:
            row["status"] = "scanned"
            row["error"] = str(exc)
        return HTMLResponse("<h3>企业微信授权成功</h3><p>配置已尝试自动保存，可关闭此页回 Chatbot 查看。</p>")
    row["status"] = "scanned"
    row["userid"] = ""
    return HTMLResponse("<h3>已扫码，但未取到企业成员身份</h3><p>" + (detail or "请检查 CorpID / AgentID / Secret 与可信域名。") + "</p>", status_code=400)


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
