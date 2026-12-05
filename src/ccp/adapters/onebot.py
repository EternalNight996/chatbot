from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections import OrderedDict
from datetime import datetime
from typing import Any, Awaitable, Callable

import httpx

from ..db import Database
from ..ids import new_id, now_ms
from ..ingest import Ingest
from ..services.bots import BotService
from ..services.shift_v2 import select_active_bot
from .base import Adapter

logger = logging.getLogger(__name__)


def _message_id(data: Any) -> Any:
    """OneBot 回执里的 message_id，兼容 data 包一层或平铺两种返回。"""
    if not isinstance(data, dict):
        return None
    inner = data.get("data")
    if isinstance(inner, dict) and inner.get("message_id") is not None:
        return inner.get("message_id")
    if data.get("message_id") is not None:
        return data.get("message_id")
    return None


def _mentions(message: Any) -> list[str]:
    if not isinstance(message, list):
        return []
    found: list[str] = []
    for segment in message:
        if isinstance(segment, dict) and segment.get("type") == "at":
            qq = str((segment.get("data") or {}).get("qq") or "")
            if qq:
                found.append(qq)
    return found


def _text_of(message: Any) -> str:
    if isinstance(message, str):
        return message
    if isinstance(message, list):
        parts = []
        for segment in message:
            if not isinstance(segment, dict):
                continue
            if segment.get("type") == "text":
                data = segment.get("data") or {}
                parts.append(str(data.get("text") or ""))
        return "".join(parts)
    return ""


def _bot_at_names(bot: dict) -> list[str]:
    """机器人可被纯文本 @ 的名字：名称、昵称、显式别名、QQ 号。"""
    cfg = (bot or {}).get("config") or {}
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except json.JSONDecodeError:
            cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    names = [str((bot or {}).get("name") or ""), str(cfg.get("nickname") or "")]
    for key in ("at_names", "aliases"):
        raw = cfg.get(key)
        if isinstance(raw, str):
            raw = [raw]
        if isinstance(raw, (list, tuple, set)):
            names.extend(str(item) for item in raw)
    names.append(str(cfg.get("self_id") or ""))
    out: list[str] = []
    seen: set[str] = set()
    for name in sorted(names, key=len, reverse=True):
        clean = name.strip().lstrip("@＠")
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            out.append(clean)
    return out


def _plain_mentions(text: str, bot: dict) -> list[str]:
    """识别 ``@小梦`` / ``＠小梦`` 这类纯文本 @（OneBot 只给 text 段时）。"""
    raw = str(text or "")
    if not raw:
        return []
    found: list[str] = []
    for name in _bot_at_names(bot):
        pattern = r"[@＠]\s*" + re.escape(name) + r"(?=$|[\s，。；：！？、）】》])"
        if re.search(pattern, raw, re.I):
            found.append(name)
    return found


class OneBotAdapter(Adapter):
    """OneBot v11 (NapCat / Lagrange / LLOneBot) HTTP adapter.

    Inbound: an OneBot implementation POSTs events to /api/onebot/event.
    Outbound: this adapter calls {base_url}/send_group_msg and /send_private_msg.
    """

    name = "onebot"

    def __init__(
        self,
        ingest: Ingest,
        db: Database,
        bots: BotService,
        base_url: str,
        token: str = "",
        *,
        timeout: float = 10.0,
        client: httpx.AsyncClient | None = None,
        queue_maxsize: int = 1000,
        dedupe_maxsize: int = 4096,
        drain_budget: float = 2.0,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._ingest = ingest
        self._db = db
        self._bots = bots
        self._base = base_url.rstrip("/")
        self._token = token
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._queue_maxsize = queue_maxsize
        self._dedupe_maxsize = dedupe_maxsize
        self._drain_budget = drain_budget
        self._now_fn = now_fn or datetime.now
        self._queue: asyncio.Queue[tuple[dict, dict, str, float, str | None]] | None = None
        self._worker: asyncio.Task[None] | None = None
        self._closed = False
        # 入站去重：key=(self_id, post_type, message_id)，进程内 LRU。
        # 只是第一道闸门；messages 表的 (bot_id, platform_msg_id) 唯一约束继续做跨重启兜底。
        self._seen: OrderedDict[tuple[str, str, str], None] = OrderedDict()
        self._send_observer: Callable[[bool], Awaitable[None]] | None = None
        self._inbound_observer: Callable[[float], Awaitable[None]] | None = None

    def set_send_observer(self, observer: Callable[[bool], Awaitable[None]] | None) -> None:
        """发送结果观察者（供告警统计失败率，不影响发送本身）。"""
        self._send_observer = observer

    async def _report_send(self, ok: bool) -> None:
        if self._send_observer is None:
            return
        try:
            await self._send_observer(ok)
        except Exception:  # pragma: no cover - 告警失败不能影响发送
            logger.debug("onebot send observer failed", exc_info=True)

    def set_inbound_observer(self, observer: Callable[[float], Awaitable[None]] | None) -> None:
        """入站耗时观察者（从入队到写库完成，供 inbound_timeout 告警）。"""
        self._inbound_observer = observer

    async def _report_inbound(self, elapsed: float) -> None:
        if self._inbound_observer is None:
            return
        try:
            await self._inbound_observer(elapsed)
        except Exception:  # pragma: no cover - 告警失败不能影响入站
            logger.debug("onebot inbound observer failed", exc_info=True)

    async def start(self) -> None:
        self._closed = False
        self._ensure_worker()
        logger.info("onebot adapter ready (base=%s)", self._base)

    async def stop(self) -> None:
        self._closed = True
        task, self._worker = self._worker, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self._drain()
        self._queue = None
        try:
            await self._client.aclose()
        except Exception:  # pragma: no cover - defensive
            pass

    # ------------------------------------------------------------ ingest pipe
    def _ensure_worker(self) -> asyncio.Queue[tuple[dict, dict, str, float, str | None]]:
        if self._queue is None:
            self._queue = asyncio.Queue(maxsize=self._queue_maxsize)
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run(), name="ccp-onebot-ingest")
        return self._queue

    async def _run(self) -> None:
        queue = self._queue
        assert queue is not None
        while True:
            bot, payload, kind, enqueued_at, skipped = await queue.get()
            try:
                await self._deliver(bot, payload, kind, skipped)
            except asyncio.CancelledError:
                logger.warning("onebot ingest stopped mid-event (kind=%s)", kind)
                raise
            except Exception:  # 单条事件失败不能拖垮 worker
                logger.exception("onebot ingest failed (kind=%s)", kind)
                self._forget(payload)
            finally:
                await self._report_inbound(time.monotonic() - enqueued_at)
                queue.task_done()

    async def _drain(self) -> None:
        """停服时尽量把队列里剩余事件写完，超过预算就丢弃并告警。"""
        queue = self._queue
        if queue is None:
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._drain_budget
        while True:
            try:
                bot, payload, kind, enqueued_at, skipped = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            remaining = deadline - loop.time()
            if remaining <= 0:
                logger.warning(
                    "onebot ingest drain budget exhausted; %d event(s) dropped",
                    queue.qsize() + 1,
                )
                return
            try:
                await asyncio.wait_for(
                    self._deliver(bot, payload, kind, skipped), timeout=remaining
                )
            except Exception as exc:  # 超时/写库失败都不阻塞停服
                logger.warning("onebot ingest drain failed (kind=%s): %r", kind, exc)
            finally:
                await self._report_inbound(time.monotonic() - enqueued_at)
                queue.task_done()

    # ------------------------------------------------------------- inbound
    async def _resolve_bot(self, self_id: Any, payload: dict | None = None) -> tuple[dict | None, str]:
        """同 self_id 多行时按当前时间选当班；非当班返回代表行 + off_shift。"""
        rows = await self._db.query(
            "SELECT id, name, platform, transport, config, work_state,"
            " shift_id, shift_start, shift_end, shift_label, shift_active, shift_explicit"
            " FROM bots WHERE transport = 'onebot' ORDER BY created_at ASC, id ASC"
        )
        matched: list[dict] = []
        for row in rows:
            try:
                config = json.loads(row.get("config") or "{}")
            except json.JSONDecodeError:
                config = {}
            if str(config.get("self_id") or "") == str(self_id):
                matched.append(row)
        if not matched:
            # 兼容没有 self_id 的旧单 bot：仍落到第一行。
            return (rows[0], "active") if rows else (None, "off_shift")
        return select_active_bot(matched, self._now_fn())

    async def handle_event(self, payload: dict) -> dict:
        """Webhook 入口：只做快速判定 + 入队，不在这里 await ingest/LLM。"""
        post_type = payload.get("post_type")
        self_id = payload.get("self_id")
        bot, shift_state = await self._resolve_bot(self_id, payload)
        if bot is None:
            return {"ok": False, "reason": "no_onebot_bot"}

        if post_type == "message" and payload.get("message_type") in {"group", "private"}:
            text = _text_of(payload.get("message")) or str(payload.get("raw_message") or "")
            if not text.strip():
                return {"ok": True, "skipped": "non_text"}
            # paused/off_shift 都只表示「不回复」，消息仍入队落库并写
            # message.received，payload 标记 skipped，供事后审计与看板统计。
            paused = (bot.get("work_state") or "working") == "paused"
            skipped = "paused" if paused else ("off_shift" if shift_state == "off_shift" else None)
            queued = self._enqueue(bot, payload, "message.received", skipped=skipped)
            if skipped and queued.get("ok"):
                return {"ok": True, "skipped": skipped}
            return queued

        if post_type == "notice" and payload.get("notice_type") in {"group_recall", "friend_recall"}:
            return self._enqueue(bot, payload, "message.recalled")

        return {"ok": True, "ignored": str(post_type)}

    def _dedupe_key(self, payload: dict) -> tuple[str, str, str] | None:
        message_id = payload.get("message_id")
        if message_id is None:
            return None
        return (str(payload.get("self_id")), str(payload.get("post_type")), str(message_id))

    def _forget(self, payload: dict) -> None:
        key = self._dedupe_key(payload)
        if key is not None:
            self._seen.pop(key, None)

    def _enqueue(
        self, bot: dict, payload: dict, kind: str, *, skipped: str | None = None
    ) -> dict:
        if self._closed:
            return {"ok": False, "busy": True}
        key = self._dedupe_key(payload)
        if key is not None and key in self._seen:
            self._seen.move_to_end(key)
            return {"ok": True, "skipped": "duplicate"}

        queue = self._ensure_worker()
        try:
            queue.put_nowait((bot, payload, kind, time.monotonic(), skipped))
        except asyncio.QueueFull:
            logger.warning(
                "onebot ingest queue full (%d); rejecting event kind=%s", self._queue_maxsize, kind
            )
            return {"ok": False, "busy": True}

        # 只有真正入队成功才记入去重表：队列满后的重试仍有机会被处理。
        if key is not None:
            self._seen[key] = None
            while len(self._seen) > self._dedupe_maxsize:
                self._seen.popitem(last=False)
            self._seen.move_to_end(key)

        return {"ok": True, "event": kind}

    async def _deliver(
        self, bot: dict, payload: dict, kind: str, skipped: str | None = None
    ) -> None:
        if kind == "message.recalled":
            events = [self._recalled_event(bot, payload)]
        else:
            events = [self._received_event(bot, payload, skipped=skipped)]
        await self._ingest.emit(events)

    @staticmethod
    def _received_event(bot: dict, payload: dict, *, skipped: str | None = None) -> dict:
        self_id = payload.get("self_id")
        message_type = payload["message_type"]
        sender = payload.get("sender") or {}
        user_id = payload.get("user_id")
        text = _text_of(payload.get("message")) or str(payload.get("raw_message") or "")
        mentions = _mentions(payload.get("message"))
        plain = _plain_mentions(text, bot)
        if plain and str(self_id) not in mentions:
            mentions = [*mentions, str(self_id)]
        at_me = str(self_id) in mentions or bool(plain)
        if message_type == "group":
            group_id = payload.get("group_id")
            session_id = f"qq:group:{group_id}"
            chat = {"type": "group", "name": str(group_id)}
        else:
            session_id = f"qq:private:{user_id}"
            chat = {"type": "private"}
        is_bot = bool(payload.get("is_bot") or sender.get("is_bot") or False)
        body = {
            "text": text,
            "platform_msg_id": str(payload.get("message_id")),
            "at_me": at_me,
            "mentions": mentions,
            "is_bot": is_bot,
            "user": {
                "id": str(user_id),
                "name": sender.get("card") or sender.get("nickname") or str(user_id),
                "is_bot": is_bot,
            },
            "chat": chat,
        }
        if skipped:
            body["skipped"] = skipped
        return {
            "ts": int(payload.get("time") or 0) * 1000 or now_ms(),
            "bot_id": bot["id"],
            "platform": "qq",
            "kind": "message.received",
            "session_id": session_id,
            "trace_id": new_id("tr"),
            "level": "info",
            "payload": body,
        }

    @staticmethod
    def _recalled_event(bot: dict, payload: dict) -> dict:
        sender = payload.get("sender") or {}
        return {
            "ts": now_ms(),
            "bot_id": bot["id"],
            "platform": "qq",
            "kind": "message.recalled",
            "session_id": (
                f"qq:group:{payload.get('group_id')}"
                if payload.get("group_id")
                else f"qq:private:{payload.get('user_id')}"
            ),
            "trace_id": new_id("tr"),
            "level": "warn",
            "payload": {
                "platform_msg_id": str(payload.get("message_id")),
                "user": {
                    "id": str(payload.get("user_id")),
                    "name": sender.get("card") or sender.get("nickname") or str(payload.get("user_id")),
                },
            },
        }

    # ------------------------------------------------------------ outbound
    def _bot_endpoint(self, bot: dict) -> tuple[str, str]:
        """每个机器人可以有自己的 OneBot 端点/令牌；缺省回落到全局驱动。"""
        cfg = {}
        raw = (bot or {}).get("config")
        if isinstance(raw, dict):
            cfg = raw
        elif isinstance(raw, str):
            try:
                cfg = json.loads(raw or "{}")
            except json.JSONDecodeError:
                cfg = {}
        base = str(cfg.get("onebot_url") or (bot or {}).get("endpoint") or self._base or "").rstrip("/")
        token = str(cfg.get("onebot_token") or self._token or "")
        return base, token

    async def _post(
        self,
        action: str,
        payload: dict,
        *,
        base: str | None = None,
        token: str | None = None,
    ) -> dict:
        target = (base or self._base or "").rstrip("/")
        if not target:
            # 绝不把 action 发成相对路径（/send_group_msg）：
            # 调用方必须给 bot.config.onebot_url 或全局 CCP_ONEBOT_URL。
            raise RuntimeError("onebot_endpoint_missing")
        auth = self._token if token is None else token
        headers = {"content-type": "application/json"}
        if auth:
            headers["authorization"] = f"Bearer {auth}"
        track_send = action.startswith("send_")
        try:
            response = await self._client.post(f"{target}/{action}", json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            if isinstance(data, dict) and data.get("status") == "failed":
                raise RuntimeError(str(data.get("wording") or data.get("message") or "onebot_action_failed"))
        except Exception:
            if track_send:
                await self._report_send(False)
            raise
        if track_send:
            await self._report_send(True)
        return data

    async def _bot_config(self, bot_id: str) -> dict:
        row = await self._db.query_one("SELECT config FROM bots WHERE id = ?", [bot_id])
        try:
            return json.loads((row or {}).get("config") or "{}")
        except json.JSONDecodeError:
            return {}

    async def invoke(self, action: str, bot: dict, args: dict, *, command_id: str | None = None) -> dict:
        base, token = self._bot_endpoint(bot)
        if action in {"message.send", "news.publish"}:
            config = await self._bot_config(bot["id"])
            text = (
                f"【今日新闻】{args.get('headline')}"
                if action == "news.publish"
                else str(args.get("text") or "")
            )
            segments = args.get("segments")
            if isinstance(segments, list) and segments:
                payload_message = segments
            else:
                payload_message = [{"type": "text", "data": {"text": text}}]
            reply_to = str(args.get("reply_to") or "")
            if reply_to and not any(seg.get("type") == "reply" for seg in payload_message):
                payload_message = [{"type": "reply", "data": {"id": reply_to}}] + payload_message
            session_id = str(args.get("session_id") or "")
            groups = list(args.get("group_ids") or config.get("groups") or [])
            users = list(args.get("user_ids") or config.get("users") or [])
            if not groups and not users:
                # v1.6.0：群白名单唯一来源 group_channels；命令未显式给目标时
                # 用该 bot 已授权的群作为默认目标。
                try:
                    rows = await self._db.query(
                        "SELECT group_id FROM group_channels WHERE bot_id = ? AND enabled = 1"
                        " ORDER BY group_id",
                        [bot["id"]],
                    )
                    groups = [str(row.get("group_id")) for row in rows if row.get("group_id")]
                except Exception:
                    groups = []
            if session_id.startswith("qq:group:"):
                groups = [int(session_id.rsplit(":", 1)[-1])]
                users = []
            elif session_id.startswith("qq:private:"):
                users = [int(session_id.rsplit(":", 1)[-1])]
                groups = []
            if not groups and not users:
                raise ValueError("onebot_no_target")
            sent = 0
            chats: list[str] = []
            receipts: list[dict] = []
            for group_id in groups[:5]:
                data = await self._post(
                    "send_group_msg",
                    {"group_id": int(group_id), "message": payload_message},
                    base=base,
                    token=token,
                )
                sent += 1
                chats.append(f"group:{group_id}")
                receipts.append({"chat": f"group:{group_id}", "message_id": _message_id(data)})
            for user_id in users[:5]:
                data = await self._post(
                    "send_private_msg",
                    {"user_id": int(user_id), "message": payload_message},
                    base=base,
                    token=token,
                )
                sent += 1
                chats.append(f"private:{user_id}")
                receipts.append({"chat": f"private:{user_id}", "message_id": _message_id(data)})
            return {"ok": True, "sent": sent, "chats": chats, "receipts": receipts, "text": text[:80]}

        if action == "message.recall":
            message_id = args.get("message_id")
            if not message_id:
                return {"ok": False, "error": "message_id_missing"}
            try:
                data = await self._post("delete_msg", {"message_id": int(message_id)}, base=base, token=token)
            except (TypeError, ValueError):
                data = await self._post("delete_msg", {"message_id": message_id}, base=base, token=token)
            return {"ok": True, "result": data}

        if action in {"bot.enable", "bot.disable"}:
            enabled = action == "bot.enable"
            await self._bots.set_work(bot["id"], enabled, source="command")
            return {"ok": True, "work_state": "working" if enabled else "paused"}

        if action == "persona.update":
            result = await self._bots.set_persona(bot["id"], str(args.get("text") or ""), source="command")
            return {"ok": True, "revision": result["revision"]}

        if action == "antirevoke.toggle":
            enabled = bool(args.get("enabled", True))
            await self._bots.set_antirevoke(bot["id"], enabled)
            return {"ok": True, "antirevoke_enabled": enabled}

        if action in {"set_qq_profile", "set_group_card"}:
            # NapCat / Lagrange 都支持这两个 action；参数原样转给协议端。
            return await self._post(action, args, base=base, token=token)

        if action in {"_send_group_notice", "_get_group_notice"}:
            # 群公告（NapCat 扩展 action）：写入用 group_id/content/type/pinned，
            # 读回用 group_id；参数原样透传，返回协议端原始回执供逐字比对。
            return await self._post(action, args, base=base, token=token)

        if action in {
            "get_login_info", "get_friend_list", "get_group_list", "get_group_member_list",
            "get_group_info", "get_stranger_info",
            "fetch_custom_face_detail", "add_custom_face", "delete_custom_face", "send_custom_face",
        }:
            return await self._post(action, args, base=base, token=token)

        if action == "bot.restart":
            return {"ok": True, "restarted": False, "reason": "onebot_restart_not_supported"}

        return {"ok": True, "action": action}