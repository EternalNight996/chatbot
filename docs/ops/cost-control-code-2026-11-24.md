# 成本管控代码约束（chatbot 开发组，2026-11-24）

- 来源：老板 2026-11-24 19:43 成本管控令；阿策 20:20 四人人版编制通知。
- 分支：`fix/cost-control-20261124`（独立 worktree，未 push、未合并）。
- 范围：只改 staging；生产 `D:\Chatbot\app`、8787 控制面、`D:\Chatbot\data` 零改动。
- 证据：`docs/evidence/cost-control-2026-11-24/backend/`。

## 1. 五类约束与代码落点

| 约束 | 配置 | 落点 | 错误码 |
|---|---|---|---|
| 上下文 >400k 强制压缩 | `CCP_CTX_MAX_TOKENS=400000` | `src/ccp/cost_control.py` 的 `check_context` / `compress_messages`；`AutoReply._prepare_context_messages` 在出站前调用 | `CONTEXT_COMPRESSION_REQUIRED` / `CONTEXT_COMPRESSION_FAILED` |
| 单回合 120 步 | `CCP_MAX_STEPS_PER_TURN=120` | `CostControl.check_step` + `RoundGuard.next_step()` | `STEP_LIMIT_EXCEEDED` |
| bot 互派 1 层 | `CCP_MAX_DELEGATION_DEPTH=1` | `CostControl.check_delegation`；`auto_reassign=false` | `DELEGATION_DEPTH_EXCEEDED` |
| v4-pro 白名单 | `CCP_PRO_MODEL` / `CCP_FALLBACK_MODEL` / `CCP_PRO_WHITELIST` | `AutoReply._model_for_bot` 在每次出站模型调用前降级并记事件 | `MODEL_DOWNGRADED`（事件） |
| 预算闸门 | `CCP_DAILY_BUDGET_CNY=100` / `CCP_BOT_DAILY_BUDGET_CNY=30` / `CCP_APPROVAL_THRESHOLD_CNY=100` / `CCP_OWNER_THRESHOLD_CNY=200` / `CCP_MONTHLY_BUDGET_CNY=3000` / `CCP_MONTHLY_OWNER_RATIO=0.9` | `CostControl.check_budget`；新增密钥/充值 `check_sensitive_action` | `BUDGET_APPROVAL_REQUIRED` / `OWNER_SIGNOFF_REQUIRED` |

`Settings` 新增 `cost_*` 字段，全部从 `CCP_*` env 读取，默认值就是管控令数值。样例见 `config/cost_control.env.example`。

## 2. 预算判定顺序

调用方传入“本次调用后”的预计值：`projected_global_cny`、`projected_bot_cny`、`projected_month_cny`。

1. 月累计 ≥ 月预算 × 90% → 老板审批（`approver=owner`）。
2. 单日 > ¥200 → 老板审批。
3. 单日 ≥ ¥100 且 ≤ ¥200 → 小梦审批。
4. 单 bot > ¥30/天 → 小梦审批（未在管控令里指定审批人，取“小梦批 100–200”同一审批层）。
5. 其余 → bot 自主。

`allowed=false` 表示“不能自主执行”，不是“系统故障”；调用方应把 `approver`、`code`、`reason` 原样返回并进入审批队列。`auto_action=false` 表示新增密钥/充值永远不自动执行。

**自批禁止**：消费 bot 为小梦（`500b30a2-2a0f-45da-9f6d-4514c17cd4fa`）时，命中“单 bot >¥30”或“全局 ¥100–200”不再返回 `approver=xiaomeng`，一律升为 `owner`，并带 `details.self_approval_blocked=true`。

> 月预算默认取 ¥3,000（按日预算 ¥100 × 30 天），这是代码侧为了落实“月累计 90%”做的显式假设；CFO 给出正式月预算后只改 `CCP_MONTHLY_BUDGET_CNY`，不改代码。

### 2.1 审批台账与运行时拦截

`src/ccp/cost_control_runtime.py`：

- `ApprovalLedger` 写 `data/cost_approvals.json`，必需字段：`bot_id`、`projected_global_cny`、`projected_bot_cny`、`projected_month_cny`、`level`、`approver`、`requested_at`、`decision`、`decided_at`、`decided_by`；另有 `request_id`、`reason`、`turn_id`、`model`、`consumed_at`。
- `UsageLedger` 写 `data/cost_usage.json`，按天/月累计估算花费。
- `BudgetGate.authorize_model_call`：有已批准未消费记录 → 消费并放行一次；否则用累计 + 本次估算判定；超限 → 落 pending 并抛 `BUDGET_APPROVAL_REQUIRED`，不发起模型调用。
- `AutoReply._post_chat_gated`：每次 `_post_chat` 前调用上面的闸门；pending/拒绝时 HTTP 请求 0 次；成功后按 `usage` 记估算花费。

侧车新增：

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/v1/budget/authorize` | 运行时预检；pending 返回 402 + `request_id` |
| GET | `/v1/budget/requests` | 只读列表（`bot_id`/`decision`/`limit`） |
| GET | `/v1/budget/requests/{id}` | 只读单条 |
| POST | `/v1/budget/requests/{id}/decision` | `approved`/`denied` + `decided_by` |
| GET | `/v1/budget/usage?bot_id=` | 当天/当月累计 |
| POST | `/v1/budget/spend` | staging 测试辅助，手工记一笔估算花费 |

金额按 token 估算（`CCP_INPUT_PRICE_PER_1K_CNY` / `CCP_OUTPUT_PRICE_PER_1K_CNY`），不是供应商账单。

## 3. 可验证拦截接口（侧车）

`src/ccp/api/cost_app.py`，默认 `127.0.0.1:18789`，只允许回环访问：

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/health` | 存活与开关 |
| GET | `/v1/policy` | 当前五类约束快照 |
| POST | `/v1/context/check` | `{tokens, compressed_tokens?}`；超限且未压缩 413 |
| POST | `/v1/steps/check` | `{step, turn_id?}`；第 121 步 429 |
| POST | `/v1/delegation/check` | `{depth, parent_bot_id?, child_bot_id?}`；depth≥2 409 |
| POST | `/v1/model/resolve` | `{bot_id, requested_model}`；非白名单 v4-pro 返回降级模型 |
| POST | `/v1/budget/check` | `{projected_global_cny, projected_bot_cny, projected_month_cny?}` |
| POST | `/v1/sensitive-action/check` | `{action}`；新增密钥/充值 owner 签字、`auto_action=false` |

启动：

```powershell
$env:PYTHONPATH = "D:\Chatbot\staging\src"
$env:CCP_COST_PORT = "18789"
D:\Chatbot\staging\.venv\Scripts\python.exe -m ccp.api.cost_app
```

## 4. 边界（未验证项必须写明）

本仓库是 chatbot 控制面，不是 MengBot Agent 运行时：

- **已真正接到出站调用**：`AutoReply` 的模型白名单降级、上下文预检/压缩。每次模型调用前执行，降级/压缩/失败都写 `events`。
- **只提供拦截接口、未接运行时循环**：单回合 120 步、bot 互派深度。本仓库没有通用 Agent 多步工具循环，也没有 `coordinate_bots` 执行器；`RoundGuard` 与 `check_delegation` 已可被运行时直接调用，侧车也可远程调用，但没有在 MengBot 运行时里强制生效。
- **只提供判定、未接计费**：预算闸门需要调用方传入预计花费；本仓库没有真实账单/成本表，不能把判定说成“已经按账单扣减”。
- **没有自动动作**：新增密钥、充值只返回 `OWNER_SIGNOFF_REQUIRED` 且 `auto_action=false`，不调用任何支付/密钥 API。

## 5. 回滚

- 代码：`git revert <commit>`，或删除新增文件 `src/ccp/cost_control.py`、`src/ccp/api/cost_app.py`，并回退 `config.py` / `autoreply.py` 两处接入。
- 配置：删除 `config/ccp.env` 里的 `CCP_COST_*` / `CCP_CTX_*` / `CCP_MAX_*` / `CCP_PRO_*` / `CCP_*_CNY` 行，重启 staging 即回默认；不涉及 DB 迁移。
- 侧车：停 18789 进程即可，主控制面 8788 不依赖它。
- 生产：未改任何文件/进程/数据，无需回滚。
