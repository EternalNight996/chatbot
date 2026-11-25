# c55522e 成本管控五类约束 · QA 独立复验

- 复核人：阿验（QA）
- 时间：2026-11-24 21:30（Asia/Shanghai），早于 11-27 18:00
- 被测：`c55522e43a4111cae7bb384acece7847718ff7b4`
  `feat(cost): enforce five cost-control constraints`（分支 `fix/cost-control-20261124`）
- 复验树：临时工作树 `D:\Chatbot\.qa-tmp\cost-c55522e`（detached，跑完删除）；未动 564bb42 工作树
- 范围：**仅 c55522e**；不含 564bb42 的自批/台账返工
- 边界：只动 staging/worktree；生产 `app`/8787/`data` 零改动；不新增密钥、不充值、不删数据

## 一、结论

**c55522e 按交付范围 PASS：47/78/286 与交付口径一致；我自写的 22 条断言全过；18789 侧车 8 组冒烟全过。**

**但不能按“五类约束已在运行时全部生效”签：AutoReply 只真接了 v4-pro 降级与 >400k 压缩；120 步、互派、预算三类仍是可调用接口，未在运行时强制。**

**自批/台账返工不在 c55522e，本次未验、不签。**

## 二、测试结果

| 项 | 命令/口径 | 期望 | 实际 | 退出码 | 证据 |
|---|---|---|---:|---:|---|
| 3 个成本测试文件 | `test_cost_control.py + test_cost_control_api.py + test_autoreply_cost_control.py` | 47 | **47 passed**（0.51s） | 0 | `pytest-47.txt` |
| staging 同口径 | 上 3 文件 + `test_autoreply_web.py` | 78 | **78 passed**（1.26s） | 0 | `pytest-78.txt` |
| 全量 | `pytest -q` | 286/18 | **286 passed / 1 failed / 18 skipped**（55.13s） | 1 | `pytest-full.txt` |
| 独立探针 | 我自写 22 条（策略+运行时） | 22 | **22/22 PASS** | 0 | `probe.txt` / `probe_c55522e.json` |
| 侧车冒烟 | `scripts/cost_control_smoke_http.py`（18789） | 6 类 | **ok=true，8 组 case 全过** | 0 | `smoke-http.txt` |

全量唯一失败仍是 `test_ac19_production_zero_change`，与我上一轮、阿拓交付记录的值一致：

```
AC-19-head app HEAD dc6b1dab… / 基线 ca01d3f9…
AC-19-pid PID=22776 / 基线 38252
AC-19-db-size 962560 / 基线 823296
```

这是生产在 11-24 16:30 升到 v1.2.16 造成的基线漂移，**与 c55522e 改动无关**；不是产品回归。

### staging 78 的口径说明

78 只能在 c55522e 树上复现（47 + 31 条 `test_autoreply_web.py`）。当前 staging 树已经带着 564bb42 的返工：

- 3 个成本测试文件在 staging：**55 passed**（`pytest-staging-3.txt`）
- 加上 `test_autoreply_web.py`：**86 passed**（`pytest-staging-78.txt`）

所以“staging 78”是 c55522e 时点的口径；现在的 staging 不能再用来复现 78，否则会把 564bb42 的 8 条自批/台账测试混进来。

## 三、边界：哪些真接、哪些只是接口

| 约束 | c55522e 状态 | 证据 |
|---|---|---|
| v4-pro 白名单降级 | **AutoReply 真接** | `_llm_cfg_for` 在回复链路 789/1163 行调用；`_model_for_bot` 842/852 行走 `resolve_model`；运行时返回 `deepseek-flash`、排队 `cost.model.downgraded`（R1） |
| >400k 上下文压缩 | **AutoReply 真接** | `_prepare_context_messages` 在 1368 行、构造 payload 之前调用；502010→399602、丢 102 条并排队 `cost.context.compressed`（R2）；system+末条 400010 时抛 `CONTEXT_COMPRESSION_FAILED` 并排队失败事件（R3） |
| 单回合 120 步 | **仅策略/侧车接口** | `check_step`、`RoundGuard` 在 `src` 内除 `cost_control.py`/`api/cost_app.py` 外**无调用点**；本仓库没有 Agent 多步循环 |
| bot 互派 depth=1 | **仅策略/侧车接口** | `check_delegation` **无调用点**；本仓库没有 `coordinate_bots` 执行器 |
| 预算 ¥100/¥200/月 90%/单 bot ¥30 | **仅策略/侧车接口** | `cost_control_runtime.py` **不存在**；无 `authorize_model_call`/审批台账；侧车只有 `/v1/budget/check`，没有 `/v1/budget/authorize`；AutoReply 不调用 `check_budget` |
| 新增密钥/充值只签字 | **仅策略/侧车接口** | 返回 `OWNER_SIGNOFF_REQUIRED`、`auto_action=false`；没有任何执行器会真正创建密钥或扣款 |

### 侧车 8 组读回

| case | 读回 |
|---|---|
| health / policy | `ok=true`，`enabled=true` |
| context_boundary | 400001 → **413** `CONTEXT_COMPRESSION_REQUIRED` |
| step_120_121 | 121 → **429** `STEP_LIMIT_EXCEEDED` |
| delegation_depth_1 | depth=2 → **409** `DELEGATION_DEPTH_EXCEEDED` |
| v4pro_whitelist | 非白名单 → `deepseek-flash` |
| budget_gate | 99.99 自主 / 100 小梦 / 200.01 老板 / 月 2700 老板 |
| sensitive_actions | new_key、recharge 均 `auto_action=false` |

侧车跑完已确认 **18789 无监听**；临时台账目录由脚本自行清理。

## 四、交付口径的三处小差异（不影响五类逻辑）

1. **README 版本号**：README 写 health `version=1.4.0`，c55522e 实际返回 `1.2.3`（`src/ccp/__init__.py`）。不影响功能，但证据与说明不一致。
2. **staging 78 已不可复现**：见上，当前 staging 是 86（55+31），78 只属于 c55522e 时点。
3. **全量 286/1/18 一致**：与交付 README 完全相同，唯一失败是 AC-19 基线。

## 五、未验证 / 不签

- **自批/台账**：c55522e 没有 `cost_control_runtime.py`、没有 `ApprovalLedger`、没有 `authorize_model_call`；这部分属于阿拓另一条交付，本轮**未验、不签**。
- **运行时强制**：120 步、互派、预算三项无法在真实回合里证明“会拦”，因为本仓库没有对应执行器；只能证明接口/侧车会拒。
- **真实账单/充值**：金额是 token 估算，不是供应商账单；未做真实扣款。
- **多进程/多实例**：未验。
- **真实平台 UAT**：未接真账号、未发内容。

## 六、生产零改动

复核前后一致：PID `22776` / 启动 `2026-11-24 16:30:36` / app HEAD `dc6b1da` / `data\ccp.db` 962560B、mtime `16:30:37`；18789 已关闭。未重启 8787、未写 `app`/`data`。

## 七、复现命令

```powershell
# 临时树（跑完删除）
cd D:\Chatbot\staging
git worktree add --detach D:\Chatbot\.qa-tmp\cost-c55522e c55522e

# 47
cd D:\Chatbot\.qa-tmp\cost-c55522e
$env:PYTHONPATH="D:\Chatbot\.qa-tmp\cost-c55522e\src;D:\Chatbot\staging\scripts"
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest `
  tests\test_cost_control.py tests\test_cost_control_api.py tests\test_autoreply_cost_control.py `
  -q -p qa_pytest_wintmp --basetemp=D:\Chatbot\staging\docs\evidence\cost-control-2026-11-24\qa\.pytest-47 -p no:cacheprovider

# 78（加 autoreply_web）
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest `
  tests\test_cost_control.py tests\test_cost_control_api.py tests\test_autoreply_cost_control.py tests\test_autoreply_web.py `
  -q -p qa_pytest_wintmp --basetemp=D:\Chatbot\staging\docs\evidence\cost-control-2026-11-24\qa\.pytest-78 -p no:cacheprovider

# 全量
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q -p qa_pytest_wintmp `
  --basetemp=D:\Chatbot\staging\docs\evidence\cost-control-2026-11-24\qa\.pytest-full -p no:cacheprovider

# 独立探针
cd D:\Chatbot\staging\docs\evidence\cost-control-2026-11-24\qa
D:\Chatbot\staging\.venv\Scripts\python.exe -X utf8 probe_c55522e.py probe_c55522e.json

# 18789 侧车冒烟（脚本自行起停）
cd D:\Chatbot\.qa-tmp\cost-c55522e
D:\Chatbot\staging\.venv\Scripts\python.exe scripts\cost_control_smoke_http.py
```

## 八、证据文件

| 文件 | 内容 |
|---|---|
| `pytest-47.txt` | 3 个成本测试文件 47 passed |
| `pytest-78.txt` | 加 autoreply_web 共 78 passed（c55522e） |
| `pytest-full.txt` | 286 passed / 1 failed / 18 skipped + AC-19 原文 |
| `pytest-staging-3.txt` / `pytest-staging-78.txt` | 当前 staging 55 / 86（因带 564bb42） |
| `probe.txt` / `probe_c55522e.json` | 22 条独立断言全过 |
| `smoke-http.txt` | 18789 侧车 8 组 case 全过 + 端口关闭检查 |
