"""统一渠道适配协议。

OneBot / QQ 官方适配器历史上各自实现 ``start/stop/invoke``，入站与出站
耦合在具体协议里。本模块抽出控制面真正需要的六件事：

    start / stop / send_text / send_image / on_message / health

适配器只负责协议翻译：验签、去重、限流退避、重连都在适配器内部完成，
入站消息通过 ``on_inbound`` 回调交给注册表写事件，绝不直接写库。
"""
from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from ..ids import new_id, now_ms

InboundSink = Callable[[list["InboundMessage"]], Awaitable[None]]
EventSink = Callable[[dict], Awaitable[None]]


@dataclass(slots=True)
class ChannelCapability:
    """一个渠道平台对外承诺的能力；写进 capability 矩阵。"""

    platform: str
    label: str
    official_api: bool
    requires_approval: bool
    can_send_text: bool
    can_send_image: bool
    can_receive: bool
    notes: str
    status: str = "ready"  # ready | requires_approval | not_supported
    live: bool = True

    def as_dict(self) -> dict:
        return {
            "platform": self.platform,
            "label": self.label,
            "official_api": self.official_api,
            "requires_approval": self.requires_approval,
            "can_send_text": self.can_send_text,
            "can_send_image": self.can_send_image,
            "can_receive": self.can_receive,
            "notes": self.notes,
            "status": self.status,
            "live": self.live,
        }


@dataclass(slots=True)
class InboundMessage:
    """协议无关的入站消息。"""

    platform: str
    session_id: str
    platform_msg_id: str
    text: str
    user_id: str = ""
    user_name: str = ""
    chat_type: str = "private"  # private | group | channel
    chat_name: str = ""
    at_me: bool = False
    mentions: list[str] = field(default_factory=list)
    is_bot: bool = False
    image_urls: list[str] = field(default_factory=list)
    reply_to: str | None = None
    raw: dict = field(default_factory=dict)

    def event(self, bot: dict) -> dict:
        payload: dict[str, Any] = {
            "text": self.text,
            "platform_msg_id": self.platform_msg_id,
            "at_me": bool(self.at_me),
            "mentions": list(self.mentions),
            "is_bot": bool(self.is_bot),
            "user": {"id": self.user_id, "name": self.user_name, "is_bot": self.is_bot},
            "chat": {"type": self.chat_type, "name": self.chat_name or self.chat_type},
        }
        if self.image_urls:
            payload["images"] = list(self.image_urls)
        if self.reply_to:
            payload["reply_to"] = {"message_id": self.reply_to}
        return {
            "ts": now_ms(),
            "bot_id": bot["id"],
            "platform": _event_platform(self.platform),
            "kind": "message.received",
            "session_id": self.session_id,
            "trace_id": new_id("tr"),
            "level": "info",
            "payload": payload,
        }


def _event_platform(platform: str) -> str:
    """事件表沿用既有 platform 枚举；新渠道归一到产品族。"""
    mapping = {
        "wechat_mp": "wechat",
        "wechat_personal": "wechat",
        "douyin": "douyin",
        "kuaishou": "kuaishou",
        "xiaohongshu": "xiaohongshu",
    }
    return mapping.get(platform, platform)


@dataclass(slots=True)
class SendResult:
    ok: bool
    message_id: str | None = None
    error_code: str | None = None
    retryable: bool = False
    attempts: int = 1
    latency_ms: int = 0
    detail: dict = field(default_factory=dict)

    def as_dict(self, *, include_detail: bool = True) -> dict:
        out = {
            "ok": self.ok,
            "message_id": self.message_id,
            "error_code": self.error_code,
            "retryable": self.retryable,
            "attempts": self.attempts,
            "latency_ms": self.latency_ms,
        }
        if include_detail:
            out["detail"] = self.detail
        return out


class ChannelError(Exception):
    """带稳定错误码的渠道错误；``detail`` 必须已脱敏。"""

    def __init__(
        self,
        code: str,
        message: str = "",
        *,
        retryable: bool = False,
        status: int | None = None,
        retry_after: float | None = None,
        detail: dict | None = None,
    ) -> None:
        self.code = code
        self.retryable = retryable
        self.status = status
        self.retry_after = retry_after
        self.detail = detail or {}
        super().__init__(message or code)


def split_session(session_id: str) -> tuple[str, str, str]:
    """``telegram:chat:123`` -> ``("telegram", "chat", "123")``。"""
    parts = str(session_id or "").split(":", 2)
    if len(parts) != 3 or not parts[0] or not parts[2]:
        raise ChannelError("invalid_session_id", detail={"session_id": str(session_id or "")[:80]})
    return parts[0], parts[1], parts[2]


def chat_id_of(
    session_id: str,
    *,
    kinds: tuple[str, ...] = ("chat", "group", "user", "private", "channel"),
) -> str:
    platform, kind, target = split_session(session_id)
    if kind not in kinds:
        raise ChannelError("invalid_session_id", detail={"kind": kind})
    return target


class ChannelAdapter(ABC):
    """所有渠道适配器的统一契约。"""

    platform: str = "base"
    capability: ChannelCapability

    def __init__(self, config: dict | None = None, *, bot_id: str = "") -> None:
        self.config: dict = dict(config or {})
        self.bot_id = str(bot_id or "")
        self.on_inbound: InboundSink | None = None
        self.on_event: EventSink | None = None
        self._closed = False
        self._started = False
        self._last_error: str | None = None

    # ------------------------------------------------------------- lifecycle
    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    # -------------------------------------------------------------- outbound
    @abstractmethod
    async def send_text(self, session_id: str, text: str, **kwargs: Any) -> SendResult: ...

    @abstractmethod
    async def send_image(self, session_id: str, image: str, **kwargs: Any) -> SendResult: ...

    # --------------------------------------------------------------- inbound
    @abstractmethod
    async def on_message(
        self,
        payload: dict,
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
    ) -> list[InboundMessage]: ...

    # ----------------------------------------------------------------- health
    @abstractmethod
    async def health(self) -> dict: ...

    # ---------------------------------------------------------------- helpers
    async def emit(self, messages: list[InboundMessage]) -> None:
        if messages and self.on_inbound is not None:
            await self.on_inbound(messages)

    async def emit_event(self, event: dict) -> None:
        if self.on_event is not None:
            await self.on_event(event)

    @staticmethod
    def now_ms() -> int:
        return now_ms()

    def status(self) -> dict:
        return {
            "platform": self.platform,
            "bot_id": self.bot_id,
            "started": self._started,
            "last_error": self._last_error,
        }


class ReconnectLoop:
    """可注入 sleep/clock 的重连循环，便于单测断言退避序列。"""

    def __init__(
        self,
        step: Callable[[], Awaitable[Any]],
        *,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        base_delay: float = 0.5,
        max_delay: float = 30.0,
        on_error: Callable[[BaseException, int], None] | None = None,
    ) -> None:
        self._step = step
        self._sleep = sleep
        self._base = max(0.01, float(base_delay))
        self._max = max(self._base, float(max_delay))
        self._on_error = on_error
        self.attempts = 0
        self.delays: list[float] = []
        self.last_error: str | None = None
        self._task: asyncio.Task[Any] | None = None
        self._stopping = False

    def start(self, *, name: str) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.run(), name=name)

    async def stop(self) -> None:
        self._stopping = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def run(self) -> None:
        backoff = self._base
        while not self._stopping:
            try:
                await self._step()
                backoff = self._base
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # 任何一步失败都进入退避，而不是退出循环
                self.attempts += 1
                self.last_error = exc.code if isinstance(exc, ChannelError) else exc.__class__.__name__
                if self._on_error is not None:
                    self._on_error(exc, self.attempts)
                delay = (
                    exc.retry_after
                    if isinstance(exc, ChannelError) and exc.retry_after
                    else backoff
                )
                delay = min(max(0.0, float(delay)), self._max)
                self.delays.append(delay)
                await self._sleep(delay)
                backoff = min(self._max, max(self._base, backoff * 2))


def elapsed_ms(started: float) -> int:
    return max(0, int((time.monotonic() - started) * 1000))
