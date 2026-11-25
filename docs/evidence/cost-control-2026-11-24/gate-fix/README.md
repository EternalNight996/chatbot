# 成本闸门返工证据（gate-fix）

- 日期：2026-11-24
- 分支：`fix/cost-control-20261124`（worktree `D:\Chatbot\worktrees\cost-control`，未 push、未合并）
- 范围：只改 worktree/staging；生产 `D:\Chatbot\app`、8787、`data` 零改动；不新增密钥、不充值。

## 结论

1. **小梦自批已修**：消费 bot=小梦（`500b30a2-2a0f-45da-9f6d-4514c17cd4fa`）时，只要命中“单 bot >¥30”或“全局 ¥100–200”，`approver` 一律升为 `owner`、`allowed=false`，并在 `details.self_approval_blocked=true`。普通 bot 仍按原档位走小梦审批。
2. **审批台账已落**：`requires_approval=true` 时写 `cost_approvals.json`，字段含 `bot_id`、`projected_global_cny`、`projected_bot_cny`、`projected_month_cny`、`level`、`approver`、`requested_at`、`decision`、`decided_at`、`decided_by`；另有 `request_id`、`reason`、`turn_id`、`model`、`consumed_at`。
3. **运行时已拦截**：`AutoReply` 每次 `_post_chat` 前都走 `BudgetGate.authorize_model_call`；pending/拒绝没有批准记录时直接抛 `BUDGET_APPROVAL_REQUIRED`，HTTP 请求 0 次。批准记录只能消费一次，一次批准放行一次模型调用。审批接口还拒绝 `decided_by == bot_id`（`self_approval_forbidden`），防止消费 bot 自己批自己。
4. **只读回查**：侧车提供 `GET /v1/budget/requests`、`GET /v1/budget/requests/{id}`、`GET /v1/budget/usage`；决策用 `POST /v1/budget/requests/{id}/decision`。

## 自批复现与修复

修复前：
- `check_budget(bot_id=XIAOMENG, global=50, bot=30.01)` → `approver=xiaomeng`。
- `check_budget(bot_id=XIAOMENG, global=150, bot=10)` → `approver=xiaomeng`。

修复后单测断言：
- `test_xiaomeng_over_30_is_escalated_to_owner_not_self` → `approver=owner`、`level=bot_daily_over_threshold`、`self_approval_blocked=true`。
- `test_xiaomeng_in_100_to_200_is_escalated_to_owner` → `approver=owner`、`level=daily_100_200`。
- `test_xiaomeng_under_limits_stays_autonomous` → 额度内仍自主。
- `test_bot_cannot_decide_its_own_request` / HTTP `409 self_approval_forbidden` → 消费 bot 不能用自己的 id 审批自己的请求。

台账样例：`ledger-sample.json` 含两条 pending 记录——小梦 bot 预计 ¥30.02（`bot_daily_over_threshold`）与 global ¥150.01、小梦 bot ¥10.01（`daily_100_200`），两条 `approver` 都是 `owner`，且包含全部必需字段。

## 运行时链路

`AutoReply._post_chat_gated`：

1. 按当前消息 + `max_tokens` 估算本次花费（`CCP_INPUT_PRICE_PER_1K_CNY` / `CCP_OUTPUT_PRICE_PER_1K_CNY`，默认 0.001/0.002，仅闸门估算，不是账单）。
2. `BudgetGate.authorize_model_call` 先查该 bot 已批准未消费记录；有则消费并放行。
3. 没有批准记录时，用 `UsageLedger` 的当天/当月累计 + 本次估算调用 `check_budget`。
4. 超限 → 写 pending 台账并抛 `BUDGET_APPROVAL_REQUIRED`；`_post_chat` 不会被调用。
5. 放行 → 调 `_post_chat`；成功后按 `usage` 实际 token 记一笔估算花费；无 usage 时记预估值。

批准后重试：下一次 `_post_chat_gated` 会消费已批准记录，放行一次；再次调用必须重新审批。

## 测试与结果

新增/修改测试：

```powershell
$env:PYTHONPATH="D:\Chatbot\worktrees\cost-control\src;D:\Chatbot\staging\scripts"
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest `
  tests\test_cost_control.py tests\test_cost_control_api.py `
  tests\test_cost_control_ledger.py tests\test_autoreply_cost_control.py `
  -q --basetemp="D:\Chatbot\worktrees\cost-control\.pytest_tmp" `
  -p qa_pytest_wintmp -p no:cacheprovider
```

结果：`66 passed`（`pytest-gate.txt`）。

加原有 autoreply 回归：`97 passed`（`pytest-gate-all.txt`）。
`test_core.py + test_console_api.py`：`13 passed`（`pytest-core-console.txt`）。
全量排除渠道验收 harness：`304 passed`（`pytest-full.txt`）。
全量含渠道验收：`305 passed, 4 failed, 14 skipped`；4 个失败均为 `test_channel_accept.py` 缺 `config/channel.env` 的 collector/publisher token 或 8790 服务未起，与本改动无关（`pytest-full-with-channel.txt`）。

在 staging 树（`D:\Chatbot\staging`）复跑：`97 passed in 1.57s`（`staging-pytest.txt`）；`test_core + test_console_api` `14 passed`（`staging-core-console.txt`）；真实侧车冒烟 `"ok": true`、`version=1.4.0`（`staging-smoke-http.txt`）。

关键运行时断言：
- `test_runtime_turn_over_limit_makes_zero_model_calls`：超限回合 `_post_chat` 调用计数 `0`。
- `test_runtime_turn_after_denial_makes_zero_model_calls`：拒绝后仍 `0` 次。
- `test_runtime_turn_after_approval_calls_model`：批准后 `_post_chat` 调用 `1` 次。

HTTP 冒烟（真实 18789 侧车进程，临时台账目录）：

```powershell
cd D:\Chatbot\worktrees\cost-control
D:\Chatbot\staging\.venv\Scripts\python.exe scripts\cost_control_smoke_http.py
```

结果：`"ok": true`；新增 `budget_approval_ledger`、`xiaomeng_no_self_approval`、`budget_denied_stays_blocked` 三组 case 全过（`smoke-http.txt`）。

## 边界 / 未验证

- 台账是 JSON 文件，跨进程写只做了单进程锁；staging 单实例足够，多进程高频写需换 SQLite/DB（未做）。
- 金额按 token 估算，不替代供应商账单；真实扣费以账单为准。
- 小梦自批修复只覆盖“小梦作为消费 bot”的现有审批人；若未来新增审批 bot，需扩展 `_safe_approver` 的通用自批判断。
- 4 个 `test_channel_accept.py` 失败是工作区缺 8790 服务/token，未在本返工中修。
- 未接真实账号、未调用生产模型、未充值。

## 生产零改动

`production-snapshot.json`：检查时 `D:\Chatbot\app` 最后写入仍为 2026-11-24 16:33:37（早于本任务），8787 仍是 PID 22776 / `chatbot-ccp`，启动于 16:30:36。

## 回滚

- `git revert <commit>`；或回退 `cost_control.py`、`cost_control_runtime.py`、`cost_app.py`、`autoreply.py`、`config.py`，删除新增测试/smoke。
- 清掉 `data/cost_approvals.json`、`data/cost_usage.json` 即清台账；不影响 DB。
- 侧车停 18789；生产无需回滚。
