"""R1 / C 记忆内容规则（阿灯 2026-11-25 回传版）。

只做三类硬门槛，规则按“先命中先定”执行：
- R1 敏感信息：命中即拒绝写入，不降级、不脱敏后入库；
- R2/R4 类型：判不准一律 daily；群聊自动采集永不升级 knowledge，
  只有人工/导入来源显式指定 knowledge 才落 knowledge；
- R6/R7/R8 核心：只允许 approved 卡，单 host ≤6 条且 ≤2000 字，
  一次性/时效内容不得标 core。

分类器只产出建议，不在写入时“猜”成 knowledge；core 也只由管理面显式设置。
"""
from __future__ import annotations

import re
from typing import Any

DAILY = "daily"
KNOWLEDGE = "knowledge"
CORE_MAX_CARDS = 6
CORE_MAX_CHARS = 2000

# 人工/导入来源：只有这些来源显式指定 knowledge 才允许共享。
MANUAL_SOURCES = {"chatbot:manual", "human", "import", "document", "reviewed"}

# R1 敏感信息类别码；命中即拒绝。只返回类别，不把命中内容写日志。
_SENSITIVE: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "credential",
        re.compile(
            r"(密码|口令|验证码|api[\s_-]?key|access[\s_-]?token|\btoken\b|secret|私钥|助记词|"
            r"cookie|session|数据库连接串|mysql://|postgres://|mongodb://)",
            re.I,
        ),
    ),
    ("identity", re.compile(r"(身份证|护照|驾照|社保号|公积金号)")),
    (
        "finance",
        re.compile(r"(银行卡|卡号|支付账号|账单明细|合同金额|报价底价|底价)"),
    ),
    (
        "contact",
        re.compile(
            r"(1[3-9]\d{9}|1[3-9]\d\*{4}\d{4}|手机号|精确住址|门牌|"
            r"\d+\s*号楼\s*\d+|私人邮箱|[\w.+-]+@[\w-]+\.[A-Za-z]{2,})"
        ),
    ),
    ("health", re.compile(r"(诊断|用药|体检报告|病历|处方)")),
    ("privacy", re.compile(r"(私聊原文|薪酬|工资|未成年人|人事)")),
)

# R8：一次性和时效内容不得标 core；周期性的“每周五”不算时效。
_TIMELY = re.compile(
    r"(今天|明天|后天|昨天|刚刚|刚才|本周|这周|下周|本月|下月|"
    r"\d{1,2}月\d{1,2}[日号]|\d{4}-\d{1,2}-\d{1,2}|临时)"
)


def scan_sensitive(text: str) -> dict[str, Any]:
    """R1：返回是否命中敏感信息及类别码（不含命中原文）。"""
    value = str(text or "")
    for code, pattern in _SENSITIVE:
        if pattern.search(value):
            return {"sensitive_hit": True, "reason_code": "R1:" + code}
    return {"sensitive_hit": False, "reason_code": ""}


def decide(text: str, *, memtype: str = "", source: str = "chatbot") -> dict[str, Any]:
    """R1/R2/R4：写入类型判定，返回固定契约。"""
    hit = scan_sensitive(text)
    if hit["sensitive_hit"]:
        return {
            "mem_type": DAILY,
            "core_suggested": False,
            "sensitive_hit": True,
            "reason_code": hit["reason_code"],
        }
    explicit = str(memtype or "").strip().lower()
    if explicit == KNOWLEDGE:
        if str(source or "") in MANUAL_SOURCES:
            return {
                "mem_type": KNOWLEDGE,
                "core_suggested": False,
                "sensitive_hit": False,
                "reason_code": "R3:manual_knowledge",
            }
        # R4：群聊/自动采集的原文永不自动升级为 knowledge。
        return {
            "mem_type": DAILY,
            "core_suggested": False,
            "sensitive_hit": False,
            "reason_code": "R4:no_auto_upgrade",
        }
    return {
        "mem_type": DAILY,
        "core_suggested": False,
        "sensitive_hit": False,
        "reason_code": "R2:default_daily",
    }


def core_chars(cards: list[dict]) -> int:
    total = 0
    for card in cards:
        total += len(str(card.get("title") or ""))
        total += len(str(card.get("summary") or card.get("excerpt") or ""))
    return total


def core_guard(text: str, existing: list[dict], *, extra_chars: int = 0) -> dict[str, Any]:
    """R6/R7/R8：标 core 前的硬门槛。existing 为同 host 的 approved core 卡。"""
    if _TIMELY.search(str(text or "")):
        return {
            "ok": False,
            "reason_code": "R8:not_stable",
            "reason": "核心记忆只允许稳定身份、长期偏好、长期约束或固定流程；时效内容请存 daily。",
        }
    count = len(existing)
    chars = core_chars(existing) + max(0, int(extra_chars))
    if count >= CORE_MAX_CARDS:
        return {
            "ok": False,
            "reason_code": "R7:core_cards_limit",
            "reason": "每个机器人最多 6 条核心记忆，请先取消旧的核心记忆。",
        }
    if chars > CORE_MAX_CHARS:
        return {
            "ok": False,
            "reason_code": "R7:core_chars_limit",
            "reason": "每个机器人核心记忆合计不得超过 2000 字，请先精简或取消旧的核心记忆。",
        }
    return {"ok": True, "reason_code": "R6:approved", "reason": ""}
