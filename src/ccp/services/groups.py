"""群授权与单群策略（R1 / A1、A2、A3）。

- 群白名单只存 SQLite 表 group_channels，后台 API 增删改；配置文件不再手改。
- 一个群只绑定一个机器人；未绑定/停用/绑定不匹配都拒绝。
- 主动消息小时/日上限跨重启生效（group_send_log）。
"""
from __future__ import annotations

import json
import logging
import re
import time

from ..ids import now_ms

logger = logging.getLogger(__name__)

GROUP_ID_RE = re.compile(r"^\d{1,12}$")
FEISHU_GROUP_RE = re.compile(r"^oc_[0-9a-f]{32}$")
KINDS = {"proactive", "recruit"}


def group_id_allowed(platform: str, group_id: str) -> bool:
    """Accept numeric QQ group ids plus Feishu ``oc_`` chat ids."""
    gid = str(group_id or "").strip()
    if GROUP_ID_RE.match(gid):
        return True
    return (
        str(platform or "").strip().lower() == "feishu"
        and bool(FEISHU_GROUP_RE.match(gid))
    )


RECRUIT_HOURLY_CAP = 2


def _json(raw, default):
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
        return value if isinstance(value, type(default)) else default
    except (ValueError, TypeError):
        return default


def legacy_policy(bot: dict | None, group_id: str) -> dict | None:
    """迁移期兼容：表里还没有该群时，读一次旧 bot.config.groups。

    只作为一次性迁移桥；生产启动迁移后 config.groups 会被删除。
    表里已有该群（即使停用）时调用方不会走到这里，避免重新启用已停用群。
    """
    cfg = (bot or {}).get("config") or {}
    if isinstance(cfg, str):
        cfg = _json(cfg, {})
    raw = (cfg or {}).get("groups") if isinstance(cfg, dict) else None
    if not isinstance(raw, (list, tuple)):
        return None
    if str(group_id) not in {str(item) for item in raw}:
        return None
    return {
        "group_id": str(group_id),
        "bot_id": str((bot or {}).get("id") or ""),
        "enabled": True,
        "proactive_enabled": True,
        "hourly_cap": int((cfg or {}).get("hourly_cap") or 5),
        "daily_cap": int((cfg or {}).get("daily_cap") or 30),
        "recruit_enabled": bool((cfg or {}).get("recruit_enabled", False)),
        "persona_override": "",
    }


async def effective_policy(registry, bot: dict | None, group_id: str) -> dict | None:
    if not group_id:
        return None
    bot_id = str((bot or {}).get("id") or "")
    if registry is not None and bot_id:
        row = await registry.get(group_id, bot_id)
        if row is not None:
            return row if row.get("enabled") else None
    return legacy_policy(bot, group_id)


class GroupRegistry:
    def __init__(self, db, writer) -> None:
        self._db = db
        self._writer = writer

    # ------------------------------------------------------------- queries
    async def list(self, *, bot_id: str = "", enabled: int | None = None) -> list[dict]:
        where: list[str] = []
        params: list = []
        if bot_id:
            where.append("bot_id = ?")
            params.append(bot_id)
        if enabled is not None:
            where.append("enabled = ?")
            params.append(1 if enabled else 0)
        sql = "SELECT * FROM group_channels"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY enabled DESC, name ASC, group_id ASC"
        rows = await self._db.query(sql, params)
        return [self._shape(row) for row in rows]

    async def get(self, group_id: str, bot_id: str = "") -> dict | None:
        if bot_id:
            row = await self._db.query_one(
                "SELECT * FROM group_channels WHERE group_id = ? AND bot_id = ?",
                [str(group_id), str(bot_id)],
            )
        else:
            row = await self._db.query_one(
                "SELECT * FROM group_channels WHERE group_id = ? ORDER BY updated_at DESC LIMIT 1",
                [str(group_id)],
            )
        return self._shape(row) if row else None

    async def policy(self, bot_id: str, group_id: str) -> dict | None:
        """返回该 bot 在该群的生效策略；未授权返回 None。"""
        if not group_id:
            return None
        row = await self.get(group_id, bot_id)
        if not row or not row["enabled"]:
            return None
        if not row["bot_id"] or str(row["bot_id"]) != str(bot_id):
            return None
        return row

    # ------------------------------------------------------------- writes
    async def upsert(self, group_id: str, patch: dict, *, actor: str = "human") -> dict:
        gid = str(group_id or "").strip()
        bot_id = str(patch.get("bot_id") or "").strip()
        current = await self.get(gid, bot_id) if bot_id else None
        if not bot_id:
            rows = await self.list()
            candidates = [row for row in rows if str(row.get("group_id")) == gid]
            if len(candidates) != 1:
                raise ValueError("bot_id_required")
            bot_id = str(candidates[0]["bot_id"])
            current = candidates[0]
        exists = await self._db.query_one(
            "SELECT id, platform FROM bots WHERE id = ?", [bot_id]
        )
        if exists is None:
            raise ValueError("bot_not_found")
        if not group_id_allowed(exists.get("platform") or "", gid):
            raise ValueError("invalid_group_id")
        shift = patch.get("shift", current["shift"] if current else "")
        if isinstance(shift, dict):
            shift = json.dumps(shift, ensure_ascii=False)
        shift = str(shift or "").strip()
        if shift:
            parsed = _json(shift, {})
            if not isinstance(parsed, dict):
                raise ValueError("invalid_shift")
            shift = json.dumps(parsed, ensure_ascii=False)
        name = str(patch.get("name", current["name"] if current else "")).strip()[:80]
        enabled = 1 if patch.get("enabled", current["enabled"] if current else True) else 0
        proactive = 1 if patch.get(
            "proactive_enabled", current["proactive_enabled"] if current else True
        ) else 0
        recruit = 1 if patch.get(
            "recruit_enabled", current["recruit_enabled"] if current else False
        ) else 0
        try:
            hourly = max(0, min(200, int(patch.get(
                "hourly_cap", current["hourly_cap"] if current else 5
            ))))
            daily = max(0, min(5000, int(patch.get(
                "daily_cap", current["daily_cap"] if current else 30
            ))))
        except (TypeError, ValueError):
            raise ValueError("invalid_cap")
        persona = str(patch.get(
            "persona_override", current["persona_override"] if current else ""
        ) or "")[:4000]
        note = str(patch.get("note", current["note"] if current else ""))[:500]
        now = now_ms()
        if current:
            await self._writer.sql(
                """
                UPDATE group_channels
                   SET name = ?, enabled = ?, shift = ?, proactive_enabled = ?,
                       hourly_cap = ?, daily_cap = ?, recruit_enabled = ?,
                       persona_override = ?, note = ?, updated_at = ?
                 WHERE group_id = ? AND bot_id = ?
                """,
                [name, enabled, shift, proactive, hourly, daily, recruit,
                 persona, note, now, gid, bot_id],
            )
        else:
            await self._writer.sql(
                """
                INSERT INTO group_channels
                  (group_id, bot_id, name, enabled, shift, proactive_enabled, hourly_cap,
                   daily_cap, recruit_enabled, persona_override, note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [gid, bot_id, name, enabled, shift, proactive, hourly, daily,
                 recruit, persona, note, now, now],
            )
        await self._audit(gid, "group.upsert", actor, {"bot_id": bot_id, "enabled": bool(enabled)})
        result = await self.get(gid, bot_id)
        assert result is not None
        return result

    async def delete(self, group_id: str, bot_id: str = "", *, actor: str = "human") -> bool:
        gid = str(group_id)
        current = await self.get(gid, bot_id)
        if current is None:
            return False
        if bot_id:
            await self._writer.sql(
                "DELETE FROM group_channels WHERE group_id = ? AND bot_id = ?", [gid, bot_id]
            )
        else:
            await self._writer.sql("DELETE FROM group_channels WHERE group_id = ?", [gid])
        await self._audit(gid, "group.delete", actor, {"bot_id": current.get("bot_id")})
        return True

    async def migrate_legacy(self, *, actor: str = "migration") -> dict:
        """把 bot.config.groups 一次性迁进 group_channels，并从 config 删除。

        幂等：已存在 group_channels 行则不覆盖（后台改过的策略优先）。
        """
        rows = await self._db.query("SELECT id, platform, config FROM bots")
        inserted = 0
        cleaned = 0
        for row in rows:
            try:
                cfg = json.loads(row.get("config") or "{}")
            except (ValueError, TypeError):
                continue
            if not isinstance(cfg, dict) or "groups" not in cfg:
                continue
            raw = cfg.get("groups")
            groups = raw if isinstance(raw, list) else []
            for gid in groups:
                gid = str(gid).strip()
                if not group_id_allowed(row.get("platform") or "", gid):
                    continue
                exists = await self._db.query_one(
                    "SELECT group_id FROM group_channels WHERE group_id = ? AND bot_id = ?",
                    [gid, row["id"]],
                )
                if exists:
                    continue
                now = now_ms()
                await self._writer.sql(
                    """
                    INSERT INTO group_channels
                      (group_id, name, enabled, bot_id, shift, proactive_enabled, hourly_cap,
                       daily_cap, recruit_enabled, persona_override, note, created_at, updated_at)
                    VALUES (?, '', 1, ?, '', 1, 5, 30, 0, '', 'migrated from bot.config.groups', ?, ?)
                    """,
                    [gid, row["id"], now, now],
                )
                inserted += 1
            cfg.pop("groups", None)
            await self._writer.sql(
                "UPDATE bots SET config = ?, updated_at = ? WHERE id = ?",
                [json.dumps(cfg, ensure_ascii=False), now_ms(), row["id"]],
            )
            cleaned += 1
        if inserted or cleaned:
            logger.info("group migration: inserted=%d cleaned_bots=%d", inserted, cleaned)
            await self._audit("", "group.migrate", actor, {"inserted": inserted, "cleaned": cleaned})
        return {"inserted": inserted, "cleaned_bots": cleaned}

    # ------------------------------------------------------------- quotas
    async def quota_allow(
        self,
        group_id: str,
        bot_id: str,
        *,
        hourly_cap: int,
        daily_cap: int,
        kind: str = "proactive",
        now: float | None = None,
    ) -> bool:
        stamp = time.time() if now is None else float(now)
        kind = kind if kind in KINDS else "proactive"
        row = await self._db.query_one(
            """
            SELECT
              (SELECT COUNT(*) FROM group_send_log
                WHERE group_id = ? AND bot_id = ? AND kind = ? AND ts >= ?) AS hourly,
              (SELECT COUNT(*) FROM group_send_log
                WHERE group_id = ? AND bot_id = ? AND kind = ? AND ts >= ?) AS daily
            """,
            [group_id, bot_id, kind, int((stamp - 3600) * 1000),
             group_id, bot_id, kind, int((stamp - 86400) * 1000)],
        ) or {}
        if hourly_cap and int(row.get("hourly") or 0) >= hourly_cap:
            return False
        if daily_cap and int(row.get("daily") or 0) >= daily_cap:
            return False
        return True

    async def quota_record(
        self, group_id: str, bot_id: str, *, kind: str = "proactive", now: float | None = None
    ) -> None:
        stamp = time.time() if now is None else float(now)
        kind = kind if kind in KINDS else "proactive"
        await self._writer.sql(
            "INSERT INTO group_send_log (group_id, bot_id, kind, ts) VALUES (?, ?, ?, ?)",
            [group_id, bot_id, kind, int(stamp * 1000)],
        )

    async def recruit_allow(self, group_id: str, bot_id: str, *, now: float | None = None) -> bool:
        return await self.quota_allow(
            group_id, bot_id, hourly_cap=RECRUIT_HOURLY_CAP, daily_cap=0, kind="recruit", now=now
        )

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _shape(row: dict) -> dict:
        out = dict(row)
        out["enabled"] = bool(out.get("enabled"))
        out["proactive_enabled"] = bool(out.get("proactive_enabled"))
        out["recruit_enabled"] = bool(out.get("recruit_enabled"))
        try:
            out["shift"] = json.loads(out.get("shift") or "{}")
        except (ValueError, TypeError):
            out["shift"] = {}
        return out

    async def _audit(self, group_id: str, action: str, actor: str, detail: dict) -> None:
        try:
            await self._writer.sql(
                "INSERT INTO audit_log (ts, actor, action, target, detail) VALUES (?, ?, ?, ?, ?)",
                [now_ms(), actor, action, group_id or "-", json.dumps(detail, ensure_ascii=False)],
            )
        except Exception:  # pragma: no cover - 审计失败不影响主流程
            logger.debug("group audit failed", exc_info=True)
