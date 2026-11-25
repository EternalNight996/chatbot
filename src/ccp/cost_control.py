"""成本管控策略（2026-11-24 老板成本管控令的代码侧唯一口径）。

本模块只依赖标准库，控制面、Agent 运行时、侧车 HTTP 服务都能直接复用。
它提供五类硬约束：

1. 上下文 > ``context_max_tokens`` 必须先压缩；压缩后仍超限则终止本轮。
2. 单回合最多 ``max_steps_per_turn`` 步，第 N+1 步抛出可读错误码。
3. bot 互派深度最多 ``max_delegation_depth`` 层，超限直接拒绝，不自动改派。
4. v4-pro 只允许 ``pro_whitelist`` 内的 bot；其余请求降级到 ``fallback_model``。
5. 预算闸门：全局 ¥100/天、单 bot ¥30/天；¥100-200 小梦审批，
   >¥200 或月累计 90% 老板审批；新增密钥/充值只要求老板签字，不自动执行。

边界：本仓库没有 Agent 的多步工具循环、没有 bot 互派执行器、也没有真实计费表。
因此上下文/步数/互派/预算是“可被运行时调用的拦截接口”；本仓库里能真正落到
出站模型调用上的，是 ``AutoReply`` 对模型白名单和上下文预检的调用。
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any, Iterable, Mapping, Sequence

# 默认值来自 2026-11-24 成本管控令，不做“建议值”处理。
DEFAULT_PRO_WHITELIST = ("abae6a7a-8a53-4f06-890b-f3ab913fb87d",)
XIAOMENG_BOT_ID = "500b30a2-2a0f-45da-9f6d-4514c17cd4fa"

ENV_PREFIX = "CCP_"
ENV_COST = ENV_PREFIX + "COST_CONTROL"
ENV_CTX = ENV_PREFIX + "CTX_MAX_TOKENS"
ENV_STEPS = ENV_PREFIX + "MAX_STEPS_PER_TURN"
ENV_DEPTH = ENV_PREFIX + "MAX_DELEGATION_DEPTH"
ENV_PRO_MODEL = ENV_PREFIX + "PRO_MODEL"
ENV_FALLBACK_MODEL = ENV_PREFIX + "FALLBACK_MODEL"
ENV_PRO_WHITELIST = ENV_PREFIX + "PRO_WHITELIST"
ENV_DAILY = ENV_PREFIX + "DAILY_BUDGET_CNY"
ENV_BOT_DAILY = ENV_PREFIX + "BOT_DAILY_BUDGET_CNY"
ENV_APPROVAL = ENV_PREFIX + "APPROVAL_THRESHOLD_CNY"
ENV_OWNER = ENV_PREFIX + "OWNER_THRESHOLD_CNY"
ENV_MONTHLY = ENV_PREFIX + "MONTHLY_BUDGET_CNY"
ENV_MONTHLY_RATIO = ENV_PREFIX + "MONTHLY_OWNER_RATIO"
ENV_INPUT_PRICE = ENV_PREFIX + "INPUT_PRICE_PER_1K_CNY"
ENV_OUTPUT_PRICE = ENV_PREFIX + "OUTPUT_PRICE_PER_1K_CNY"
ENV_POLICY_FILE = ENV_PREFIX + "COST_POLICY_FILE"

# 错误码 -> HTTP 状态；侧车和运行时共用，避免“拒绝原因不可读”。
HTTP_STATUS = {
    "CONTEXT_COMPRESSION_REQUIRED": 413,
    "CONTEXT_COMPRESSION_FAILED": 413,
    "STEP_LIMIT_EXCEEDED": 429,
    "DELEGATION_DEPTH_EXCEEDED": 409,
    "BUDGET_APPROVAL_REQUIRED": 402,
    "BUDGET_APPROVAL_INVALID": 409,
    "BUDGET_BLOCKED": 402,
    "OWNER_SIGNOFF_REQUIRED": 403,
    "INVALID_COST_REQUEST": 400,
}

_CJK_RE = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")


def _env_bool(raw: str | None, default: bool) -> bool:
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() not in {"0", "false", "no", "off", "disable", "disabled"}


def _env_int(raw: str | None, default: int) -> int:
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return default


def _env_float(raw: str | None, default: float) -> float:
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _split_ids(value: str | Iterable[str] | None) -> tuple[str, ...]:
    if value is None:
        return DEFAULT_PRO_WHITELIST
    if isinstance(value, str):
        parts = re.split(r"[,;\s]+", value.strip())
    else:
        parts = [str(item).strip() for item in value]
    return tuple(part for part in parts if part)


def estimate_text_tokens(text: str) -> int:
    """保守估算 token：CJK 约 1 字 1 token，其他约 4 字符 1 token。

    只用做出站前预检；精确计费仍以供应商返回的 ``usage`` 为准。
    """
    raw = str(text or "")
    if not raw:
        return 0
    cjk = len(_CJK_RE.findall(raw))
    other = len(raw) - cjk
    return int(math.ceil(cjk + other / 4.0))


def estimate_message_tokens(message: Mapping[str, Any]) -> int:
    content = message.get("content")
    if isinstance(content, list):
        text = "\n".join(
            str(item.get("text") or item.get("content") or "") if isinstance(item, dict) else str(item)
            for item in content
        )
    else:
        text = str(content or "")
    return 4 + estimate_text_tokens(text)


def estimate_messages_tokens(messages: Sequence[Mapping[str, Any]]) -> int:
    return sum(estimate_message_tokens(message) for message in messages)


@dataclass(slots=True)
class CostDecision:
    """一次策略判定的结果；``details`` 直接进事件 payload，便于对账。"""

    allowed: bool
    code: str
    reason: str
    action: str = "allow"
    approver: str = "none"
    requires_approval: bool = False
    auto_action: bool = True
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CompressionResult:
    ok: bool
    messages: list[dict[str, Any]]
    before_tokens: int
    after_tokens: int
    dropped_messages: int = 0
    reason: str = ""


class CostControlError(Exception):
    """可读、可机读的拦截错误；HTTP 侧车会原样回错误码。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        hint: str = "",
        http_status: int | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)
        self.hint = str(hint or "")
        self.http_status = int(http_status or HTTP_STATUS.get(self.code, 409))
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            "details": self.details,
        }


@dataclass(frozen=True, slots=True)
class CostControlConfig:
    """env/config 的唯一映射；字段名与 ``Settings.cost_*`` 一一对应。"""

    enabled: bool = True
    context_max_tokens: int = 400_000
    max_steps_per_turn: int = 120
    max_delegation_depth: int = 1
    pro_model: str = "deepseek-v4-pro"
    fallback_model: str = "deepseek-flash"
    pro_whitelist: tuple[str, ...] = DEFAULT_PRO_WHITELIST
    daily_budget_cny: float = 100.0
    bot_daily_budget_cny: float = 30.0
    approval_threshold_cny: float = 100.0
    owner_threshold_cny: float = 200.0
    monthly_budget_cny: float = 3000.0
    monthly_owner_ratio: float = 0.90
    # 仅用于闸门预检的估算价，不替代供应商账单。
    input_price_per_1k_cny: float = 0.001
    output_price_per_1k_cny: float = 0.002

    def __post_init__(self) -> None:
        object.__setattr__(self, "enabled", bool(self.enabled))
        object.__setattr__(self, "context_max_tokens", int(self.context_max_tokens))
        object.__setattr__(self, "max_steps_per_turn", int(self.max_steps_per_turn))
        object.__setattr__(self, "max_delegation_depth", int(self.max_delegation_depth))
        object.__setattr__(self, "pro_model", str(self.pro_model or "deepseek-v4-pro").strip())
        object.__setattr__(self, "fallback_model", str(self.fallback_model or "deepseek-flash").strip())
        object.__setattr__(self, "pro_whitelist", _split_ids(self.pro_whitelist))
        for name in (
            "daily_budget_cny",
            "bot_daily_budget_cny",
            "approval_threshold_cny",
            "owner_threshold_cny",
            "monthly_budget_cny",
            "monthly_owner_ratio",
            "input_price_per_1k_cny",
            "output_price_per_1k_cny",
        ):
            object.__setattr__(self, name, float(getattr(self, name)))
        if self.context_max_tokens <= 0:
            raise ValueError("context_max_tokens must be > 0")
        if self.max_steps_per_turn <= 0:
            raise ValueError("max_steps_per_turn must be > 0")
        if self.max_delegation_depth < 0:
            raise ValueError("max_delegation_depth must be >= 0")
        if self.daily_budget_cny <= 0 or self.bot_daily_budget_cny <= 0:
            raise ValueError("daily budgets must be > 0")
        if self.monthly_budget_cny <= 0:
            raise ValueError("monthly_budget_cny must be > 0")
        if not 0 < self.monthly_owner_ratio <= 1:
            raise ValueError("monthly_owner_ratio must be in (0, 1]")
        if self.approval_threshold_cny > self.owner_threshold_cny:
            raise ValueError("approval_threshold_cny must be <= owner_threshold_cny")
        if self.input_price_per_1k_cny < 0 or self.output_price_per_1k_cny < 0:
            raise ValueError("token prices must be >= 0")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "CostControlConfig":
        values = dict(os.environ if env is None else env)
        config_path = str(values.get(ENV_POLICY_FILE) or "").strip()
        file_values: dict[str, Any] = {}
        if config_path:
            try:
                import json

                with open(config_path, "r", encoding="utf-8") as handle:
                    loaded = json.load(handle)
                if isinstance(loaded, dict):
                    allowed = {item.name for item in fields(cls)}
                    file_values = {key: value for key, value in loaded.items() if key in allowed}
            except (OSError, ValueError):
                # 配置文件坏了不静默放宽：回落到默认值，由健康检查暴露。
                file_values = {}
        return cls(
            enabled=_env_bool(values.get(ENV_COST), bool(file_values.get("enabled", True))),
            context_max_tokens=_env_int(
                values.get(ENV_CTX), int(file_values.get("context_max_tokens", 400_000))
            ),
            max_steps_per_turn=_env_int(
                values.get(ENV_STEPS), int(file_values.get("max_steps_per_turn", 120))
            ),
            max_delegation_depth=_env_int(
                values.get(ENV_DEPTH), int(file_values.get("max_delegation_depth", 1))
            ),
            pro_model=str(values.get(ENV_PRO_MODEL) or file_values.get("pro_model") or "deepseek-v4-pro"),
            fallback_model=str(
                values.get(ENV_FALLBACK_MODEL) or file_values.get("fallback_model") or "deepseek-flash"
            ),
            pro_whitelist=_split_ids(
                values.get(ENV_PRO_WHITELIST, file_values.get("pro_whitelist", DEFAULT_PRO_WHITELIST))
            ),
            daily_budget_cny=_env_float(
                values.get(ENV_DAILY), float(file_values.get("daily_budget_cny", 100.0))
            ),
            bot_daily_budget_cny=_env_float(
                values.get(ENV_BOT_DAILY), float(file_values.get("bot_daily_budget_cny", 30.0))
            ),
            approval_threshold_cny=_env_float(
                values.get(ENV_APPROVAL), float(file_values.get("approval_threshold_cny", 100.0))
            ),
            owner_threshold_cny=_env_float(
                values.get(ENV_OWNER), float(file_values.get("owner_threshold_cny", 200.0))
            ),
            monthly_budget_cny=_env_float(
                values.get(ENV_MONTHLY), float(file_values.get("monthly_budget_cny", 3000.0))
            ),
            monthly_owner_ratio=_env_float(
                values.get(ENV_MONTHLY_RATIO), float(file_values.get("monthly_owner_ratio", 0.90))
            ),
            input_price_per_1k_cny=_env_float(
                values.get(ENV_INPUT_PRICE), float(file_values.get("input_price_per_1k_cny", 0.001))
            ),
            output_price_per_1k_cny=_env_float(
                values.get(ENV_OUTPUT_PRICE), float(file_values.get("output_price_per_1k_cny", 0.002))
            ),
        )

    @classmethod
    def from_settings(cls, settings: Any) -> "CostControlConfig":
        values: dict[str, Any] = {}
        for item in fields(cls):
            attr = "cost_control_enabled" if item.name == "enabled" else "cost_" + item.name
            if hasattr(settings, attr):
                values[item.name] = getattr(settings, attr)
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["pro_whitelist"] = list(self.pro_whitelist)
        return payload

    def with_updates(self, **updates: Any) -> "CostControlConfig":
        return replace(self, **updates)


def compress_messages(
    messages: Sequence[Mapping[str, Any]],
    max_tokens: int,
) -> CompressionResult:
    """确定性压缩：保留全部 system + 最近消息，超预算的旧消息直接丢弃。

    这不是摘要式压缩；它保证“不调用模型也能把上下文压到上限内”。如果
    system 加最后一条消息本身就超限，返回 ``ok=False``，调用方必须终止本轮。
    """
    normalized: list[dict[str, Any]] = [dict(message) for message in messages]
    before = estimate_messages_tokens(normalized)
    limit = max(1, int(max_tokens))
    if before <= limit:
        return CompressionResult(True, normalized, before, before, 0, "within_limit")
    system = [message for message in normalized if str(message.get("role") or "") == "system"]
    convo = [message for message in normalized if str(message.get("role") or "") != "system"]
    if not convo:
        return CompressionResult(False, normalized, before, before, 0, "no_conversation_to_keep")
    last = convo[-1]
    total = estimate_messages_tokens(system) + estimate_message_tokens(last)
    if total > limit:
        return CompressionResult(False, normalized, before, total, 0, "system_plus_last_message_exceeds_limit")
    kept: list[dict[str, Any]] = [last]
    for message in reversed(convo[:-1]):
        cost = estimate_message_tokens(message)
        if total + cost > limit:
            break
        kept.append(message)
        total += cost
    kept.reverse()
    compressed = system + kept
    after = estimate_messages_tokens(compressed)
    if after > limit:
        return CompressionResult(False, normalized, before, after, 0, "trimmed_still_exceeds_limit")
    return CompressionResult(
        True,
        compressed,
        before,
        after,
        max(0, len(convo) - len(kept)),
        "trimmed_old_messages",
    )


class CostControl:
    """纯策略对象；不写库、不发事件，方便单测与多方复用。"""

    def __init__(self, config: CostControlConfig | None = None) -> None:
        self.config = config or CostControlConfig.from_env()

    @classmethod
    def from_settings(cls, settings: Any) -> "CostControl":
        return cls(CostControlConfig.from_settings(settings))

    # ------------------------------------------------------------- snapshot
    def snapshot(self) -> dict[str, Any]:
        config = self.config
        return {
            "enabled": config.enabled,
            "constraints": {
                "context": {
                    "max_tokens": config.context_max_tokens,
                    "on_exceed": "compress_before_next_model_call",
                    "on_compression_failure": "terminate_turn_and_emit_cost.context.compression_failed",
                    "error_codes": ["CONTEXT_COMPRESSION_REQUIRED", "CONTEXT_COMPRESSION_FAILED"],
                },
                "steps": {
                    "max_per_turn": config.max_steps_per_turn,
                    "on_exceed": "reject_step_with_readable_error",
                    "error_code": "STEP_LIMIT_EXCEEDED",
                },
                "delegation": {
                    "max_depth": config.max_delegation_depth,
                    "auto_reassign": False,
                    "on_exceed": "reject_and_return_reason",
                    "error_code": "DELEGATION_DEPTH_EXCEEDED",
                },
                "model": {
                    "pro_model": config.pro_model,
                    "fallback_model": config.fallback_model,
                    "whitelist": list(config.pro_whitelist),
                    "on_non_whitelist_pro": "downgrade_and_emit_cost.model.downgraded",
                    "error_code": None,
                },
                "budget": {
                    "daily_cny": config.daily_budget_cny,
                    "bot_daily_cny": config.bot_daily_budget_cny,
                    "approval_threshold_cny": config.approval_threshold_cny,
                    "owner_threshold_cny": config.owner_threshold_cny,
                    "monthly_budget_cny": config.monthly_budget_cny,
                    "monthly_owner_ratio": config.monthly_owner_ratio,
                    "input_price_per_1k_cny": config.input_price_per_1k_cny,
                    "output_price_per_1k_cny": config.output_price_per_1k_cny,
                    "cost_basis": "estimated_tokens_not_supplier_bill",
                    "approvers": {
                        "autonomous": "bot",
                        "daily_100_200": "xiaomeng",
                        "daily_over_200": "owner",
                        "monthly_90pct": "owner",
                        "bot_over_30": "xiaomeng",
                    },
                    "self_approval_forbidden": {
                        "xiaomeng_bot_id": XIAOMENG_BOT_ID,
                        "on_self_approval": "escalate_to_owner",
                    },
                    "approval_error_code": "BUDGET_APPROVAL_REQUIRED",
                },
                "sensitive_actions": {
                    "new_key": "owner_signoff",
                    "recharge": "owner_signoff",
                    "auto_action": False,
                    "error_code": "OWNER_SIGNOFF_REQUIRED",
                },
            },
        }

    # -------------------------------------------------------------- context
    def check_context(
        self,
        tokens: int,
        *,
        bot_id: str = "",
        turn_id: str = "",
        compressed_tokens: int | None = None,
    ) -> CostDecision:
        if not self.config.enabled:
            return CostDecision(True, "COST_CONTROL_DISABLED", "成本管控已关闭", details={"tokens": int(tokens)})
        tokens = max(0, int(tokens))
        limit = self.config.context_max_tokens
        if tokens <= limit:
            return CostDecision(
                True,
                "CONTEXT_WITHIN_LIMIT",
                f"上下文 {tokens} tokens 未超过上限 {limit}",
                details={"tokens": tokens, "max_tokens": limit, "bot_id": bot_id, "turn_id": turn_id},
            )
        if compressed_tokens is None:
            raise CostControlError(
                "CONTEXT_COMPRESSION_REQUIRED",
                f"上下文 {tokens} tokens 超过上限 {limit}；下一次模型调用前必须压缩",
                hint="压缩后把 compressed_tokens 再交给本接口；压缩失败必须终止本轮并记 cost.context.compression_failed",
                details={"tokens": tokens, "max_tokens": limit, "bot_id": bot_id, "turn_id": turn_id},
            )
        compressed_tokens = max(0, int(compressed_tokens))
        if compressed_tokens > limit:
            raise CostControlError(
                "CONTEXT_COMPRESSION_FAILED",
                f"压缩后仍为 {compressed_tokens} tokens，超过上限 {limit}；本轮必须终止",
                hint="不要再发起模型调用；记录 cost.context.compression_failed 事件并把原因返回给调用方",
                details={
                    "tokens": tokens,
                    "compressed_tokens": compressed_tokens,
                    "max_tokens": limit,
                    "bot_id": bot_id,
                    "turn_id": turn_id,
                },
            )
        return CostDecision(
            True,
            "CONTEXT_COMPRESSED",
            f"上下文已从 {tokens} 压缩到 {compressed_tokens} tokens",
            action="compressed",
            details={
                "tokens": tokens,
                "compressed_tokens": compressed_tokens,
                "max_tokens": limit,
                "bot_id": bot_id,
                "turn_id": turn_id,
            },
        )

    # ---------------------------------------------------------------- steps
    def check_step(self, step: int, *, turn_id: str = "") -> CostDecision:
        step = int(step)
        if step < 1:
            raise ValueError("step is 1-based and must be >= 1")
        if not self.config.enabled:
            return CostDecision(True, "COST_CONTROL_DISABLED", "成本管控已关闭", details={"step": step})
        limit = self.config.max_steps_per_turn
        if step > limit:
            raise CostControlError(
                "STEP_LIMIT_EXCEEDED",
                f"单回合最多 {limit} 步；第 {step} 步已拒绝（turn={turn_id or '-'}）",
                hint="收口本轮并把这个错误码原样返回；不要继续调用模型或工具",
                details={"step": step, "max_steps_per_turn": limit, "turn_id": turn_id},
            )
        return CostDecision(
            True,
            "STEP_ALLOWED",
            f"第 {step} 步允许（上限 {limit}）",
            details={"step": step, "remaining": limit - step, "max_steps_per_turn": limit, "turn_id": turn_id},
        )

    # ----------------------------------------------------------- delegation
    def check_delegation(
        self,
        depth: int,
        *,
        parent_bot_id: str = "",
        child_bot_id: str = "",
    ) -> CostDecision:
        depth = int(depth)
        if depth < 0:
            raise ValueError("depth must be >= 0")
        if not self.config.enabled:
            return CostDecision(True, "COST_CONTROL_DISABLED", "成本管控已关闭", details={"depth": depth})
        limit = self.config.max_delegation_depth
        if depth > limit:
            raise CostControlError(
                "DELEGATION_DEPTH_EXCEEDED",
                f"bot 互派最多 {limit} 层；depth={depth} 已拒绝"
                f"（{parent_bot_id or '-'} -> {child_bot_id or '-'}）",
                hint="不自动改派；把拒绝原因直接返回给调用方，由上一层收口",
                details={
                    "depth": depth,
                    "max_delegation_depth": limit,
                    "parent_bot_id": parent_bot_id,
                    "child_bot_id": child_bot_id,
                    "auto_reassign": False,
                },
            )
        return CostDecision(
            True,
            "DELEGATION_ALLOWED",
            f"互派深度 {depth} 允许（上限 {limit}）",
            details={
                "depth": depth,
                "remaining": limit - depth,
                "max_delegation_depth": limit,
                "parent_bot_id": parent_bot_id,
                "child_bot_id": child_bot_id,
                "auto_reassign": False,
            },
        )

    # --------------------------------------------------------------- model
    def _is_pro_model(self, model: str) -> bool:
        normalized = re.sub(r"[\s_]+", "-", str(model or "").strip().lower())
        return "v4-pro" in normalized or normalized in {"v4pro", "deepseekv4pro"}

    def resolve_model(self, bot_id: str, requested_model: str) -> CostDecision:
        requested = str(requested_model or "").strip()
        if not self.config.enabled:
            return CostDecision(
                True,
                "COST_CONTROL_DISABLED",
                "成本管控已关闭",
                details={"requested_model": requested, "effective_model": requested, "downgraded": False},
            )
        if not self._is_pro_model(requested):
            return CostDecision(
                True,
                "MODEL_AS_REQUESTED",
                f"模型 {requested} 不是 v4-pro，无需白名单",
                details={
                    "requested_model": requested,
                    "effective_model": requested,
                    "downgraded": False,
                    "bot_id": bot_id,
                },
            )
        allowed = {item.strip().lower() for item in self.config.pro_whitelist if item.strip()}
        if str(bot_id or "").strip().lower() in allowed:
            return CostDecision(
                True,
                "MODEL_WHITELIST_ALLOWED",
                f"bot {bot_id} 在白名单内，允许使用 {requested}",
                details={
                    "requested_model": requested,
                    "effective_model": requested,
                    "downgraded": False,
                    "bot_id": bot_id,
                    "whitelisted": True,
                },
            )
        fallback = self.config.fallback_model
        return CostDecision(
            True,
            "MODEL_DOWNGRADED",
            f"v4-pro 仅允许白名单 bot；{bot_id or 'unknown'} 已降级为 {fallback}",
            action="downgrade",
            details={
                "requested_model": requested,
                "effective_model": fallback,
                "downgraded": True,
                "bot_id": bot_id,
                "whitelisted": False,
                "whitelist": list(self.config.pro_whitelist),
            },
        )

    # -------------------------------------------------------------- budget
    def check_budget(
        self,
        *,
        bot_id: str = "",
        projected_global_cny: float = 0.0,
        projected_bot_cny: float = 0.0,
        projected_month_cny: float = 0.0,
    ) -> CostDecision:
        if not self.config.enabled:
            return CostDecision(True, "COST_CONTROL_DISABLED", "成本管控已关闭")
        global_spend = max(0.0, float(projected_global_cny))
        bot_spend = max(0.0, float(projected_bot_cny))
        month_spend = max(0.0, float(projected_month_cny))
        config = self.config
        details = {
            "bot_id": bot_id,
            "projected_global_cny": round(global_spend, 4),
            "projected_bot_cny": round(bot_spend, 4),
            "projected_month_cny": round(month_spend, 4),
            "daily_budget_cny": config.daily_budget_cny,
            "bot_daily_budget_cny": config.bot_daily_budget_cny,
            "approval_threshold_cny": config.approval_threshold_cny,
            "owner_threshold_cny": config.owner_threshold_cny,
            "monthly_budget_cny": config.monthly_budget_cny,
            "monthly_owner_ratio": config.monthly_owner_ratio,
        }

        def _safe_approver(candidate: str) -> tuple[str, bool]:
            """任何 bot 不得审批自己的消费；小梦不能自批，升到老板。"""
            if candidate == "xiaomeng" and str(bot_id).strip().lower() == XIAOMENG_BOT_ID:
                return "owner", True
            return candidate, False

        monthly_line = config.monthly_budget_cny * config.monthly_owner_ratio
        if month_spend >= monthly_line:
            return CostDecision(
                False,
                "BUDGET_APPROVAL_REQUIRED",
                f"月累计 ¥{month_spend:.2f} 已达月预算的 {config.monthly_owner_ratio:.0%}"
                f"（¥{monthly_line:.2f}），需老板审批",
                action="require_approval",
                approver="owner",
                requires_approval=True,
                auto_action=False,
                details={**details, "approval_reason": "monthly_90pct", "approval_line_cny": round(monthly_line, 4)},
            )
        if global_spend > config.owner_threshold_cny:
            return CostDecision(
                False,
                "BUDGET_APPROVAL_REQUIRED",
                f"单日预计 ¥{global_spend:.2f} 超过 ¥{config.owner_threshold_cny:.0f}，需老板审批",
                action="require_approval",
                approver="owner",
                requires_approval=True,
                auto_action=False,
                details={**details, "approval_reason": "daily_over_owner_threshold"},
            )
        if global_spend >= config.approval_threshold_cny:
            approver, blocked = _safe_approver("xiaomeng")
            reason = (
                f"单日预计 ¥{global_spend:.2f} 进入 ¥{config.approval_threshold_cny:.0f}-"
                f"¥{config.owner_threshold_cny:.0f} 区间，需{approver}审批"
            )
            if blocked:
                reason += "；消费 bot 是小梦，不得自批，已升级老板"
            return CostDecision(
                False,
                "BUDGET_APPROVAL_REQUIRED",
                reason,
                action="require_approval",
                approver=approver,
                requires_approval=True,
                auto_action=False,
                details={
                    **details,
                    "approval_reason": "daily_100_200",
                    "self_approval_blocked": blocked,
                },
            )
        if bot_spend > config.bot_daily_budget_cny:
            approver, blocked = _safe_approver("xiaomeng")
            reason = (
                f"单 bot 预计 ¥{bot_spend:.2f} 超过 ¥{config.bot_daily_budget_cny:.0f}/天，"
                f"需{approver}审批"
            )
            if blocked:
                reason += "；消费 bot 是小梦，不得自批，已升级老板"
            return CostDecision(
                False,
                "BUDGET_APPROVAL_REQUIRED",
                reason,
                action="require_approval",
                approver=approver,
                requires_approval=True,
                auto_action=False,
                details={
                    **details,
                    "approval_reason": "bot_daily_over_threshold",
                    "self_approval_blocked": blocked,
                },
            )
        return CostDecision(
            True,
            "BUDGET_ALLOWED",
            f"单日预计 ¥{global_spend:.2f}、单 bot ¥{bot_spend:.2f}，在自主额度内",
            details=details,
        )

    # ---------------------------------------------------- sensitive actions
    def check_sensitive_action(self, action: str) -> CostDecision:
        normalized = re.sub(r"[\s-]+", "_", str(action or "").strip().lower())
        key_actions = {"new_key", "create_key", "add_key", "rotate_key", "api_key", "apikey"}
        recharge_actions = {"recharge", "top_up", "topup", "deposit", "payment"}
        if normalized in key_actions:
            return CostDecision(
                False,
                "OWNER_SIGNOFF_REQUIRED",
                "新增密钥必须老板本人签字；代码不自动创建或启用密钥",
                action="owner_signoff",
                approver="owner",
                requires_approval=True,
                auto_action=False,
                details={"sensitive_action": normalized},
            )
        if normalized in recharge_actions:
            return CostDecision(
                False,
                "OWNER_SIGNOFF_REQUIRED",
                "充值必须老板本人签字；代码不自动扣款或充值",
                action="owner_signoff",
                approver="owner",
                requires_approval=True,
                auto_action=False,
                details={"sensitive_action": normalized},
            )
        return CostDecision(
            True,
            "NO_SENSITIVE_ACTION",
            f"{action or '-'} 不属于新增密钥/充值，无需老板签字",
            details={"sensitive_action": normalized},
        )


class RoundGuard:
    """单回合步数计数器；运行时每执行一步就调用 ``next_step()``。"""

    def __init__(self, policy: CostControl, *, turn_id: str = "") -> None:
        self._policy = policy
        self._turn_id = str(turn_id or "")
        self._step = 0

    @property
    def step(self) -> int:
        return self._step

    def next_step(self) -> CostDecision:
        self._step += 1
        return self._policy.check_step(self._step, turn_id=self._turn_id)


def event_for_decision(kind: str, decision: CostDecision, **extra: Any) -> dict[str, Any]:
    """把判定转成事件 payload；调用方负责写入 events 表。"""
    payload = {
        "kind": kind,
        "code": decision.code,
        "reason": decision.reason,
        "allowed": decision.allowed,
        "action": decision.action,
        "approver": decision.approver,
        "auto_action": decision.auto_action,
    }
    payload.update(decision.details)
    payload.update(extra)
    return payload
