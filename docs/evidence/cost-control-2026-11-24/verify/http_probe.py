#!/usr/bin/env python
"""QA 独立黑盒：对真实启动的成本管控侧车做 HTTP 读回。

用法：python http_probe.py http://127.0.0.1:18789 out.json
不依赖实现者脚本，只用标准库 urllib。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18789").rstrip("/")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "http_probe_result.json")
RESULTS: list[dict] = []


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw}


def case(cid: str, title: str, fn) -> None:
    try:
        detail = fn()
        RESULTS.append({"id": cid, "title": title, "status": "PASS", "detail": detail})
        print(f"[PASS] {cid} {title}\n        {detail}")
    except Exception as exc:  # noqa: BLE001
        RESULTS.append({"id": cid, "title": title, "status": "FAIL", "detail": f"{type(exc).__name__}: {exc}"})
        print(f"[FAIL] {cid} {title}\n        {type(exc).__name__}: {exc}")


def main() -> int:
    print(f"base={BASE}")

    code, body = call("GET", "/health")
    case("H-0", "侧车健康检查", lambda: (
        _assert(code == 200 and body.get("ok") is True, (code, body)),
        f"HTTP {code} version={body.get('version')}",
    )[1])

    def budget(cid, title, amount, allowed, level):
        def run():
            code, body = call("POST", "/v1/budget/check", {
                "bot_id": "qa-bot", "projected_global_cny": amount,
                "projected_bot_cny": 10.0, "projected_month_cny": 0.0,
            })
            d = body.get("decision") or {}
            _assert(code == 200, (code, body))
            _assert(d.get("allowed") is allowed, d)
            _assert(d.get("approver") == level, d)
            return f"HTTP {code} allowed={d.get('allowed')} approver={d.get('approver')} reason={d.get('reason')}"
        case(cid, title, run)

    budget("H-1", "黑盒 ¥99 自主", 99, True, "none")
    budget("H-2", "黑盒 ¥150 小梦审批", 150, False, "xiaomeng")
    budget("H-3", "黑盒 ¥250 老板审批", 250, False, "owner")

    def steps():
        code, body = call("POST", "/v1/steps/check", {"turn_id": "qa-http", "step": 121})
        err = body.get("error") or {}
        _assert(code == 429 and err.get("code") == "STEP_LIMIT_EXCEEDED", (code, body))
        _assert("121" in (err.get("message") or ""), body)
        return f"HTTP {code} {err.get('code')} {err.get('message')}"
    case("H-4", "黑盒第 121 步 429 + 可读原因", steps)

    def context():
        code, body = call("POST", "/v1/context/check", {"bot_id": "qa-bot", "tokens": 400001})
        err = body.get("error") or {}
        _assert(code == 413 and err.get("code") == "CONTEXT_COMPRESSION_REQUIRED", (code, body))
        return f"HTTP {code} {err.get('code')}"
    case("H-5", "黑盒 400001 tokens 413 要求压缩", context)

    def delegation():
        code, body = call("POST", "/v1/delegation/check", {
            "parent_bot_id": "qa-a", "child_bot_id": "qa-c", "depth": 2,
        })
        err = body.get("error") or {}
        _assert(code == 409 and err.get("code") == "DELEGATION_DEPTH_EXCEEDED", (code, body))
        return f"HTTP {code} {err.get('code')} {err.get('message')}"
    case("H-6", "黑盒 depth=2 409", delegation)

    def model():
        code, body = call("POST", "/v1/model/resolve", {
            "bot_id": "qa-bot", "requested_model": "deepseek-account/deepseek-v4-pro",
        })
        d = body.get("decision") or {}
        _assert(code == 200 and d.get("details", {}).get("effective_model") == "deepseek-flash", (code, body))
        return f"HTTP {code} effective={d['details']['effective_model']} code={d.get('code')}"
    case("H-7", "黑盒非白名单 v4-pro 降级 flash", model)

    def approval_flow():
        code, body = call("POST", "/v1/budget/authorize", {
            "bot_id": "qa-bot", "turn_id": "qa-http", "estimated_cost_cny": 150, "model": "flash",
        })
        req = body.get("request_id")
        _assert(code == 402 and body.get("error", {}).get("code") == "BUDGET_APPROVAL_REQUIRED", (code, body))
        _assert(bool(req), body)

        code2, body2 = call("GET", f"/v1/budget/requests/{req}")
        rec = body2.get("request") or {}
        _assert(code2 == 200 and rec.get("decision") == "pending", (code2, body2))
        _assert(rec.get("approver") == "xiaomeng", rec)

        code3, body3 = call("POST", f"/v1/budget/requests/{req}/decision", {
            "decision": "approved", "decided_by": "500b30a2-2a0f-45da-9f6d-4514c17cd4fa",
        })
        _assert(code3 == 200 and (body3.get("request") or {}).get("decision") == "approved", (code3, body3))

        code4, body4 = call("POST", "/v1/budget/authorize", {
            "bot_id": "qa-bot", "turn_id": "qa-http", "estimated_cost_cny": 150,
            "model": "flash", "approval_id": req,
        })
        _assert(code4 == 200 and (body4.get("decision") or {}).get("code") == "BUDGET_APPROVED", (code4, body4))

        code5, body5 = call("POST", "/v1/budget/authorize", {
            "bot_id": "qa-bot", "turn_id": "qa-http", "estimated_cost_cny": 150,
            "model": "flash", "approval_id": req,
        })
        _assert(code5 == 409 and body5.get("error", {}).get("code") == "BUDGET_APPROVAL_INVALID", (code5, body5))
        return (f"402 -> request {req} pending -> approved -> 200 once -> "
                f"HTTP {code5} {body5['error']['code']} on reuse")
    case("H-8", "黑盒审批闭环：402→pending→批准→一次性放行", approval_flow)

    passed = sum(1 for r in RESULTS if r["status"] == "PASS")
    OUT.write_text(json.dumps({
        "base": BASE, "total": len(RESULTS), "passed": passed,
        "failed": len(RESULTS) - passed, "results": RESULTS,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n== {passed}/{len(RESULTS)} PASS ==")
    return 0 if passed == len(RESULTS) else 1


def _assert(cond, payload):
    if not cond:
        raise AssertionError(json.dumps(payload, ensure_ascii=False)[:800])


if __name__ == "__main__":
    raise SystemExit(main())
