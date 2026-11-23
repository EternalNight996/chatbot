"""渠道适配器协议与 P0 假适配器。"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


class AdapterError(RuntimeError):
    code = "adapter_error"


class RateLimited(AdapterError):
    code = "rate_limited"

    def __init__(self, retry_after_ms: int = 2000, message: str = "rate_limited") -> None:
        super().__init__(message)
        self.retry_after_ms = int(retry_after_ms)


class CaptchaRequired(AdapterError):
    code = "manual_captcha"


class NotFound(AdapterError):
    code = "not_found"


@runtime_checkable
class ChannelAdapter(Protocol):
    name: str
    platform: str
    channel_mode: str

    def capabilities(self, account_id: str) -> list[str]: ...

    def publish(self, account: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]: ...

    def readback(self, work_id: str) -> dict[str, Any]: ...

    def delete(self, work_id: str) -> dict[str, Any]: ...


from .fake import FakeAdapter  # noqa: E402  (classes above must exist first)

__all__ = [
    "AdapterError",
    "RateLimited",
    "CaptchaRequired",
    "NotFound",
    "ChannelAdapter",
    "FakeAdapter",
]
