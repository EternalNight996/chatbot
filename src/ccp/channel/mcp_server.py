"""``ccp-channel-mcp``：127.0.0.1:8790 的独立 HTTP/MCP 进程。

端点：
- ``POST/GET /mcp/``         Streamable HTTP JSON-RPC（Bearer 强制）
- ``GET  /healthz``          健康检查（无鉴权）
- ``GET  /api/channel/tasks`` / ``/{id}``   P0 只读
- ``POST /api/channel/tasks`` / ``/{id}/(approve|execute|cancel|retry|rollback)``  写路由
- ``GET  /dispatch``         静态调度页（``src/ccp/channel/web/``）
- ``GET  /_fake/calls``      假适配器调用计数

不导入/不改动 ``ccp.api``、8787/8788。
"""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)

from . import CHANNEL_SCHEMA_VERSION, SERVER_NAME
from .migrate import default_db_path, ensure_schema
from .service import ChannelError, ChannelService, DEFAULT_TOOLSET, ToolCatalog
from .store import ChannelStore, InvalidTransition, new_id, now_ms
from .tokens import (
    TokenRegistry,
    describe_tokens,
    load_env_file,
    token_fingerprint,
)

LOG = logging.getLogger("ccp.channel.mcp")
REPO_ROOT = Path(__file__).resolve().parents[3]
WEB_DIR = Path(__file__).resolve().parent / "web"
CAPABILITIES = ["douyin", "xhs", "wechat", "dispatch"]


def _bearer(request: Request) -> str | None:
    value = request.headers.get("authorization")
    if not value:
        return None
    parts = value.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def _setup_logging(level: str = "info") -> None:
    root = logging.getLogger("ccp.channel")
    if root.handlers:
        return
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)
    try:
        log_dir = REPO_ROOT / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_dir / "channel.log",
            maxBytes=50 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:
        LOG.warning("file log unavailable; console only")


def create_app(
    db_path: str | os.PathLike[str] | None = None,
    *,
    toolset_path: str | os.PathLike[str] | None = None,
    env_path: str | os.PathLike[str] | None = None,
    retry_base_ms: int | None = None,
) -> FastAPI:
    if env_path is None:
        candidate = REPO_ROOT / "config" / "channel.env"
        env_path = candidate if candidate.exists() else None
    if env_path:
        load_env_file(env_path)

    resolved_db = Path(db_path or os.environ.get("CCP_CHANNEL_DB") or default_db_path()).resolve()
    ensure_schema(resolved_db)
    registry = TokenRegistry.from_env()
    store = ChannelStore(resolved_db)
    adapter = None
    service = ChannelService(
        store,
        adapter,
        catalog=ToolCatalog(toolset_path),
        retry_base_ms=retry_base_ms,
    )
    if not registry.has_any():
        LOG.warning("no channel tokens configured; all /mcp/ calls will be 401")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        LOG.info(
            "ccp-channel-mcp %s db=%s tools=%d tokens=%s",
            service.version,
            resolved_db,
            service.catalog.count,
            ",".join(registry.roles) or "(none)",
        )
        try:
            yield
        finally:
            store.close()

    app = FastAPI(title="CCP Channel MCP", version=service.version, lifespan=lifespan)
    app.state.store = store
    app.state.service = service
    app.state.registry = registry
    app.state.db_path = resolved_db
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    def principal_or_401(request: Request):
        raw = _bearer(request)
        principal = registry.authenticate(request.headers.get("authorization"))
        if principal is None:
            LOG.warning("auth failed fp=%s", token_fingerprint(raw) if raw else "(none)")
            raise _Unauthorized()
        return principal

    def optional_principal(request: Request):
        raw = _bearer(request)
        if not raw:
            return None
        principal = registry.authenticate(request.headers.get("authorization"))
        if principal is None:
            LOG.warning("read auth failed fp=%s", token_fingerprint(raw))
            raise _Unauthorized()
        return principal

    # --------------------------------------------------------------- health
    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        try:
            snapshot = store.health_snapshot()
            db_ok = True
        except Exception:  # noqa: BLE001
            snapshot = {"queue_depth": 0, "failed_24h": 0, "last_ok_at": None}
            db_ok = False
        return {
            "status": "ok" if db_ok else "degraded",
            "ok": db_ok,
            "service": SERVER_NAME,
            "version": service.version,
            "schema_version": CHANNEL_SCHEMA_VERSION,
            "db": str(resolved_db),
            "db_ok": db_ok,
            "tools": service.catalog.count,
            "tokens": describe_tokens(registry),
            "queue_depth": snapshot.get("queue_depth", 0),
            "failed_24h": snapshot.get("failed_24h", 0),
            "ts": now_ms(),
        }

    @app.get("/")
    async def root() -> dict[str, Any]:
        return {
            "service": SERVER_NAME,
            "version": service.version,
            "mcp": "/mcp/",
            "health": "/healthz",
            "dispatch": "/dispatch",
            "tasks": "/api/channel/tasks",
        }

    # ------------------------------------------------------------------ MCP
    @app.post("/mcp/")
    async def mcp_post(request: Request) -> Response:
        try:
            principal = principal_or_401(request)
        except _Unauthorized:
            return JSONResponse(
                {"ok": False, "error": "unauthorized", "hint": "Authorization: Bearer <token>"},
                status_code=401,
            )
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}},
                status_code=200,
            )
        if isinstance(body, list):
            replies = []
            for item in body:
                reply = _handle_rpc(principal, item)
                if reply is not None:
                    replies.append(reply)
            return JSONResponse(replies, status_code=200 if replies else 202)
        reply = _handle_rpc(principal, body)
        if reply is None:
            return Response(status_code=202)
        response = JSONResponse(reply)
        response.headers["Mcp-Session-Id"] = request.headers.get("mcp-session-id") or new_id("sess_", 24)
        return response

    @app.get("/mcp/")
    async def mcp_get(request: Request) -> Response:
        try:
            principal_or_401(request)
        except _Unauthorized:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        accept = request.headers.get("accept", "")
        if "text/event-stream" in accept:
            async def events():
                yield ": ccp-channel-mcp ready\n\n"
                yield "event: message\ndata: " + json.dumps(
                    {"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "ready"}}
                ) + "\n\n"
            return StreamingResponse(events(), media_type="text/event-stream")
        return JSONResponse(
            {
                "service": SERVER_NAME,
                "transport": "streamable-http",
                "endpoint": "/mcp/",
                "version": service.version,
                "tools": service.catalog.count,
            }
        )

    def _handle_rpc(principal, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
        rpc_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}
        if not method:
            return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32600, "message": "missing method"}}
        if method == "notifications/initialized" or str(method).startswith("notifications/"):
            return None
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion") or "2025-03-26",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": SERVER_NAME,
                        "version": service.version,
                        "_meta": {
                            "channel_mcp_version": service.version,
                            "schema_version": CHANNEL_SCHEMA_VERSION,
                            "capabilities": CAPABILITIES,
                            "tools_count": service.catalog.count,
                        },
                    },
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}
        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {"tools": service.catalog.tools()},
            }
        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(name, str):
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": -32602, "message": "params.name is required"},
                }
            if not isinstance(arguments, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": -32602, "message": "params.arguments must be an object"},
                }
            try:
                result, meta = service.dispatch(principal, name, arguments)
            except ChannelError as exc:
                data = exc.data()
                data["http_status"] = exc.http_status
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": exc.code, "message": exc.message, "data": data},
                }
            text = json.dumps(result, ensure_ascii=False, default=str)
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "content": [{"type": "text", "text": text}],
                    "structuredContent": result,
                    "isError": False,
                    "_meta": meta,
                },
            }
        if method in {"resources/list", "prompts/list"}:
            key = "resources" if method == "resources/list" else "prompts"
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {key: []}}
        if method == "logging/setLevel":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32601, "message": f"method not found: {method}"},
        }

    # ----------------------------------------------------------- read/static
    def _read_principal(request: Request):
        # P0 页面是只读看板：本机无 token 时返回只读快照；带 token 则校验读 scope。
        principal = optional_principal(request)
        if principal is not None and not (
            principal.can("dispatch:read") or principal.can("channel:read")
        ):
            raise _Forbidden()
        return principal

    @app.get("/api/channel/tasks")
    async def list_tasks(request: Request) -> Response:
        try:
            principal = _read_principal(request)
        except _Unauthorized:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        except _Forbidden:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        q = request.query_params
        try:
            limit = min(100, max(1, int(q.get("limit") or 20)))
            since = int(q["since"]) if q.get("since") else None
        except ValueError:
            return JSONResponse({"ok": False, "error": "invalid_params"}, status_code=400)
        data = service.task_list(
            state=q.get("state"),
            platform=q.get("platform"),
            account_id=q.get("account_id"),
            since=since,
            limit=limit,
            cursor=q.get("cursor"),
        )
        data["read_only"] = principal is None
        return JSONResponse(data)

    @app.get("/api/channel/tasks/{task_id}")
    async def get_task(task_id: str, request: Request) -> Response:
        try:
            principal = _read_principal(request)
        except _Unauthorized:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        except _Forbidden:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        try:
            view = service.task_detail(task_id)
        except ChannelError as exc:
            return JSONResponse({"ok": False, "error": exc.error, "message": exc.message}, status_code=exc.http_status)
        payload = dict(view)
        payload["task"] = view
        payload["audit"] = store.list_audit(task_id, limit=20)
        payload["read_only"] = principal is None
        return JSONResponse(payload)

    @app.get("/api/channel/accounts")
    async def list_accounts(request: Request) -> Response:
        try:
            _read_principal(request)
        except _Unauthorized:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        except _Forbidden:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        accounts, _ = store.list_accounts(limit=100)
        items = [
            {
                "account_id": a["account_id"],
                "platform": a["platform"],
                "channel_mode": a["channel_mode"],
                "display_name": a["display_name"],
                "status": a["status"],
                "risk_state": a["risk_state"],
                "capabilities": a["capabilities"],
                "daily_quota": a["daily_quota"],
                "last_ok_at": a.get("last_ok_at"),
            }
            for a in accounts
        ]
        return JSONResponse({"items": items})

    @app.get("/api/channel/artifacts/{artifact_id}")
    async def get_artifact(artifact_id: str, request: Request) -> Response:
        try:
            _read_principal(request)
        except _Unauthorized:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        path = service.artifact_path(artifact_id)
        if path is None:
            return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
        artifact = store.get_artifact(artifact_id) or {}
        return FileResponse(path, media_type=artifact.get("mime") or "application/octet-stream")

    # ----------------------------------------------------------------- write
    # 8790 的写入口统一走这里：scope 由 service.dispatch 按 toolset 校验；
    # 每条写请求（含失败）都在 finally 落 ``http.write`` 审计，绝不记录 body/token。
    def _audit_http(
        *,
        principal,
        action: str,
        route: str,
        status: int | None = None,
        task_id: str | None = None,
        result_code: str = "ok",
        detail: dict[str, Any] | None = None,
    ) -> None:
        try:
            if principal is not None:
                actor_type, actor_id = principal.actor_type, principal.actor_id
            else:
                actor_type, actor_id = "system", "anonymous"
            store.append_audit(
                actor_type=actor_type,
                actor_id=actor_id,
                action=action,
                task_id=task_id,
                result_code=result_code,
                detail=detail if detail is not None else {"route": route, "status": status},
            )
        except Exception:  # noqa: BLE001 - audit failure must not break the response
            LOG.exception("http audit append failed: %s", action)

    def _channel_error_body(exc: ChannelError) -> dict[str, Any]:
        body: dict[str, Any] = {
            "ok": False,
            "code": exc.error,
            "error": exc.error,
            "rpc_code": exc.code,
            "message": exc.message,
        }
        body.update(exc.data())
        return body

    async def _read_json(request: Request, *, allow_empty: bool = False) -> dict[str, Any]:
        raw = await request.body()
        if not raw.strip():
            if allow_empty:
                return {}
            raise ChannelError(-32602, "invalid_params", "JSON body is required")
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ChannelError(-32602, "invalid_params", "invalid JSON body") from exc
        if not isinstance(body, dict):
            raise ChannelError(-32602, "invalid_params", "JSON body must be an object")
        return body

    async def _write_route(
        request: Request,
        route: str,
        path_task_id: str | None,
        handler,
        *,
        allow_empty_body: bool = False,
        execute_audit: bool = False,
    ) -> Response:
        principal = None
        task_id = path_task_id
        status = 500
        result_code = "internal_error"
        try:
            try:
                principal = principal_or_401(request)
            except _Unauthorized:
                status, result_code = 401, "unauthorized"
                return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
            body = await _read_json(request, allow_empty=allow_empty_body)
            payload, status, task_id = handler(principal, body)
            result_code = "ok"
            return JSONResponse(payload, status_code=status)
        except ChannelError as exc:
            status, result_code = exc.http_status, exc.error
            return JSONResponse(_channel_error_body(exc), status_code=status)
        except InvalidTransition as exc:
            status, result_code = 409, "invalid_transition"
            return JSONResponse(
                {
                    "ok": False,
                    "code": "invalid_transition",
                    "error": "invalid_transition",
                    "rpc_code": -32602,
                    "message": str(exc)[:300],
                },
                status_code=409,
            )
        except Exception as exc:  # noqa: BLE001 - never leak a traceback to callers
            status, result_code = 500, "internal_error"
            LOG.exception("http write failed: %s", route)
            return JSONResponse(
                {
                    "ok": False,
                    "code": "internal_error",
                    "error": "internal_error",
                    "message": str(exc)[:300],
                },
                status_code=500,
            )
        finally:
            _audit_http(
                principal=principal,
                action="http.write",
                route=route,
                status=status,
                task_id=task_id,
                result_code=result_code,
            )
            if execute_audit:
                _audit_http(
                    principal=principal,
                    action="http.execute",
                    route=route,
                    task_id=task_id,
                    result_code=result_code,
                    detail={"route": route},
                )

    @app.post("/api/channel/tasks")
    async def create_task(request: Request) -> Response:
        def action(principal, body: dict[str, Any]):
            if not body.get("idempotency_key"):
                header = (request.headers.get("idempotency-key") or "").strip()
                if header:
                    body["idempotency_key"] = header
            result, _meta = service.dispatch(principal, "dispatch.create_task", body)
            return result, 201, result.get("task_id")

        return await _write_route(request, "POST /api/channel/tasks", None, action)

    @app.post("/api/channel/tasks/{task_id}/approve")
    async def approve_task(task_id: str, request: Request) -> Response:
        route = f"POST /api/channel/tasks/{task_id}/approve"

        def action(principal, body: dict[str, Any]):
            body["task_id"] = task_id  # path 覆盖 body
            result, _meta = service.dispatch(principal, "dispatch.approve", body)
            task = store.get_task(task_id) or {}
            payload = dict(result)
            payload["task_id"] = task_id
            payload["state"] = task.get("state")
            return payload, 200, task_id

        return await _write_route(request, route, task_id, action)

    @app.post("/api/channel/tasks/{task_id}/execute")
    async def execute_task(task_id: str, request: Request) -> Response:
        route = f"POST /api/channel/tasks/{task_id}/execute"

        def action(principal, body: dict[str, Any]):
            if not principal.can("dispatch:write"):
                raise ChannelError(
                    -32003,
                    "forbidden",
                    "missing scope for dispatch.execute",
                    hint="required: dispatch:write",
                    http_status=403,
                )
            token = body.get("approval_token")
            if not isinstance(token, str) or not token.strip():
                raise ChannelError(-32602, "invalid_params", "approval_token is required")
            task = store.get_task(task_id)
            if not task:
                raise ChannelError(-32004, "not_found", f"task not found: {task_id}")
            result = service._execute_with_token(task, token.strip(), principal)
            current = store.get_task(task_id) or {}
            payload = dict(result)
            payload["task_id"] = task_id
            payload["state"] = current.get("state")
            return payload, 200, task_id

        return await _write_route(request, route, task_id, action, execute_audit=True)

    @app.post("/api/channel/tasks/{task_id}/cancel")
    async def cancel_task(task_id: str, request: Request) -> Response:
        route = f"POST /api/channel/tasks/{task_id}/cancel"

        def action(principal, body: dict[str, Any]):
            body["task_id"] = task_id
            result, _meta = service.dispatch(principal, "dispatch.cancel", body)
            return result, 200, task_id

        return await _write_route(request, route, task_id, action)

    @app.post("/api/channel/tasks/{task_id}/retry")
    async def retry_task(task_id: str, request: Request) -> Response:
        route = f"POST /api/channel/tasks/{task_id}/retry"

        def action(principal, body: dict[str, Any]):
            body["task_id"] = task_id
            result, _meta = service.dispatch(principal, "dispatch.retry", body)
            return result, 200, task_id

        return await _write_route(request, route, task_id, action, allow_empty_body=True)

    @app.post("/api/channel/tasks/{task_id}/rollback")
    async def rollback_task(task_id: str, request: Request) -> Response:
        route = f"POST /api/channel/tasks/{task_id}/rollback"

        def action(principal, body: dict[str, Any]):
            body["task_id"] = task_id
            result, _meta = service.dispatch(principal, "dispatch.rollback", body)
            return result, 200, task_id

        return await _write_route(request, route, task_id, action)

    @app.get("/_fake/calls")
    async def fake_calls() -> dict[str, Any]:
        calls = getattr(service.adapter, "calls", None)
        return calls() if callable(calls) else {"counts": {}, "total": 0, "recent": []}

    @app.post("/_fake/reset")
    async def fake_reset() -> dict[str, Any]:
        reset = getattr(service.adapter, "reset_calls", None)
        if callable(reset):
            reset()
        return {"ok": True}

    @app.get("/dispatch", response_class=HTMLResponse)
    @app.get("/dispatch/", response_class=HTMLResponse)
    async def dispatch_page() -> Response:
        page = WEB_DIR / "dispatch.html"
        if page.exists():
            return FileResponse(page, media_type="text/html")
        return HTMLResponse(
            """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>CCP Channel Dispatch</title>
<h1>调度台</h1><p>页面资源 <code>src/ccp/channel/web/dispatch.html</code> 尚未就绪。</p>
<p>只读 API：<code>GET /api/channel/tasks?limit=20</code></p></html>"""
        )

    @app.get("/dispatch/{asset:path}")
    async def dispatch_asset(asset: str) -> Response:
        root = WEB_DIR.resolve()
        candidate = (WEB_DIR / asset).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
        return FileResponse(candidate)

    @app.get("/dispatch.css")
    async def dispatch_css() -> Response:
        return _web_asset("dispatch.css")

    @app.get("/dispatch.js")
    async def dispatch_js() -> Response:
        return _web_asset("dispatch.js")

    # 浏览器/urllib 会把 HTML 里的 ./dispatch.js 原样请求成 /./dispatch.js；
    # 显式接住这个点段路径，避免页面脚本 404。
    @app.get("/./dispatch.js")
    async def dot_dispatch_js() -> Response:
        return _web_asset("dispatch.js")

    @app.get("/./dispatch.css")
    async def dot_dispatch_css() -> Response:
        return _web_asset("dispatch.css")

    def _web_asset(name: str) -> Response:
        candidate = (WEB_DIR / name).resolve()
        if not candidate.is_relative_to(WEB_DIR.resolve()) or not candidate.is_file():
            return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
        media = "text/css" if name.endswith(".css") else "application/javascript"
        return FileResponse(candidate, media_type=media)

    return app


class _Unauthorized(Exception):
    pass


class _Forbidden(Exception):
    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ccp.channel.mcp_server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--db", default=None)
    parser.add_argument("--toolset", default=None)
    parser.add_argument("--env", default=None)
    parser.add_argument("--retry-base-ms", type=int, default=None)
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args(argv)

    _setup_logging(args.log_level)
    app = create_app(
        args.db,
        toolset_path=args.toolset or DEFAULT_TOOLSET,
        env_path=args.env,
        retry_base_ms=args.retry_base_ms,
    )
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
