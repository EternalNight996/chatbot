"""R1 / C：阿灯记忆内容规则落地（R1/R2/R4/R6/R7/R8/R9/R10）。"""
from __future__ import annotations

import json

import httpx
import pytest

from ccp.services.eternal_memory import EternalMemory
from ccp.services.memory_rules import CORE_MAX_CARDS, decide, scan_sensitive


# 合成测试数据：字符串拆开写，避免被 scripts/preflight.ps1 误判为真实个人信息。
SENSITIVE_CASES = [
    ("密码是 abc123", "R1:credential"),
    ("验证码 123456", "R1:credential"),
    ("api key sk-test", "R1:credential"),
    ("token=abc", "R1:credential"),
    ("私钥在附件里", "R1:credential"),
    ("助记词十二个词", "R1:credential"),
    ("cookie 发你", "R1:credential"),
    ("mysql://root:pass@127.0.0.1/ccp", "R1:credential"),
    ("身份证 330101" "199001011234", "R1:identity"),
    ("护照 E12345678", "R1:identity"),
    ("驾照 330101", "R1:identity"),
    ("社保号 123456", "R1:identity"),
    ("银行卡 6222020202020202", "R1:finance"),
    ("支付账号 8888", "R1:finance"),
    ("合同金额 50 万", "R1:finance"),
    ("报价底价 3000", "R1:finance"),
    ("手机号 138" "00138000", "R1:contact"),
    ("138****1234", "R1:contact"),
    ("住 3 号楼 502", "R1:contact"),
    ("邮箱 a@" "b.com", "R1:contact"),
    ("诊断结果是胃炎", "R1:health"),
    ("用药一天两次", "R1:health"),
    ("私聊原文贴给你", "R1:privacy"),
    ("工资 2 万", "R1:privacy"),
]


def _card(path, title, summary, host="A", memtype="daily", core=False):
    return {
        "path": path,
        "kind": "core" if core else "knowledge",
        "title": title,
        "summary": summary,
        "tags": ["host:" + host, "memtype:" + memtype],
        "score": 1,
    }


def _service(cards):
    calls = {"write": [], "approve": []}
    state = {"cards": list(cards)}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/cards":
            return httpx.Response(200, json={"ok": True, "cards": state["cards"]})
        if path == "/api/search":
            return httpx.Response(200, json={"ok": True, "hits": state["cards"]})
        if path == "/api/write":
            body = json.loads(request.content or b"{}")
            calls["write"].append(body)
            card = _card(
                "new.md", body.get("title", ""), body.get("body", "")[:80],
                host=body["tags"][0][5:], memtype=body["tags"][1][8:],
                core=body.get("kind") == "core",
            )
            state["cards"].append(card)
            return httpx.Response(200, json={"ok": True, "path": "new.md"})
        if path == "/api/audit/approve":
            calls["approve"].append(json.loads(request.content or b"{}"))
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"ok": False})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    service = EternalMemory(
        base_url="http://memory-eternal.test",
        db_name="memory-eternal-r1.db",
        vault="",
        enabled=True,
        client=client,
    )
    return service, calls, client, state


@pytest.mark.parametrize("text,code", SENSITIVE_CASES)
async def test_sensitive_rejected_before_write(text, code):
    service, calls, client, _state = _service([])
    try:
        result = await service.write(host="A", text=text, memtype="daily")
        assert result["ok"] is False
        assert result["sensitive_hit"] is True
        assert result["reason_code"] == code
        assert calls["write"] == []
        assert calls["approve"] == []
    finally:
        await client.aclose()


def test_decide_defaults_to_daily_and_blocks_auto_knowledge():
    assert decide("这个接口报错怎么配置")["mem_type"] == "daily"
    assert decide("这个群禁发广告")["mem_type"] == "daily"
    assert decide("老板习惯先看结论")["mem_type"] == "daily"
    assert decide("11-25 群里说周五搞活动")["mem_type"] == "daily"
    auto = decide("memory-eternal 0.54 端口 8792", memtype="knowledge", source="chatbot")
    assert auto["mem_type"] == "daily"
    assert auto["reason_code"] == "R4:no_auto_upgrade"
    manual = decide(
        "memory-eternal 0.54 端口 8792", memtype="knowledge", source="chatbot:manual"
    )
    assert manual["mem_type"] == "knowledge"
    assert manual["reason_code"] == "R3:manual_knowledge"
    assert decide("退款先登记工单再走财务", memtype="knowledge", source="import")["mem_type"] == "knowledge"


async def test_write_persists_daily_by_default_and_manual_knowledge():
    service, calls, client, _state = _service([])
    try:
        daily = await service.write(host="A", text="这个接口报错怎么配置")
        assert daily["memtype"] == "daily"
        assert calls["write"][-1]["tags"] == ["host:A", "memtype:daily"]
        knowledge = await service.write(
            host="A",
            text="memory-eternal 0.54 端口 8792",
            memtype="knowledge",
            source="chatbot:manual",
        )
        assert knowledge["memtype"] == "knowledge"
        assert calls["write"][-1]["tags"] == ["host:A", "memtype:knowledge"]
    finally:
        await client.aclose()


async def test_core_rejects_timely_content():
    service, calls, client, _state = _service([])
    try:
        result = await service.write(host="A", text="明天十点开评审", core=True)
        assert result["ok"] is False
        assert result["reason_code"] == "R8:not_stable"
        assert calls["write"] == []
    finally:
        await client.aclose()


async def test_core_rejects_over_six_cards():
    cards = [
        _card("c%d.md" % i, "核心 %d" % i, "稳定约束 %d" % i, core=True)
        for i in range(CORE_MAX_CARDS)
    ]
    service, calls, client, _state = _service(cards)
    try:
        result = await service.write(host="A", text="夜间不主动发消息", core=True)
        assert result["ok"] is False
        assert result["reason_code"] == "R7:core_cards_limit"
        assert calls["write"] == []
    finally:
        await client.aclose()


async def test_core_rejects_over_2000_chars():
    cards = [_card("big.md", "长核心", "稳" * 1990, core=True)]
    service, _calls, client, _state = _service(cards)
    try:
        result = await service.write(host="A", text="夜间不主动发消息", core=True)
        assert result["ok"] is False
        assert result["reason_code"] == "R7:core_chars_limit"
    finally:
        await client.aclose()


async def test_set_core_requires_approved_card_and_confirm_for_knowledge():
    cards = [
        _card("daily.md", "称呼", "叫我老板", memtype="daily"),
        _card("shared.md", "报价口径", "企业版报价不拆明细", memtype="knowledge"),
    ]
    service, calls, client, _state = _service(cards)
    try:
        missing = await service.set_core("missing.md", core=True)
        assert missing["reason_code"] == "R6:approved_only"
        no_confirm = await service.set_core("shared.md", core=True)
        assert no_confirm["reason_code"] == "R9:confirm_required"
        ok = await service.set_core("shared.md", core=True, confirm=True)
        assert ok["ok"] is True
        # 宿主不能自批：标核心改为提交一张 core 待审卡，由业主在审核中心批准后生效
        assert ok["pending"] is True and ok["status"] == "pending"
        assert calls["approve"] == []
        submitted = calls["write"][-1]
        assert submitted["kind"] == "core"
        assert "core-request:shared.md" in submitted["tags"]
        daily = await service.set_core("daily.md", core=True)
        assert daily["ok"] is True
        assert calls["approve"] == []
    finally:
        await client.aclose()


async def test_duplicate_write_is_deduped():
    cards = [_card("dup.md", "重复内容", "重复内容")]
    service, calls, client, _state = _service(cards)
    try:
        result = await service.write(host="A", text="重复内容")
        assert result["ok"] is True
        assert result["deduped"] is True
        assert result["path"] == "dup.md"
        assert calls["write"] == []
    finally:
        await client.aclose()


def test_scan_sensitive_returns_category_only():
    hit = scan_sensitive("手机号 138" "00138000")
    assert hit == {"sensitive_hit": True, "reason_code": "R1:contact"}
    assert scan_sensitive("这个接口怎么配置") == {"sensitive_hit": False, "reason_code": ""}
