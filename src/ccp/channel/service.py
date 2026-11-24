"""渠道编排服务：鉴权后的工具分发、任务状态机、审批、假适配器执行。

HTTP/MCP 只负责传输；本模块是唯一业务入口，便于黑盒 AC 与后续替换真适配器。
"""

from __future__ import annotations

import copy
import json
import logging
import os
import struct
import threading
import time
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from . import CHANNEL_MCP_VERSION, CHANNEL_SCHEMA_VERSION
from .adapters import CaptchaRequired, FakeAdapter, NotFound, RateLimited
from .store import (
    ChannelStore,
    InvalidTransition,
    canonical_json,
    new_id,
    now_ms,
    sha256_hex,
    task_view,
)
from .tokens import (
    APPROVAL_TTL_MS,
    Principal,
    hash_approval_token,
    new_approval_token,
)

LOG = logging.getLogger("ccp.channel.service")


class LLMUnavailable(RuntimeError):
    """``generate_content`` 失败：必须终止任务，不能继续后续发布步骤。"""


DEFAULT_TOOLSET = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "design"
    / "v1.5.0-channel"
    / "mcp-tools-v1.5.0.json"
)

ERROR_HTTP: dict[int, int] = {
    -32601: 404,
    -32602: 400,
    -32603: 500,
    -32003: 403,
    -32004: 404,
    -32011: 409,
    -32012: 429,
    -32013: 503,
    -32020: 202,
    -32021: 409,
    -32022: 429,
    -32023: 400,
    -32024: 409,
    -32025: 422,
}

HIGH_INTENTS = frozenset({"publish", "reply", "dm", "moments"})

DEFAULT_DAILY_QUOTA: dict[str, int] = {
    "publish": 3,
    "like": 200,
    "comment": 200,
    "reply_comment": 200,
    "send_dm": 100,
    "dm": 100,
    "publish_moments": 1,
    "search": 1000,
}


class ChannelError(Exception):
    """稳定错误码 + 可安全返回的 data。"""

    def __init__(
        self,
        code: int,
        error: str,
        message: str,
        *,
        hint: str | None = None,
        retry_after_ms: int | None = None,
        required_mode: str | None = None,
        http_status: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.error = error
        self.message = message
        self.hint = hint
        self.retry_after_ms = retry_after_ms
        self.required_mode = required_mode
        self.http_status = http_status or ERROR_HTTP.get(code, 400)
        self.extra = extra or {}

    def data(self) -> dict[str, Any]:
        data: dict[str, Any] = {"error": self.error}
        if self.hint is not None:
            data["hint"] = self.hint
        if self.retry_after_ms is not None:
            data["retry_after_ms"] = self.retry_after_ms
        if self.required_mode is not None:
            data["required_mode"] = self.required_mode
        data.update(self.extra)
        return data

    def rpc(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "data": self.data()}


class ToolCatalog:
    """``mcp-tools-v1.5.0.json`` 是唯一事实源；tools/list 原样返回。"""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path or os.environ.get("CCP_CHANNEL_TOOLSET") or DEFAULT_TOOLSET).resolve()
        self.doc = json.loads(self.path.read_text(encoding="utf-8"))
        self.defs = self.doc.get("$defs") or {}
        self.tools_raw = list(self.doc.get("tools") or [])
        self.by_name = {str(tool["name"]): tool for tool in self.tools_raw}
        self._validators: dict[str, Draft202012Validator] = {}

    @property
    def count(self) -> int:
        return len(self.tools_raw)

    def tools(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self.tools_raw)

    def tool(self, name: str) -> dict[str, Any] | None:
        return self.by_name.get(name)

    def validator(self, name: str) -> Draft202012Validator:
        if name not in self._validators:
            tool = self.by_name[name]
            schema = {"$defs": self.defs, **tool["inputSchema"]}
            self._validators[name] = Draft202012Validator(schema)
        return self._validators[name]

    def validate(self, name: str, args: dict[str, Any]) -> None:
        errors = sorted(self.validator(name).iter_errors(args), key=lambda e: list(e.path))
        if not errors:
            return
        error = errors[0]
        path = ".".join(str(p) for p in error.path) or "(root)"
        raise ChannelError(
            -32602,
            "invalid_params",
            f"{path}: {error.message}",
            hint=f"tool={name}",
        )


def _short(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


def _request_id(args: dict[str, Any]) -> str:
    supplied = args.get("request_id")
    if supplied:
        return str(supplied)[:128]
    return "req_" + new_id("", 16)


class ChannelService:
    def __init__(
        self,
        store: ChannelStore,
        adapter: FakeAdapter | None = None,
        *,
        catalog: ToolCatalog | None = None,
        retry_base_ms: int | None = None,
        version: str = CHANNEL_MCP_VERSION,
    ) -> None:
        self.store = store
        self.adapter = adapter or FakeAdapter(
            store.db_path.parent / "channel" / "fake_works.json"
        )
        self.catalog = catalog or ToolCatalog()
        if retry_base_ms is None:
            try:
                retry_base_ms = int(os.environ.get("CCP_CHANNEL_RETRY_BASE_MS", "2000"))
            except ValueError:
                retry_base_ms = 2000
        self.retry_base_ms = max(0, retry_base_ms)
        self.version = version
        self.artifact_root = store.db_path.parent / "channel" / "artifacts"
        # 同账号串行：进程内按 account_id 加锁，锁跨整个执行生命周期。
        # 边界：只覆盖同一进程内的并发；多进程部署需换成 DB 租约（当前 8790 单进程）。
        self._account_locks: dict[str, threading.RLock] = {}
        self._account_locks_guard = threading.Lock()

    def _account_lock(self, account_id: str) -> threading.RLock:
        with self._account_locks_guard:
            lock = self._account_locks.get(account_id)
            if lock is None:
                lock = threading.RLock()
                self._account_locks[account_id] = lock
            return lock

    @staticmethod
    def _log_exec(event: str, task_id: str, account_id: str, **fields: Any) -> None:
        """结构化执行日志：每次执行至少一行，task_id 与 account_id 相邻便于检索。"""
        extra = " ".join(f"{key}={value}" for key, value in fields.items() if value is not None)
        LOG.info(
            "task.exec event=%s account_id=%s task_id=%s %s",
            event,
            account_id,
            task_id,
            extra,
        )

    # ------------------------------------------------------------------ entry
    def dispatch(self, principal: Principal, name: str, args: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        tool = self.catalog.tool(name)
        if not tool:
            raise ChannelError(-32601, "method_not_found", f"unknown tool: {name}")
        if not principal.can_any(list(tool.get("scopes") or [])):
            raise ChannelError(
                -32003,
                "forbidden",
                f"missing scope for {name}",
                hint=f"required one of: {', '.join(tool.get('scopes') or [])}",
            )
        payload = dict(args or {})
        self.catalog.validate(name, payload)
        handler = getattr(self, "_tool_" + name.replace(".", "_"), None)
        if handler is None:
            raise ChannelError(
                -32023,
                "unsupported_capability",
                f"tool not implemented in P0: {name}",
                hint="registered for tools/list; execution lands in P0.5/P1",
            )
        started = time.perf_counter()
        result_code = "ok"
        task_id: str | None = None
        try:
            result = handler(principal, payload)
            if isinstance(result, dict):
                task_id = result.get("task_id") or (result.get("task") or {}).get("task_id")
            return result, self._meta(name, payload, started, result)
        except ChannelError as exc:
            result_code = exc.error
            raise
        except InvalidTransition as exc:
            result_code = "invalid_transition"
            raise ChannelError(
                -32602,
                "invalid_transition",
                str(exc),
                hint="check task state machine before retry",
                http_status=409,
            ) from exc
        except Exception as exc:  # noqa: BLE001 - audit then surface a stable code
            result_code = "internal_error"
            LOG.exception("tool failed: %s", name)
            raise ChannelError(-32603, "internal_error", str(exc)[:300]) from exc
        finally:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            self._audit_call(principal, name, payload, result_code, task_id, elapsed_ms)

    def _meta(
        self,
        name: str,
        args: dict[str, Any],
        started: float,
        result: dict[str, Any] | None,
    ) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "request_id": _request_id(args),
            "adapter": "fake",
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }
        if isinstance(result, dict):
            if result.get("coverage"):
                meta["coverage"] = result["coverage"]
            if result.get("rate"):
                meta["rate"] = result["rate"]
        return meta

    def _audit_call(
        self,
        principal: Principal,
        name: str,
        args: dict[str, Any],
        result_code: str,
        task_id: str | None,
        elapsed_ms: int,
    ) -> None:
        sanitized = self._sanitize(args)
        try:
            self.store.append_audit(
                actor_type=principal.actor_type,
                actor_id=principal.actor_id,
                action="tools/call",
                task_id=task_id,
                tool=name,
                args_digest="sha256:" + sha256_hex(canonical_json(sanitized)),
                result_code=result_code,
                detail={"tool": name, "task_id": task_id, "elapsed_ms": elapsed_ms},
            )
        except Exception:  # noqa: BLE001 - never fail the tool because audit disk is full
            LOG.exception("audit append failed")

    # --------------------------------------------------------------- helpers
    @staticmethod
    def _sanitize(value: Any) -> Any:
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                low = str(key).lower()
                if low in {"approval_token", "token", "cookie", "password", "secret", "authorization"}:
                    out[key] = "***"
                else:
                    out[key] = ChannelService._sanitize(item)
            return out
        if isinstance(value, list):
            return [ChannelService._sanitize(item) for item in value]
        return value

    @staticmethod
    def _normalized_args(args: dict[str, Any]) -> dict[str, Any]:
        drop = {"approval_token", "idempotency_key", "request_id", "dry_run"}
        return {k: v for k, v in args.items() if k not in drop and not k.startswith("_")}

    def _account(self, args: dict[str, Any], platform: str | None = None) -> dict[str, Any]:
        account_id = args.get("account_id")
        if not account_id:
            raise ChannelError(-32602, "invalid_params", "account_id is required")
        account = self.store.get_account(str(account_id))
        if not account:
            raise ChannelError(-32004, "not_found", f"account not found: {account_id}")
        if platform and account["platform"] != platform:
            raise ChannelError(
                -32602,
                "invalid_params",
                f"account {account_id} belongs to {account['platform']}, not {platform}",
            )
        if account["status"] != "active":
            raise ChannelError(-32024, "account_risk", f"account status is {account['status']}")
        if account["risk_state"] != "ok":
            raise ChannelError(-32024, "account_risk", f"account risk_state is {account['risk_state']}")
        return account

    @staticmethod
    def _task_handle(task: dict[str, Any], *, deduplicated: bool = False) -> dict[str, Any]:
        result = task.get("result_json") or {}
        handle: dict[str, Any] = {
            "task_id": task["task_id"],
            "state": task["state"],
            "approval_required": task["state"] == "waiting_approval",
            "estimated_start_at": task.get("scheduled_at"),
            "deduplicated": bool(deduplicated),
        }
        # 黑盒验收从 create/execute 响应直接读这些字段；TaskHandle schema 之外但兼容。
        if task.get("content_sha256"):
            handle["content_sha256"] = task["content_sha256"]
        if task.get("wait_reason"):
            handle["wait_reason"] = task["wait_reason"]
        if result.get("work_id"):
            handle["work_id"] = result["work_id"]
        if result.get("share_url"):
            handle["share_url"] = result["share_url"]
        if result.get("readback_ok") is not None:
            handle["readback"] = {
                "work_id": result.get("work_id"),
                "share_url": result.get("share_url"),
                "readback_ok": bool(result.get("readback_ok")),
            }
        return handle

    def _task_or_404(self, task_id: str) -> dict[str, Any]:
        task = self.store.get_task(task_id)
        if not task:
            raise ChannelError(-32004, "not_found", f"task not found: {task_id}")
        return task

    # ----------------------------------------------------------- read tools
    def _tool_douyin_search_works(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        if not any(args.get(key) for key in ("query", "author_uid", "hashtag")):
            raise ChannelError(
                -32602,
                "invalid_params",
                "one of query/author_uid/hashtag is required",
            )
        query = args.get("query") or args.get("hashtag") or args.get("author_uid")
        items = self.adapter.search("douyin", str(query), int(args.get("limit") or 20))
        return {
            "items": items,
            "next_cursor": None,
            "has_more": False,
            "coverage": {"complete": False, "reason": "fake_adapter_returns_1"},
        }

    def _tool_douyin_get_work(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        work = self.adapter.get_work(str(args["work_id"]))
        if not work or work.get("platform") != "douyin":
            raise ChannelError(-32004, "not_found", f"work not found: {args['work_id']}")
        out: dict[str, Any] = {"work": work}
        if args.get("include_comments"):
            out["comments_preview"] = self.adapter.comments(str(args["work_id"]))[:10]
        return out

    def _tool_douyin_list_comments(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        items = self.adapter.comments(str(args["work_id"]))
        limit = int(args.get("limit") or 20)
        return {"items": items[:limit], "next_cursor": None, "has_more": False}

    def _tool_douyin_get_user(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        user_id = args.get("user_id") or args.get("sec_uid")
        if not user_id:
            raise ChannelError(-32602, "invalid_params", "user_id or sec_uid is required")
        return {"user": self.adapter.user("douyin", str(user_id))}

    def _tool_xhs_search_notes(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        items = self.adapter.search("xhs", str(args["query"]), int(args.get("limit") or 20))
        return {
            "items": items,
            "next_cursor": None,
            "has_more": False,
            "coverage": {"complete": False, "reason": "fake_adapter_returns_1"},
        }

    def _tool_xhs_get_note(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        note = self.adapter.get_work(str(args["note_id"]))
        if not note or note.get("platform") != "xhs":
            raise ChannelError(-32004, "not_found", f"note not found: {args['note_id']}")
        out: dict[str, Any] = {"note": note}
        if args.get("include_comments"):
            out["comments_preview"] = self.adapter.comments(str(args["note_id"]))[:10]
        return out

    def _tool_xhs_list_comments(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        items = self.adapter.comments(str(args["note_id"]))
        limit = int(args.get("limit") or 20)
        return {"items": items[:limit], "next_cursor": None, "has_more": False}

    def _tool_xhs_get_user(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        return {"user": self.adapter.user("xhs", str(args["user_id"]))}

    def _tool_wechat_list_conversations(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        account = self._account(args, "wechat")
        items = self.adapter.conversations(account["account_id"])
        wanted = args.get("type")
        if wanted and wanted != "all":
            items = [item for item in items if item["type"] == wanted]
        since = args.get("updated_since")
        if since:
            items = [item for item in items if item["last_msg_at"] >= int(since)]
        limit = int(args.get("limit") or 50)
        return {"items": items[:limit], "next_cursor": None, "has_more": len(items) > limit}

    def _tool_wechat_list_messages(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        account = self._account(args, "wechat")
        items = self.adapter.messages(account["account_id"], str(args["conv_id"]))
        limit = int(args.get("limit") or 50)
        return {"items": items[:limit], "next_cursor": None, "has_more": len(items) > limit}

    def _tool_wechat_score_features(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        account = self._account(args, "wechat")
        window_days = int(args.get("window_days") or 30)
        convs = self.adapter.conversations(account["account_id"])
        conv_ids = set(args.get("conv_ids") or [])
        query = str(args.get("query") or "").strip().lower()
        if conv_ids:
            convs = [c for c in convs if c["conv_id"] in conv_ids]
        if query:
            convs = [
                c
                for c in convs
                if query in str(c.get("display_name") or "").lower()
                or any(query in str(t).lower() for t in c.get("tags") or [])
            ]
        now = now_ms()
        items = []
        for conv in convs:
            messages = self.adapter.messages(account["account_id"], conv["conv_id"])
            items.append(
                {
                    "conv_id": conv["conv_id"],
                    "display_name": conv.get("display_name"),
                    "features": self._features(messages, now, window_days, conv),
                    "sample": {
                        "first_msg_at": messages[0]["sent_at"] if messages else now,
                        "last_msg_at": messages[-1]["sent_at"] if messages else now,
                        "msg_count": len(messages),
                    },
                }
            )
        return {"items": items, "computed_at": now, "window_days": window_days}

    @staticmethod
    def _features(
        messages: list[dict[str, Any]],
        now: int,
        window_days: int,
        conv: dict[str, Any],
    ) -> dict[str, Any]:
        inbound = [m for m in messages if m.get("direction") == "in"]
        outbound = [m for m in messages if m.get("direction") == "out"]
        texts = [str(m.get("text") or "") for m in inbound]
        joined = "\n".join(texts)
        week_ago = now - 7 * 86_400_000
        month_ago = now - 30 * 86_400_000
        last_customer = inbound[-1]["sent_at"] if inbound else None
        recency_days = round((now - last_customer) / 86_400_000, 1) if last_customer else 999.0
        price = joined.count("价") + joined.count("报价") + joined.count("优惠")
        objection = sum(joined.count(word) for word in ("贵", "再看", "考虑", "犹豫", "等等"))
        commitment = sum(joined.count(word) for word in ("预算", "下周", "这周", "决策", "明天", "定"))
        questions = joined.count("?") + joined.count("？") + sum(
            joined.count(word) for word in ("怎么", "多少", "能否", "可以吗")
        )
        latencies: list[float] = []
        pending_in: int | None = None
        for msg in messages:
            if msg.get("direction") == "in":
                pending_in = int(msg["sent_at"])
            elif msg.get("direction") == "out" and pending_in is not None:
                latencies.append((int(msg["sent_at"]) - pending_in) / 60_000)
                pending_in = None
        latencies.sort()
        p50 = 0.0
        if latencies:
            p50 = round(latencies[len(latencies) // 2], 1)
        if commitment and price:
            stage = "hot"
        elif questions or price:
            stage = "warming"
        elif inbound:
            stage = "cold"
        else:
            stage = "unknown"
        return {
            "recency_days": recency_days,
            "frequency_7d": sum(1 for m in inbound if int(m["sent_at"]) >= week_ago),
            "frequency_30d": sum(1 for m in inbound if int(m["sent_at"]) >= month_ago),
            "outbound_ratio": round(len(outbound) / len(messages), 3) if messages else 0.0,
            "question_count": questions,
            "price_mention_count": price,
            "objection_count": objection,
            "commitment_count": commitment,
            "response_latency_p50_min": p50,
            "keyword_hits": {
                "价格": joined.count("价"),
                "报价": joined.count("报价"),
                "优惠": joined.count("优惠"),
                "案例": joined.count("案例"),
                "交付": joined.count("交付"),
            },
            "stage_hint": stage,
            "wecom_tags": list(conv.get("tags") or []),
        }

    def _tool_channel_list_accounts(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        limit = int(args.get("limit") or 50)
        offset = self._cursor_offset(args.get("cursor"))
        accounts, has_more = self.store.list_accounts(
            platform=args.get("platform"),
            status=args.get("status"),
            limit=limit,
            offset=offset,
        )
        items = [
            {
                "account_id": acc["account_id"],
                "platform": acc["platform"],
                "channel_mode": acc["channel_mode"],
                "display_name": acc["display_name"],
                "status": acc["status"],
                "risk_state": acc["risk_state"],
                "capabilities": acc["capabilities"],
                "daily_quota": acc["daily_quota"],
                "last_ok_at": acc.get("last_ok_at"),
            }
            for acc in accounts
        ]
        return {"items": items, "next_cursor": self._offset_cursor(offset + limit) if has_more else None}

    def _tool_channel_health(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        snapshot = self.store.health_snapshot()
        return {
            "status": "ok",
            "version": self.version,
            "schema_version": CHANNEL_SCHEMA_VERSION,
            "db_ok": True,
            "adapters": [
                {
                    "name": "fake",
                    "status": "ok",
                    "last_ok_at": snapshot.get("last_ok_at"),
                }
            ],
            "queue_depth": snapshot["queue_depth"],
            "failed_24h": snapshot["failed_24h"],
            "ts": now_ms(),
        }

    # ---------------------------------------------------------- write tools
    def _spec_for(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool == "douyin.reply_comment":
            return {
                "intent": "reply",
                "action": "reply_comment",
                "risk": "high",
                "platform": "douyin",
                "quota": "reply_comment",
                "title": f"回复抖音评论 {args['comment_id']}",
                "content_text": args["text"],
                "preview": {"comment_id": args["comment_id"], "text": args["text"]},
                "plan": ["preflight_account", "preflight_content", "reply_comment", "readback_comment", "emit_artifact"],
            }
        if tool == "douyin.send_dm":
            if args.get("content_type") == "image" and not args.get("media_id"):
                raise ChannelError(-32602, "invalid_params", "media_id is required when content_type=image")
            return {
                "intent": "dm",
                "action": "send_dm",
                "risk": "high",
                "platform": "douyin",
                "quota": "send_dm",
                "title": f"抖音私信 {args['user_id']}",
                "content_text": args["text"],
                "preview": {
                    "user_id": args["user_id"],
                    "text": args["text"],
                    "content_type": args.get("content_type") or "text",
                },
                "plan": ["preflight_account", "preflight_content", "send_dm", "readback_dm", "emit_artifact"],
            }
        if tool == "douyin.publish":
            if args["type"] != "image":
                raise ChannelError(
                    -32023,
                    "unsupported_capability",
                    "P0 only supports image posts",
                    required_mode="image",
                )
            return {
                "intent": "publish",
                "action": "publish",
                "risk": "high",
                "platform": "douyin",
                "quota": "publish",
                "title": args.get("title") or _short(args["text"], 30) or "抖音图文发布",
                "content_text": args["text"],
                "preview": {
                    "title": args.get("title"),
                    "text": args["text"],
                    "images": args.get("images"),
                    "topics": args.get("topics") or [],
                },
                "plan": ["preflight_account", "preflight_content", "publish_image", "readback_work", "emit_artifact"],
            }
        if tool == "xhs.like":
            action = args.get("action") or "like"
            return {
                "intent": "like",
                "action": "like",
                "risk": "write",
                "platform": "xhs",
                "quota": "like",
                "title": f"{'点赞' if action == 'like' else '取消点赞'}小红书笔记 {args['note_id']}",
                "content_text": None,
                "preview": {"note_id": args["note_id"], "action": action},
                "plan": ["preflight_account", "like_note", "readback_note"],
            }
        if tool == "xhs.comment":
            return {
                "intent": "reply",
                "action": "comment",
                "risk": "high",
                "platform": "xhs",
                "quota": "comment",
                "title": f"评论小红书笔记 {args['note_id']}",
                "content_text": args["text"],
                "preview": {
                    "note_id": args["note_id"],
                    "text": args["text"],
                    "reply_to_comment_id": args.get("reply_to_comment_id"),
                },
                "plan": ["preflight_account", "preflight_content", "comment_note", "readback_comment", "emit_artifact"],
            }
        if tool == "xhs.publish":
            if args["type"] != "image":
                raise ChannelError(
                    -32023,
                    "unsupported_capability",
                    "P0 only supports image notes",
                    required_mode="image",
                )
            return {
                "intent": "publish",
                "action": "publish",
                "risk": "high",
                "platform": "xhs",
                "quota": "publish",
                "title": args["title"],
                "content_text": args["text"],
                "preview": {
                    "title": args["title"],
                    "text": args["text"],
                    "images": args.get("images"),
                    "topics": args.get("topics") or [],
                },
                "plan": ["preflight_account", "preflight_content", "publish_note", "readback_work", "emit_artifact"],
            }
        if tool == "wechat.publish_moments":
            return {
                "intent": "moments",
                "action": "publish_moments",
                "risk": "high",
                "platform": "wechat",
                "quota": "publish_moments",
                "title": "发布微信朋友圈",
                "content_text": args["text"],
                "preview": {
                    "text": args["text"],
                    "images": args.get("images") or [],
                    "visible_scope": args.get("visible_scope"),
                },
                "plan": ["preflight_account", "preflight_content", "publish_moment", "readback_moment", "emit_artifact"],
            }
        raise ChannelError(-32023, "unsupported_capability", f"no P0 writer for {tool}")

    def _tool_douyin_reply_comment(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        return self._submit(principal, "douyin.reply_comment", args, self._spec_for("douyin.reply_comment", args))

    def _tool_douyin_send_dm(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        return self._submit(principal, "douyin.send_dm", args, self._spec_for("douyin.send_dm", args))

    def _tool_douyin_publish(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        return self._submit(principal, "douyin.publish", args, self._spec_for("douyin.publish", args))

    def _tool_xhs_like(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        return self._submit(principal, "xhs.like", args, self._spec_for("xhs.like", args))

    def _tool_xhs_comment(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        return self._submit(principal, "xhs.comment", args, self._spec_for("xhs.comment", args))

    def _tool_xhs_publish(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        return self._submit(principal, "xhs.publish", args, self._spec_for("xhs.publish", args))

    def _tool_wechat_publish_moments(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        account = self._account(args, "wechat")
        requested = str(args.get("channel_mode"))
        actual = str(account.get("channel_mode"))
        compatible = (
            requested == actual
            or (requested == "wecom" and actual == "official")
            or (requested == "personal" and actual == "rpa")
        )
        if not compatible:
            raise ChannelError(
                -32602,
                "invalid_params",
                f"channel_mode={requested} does not match account mode={actual}",
            )
        return self._submit(
            principal,
            "wechat.publish_moments",
            args,
            self._spec_for("wechat.publish_moments", args),
        )

    # ------------------------------------------------------------- submit
    def _submit(
        self,
        principal: Principal,
        tool: str,
        args: dict[str, Any],
        spec: dict[str, Any],
    ) -> dict[str, Any]:
        account = self._account(args, spec["platform"])
        idem = str(args["idempotency_key"])
        existing = self.store.get_task_by_idempotency(idem)
        if existing:
            return self._existing(existing, args, principal)
        normalized = self._normalized_args(args)
        dedupe = sha256_hex(
            f"{spec['platform']}|{account['account_id']}|{spec['action']}|{canonical_json(normalized)}"
        )
        window = 7 * 86_400_000 if spec["action"] == "publish" else 86_400_000
        duplicate = self.store.find_dedupe(dedupe, since_ms=now_ms() - window)
        if duplicate:
            return self._existing(duplicate, args, principal)
        if args.get("dry_run"):
            return {
                "task_id": "tsk_dryrun000001",
                "state": "queued",
                "approval_required": spec["risk"] == "high",
                "estimated_start_at": args.get("scheduled_at"),
                "deduplicated": False,
                "preview": spec.get("preview") or {},
            }
        task = self._insert_task(principal, tool, args, spec, account, idem, dedupe)
        if task["state"] == "waiting_approval":
            return self._task_handle(task)
        return self._task_handle(self._run_task(task["task_id"]))

    def _insert_task(
        self,
        principal: Principal,
        tool: str,
        args: dict[str, Any],
        spec: dict[str, Any],
        account: dict[str, Any],
        idem: str,
        dedupe: str,
        *,
        parent_task_id: str | None = None,
        content_sha256: str | None = None,
        content_artifact_id: str | None = None,
    ) -> dict[str, Any]:
        ts = now_ms()
        task_id = new_id("tsk_")
        content_text = spec.get("content_text")
        normalized = self._normalized_args(args)
        args_hash = sha256_hex(canonical_json(normalized))
        if content_sha256 is None:
            content_sha256 = sha256_hex(content_text) if content_text is not None else args_hash
        state = "waiting_approval" if spec["risk"] == "high" else "queued"
        plan = [
            {"name": name, "adapter": self._adapter_name(account) if i < len(spec["plan"]) - 1 else "core"}
            for i, name in enumerate(spec["plan"])
        ]
        task_args = dict(self._sanitize(args))
        task_args["_action"] = spec["action"]
        task_args["_tool"] = tool
        task_args["_quota"] = spec["quota"]
        task_args["_platform"] = spec["platform"]
        task = self.store.create_task(
            {
                "task_id": task_id,
                "parent_task_id": parent_task_id,
                "title": spec["title"],
                "intent": spec["intent"],
                "platform": spec["platform"],
                "account_id": account["account_id"],
                "channel_mode": account["channel_mode"],
                "target_ref": {},
                "content_artifact_id": content_artifact_id,
                "content_sha256": content_sha256,
                "args_json": task_args,
                "args_hash": args_hash,
                "steps_json": plan,
                "state": state,
                "wait_reason": "content_approval" if state == "waiting_approval" else None,
                "risk": spec["risk"],
                "priority": str(args.get("priority") or "P2"),
                "attempts": 0,
                "max_attempts": 3,
                "next_retry_at": None,
                "scheduled_at": args.get("scheduled_at"),
                "approval_id": None,
                "idempotency_key": idem,
                "dedupe_key": dedupe,
                "created_by_type": principal.actor_type,
                "created_by_id": principal.actor_id,
                "bot_id": args.get("bot_id"),
                "thread_id": args.get("thread_id"),
                "room_id": None,
                "trace_id": _request_id(args),
                "error_code": None,
                "error_message": None,
                "result_json": {"preview": spec.get("preview") or {}},
                "created_at": ts,
                "started_at": None,
                "finished_at": None,
                "updated_at": ts,
            }
        )
        if content_text is not None:
            artifact = self._write_artifact(
                task_id,
                "text",
                f"{spec['action']}.txt",
                str(content_text).encode("utf-8"),
                "text/plain",
            )
            task = self.store.update_task(
                task_id,
                content_artifact_id=artifact["artifact_id"],
                content_sha256=artifact["sha256"],
            ) or task
        self.store.append_audit(
            actor_type=principal.actor_type,
            actor_id=principal.actor_id,
            action="task.create",
            task_id=task_id,
            tool=tool,
            result_code="ok",
            detail={
                "state": task["state"],
                "risk": task["risk"],
                "action": spec["action"],
                "account_id": account["account_id"],
                "content_sha256": task.get("content_sha256"),
            },
        )
        return task

    @staticmethod
    def _adapter_name(account: dict[str, Any]) -> str:
        suffix = "rpa" if account.get("channel_mode") == "rpa" else "official"
        return f"{account['platform']}-{suffix}"

    @staticmethod
    def _offset_cursor(offset: int) -> str:
        import base64

        return base64.urlsafe_b64encode(f"o:{offset}".encode("ascii")).decode("ascii")

    @staticmethod
    def _cursor_offset(cursor: str | None) -> int:
        if not cursor:
            return 0
        try:
            import base64

            raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("ascii")
            if not raw.startswith("o:"):
                return 0
            return max(0, int(raw[2:]))
        except Exception:  # noqa: BLE001
            return 0

    def _existing(
        self,
        task: dict[str, Any],
        args: dict[str, Any],
        principal: Principal,
        *,
        deduplicated: bool = True,
    ) -> dict[str, Any]:
        token = args.get("approval_token")
        if token and task["state"] in {"waiting_approval", "queued"}:
            return self._execute_with_token(task, str(token), principal)
        return self._task_handle(task, deduplicated=deduplicated)

    # ----------------------------------------------------------- execution
    def _run_task(self, task_id: str) -> dict[str, Any]:
        task = self.store.get_task(task_id)
        if not task:
            raise ChannelError(-32004, "not_found", f"task not found: {task_id}")
        if task["state"] != "queued":
            return task
        account = self.store.get_account(task["account_id"])
        if not account:
            return self._fail_task(task_id, "account_not_found", "account missing")
        # 同账号串行：锁覆盖配额检查 + 整个步骤执行，避免并发 execute 双花配额/重复发布。
        with self._account_lock(str(account["account_id"])):
            task = self.store.get_task(task_id)
            if not task or task["state"] != "queued":
                return task or {}
            account = self.store.get_account(task["account_id"]) or account
            return self._run_task_locked(task, account)

    def _run_task_locked(self, task: dict[str, Any], account: dict[str, Any]) -> dict[str, Any]:
        task_id = task["task_id"]
        account_id = str(account["account_id"])
        args = dict(task.get("args_json") or {})
        action = str(args.get("_action") or "publish")
        self._log_exec(
            "start",
            task_id,
            account_id,
            platform=task.get("platform"),
            action=action,
        )
        if account["status"] != "active" or account["risk_state"] != "ok":
            self._log_exec("wait_account_risk", task_id, account_id)
            return self._wait_task(task_id, "account_risk", "account_risk")
        quota_key = str(args.get("_quota") or "publish")
        if not self._consume_quota(account, quota_key):
            self.store.transition(
                task_id,
                "queued",
                event="quota.window",
                actor_type="system",
                actor_id="channel-service",
                fields={
                    "wait_reason": "quota",
                    "next_retry_at": self._next_day_0005_ms(),
                },
            )
            self._log_exec("quota_blocked", task_id, account_id, quota=quota_key)
            return self.store.get_task(task_id) or task
        task = self.store.transition(
            task_id,
            "running",
            event="worker.pick",
            fields={"started_at": now_ms(), "wait_reason": None, "error_code": None, "error_message": None},
        )
        steps = self.store.list_steps(task_id)
        if not steps:
            for seq, planned in enumerate(task.get("steps_json") or [], start=1):
                self.store.insert_step(
                    {
                        "step_id": new_id("stp_", 12),
                        "task_id": task_id,
                        "seq": seq,
                        "name": planned["name"],
                        "adapter": planned.get("adapter") or "fake",
                        "state": "pending",
                    }
                )
            steps = self.store.list_steps(task_id)
        result: dict[str, Any] = {}
        try:
            for step in steps:
                self._step_start(step)
                name = step["name"]
                if name.startswith("preflight_account"):
                    self._step_ok(step, {"account_id": account["account_id"], "ok": True})
                elif name.startswith("preflight_content"):
                    self._step_ok(step, {"content_sha256": task.get("content_sha256")})
                elif name == "generate_content":
                    self._run_generate_content(step, task)
                elif name in {"publish_image", "publish_note"}:
                    work = self._execute_publish(step, task, account)
                    result.update(work)
                elif name.startswith("publish_moment"):
                    result.update(self.adapter.publish_moments(account, args))
                    self._step_ok(step, result)
                elif name.startswith("like_note"):
                    result.update(
                        self.adapter.like(account, str(args.get("note_id")), str(args.get("action") or "like"))
                    )
                    self._step_ok(step, result)
                elif name.startswith("reply_comment"):
                    result.update(
                        self.adapter.reply_comment(account, str(args.get("comment_id")), args)
                    )
                    self._step_ok(step, result)
                elif name.startswith("send_dm"):
                    result.update(self.adapter.send_dm(account, str(args.get("user_id")), args))
                    self._step_ok(step, result)
                elif name.startswith("comment_note"):
                    result.update(self.adapter.comment(account, str(args.get("note_id")), args))
                    self._step_ok(step, result)
                elif name.startswith("readback"):
                    work_id = result.get("work_id") or args.get("work_id")
                    if work_id:
                        try:
                            work = self.adapter.readback(str(work_id))
                        except NotFound:
                            self._step_fail(step, "readback_missing")
                            self._log_exec("waiting_approval", task_id, account_id, reason="readback_missing")
                            return self._wait_task(task_id, "verify_required", "readback_missing")
                        result["work_id"] = work.get("work_id") or work.get("note_id")
                        result["share_url"] = work.get("share_url")
                        result["readback_ok"] = True
                    self._step_ok(step, result)
                elif name == "emit_artifact":
                    artifact = self._emit_readback_artifact(task_id, result, action)
                    result["artifact_id"] = artifact["artifact_id"]
                    self._step_ok(step, {"artifact_id": artifact["artifact_id"], "sha256": artifact["sha256"]})
                else:
                    # 未知步骤不再默认成功：先失败该步，再让任务失败，避免“假成功”后继续发布。
                    self._step_fail(step, "unsupported_step")
                    self._log_exec("failed", task_id, account_id, error="unsupported_step", step=name)
                    return self._fail_task(task_id, "unsupported_step", f"unsupported step: {name}")
            result["ok"] = True
            finished = self.store.transition(
                task_id,
                "succeeded",
                event="worker.succeeded",
                fields={
                    "finished_at": now_ms(),
                    "result_json": result,
                    "error_code": None,
                    "error_message": None,
                },
            )
            self.store.touch_account_ok(account["account_id"])
            self.store.append_audit(
                actor_type="system",
                actor_id="channel-service",
                action="task.succeeded",
                task_id=task_id,
                result_code="ok",
                detail={
                    "action": action,
                    "account_id": account["account_id"],
                    "work_id": result.get("work_id"),
                },
            )
            self._log_exec("succeeded", task_id, account_id, work_id=result.get("work_id"))
            return finished
        except LLMUnavailable as exc:
            self._step_fail_current(task_id, "llm_unavailable")
            self._log_exec("failed", task_id, account_id, error="llm_unavailable")
            return self._fail_task(task_id, "llm_unavailable", f"generate_content failed: {exc}"[:300])
        except CaptchaRequired:
            self._step_fail_current(task_id, "manual_captcha")
            self._write_artifact(
                task_id,
                "screenshot",
                "manual_captcha.png",
                self._captcha_screenshot_png(),
                "image/png",
            )
            self._log_exec("waiting_approval", task_id, account_id, reason="manual_captcha")
            return self._wait_task(task_id, "manual_captcha", "manual_captcha")
        except RateLimited as exc:
            self._step_fail_current(task_id, "rate_limited")
            self.store.append_audit(
                actor_type="system",
                actor_id="channel-service",
                action="task.rate_limited",
                task_id=task_id,
                result_code="rate_limited",
                detail={"retry_after_ms": exc.retry_after_ms, "account_id": account["account_id"]},
            )
            self._log_exec("failed", task_id, account_id, error="rate_limited")
            return self._fail_task(task_id, "rate_limited", "platform rate limited")
        except NotFound as exc:
            self._log_exec("failed", task_id, account_id, error="not_found")
            return self._fail_task(task_id, "not_found", str(exc))
        except Exception as exc:  # noqa: BLE001
            LOG.exception("task execution failed: %s", task_id)
            self._log_exec("failed", task_id, account_id, error="internal_error")
            return self._fail_task(task_id, "internal_error", str(exc)[:300])

    def _run_generate_content(self, step: dict[str, Any], task: dict[str, Any]) -> None:
        """``generate_content`` 的执行语义：只有显式注入失败时才失败，绝不默认放行。

        ``CCP_FAKE_LLM=timeout`` 仅用于 P0 假适配器验收；真实 LLM 接入前，
        未注入时按“内容已由上游提供”通过。
        """
        mode = (os.environ.get("CCP_FAKE_LLM") or "").strip().lower()
        if mode in {"timeout", "error", "unavailable", "llm_unavailable"}:
            self._step_fail(step, "llm_unavailable")
            raise LLMUnavailable(f"CCP_FAKE_LLM={mode}")
        self._step_ok(
            step,
            {"model": "fake-passthrough", "content_sha256": task.get("content_sha256")},
        )

    def _execute_publish(
        self,
        step: dict[str, Any],
        task: dict[str, Any],
        account: dict[str, Any],
    ) -> dict[str, Any]:
        args = dict(task.get("args_json") or {})
        payload = {
            "type": args.get("type") or "image",
            "title": args.get("title"),
            "text": args.get("text") or "",
            "images": args.get("images") or [],
            "topics": args.get("topics") or [],
            "platform": task["platform"],
        }
        attempts = 0
        last: Exception | None = None
        for attempt in range(1, 4):
            attempts = attempt
            self.store.update_task(task["task_id"], attempts=attempt)
            try:
                work = self.adapter.publish(account, payload)
                self._step_ok(step, {"work_id": work.get("work_id"), "share_url": work.get("share_url")})
                return {"work_id": work.get("work_id"), "share_url": work.get("share_url")}
            except RateLimited as exc:
                last = exc
                if attempt < 3:
                    self.store.append_audit(
                        actor_type="system",
                        actor_id="channel-service",
                        action="task.retry",
                        task_id=task["task_id"],
                        result_code="rate_limited",
                        detail={
                            "attempt": attempt,
                            "retry_after_ms": exc.retry_after_ms,
                            "account_id": account["account_id"],
                        },
                    )
                    if self.retry_base_ms:
                        time.sleep(self.retry_base_ms * attempt / 1000.0)
                    continue
                self._step_fail(step, "rate_limited")
                raise
            except CaptchaRequired:
                self._step_fail(step, "manual_captcha")
                raise
        raise last or RateLimited()

    def _step_start(self, step: dict[str, Any]) -> None:
        self.store.update_step(step["step_id"], state="running", started_at=now_ms())

    def _step_ok(self, step: dict[str, Any], response: Any) -> None:
        self.store.update_step(
            step["step_id"],
            state="succeeded",
            finished_at=now_ms(),
            response_digest="sha256:" + sha256_hex(canonical_json(response)),
        )

    def _step_fail(self, step: dict[str, Any], code: str) -> None:
        self.store.update_step(step["step_id"], state="failed", finished_at=now_ms(), error_code=code)

    def _step_fail_current(self, task_id: str, code: str) -> None:
        for step in self.store.list_steps(task_id):
            if step["state"] == "running":
                self._step_fail(step, code)

    def _wait_task(self, task_id: str, reason: str, code: str) -> dict[str, Any]:
        task = self.store.get_task(task_id)
        if not task:
            raise ChannelError(-32004, "not_found", f"task not found: {task_id}")
        fields = {
            "wait_reason": reason,
            "error_code": code,
            "error_message": reason,
            "finished_at": None,
        }
        if task["state"] == "waiting_approval":
            updated = self.store.update_task(task_id, **fields)
        else:
            try:
                updated = self.store.transition(
                    task_id,
                    "waiting_approval",
                    event="worker.wait",
                    fields=fields,
                )
            except InvalidTransition:
                updated = self.store.update_task(task_id, **fields)
        self.store.append_audit(
            actor_type="system",
            actor_id="channel-service",
            action="task.waiting_approval",
            task_id=task_id,
            result_code=code,
            detail={"reason": reason, "account_id": task.get("account_id")},
        )
        return updated or task

    def _fail_task(self, task_id: str, code: str, message: str) -> dict[str, Any]:
        task = self.store.get_task(task_id)
        if not task:
            raise ChannelError(-32004, "not_found", f"task not found: {task_id}")
        fields = {
            "error_code": code,
            "error_message": message[:500],
            "finished_at": now_ms(),
        }
        if task["state"] in {"failed", "cancelled", "rolled_back"}:
            return self.store.update_task(task_id, **fields) or task
        try:
            updated = self.store.transition(
                task_id,
                "failed",
                event="worker.failed",
                fields=fields,
            )
        except InvalidTransition:
            updated = self.store.update_task(task_id, **fields) or task
        self.store.append_audit(
            actor_type="system",
            actor_id="channel-service",
            action="task.failed",
            task_id=task_id,
            result_code=code,
            detail={"error": code, "account_id": task.get("account_id")},
        )
        return updated

    def _consume_quota(self, account: dict[str, Any], key: str) -> bool:
        quotas = account.get("daily_quota") or {}
        raw_limit = quotas.get(key)
        if raw_limit is None:
            raw_limit = DEFAULT_DAILY_QUOTA.get(key)
        if raw_limit is None:
            return True
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            return True
        if limit <= 0:
            return True
        day = time.strftime("%Y-%m-%d", time.localtime())
        bucket_key = f"quota:{account['account_id']}:{key}:{day}"
        # 原子条件扣减：并发下不会读到同一个余额，也不会扣成负数。
        return self.store.consume_bucket(bucket_key, float(limit))

    @staticmethod
    def _next_day_0005_ms() -> int:
        target = (datetime.now() + timedelta(days=1)).replace(
            hour=0, minute=5, second=0, microsecond=0
        )
        return int(target.timestamp() * 1000)

    # ------------------------------------------------------------ artifacts
    @staticmethod
    def _captcha_screenshot_png(width: int = 640, height: int = 360) -> bytes:
        """生成一张真实可解码的 PNG 截图（纯 stdlib，不依赖 Pillow）。

        内容只是“验证码需人工处理”的占位画面：红色告警条 + 浅灰棋盘面板。
        验收只要求有效 PNG 头、mime=image/png、artifact type=screenshot。
        """
        rows: list[bytes] = []
        for y in range(height):
            line = bytearray((0,))  # PNG filter type 0
            for x in range(width):
                if 24 <= x < width - 24 and 24 <= y < 96:
                    rgb = (178, 34, 34)
                elif 24 <= x < width - 24 and 96 <= y < height - 24:
                    rgb = (250, 250, 250) if ((x // 24) + (y // 24)) % 2 else (232, 232, 232)
                else:
                    rgb = (32, 32, 32)
                line.extend(rgb)
            rows.append(bytes(line))

        def chunk(tag: bytes, data: bytes) -> bytes:
            return (
                struct.pack(">I", len(data))
                + tag
                + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
            )

        ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        body = zlib.compress(b"".join(rows), 9)
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", body)
            + chunk(b"IEND", b"")
        )

    def _write_artifact(
        self,
        task_id: str | None,
        artifact_type: str,
        name: str,
        content: bytes,
        mime: str | None,
    ) -> dict[str, Any]:
        artifact_id = new_id("art_", 16)
        safe_name = "".join(ch if ch.isalnum() or ch in {".", "-", "_"} else "_" for ch in name)[:120]
        rel = Path("channel") / "artifacts" / f"{artifact_id}_{safe_name}"
        target = self.store.db_path.parent / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return self.store.insert_artifact(
            {
                "artifact_id": artifact_id,
                "task_id": task_id,
                "type": artifact_type,
                "name": name,
                "rel_path": rel.as_posix(),
                "sha256": sha256_hex(content),
                "bytes": len(content),
                "mime": mime,
                "expires_at": None,
                "created_at": now_ms(),
            }
        )

    def _emit_readback_artifact(self, task_id: str, result: dict[str, Any], action: str) -> dict[str, Any]:
        payload = {
            "action": action,
            "work_id": result.get("work_id"),
            "share_url": result.get("share_url"),
            "readback_ok": bool(result.get("readback_ok")),
            "checked_at": now_ms(),
            **{k: v for k, v in result.items() if k not in {"work_id", "share_url", "readback_ok", "artifact_id"}},
        }
        return self._write_artifact(
            task_id,
            "readback",
            "readback.json",
            canonical_json(payload).encode("utf-8"),
            "application/json",
        )

    def artifact_path(self, artifact_id: str) -> Path | None:
        artifact = self.store.get_artifact(artifact_id)
        if not artifact:
            return None
        path = (self.store.db_path.parent / artifact["rel_path"]).resolve()
        root = self.store.db_path.parent.resolve()
        if not str(path).startswith(str(root)):
            return None
        return path if path.exists() else None

    def artifact_sha_current(self, artifact: dict[str, Any]) -> str:
        path = self.store.db_path.parent / artifact["rel_path"]
        if path.exists():
            return sha256_hex(path.read_bytes())
        return str(artifact["sha256"])

    # ------------------------------------------------------------ approval
    def _task_view(self, task: dict[str, Any], *, include_steps: bool = True, include_artifacts: bool = True) -> dict[str, Any]:
        return task_view(
            task,
            steps=self.store.list_steps(task["task_id"]) if include_steps else [],
            artifacts=self.store.list_artifacts(task["task_id"]) if include_artifacts else [],
            approval=self.store.latest_approval_for_task(task["task_id"])
            if task.get("approval_id") or task["state"] == "waiting_approval"
            else None,
        )

    def _execute_with_token(
        self,
        task: dict[str, Any],
        token: str,
        principal: Principal,
    ) -> dict[str, Any]:
        if task["state"] == "succeeded":
            return self._task_handle(task, deduplicated=True)
        token_hash = hash_approval_token(token)
        approval = self.store.get_approval_by_hash(token_hash)
        if not approval:
            raise ChannelError(
                -32011,
                "needs_confirmation",
                "approval token is unknown or already used",
                hint="call dispatch.approve again to issue a new one-time token",
            )
        if approval["task_id"] != task["task_id"]:
            raise ChannelError(-32021, "approval_mismatch", "token is bound to another task")
        if approval["decision"] != "approve":
            raise ChannelError(-32021, "approval_mismatch", f"token decision is {approval['decision']}")
        if int(approval["expires_at"]) < now_ms():
            raise ChannelError(-32011, "needs_confirmation", "approval token expired")
        if approval.get("used_at"):
            raise ChannelError(-32011, "needs_confirmation", "approval token already used")
        if approval["args_hash"] != task["args_hash"]:
            raise ChannelError(-32021, "approval_mismatch", "args_hash changed since approval")
        if approval["content_sha256"] != task["content_sha256"]:
            self._approval_mismatch(task)
        if task.get("content_artifact_id"):
            artifact = self.store.get_artifact(task["content_artifact_id"])
            if artifact and self.artifact_sha_current(artifact) != approval["content_sha256"]:
                self._approval_mismatch(task)
        scope = approval.get("scope_json") or {}
        if scope.get("account_id") and scope["account_id"] != task["account_id"]:
            raise ChannelError(-32021, "approval_mismatch", "token account_id mismatch")
        self.store.mark_approval_used(approval["approval_id"])
        self.store.append_audit(
            actor_type=principal.actor_type,
            actor_id=principal.actor_id,
            action="task.approval_token.used",
            task_id=task["task_id"],
            result_code="ok",
            detail={"approval_id": approval["approval_id"]},
        )
        if task["state"] == "waiting_approval":
            task = self.store.transition(
                task["task_id"],
                "queued",
                event="approval.execute",
                actor_type=principal.actor_type,
                actor_id=principal.actor_id,
            )
        return self._task_handle(self._run_task(task["task_id"]))

    def _approval_mismatch(self, task: dict[str, Any]) -> None:
        fields = {
            "wait_reason": "verify_required",
            "error_code": "approval_mismatch",
            "error_message": "content hash changed after approval",
        }
        if task["state"] in {"queued", "running"}:
            try:
                self.store.transition(
                    task["task_id"],
                    "waiting_approval",
                    event="approval.mismatch",
                    fields=fields,
                )
            except InvalidTransition:
                self.store.update_task(task["task_id"], **fields)
        else:
            self.store.update_task(task["task_id"], **fields)
        self.store.append_audit(
            actor_type="system",
            actor_id="channel-service",
            action="task.approval_mismatch",
            task_id=task["task_id"],
            result_code="approval_mismatch",
            detail={"content_sha256": task.get("content_sha256")},
        )
        raise ChannelError(
            -32021,
            "approval_mismatch",
            "content_sha256 does not match the approved artifact",
            http_status=409,
        )

    # ----------------------------------------------------------- dispatch tools
    def _tool_dispatch_create_task(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        account = self._account(args, args["platform"])
        steps = list(args.get("steps") or [])
        risk = "high" if any(step.get("requires_approval") for step in steps) else (
            "high" if args["intent"] in HIGH_INTENTS else "write"
        )
        idem = str(args["idempotency_key"])
        existing = self.store.get_task_by_idempotency(idem)
        if existing:
            return self._task_handle(existing, deduplicated=True)
        content_artifact_id = args.get("content_artifact_id")
        content_sha = None
        if content_artifact_id:
            artifact = self.store.get_artifact(str(content_artifact_id))
            if not artifact:
                raise ChannelError(-32004, "not_found", f"artifact not found: {content_artifact_id}")
            content_sha = artifact["sha256"]
        normalized = self._normalized_args(args)
        dedupe = sha256_hex(
            f"{args['platform']}|{account['account_id']}|{args['intent']}|{canonical_json(normalized)}"
        )
        spec = {
            "intent": args["intent"],
            "action": args["intent"],
            "risk": risk,
            "platform": args["platform"],
            "quota": args["intent"],
            "title": args["title"],
            "content_text": None,
            "preview": {"steps": steps},
            "plan": [str(step["name"]) for step in steps],
        }
        task = self._insert_task(
            principal,
            "dispatch.create_task",
            args,
            spec,
            account,
            idem,
            dedupe,
            content_sha256=content_sha,
            content_artifact_id=str(content_artifact_id) if content_artifact_id else None,
        )
        task["steps_json"] = steps
        self.store.update_task(task["task_id"], steps_json=steps)
        if risk == "high":
            return {
                "task_id": task["task_id"],
                "state": task["state"],
                "risk": risk,
                "approval": {
                    "required": True,
                    "content_sha256": task.get("content_sha256"),
                }
                if task["state"] == "waiting_approval"
                else None,
                "estimated_start_at": task.get("scheduled_at"),
                "deduplicated": False,
            }
        # P0 只建任务，不在 tools/call 内同步执行编排任务；worker 由后续版本接管。
        return {
            "task_id": task["task_id"],
            "state": task["state"],
            "risk": risk,
            "approval": None,
            "estimated_start_at": task.get("scheduled_at"),
            "deduplicated": False,
        }

    def _run_generic(self, task_id: str) -> dict[str, Any]:
        task = self.store.get_task(task_id)
        if not task or task["state"] != "queued":
            return task or {}
        task = self.store.transition(task_id, "running", event="worker.generic", fields={"started_at": now_ms()})
        for seq, planned in enumerate(task.get("steps_json") or [], start=1):
            self.store.insert_step(
                {
                    "step_id": new_id("stp_", 12),
                    "task_id": task_id,
                    "seq": seq,
                    "name": planned.get("name") or f"step_{seq}",
                    "adapter": planned.get("adapter") or "fake",
                    "state": "succeeded",
                    "started_at": now_ms(),
                    "finished_at": now_ms(),
                }
            )
        return self.store.transition(
            task_id,
            "succeeded",
            event="worker.generic.succeeded",
            fields={"finished_at": now_ms(), "result_json": {"ok": True, "fake": True}},
        )

    def _tool_dispatch_get_task(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        task = self._task_or_404(str(args["task_id"]))
        return {
            "task": self._task_view(
                task,
                include_steps=bool(args.get("include_steps", True)),
                include_artifacts=bool(args.get("include_artifacts", True)),
            )
        }

    def _tool_dispatch_list_tasks(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        limit = int(args.get("limit") or 20)
        offset = self._cursor_offset(args.get("cursor"))
        rows, has_more = self.store.list_tasks(
            state=args.get("state"),
            platform=args.get("platform"),
            account_id=args.get("account_id"),
            since=args.get("since"),
            limit=limit,
            offset=offset,
        )
        return {
            "items": [self._task_view(row, include_steps=False, include_artifacts=False) for row in rows],
            "next_cursor": self._offset_cursor(offset + limit) if has_more else None,
            "has_more": has_more,
        }

    def _tool_dispatch_approve(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        task = self._task_or_404(str(args["task_id"]))
        if task["state"] != "waiting_approval":
            raise ChannelError(
                -32602,
                "invalid_transition",
                f"task is {task['state']}, not waiting_approval",
                http_status=409,
            )
        content_sha = str(args["content_sha256"])
        if content_sha != task.get("content_sha256"):
            raise ChannelError(-32021, "approval_mismatch", "content_sha256 does not match task")
        if task.get("content_artifact_id"):
            artifact = self.store.get_artifact(task["content_artifact_id"])
            if artifact and self.artifact_sha_current(artifact) != content_sha:
                raise ChannelError(-32021, "approval_mismatch", "artifact content changed")
        confirm = str(args["confirm_word"]).lower()
        if not content_sha.lower().startswith(confirm):
            raise ChannelError(
                -32602,
                "invalid_params",
                "confirm_word must be the first 6+ chars of content_sha256",
            )
        decision = str(args["decision"])
        approval_id = new_id("apv_", 12)
        expires_at = now_ms() + APPROVAL_TTL_MS
        token = ""
        token_hash = ""
        if decision == "approve":
            token = new_approval_token()
            token_hash = hash_approval_token(token)
        else:
            token_hash = sha256_hex(f"{decision}:{approval_id}:{now_ms()}")
        scope = {
            "account_id": task["account_id"],
            "task_id": task["task_id"],
            "args_hash": task["args_hash"],
            "content_sha256": content_sha,
            "platform": task["platform"],
        }
        approval = self.store.insert_approval(
            {
                "approval_id": approval_id,
                "task_id": task["task_id"],
                "decision": decision,
                "approved_by": principal.actor_id,
                "content_sha256": content_sha,
                "args_hash": task["args_hash"],
                "scope_json": scope,
                "token_hash": token_hash,
                "expires_at": expires_at,
                "used_at": None,
                "reason": args.get("reason"),
                "created_at": now_ms(),
            }
        )
        if decision == "approve":
            self.store.update_task(task["task_id"], approval_id=approval_id)
            self.store.transition(
                task["task_id"],
                "queued",
                event="approval.approve",
                actor_type=principal.actor_type,
                actor_id=principal.actor_id,
                fields={"wait_reason": None, "approval_id": approval_id},
            )
        elif decision == "reject":
            self.store.transition(
                task["task_id"],
                "failed",
                event="approval.reject",
                actor_type=principal.actor_type,
                actor_id=principal.actor_id,
                fields={
                    "error_code": "approval_rejected",
                    "error_message": args.get("reason") or "rejected",
                    "finished_at": now_ms(),
                },
            )
        else:  # revise
            self.store.transition(
                task["task_id"],
                "waiting_approval",
                event="approval.revise",
                actor_type=principal.actor_type,
                actor_id=principal.actor_id,
                fields={"wait_reason": "content_approval"},
            )
        self.store.append_audit(
            actor_type=principal.actor_type,
            actor_id=principal.actor_id,
            action="task.approve",
            task_id=task["task_id"],
            result_code="ok",
            detail={"decision": decision, "approval_id": approval_id, "content_sha256": content_sha},
        )
        out = {"approval_id": approval.get("approval_id", approval_id), "expires_at": expires_at}
        if decision == "approve":
            out["approval_token"] = token
        return out

    def _tool_dispatch_cancel(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        task = self._task_or_404(str(args["task_id"]))
        if task["state"] in {"succeeded", "failed", "rolled_back", "cancelled"}:
            raise ChannelError(
                -32602,
                "invalid_transition",
                f"cannot cancel task in state {task['state']}",
                http_status=409,
            )
        updated = self.store.transition(
            task["task_id"],
            "cancelled",
            event="human.cancel",
            actor_type=principal.actor_type,
            actor_id=principal.actor_id,
            fields={"finished_at": now_ms(), "error_code": "cancelled", "error_message": args.get("reason")},
        )
        return {"task_id": updated["task_id"], "state": "cancelled"}

    def _tool_dispatch_retry(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        task = self._task_or_404(str(args["task_id"]))
        if task["state"] not in {"failed", "cancelled"}:
            raise ChannelError(
                -32602,
                "invalid_transition",
                f"retry only supports failed/cancelled, got {task['state']}",
                http_status=409,
            )
        spec = {
            "intent": task["intent"],
            "action": str((task.get("args_json") or {}).get("_action") or task["intent"]),
            "risk": task["risk"],
            "platform": task["platform"],
            "quota": str((task.get("args_json") or {}).get("_quota") or task["intent"]),
            "title": task["title"],
            "content_text": None,
            "preview": (task.get("result_json") or {}).get("preview") or {},
            "plan": [step["name"] for step in task.get("steps_json") or []],
        }
        new_key = f"retry:{task['task_id']}:{now_ms()}"[:64]
        account = self.store.get_account(task["account_id"]) or {
            "account_id": task["account_id"],
            "platform": task["platform"],
            "channel_mode": task["channel_mode"],
        }
        new_task = self._insert_task(
            principal,
            "dispatch.retry",
            {"idempotency_key": new_key},
            spec,
            account,
            new_key,
            sha256_hex(f"{task['dedupe_key']}|retry|{now_ms()}"),
            parent_task_id=task["task_id"],
            content_sha256=task.get("content_sha256"),
            content_artifact_id=task.get("content_artifact_id"),
        )
        if task.get("args_json"):
            merged = dict(task["args_json"])
            merged["idempotency_key"] = new_key
            self.store.update_task(new_task["task_id"], args_json=merged, args_hash=task["args_hash"])
        return {"task_id": new_task["task_id"], "state": new_task["state"]}

    def _tool_dispatch_rollback(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        if not args.get("confirm"):
            raise ChannelError(-32602, "invalid_params", "confirm=true is required")
        task = self._task_or_404(str(args["task_id"]))
        if task["state"] != "succeeded":
            raise ChannelError(
                -32602,
                "invalid_transition",
                f"rollback only supports succeeded, got {task['state']}",
                http_status=409,
            )
        result = task.get("result_json") or {}
        work_id = result.get("work_id")
        if not work_id:
            raise ChannelError(-32023, "unsupported_capability", "task has no rollback handle")
        deleted = self.adapter.delete(str(work_id))
        checked_at = now_ms()
        gone = bool(deleted.get("gone"))
        if gone:
            try:
                self.adapter.readback(str(work_id))
                gone = False
            except NotFound:
                gone = True
        if gone:
            updated = self.store.transition(
                task["task_id"],
                "rolled_back",
                event="human.rollback",
                actor_type=principal.actor_type,
                actor_id=principal.actor_id,
                fields={"finished_at": checked_at},
            )
            merged = dict(result)
            merged["rollback"] = {"gone": True, "checked_at": checked_at, "reason": args.get("reason")}
            self.store.update_task(task["task_id"], result_json=merged)
            return {
                "task_id": updated["task_id"],
                "state": "rolled_back",
                "readback": {"gone": True, "checked_at": checked_at},
            }
        return {
            "task_id": task["task_id"],
            "state": "failed",
            "readback": {"gone": False, "checked_at": checked_at},
        }

    def _tool_dispatch_emit_artifact(self, principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        content = args.get("content")
        path_value = args.get("path")
        if (content is None) == (path_value is None):
            raise ChannelError(-32602, "invalid_params", "provide exactly one of content/path")
        if content is not None:
            data = str(content).encode("utf-8")
        else:
            path = Path(str(path_value))
            if not path.is_absolute():
                path = self.store.db_path.parent.parent / path
            path = path.resolve()
            allowed_roots = [
                (self.store.db_path.parent).resolve(),
                (self.store.db_path.parent.parent).resolve(),
            ]
            if not any(str(path).startswith(str(root)) for root in allowed_roots):
                raise ChannelError(-32602, "invalid_params", "path is outside the allowed data directory")
            if not path.exists() or not path.is_file():
                raise ChannelError(-32004, "not_found", f"file not found: {path}")
            data = path.read_bytes()
        artifact = self._write_artifact(
            args.get("task_id"),
            str(args["type"]),
            str(args["name"]),
            data,
            args.get("mime"),
        )
        return {
            "artifact_id": artifact["artifact_id"],
            "sha256": artifact["sha256"],
            "bytes": artifact["bytes"],
        }

    # -------------------------------------------------------------- REST view
    def task_detail(self, task_id: str) -> dict[str, Any]:
        task = self._task_or_404(task_id)
        return self._task_view(task, include_steps=True, include_artifacts=True)

    def task_list(
        self,
        *,
        state: str | None = None,
        platform: str | None = None,
        account_id: str | None = None,
        since: int | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        offset = self._cursor_offset(cursor)
        rows, has_more = self.store.list_tasks(
            state=state,
            platform=platform,
            account_id=account_id,
            since=since,
            limit=limit,
            offset=offset,
        )
        return {
            "items": [self._task_view(row, include_steps=False, include_artifacts=False) for row in rows],
            "next_cursor": self._offset_cursor(offset + limit) if has_more else None,
            "has_more": has_more,
        }
