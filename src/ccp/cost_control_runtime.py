"""成本闸门的运行时部分：审批台账 + 用量账 + 出站模型调用拦截。

策略判定仍在 ``cost_control.CostControl``；本模块补上三件事：

1. 需要审批时落一条不可变请求（bot、预计花费、档位、审批人、时间）。
2. 批准/拒绝单独落决策；只读回查。
3. 没有批准决策时，``BudgetGate.authorize_model_call`` 抛错，调用方不得发模型请求。

台账用 JSON 文件（``data/cost_approvals.json`` / ``data/cost_usage.json``），
不新增 DB 迁移；金额是按 token 估算，不是供应商账单。
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from .cost_control import (
    CostControl,
    CostControlError,
    CostDecision,
    estimate_messages_tokens,
)


def now_ms() -> int:
    return int(time.time() * 1000)


def _day_key(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d")


def _month_key(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000).strftime("%Y-%m")


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


class _JsonStore:
    """小型原子 JSON 存储；锁只覆盖单进程，跨进程由调用方避免并发写。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _default(self) -> dict[str, Any]:
        return {}

    def _read(self) -> dict[str, Any]:
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            loaded = None
        return loaded if isinstance(loaded, dict) else self._default()

    def _write(self, data: Mapping[str, Any]) -> None:
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)


class ApprovalLedger(_JsonStore):
    """审批请求台账；字段固定，决策只允许从 pending 走一次。"""

    def _default(self) -> dict[str, Any]:
        return {"requests": {}}

    def create(
        self,
        *,
        bot_id: str,
        projected_global_cny: float,
        projected_bot_cny: float,
        projected_month_cny: float,
        level: str,
        approver: str,
        reason: str,
        turn_id: str = "",
        model: str = "",
    ) -> dict[str, Any]:
        record = {
            "request_id": "apr-" + uuid.uuid4().hex[:12],
            "bot_id": str(bot_id),
            "projected_global_cny": round(float(projected_global_cny), 4),
            "projected_bot_cny": round(float(projected_bot_cny), 4),
            "projected_month_cny": round(float(projected_month_cny), 4),
            "level": str(level),
            "approver": str(approver),
            "requested_at": now_ms(),
            "decision": "pending",
            "decided_at": None,
            "decided_by": None,
            "reason": str(reason),
            "turn_id": str(turn_id or ""),
            "model": str(model or ""),
            "consumed_at": None,
        }
        with self._lock:
            data = self._read()
            data.setdefault("requests", {})[record["request_id"]] = record
            self._write(data)
        return _copy(record)

    def get(self, request_id: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._read().get("requests", {}).get(str(request_id))
        return _copy(record) if record else None

    def list(
        self,
        *,
        bot_id: str | None = None,
        decision: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self._lock:
            records = list(self._read().get("requests", {}).values())
        if bot_id:
            records = [item for item in records if item.get("bot_id") == bot_id]
        if decision:
            records = [item for item in records if item.get("decision") == decision]
        records.sort(key=lambda item: int(item.get("requested_at") or 0), reverse=True)
        return [_copy(item) for item in records[: max(1, min(int(limit), 500))]]

    def decide(self, request_id: str, decision: str, decided_by: str) -> dict[str, Any]:
        normalized = str(decision or "").strip().lower()
        if normalized not in {"approved", "denied"}:
            raise ValueError("decision must be approved or denied")
        if not str(decided_by or "").strip():
            raise ValueError("decided_by_required")
        with self._lock:
            data = self._read()
            record = data.get("requests", {}).get(str(request_id))
            if record is None:
                raise KeyError(request_id)
            if str(decided_by).strip().lower() == str(record.get("bot_id") or "").strip().lower():
                raise ValueError("self_approval_forbidden")
            if record.get("decision") != "pending":
                raise ValueError("approval_already_decided")
            record["decision"] = normalized
            record["decided_at"] = now_ms()
            record["decided_by"] = str(decided_by)
            self._write(data)
        return _copy(record)

    def _consume_locked(self, data: dict[str, Any], request_id: str, bot_id: str) -> dict[str, Any]:
        record = data.get("requests", {}).get(str(request_id))
        if record is None:
            raise CostControlError("BUDGET_APPROVAL_INVALID", f"审批请求不存在：{request_id}")
        if record.get("decision") != "approved":
            raise CostControlError(
                "BUDGET_APPROVAL_REQUIRED",
                f"审批请求 {request_id} 尚未批准（当前 {record.get('decision')}），不得发起模型调用",
                hint="等待审批人批准；拒绝或 pending 都不能调用模型",
                details={"request_id": request_id, "decision": record.get("decision")},
            )
        if str(record.get("bot_id")) != str(bot_id):
            raise CostControlError(
                "BUDGET_APPROVAL_INVALID",
                f"审批请求 {request_id} 属于 bot {record.get('bot_id')}，不能给 {bot_id} 使用",
            )
        if record.get("consumed_at"):
            raise CostControlError(
                "BUDGET_APPROVAL_INVALID",
                f"审批请求 {request_id} 已被使用，不能重复放行",
                details={"request_id": request_id, "consumed_at": record.get("consumed_at")},
            )
        record["consumed_at"] = now_ms()
        record["consumed_by_bot_id"] = str(bot_id)
        return record

    def consume(self, request_id: str, bot_id: str) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            record = self._consume_locked(data, request_id, bot_id)
            self._write(data)
        return _copy(record)

    def consume_any_approved(self, bot_id: str) -> dict[str, Any] | None:
        """取最早的一条已批准且未消费记录；一次批准只放行一次模型调用。"""
        with self._lock:
            data = self._read()
            records = [
                item
                for item in data.get("requests", {}).values()
                if item.get("decision") == "approved"
                and not item.get("consumed_at")
                and item.get("bot_id") == str(bot_id)
            ]
            if not records:
                return None
            records.sort(key=lambda item: int(item.get("requested_at") or 0))
            record = self._consume_locked(data, records[0]["request_id"], bot_id)
            self._write(data)
        return _copy(record)

    def readonly(self) -> dict[str, Any]:
        with self._lock:
            return _copy(self._read())


class UsageLedger(_JsonStore):
    """按天/月累计估算花费；只用于闸门，不替代账单。"""

    def _default(self) -> dict[str, Any]:
        return {"days": {}, "months": {}}

    def snapshot(self, bot_id: str, *, ts_ms: int | None = None) -> dict[str, Any]:
        ts = int(ts_ms if ts_ms is not None else now_ms())
        day = _day_key(ts)
        month = _month_key(ts)
        with self._lock:
            data = self._read()
        day_data = (data.get("days") or {}).get(day) or {}
        month_data = (data.get("months") or {}).get(month) or {}
        return {
            "bot_id": str(bot_id),
            "day": day,
            "month": month,
            "global_today_cny": round(float(day_data.get("global") or 0.0), 4),
            "bot_today_cny": round(float((day_data.get("bots") or {}).get(str(bot_id)) or 0.0), 4),
            "month_cny": round(float(month_data.get("global") or 0.0), 4),
        }

    def record(self, bot_id: str, cost_cny: float, *, ts_ms: int | None = None) -> dict[str, Any]:
        cost = max(0.0, float(cost_cny))
        ts = int(ts_ms if ts_ms is not None else now_ms())
        day = _day_key(ts)
        month = _month_key(ts)
        with self._lock:
            data = self._read()
            days = data.setdefault("days", {})
            day_data = days.setdefault(day, {"global": 0.0, "bots": {}})
            day_data["global"] = round(float(day_data.get("global") or 0.0) + cost, 6)
            bots = day_data.setdefault("bots", {})
            bots[str(bot_id)] = round(float(bots.get(str(bot_id)) or 0.0) + cost, 6)
            months = data.setdefault("months", {})
            month_data = months.setdefault(month, {"global": 0.0, "bots": {}})
            month_data["global"] = round(float(month_data.get("global") or 0.0) + cost, 6)
            month_bots = month_data.setdefault("bots", {})
            month_bots[str(bot_id)] = round(float(month_bots.get(str(bot_id)) or 0.0) + cost, 6)
            self._write(data)
        return self.snapshot(bot_id, ts_ms=ts)

    def readonly(self) -> dict[str, Any]:
        with self._lock:
            return _copy(self._read())


def estimate_call_cost_cny(
    messages: list[Mapping[str, Any]] | tuple[Mapping[str, Any], ...],
    max_output_tokens: int,
    *,
    input_price_per_1k_cny: float,
    output_price_per_1k_cny: float,
) -> float:
    input_tokens = estimate_messages_tokens(messages)
    output_tokens = max(0, int(max_output_tokens or 0))
    cost = (
        input_tokens / 1000.0 * float(input_price_per_1k_cny)
        + output_tokens / 1000.0 * float(output_price_per_1k_cny)
    )
    return round(max(0.0, cost), 6)


def estimate_usage_cost_cny(
    usage: Mapping[str, Any] | None,
    *,
    input_price_per_1k_cny: float,
    output_price_per_1k_cny: float,
) -> float:
    payload = usage or {}
    prompt = int(payload.get("prompt_tokens") or payload.get("input_tokens") or 0)
    completion = int(payload.get("completion_tokens") or payload.get("output_tokens") or 0)
    cost = (
        prompt / 1000.0 * float(input_price_per_1k_cny)
        + completion / 1000.0 * float(output_price_per_1k_cny)
    )
    return round(max(0.0, cost), 6)


class BudgetApprovalRequired(CostControlError):
    def __init__(self, reason: str, record: Mapping[str, Any]) -> None:
        self.request_id = str(record.get("request_id") or "")
        super().__init__(
            "BUDGET_APPROVAL_REQUIRED",
            str(reason),
            hint="审批台账已记录；批准后带 request_id 重试，pending/拒绝都不得发起模型调用",
            http_status=402,
            details={
                "request_id": self.request_id,
                "bot_id": record.get("bot_id"),
                "projected_global_cny": record.get("projected_global_cny"),
                "projected_bot_cny": record.get("projected_bot_cny"),
                "projected_month_cny": record.get("projected_month_cny"),
                "level": record.get("level"),
                "approver": record.get("approver"),
                "requested_at": record.get("requested_at"),
                "decision": record.get("decision"),
            },
        )


class BudgetGate:
    """出站模型调用前的最后一道闸门；未放行就不调用 ``_post_chat``。"""

    def __init__(
        self,
        policy: CostControl,
        approvals: ApprovalLedger | None = None,
        usage: UsageLedger | None = None,
    ) -> None:
        self.policy = policy
        self.approvals = approvals or ApprovalLedger(Path("data") / "cost_approvals.json")
        self.usage = usage or UsageLedger(Path("data") / "cost_usage.json")

    def authorize_model_call(
        self,
        *,
        bot_id: str,
        turn_id: str = "",
        estimated_cost_cny: float = 0.0,
        model: str = "",
        approval_id: str | None = None,
    ) -> CostDecision:
        if not self.policy.config.enabled:
            return CostDecision(True, "COST_CONTROL_DISABLED", "成本管控已关闭")
        cost = max(0.0, float(estimated_cost_cny))
        if approval_id:
            record = self.approvals.consume(approval_id, bot_id)
            return CostDecision(
                True,
                "BUDGET_APPROVED",
                f"审批 {approval_id} 已放行本次模型调用",
                action="approved",
                details={
                    "request_id": approval_id,
                    "bot_id": bot_id,
                    "approver": record.get("approver"),
                    "decided_by": record.get("decided_by"),
                    "estimated_cost_cny": cost,
                },
            )
        approved = self.approvals.consume_any_approved(bot_id)
        if approved:
            return CostDecision(
                True,
                "BUDGET_APPROVED",
                f"已有批准记录 {approved['request_id']}，放行本次模型调用",
                action="approved",
                details={
                    "request_id": approved["request_id"],
                    "bot_id": bot_id,
                    "approver": approved.get("approver"),
                    "decided_by": approved.get("decided_by"),
                    "estimated_cost_cny": cost,
                },
            )
        snapshot = self.usage.snapshot(bot_id)
        projected_global = snapshot["global_today_cny"] + cost
        projected_bot = snapshot["bot_today_cny"] + cost
        projected_month = snapshot["month_cny"] + cost
        decision = self.policy.check_budget(
            bot_id=bot_id,
            projected_global_cny=projected_global,
            projected_bot_cny=projected_bot,
            projected_month_cny=projected_month,
        )
        if decision.allowed:
            return decision
        if not decision.requires_approval:
            raise CostControlError(
                "BUDGET_BLOCKED",
                decision.reason,
                hint="预算闸门未放行，不得发起模型调用",
                details=decision.details,
            )
        record = self.approvals.create(
            bot_id=bot_id,
            projected_global_cny=projected_global,
            projected_bot_cny=projected_bot,
            projected_month_cny=projected_month,
            level=str(decision.details.get("approval_reason") or "budget"),
            approver=decision.approver,
            reason=decision.reason,
            turn_id=turn_id,
            model=model,
        )
        raise BudgetApprovalRequired(decision.reason, record)

    def record_spend(self, bot_id: str, cost_cny: float) -> dict[str, Any]:
        return self.usage.record(bot_id, cost_cny)

    def approve(self, request_id: str, decided_by: str) -> dict[str, Any]:
        return self.approvals.decide(request_id, "approved", decided_by)

    def deny(self, request_id: str, decided_by: str) -> dict[str, Any]:
        return self.approvals.decide(request_id, "denied", decided_by)

    def request(self, request_id: str) -> dict[str, Any] | None:
        return self.approvals.get(request_id)

    def requests(
        self,
        *,
        bot_id: str | None = None,
        decision: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        return self.approvals.list(bot_id=bot_id, decision=decision, limit=limit)

    def usage_snapshot(self, bot_id: str) -> dict[str, Any]:
        return self.usage.snapshot(bot_id)


def build_budget_gate(settings: Any, policy: CostControl) -> BudgetGate:
    """按 Settings.data_dir 建默认台账；测试可传入临时目录。"""
    data_dir = Path(getattr(settings, "data_dir", Path("data")))
    data_dir.mkdir(parents=True, exist_ok=True)
    return BudgetGate(
        policy,
        ApprovalLedger(data_dir / "cost_approvals.json"),
        UsageLedger(data_dir / "cost_usage.json"),
    )
