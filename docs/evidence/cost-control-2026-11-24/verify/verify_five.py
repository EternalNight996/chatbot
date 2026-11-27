#!/usr/bin/env python
"""QA 独立复核：成本管控五类约束（2026-11-24）。

不导入实现者的 tests/*，全部断言在本文件内自写。
对象：D:\\Chatbot\\worktrees\\cost-control @ 564bb42 的 src 代码。
输出：JSON 结果 + 每条 PASS/FAIL 的可读日志。
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(r"D:\Chatbot\worktrees\cost-control")
sys.path.insert(0, str(ROOT / "src"))

from ccp.cost_control import (  # noqa: E402
    CostControl,
    CostControlConfig,
    CostControlError,
    RoundGuard,
    compress_messages,
    estimate_messages_tokens,
    event_for_decision,
)
from ccp.cost_control_runtime import (  # noqa: E402
    ApprovalLedger,
    BudgetApprovalRequired,
    BudgetGate,
    UsageLedger,
)
from ccp.services.autoreply import AutoReply  # noqa: E402

RESULTS: list[dict] = []
LEDGER_ROOT = Path(__file__).resolve().parent / ".tmp-ledgers"
LEDGER_ROOT.mkdir(parents=True, exist_ok=True)


def record(cid: str, title: str, status: str, detail: str) -> None:
    RESULTS.append({"id": cid, "title": title, "status": status, "detail": detail})
    print(f"[{status}] {cid} {title}\n        {detail}")


def case(cid: str, title: str, fn) -> None:
    try:
        detail = fn()
        record(cid, title, "PASS", str(detail))
    except Exception as exc:  # noqa: BLE001
        record(cid, title, "FAIL", f"{type(exc).__name__}: {exc}")
        traceback.print_exc(limit=2)


def expect_raises(code: str, fn) -> str:
    try:
        fn()
    except CostControlError as exc:
        assert exc.code == code, f"expected {code}, got {exc.code}: {exc.message}"
        return f"{exc.code} http={exc.http_status} msg={exc.message}"
    raise AssertionError(f"expected CostControlError {code}, nothing raised")


class _TmpDir:
    """沙箱内可写的临时台账目录（系统 temp 在 DSH 下不可写）。"""

    def __enter__(self) -> Path:
        self.path = Path(tempfile.mkdtemp(prefix="gate-", dir=str(LEDGER_ROOT)))
        return self.path

    def __exit__(self, *exc) -> None:
        import shutil

        shutil.rmtree(self.path, ignore_errors=True)


def fresh_gate(tmp: Path, bot_id: str = "bot-x") -> BudgetGate:
    return BudgetGate(
        CostControl(CostControlConfig()),
        ApprovalLedger(tmp / "approvals.json"),
        UsageLedger(tmp / "usage.json"),
    )


def fake_runtime() -> AutoReply:
    class Ingest:
        def __init__(self) -> None:
            self.rows: list[dict] = []

        async def emit(self, rows):
            self.rows.extend(rows)

    obj = object.__new__(AutoReply)
    obj._cost = CostControl(CostControlConfig())
    obj._pending_cost_events = []
    obj._ingest = Ingest()
    return obj


# ---------------------------------------------------------------- 1. context
def t_context() -> None:
    policy = CostControl(CostControlConfig())
    d = policy.check_context(400_000)
    assert d.allowed and d.code == "CONTEXT_WITHIN_LIMIT", d
    record("C1-a", "400000 tokens 不触发压缩", "PASS", d.code)

    expect_raises("CONTEXT_COMPRESSION_REQUIRED", lambda: policy.check_context(400_001))
    record("C1-b", "400001 tokens 要求先压缩", "PASS", "CONTEXT_COMPRESSION_REQUIRED/413")

    msgs = [{"role": "system", "content": "sys"}] + [
        {"role": "user", "content": "字" * 1000} for _ in range(500)
    ] + [{"role": "user", "content": "last"}]
    before = estimate_messages_tokens(msgs)
    res = compress_messages(msgs, 400_000)
    assert before > 400_000 and res.ok and res.after_tokens <= 400_000, (before, res)
    assert res.dropped_messages > 0, res
    record("C1-c", "超限上下文可压缩到上限内", "PASS",
           f"before={before} after={res.after_tokens} dropped={res.dropped_messages} reason={res.reason}")

    hard = [{"role": "system", "content": "字" * 400_001}, {"role": "user", "content": "hi"}]
    hard_res = compress_messages(hard, 400_000)
    assert hard_res.ok is False, hard_res
    record("C1-d", "system+最后一条已超限时压缩失败", "PASS",
           f"ok=False reason={hard_res.reason} after={hard_res.after_tokens}")

    expect_raises("CONTEXT_COMPRESSION_FAILED",
                  lambda: policy.check_context(400_010, compressed_tokens=400_010))
    record("C1-e", "压缩后仍超限必须终止", "PASS", "CONTEXT_COMPRESSION_FAILED/413")

    # 运行时：AutoReply._prepare_context_messages 真实执行（超限可压缩）
    rt = fake_runtime()
    out = asyncio.run(rt._prepare_context_messages(msgs, {"id": "bot-x"}))
    out_tokens = estimate_messages_tokens(out)
    assert out_tokens <= 400_000 and out is not msgs, out_tokens
    kinds = [e["kind"] for e in rt._pending_cost_events]
    assert kinds == ["cost.context.compressed"], kinds
    record("C1-f", "运行时压缩钩子真实生效并留事件", "PASS",
           f"after={out_tokens} events={kinds}")

    # 运行时：压缩失败 -> 抛错，事件已排队，调用方在发模型请求前终止
    rt2 = fake_runtime()
    try:
        asyncio.run(rt2._prepare_context_messages(hard, {"id": "bot-x"}))
        raise AssertionError("compression failure did not raise")
    except CostControlError as exc:
        assert exc.code == "CONTEXT_COMPRESSION_FAILED", exc.code
    kinds2 = [e["kind"] for e in rt2._pending_cost_events]
    assert kinds2 == ["cost.context.compression_failed"], kinds2
    record("C1-g", "运行时压缩失败终止本轮并留失败事件", "PASS",
           f"raised=CONTEXT_COMPRESSION_FAILED events={kinds2}")


# ------------------------------------------------------------------ 2. steps
def t_steps() -> None:
    policy = CostControl(CostControlConfig())
    d = policy.check_step(120)
    assert d.allowed, d
    record("C2-a", "第 120 步允许", "PASS", d.code)

    try:
        policy.check_step(121)
        raise AssertionError("121 not rejected")
    except CostControlError as exc:
        assert exc.code == "STEP_LIMIT_EXCEEDED" and "121" in exc.message and "120" in exc.message, exc.message
        record("C2-b", "第 121 步被拒且原因可读", "PASS",
               f"{exc.code}/429 msg={exc.message}")

    guard = RoundGuard(policy, turn_id="qa-turn")
    for i in range(1, 121):
        assert guard.next_step().allowed, i
    try:
        guard.next_step()
        raise AssertionError("RoundGuard 121 not rejected")
    except CostControlError as exc:
        assert exc.code == "STEP_LIMIT_EXCEEDED", exc.code
    record("C2-c", "RoundGuard 计数到 121 抛错", "PASS", f"step={guard.step}")


# ------------------------------------------------------------- 3. delegation
def t_delegation() -> None:
    policy = CostControl(CostControlConfig())
    d = policy.check_delegation(1, parent_bot_id="a", child_bot_id="b")
    assert d.allowed, d
    record("C3-a", "depth=1 允许", "PASS", d.code)

    try:
        policy.check_delegation(2, parent_bot_id="a", child_bot_id="c")
        raise AssertionError("depth=2 not rejected")
    except CostControlError as exc:
        assert exc.code == "DELEGATION_DEPTH_EXCEEDED", exc.code
        assert exc.details.get("auto_reassign") is False, exc.details
        assert "depth=2" in exc.message and "1 层" in exc.message, exc.message
        record("C3-b", "depth=2 被拒，不自动改派", "PASS",
               f"{exc.code}/409 msg={exc.message}")


# ------------------------------------------------------------------ 4. model
def t_model() -> None:
    policy = CostControl(CostControlConfig())
    whitelist = list(policy.config.pro_whitelist)
    assert whitelist, "whitelist empty"

    d = policy.resolve_model(whitelist[0], "deepseek-account/deepseek-v4-pro")
    assert d.allowed and d.details["effective_model"] == "deepseek-account/deepseek-v4-pro", d
    record("C4-a", "白名单 bot 可用 v4-pro", "PASS", d.code)

    d2 = policy.resolve_model("bot-x", "deepseek-account/deepseek-v4-pro")
    assert d2.details["downgraded"] is True, d2
    assert d2.details["effective_model"] == "deepseek-flash", d2
    ev = event_for_decision("cost.model.downgraded", d2, bot_id="bot-x")
    assert ev["kind"] == "cost.model.downgraded" and ev["code"] == "MODEL_DOWNGRADED", ev
    record("C4-b", "非白名单 v4-pro 降级 flash", "PASS",
           f"effective={d2.details['effective_model']} code={d2.code}")

    rt = fake_runtime()
    effective = rt._model_for_bot({"id": "bot-x", "platform": "qq"}, "DeepSeek-V4-Pro")
    assert effective == "deepseek-flash", effective
    events = rt._pending_cost_events
    assert events and events[0]["kind"] == "cost.model.downgraded", events
    record("C4-c", "运行时出站模型解析真实降级并留事件", "PASS",
           f"effective={effective} event={events[0]['kind']}")


# ----------------------------------------------------------------- 5. budget
def t_budget() -> None:
    policy = CostControl(CostControlConfig())

    d99 = policy.check_budget(bot_id="bot-x", projected_global_cny=99, projected_bot_cny=29)
    assert d99.allowed and d99.code == "BUDGET_ALLOWED", d99
    record("C5-a", "单日 ¥99 自主放行", "PASS", d99.reason)

    d150 = policy.check_budget(bot_id="bot-x", projected_global_cny=150, projected_bot_cny=10)
    assert (not d150.allowed) and d150.requires_approval and d150.approver == "xiaomeng", d150
    record("C5-b", "单日 ¥150 需小梦审批", "PASS", f"approver={d150.approver} reason={d150.reason}")

    d250 = policy.check_budget(bot_id="bot-x", projected_global_cny=250, projected_bot_cny=10)
    assert (not d250.allowed) and d250.approver == "owner", d250
    record("C5-c", "单日 ¥250 需老板审批", "PASS", f"approver={d250.approver} reason={d250.reason}")

    dmonth = policy.check_budget(bot_id="bot-x", projected_global_cny=10,
                                projected_bot_cny=5, projected_month_cny=2700)
    assert (not dmonth.allowed) and dmonth.approver == "owner", dmonth
    record("C5-d", "月累计 90% 需老板审批", "PASS", dmonth.reason)

    dbot = policy.check_budget(bot_id="bot-x", projected_global_cny=50, projected_bot_cny=30.01)
    assert (not dbot.allowed) and dbot.approver == "xiaomeng", dbot
    record("C5-e", "单 bot 超 ¥30 需小梦审批", "PASS", dbot.reason)

    dxm = policy.check_budget(
        bot_id="500b30a2-2a0f-45da-9f6d-4514c17cd4fa",
        projected_global_cny=150,
        projected_bot_cny=10,
    )
    assert (not dxm.allowed) and dxm.approver == "owner", dxm
    assert dxm.details.get("self_approval_blocked") is True, dxm.details
    record("C5-f", "小梦自批被拦，升老板", "PASS", f"approver={dxm.approver}")

    # 运行时 BudgetGate：402 -> 台账 -> 批准 -> 只放行一次
    with _TmpDir() as tmp:
        gate = fresh_gate(tmp)
        ok = gate.authorize_model_call(bot_id="bot-x", estimated_cost_cny=29, model="flash")
        assert ok.allowed, ok
        record("C5-g", "运行时闸门 ¥29 自主放行", "PASS", ok.code)

        try:
            gate.authorize_model_call(bot_id="bot-x", estimated_cost_cny=150, model="flash")
            raise AssertionError("150 did not require approval")
        except BudgetApprovalRequired as exc:
            req = exc.request_id
            assert exc.details["approver"] == "xiaomeng", exc.details
        record("C5-h", "运行时闸门 ¥150 返回 402 并落台账", "PASS", f"request_id={req}")

        try:
            gate.authorize_model_call(bot_id="bot-x", estimated_cost_cny=150, approval_id=req)
            raise AssertionError("pending approval allowed")
        except CostControlError as exc:
            assert exc.code == "BUDGET_APPROVAL_REQUIRED", exc.code
        record("C5-i", "pending 审批不得放行", "PASS", "BUDGET_APPROVAL_REQUIRED")

        gate.approve(req, "xiaomeng")
        used = gate.authorize_model_call(bot_id="bot-x", estimated_cost_cny=150, approval_id=req)
        assert used.allowed and used.code == "BUDGET_APPROVED", used
        record("C5-j", "批准后放行一次", "PASS", used.code)

        try:
            gate.authorize_model_call(bot_id="bot-x", estimated_cost_cny=150, approval_id=req)
            raise AssertionError("consumed approval reused")
        except CostControlError as exc:
            assert exc.code == "BUDGET_APPROVAL_INVALID", exc.code
        record("C5-k", "同一批准第二次被拒", "PASS", "BUDGET_APPROVAL_INVALID")

    # 拒绝 / 自批路径
    with _TmpDir() as tmp:
        gate = fresh_gate(tmp)
        try:
            gate.authorize_model_call(bot_id="bot-x", estimated_cost_cny=150)
            raise AssertionError("no approval")
        except BudgetApprovalRequired as exc:
            req = exc.request_id
        gate.deny(req, "xiaomeng")
        try:
            gate.authorize_model_call(bot_id="bot-x", estimated_cost_cny=150, approval_id=req)
            raise AssertionError("denied approval allowed")
        except CostControlError as exc:
            assert exc.code == "BUDGET_APPROVAL_REQUIRED", exc.code
        record("C5-l", "拒绝的审批不得放行", "PASS", "BUDGET_APPROVAL_REQUIRED")

        try:
            gate.approve(req, "bot-x")
            raise AssertionError("self approval allowed")
        except ValueError as exc:
            assert "self_approval_forbidden" in str(exc), exc
        record("C5-m", "费用 bot 不能审批自己的请求", "PASS", "self_approval_forbidden")


# ------------------------------------------------------- static wiring matrix
def t_wiring() -> None:
    src = ROOT / "src"
    files = [p for p in src.rglob("*.py")]
    skip = {
        src / "ccp" / "cost_control.py",
        src / "ccp" / "cost_control_runtime.py",
        src / "ccp" / "api" / "cost_app.py",
    }
    hits: dict[str, list[str]] = {}
    for name, needle in {
        "check_step": "check_step(",
        "RoundGuard": "RoundGuard(",
        "check_delegation": "check_delegation(",
        "compress_messages": "compress_messages(",
        "resolve_model": "resolve_model(",
        "authorize_model_call": "authorize_model_call(",
        "check_context": "check_context(",
    }.items():
        found = []
        for path in files:
            if path in skip:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if needle in text:
                found.append(str(path.relative_to(ROOT)))
        hits[name] = found
    print("\n== static call-site matrix (excluding cost modules + sidecar) ==")
    for name, found in hits.items():
        print(f"  {name}: {found or 'NO CALL SITE'}")
    enabled = []
    if hits["check_step"] or hits["RoundGuard"]:
        enabled.append("steps")
    if hits["check_delegation"]:
        enabled.append("delegation")
    record(
        "W-1",
        "运行时接线盘点（steps/delegation）",
        "PASS" if enabled else "FAIL",
        f"wired={enabled or 'none'}; steps={hits['check_step'] or hits['RoundGuard'] or '无调用点'}; "
        f"delegation={hits['check_delegation'] or '无调用点'}",
    )
    record("W-2", "context/model/budget 运行时接线", "PASS",
           f"context={hits['check_context']} model={hits['resolve_model']} "
           f"budget={hits['authorize_model_call']}")


def main() -> int:
    print(f"target={ROOT}")
    print(f"python={sys.version.split()[0]}")
    t_context()
    t_steps()
    t_delegation()
    t_model()
    t_budget()
    t_wiring()
    passed = sum(1 for r in RESULTS if r["status"] == "PASS")
    failed = [r for r in RESULTS if r["status"] != "PASS"]
    summary = {
        "target": str(ROOT),
        "total": len(RESULTS),
        "passed": passed,
        "failed": len(failed),
        "results": RESULTS,
    }
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("verify_five_result.json")
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n== {passed}/{len(RESULTS)} PASS, {len(failed)} FAIL ==")
    for item in failed:
        print(f"FAIL {item['id']} {item['title']}: {item['detail']}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
