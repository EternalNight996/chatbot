from __future__ import annotations

from fastapi.testclient import TestClient

from ccp.api.cost_app import create_app
from ccp.cost_control import CostControl, CostControlConfig, XIAOMENG_BOT_ID
from ccp.cost_control_runtime import ApprovalLedger, BudgetGate, UsageLedger


def client(**overrides) -> TestClient:
    policy = CostControl(CostControlConfig(**overrides))
    return TestClient(create_app(policy))


def client_with_gate(tmp_path, **overrides) -> tuple[TestClient, BudgetGate]:
    policy = CostControl(CostControlConfig(**overrides))
    gate = BudgetGate(
        policy,
        ApprovalLedger(tmp_path / "approvals.json"),
        UsageLedger(tmp_path / "usage.json"),
    )
    return TestClient(create_app(policy, gate)), gate


def test_health_and_policy_snapshot():
    http = client()
    health = http.get("/health")
    assert health.status_code == 200
    assert health.json()["service"] == "cost-control-policy"
    assert health.json()["enabled"] is True

    snapshot = http.get("/v1/policy").json()
    assert snapshot["policy"]["constraints"]["context"]["max_tokens"] == 400_000
    assert snapshot["config"]["max_steps_per_turn"] == 120
    assert snapshot["config"]["pro_whitelist"] == ["abae6a7a-8a53-4f06-890b-f3ab913fb87d"]


def test_context_endpoint_allows_and_rejects_with_readable_error():
    http = client()
    allowed = http.post("/v1/context/check", json={"bot_id": "b", "tokens": 399_999})
    assert allowed.status_code == 200
    assert allowed.json()["decision"]["allowed"] is True

    rejected = http.post("/v1/context/check", json={"bot_id": "b", "tokens": 400_001})
    assert rejected.status_code == 413
    body = rejected.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "CONTEXT_COMPRESSION_REQUIRED"
    assert "压缩" in body["error"]["message"]

    compressed = http.post(
        "/v1/context/check",
        json={"bot_id": "b", "tokens": 500_000, "compressed_tokens": 350_000},
    )
    assert compressed.status_code == 200
    assert compressed.json()["decision"]["action"] == "compressed"


def test_context_endpoint_reports_compression_failure():
    http = client()
    response = http.post(
        "/v1/context/check",
        json={"bot_id": "b", "tokens": 500_000, "compressed_tokens": 450_000},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "CONTEXT_COMPRESSION_FAILED"


def test_step_endpoint_boundary():
    http = client()
    assert http.post("/v1/steps/check", json={"step": 120}).status_code == 200
    rejected = http.post("/v1/steps/check", json={"step": 121, "turn_id": "t1"})
    assert rejected.status_code == 429
    assert rejected.json()["error"]["code"] == "STEP_LIMIT_EXCEEDED"
    assert "第 121 步" in rejected.json()["error"]["message"]


def test_delegation_endpoint_boundary():
    http = client()
    assert http.post("/v1/delegation/check", json={"depth": 1}).status_code == 200
    rejected = http.post(
        "/v1/delegation/check",
        json={"depth": 2, "parent_bot_id": "a", "child_bot_id": "b"},
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "DELEGATION_DEPTH_EXCEEDED"
    assert rejected.json()["error"]["details"]["auto_reassign"] is False


def test_model_endpoint_downgrades_non_whitelist_bot():
    http = client()
    denied = http.post(
        "/v1/model/resolve", json={"bot_id": "other", "requested_model": "deepseek-v4-pro"}
    )
    assert denied.status_code == 200
    decision = denied.json()["decision"]
    assert decision["action"] == "downgrade"
    assert decision["details"]["effective_model"] == "deepseek-flash"

    allowed = http.post(
        "/v1/model/resolve",
        json={
            "bot_id": "abae6a7a-8a53-4f06-890b-f3ab913fb87d",
            "requested_model": "deepseek-v4-pro",
        },
    )
    assert allowed.json()["decision"]["details"]["downgraded"] is False


def test_budget_endpoint_maps_approval_tiers():
    http = client()
    low = http.post(
        "/v1/budget/check", json={"bot_id": "b", "projected_global_cny": 50, "projected_bot_cny": 20}
    ).json()["decision"]
    assert low["allowed"] is True

    mid = http.post(
        "/v1/budget/check", json={"bot_id": "b", "projected_global_cny": 150, "projected_bot_cny": 20}
    ).json()["decision"]
    assert mid["allowed"] is False and mid["approver"] == "xiaomeng"

    high = http.post(
        "/v1/budget/check", json={"bot_id": "b", "projected_global_cny": 250, "projected_bot_cny": 20}
    ).json()["decision"]
    assert high["allowed"] is False and high["approver"] == "owner"

    monthly = http.post(
        "/v1/budget/check",
        json={
            "bot_id": "b",
            "projected_global_cny": 10,
            "projected_bot_cny": 10,
            "projected_month_cny": 2750,
        },
    ).json()["decision"]
    assert monthly["allowed"] is False and monthly["approver"] == "owner"


def test_sensitive_action_endpoint_never_auto_actions():
    http = client()
    body = http.post("/v1/sensitive-action/check", json={"action": "new_key"}).json()
    assert body["decision"]["allowed"] is False
    assert body["decision"]["approver"] == "owner"
    assert body["decision"]["auto_action"] is False


def test_budget_authorize_creates_pending_request_and_blocks_call(tmp_path):
    http, gate = client_with_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    response = http.post(
        "/v1/budget/authorize",
        json={"bot_id": "bot-a", "turn_id": "t1", "estimated_cost_cny": 1.0},
    )
    assert response.status_code == 402
    body = response.json()
    assert body["error"]["code"] == "BUDGET_APPROVAL_REQUIRED"
    request_id = body["request_id"]
    assert request_id.startswith("apr-")
    record = http.get(f"/v1/budget/requests/{request_id}").json()["request"]
    assert record["decision"] == "pending"
    assert record["bot_id"] == "bot-a"
    assert record["approver"] == "xiaomeng"
    assert record["decided_at"] is None

    listing = http.get("/v1/budget/requests", params={"bot_id": "bot-a"}).json()
    assert listing["total"] == 1


def test_budget_authorize_after_approval_passes_once(tmp_path):
    http, gate = client_with_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    response = http.post(
        "/v1/budget/authorize",
        json={"bot_id": "bot-a", "estimated_cost_cny": 1.0},
    )
    request_id = response.json()["request_id"]
    decided = http.post(
        f"/v1/budget/requests/{request_id}/decision",
        json={"decision": "approved", "decided_by": "小梦"},
    )
    assert decided.status_code == 200
    assert decided.json()["request"]["decision"] == "approved"

    allowed = http.post(
        "/v1/budget/authorize",
        json={"bot_id": "bot-a", "estimated_cost_cny": 1.0},
    )
    assert allowed.status_code == 200
    assert allowed.json()["decision"]["code"] == "BUDGET_APPROVED"

    blocked_again = http.post(
        "/v1/budget/authorize",
        json={"bot_id": "bot-a", "estimated_cost_cny": 1.0},
    )
    assert blocked_again.status_code == 402


def test_budget_denied_stays_blocked(tmp_path):
    http, gate = client_with_gate(tmp_path)
    gate.usage.record("bot-a", 100.0)
    response = http.post(
        "/v1/budget/authorize",
        json={"bot_id": "bot-a", "estimated_cost_cny": 1.0},
    )
    request_id = response.json()["request_id"]
    denied = http.post(
        f"/v1/budget/requests/{request_id}/decision",
        json={"decision": "denied", "decided_by": "小梦"},
    )
    assert denied.status_code == 200
    assert denied.json()["request"]["decision"] == "denied"
    blocked = http.post(
        "/v1/budget/authorize",
        json={"bot_id": "bot-a", "estimated_cost_cny": 1.0},
    )
    assert blocked.status_code == 402


def test_xiaomeng_self_approval_is_escalated_over_http(tmp_path):
    http, gate = client_with_gate(tmp_path)
    gate.usage.record(XIAOMENG_BOT_ID, 30.01)
    response = http.post(
        "/v1/budget/authorize",
        json={"bot_id": XIAOMENG_BOT_ID, "estimated_cost_cny": 0.01},
    )
    assert response.status_code == 402
    request_id = response.json()["request_id"]
    record = http.get(f"/v1/budget/requests/{request_id}").json()["request"]
    assert record["approver"] == "owner"
    assert record["level"] == "bot_daily_over_threshold"
    self_decision = http.post(
        f"/v1/budget/requests/{request_id}/decision",
        json={"decision": "approved", "decided_by": XIAOMENG_BOT_ID},
    )
    assert self_decision.status_code == 409
    assert self_decision.json()["detail"]["message"] == "self_approval_forbidden"


def test_budget_spend_and_usage_endpoints(tmp_path):
    http, _gate = client_with_gate(tmp_path)
    spend = http.post("/v1/budget/spend", json={"bot_id": "bot-a", "cost_cny": 12.5})
    assert spend.status_code == 200
    assert spend.json()["usage"]["bot_today_cny"] == 12.5
    usage = http.get("/v1/budget/usage", params={"bot_id": "bot-a"}).json()["usage"]
    assert usage["global_today_cny"] == 12.5
    assert usage["bot_today_cny"] == 12.5
