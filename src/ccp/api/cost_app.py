"""成本管控策略侧车（默认 127.0.0.1:18789）。

Agent 运行时在每次模型调用、每次派活、每次工具步进前调用这里；控制面
8788 不依赖本服务，侧车单独起停，避免把策略检查混进值班主链路。

启动：
    python -m ccp.api.cost_app
    # 或
    uvicorn ccp.api.cost_app:app --host 127.0.0.1 --port 18789
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..cost_control import CostControl, CostControlConfig, CostControlError
from ..cost_control_runtime import (
    ApprovalLedger,
    BudgetGate,
    UsageLedger,
    estimate_call_cost_cny,
)


class ContextCheckIn(BaseModel):
    bot_id: str = ""
    turn_id: str = ""
    tokens: int = Field(ge=0)
    compressed_tokens: int | None = Field(default=None, ge=0)


class StepCheckIn(BaseModel):
    turn_id: str = ""
    step: int = Field(ge=1)


class DelegationCheckIn(BaseModel):
    parent_bot_id: str = ""
    child_bot_id: str = ""
    depth: int = Field(ge=0)


class ModelResolveIn(BaseModel):
    bot_id: str = ""
    requested_model: str = ""


class BudgetCheckIn(BaseModel):
    bot_id: str = ""
    projected_global_cny: float = Field(default=0.0, ge=0)
    projected_bot_cny: float = Field(default=0.0, ge=0)
    projected_month_cny: float = Field(default=0.0, ge=0)


class SensitiveActionIn(BaseModel):
    action: str = ""


class BudgetAuthorizeIn(BaseModel):
    bot_id: str = ""
    turn_id: str = ""
    estimated_cost_cny: float = Field(default=0.0, ge=0)
    model: str = ""
    approval_id: str | None = None


class BudgetDecisionIn(BaseModel):
    decision: str
    decided_by: str


class BudgetSpendIn(BaseModel):
    bot_id: str
    cost_cny: float = Field(ge=0)


def _ok(decision) -> dict[str, Any]:
    return {"ok": True, "decision": decision.to_dict()}


def create_app(
    policy: CostControl | None = None,
    gate: BudgetGate | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Chatbot Cost Control Policy",
        version=__version__,
        description="2026-11-24 成本管控令的可验证拦截接口；只监听回环地址。",
    )
    app.state.policy = policy or CostControl(CostControlConfig.from_env())
    if gate is None:
        ledger_dir = Path(
            os.environ.get("CCP_COST_LEDGER_DIR")
            or (Path(__file__).resolve().parents[3] / "data")
        )
        gate = BudgetGate(
            app.state.policy,
            ApprovalLedger(ledger_dir / "cost_approvals.json"),
            UsageLedger(ledger_dir / "cost_usage.json"),
        )
    app.state.gate = gate

    @app.middleware("http")
    async def loopback_only(request: Request, call_next):
        host = (request.client.host if request.client else "") or ""
        if host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            return JSONResponse(
                status_code=403,
                content={
                    "ok": False,
                    "error": {
                        "code": "LOOPBACK_ONLY",
                        "message": "成本管控侧车只允许回环地址访问",
                        "hint": "通过 127.0.0.1 调用，不要暴露到局域网/公网",
                        "details": {"client": host},
                    },
                },
            )
        return await call_next(request)

    @app.exception_handler(CostControlError)
    async def cost_error_handler(_request: Request, exc: CostControlError) -> JSONResponse:
        body: dict[str, Any] = {
            "ok": False,
            "error": exc.to_dict(),
            "decision": {
                "allowed": False,
                "code": exc.code,
                "reason": exc.message,
                "action": "reject",
                "details": exc.details,
            },
        }
        request_id = getattr(exc, "request_id", None)
        if request_id:
            body["request_id"] = request_id
        return JSONResponse(status_code=exc.http_status, content=body)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "service": "cost-control-policy",
            "version": __version__,
            "enabled": app.state.policy.config.enabled,
        }

    @app.get("/v1/policy")
    async def policy_snapshot() -> dict[str, Any]:
        return {"ok": True, "config": app.state.policy.config.to_dict(), "policy": app.state.policy.snapshot()}

    @app.post("/v1/context/check")
    async def context_check(body: ContextCheckIn) -> dict[str, Any]:
        decision = app.state.policy.check_context(
            body.tokens,
            bot_id=body.bot_id,
            turn_id=body.turn_id,
            compressed_tokens=body.compressed_tokens,
        )
        return _ok(decision)

    @app.post("/v1/steps/check")
    async def step_check(body: StepCheckIn) -> dict[str, Any]:
        decision = app.state.policy.check_step(body.step, turn_id=body.turn_id)
        return _ok(decision)

    @app.post("/v1/delegation/check")
    async def delegation_check(body: DelegationCheckIn) -> dict[str, Any]:
        decision = app.state.policy.check_delegation(
            body.depth,
            parent_bot_id=body.parent_bot_id,
            child_bot_id=body.child_bot_id,
        )
        return _ok(decision)

    @app.post("/v1/model/resolve")
    async def model_resolve(body: ModelResolveIn) -> dict[str, Any]:
        decision = app.state.policy.resolve_model(body.bot_id, body.requested_model)
        return _ok(decision)

    @app.post("/v1/budget/check")
    async def budget_check(body: BudgetCheckIn) -> dict[str, Any]:
        decision = app.state.policy.check_budget(
            bot_id=body.bot_id,
            projected_global_cny=body.projected_global_cny,
            projected_bot_cny=body.projected_bot_cny,
            projected_month_cny=body.projected_month_cny,
        )
        return _ok(decision)

    @app.post("/v1/budget/authorize")
    async def budget_authorize(body: BudgetAuthorizeIn) -> dict[str, Any]:
        decision = app.state.gate.authorize_model_call(
            bot_id=body.bot_id,
            turn_id=body.turn_id,
            estimated_cost_cny=body.estimated_cost_cny,
            model=body.model,
            approval_id=body.approval_id,
        )
        return _ok(decision)

    @app.get("/v1/budget/requests")
    async def budget_requests(
        bot_id: str | None = None,
        decision: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        items = app.state.gate.requests(bot_id=bot_id, decision=decision, limit=limit)
        return {"ok": True, "items": items, "total": len(items)}

    @app.get("/v1/budget/requests/{request_id}")
    async def budget_request(request_id: str) -> dict[str, Any]:
        record = app.state.gate.request(request_id)
        if record is None:
            raise HTTPException(status_code=404, detail={"code": "APPROVAL_NOT_FOUND", "request_id": request_id})
        return {"ok": True, "request": record}

    @app.post("/v1/budget/requests/{request_id}/decision")
    async def budget_decide(request_id: str, body: BudgetDecisionIn) -> dict[str, Any]:
        try:
            if body.decision.strip().lower() == "approved":
                record = app.state.gate.approve(request_id, body.decided_by)
            elif body.decision.strip().lower() == "denied":
                record = app.state.gate.deny(request_id, body.decided_by)
            else:
                raise ValueError("decision must be approved or denied")
        except KeyError:
            raise HTTPException(
                status_code=404,
                detail={"code": "APPROVAL_NOT_FOUND", "request_id": request_id},
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={"code": "APPROVAL_DECISION_CONFLICT", "message": str(exc)})
        return {"ok": True, "request": record}

    @app.get("/v1/budget/usage")
    async def budget_usage(bot_id: str = "") -> dict[str, Any]:
        return {"ok": True, "usage": app.state.gate.usage_snapshot(bot_id)}

    @app.post("/v1/budget/spend")
    async def budget_spend(body: BudgetSpendIn) -> dict[str, Any]:
        """staging/test helper: 手工记一笔估算花费，用于复现闸门；不涉及真实扣款。"""
        snapshot = app.state.gate.record_spend(body.bot_id, body.cost_cny)
        return {"ok": True, "usage": snapshot}

    @app.post("/v1/sensitive-action/check")
    async def sensitive_action_check(body: SensitiveActionIn) -> dict[str, Any]:
        decision = app.state.policy.check_sensitive_action(body.action)
        return _ok(decision)

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover - manual entrypoint
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ.get("CCP_COST_PORT", "18789") or 18789),
        log_level="info",
    )
