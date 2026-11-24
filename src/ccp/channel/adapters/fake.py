"""P0 假适配器：不接任何真实平台。

- ``publish`` 生成 ``fake_work_<n>`` + ``https://example.invalid/fake/<n>``，
  写入本地 fake 作品表（JSON），``readback`` 从同一张表读回。
- ``CCP_FAKE_429_TIMES=2``：前 2 次 publish 抛 ``rate_limited``。
- ``CCP_FAKE_CAPTCHA=1``：publish 抛 ``manual_captcha``；值为 ``rpa``/``personal``
  时只对 RPA 账号生效。
- ``CCP_CHANNEL_RPA=1``：PRD/AC-09 的统一开关。未显式设置 ``CCP_FAKE_CAPTCHA``
  时，等价于 ``CCP_FAKE_CAPTCHA=rpa``，只对 RPA 账号触发验证码；显式
  ``CCP_FAKE_CAPTCHA`` 优先，便于单测覆盖非 RPA 场景。
- ``/_fake/calls`` 返回调用计数与最近参数摘要（只存 digest / 长度，不含正文）。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from . import CaptchaRequired, NotFound, RateLimited

_TRUTHY = {"1", "true", "yes", "on", "all", "rpa", "personal"}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class FakeAdapter:
    name = "fake"
    platform = "*"
    channel_mode = "*"

    def __init__(
        self,
        state_path: str | os.PathLike[str] | None = None,
        *,
        rate_limit_times: int | None = None,
        captcha: str | None = None,
    ) -> None:
        if state_path is None:
            root = Path(__file__).resolve().parents[4]
            state_path = root / "data" / "channel" / "fake_works.json"
        self.state_path = Path(state_path)
        self._lock = threading.RLock()
        self._counts: dict[str, int] = {}
        self._recent: deque[dict[str, Any]] = deque(maxlen=100)
        self._works: dict[str, dict[str, Any]] = {}
        self._next = 1
        raw_429 = os.environ.get("CCP_FAKE_429_TIMES", "0")
        if rate_limit_times is not None:
            self._remaining_429 = max(0, int(rate_limit_times))
        else:
            try:
                self._remaining_429 = max(0, int(raw_429 or 0))
            except ValueError:
                self._remaining_429 = 0
        self._captcha = (captcha if captcha is not None else os.environ.get("CCP_FAKE_CAPTCHA", "")).strip().lower()
        if not self._captcha:
            # 开关统一：AC-09 只设 CCP_CHANNEL_RPA=1 也要能触发 RPA 验证码分支。
            rpa_switch = (os.environ.get("CCP_CHANNEL_RPA") or "").strip().lower()
            if rpa_switch in _TRUTHY:
                self._captcha = "rpa"
        self._load()
        self._seed_demo_works()

    # ------------------------------------------------------------- persistence
    def _load(self) -> None:
        if not self.state_path.exists():
            return
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        works = data.get("works") or {}
        if isinstance(works, dict):
            self._works = {str(k): v for k, v in works.items() if isinstance(v, dict)}
        try:
            self._next = max(1, int(data.get("next") or 1))
        except (TypeError, ValueError):
            self._next = 1

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
        payload = {"next": self._next, "works": self._works}
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _seed_demo_works(self) -> None:
        changed = False
        now = _now_ms()
        if "fake_work_1001" not in self._works:
            self._works["fake_work_1001"] = {
                "work_id": "fake_work_1001",
                "platform": "douyin",
                "desc": "示例图文：三种降本方案",
                "title": "三种降本方案",
                "author": {
                    "uid": "demo_author_1",
                    "sec_uid": "MS4wLjABAAAA_demo",
                    "nickname": "演示作者",
                },
                "stats": {"digg": 12, "comment": 3, "share": 1, "play": 345},
                "media": {"type": "image", "urls": ["https://example.invalid/media/1001.jpg"]},
                "publish_at": now - 3_600_000,
                "tags": ["降本", "示例"],
                "share_url": "https://example.invalid/fake/1001",
                "source": "official",
                "collected_at": now,
            }
            changed = True
        if "fake_work_1002" not in self._works:
            self._works["fake_work_1002"] = {
                "note_id": "fake_work_1002",
                "work_id": "fake_work_1002",
                "platform": "xhs",
                "title": "示例笔记：小团队如何做内容",
                "desc": "这是一条用于 P0 验收的假笔记。",
                "author": {"uid": "demo_author_2", "sec_uid": "", "nickname": "演示作者二"},
                "stats": {"liked": 34, "collected": 7, "comment": 5},
                "media": {"type": "image", "urls": ["https://example.invalid/media/1002.jpg"]},
                "publish_at": now - 7_200_000,
                "tags": ["内容", "示例"],
                "share_url": "https://example.invalid/fake/1002",
                "source": "official",
                "collected_at": now,
            }
            changed = True
        if changed:
            try:
                self._save()
            except OSError:
                pass

    # ------------------------------------------------------------------ calls
    def _record(self, action: str, *, account_id: str | None = None, digest_args: Any = None, **safe: Any) -> None:
        with self._lock:
            self._counts[action] = self._counts.get(action, 0) + 1
            item = {
                "ts": _now_ms(),
                "action": action,
                "account_id": account_id,
                "args_digest": _digest(digest_args) if digest_args is not None else None,
            }
            item.update({k: v for k, v in safe.items() if v is not None})
            self._recent.append(item)

    def calls(self) -> dict[str, Any]:
        with self._lock:
            counts = dict(sorted(self._counts.items()))
            return {
                "counts": counts,
                "total": sum(counts.values()),
                "recent": list(self._recent)[-20:],
                "remaining_429": self._remaining_429,
                "captcha": self._captcha or None,
            }

    def reset_calls(self) -> None:
        with self._lock:
            self._counts.clear()
            self._recent.clear()

    def capabilities(self, account_id: str) -> list[str]:
        return ["search", "work", "comment", "reply", "dm", "like", "publish_image", "publish_moments"]

    # ---------------------------------------------------------------- publish
    def _captcha_applies(self, account: dict[str, Any]) -> bool:
        if not self._captcha:
            return False
        if self._captcha in {"rpa", "personal"}:
            return str(account.get("channel_mode")) == "rpa"
        return self._captcha in _TRUTHY

    def publish(self, account: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        platform = str(account.get("platform") or payload.get("platform") or "douyin")
        account_id = str(account.get("account_id") or "")
        mode = str(account.get("channel_mode") or "official")
        self._record(
            "publish_attempt",
            account_id=account_id,
            digest_args=payload,
            platform=platform,
            chars=len(str(payload.get("text") or "")),
            images=len(payload.get("images") or []),
        )
        if self._captcha_applies(account):
            self._record("publish_captcha", account_id=account_id, platform=platform)
            raise CaptchaRequired("manual_captcha")
        with self._lock:
            if self._remaining_429 > 0:
                self._remaining_429 -= 1
                self._record("publish_429", account_id=account_id, platform=platform)
                raise RateLimited(2000, "rate_limited")
        work_id = f"fake_work_{self._next}"
        self._next += 1
        now = _now_ms()
        title = str(payload.get("title") or "")
        text = str(payload.get("text") or "")
        images = [str(item.get("url") or item.get("artifact_id") or "") for item in payload.get("images") or []]
        urls = [u for u in images if u] or [f"https://example.invalid/media/{work_id}.jpg"]
        tags = [str(t) for t in payload.get("topics") or []]
        share_url = f"https://example.invalid/fake/{work_id.split('_')[-1]}"
        work: dict[str, Any] = {
            "work_id": work_id,
            "platform": platform,
            "desc": text,
            "title": title,
            "author": {"uid": f"acct_{account_id}", "sec_uid": "", "nickname": f"{platform} 演示号"},
            "media": {"type": "image", "urls": urls},
            "publish_at": now,
            "tags": tags,
            "share_url": share_url,
            "source": "official" if mode != "rpa" else "rpa",
            "collected_at": now,
        }
        if platform == "xhs":
            work.update(
                {
                    "note_id": work_id,
                    "stats": {"liked": 0, "collected": 0, "comment": 0},
                }
            )
        else:
            work.update({"stats": {"digg": 0, "comment": 0, "share": 0, "play": 0}})
        with self._lock:
            self._works[work_id] = work
            self._save()
            self._record(
                "publish",
                account_id=account_id,
                digest_args=payload,
                platform=platform,
                work_id=work_id,
                share_url=share_url,
            )
        return dict(work)

    def readback(self, work_id: str) -> dict[str, Any]:
        self._record("readback", digest_args={"work_id": work_id}, work_id=work_id)
        with self._lock:
            work = self._works.get(work_id)
        if not work:
            raise NotFound(work_id)
        return dict(work)

    def get_work(self, work_id: str) -> dict[str, Any] | None:
        with self._lock:
            work = self._works.get(work_id)
        return dict(work) if work else None

    def delete(self, work_id: str) -> dict[str, Any]:
        self._record("delete", digest_args={"work_id": work_id}, work_id=work_id)
        with self._lock:
            existed = self._works.pop(work_id, None) is not None
            if existed:
                self._save()
            return {"gone": work_id not in self._works, "existed": existed, "checked_at": _now_ms()}

    # ---------------------------------------------------------------- reads
    def search(self, platform: str, query: str | None, limit: int = 20) -> list[dict[str, Any]]:
        self._record(
            "search",
            digest_args={"platform": platform, "query": query, "limit": limit},
            platform=platform,
            query_chars=len(query or ""),
        )
        wanted = "fake_work_1001" if platform == "douyin" else "fake_work_1002"
        with self._lock:
            work = self._works.get(wanted)
            if not work:
                work = next((w for w in self._works.values() if w.get("platform") == platform), None)
        return [dict(work)] if work else []

    def comments(self, target_id: str) -> list[dict[str, Any]]:
        now = _now_ms()
        return [
            {
                "comment_id": "cmt_fake_001",
                "parent_id": None,
                "content": "这个方案怎么收费？",
                "author": {"uid": "demo_customer_1", "nickname": "演示客户"},
                "created_at": now - 600_000,
                "like_count": 2,
                "reply_count": 0,
                "replied_by_me": False,
            }
        ]

    def user(self, platform: str, user_id: str) -> dict[str, Any]:
        return {
            "platform_uid": user_id or "demo_user_1",
            "sec_uid": "MS4wLjABAAAA_demo" if platform == "douyin" else "",
            "nickname": "演示用户",
            "avatar": "https://example.invalid/avatar.png",
            "follower_count": 1234,
            "following_count": 56,
            "signature": "P0 假适配器返回的演示用户",
            "verified": False,
            "work_count": 7,
            "source": "official",
        }

    def conversations(self, account_id: str) -> list[dict[str, Any]]:
        now = _now_ms()
        return [
            {
                "conv_id": "conv_fake_001",
                "type": "private",
                "display_name": "演示客户 A",
                "member_count": None,
                "last_msg_at": now - 120_000,
                "unread": 2,
                "tags": ["意向", "演示"],
                "owner_userid": "demo_owner",
                "source": "official",
            },
            {
                "conv_id": "conv_fake_002",
                "type": "group",
                "display_name": "演示客户群",
                "member_count": 12,
                "last_msg_at": now - 3_600_000,
                "unread": 0,
                "tags": ["群"],
                "owner_userid": "demo_owner",
                "source": "official",
            },
        ]

    def messages(self, account_id: str, conv_id: str) -> list[dict[str, Any]]:
        now = _now_ms()
        return [
            {
                "msg_id": "msg_fake_001",
                "conv_id": conv_id,
                "sender": {"id": "demo_customer_1", "name": "演示客户 A"},
                "direction": "in",
                "content_type": "text",
                "text": "你们这个方案怎么收费？",
                "media_ref": None,
                "sent_at": now - 600_000,
                "raw_ref": None,
            },
            {
                "msg_id": "msg_fake_002",
                "conv_id": conv_id,
                "sender": {"id": "demo_owner", "name": "我方"},
                "direction": "out",
                "content_type": "text",
                "text": "可以先说一下规模和预算，我给你一版报价。",
                "media_ref": None,
                "sent_at": now - 540_000,
                "raw_ref": None,
            },
            {
                "msg_id": "msg_fake_003",
                "conv_id": conv_id,
                "sender": {"id": "demo_customer_1", "name": "演示客户 A"},
                "direction": "in",
                "content_type": "text",
                "text": "预算大概 2 万，下周要定。",
                "media_ref": None,
                "sent_at": now - 300_000,
                "raw_ref": None,
            },
        ]

    # ---------------------------------------------------------------- writes
    def like(self, account: dict[str, Any], note_id: str, action: str = "like") -> dict[str, Any]:
        self._record("like", account_id=account.get("account_id"), digest_args={"note_id": note_id, "action": action})
        return {"note_id": note_id, "action": action, "ok": True}

    def comment(self, account: dict[str, Any], note_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._record("comment", account_id=account.get("account_id"), digest_args=payload)
        return {"comment_id": f"cmt_fake_{_now_ms()}", "note_id": note_id}

    def reply_comment(self, account: dict[str, Any], comment_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._record("reply_comment", account_id=account.get("account_id"), digest_args=payload)
        return {"comment_id": f"cmt_reply_{_now_ms()}", "target_comment_id": comment_id}

    def send_dm(self, account: dict[str, Any], user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._record("send_dm", account_id=account.get("account_id"), digest_args=payload)
        return {"message_id": f"dm_fake_{_now_ms()}", "user_id": user_id}

    def publish_moments(self, account: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        self._record("publish_moments", account_id=account.get("account_id"), digest_args=payload)
        return {"moment_task_id": f"moment_fake_{_now_ms()}", "publish_result": "fake_ok"}
