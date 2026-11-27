#!/usr/bin/env python
"""成本管控五类约束冒烟：默认在进程内跑，也可打 18789 侧车。

    python scripts/cost_control_smoke.py
    python scripts/cost_control_smoke.py --base-url http://127.0.0.1:18789

退出码 0 = 全部通过；1 = 有断言失败。输出为逐项 JSON，便于落证据。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ccp.cost_control import (  # noqa: E402
    CostControl,
    CostControlConfig,
    CostControlError,
    compress_messages,
)


def _check(condition: bool, name: str, detail: dict) -> None:
    if not condition:
        raise AssertionError(f"{name}: {json.dumps(detail, ensure_ascii=False)}")


def run_local() -> list[dict]:
    results: list[dict] = []
    config = CostControlConfig.from_env({})
    policy = CostControl(config)

    snap = policy.snapshot()
    _check(
        snap["constraints"]["context"]["max_tokens"] == 400_000
        and snap["constraints"]["steps"]["max_per_turn"] == 120
        and snap["constraints"]["delegation"]["max_depth"] == 1
        and snap["constraints"]["model"]["whitelist"] == [config.pro_whitelist[0]],
        "policy_snapshot",
        snap,
    )
    results.append({"case": "policy_snapshot", "ok": True})

    _check(policy.check_context(400_000).allowed, "context_at_limit", {})
    try:
        policy.check_context(400_001)
        raise AssertionError("context_over_limit should reject")
    except CostControlError as exc:
        _check(exc.code == "CONTEXT_COMPRESSION_REQUIRED", "context_over_limit", exc.to_dict())
    results.append({"case": "context_boundary", "ok": True, "max_tokens": 400_000})

    messages = [{"role": "system", "content": "系统" * 10}]
    messages += [{"role": "user", "content": "旧消息" * 50} for _ in range(5)]
    messages += [{"role": "user", "content": "最后一条"}]
    compressed = compress_messages(messages, 200)
    _check(
        compressed.ok and compressed.after_tokens <= 200 and compressed.messages[-1] == messages[-1],
        "context_compression",
        {"before": compressed.before_tokens, "after": compressed.after_tokens, "dropped": compressed.dropped_messages},
    )
    results.append(
        {
            "case": "context_compression",
            "ok": True,
            "before_tokens": compressed.before_tokens,
            "after_tokens": compressed.after_tokens,
            "dropped_messages": compressed.dropped_messages,
        }
    )

    for step in range(1, 121):
        _check(policy.check_step(step, turn_id="smoke").allowed, "step_120", {"step": step})
    try:
        policy.check_step(121, turn_id="smoke")
        raise AssertionError("step 121 should reject")
    except CostControlError as exc:
        _check(exc.code == "STEP_LIMIT_EXCEEDED", "step_121", exc.to_dict())
    results.append({"case": "step_120_121", "ok": True, "max_steps": 120})

    _check(policy.check_delegation(1, parent_bot_id="a", child_bot_id="b").allowed, "depth_1", {})
    try:
        policy.check_delegation(2, parent_bot_id="a", child_bot_id="b")
        raise AssertionError("depth 2 should reject")
    except CostControlError as exc:
        _check(exc.code == "DELEGATION_DEPTH_EXCEEDED", "depth_2", exc.to_dict())
        _check(exc.details["auto_reassign"] is False, "depth_no_reassign", exc.to_dict())
    results.append({"case": "delegation_depth_1", "ok": True})

    allowed = policy.resolve_model(config.pro_whitelist[0], "deepseek-v4-pro")
    denied = policy.resolve_model("other-bot", "deepseek-v4-pro")
    _check(allowed.details["downgraded"] is False, "model_whitelist", allowed.to_dict())
    _check(
        denied.details["downgraded"] is True and denied.details["effective_model"] == "deepseek-flash",
        "model_downgrade",
        denied.to_dict(),
    )
    results.append(
        {
            "case": "v4pro_whitelist",
            "ok": True,
            "whitelist_allowed": allowed.details["effective_model"],
            "other_downgraded_to": denied.details["effective_model"],
        }
    )

    low = policy.check_budget(bot_id="bot-a", projected_global_cny=99.99, projected_bot_cny=29.99)
    mid = policy.check_budget(bot_id="bot-a", projected_global_cny=100, projected_bot_cny=10)
    high = policy.check_budget(bot_id="bot-a", projected_global_cny=200.01, projected_bot_cny=10)
    monthly = policy.check_budget(
        bot_id="bot-a", projected_global_cny=10, projected_bot_cny=10, projected_month_cny=2700
    )
    _check(low.allowed is True, "budget_low", low.to_dict())
    _check(mid.approver == "xiaomeng", "budget_100", mid.to_dict())
    _check(high.approver == "owner", "budget_200", high.to_dict())
    _check(monthly.approver == "owner", "budget_monthly", monthly.to_dict())
    results.append(
        {
            "case": "budget_gate",
            "ok": True,
            "under_100": "autonomous",
            "100_200": mid.approver,
            "over_200": high.approver,
            "monthly_90pct": monthly.approver,
        }
    )

    key = policy.check_sensitive_action("new_key")
    recharge = policy.check_sensitive_action("recharge")
    _check(
        key.approver == "owner" and recharge.approver == "owner"
        and key.auto_action is False and recharge.auto_action is False,
        "sensitive_actions",
        {"new_key": key.to_dict(), "recharge": recharge.to_dict()},
    )
    results.append({"case": "sensitive_actions", "ok": True, "auto_action": False})
    return results


def run_http(base_url: str) -> list[dict]:
    import httpx

    base = base_url.rstrip("/")
    results: list[dict] = []
    with httpx.Client(base_url=base, timeout=10.0) as http:
        health = http.get("/health")
        _check(health.status_code == 200 and health.json()["ok"] is True, "health", health.text)
        results.append({"case": "health", "ok": True, "body": health.json()})

        policy = http.get("/v1/policy").json()
        _check(policy["ok"] is True, "policy", policy)
        results.append({"case": "policy", "ok": True})

        _check(http.post("/v1/context/check", json={"tokens": 400_000}).status_code == 200, "ctx_ok", {})
        rejected = http.post("/v1/context/check", json={"tokens": 400_001})
        _check(
            rejected.status_code == 413
            and rejected.json()["error"]["code"] == "CONTEXT_COMPRESSION_REQUIRED",
            "ctx_reject",
            rejected.text,
        )
        results.append({"case": "context_boundary", "ok": True, "status": rejected.status_code})

        _check(http.post("/v1/steps/check", json={"step": 120}).status_code == 200, "step_120", {})
        step121 = http.post("/v1/steps/check", json={"step": 121})
        _check(
            step121.status_code == 429 and step121.json()["error"]["code"] == "STEP_LIMIT_EXCEEDED",
            "step_121",
            step121.text,
        )
        results.append({"case": "step_120_121", "ok": True, "status": step121.status_code})

        _check(http.post("/v1/delegation/check", json={"depth": 1}).status_code == 200, "depth_1", {})
        depth2 = http.post("/v1/delegation/check", json={"depth": 2})
        _check(
            depth2.status_code == 409
            and depth2.json()["error"]["code"] == "DELEGATION_DEPTH_EXCEEDED",
            "depth_2",
            depth2.text,
        )
        results.append({"case": "delegation_depth_1", "ok": True, "status": depth2.status_code})

        whitelisted = http.post(
            "/v1/model/resolve",
            json={
                "bot_id": "abae6a7a-8a53-4f06-890b-f3ab913fb87d",
                "requested_model": "deepseek-v4-pro",
            },
        ).json()["decision"]
        other = http.post(
            "/v1/model/resolve",
            json={"bot_id": "other-bot", "requested_model": "deepseek-v4-pro"},
        ).json()["decision"]
        _check(whitelisted["details"]["downgraded"] is False, "model_ok", whitelisted)
        _check(
            other["details"]["downgraded"] is True
            and other["details"]["effective_model"] == "deepseek-flash",
            "model_down",
            other,
        )
        results.append(
            {
                "case": "v4pro_whitelist",
                "ok": True,
                "other_effective_model": other["details"]["effective_model"],
            }
        )

        low = http.post(
            "/v1/budget/check",
            json={"projected_global_cny": 99.99, "projected_bot_cny": 29.99},
        ).json()["decision"]
        mid = http.post(
            "/v1/budget/check", json={"projected_global_cny": 100, "projected_bot_cny": 10}
        ).json()["decision"]
        high = http.post(
            "/v1/budget/check", json={"projected_global_cny": 200.01, "projected_bot_cny": 10}
        ).json()["decision"]
        monthly = http.post(
            "/v1/budget/check",
            json={"projected_global_cny": 10, "projected_bot_cny": 10, "projected_month_cny": 2700},
        ).json()["decision"]
        _check(low["allowed"] is True, "budget_low", low)
        _check(mid["approver"] == "xiaomeng", "budget_mid", mid)
        _check(high["approver"] == "owner", "budget_high", high)
        _check(monthly["approver"] == "owner", "budget_monthly", monthly)
        results.append(
            {
                "case": "budget_gate",
                "ok": True,
                "under_100": "autonomous",
                "100_200": mid["approver"],
                "over_200": high["approver"],
                "monthly_90pct": monthly["approver"],
            }
        )

        key = http.post("/v1/sensitive-action/check", json={"action": "new_key"}).json()["decision"]
        recharge = http.post("/v1/sensitive-action/check", json={"action": "recharge"}).json()["decision"]
        _check(
            key["approver"] == "owner" and recharge["approver"] == "owner"
            and key["auto_action"] is False and recharge["auto_action"] is False,
            "sensitive",
            {"key": key, "recharge": recharge},
        )
        results.append({"case": "sensitive_actions", "ok": True, "auto_action": False})

        # 审批台账：超限 → pending；批准 → 放行一次；拒绝 → 继续拦截。
        http.post("/v1/budget/spend", json={"bot_id": "smoke-a", "cost_cny": 100})
        blocked = http.post(
            "/v1/budget/authorize",
            json={"bot_id": "smoke-a", "estimated_cost_cny": 1.0, "turn_id": "smoke-t1"},
        )
        _check(blocked.status_code == 402, "budget_pending", blocked.text)
        request_id = blocked.json()["request_id"]
        pending = http.get(f"/v1/budget/requests/{request_id}").json()["request"]
        _check(
            pending["decision"] == "pending"
            and pending["bot_id"] == "smoke-a"
            and pending["approver"] == "xiaomeng"
            and pending["decided_at"] is None,
            "budget_pending_record",
            pending,
        )
        approved = http.post(
            f"/v1/budget/requests/{request_id}/decision",
            json={"decision": "approved", "decided_by": "小梦"},
        )
        _check(approved.status_code == 200, "budget_approve", approved.text)
        allowed_after = http.post(
            "/v1/budget/authorize", json={"bot_id": "smoke-a", "estimated_cost_cny": 1.0}
        )
        _check(
            allowed_after.status_code == 200
            and allowed_after.json()["decision"]["code"] == "BUDGET_APPROVED",
            "budget_approved_allows_one_call",
            allowed_after.text,
        )
        results.append(
            {
                "case": "budget_approval_ledger",
                "ok": True,
                "request_id": request_id,
                "pending_approver": pending["approver"],
                "approved_call": allowed_after.json()["decision"]["code"],
            }
        )

        # 小梦不能自批：超 ¥30 直接升 owner。
        http.post(
            "/v1/budget/spend",
            json={"bot_id": "500b30a2-2a0f-45da-9f6d-4514c17cd4fa", "cost_cny": 30.01},
        )
        self_blocked = http.post(
            "/v1/budget/authorize",
            json={
                "bot_id": "500b30a2-2a0f-45da-9f6d-4514c17cd4fa",
                "estimated_cost_cny": 0.01,
            },
        )
        _check(self_blocked.status_code == 402, "xiaomeng_blocked", self_blocked.text)
        self_request = http.get(
            f"/v1/budget/requests/{self_blocked.json()['request_id']}"
        ).json()["request"]
        _check(self_request["approver"] == "owner", "xiaomeng_owner", self_request)
        results.append(
            {
                "case": "xiaomeng_no_self_approval",
                "ok": True,
                "approver": self_request["approver"],
                "level": self_request["level"],
            }
        )

        # 拒绝后仍拦截。
        http.post("/v1/budget/spend", json={"bot_id": "smoke-b", "cost_cny": 100})
        denied_req = http.post(
            "/v1/budget/authorize", json={"bot_id": "smoke-b", "estimated_cost_cny": 1.0}
        ).json()["request_id"]
        http.post(
            f"/v1/budget/requests/{denied_req}/decision",
            json={"decision": "denied", "decided_by": "小梦"},
        )
        denied_again = http.post(
            "/v1/budget/authorize", json={"bot_id": "smoke-b", "estimated_cost_cny": 1.0}
        )
        _check(denied_again.status_code == 402, "budget_denied_stays_blocked", denied_again.text)
        results.append({"case": "budget_denied_stays_blocked", "ok": True})
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="", help="侧车地址；为空则进程内跑")
    args = parser.parse_args()
    try:
        results = run_http(args.base_url) if args.base_url else run_local()
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "mode": "http" if args.base_url else "local", "cases": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
