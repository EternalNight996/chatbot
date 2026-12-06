"""memory-eternal 0.54 适配层（R1 / C）。

服务边界：
- 记忆内容存 memory-eternal 0.54 自己的 vault / SQLite（独立端口、独立库名）；
- chatbot 只通过 HTTP API 读写，不复制一份记忆正文；
- 隔离靠卡片标签：host:<bot_id> + memtype:daily|knowledge；core 用 0.54 原生
  kind=core，并加 host 标签。
- 检索：daily 只返回同 host；knowledge 跨 host 共享；core 只返回同 host，
  且分数乘 1.5（核心记忆加权）。
"""
from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from .memory_rules import core_guard, decide

logger = logging.getLogger(__name__)

HOST_TAG = "host:"
TYPE_TAG = "memtype:"
DAILY = "daily"
KNOWLEDGE = "knowledge"
CORE_WEIGHT = 1.5
CORE_BONUS = 2.0

_KNOWLEDGE_RE = re.compile(
    r"怎么|如何|为什么|为啥|是什么|报错|错误|配置|部署|接口|代码|项目|架构|测试|"
    r"模型|插件|工具|版本|安装|使用|文档|原理|方案|memory-eternal|MengBot",
    re.I,
)
_DAILY_RE = re.compile(
    r"我(?:喜欢|不喜欢|住|在|叫|的|记得|今天|明天|最近|想|要)|"
    r"生日|称呼|习惯|口味|作息|情绪|关系|朋友|家人|地址|电话",
)


def classify(text: str) -> str:
    """轻量、可复现的 type 判定；模型抽取结果可显式覆盖。"""
    value = str(text or "")
    if _KNOWLEDGE_RE.search(value):
        return KNOWLEDGE
    if _DAILY_RE.search(value):
        return DAILY
    return DAILY


def _tags(card: dict) -> list[str]:
    raw = card.get("tags")
    if isinstance(raw, list):
        return [str(x) for x in raw]
    if isinstance(raw, str):
        try:
            import json

            value = json.loads(raw)
            return [str(x) for x in value] if isinstance(value, list) else []
        except (ValueError, TypeError):
            return [x.strip() for x in raw.split(",") if x.strip()]
    return []


def card_meta(card: dict) -> dict:
    tags = _tags(card)
    host = ""
    memtype = ""
    project = ""
    version = ""
    expires = ""
    for tag in tags:
        if tag.startswith(HOST_TAG):
            host = tag[len(HOST_TAG):]
        elif tag.startswith(TYPE_TAG):
            memtype = tag[len(TYPE_TAG):]
        elif tag.startswith("project:"):
            project = tag[len("project:"):]
        elif tag.startswith("version:"):
            version = tag[len("version:"):]
        elif tag.startswith("expires:"):
            expires = tag[len("expires:"):]
    return {
        "host": host,
        "memtype": memtype or KNOWLEDGE,
        "core": str(card.get("kind") or "") == "core",
        "project": project,
        "version": version,
        "expires": expires,
        "tags": tags,
    }


def _expired(meta: dict) -> bool:
    value = str(meta.get("expires") or "").strip()
    if not value:
        return False
    try:
        from datetime import date
        return date.fromisoformat(value[:10]) < date.today()
    except ValueError:
        return False


class EternalMemory:
    def __init__(
        self,
        *,
        base_url: str,
        db_name: str = "",
        vault: str = "",
        enabled: bool = True,
        timeout: float = 2.0,
        token: str = "",
        agent_name: str = "",
        space: str = "chatbot",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = str(base_url or "").rstrip("/")
        self.db_name = str(db_name or "")
        self.vault = str(vault or "")
        self.enabled = bool(enabled and self.base_url)
        self.timeout = max(0.2, float(timeout or 2.0))
        # 宿主密钥（mek_…）：memory-eternal 只认它判断身份与空间。
        # 没有它时写入会被 401 拒绝（错误里带登记方法），不会静默落到公共库。
        self.token = str(token or "").strip()
        # 宿主名：免 token 过渡期 memory-eternal 按这个头（X-Memory-Agent）认身份、归到对应空间。
        # 有 token 时也一起发 —— 身份仍以密钥为准，这个头只作兼容/排障线索。
        self.agent_name = str(agent_name or "").strip()
        self.space = str(space or "chatbot").strip()
        self._client = client
        self._owns_client = client is None

    def _auth(self) -> dict:
        headers = {}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if self.agent_name:
            headers["X-Memory-Agent"] = self.agent_name
        return headers

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    async def health(self) -> dict:
        if not self.enabled:
            return {"ok": False, "error": "disabled"}
        try:
            resp = await self._http().get(self.base_url + "/api/health", headers=self._auth())
            resp.raise_for_status()
            data = resp.json()
            return {
                "ok": bool(data.get("ok")),
                "version": data.get("version"),
                "db": data.get("db"),
                "vault": data.get("vault"),
                "cards": data.get("cards"),
                "capabilities": list(data.get("capabilities") or []),
                "identity": str(data.get("identity") or ""),
                "space": str(data.get("space") or ""),
            }
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__}

    async def write(
        self,
        *,
        host: str,
        text: str,
        title: str = "",
        memtype: str = "",
        source: str = "chatbot",
        core: bool = False,
        extra_tags: list[str] | None = None,
    ) -> dict:
        if not self.enabled or not str(text or "").strip():
            return {"ok": False, "error": "disabled_or_empty"}
        decision = decide(text, memtype=memtype, source=source)
        if decision["sensitive_hit"]:
            # R1：命中敏感信息直接拒绝，不降级、不脱敏后写入。
            return {
                "ok": False,
                "error": "sensitive_blocked",
                "sensitive_hit": True,
                "reason_code": decision["reason_code"],
            }
        # core 是独立记忆类型，不能继续沿用 classify 的 daily/knowledge，
        # 否则核心卡在列表里会显示成日常卡，后续按类型过滤会漏掉。
        meta_type = "core" if core else decision["mem_type"]
        card_title = (str(title or "").strip() or str(text).strip()[:40])[:80]
        existing = await self.cards(host=host, limit=500)
        if core:
            # R6/R7/R8：只允许 approved 卡、单 host ≤6 条/≤2000 字、时效内容不得 core。
            current_core = [card for card in existing if card.get("core")]
            guard = core_guard(
                str(text),
                current_core,
                extra_chars=len(card_title) + len(str(text).strip()),
            )
            if not guard["ok"]:
                return {"ok": False, "error": "core_rejected", **guard}
        body = str(text).strip()
        for card in existing:
            # R10：同一 host 的完全相同内容只保留一张卡。
            summary = str(card.get("summary") or card.get("excerpt") or "").strip()
            if str(card.get("title") or "") == card_title and (
                not summary or summary[:80] == body[:80]
            ):
                return {
                    "ok": True,
                    "path": card.get("path") or "",
                    "memtype": card.get("memtype") or meta_type,
                    "core": bool(card.get("core")),
                    "deduped": True,
                    "reason_code": "R10:deduped",
                }
        payload = {
            "kind": "core" if core else KNOWLEDGE,
            "title": card_title,
            "tags": [HOST_TAG + str(host), TYPE_TAG + meta_type] + [str(x) for x in (extra_tags or []) if str(x).strip()],
            "body": body[:8000],
            "space": "private",
            "visibility": "private",
            "source": source,
            "reason": "chatbot R1 memory write",
            "dedup": True,
        }
        try:
            resp = await self._http().post(self.base_url + "/api/write", json=payload, headers=self._auth())
            resp.raise_for_status()
            data = resp.json()
            if data.get("ok") is False:
                return {"ok": False, "error": str(data.get("error") or "write_rejected"), "reason": data.get("reason", "")}
            path = str(data.get("path") or "")
            existing = data.get("existing") or {}
            if not path and isinstance(existing, dict):
                path = str(existing.get("path") or "")
            deduped = bool(data.get("deduped") or (not path and existing))
            # **不再自批**：宿主身份不能走 /api/audit/approve（服务端 AUDIT_OWNER_ONLY）。
            # 需要“写完即可见”的空间，由业主在面板给该宿主开「私有免审」（privateAutoApprove）。
            if core:
                self._audit_core(path, core=True)
            return {
                "ok": True,
                "path": path,
                "memtype": meta_type,
                "core": core,
                "deduped": deduped,
                "reason_code": decision["reason_code"],
            }
        except Exception as exc:
            logger.warning("memory-eternal write failed: %s", type(exc).__name__)
            return {"ok": False, "error": type(exc).__name__}

    async def recall(self, query: str, *, host: str, limit: int = 6, scene: str = "") -> list[dict]:
        if not self.enabled or not str(query or "").strip():
            return []
        try:
            resp = await self._http().get(
                self.base_url + "/api/search",
                params={**{"q": str(query)[:200], "bot": str(host), "limit": max(1, int(limit)), "policy": "hard"}, **({"scene": scene} if scene else {})},
                headers=self._auth(),
            )
            resp.raise_for_status()
            data = resp.json()
            hits = data.get("hits") or data.get("cards") or []
            server_filtered = bool(data.get("bot") or data.get("filtered") or data.get("serverFiltered"))
        except Exception as exc:
            logger.debug("memory-eternal recall failed: %s", type(exc).__name__)
            return []
        out: list[dict] = []
        for card in hits:
            meta = card_meta(card)
            if _expired(meta):
                continue
            # 兼容旧服务：它还不认 bot 参数时，客户端必须兜底过滤，避免跨机器人串记忆。
            if not server_filtered and meta["memtype"] == DAILY and meta["host"] != str(host):
                continue
            if not server_filtered and meta["core"] and meta["host"] != str(host):
                continue
            if not server_filtered and not meta["host"]:
                continue
            score = float(card.get("score") or 0)
            if meta["core"]:
                score = score * CORE_WEIGHT + CORE_BONUS
            out.append(
                {
                    "path": card.get("path") or "",
                    "title": card.get("title") or "",
                    "summary": card.get("summary") or card.get("excerpt") or "",
                    "score": score,
                    "memtype": meta["memtype"],
                    "core": meta["core"],
                    "host": meta["host"] or str(host),
                    "tags": card.get("tags") or [],
                }
            )
        out.sort(key=lambda item: item["score"], reverse=True)
        return out[: max(1, int(limit))]

    async def retag(self, *, dry_run: bool = True, host: str = "") -> dict:
        """调用服务端批量回填来源标签；dry_run=True 只预览。"""
        if not self.enabled:
            return {"ok": False, "error": "disabled"}
        try:
            resp = await self._http().post(
                self.base_url + "/api/cards/retag",
                json={"dryRun": bool(dry_run), "host": str(host or "")},
                timeout=120.0,
                headers=self._auth(),
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            logger.warning("memory-eternal retag failed: %s", type(exc).__name__)
            return {"ok": False, "error": type(exc).__name__}

    async def cards(
        self, *, host: str = "", memtype: str = "", limit: int = 200
    ) -> list[dict]:
        if not self.enabled:
            return []
        try:
            resp = await self._http().get(
                self.base_url + "/api/cards",
                params={
                    "status": "approved",
                    "limit": min(max(int(limit), 1), 500),
                    **({"space": self.space} if host and self.space else {}),
                },
                headers=self._auth(),
            )
            resp.raise_for_status()
            cards = resp.json().get("cards") or []
        except Exception as exc:
            logger.debug("memory-eternal cards failed: %s", type(exc).__name__)
            return []
        out = []
        for card in cards:
            meta = card_meta(card)
            if host and meta["host"] != str(host):
                continue
            if memtype and meta["memtype"] != memtype:
                continue
            item = dict(card)
            item.update(meta)
            out.append(item)
        return out

    async def core_prompt(self, *, host: str, limit: int = 6, max_chars: int = 2000) -> str:
        cards = [c for c in await self.cards(host=host, limit=500) if c.get("core") and not _expired(c)]
        if not cards:
            return ""
        lines: list[str] = []
        chars = 0
        for card in cards[: max(1, int(limit))]:
            title = str(card.get("title") or "").strip()
            summary = str(card.get("summary") or "").strip()
            if not title and not summary:
                continue
            line = "- " + (title or "核心记忆") + ("：" + summary if summary else "")
            if chars + len(line) > max_chars:
                break
            lines.append(line[:max_chars])
            chars += len(line)
        if not lines:
            return ""
        return "【核心记忆·必须遵守】\n" + "\n".join(lines)

    async def set_core(self, path: str, *, core: bool, confirm: bool = False) -> dict:
        if not self.enabled or not path:
            return {"ok": False, "error": "disabled_or_no_path"}
        if core:
            # R6：只允许已审核通过的卡片；R7/R8：同一 host 的 core 上限与内容形态。
            approved = await self.cards(host="", limit=500)
            card = next(
                (item for item in approved if str(item.get("path") or "") == str(path)),
                None,
            )
            if card is None:
                return {
                    "ok": False,
                    "error": "core_rejected",
                    "reason_code": "R6:approved_only",
                    "reason": "只有已审核通过的卡片才能标为核心记忆。",
                }
            if str(card.get("memtype") or KNOWLEDGE) == KNOWLEDGE and not confirm:
                # R9：knowledge 标 core 会对所有 bot 注入，必须主管显式确认。
                return {
                    "ok": False,
                    "error": "core_rejected",
                    "reason_code": "R9:confirm_required",
                    "reason": "知识卡设为核心会对所有机器人生效，需要主管确认。",
                }
            host = str(card.get("host") or "")
            siblings = [
                item
                for item in approved
                if item.get("core")
                and str(item.get("host") or "") == host
                and str(item.get("path") or "") != str(path)
            ]
            content = str(card.get("title") or "") + str(
                card.get("summary") or card.get("excerpt") or ""
            )
            guard = core_guard(content, siblings, extra_chars=len(content))
            if not guard["ok"]:
                return {"ok": False, "error": "core_rejected", **guard}
        # core=False：撤销核心记忆需要业主在面板处理（宿主不能自批/自撤）
        if not core:
            return {
                "ok": False,
                "error": "owner_required",
                "reason_code": "C2:owner_only",
                "reason": "撤销核心记忆需要业主在审核中心处理（宿主不能自批或自撤核心）。",
            }
        # 审批口径（2026-12-05 业主拍板）：宿主**不能自批**。
        # 标核心 = 提交一张 core 待审卡（本宿主私有空间）；服务端按审核配置决定：
        #   · 配置豁免 core（auditMode=none 或 auditExemptKinds 含 core）→ 直接生效；
        #   · 默认 → pending，业主在审核中心批准后生效。
        payload = {
            "kind": "core",
            "title": str(card.get("title") or "核心记忆"),
            "tags": [
                f"{HOST_TAG}{host}",
                f"{TYPE_TAG}core",
                f"core-request:{path}",
            ],
            "body": str(card.get("summary") or card.get("title") or "核心记忆（待业主补充正文）"),
            "source": "chatbot:core-request",
            "visibility": "private",
            "reason": "核心记忆申请（原卡 " + str(path) + "）",
        }
        try:
            resp = await self._http().post(
                self.base_url + "/api/write",
                json=payload,
                headers=self._auth(),
            )
            resp.raise_for_status()
            data = resp.json() if resp.content else {}
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, **self._hint_of(exc)}
        if isinstance(data, dict) and data.get("ok") is False:
            return {
                "ok": False,
                "error": str(data.get("error") or "write_rejected"),
                **self._hint_of(data if isinstance(data, dict) else None),
            }
        self._audit_core(path, core=True)
        new_path = str((data or {}).get("path") or "")
        status = str((data or {}).get("status") or "pending")
        return {
            "ok": True,
            "path": new_path or str(path),
            "core": True,
            "status": status,
            "pending": status != "approved",
            "note": "已提交核心记忆待审卡，业主批准后生效。"
            if status != "approved"
            else "已生效（审核配置豁免了核心记忆）。",
        }

    @staticmethod
    def _hint_of(payload) -> dict:
        """把服务端「可执行错误」（code/hint/example）原样带给调用方。

        为什么需要：服务端现在所有拒绝都带 hint + example（例如 NOT_REGISTERED 会告诉你
        去哪登记、KEY_REVOKED 会告诉你重新发 key）。如果这里只留一句 "HTTP 401"，
        用户永远不知道该做什么 —— 这正是「错误有反馈」那条规则要防的事。
        """
        data = payload
        if not isinstance(data, dict):
            resp = getattr(payload, "response", None)
            if resp is None:
                return {}
            try:
                data = resp.json()
            except Exception:
                return {}
        if not isinstance(data, dict):
            return {}
        out = {}
        for key in ("code", "hint", "example"):
            if data.get(key):
                out[key] = str(data[key])
        if data.get("error") and "error" not in out:
            out["error"] = str(data["error"])
        return out

    def _audit_core(self, path: str, *, core: bool) -> None:
        """核心记忆变更留痕；写失败不影响主操作。"""
        if not self.vault or not path:
            return
        try:
            from datetime import datetime, timezone
            from pathlib import Path

            audit = Path(self.vault) / "core-audit.log"
            audit.parent.mkdir(parents=True, exist_ok=True)
            line = "%s %s %s\n" % (
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "set" if core else "unset",
                str(path),
            )
            with audit.open("a", encoding="utf-8") as handle:
                handle.write(line)
        except Exception:
            logger.debug("core audit write skipped")

    async def delete(self, path: str) -> dict:
        if not self.enabled or not path:
            return {"ok": False, "error": "disabled_or_no_path"}
        try:
            resp = await self._http().post(
                self.base_url + "/api/delete",
                params={"path": str(path), "permanent": "1"},
                headers=self._auth(),
            )
            resp.raise_for_status()
            return {"ok": True, "path": path}
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, **self._hint_of(exc)}

    @staticmethod
    def format_context(hits: list[dict]) -> str:
        if not hits:
            return ""
        lines = []
        for hit in hits:
            label = "核心" if hit.get("core") else ("日常" if hit.get("memtype") == DAILY else "记忆")
            text = str(hit.get("summary") or hit.get("title") or "").strip()
            if text:
                lines.append(f"- [{label}] {text[:200]}")
        if not lines:
            return ""
        return "【记忆召回】\n" + "\n".join(lines)


def from_settings(settings) -> EternalMemory:
    return EternalMemory(
        base_url=getattr(settings, "memory_eternal_url", ""),
        db_name=getattr(settings, "memory_eternal_db", ""),
        vault=getattr(settings, "memory_eternal_vault", ""),
        enabled=getattr(settings, "memory_eternal_enabled", False),
        timeout=getattr(settings, "memory_eternal_timeout", 2.0),
        token=getattr(settings, "memory_eternal_token", ""),
        agent_name=getattr(settings, "memory_eternal_agent", "chatbot"),
        space=getattr(settings, "memory_eternal_space", "chatbot"),
    )
