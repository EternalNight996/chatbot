"""渠道公共设施：限流退避、幂等去重、凭证加密。

三条硬约束：
1. 只打调用方给的 base_url（生产是官方域名，单测是本机 mock server）；
2. 错误信息不携带完整 URL / 响应体，避免把 bot token 写进日志；
3. 凭证只在运行时解密进内存，任何 ``status`` / API 响应只给 last4。
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import stat
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from cryptography.fernet import Fernet, InvalidToken

from .base import ChannelError

# --------------------------------------------------------------------- retry


@dataclass(slots=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: float = 0.2
    max_delay: float = 5.0

    def delay_for(self, attempt: int) -> float:
        return min(self.max_delay, self.base_delay * (2 ** max(0, attempt - 1)))


def _retry_after(response: httpx.Response, payload: Any) -> float | None:
    raw = response.headers.get("retry-after")
    if raw:
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            pass
    if isinstance(payload, dict):
        for key in ("retry_after",):
            try:
                if payload.get(key) is not None:
                    return max(0.0, float(payload.get(key)))
            except (TypeError, ValueError):
                pass
        parameters = payload.get("parameters")
        if isinstance(parameters, dict) and parameters.get("retry_after") is not None:
            try:
                return max(0.0, float(parameters["retry_after"]))
            except (TypeError, ValueError):
                pass
    return None


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json: Any = None,
    params: dict[str, Any] | None = None,
    data: Any = None,
    files: Any = None,
    policy: RetryPolicy | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> tuple[Any, int, int]:
    """带 429 / 5xx / 网络错误退避的请求；返回 ``(payload, status, attempts)``。

    429 优先使用 Retry-After（Telegram/Discord 都在 JSON 里给秒数）。
    4xx（除 429）不重试，直接抛稳定错误码。
    """
    policy = policy or RetryPolicy()
    attempts = 0
    while True:
        attempts += 1
        try:
            response = await client.request(
                method,
                url,
                headers=headers,
                json=json,
                params=params,
                data=data,
                files=files,
            )
        except httpx.HTTPError as exc:
            if attempts >= policy.max_attempts:
                raise ChannelError(
                    "network_error",
                    exc.__class__.__name__,
                    retryable=True,
                    detail={"attempts": attempts},
                ) from None
            await sleep(policy.delay_for(attempts))
            continue

        status = int(response.status_code)
        try:
            payload: Any = response.json()
        except ValueError:
            payload = None

        if status == 429:
            retry_after = _retry_after(response, payload)
            if attempts >= policy.max_attempts:
                raise ChannelError(
                    "rate_limited",
                    "rate limited",
                    retryable=True,
                    status=status,
                    retry_after=retry_after,
                    detail={"attempts": attempts},
                )
            delay = retry_after if retry_after is not None else policy.delay_for(attempts)
            await sleep(min(float(delay), policy.max_delay))
            continue

        if status >= 500:
            if attempts >= policy.max_attempts:
                raise ChannelError(
                    "upstream_error",
                    "upstream unavailable",
                    retryable=True,
                    status=status,
                    detail={"attempts": attempts},
                )
            await sleep(policy.delay_for(attempts))
            continue

        if status in (401, 403):
            raise ChannelError(
                "unauthorized",
                "credential rejected",
                retryable=False,
                status=status,
                detail={"status": status},
            )
        if status == 404:
            raise ChannelError("not_found", "endpoint not found", status=status, detail={"status": status})
        if status >= 400:
            raise ChannelError(
                "http_error",
                "upstream rejected request",
                status=status,
                detail={"status": status},
            )
        return payload, status, attempts


class TokenBucket:
    """出站发送限速；测试注入 clock/sleep 即可断言节流。"""

    def __init__(
        self,
        rate_per_sec: float = 5.0,
        burst: int = 5,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self._rate = max(0.001, float(rate_per_sec))
        self._capacity = max(1, int(burst))
        self._tokens = float(self._capacity)
        self._clock = clock
        self._sleep = sleep
        self._updated = clock()
        self.waits: list[float] = []

    async def acquire(self, amount: float = 1.0) -> None:
        while True:
            now = self._clock()
            self._tokens = min(
                self._capacity, self._tokens + (now - self._updated) * self._rate
            )
            self._updated = now
            if self._tokens >= amount:
                self._tokens -= amount
                return
            wait = (amount - self._tokens) / self._rate
            self.waits.append(wait)
            await self._sleep(wait)


# -------------------------------------------------------------------- dedupe


class LruDedupe:
    """进程内 LRU 幂等表；跨重启由 main DB 的唯一约束兜底。"""

    def __init__(self, maxsize: int = 4096) -> None:
        self._max = max(16, int(maxsize))
        self._seen: OrderedDict[str, None] = OrderedDict()
        self.hits = 0

    def check_and_add(self, key: Any) -> bool:
        """返回 True 表示首次出现（应处理），False 表示重复。"""
        if key is None or key == "":
            return True
        text = str(key)
        if text in self._seen:
            self._seen.move_to_end(text)
            self.hits += 1
            return False
        self._seen[text] = None
        while len(self._seen) > self._max:
            self._seen.popitem(last=False)
        return True

    def forget(self, key: Any) -> None:
        if key is None:
            return
        self._seen.pop(str(key), None)

    def __len__(self) -> int:
        return len(self._seen)


# --------------------------------------------------------------- credentials

_ENC_PREFIX = "enc:v1:"
SCREDENTIALS = "credentials"
# POSIX only; Windows inherits ACL, documented in credential-key-acl.txt.
_POSIX_KEY_MODE = stat.S_IRUSR | stat.S_IWUSR


class CredentialVault:
    """Fernet 凭证库。

    密钥来源（按优先级）：
    1. 环境变量 ``CCP_CREDENTIAL_KEY``（urlsafe base64 32 字节）；
    2. ``data_dir/credential.key``，首次自动生成。POSIX only；Windows
       走 ACL，见 ``docs/evidence/v1.7.0/channels/credential-key-acl.txt``。

    写入 ``bots.config.credentials.<name>`` 的值一律带 ``enc:v1:`` 前缀；
    读取时兼容历史明文（官方 QQ 旧数据），但不会把明文再写回。
    """

    def __init__(self, data_dir: str | Path | None = None, key: bytes | str | None = None) -> None:
        material = key
        if material is None:
            material = os.environ.get("CCP_CREDENTIAL_KEY") or ""
        if not material and data_dir is not None:
            material = _load_or_create_key(Path(data_dir))
        if not material:
            raise RuntimeError("credential_key_missing")
        if isinstance(material, str):
            material = material.strip().encode("ascii")
        self._fernet = Fernet(material)

    @staticmethod
    def is_encrypted(value: Any) -> bool:
        return isinstance(value, str) and value.startswith(_ENC_PREFIX)

    def encrypt(self, value: str) -> str:
        if value is None or value == "":
            return ""
        token = self._fernet.encrypt(str(value).encode("utf-8")).decode("ascii")
        return _ENC_PREFIX + token

    def decrypt(self, value: Any) -> str:
        if not value:
            return ""
        text = str(value)
        if not text.startswith(_ENC_PREFIX):
            return text  # 历史明文；迁移时再加密
        try:
            return self._fernet.decrypt(text[len(_ENC_PREFIX):].encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError):
            raise ChannelError("credential_decrypt_failed", "credential unreadable") from None

    def encrypt_fields(self, values: dict[str, str]) -> dict[str, str]:
        return {str(k): self.encrypt(str(v)) for k, v in (values or {}).items() if str(v or "")}

    def decrypt_fields(self, values: dict[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        for key, value in (values or {}).items():
            if not value:
                continue
            out[str(key)] = self.decrypt(value)
        return out


def _load_or_create_key(data_dir: Path) -> bytes:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "credential.key"
    if path.exists():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(str(path), flags, _POSIX_KEY_MODE)
    try:
        os.write(fd, key)
    finally:
        os.close(fd)
    try:  # POSIX only; Windows ACL is documented in credential-key-acl.txt.
        os.chmod(path, _POSIX_KEY_MODE)
    except OSError:
        pass
    return key


def mask_last4(value: Any) -> str:
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 4:
        return "*" * len(text)
    return text[-4:]


def public_credential_fields(
    config: dict, secret_fields: tuple[str, ...], vault: CredentialVault
) -> dict:
    """只返回 ``configured`` + ``last4``，绝不返回密文或明文。"""
    stored = config.get(SCREDENTIALS) if isinstance(config, dict) else None
    stored = stored if isinstance(stored, dict) else {}
    out: dict[str, dict] = {}
    for field in secret_fields:
        raw = stored.get(field)
        configured = bool(raw)
        last4 = ""
        if configured:
            try:
                last4 = mask_last4(vault.decrypt(raw))
            except ChannelError:
                last4 = "****"
        out[field] = {"configured": configured, "last4": last4}
    return out


def fingerprint(value: str) -> str:
    """调试用短指纹；不可逆且不含原文。"""
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:12]


def b64decode_padded(value: str) -> bytes:
    text = str(value or "").strip()
    return base64.b64decode(text + "=" * (-len(text) % 4))
