# 成本管控代码约束 · 交付证据（backend）

- 日期：2026-11-24
- 分支：`fix/cost-control-20261124`（独立 worktree `D:\Chatbot\worktrees\cost-control`）
- 提交：`fix/cost-control-20261124` 分支 head（未 push、未合并 main）
- 生产：`D:\Chatbot\app`、8787、`D:\Chatbot\data` 未改；staging 侧车独立端口 18789。
- 范围：五类约束的配置、单测、可验证拦截接口；不充值、不新增密钥、不删数据、不执行裁员。

## 结论

五类约束都已配置化并有单测：

| 类别 | 代码落点 | 结果 |
|---|---|---|
| 上下文 >400k | `src/ccp/cost_control.py:410` / `:300`；`src/ccp/services/autoreply.py:907`、`:1368` | 超限先压缩；压缩失败抛 `CONTEXT_COMPRESSION_FAILED` 并写 `cost.context.compression_failed` |
| 单回合 120 步 | `src/ccp/cost_control.py:465`、`RoundGuard:700` | 第 121 步抛 `STEP_LIMIT_EXCEEDED`（HTTP 429） |
| bot 互派 1 层 | `src/ccp/cost_control.py:487` | depth≥2 抛 `DELEGATION_DEPTH_EXCEEDED`，`auto_reassign=false` |
| v4-pro 白名单 | `src/ccp/cost_control.py:533`；`autoreply.py:854`、`:842`/`:852` | 非白名单降级 `deepseek-flash` 并写 `cost.model.downgraded` |
| 预算/敏感动作 | `src/ccp/cost_control.py:585`、`:666` | ¥100/¥200/月 90%/单 bot ¥30 分级；新增 key/充值 `auto_action=false` |

配置入口：`src/ccp/config.py:109-119`（默认值）与 `:199-214`（env）；样例 `config/cost_control.env.example`。staging 的 `config/ccp.env` 已追加同值配置。

可验证接口：`src/ccp/api/cost_app.py`，默认 `127.0.0.1:18789`，端点见 `docs/ops/cost-control-code-2026-11-24.md`。

## 测试命令与结果

在独立 worktree：

```powershell
$env:PYTHONPATH="D:\Chatbot\worktrees\cost-control\src;D:\Chatbot\staging\scripts"
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest `
  tests\test_cost_control.py tests\test_cost_control_api.py tests\test_autoreply_cost_control.py `
  -q --basetemp="D:\Chatbot\worktrees\cost-control\.pytest_tmp" `
  -p qa_pytest_wintmp -p no:cacheprovider
```

结果：`47 passed in 0.52s`（`pytest-cost-control.txt`）。

回归：

- `tests/test_autoreply_web.py`：`31 passed`（`pytest-autoreply-existing.txt`）。
- `tests/test_core.py tests/test_console_api.py`：`13 passed`（`pytest-core-console.txt`）。
- 全量（排除与本改动无关的 AC-19 生产零变更快照断言）：`286 passed, 18 skipped, 1 deselected`（`pytest-full-excluding-ac19.txt`）。
- 全量含 AC-19：`286 passed, 1 failed, 18 skipped`；失败是 `test_ac19_production_zero_change`，比较的是**当前生产** app HEAD/PID/DB 与 2026-11-23 基线，和本分支代码无关（`pytest-full.txt`）。

在 staging 树（`D:\Chatbot\staging`）：

```powershell
cd D:\Chatbot\staging
$env:PYTHONPATH="D:\Chatbot\staging\src;D:\Chatbot\staging\scripts"
.\.venv\Scripts\python.exe -m pytest `
  tests\test_cost_control.py tests\test_cost_control_api.py tests\test_autoreply_cost_control.py tests\test_autoreply_web.py `
  -q --basetemp="D:\Chatbot\staging\.cost-pytest-tmp" -p qa_pytest_wintmp -p no:cacheprovider
```

结果：`78 passed in 1.22s`（`staging-pytest.txt`）。

- `tests/test_core.py tests/test_console_api.py`：`14 passed`（`staging-core-console.txt`）。

## 真实侧车冒烟

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe scripts\cost_control_smoke_http.py
```

结果：`"ok": true`，health 返回 `version=1.4.0`、`enabled=true`；context 413、step 429、delegation 409、v4-pro 降级 `deepseek-flash`、预算三档、敏感动作 `auto_action=false` 全部通过（`staging-smoke-http.txt`）。

进程内冒烟：`python scripts/cost_control_smoke.py`，8 组 case 全过（`smoke-local.txt`）。

## 边界 / 未验证

1. **已真正接到出站调用**：`AutoReply` 的模型白名单降级、上下文预检/压缩；每次模型调用前执行，事件写 `events`。
2. **只提供拦截接口、未接运行时循环**：单回合 120 步、bot 互派深度。本仓库没有通用 Agent 多步工具循环，也没有 `coordinate_bots` 执行器；`RoundGuard`/`check_delegation` 可被运行时或侧车调用，但未在 MengBot 运行时强制生效。
3. **预算只做判定**：需要调用方传预计花费；本仓库没有真实账单/成本表，不能宣称已按账单扣减。
4. **不实现自动动作**：新增密钥/充值只返回 `OWNER_SIGNOFF_REQUIRED` 且 `auto_action=false`。
5. **月预算假设**：`CCP_MONTHLY_BUDGET_CNY=3000` 是“日预算 ×30”的显式假设；CFO 正式月预算出来后只改配置。

## 生产零改动证据

- `production-snapshot.json`：检查时间 2026-11-24T20:31:53；`D:\Chatbot\app` 最后写入 16:33:37（早于本任务开始 19:50），15228 个文件；8787 仍是原进程 PID 22776 / chatbot-ccp，启动于 16:30:36。
- 本任务只写 `D:\Chatbot\worktrees\cost-control` 与 `D:\Chatbot\staging`；未向 `D:\Chatbot\app`、`D:\Chatbot\data`、8787 写任何文件或发任何请求。

## 回滚

- 代码：`git revert <commit>`；或删除 `src/ccp/cost_control.py`、`src/ccp/api/cost_app.py`，回退 `config.py` / `autoreply.py` 两处接入。
- 配置：删除 `staging/config/ccp.env` 的 `CCP_COST_*` / `CCP_CTX_*` / `CCP_MAX_*` / `CCP_PRO_*` / `CCP_*_CNY` 行，重启 staging。
- 侧车：停 18789 进程即可，8788 不依赖它。
- DB：无迁移、无写入。

## 证据口径更正（阿策复核，2026-11-24 21:20）

1. **文件名与内容不符**：`qa\pytest-staging-78.txt` 文件名写 78，内容实为 `86 passed in 1.35s`。现场复跑（staging 树）：同 4 文件 **86 passed**；加 `test_cost_control_ledger.py` 5 文件 **97 passed**；4 个纯成本文件 **66 passed**。78 只属于 c55522e 时点，不能用于 564bb42 及之后的树。
2. **侧车版本号来源**：health 的 `version=1.4.0` 来自 staging 未提交改动（`src/ccp/__init__.py` 由 `1.2.3` 改为 `1.4.0`）；c55522e worktree 自身是 `1.2.3`。该冒烟属 staging 混合树证据，不代表 c55522e 树。
3. **staging 未跟踪副本**：与 564bb42 逐字节一致（SHA256 前 12 位：`cost_control.py` 318321B91337、`cost_control_runtime.py` 7B7B6E117DD3、`services/autoreply.py` D6F6808E02EC）。8788 当前无监听（2026-11-24 21:20 核）；一旦启动即加载返工码，返工验收前不得视为已部署。
