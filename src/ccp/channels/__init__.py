"""渠道接入层（v1.7.0）。

统一协议见 :mod:`ccp.channels.base`；5 个真适配器 + 3 个半适配器 + 13 平台
capability 矩阵。任何凭证都只从 ``bots.config.credentials`` 加密字段读取。
"""
from __future__ import annotations

from .base import (
    ChannelAdapter,
    ChannelCapability,
    ChannelError,
    InboundMessage,
    SendResult,
)
from .capabilities import CAPABILITIES, capability_of, matrix, matrix_json, normalize_platform
from .registry import ChannelRegistry, PLATFORM_ADAPTERS
from .security import CredentialVault

__all__ = [
    "CAPABILITIES",
    "ChannelAdapter",
    "ChannelCapability",
    "ChannelError",
    "ChannelRegistry",
    "CredentialVault",
    "InboundMessage",
    "PLATFORM_ADAPTERS",
    "SendResult",
    "capability_of",
    "matrix",
    "matrix_json",
    "normalize_platform",
]
