#!/usr/bin/env python
"""QA 独立复核：c55522e 五类约束（不导入实现者 tests/*）。

被测：D:\\Chatbot\\.qa-tmp\\cost-c55522e @ c55522e
输出：JSON + 每条 PASS/FAIL。
"""
from __future__ import annotations

import asyncio
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(r"D:\Chatbot\.qa-tmp\cost-c55522e")
sys.path.insert(0, str(ROOT / "src"))

from ccp.cost_control import (  # noqa: E402
    CostControl,
    CostControlConfig,
    CostControlError,
    compress_messages,
    estimate_messages_tokens,
    event_for_decision,
)
from ccp.services.autoreply import AutoReply  # noqa: E402

RESULTS: list[dict] = []


def rec(cid: str, title: str, ok: bool, detail: str) -> None:
    RESULTS.append({"id": cid, "title": title, "status": "PASS" if ok else "FAIL", "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {cid} {title}\n        {detail}")


def expect_code(code: str, http: int, fn) -> str:
    try:
        fn()
    except CostControlError as exc:
        assert exc.code == code, f"expected {code}, got {exc.code}"
        assert exc.http_status == http, f"expected http {http}, got {exc.http_status}"
        return f"{exc.code}/{exc.http_status} msg={exc.message}"
    raise AssertionError(f"expected {code}, nothing raised")


class Ingest:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def emit(self, rows):
        self.rows.extend(rows)


def runtime() -> AutoReply:
    obj = object.__new__(AutoReply)
    obj._cost = CostControl(CostControlConfig())
    obj._pending_cost_events = []
    obj._ingest = Ingest()
    return obj


def main() -> int:
    policy = CostControl(CostControlConfig())

    # 1 context
    d = policy.check_context(400_000)
    rec("C1-a", "400000 放行", d.allowed and d.code == "CONTEXT_WITHIN_LIMIT", d.code)
    msg = expect_code("CONTEXT_COMPRESSION_REQUIRED", 413, lambda: policy.check_context(400_001))
    rec("C1-b", "400001 要求压缩", True, msg)
    msgs = [{"role": "system", "content": "sys"}] + [
        {"role": "user", "content": "字" * 1000} for _ in range(500)
    ] + [{"role": "user", "content": "last"}]
    before = estimate_messages_tokens(msgs)
    res = compress_messages(msgs, 400_000)
    rec("C1-c", "超限可压缩", res.ok and res.after_tokens <= 400_000 and res.dropped_messages > 0,
        f"before={before} after={res.after_tokens} dropped={res.dropped_messages}")
    hard = [{"role": "system", "content": "字" * 400_001}, {"role": "user", "content": "hi"}]
    hard_res = compress_messages(hard, 400_000)
    rec("C1-d", "不可压缩返回失败", hard_res.ok is False, f"reason={hard_res.reason} after={hard_res.after_tokens}")
    msg = expect_code("CONTEXT_COMPRESSION_FAILED", 413,
                      lambda: policy.check_context(400_010, compressed_tokens=400_010))
    rec("C1-e", "压缩失败终止", True, msg)

    # 2 steps
    rec("C2-a", "120 放行", policy.check_step(120).allowed, "STEP_ALLOWED")
    try:
        policy.check_step(121)
        raise AssertionError("121 not rejected")
    except CostControlError as exc:
        ok = exc.code == "STEP_LIMIT_EXCEEDED" and exc.http_status == 429 and "121" in exc.message
        rec("C2-b", "121 拒绝且原因可读", ok, f"{exc.code}/{exc.http_status} msg={exc.message}")

    # 3 delegation
    rec("C3-a", "depth=1 放行", policy.check_delegation(1).allowed, "DELEGATION_ALLOWED")
    try:
        policy.check_delegation(2)
        raise AssertionError("depth2 not rejected")
    except CostControlError as exc:
        ok = (exc.code == "DELEGATION_DEPTH_EXCEEDED" and exc.http_status == 409
              and exc.details.get("auto_reassign") is False)
        rec("C3-b", "depth=2 拒绝且不改派", ok, f"{exc.code}/{exc.http_status} msg={exc.message}")

    # 4 model
    wl = policy.config.pro_whitelist[0]
    allow = policy.resolve_model(wl, "deepseek-v4-pro")
    down = policy.resolve_model("bot-x", "deepseek-v4-pro")
    ev = event_for_decision("cost.model.downgraded", down, bot_id="bot-x")
    rec("C4-a", "白名单放行", allow.details["downgraded"] is False, allow.code)
    rec("C4-b", "非白名单降级 flash", down.details["downgraded"] is True
        and down.details["effective_model"] == "deepseek-flash", f"{down.code} effective={down.details['effective_model']}")
    rec("C4-c", "降级事件可落", ev["kind"] == "cost.model.downgraded" and ev["code"] == "MODEL_DOWNGRADED", ev["kind"])

    # 5 budget
    b99 = policy.check_budget(projected_global_cny=99, projected_bot_cny=29)
    b150 = policy.check_budget(projected_global_cny=150, projected_bot_cny=10)
    b250 = policy.check_budget(projected_global_cny=250, projected_bot_cny=10)
    bmon = policy.check_budget(projected_global_cny=10, projected_bot_cny=5, projected_month_cny=2700)
    bbot = policy.check_budget(projected_global_cny=50, projected_bot_cny=30.01)
    rec("C5-a", "99 自主", b99.allowed and b99.code == "BUDGET_ALLOWED", b99.code)
    rec("C5-b", "150 小梦", (not b150.allowed) and b150.approver == "xiaomeng", b150.reason)
    rec("C5-c", "250 老板", (not b250.allowed) and b250.approver == "owner", b250.reason)
    rec("C5-d", "月 90% 老板", (not bmon.allowed) and bmon.approver == "owner", bmon.reason)
    rec("C5-e", "单 bot 30.01 小梦", (not bbot.allowed) and bbot.approver == "xiaomeng", bbot.reason)

    # 6 sensitive
    key = policy.check_sensitive_action("new_key")
    recharge = policy.check_sensitive_action("recharge")
    ok = (key.code == "OWNER_SIGNOFF_REQUIRED" and recharge.code == "OWNER_SIGNOFF_REQUIRED"
          and key.auto_action is False and recharge.auto_action is False)
    rec("C6", "新增密钥/充值只签字不自动执行", ok, f"key={key.code} recharge={recharge.code} auto_action={key.auto_action}")

    # runtime hooks
    rt = runtime()
    eff = rt._model_for_bot({"id": "bot-x", "platform": "qq"}, "DeepSeek-V4-Pro")
    kinds = [e["kind"] for e in rt._pending_cost_events]
    rec("R1", "AutoReply 真接 v4-pro 降级", eff == "deepseek-flash" and "cost.model.downgraded" in kinds,
        f"effective={eff} events={kinds}")

    rt2 = runtime()
    out = asyncio.run(rt2._prepare_context_messages(msgs, {"id": "bot-x"}))
    after = estimate_messages_tokens(out)
    kinds2 = [e["kind"] for e in rt2._pending_cost_events]
    rec("R2", "AutoReply 真接 >400k 压缩", after <= 400_000 and out is not msgs
        and kinds2 == ["cost.context.compressed"], f"after={after} events={kinds2}")

    rt3 = runtime()
    try:
        asyncio.run(rt3._prepare_context_messages(hard, {"id": "bot-x"}))
        ok3 = False
        detail3 = "did not raise"
    except CostControlError as exc:
        ok3 = exc.code == "CONTEXT_COMPRESSION_FAILED"
        detail3 = f"raised={exc.code} events={[e['kind'] for e in rt3._pending_cost_events]}"
    rec("R3", "AutoReply 压缩失败终止", ok3, detail3)

    # boundary: no runtime budget/steps/delegation handlers
    import importlib.util
    no_runtime = importlib.util.find_spec("ccp.cost_control_runtime") is None
    src_text = (ROOT / "src/ccp/services/autoreply.py").read_text(encoding="utf-8")
    no_budget = "authorize_model_call" not in src_text and "check_budget" not in src_text
    no_steps = "check_step" not in src_text and "RoundGuard" not in src_text
    no_depth = "check_delegation" not in src_text
    rec("B1", "预算/步数/互派未接 AutoReply", no_runtime and no_budget and no_steps and no_depth,
        f"runtime_module_absent={no_runtime} budget={no_budget} steps={no_steps} delegation={no_depth}")

    passed = sum(1 for r in RESULTS if r["status"] == "PASS")
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("probe_c55522e.json")
    out_path.write_text(json.dumps({"total": len(RESULTS), "passed": passed, "results": RESULTS},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n== {passed}/{len(RESULTS)} PASS ==")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise
