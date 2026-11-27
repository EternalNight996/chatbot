"""三把 Bearer token 与一次性审批 token。

- collector / publisher / approver 从环境变量读取；本地可放 ``config/channel.env``。
- 日志只允许出现 token 前 4 位 + sha256 前 8 位，绝不出现完整 token。
- 审批 token 只在签发时返回一次，DB 只存 sha256。
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LOG = logging.getLogger("ccp.channel.tokens")

COLLECTOR_SCOPES: tuple[str, ...] = (
    "channel:read:douyin",
    "channel:read:xhs",
    "channel:read:wechat",
    "channel:read",
)
PUBLISHER_SCOPES: tuple[str, ...] = (
    *COLLECTOR_SCOPES,
    "channel:write:*",
    "dispatch:write",
    "dispatch:read",
)
APPROVER_SCOPES: tuple[str, ...] = ("channel:approve", "dispatch:read")

ROLE_SCOPES: dict[str, tuple[str, ...]] = {
    "collector": COLLECTOR_SCOPES,
    "publisher": PUBLISHER_SCOPES,
    "approver": APPROVER_SCOPES,
}

ROLE_ENV: dict[str, str] = {
    "collector": "CCP_CHANNEL_COLLECTOR_TOKEN",
    "publisher": "CCP_CHANNEL_PUBLISHER_TOKEN",
    "approver": "CCP_CHANNEL_APPROVER_TOKEN",
}

APPROVAL_TOKEN_PREFIX = "chp_"
APPROVAL_TTL_MS = 10 * 60 * 1000


def sha256_hex(value: str | bytes) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def token_fingerprint(token: str) -> str:
    """日志安全指纹：前 4 位 + hash 前 8 位。"""
    if not token:
        return "(empty)"
    return f"{token[:4]}…{sha256_hex(token)[:8]}"


def new_approval_token() -> str:
    return APPROVAL_TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_approval_token(token: str) -> str:
    return sha256_hex(token)


def load_env_file(path: str | os.PathLike[str] | None) -> bool:
    """读取 KEY=VALUE 文件；不覆盖已存在的环境变量。"""
    if not path:
        return False
    p = Path(path)
    if not p.exists():
        return False
    loaded = False
    for raw in p.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded = True
    return loaded


@dataclass(slots=True)
class Principal:
    role: str
    token_fingerprint: str
    scopes: tuple[str, ...] = field(default_factory=tuple)
    actor_type: str = "mengbot"

    @property
    def actor_id(self) -> str:
        return f"{self.actor_type}:{self.role}:{self.token_fingerprint}"

    def can(self, scope: str) -> bool:
        for granted in self.scopes:
            if granted == scope:
                return True
            if granted.endswith(":*") and scope.startswith(granted[:-1]):
                return True
        return False

    def can_any(self, scopes: list[str] | tuple[str, ...]) -> bool:
        return any(self.can(scope) for scope in scopes)


class TokenRegistry:
    """常量时间比较三把 token；缺失的角色禁用而不是回退到无鉴权。"""

    def __init__(self, tokens: dict[str, str] | None = None) -> None:
        self._tokens: dict[str, str] = {}
        for role, token in (tokens or {}).items():
            token = (token or "").strip()
            if token:
                self._tokens[role] = token

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "TokenRegistry":
        source = env if env is not None else os.environ
        tokens = {role: source.get(name, "") for role, name in ROLE_ENV.items()}
        return cls(tokens)

    @property
    def roles(self) -> list[str]:
        return sorted(self._tokens)

    def has_any(self) -> bool:
        return bool(self._tokens)

    def authenticate(self, authorization: str | None) -> Principal | None:
        if not authorization:
            return None
        parts = authorization.strip().split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return None
        presented = parts[1].strip()
        if not presented:
            return None
        matched: str | None = None
        for role, expected in self._tokens.items():
            if hmac.compare_digest(presented, expected):
                matched = role
        if matched is None:
            return None
        return Principal(
            role=matched,
            token_fingerprint=token_fingerprint(presented),
            scopes=ROLE_SCOPES[matched],
            actor_type="human" if matched == "approver" else "mengbot",
        )


def describe_tokens(registry: TokenRegistry) -> list[dict[str, Any]]:
    """给健康检查/启动日志用：只有角色与是否配置，不含 token。"""
    return [
        {"role": role, "configured": role in registry.roles}
        for role in ("collector", "publisher", "approver")
    ]
