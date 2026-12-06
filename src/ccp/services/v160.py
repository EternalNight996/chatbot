"""v1.6.0 A-01/02/03/A-08 服务层。

实现范围：群授权状态机、机器人配置版本、拟人人设、合规基础。
所有写操作都落 SQLite；审批/撤销/投诉同时写 group_auth_events 或 audit_log。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from ..config_layers import DEFAULTS, resolve_config
from ..ids import now_ms
from .groups import group_id_allowed
from .humanize import detect_robotic, finalize_reply

AUTH_STATUSES = {"pending", "active", "suspended", "expired", "revoked", "rejected"}
FEATURES = {"reply", "proactive", "recruit", "knowledge", "recommend"}
CONFIG_KEYS = {
    "model": str,
    "strategy_proactive": str,
    "web_search": bool,
    "proactive_enabled": bool,
    "mention_reply_enabled": bool,
    "vision_enabled": bool,
    "image_gen_enabled": bool,
    "emoji_enabled": bool,
    "voice_enabled": bool,
    "tts_provider": str,
    "tts_vendor": str,
    "tts_voice": str,
    "tts_base": str,
    "tts_model": str,
    "tts_key": str,
    "tts_rate": str,
    "tts_volc_key": str,
    "tts_resource_id": str,
    # 音色三层：厂商 / 模型 / 音色 id；缺一个音色就落不回所选值。
    "voice_vendor": str,
    "voice_model": str,
    "voice_tone": str,
    "persona_profile": dict,
    "reply_policy": dict,
    "recommend_enabled": bool,
    "rate_limits": dict,
    "memory_enabled": bool,
    "memory_keep_days": int,
}
PROFILE_DEFAULTS: dict[str, Any] = {
    "display_name": "值班助手",
    "tone": ["温和", "干练"],
    "tone_strength": 3,
    "length_mode": "standard",
    "length_max": 40,
    "step_length_max": 80,
    "forbidden_phrases": [],
    "self_disclosure": "on_ask",
    "fallback_line": "我是这里的值班助手，有问题直接说。",
    "delay_min_ms": 800,
    "delay_max_ms": 1500,
    "delay_by_length": True,
    "humanize_enabled": True,
}
OPENERS = (
    "我在，", "收到，", "这个我来，", "先说结论，", "别急，", "我看下，",
    "可以，", "行，", "嗯，", "明白了，", "这事好办，", "直接说，",
    "我这边看，", "按现在的情况，", "简单讲，", "换我说，", "要我说，",
    "给你个准话，", "不绕弯子，", "我确认一下，", "就这点事，", "听我说，",
    "先别慌，", "我接住了，",
)


class V160Error(ValueError):
    def __init__(self, code: str, status: int = 400, **detail: Any) -> None:
        self.code = code
        self.status = status
        self.detail = {"code": code, **detail}
        super().__init__(code)


def _json(value: Any, default: Any) -> Any:
    if isinstance(value, type(default)):
        return value
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (ValueError, TypeError):
        return default
    return parsed if isinstance(parsed, type(default)) else default


def _features(raw: Any) -> list[str]:
    if raw is None:
        return ["reply"]
    values = _json(raw, [])
    out: list[str] = []
    for item in values:
        text = str(item).strip()
        if text not in FEATURES:
            raise V160Error("invalid_allowed_features", 400, feature=text)
        if text not in out:
            out.append(text)
    return out


def _caps(body: dict) -> tuple[int, int] | None:
    """读取并校验 hourly_cap/daily_cap；0 表示未设置。"""
    if "hourly_cap" not in body and "daily_cap" not in body:
        return None
    try:
        hourly = int(body.get("hourly_cap", 0) or 0)
        daily = int(body.get("daily_cap", 0) or 0)
    except (TypeError, ValueError):
        raise V160Error("invalid_cap")
    if hourly < 0 or hourly > 1000 or daily < 0 or daily > 10000:
        raise V160Error("invalid_cap", hourly_cap=hourly, daily_cap=daily)
    return hourly, daily


def _public_auth(row: dict, *, now: int | None = None) -> dict:
    out = dict(row)
    out["allowed_features"] = _json(out.get("allowed_features"), [])
    out["expires_at"] = int(out.get("expires_at") or 0)
    out["status"] = str(out.get("status") or "pending")
    current = now if now is not None else now_ms()
    if out["status"] == "active" and out["expires_at"] and out["expires_at"] <= current:
        out["status"] = "expired"
    return out


class GroupAuthService:
    def __init__(self, db, writer, compliance=None) -> None:
        self._db = db
        self._writer = writer
        self._compliance = compliance

    async def _write_pair(
        self,
        auth_sql: str,
        auth_params: list,
        channel_sql: str | None = None,
        channel_params: list | None = None,
    ) -> None:
        """group_auth 与 group_channels 同事务写；channel_sql 为空时只写 auth。"""

        def apply() -> None:
            conn = self._db.connect_write()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(auth_sql, auth_params)
                if channel_sql:
                    conn.execute(channel_sql, channel_params or [])
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()

        await asyncio.to_thread(apply)

    async def _row(self, group_id: str, bot_id: str) -> dict | None:
        row = await self._db.query_one(
            "SELECT * FROM group_auth WHERE group_id = ? AND bot_id = ?",
            [str(group_id), str(bot_id)],
        )
        if row is None:
            return None
        current = _public_auth(row)
        if current["status"] == "expired" and row.get("status") == "active":
            await self._writer.sql(
                "UPDATE group_auth SET status = 'expired', updated_at = ?"
                " WHERE group_id = ? AND bot_id = ?",
                [now_ms(), str(group_id), str(bot_id)],
            )
        defaults = resolve_config(None)
        channel = await self._db.query_one(
            "SELECT hourly_cap, daily_cap FROM group_channels"
            " WHERE group_id = ? AND bot_id = ?",
            [str(group_id), str(bot_id)],
        ) or {}
        current["hourly_cap"] = int(channel.get("hourly_cap") or defaults["hourly_cap"])
        current["daily_cap"] = int(channel.get("daily_cap") or defaults["daily_cap"])
        current["proactive_enabled"] = "proactive" in current["allowed_features"]
        return current

    async def list(
        self, *, owner_id: str = "", status: str = "", expires_before: int = 0, bot_id: str = ""
    ) -> list[dict]:
        sql = "SELECT * FROM group_auth WHERE 1=1"
        params: list[Any] = []
        if owner_id:
            sql += " AND owner_id = ?"
            params.append(owner_id)
        if status:
            sql += " AND status = ?"
            params.append(status)
        if expires_before:
            sql += " AND expires_at > 0 AND expires_at <= ?"
            params.append(int(expires_before))
        if bot_id:
            sql += " AND bot_id = ?"
            params.append(bot_id)
        sql += " ORDER BY updated_at DESC, group_id ASC"
        rows = [_public_auth(row) for row in await self._db.query(sql, params)]
        defaults = resolve_config(None)
        channels = {
            (str(row["group_id"]), str(row["bot_id"])): row
            for row in await self._db.query(
                "SELECT group_id, bot_id, hourly_cap, daily_cap FROM group_channels"
            )
        }
        for row in rows:
            channel = channels.get((str(row["group_id"]), str(row["bot_id"]))) or {}
            row["hourly_cap"] = int(channel.get("hourly_cap") or defaults["hourly_cap"])
            row["daily_cap"] = int(channel.get("daily_cap") or defaults["daily_cap"])
            row["proactive_enabled"] = "proactive" in row["allowed_features"]
            # 读时翻转已过期行；只写状态，不动审批人/理由。
            if row["status"] == "expired":
                await self._writer.sql(
                    "UPDATE group_auth SET status = 'expired', updated_at = ?"
                    " WHERE group_id = ? AND bot_id = ? AND status = 'active'",
                    [now_ms(), row["group_id"], row["bot_id"]],
                )
        return rows

    async def get(self, group_id: str, bot_id: str) -> dict | None:
        return await self._row(group_id, bot_id)

    async def expire_due(self) -> int:
        """后台每 60 秒翻转到期授权；返回本次翻转行数。"""
        now = now_ms()
        return await self._writer.sql(
            "UPDATE group_auth SET status='expired', updated_at=?"
            " WHERE status='active' AND expires_at > 0 AND expires_at <= ?",
            [now, now],
        )

    async def create(self, body: dict, *, actor: str = "loopback") -> dict:
        group_id = str(body.get("group_id") or "").strip()
        bot_id = str(body.get("bot_id") or "").strip()
        owner_id = str(body.get("owner_id") or "").strip()
        if not group_id or not bot_id or not owner_id:
            raise V160Error("group_bot_owner_required")
        bot = await self._db.query_one(
            "SELECT id, platform FROM bots WHERE id = ?", [bot_id]
        )
        if bot is None:
            raise V160Error("bot_not_found", 404)
        if not group_id_allowed(bot.get("platform") or "", group_id):
            raise V160Error("invalid_group_id")
        existing = await self._db.query_one(
            "SELECT group_id FROM group_auth WHERE group_id = ? AND bot_id = ?",
            [group_id, bot_id],
        )
        if existing is not None:
            raise V160Error("group_bot_exists", 409, existing_id=f"{group_id}:{bot_id}")
        status = str(body.get("status") or "pending")
        if status not in AUTH_STATUSES:
            raise V160Error("invalid_status")
        if status == "active" and self._compliance is not None and not await self._compliance.has_rules(group_id, bot_id):
            raise V160Error("group_rules_required")
        features = _features(body.get("allowed_features"))
        expires_at = int(body.get("expires_at") or 0)
        hourly_cap, daily_cap = _caps(body) or (5, 30)
        now = now_ms()
        await self._write_pair(
            "INSERT INTO group_auth"
            " (group_id,bot_id,owner_id,status,allowed_features,expires_at,"
            "  approved_by,approved_at,approval_reason,revoked_by,revoked_at,"
            "  revoke_reason,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                group_id, bot_id, owner_id, status, json.dumps(features), expires_at,
                None, None, body.get("approval_reason"), None, None, None, now, now,
            ],
            "INSERT INTO group_channels"
            " (group_id,bot_id,proactive_enabled,hourly_cap,daily_cap,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(group_id,bot_id) DO UPDATE SET"
            " proactive_enabled=excluded.proactive_enabled,"
            " hourly_cap=excluded.hourly_cap, daily_cap=excluded.daily_cap,"
            " updated_at=excluded.updated_at",
            [
                group_id, bot_id, 1 if "proactive" in features else 0,
                hourly_cap, daily_cap, now, now,
            ],
        )
        await self._event(
            group_id, bot_id, "create", actor, str(body.get("reason") or ""),
            {"to": status, "hourly_cap": hourly_cap, "daily_cap": daily_cap},
        )
        return await self._row(group_id, bot_id) or {}

    async def update(self, group_id: str, bot_id: str, body: dict, *, actor: str = "loopback") -> dict:
        row = await self.get(group_id, bot_id)
        if row is None:
            raise V160Error("group_auth_not_found", 404)
        if str(body.get("bot_id") or bot_id) != str(bot_id):
            raise V160Error("bot_id_immutable")
        features = row["allowed_features"]
        if "allowed_features" in body:
            features = _features(body.get("allowed_features"))
        owner_id = str(body.get("owner_id") or row["owner_id"])
        expires_at = int(body.get("expires_at", row["expires_at"]) or 0)
        caps = _caps(body)
        now = now_ms()
        # group_channels.proactive_enabled 必须跟 allowed_features 同步；
        # 只改 features 时也要写 channel 行，避免页面显示已开、策略却是 false。
        effective_caps = caps or (
            int(row.get("hourly_cap") or 0), int(row.get("daily_cap") or 0)
        )
        proactive = 1 if "proactive" in features else 0
        channel_sql = (
            "INSERT INTO group_channels"
            " (group_id,bot_id,proactive_enabled,hourly_cap,daily_cap,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(group_id,bot_id) DO UPDATE SET"
            " proactive_enabled=excluded.proactive_enabled,"
            " hourly_cap=excluded.hourly_cap, daily_cap=excluded.daily_cap,"
            " updated_at=excluded.updated_at"
        )
        channel_params = [
            group_id, bot_id, proactive,
            effective_caps[0], effective_caps[1], now, now,
        ]
        await self._write_pair(
            "UPDATE group_auth SET owner_id = ?, allowed_features = ?, expires_at = ?,"
            " updated_at = ? WHERE group_id = ? AND bot_id = ?",
            [owner_id, json.dumps(features), expires_at, now, group_id, bot_id],
            channel_sql,
            channel_params,
        )
        detail = {
            "from": row["status"], "to": row["status"],
            "proactive_enabled": bool(proactive),
        }
        if caps is not None:
            detail.update({"hourly_cap": caps[0], "daily_cap": caps[1]})
        await self._event(
            group_id, bot_id, "update", actor, str(body.get("reason") or ""), detail
        )
        return await self.get(group_id, bot_id) or {}

    async def transition(self, group_id: str, bot_id: str, action: str, body: dict, *, actor: str) -> dict:
        row = await self.get(group_id, bot_id)
        if row is None:
            raise V160Error("group_auth_not_found", 404)
        reason = str(body.get("reason") or "").strip()
        from_status = row["status"]
        to_status = from_status
        detail: dict[str, Any] = {}
        now = now_ms()
        if action == "approve":
            if self._compliance is not None and not await self._compliance.has_rules(group_id, bot_id):
                raise V160Error("group_rules_required")
            to_status = "active"
            await self._writer.sql(
                "UPDATE group_auth SET status='active', approved_by=?, approved_at=?,"
                " approval_reason=?, revoked_by=NULL, revoked_at=NULL, revoke_reason=NULL,"
                " updated_at=? WHERE group_id=? AND bot_id=?",
                [actor, now, reason, now, group_id, bot_id],
            )
        elif action == "reject":
            if not reason:
                raise V160Error("reason_required")
            to_status = "rejected"
            await self._writer.sql(
                "UPDATE group_auth SET status='rejected', updated_at=?, approval_reason=?"
                " WHERE group_id=? AND bot_id=?",
                [now, reason, group_id, bot_id],
            )
        elif action == "suspend":
            to_status = "suspended"
            await self._writer.sql(
                "UPDATE group_auth SET status='suspended', updated_at=?"
                " WHERE group_id=? AND bot_id=?",
                [now, group_id, bot_id],
            )
        elif action == "resume":
            if self._compliance is not None and not await self._compliance.has_rules(group_id, bot_id):
                raise V160Error("group_rules_required")
            to_status = "active"
            await self._writer.sql(
                "UPDATE group_auth SET status='active', updated_at=?"
                " WHERE group_id=? AND bot_id=?",
                [now, group_id, bot_id],
            )
        elif action == "revoke":
            if not reason:
                raise V160Error("reason_required")
            to_status = "revoked"
            await self._writer.sql(
                "UPDATE group_auth SET status='revoked', revoked_by=?, revoked_at=?,"
                " revoke_reason=?, updated_at=? WHERE group_id=? AND bot_id=?",
                [actor, now, reason, now, group_id, bot_id],
            )
        elif action == "renew":
            expires_at = int(body.get("expires_at") or 0)
            to_status = "active"
            detail["expires_at"] = expires_at
            await self._writer.sql(
                "UPDATE group_auth SET expires_at=?, status='active', updated_at=?"
                " WHERE group_id=? AND bot_id=?",
                [expires_at, now, group_id, bot_id],
            )
        elif action == "submit":
            to_status = "pending"
            await self._writer.sql(
                "UPDATE group_auth SET status='pending', updated_at=?"
                " WHERE group_id=? AND bot_id=?",
                [now, group_id, bot_id],
            )
        elif action == "rebind":
            new_bot_id = str(body.get("new_bot_id") or "").strip()
            if not new_bot_id:
                raise V160Error("new_bot_id_required")
            if await self._db.query_one("SELECT id FROM bots WHERE id = ?", [new_bot_id]) is None:
                raise V160Error("bot_not_found", 404)
            if await self._db.query_one(
                "SELECT 1 FROM group_auth WHERE group_id=? AND bot_id=?",
                [group_id, new_bot_id],
            ):
                raise V160Error("group_bot_exists", 409)
            to_status = "revoked"
            detail.update({"from_bot": bot_id, "to_bot": new_bot_id})
            await self._writer.sql(
                "UPDATE group_auth SET status='revoked', revoked_by=?, revoked_at=?,"
                " revoke_reason=?, updated_at=? WHERE group_id=? AND bot_id=?",
                [actor, now, reason or "rebind", now, group_id, bot_id],
            )
            await self._writer.sql(
                "INSERT INTO group_auth"
                " (group_id,bot_id,owner_id,status,allowed_features,expires_at,"
                "  created_at,updated_at) VALUES (?,?,?, 'pending', ?, ?, ?, ?)",
                [group_id, new_bot_id, row["owner_id"], json.dumps(row["allowed_features"]),
                 row["expires_at"], now, now],
            )
        else:
            raise V160Error("invalid_action")
        detail.update({"from": from_status, "to": to_status})
        await self._event(group_id, bot_id, action, actor, reason, detail)
        return await self.get(group_id, bot_id) or {}

    async def events(self, group_id: str, bot_id: str, limit: int = 50) -> list[dict]:
        rows = await self._db.query(
            "SELECT * FROM group_auth_events WHERE group_id=? AND bot_id=?"
            " ORDER BY id DESC LIMIT ?",
            [group_id, bot_id, max(1, min(int(limit), 200))],
        )
        for row in rows:
            row["detail"] = _json(row.get("detail"), {})
        return rows

    async def policy(self, bot_id: str, group_id: str) -> dict | None:
        row = await self.get(group_id, bot_id)
        if row is None or row["status"] != "active":
            return None
        features = row["allowed_features"]
        if "reply" not in features:
            return None
        return {
            "group_id": row["group_id"],
            "bot_id": row["bot_id"],
            "enabled": True,
            "allowed_features": features,
            "proactive_enabled": "proactive" in features,
            "recruit_enabled": "recruit" in features,
            "hourly_cap": int(row["hourly_cap"]),
            "daily_cap": int(row["daily_cap"]),
            "persona_override": "",
        }

    async def reply_allowed(self, group_id: str, bot_id: str) -> bool:
        return await self.policy(bot_id, group_id) is not None

    async def _event(self, group_id: str, bot_id: str, action: str, actor: str, reason: str, detail: dict) -> None:
        now = now_ms()
        await self._writer.sql(
            "INSERT INTO group_auth_events"
            " (group_id,bot_id,action,actor,reason,detail,created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            [group_id, bot_id, action, actor, reason, json.dumps(detail, ensure_ascii=False), now],
        )
        try:
            await self._writer.sql(
                "INSERT INTO audit_log (ts,actor,action,target,detail) VALUES (?,?,?,?,?)",
                [now, actor, "group." + action, group_id,
                 json.dumps({"bot_id": bot_id, "reason": reason, **detail}, ensure_ascii=False)],
            )
        except Exception:
            pass


class ComplianceService:
    def __init__(self, db, writer) -> None:
        self._db = db
        self._writer = writer

    async def set_rules(self, group_id: str, bot_id: str, rules_text: str, *, actor: str) -> dict:
        text = str(rules_text or "").strip()
        if not text:
            raise V160Error("rules_text_required")
        row = await self._db.query_one(
            "SELECT COALESCE(MAX(version),0) AS version FROM group_rules"
            " WHERE group_id=? AND bot_id=?",
            [group_id, bot_id],
        ) or {}
        version = int(row.get("version") or 0) + 1
        now = now_ms()
        await self._writer.sql(
            "INSERT INTO group_rules"
            " (group_id,bot_id,version,rules_text,accepted_by,accepted_at)"
            " VALUES (?,?,?,?,?,?)",
            [group_id, bot_id, version, text, actor, now],
        )
        await self._audit(actor, "group.rules.accept", group_id,
                          {"bot_id": bot_id, "version": version})
        return await self.get_rules(group_id, bot_id) or {}

    async def get_rules(self, group_id: str, bot_id: str) -> dict | None:
        row = await self._db.query_one(
            "SELECT * FROM group_rules WHERE group_id=? AND bot_id=?"
            " ORDER BY version DESC LIMIT 1",
            [group_id, bot_id],
        )
        return dict(row) if row else None

    async def has_rules(self, group_id: str, bot_id: str) -> bool:
        return await self.get_rules(group_id, bot_id) is not None

    async def create_complaint(self, body: dict, *, actor: str) -> dict:
        reason = str(body.get("reason") or "").strip()
        if not reason:
            raise V160Error("reason_required")
        group_id = str(body.get("group_id") or "")
        bot_id = str(body.get("bot_id") or "")
        reporter = str(body.get("reporter") or actor)
        now = now_ms()
        await self._writer.sql(
            "INSERT INTO complaints"
            " (group_id,bot_id,reporter,reason,status,created_at)"
            " VALUES (?,?,?,?, 'open', ?)",
            [group_id, bot_id, reporter, reason, now],
        )
        await self._audit(actor, "complaint.create", group_id,
                          {"bot_id": bot_id, "reason": reason})
        row = await self._db.query_one(
            "SELECT * FROM complaints WHERE group_id=? AND bot_id=? AND reporter=?"
            " ORDER BY id DESC LIMIT 1",
            [group_id, bot_id, reporter],
        )
        return dict(row) if row else {}

    async def list_complaints(self, status: str = "", limit: int = 100) -> list[dict]:
        if status:
            rows = await self._db.query(
                "SELECT * FROM complaints WHERE status=? ORDER BY id DESC LIMIT ?",
                [status, max(1, min(limit, 500))],
            )
        else:
            rows = await self._db.query(
                "SELECT * FROM complaints ORDER BY id DESC LIMIT ?",
                [max(1, min(limit, 500))],
            )
        return [dict(row) for row in rows]

    async def official_entry(self) -> dict:
        row = await self._db.query_one("SELECT * FROM official_entry WHERE id=1")
        return dict(row or {"id": 1, "invite_url": "", "profile_text": "", "author_name": "梦神"})

    async def set_official_entry(self, body: dict, *, actor: str) -> dict:
        current = await self.official_entry()
        invite_url = str(body.get("invite_url", current.get("invite_url") or ""))
        profile_text = str(body.get("profile_text", current.get("profile_text") or ""))
        author_name = str(body.get("author_name", "梦神") or "梦神")
        await self._writer.sql(
            "INSERT INTO official_entry (id,invite_url,profile_text,author_name,updated_at)"
            " VALUES (1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET"
            " invite_url=excluded.invite_url, profile_text=excluded.profile_text,"
            " author_name=excluded.author_name, updated_at=excluded.updated_at",
            [invite_url, profile_text, author_name, now_ms()],
        )
        await self._audit(actor, "official_entry.update", "-", {})
        return await self.official_entry()

    async def rate_allow(self, group_id: str, bot_id: str, *, cap: int = 2, window_s: int = 3600) -> bool:
        cutoff = now_ms() - int(window_s) * 1000
        row = await self._db.query_one(
            "SELECT COUNT(*) AS n FROM group_send_log"
            " WHERE group_id=? AND bot_id=? AND ts>=?",
            [group_id, bot_id, cutoff],
        ) or {}
        return int(row.get("n") or 0) < int(cap)

    async def rate_record(self, group_id: str, bot_id: str, *, kind: str = "proactive") -> None:
        await self._writer.sql(
            "INSERT INTO group_send_log (group_id,bot_id,kind,ts) VALUES (?,?,?,?)",
            [group_id, bot_id, kind, now_ms()],
        )

    async def record_group_join(self, group_id: str, bot_id: str, *, actor: str = "system") -> dict:
        # 明确不在入群事件里发私聊；只留审计，返回 dm_sent=0 供验收。
        await self._audit(actor, "group.join", group_id, {"bot_id": bot_id, "dm_sent": 0})
        return {"ok": True, "dm_sent": 0}

    async def _audit(self, actor: str, action: str, target: str, detail: dict) -> None:
        try:
            await self._writer.sql(
                "INSERT INTO audit_log (ts,actor,action,target,detail) VALUES (?,?,?,?,?)",
                [now_ms(), actor, action, target, json.dumps(detail, ensure_ascii=False)],
            )
        except Exception:
            pass


class ConfigConflict(ValueError):
    def __init__(self, current: int, diff: dict) -> None:
        self.current = current
        self.diff = diff
        super().__init__("config_revision_conflict")


class BotConfigService:
    def __init__(self, db, writer, bots) -> None:
        self._db = db
        self._writer = writer
        self._bots = bots

    async def _revision(self, bot_id: str) -> int:
        row = await self._db.query_one(
            "SELECT COALESCE(MAX(revision),0) AS r FROM bot_config_versions WHERE bot_id=?",
            [bot_id],
        ) or {}
        return int(row.get("r") or 0)

    async def _bot_row(self, bot_id: str) -> dict:
        row = await self._db.query_one("SELECT * FROM bots WHERE id=?", [bot_id])
        if row is None:
            raise V160Error("bot_not_found", 404)
        return row

    async def get(self, bot_id: str) -> dict:
        row = await self._bot_row(bot_id)
        cfg = _json(row.get("config"), {})
        effective = resolve_config({"id": bot_id, "config": cfg, "persona": row.get("persona") or ""})
        effective.update({key: cfg[key] for key in CONFIG_KEYS if key in cfg})
        effective.setdefault("model", effective.get("llm_model") or "")
        effective.setdefault("persona_profile", {})
        effective.setdefault("reply_policy", {})
        effective.setdefault("recommend_enabled", False)
        effective.setdefault("rate_limits", {
            "hourly": int(effective.get("hourly_cap") or 0),
            "daily": int(effective.get("daily_cap") or 0),
        })
        return {
            "bot_id": bot_id,
            "effective": effective,
            "layers": {
                "default": {"source": "code", "values": dict(DEFAULTS)},
                "global": {"source": "runtime", "values": {}},
                "bot": {"source": "bots.config", "values": cfg},
                "group": {"source": "none", "values": {}},
            },
            "revision": await self._revision(bot_id),
        }

    async def put(self, bot_id: str, body: dict, *, actor: str) -> dict:
        await self._bot_row(bot_id)
        config = body.get("config") or {}
        if not isinstance(config, dict):
            raise V160Error("config_object_required")
        self.validate(config)
        if "base_revision" not in body:
            raise V160Error("base_revision_required")
        current = await self._revision(bot_id)
        base = int(body.get("base_revision") or 0)
        if base != current:
            raise ConfigConflict(current, await self._diff_revision(bot_id, current, config))
        row = await self._bot_row(bot_id)
        merged = {**_json(row.get("config"), {}), **config}
        revision = current + 1
        payload = json.dumps(merged, ensure_ascii=False, sort_keys=True)
        await self._writer.sql(
            "UPDATE bots SET config=?, updated_at=? WHERE id=?",
            [payload, now_ms(), bot_id],
        )
        await self._writer.sql(
            "INSERT INTO bot_config_versions"
            " (bot_id,revision,config_json,actor,note,created_at)"
            " VALUES (?,?,?,?,?,?)",
            [bot_id, revision, payload, actor, str(body.get("note") or ""), now_ms()],
        )
        return await self.get(bot_id)

    def validate(self, config: dict) -> None:
        for key, value in config.items():
            if key not in CONFIG_KEYS:
                raise V160Error("unknown_config_key", key=key)
            expected = CONFIG_KEYS[key]
            if expected is bool:
                if not isinstance(value, bool):
                    raise V160Error("invalid_config_value", key=key)
            elif expected is str:
                if not isinstance(value, str):
                    raise V160Error("invalid_config_value", key=key)
            elif expected is dict:
                if not isinstance(value, dict):
                    raise V160Error("invalid_config_value", key=key)
            elif expected is int:
                if not isinstance(value, int) or value < 0:
                    raise V160Error("invalid_config_value", key=key)
            if key == "rate_limits":
                for name in value:
                    if name not in {"hourly", "daily"}:
                        raise V160Error("unknown_rate_limit", key=name)
                for name in ("hourly", "daily"):
                    if name in value and (not isinstance(value[name], int) or value[name] < 0):
                        raise V160Error("invalid_rate_limit", key=name)
            if key == "persona_profile":
                normalize_profile(value)

    async def versions(self, bot_id: str, limit: int = 20, offset: int = 0) -> list[dict]:
        rows = await self._db.query(
            "SELECT * FROM bot_config_versions WHERE bot_id=?"
            " ORDER BY revision DESC LIMIT ? OFFSET ?",
            [bot_id, max(1, min(limit, 200)), max(0, offset)],
        )
        for row in rows:
            row["config"] = _json(row.pop("config_json", "{}"), {})
        return rows

    async def diff(self, bot_id: str, from_revision: int, to_revision: int) -> dict:
        rows = await self._db.query(
            "SELECT revision, config_json FROM bot_config_versions"
            " WHERE bot_id=? AND revision IN (?,?)",
            [bot_id, int(from_revision), int(to_revision)],
        )
        by_rev = {int(row["revision"]): _json(row["config_json"], {}) for row in rows}
        if int(from_revision) not in by_rev or int(to_revision) not in by_rev:
            raise V160Error("revision_not_found", 404)
        left, right = by_rev[int(from_revision)], by_rev[int(to_revision)]
        keys = sorted(set(left) | set(right))
        return {
            "from": int(from_revision),
            "to": int(to_revision),
            "changes": {
                key: {"from": left.get(key), "to": right.get(key)}
                for key in keys if left.get(key) != right.get(key)
            },
        }

    async def _diff_revision(self, bot_id: str, current: int, config: dict) -> dict:
        if current <= 0:
            return {"changes": {key: {"from": None, "to": value} for key, value in config.items()}}
        row = await self._db.query_one(
            "SELECT config_json FROM bot_config_versions WHERE bot_id=? AND revision=?",
            [bot_id, current],
        )
        old = _json((row or {}).get("config_json"), {})
        return {
            "changes": {
                key: {"from": old.get(key), "to": config.get(key)}
                for key in set(old) | set(config) if old.get(key) != config.get(key)
            }
        }

    async def rollback(self, bot_id: str, body: dict, *, actor: str) -> dict:
        if "revision" not in body or "base_revision" not in body:
            raise V160Error("revision_and_base_revision_required")
        target = int(body.get("revision") or 0)
        current = await self._revision(bot_id)
        if int(body.get("base_revision") or 0) != current:
            raise ConfigConflict(current, {})
        row = await self._db.query_one(
            "SELECT config_json FROM bot_config_versions WHERE bot_id=? AND revision=?",
            [bot_id, target],
        )
        if row is None:
            raise V160Error("revision_not_found", 404)
        payload = str(row["config_json"])
        revision = current + 1
        await self._writer.sql(
            "UPDATE bots SET config=?, updated_at=? WHERE id=?", [payload, now_ms(), bot_id]
        )
        await self._writer.sql(
            "INSERT INTO bot_config_versions"
            " (bot_id,revision,config_json,actor,note,created_at)"
            " VALUES (?,?,?,?,?,?)",
            [bot_id, revision, payload, actor, f"rollback to r{target}", now_ms()],
        )
        return await self.get(bot_id)


class PersonaConflict(ValueError):
    def __init__(self, current: int) -> None:
        self.current = current
        super().__init__("persona_revision_conflict")


def normalize_profile(profile: dict | None) -> dict:
    if profile is None:
        profile = {}
    if not isinstance(profile, dict):
        raise V160Error("invalid_persona_profile")
    out = {**PROFILE_DEFAULTS, **profile}
    if not isinstance(out.get("tone"), list):
        raise V160Error("invalid_persona_profile", field="tone")
    out["tone"] = [str(item) for item in out["tone"]][:6]
    for key in ("length_max", "step_length_max", "delay_min_ms", "delay_max_ms"):
        try:
            out[key] = int(out[key])
        except (TypeError, ValueError):
            raise V160Error("invalid_persona_profile", field=key)
    if out["length_max"] <= 0 or out["step_length_max"] <= 0:
        raise V160Error("invalid_persona_profile", field="length")
    if out["delay_min_ms"] < 0 or out["delay_max_ms"] < out["delay_min_ms"]:
        raise V160Error("invalid_persona_profile", field="delay")
    phrases = out.get("forbidden_phrases") or []
    if not isinstance(phrases, list):
        raise V160Error("invalid_persona_profile", field="forbidden_phrases")
    clean: list[str] = []
    for phrase in phrases:
        text = str(phrase).strip()
        if not text:
            continue
        if text.startswith("re:"):
            try:
                re.compile(text[3:])
            except re.error:
                raise V160Error("invalid_forbidden_regex", phrase=text)
        clean.append(text)
    out["forbidden_phrases"] = clean
    out["self_disclosure"] = _canonical_disclosure(out.get("self_disclosure"))
    return out


def _canonical_disclosure(value: Any) -> str:
    mode = str(value or "on_ask").strip().lower()
    mode = {"always": "proactive", "off": "minimal"}.get(mode, mode)
    if mode not in {"proactive", "on_ask", "minimal"}:
        raise V160Error("invalid_persona_profile", field="self_disclosure")
    return mode


class PersonaProfileService:
    def __init__(self, db, writer) -> None:
        self._db = db
        self._writer = writer
        self._preview_seq: dict[str, int] = {}

    async def _row(self, bot_id: str) -> dict:
        row = await self._db.query_one("SELECT * FROM bots WHERE id=?", [bot_id])
        if row is None:
            raise V160Error("bot_not_found", 404)
        return row

    async def get(self, bot_id: str) -> dict:
        row = await self._row(bot_id)
        profile = normalize_profile(_json(row.get("persona_profile"), {}))
        persona = str(row.get("persona") or "")
        return {
            "persona": persona,
            "text": persona,
            "profile": profile,
            "revision": int(row.get("persona_revision") or 0),
            "source": "bot" if persona.strip() else "template",
        }

    async def update(self, bot_id: str, body: dict, *, actor: str) -> dict:
        row = await self._row(bot_id)
        if "base_revision" not in body:
            raise V160Error("base_revision_required")
        current = int(row.get("persona_revision") or 0)
        if int(body.get("base_revision") or 0) != current:
            raise PersonaConflict(current)
        persona = str(body.get("persona", body.get("text", row.get("persona") or "")))
        profile = normalize_profile(body.get("profile") if "profile" in body else _json(row.get("persona_profile"), {}))
        revision = current + 1
        await self._writer.sql(
            "UPDATE bots SET persona=?, persona_profile=?, persona_revision=?, updated_at=?"
            " WHERE id=?",
            [persona, json.dumps(profile, ensure_ascii=False), revision, now_ms(), bot_id],
        )
        await self._writer.sql(
            "INSERT INTO persona_versions"
            " (bot_id,revision,persona,profile_json,actor,created_at)"
            " VALUES (?,?,?,?,?,?)",
            [bot_id, revision, persona, json.dumps(profile, ensure_ascii=False), actor, now_ms()],
        )
        await self._audit(actor, "persona.publish", bot_id, {"revision": revision})
        return await self.get(bot_id)

    async def history(self, bot_id: str, limit: int = 20) -> list[dict]:
        rows = await self._db.query(
            "SELECT * FROM persona_versions WHERE bot_id=? ORDER BY revision DESC LIMIT ?",
            [bot_id, max(1, min(limit, 100))],
        )
        for row in rows:
            row["profile"] = _json(row.pop("profile_json", "{}"), {})
        return rows

    async def preview(self, bot_id: str, body: dict) -> dict:
        current = await self.get(bot_id)
        profile = current["profile"]
        sample = str(body.get("sample_user_text") or "")
        scene = str(body.get("scene") or "knowledge")
        identity = bool(re.search(r"(机器人|AI|人工智能|真人)", sample, re.I))
        if identity:
            base = self.identity_reply(profile)
        else:
            seq = self._preview_seq.get(bot_id, 0)
            self._preview_seq[bot_id] = seq + 1
            opener = OPENERS[seq % len(OPENERS)]
            if scene == "greeting":
                base = opener + "在的，有事直接说。"
            else:
                base = opener + ("这个问题我来看下：" + (sample[:18] if sample else "你说。"))
        hits = list(detect_robotic(base))
        for phrase in profile["forbidden_phrases"]:
            pattern = phrase[3:] if phrase.startswith("re:") else re.escape(phrase)
            if re.search(pattern, base, re.I):
                hits.append(phrase)
        text = base if (identity or not profile["humanize_enabled"]) else finalize_reply(
            base, max_chars=profile["length_max"]
        )
        if not text:
            text = profile["fallback_line"]
        delay = profile["delay_min_ms"]
        if profile["delay_by_length"]:
            span = max(0, profile["delay_max_ms"] - profile["delay_min_ms"])
            delay = profile["delay_min_ms"] + min(span, span * min(len(text), 80) // 80)
        return {
            "sample_user_text": sample,
            "scene": scene,
            "text": text,
            "chars": len(text),
            "delay_ms": int(delay),
            "rule_hits": hits,
        }

    def identity_reply(self, profile: dict) -> str:
        mode = _canonical_disclosure(profile.get("self_disclosure", "on_ask"))
        if mode == "minimal":
            return "我是 AI 程序，在这里值班回话。"
        if mode == "proactive":
            return "我是这个群里的值班助手，也是 AI 程序；不是真人，有事先说事。"
        return "我是这个群里的值班助手，也是 AI 程序；有事先说事。"

    def apply_reply(self, text: str, profile: dict | None) -> str:
        profile = normalize_profile(profile or {})
        if not profile["humanize_enabled"]:
            return str(text or "")
        return finalize_reply(str(text or ""), max_chars=profile["length_max"])

    async def _audit(self, actor: str, action: str, target: str, detail: dict) -> None:
        try:
            await self._writer.sql(
                "INSERT INTO audit_log (ts,actor,action,target,detail) VALUES (?,?,?,?,?)",
                [now_ms(), actor, action, target, json.dumps(detail, ensure_ascii=False)],
            )
        except Exception:
            pass
