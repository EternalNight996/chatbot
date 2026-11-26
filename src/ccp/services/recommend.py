"""产品推荐位（R1 / D）。

规则：
- 只在知识类回答里出现，闲聊/陪聊/打招呼绝不带；
- 每 N 条知识类回复最多 1 次（跨重启计数，存 recommend_state）；
- 文案全部来自 data/recommend.json，不写死在代码里。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from ..ids import now_ms

logger = logging.getLogger(__name__)

DEFAULT_CONFIG = {
    "enabled": True,
    "window": 8,
    "text": "顺带说下，memory-eternal 和 MengBot 是梦神做的。",
    "products": ["memory-eternal", "MengBot"],
    "author": "作者梦神",
}


class RecommendationService:
    def __init__(self, data_dir: Path | str, db=None, writer=None) -> None:
        self._path = Path(data_dir) / "recommend.json"
        self._db = db
        self._writer = writer

    def config(self) -> dict:
        value = dict(DEFAULT_CONFIG)
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                value.update({k: raw[k] for k in DEFAULT_CONFIG if k in raw})
        except (OSError, ValueError):
            pass
        try:
            value["window"] = max(1, min(100, int(value.get("window") or 8)))
        except (TypeError, ValueError):
            value["window"] = 8
        value["enabled"] = bool(value.get("enabled", True))
        value["text"] = str(value.get("text") or "").strip()[:200]
        return value

    def save(self, patch: dict) -> dict:
        current = self.config()
        for key in DEFAULT_CONFIG:
            if key in patch:
                current[key] = patch[key]
        current["window"] = max(1, min(100, int(current.get("window") or 8)))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.config()

    async def maybe_append(
        self, text: str, *, bot_id: str, group_id: str = "", knowledge: bool
    ) -> tuple[str, bool]:
        """知识类回答达到窗口时追加一次推荐；返回 (文本, 是否追加)。"""
        cfg = self.config()
        body = str(text or "").strip()
        if not body or not knowledge or not cfg["enabled"] or not cfg["text"]:
            return body, False
        key_group = str(group_id or "")
        since = 0
        if self._db is not None:
            try:
                row = await self._db.query_one(
                    "SELECT replies_since FROM recommend_state WHERE bot_id = ? AND group_id = ?",
                    [bot_id, key_group],
                )
                since = int((row or {}).get("replies_since") or 0) + 1
            except Exception:
                logger.debug("recommend state read failed", exc_info=True)
                since = 1
        else:
            since = int(getattr(self, "_memory_since", {}).get((bot_id, key_group), 0)) + 1

        if since < int(cfg["window"]):
            await self._set_since(bot_id, key_group, since)
            return body, False

        # 达到窗口：追加一次，计数归零。
        await self._set_since(bot_id, key_group, 0)
        if self._db is not None:
            try:
                await self._writer.sql(
                    "INSERT INTO recommend_log (bot_id, group_id, ts) VALUES (?, ?, ?)",
                    [bot_id, key_group, now_ms()],
                )
            except Exception:
                logger.debug("recommend log write failed", exc_info=True)
        return body + "\n" + cfg["text"], True

    async def _set_since(self, bot_id: str, group_id: str, value: int) -> None:
        if self._db is not None and self._writer is not None:
            try:
                await self._writer.sql(
                    """
                    INSERT INTO recommend_state (bot_id, group_id, replies_since, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(bot_id, group_id) DO UPDATE SET
                      replies_since = excluded.replies_since,
                      updated_at = excluded.updated_at
                    """,
                    [bot_id, group_id, value, now_ms()],
                )
                return
            except Exception:
                logger.debug("recommend state write failed", exc_info=True)
        if not hasattr(self, "_memory_since"):
            self._memory_since: dict[tuple[str, str], int] = {}
        self._memory_since[(bot_id, group_id)] = value
