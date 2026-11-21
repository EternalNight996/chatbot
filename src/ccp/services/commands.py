from __future__ import annotations

import asyncio
import json
import logging
import re

from ..db import Database
from ..ids import new_id, now_ms
from ..ingest import Ingest
from ..writer import Writer
from .bots import BotService

logger = logging.getLogger(__name__)

MENTION = re.compile(r"@([0-9A-Za-z_\u4e00-\u9fa5·]+)")

REQUIRED_CAP = {
    "news.publish": "message.send",
    "message.send": "message.send",
    "bot.enable": "config.update",
    "bot.disable": "config.update",
    "persona.update": "memory.write",
    "antirevoke.toggle": "config.update",
    "bot.restart": "bot.reload",
}

NEEDS_WORKING = {"news.publish", "message.send"}

HEADLINES = [
    "国产大模型集体降价，开发者调用成本再降 40%",
    "多模态 Agent 进入生产环境：三类落地场景跑通",
    "开源机器人框架发布新版，MCP 成为标配",
    "AI 客服满意度首次超过人工：来自 12 家企业的样本",
    "聊天机器人合规新规落地：留痕与防撤回成为刚需",
]

INTENT_RULES: list[tuple[str, re.Pattern]] = [
    ("bot.enable", re.compile(r"开启工作|开工|上班|启用|打开工作|恢复工作")),
    ("bot.disable", re.compile(r"关闭工作|下班|停用|暂停工作|休息|关闭休息")),
    ("antirevoke.toggle", re.compile(r"防撤回")),
    ("persona.update", re.compile(r"人设|定位|改成|设定|语气|改成这样")),
    ("news.publish", re.compile(r"推广|播报|发布.*新闻|今日新闻|新闻")),
]


def parse_intent(text: str) -> tuple[str, dict]:
    raw = text.strip()
    if not raw:
        return "message.send", {"text": ""}
    for action, pattern in INTENT_RULES:
        if pattern.search(raw):
            if action == "news.publish":
                headline = _after_colon(raw) or HEADLINES[now_ms() // 86_400_000 % len(HEADLINES)]
                return action, {"headline": headline}
            if action == "persona.update":
                persona = _after_colon(raw) or re.sub(MENTION, "", raw).strip()
                persona = re.sub(r"^(更新|修改)?(一下)?(人设|定位|语气)[：:，,]?", "", persona).strip()
                return action, {"text": persona or raw}
            if action == "antirevoke.toggle":
                enabled = not re.search(r"关闭|关掉|停用|不要", raw)
                return action, {"enabled": enabled}
            return action, {}
    return "message.send", {"text": raw}


def _after_colon(text: str) -> str:
    match = re.search(r"[：:]\s*(.+)$", text)
    return match.group(1).strip() if match else ""


class CommandService:
    def __init__(self, db: Database, writer: Writer, ingest: Ingest, bots: BotService) -> None:
        self._db = db
        self._writer = writer
        self._ingest = ingest
        self._bots = bots
        self._adapter = None
        self._adapters: dict[str, object] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    def set_adapter(self, adapter) -> None:
        self._adapter = adapter

    def register_adapter(self, name: str, adapter: object) -> None:
        self._adapters[name] = adapter
        if self._adapter is None:
            self._adapter = adapter

    def set_adapters(self, adapters: dict[str, object]) -> None:
        self._adapters = dict(adapters)

    # ------------------------------------------------------------- create
    async def create(
        self,
        *,
        text: str | None = None,
        action: str | None = None,
        bot_ids: list[str] | None = None,
        args: dict | None = None,
        idempotency_key: str | None = None,
        actor: str = "human",
    ) -> dict:
        if idempotency_key:
            existing = await self._db.query_one(
                "SELECT id FROM commands WHERE idempotency_key = ?", [idempotency_key]
            )
            if existing:
                return await self.get(existing["id"])

        raw_text = (text or "").strip()
        mentions: list[str] = []
        if action is None:
            action, args = parse_intent(raw_text)
            mentions = MENTION.findall(raw_text)
        args = dict(args or {})
        if action == "persona.update" and not str(args.get("text") or "").strip():
            raise ValueError("persona_text_required")

        targets = await self._resolve_targets(mentions, bot_ids)
        command_id = new_id("cmd")
        now = now_ms()
        await self._writer.sql(
            """
            INSERT INTO commands
              (id, idempotency_key, text, intent, action, args, target_selector, mode, dry_run,
               risk, state, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'queue', 0, ?, 'queued', ?, ?)
            """,
            [
                command_id,
                idempotency_key,
                raw_text,
                action,
                action,
                json.dumps(args, ensure_ascii=False),
                json.dumps({"bot_ids": [b["id"] for b in targets]}, ensure_ascii=False),
                "high" if action in {"bot.disable", "antirevoke.toggle"} else "write",
                actor,
                now,
            ],
        )
        for bot in targets:
            await self._writer.sql(
                "INSERT INTO command_targets (command_id, bot_id, state) VALUES (?, ?, 'pending')",
                [command_id, bot["id"]],
            )

        await self._emit(
            "command.queued",
            {
                "command_id": command_id,
                "text": raw_text,
                "action": action,
                "targets": [{"bot_id": b["id"], "name": b["name"], "platform": b["platform"]} for b in targets],
            },
        )

        task = asyncio.create_task(self._execute(command_id), name=f"cmd-{command_id}")
        self._tasks[command_id] = task
        task.add_done_callback(lambda _t, cid=command_id: self._tasks.pop(cid, None))
        return await self.get(command_id)

    async def _resolve_targets(self, mentions: list[str], bot_ids: list[str] | None) -> list[dict]:
        bots = await self._bots.list()
        if bot_ids:
            wanted = set(bot_ids)
            return [b for b in bots if b["id"] in wanted]
        if mentions:
            if any(m in {"全部", "所有人", "all"} for m in mentions):
                return bots
            picked = []
            seen: set[str] = set()
            for token in mentions:
                exact = [b for b in bots if token == b["name"]]
                qualified = [
                    b
                    for b in bots
                    if token
                    in {
                        b["platform_name"] + b["name"],
                        b["platform_name"] + "平台助手" + b["name"],
                    }
                ]
                loose = [b for b in bots if b["name"] in token] if not (exact or qualified) else []
                for bot in exact or qualified or loose:
                    if bot["id"] not in seen:
                        seen.add(bot["id"])
                        picked.append(bot)
            return picked
        return bots

    # ------------------------------------------------------------ execute
    async def _execute(self, command_id: str) -> None:
        try:
            command = await self.get(command_id)
            if command is None:
                return
            await self._set_state(command_id, "dispatched", dispatched_at=now_ms())
            advertised = [
                {"bot_id": t["bot_id"], "name": t["name"], "state": "dispatched"} for t in command["targets"]
            ]
            await self._emit(
                "command.dispatched",
                {"command_id": command_id, "action": command["action"], "targets": advertised},
            )

            args = command["args"]
            for target in command["targets"]:
                await self._run_target(command, target, args)

            await self._finalize(command_id)
        except Exception:  # never leave a command stuck without a terminal state
            logger.exception("command execution failed: %s", command_id)
            await self._set_state(command_id, "failed", completed_at=now_ms())
            await self._emit("command.completed", {"command_id": command_id, "state": "failed"})

    async def _run_target(self, command: dict, target: dict, args: dict) -> None:
        bot = await self._bots.get(target["bot_id"])
        now = now_ms()
        if bot is None:
            await self._target_state(command["id"], target["bot_id"], "failed", "bot_not_found")
            return

        required = REQUIRED_CAP.get(command["action"], "message.send")
        supported = {c["capability"] for c in bot["capabilities"] if c["supported"]}
        if required not in supported:
            await self._target_state(command["id"], target["bot_id"], "skipped", f"missing_capability:{required}")
            await self._emit(
                "command.acked",
                {
                    "command_id": command["id"],
                    "bot_id": bot["id"],
                    "action": command["action"],
                    "state": "skipped",
                    "reason": f"missing_capability:{required}",
                },
            )
            return

        if command["action"] in NEEDS_WORKING and bot["work_state"] == "paused":
            await self._target_state(command["id"], target["bot_id"], "skipped", "work_paused")
            await self._emit(
                "command.acked",
                {
                    "command_id": command["id"],
                    "bot_id": bot["id"],
                    "action": command["action"],
                    "state": "skipped",
                    "reason": "work_paused",
                },
            )
            return

        adapter = self._adapters.get(bot.get("transport") or "") or self._adapter
        if adapter is None:
            await self._target_state(command["id"], target["bot_id"], "failed", "adapter_unavailable")
            return

        try:
            ack = await asyncio.wait_for(
                adapter.invoke(command["action"], bot, args, command_id=command["id"]),
                timeout=25,
            )
        except asyncio.TimeoutError:
            await self._target_state(command["id"], target["bot_id"], "failed", "timeout")
            await self._emit(
                "command.acked",
                {"command_id": command["id"], "bot_id": bot["id"], "action": command["action"], "state": "failed", "reason": "timeout"},
            )
            return
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("adapter invoke failed")
            await self._target_state(command["id"], target["bot_id"], "failed", str(exc))
            return

        await self._target_state(command["id"], target["bot_id"], "acked", None, detail=ack)
        await self._emit(
            "command.acked",
            {
                "command_id": command["id"],
                "bot_id": bot["id"],
                "action": command["action"],
                "state": "acked",
                "detail": ack,
            },
        )

    async def _finalize(self, command_id: str) -> None:
        rows = await self._db.query(
            "SELECT state FROM command_targets WHERE command_id = ?", [command_id]
        )
        states = [row["state"] for row in rows]
        if not states:
            state = "failed"
        elif all(s == "skipped" for s in states):
            state = "skipped"
        elif all(s in {"acked", "skipped"} for s in states) and any(s == "acked" for s in states):
            state = "done"
        elif any(s == "acked" for s in states):
            state = "partial"
        else:
            state = "failed"
        await self._set_state(command_id, state, completed_at=now_ms())
        await self._emit("command.completed", {"command_id": command_id, "state": state})

    # -------------------------------------------------------------- reads
    async def get(self, command_id: str) -> dict | None:
        row = await self._db.query_one("SELECT * FROM commands WHERE id = ?", [command_id])
        if row is None:
            return None
        targets = await self._db.query(
            """
            SELECT ct.*, b.name, b.platform, b.avatar_color
            FROM command_targets ct
            LEFT JOIN bots b ON b.id = ct.bot_id
            WHERE ct.command_id = ?
            ORDER BY b.name
            """,
            [command_id],
        )
        command = dict(row)
        command["args"] = json.loads(command["args"] or "{}")
        command["targets"] = [
            {
                "bot_id": t["bot_id"],
                "name": t["name"] or t["bot_id"],
                "platform": t["platform"] or "",
                "avatar_color": t["avatar_color"],
                "state": t["state"],
                "error": t["error"],
                "detail": json.loads(t["detail"] or "{}"),
                "ack_at": t["ack_at"],
            }
            for t in targets
        ]
        return command

    async def list(self, limit: int = 50) -> list[dict]:
        rows = await self._db.query(
            "SELECT id FROM commands ORDER BY created_at DESC LIMIT ?", [limit]
        )
        out = []
        for row in rows:
            command = await self.get(row["id"])
            if command:
                out.append(command)
        return out

    async def wait(self, command_id: str, timeout: float = 20) -> dict | None:
        task = self._tasks.get(command_id)
        if task:
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
            except asyncio.TimeoutError:
                pass
        return await self.get(command_id)

    # ------------------------------------------------------------ helpers
    async def _set_state(self, command_id: str, state: str, **fields) -> None:
        sets = ["state = ?"]
        params: list = [state]
        for key, value in fields.items():
            sets.append(f"{key} = ?")
            params.append(value)
        params.append(command_id)
        await self._writer.sql(f"UPDATE commands SET {', '.join(sets)} WHERE id = ?", params)

    async def _target_state(self, command_id: str, bot_id: str, state: str, error: str | None, detail: dict | None = None) -> None:
        await self._writer.sql(
            "UPDATE command_targets SET state = ?, ack_at = ?, error = ?, detail = ?"
            " WHERE command_id = ? AND bot_id = ?",
            [state, now_ms(), error, json.dumps(detail or {}, ensure_ascii=False), command_id, bot_id],
        )

    async def _emit(self, kind: str, payload: dict) -> None:
        await self._ingest.emit(
            [
                {
                    "ts": now_ms(),
                    "bot_id": payload.get("bot_id"),
                    "platform": None,
                    "kind": kind,
                    "session_id": None,
                    "trace_id": new_id("tr"),
                    "level": "error" if payload.get("state") == "failed" else "info",
                    "payload": payload,
                }
            ]
        )