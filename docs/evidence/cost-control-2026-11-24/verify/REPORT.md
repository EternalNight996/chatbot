# 成本管控五类约束 · QA 独立复核报告

- 复核人：阿验（QA）
- 时间：2026-11-24 21:20（Asia/Shanghai），早于 11-27 18:00 截止
- 被测：`D:\Chatbot\worktrees\cost-control` @ `564bb42b1736b5e97500904014c5c94a4fb51332`
  （分支 `fix/cost-control-20261124`，未 push、未合并）
- staging 镜像：`D:\Chatbot\staging` 同名文件 SHA256 逐字节一致；staging HEAD `4b24ccb`
- 环境：Windows / Python 3.13.14；侧车临时跑在 `127.0.0.1:18791`，验完已关
- 边界：只动 staging 与 worktree；生产 8787 / app / data 零改动；未充值、未新增密钥、未删数据

## 一、结论

**成本管控五类约束本轮不判放行（运行时口径）：策略与接口 5/5 正确，但只有 3/5 真正接到运行时。**

- #1 上下文压缩、#4 v4-pro 降级、#5 预算闸门已接进 `AutoReply` 出站链路。
- #2 第 121 步、#3 互派 depth=2 **只有库函数和侧车 API，全仓库没有调用点**；实现者自己的模块注释也写明本仓库没有多步循环/互派执行器。
- 缺口集中在“接线、合并、鉴权”，不是算法错误；算法断言 29/30 过，唯一的 FAIL 就是“运行时接线盘点”本身。

| 口径 | 结果 |
|---|---|
| 策略/接口单测（我自写断言） | **29/30 PASS**（唯一 FAIL = W-1 接线盘点） |
| HTTP 黑盒（真实侧车） | **9/9 PASS** |
| 实现者 4 个测试文件（我本机执行，worktree） | **66 passed** |
| 同一组测试跑 staging 树 | **66 passed** |
| staging 全量回归 | **327 passed / 1 failed / 18 skipped**（唯一失败 AC-19 基线过期，与成本改动无关） |

## 二、逐条判定

| # | 老板要求 | 策略层 | 运行时 | 关键读回 | 证据 |
|---|---|---|---|---|---|
| 1 | 400k tokens 强制压缩，压缩失败终止 | **PASS** | **已接线** | 400000 放行；400001 → 413 `CONTEXT_COMPRESSION_REQUIRED`；502010 → 399602（丢 102 条）并留 `cost.context.compressed`；system+末条 400010 → 压缩失败 → 413 `CONTEXT_COMPRESSION_FAILED` + `compression_failed` 事件，且发生在 `_post_chat` 之前 | `unit.txt` C1-a..g |
| 2 | 第 121 步被拒并返回明确原因 | **PASS** | **未接线** | 121 → 429 `STEP_LIMIT_EXCEEDED`，消息“单回合最多 120 步；第 121 步已拒绝”；`RoundGuard` 第 121 次抛错。但 `src` 内除策略/侧车外无 `check_step`/`RoundGuard` 调用点 | `unit.txt` C2-a..c、W-1 |
| 3 | bot 互派 depth=2 被拒 | **PASS** | **未接线** | 409 `DELEGATION_DEPTH_EXCEEDED`，消息“bot 互派最多 1 层；depth=2 已拒绝（a -> c）”，`auto_reassign=false`。但 `src` 内无 `check_delegation` 调用点 | `unit.txt` C3-a..b、W-1 |
| 4 | 非白名单 bot 请求 v4-pro 降级 flash 并留事件 | **PASS** | **已接线** | `bot-x` + v4-pro → 有效模型 `deepseek-flash`、`MODEL_DOWNGRADED`；运行时 `_model_for_bot` 真实返回 flash 并排队 `cost.model.downgraded`；白名单 bot 原样放行 | `unit.txt` C4-a..c |
| 5 | 99/150/250 分别自主/小梦审批/老板审批 | **PASS** | **已接线** | 99/29 → 自主；150 → `xiaomeng`；250 → `owner`；月累计 2700 → `owner`；单 bot 30.01 → `xiaomeng`；小梦自己消费 150 → 升 `owner`；402→台账 pending→批准→只放行一次→复用 409 | `unit.txt` C5-a..m；`http.txt` H-1..3、H-8 |

### 对 #2/#3 的判定说明

两条的拒绝原因、错误码、不自动改派都实现正确，但**没有消费方**：

- 模块注释（`cost_control.py:13-15`）明确：本仓库没有 Agent 多步工具循环、没有 bot 互派执行器，上下文/步数/互派/预算只是“可被运行时调用的拦截接口”。
- 静态调用矩阵（排除 `cost_control.py`、`cost_control_runtime.py`、`api/cost_app.py`）：
  - `check_step` / `RoundGuard`：**NO CALL SITE**
  - `check_delegation`：**NO CALL SITE**
  - `check_context` / `compress_messages` / `resolve_model` / `authorize_model_call`：均命中 `src/ccp/services/autoreply.py`
- 侧车 `127.0.0.1:18791` 确实能把 #2/#3 拒绝回来（H-4/H-6），但**没有任何进程启动它、也没有产品代码调用它**，它只是可被外部调用的策略 API。

因此：#2/#3 只能记“**接口就绪，未生效**”，不能记“121 步已被拦住”。

## 三、缺陷与缺口

### D1（P1）第 121 步与互派 depth=2 没有运行时闸门
- 版本：`564bb42`
- 复现：静态矩阵 `unit.txt` 的 W-1；`src/ccp/services/autoreply.py` 无 `RoundGuard` / `check_step` / `check_delegation`。
- 期望：真实回合第 121 步停止并返回可读原因；真实互派 depth=2 被拒。
- 实际：两条只在单测与侧车 HTTP 里成立；真实回合/互派路径没有调用点。
- 影响：老板令里“单回合 120 步收口、bot 互派限一层”在平台上不生效。
- 下一步（阿拓/平台侧）：在回合循环每步调 `RoundGuard.next_step()`，在派活入口调 `check_delegation()`；或明确由平台侧调用 18789 侧车并留存调用证据。

### D2（P1）“小梦审批”身份可伪造
- 版本：`564bb42`
- 复现：`POST /v1/budget/requests/{id}/decision`，body `{"decision":"approved","decided_by":"500b30a2-2a0f-45da-9f6d-4514c17cd4fa"}`，无任何凭据即成功（`http.txt` H-8 实际用了小梦的 bot id）。
- 期望：只有小梦本人/其受权控制面能批准。
- 实际：`decided_by` 是普通字符串，侧车不校验身份；任意本机进程都能冒充小梦落一条 approved 台账。
- 影响：预算闸门的“小梦批”可被绕过，台账会记录假审批人。
- 下一步：审批接口加控制面身份校验（token/角色），或只允许受信审批服务调用。

### D3（P1）两笔成本提交没有进入发版分支，staging 里是未跟踪文件
- 版本：`564bb42` / staging `4b24ccb`
- 复现：
  - `git branch --contains 564bb42` → 只有 `fix/cost-control-20261124`
  - `git merge-base --is-ancestor 564bb42 HEAD` → 非 0（不在 staging 祖先链）
  - `git ls-files src/ccp/cost_control.py ...` → 空（staging 未跟踪）
  - `sha256.txt`：worktree 与 staging 文件哈希一致，说明 staging 只是工作树拷贝
- 影响：从 `feat/v150-channel-p0` 打包/发版不会带上五类约束；staging 重启才会“碰巧”加载这些未跟踪文件。
- 下一步：把 `c55522e` + `564bb42` 合入发版分支并在报告里绑定 SHA。

### D4（P2）预算账本损坏时 fail-open，且不回填真实已花金额
- 位置：`cost_control_runtime.py` `_JsonStore._read` 捕获 `OSError/ValueError` 后返回空账本；`UsageLedger` 只记录经过本闸门的调用。
- 影响：`data/cost_usage.json` 损坏/被删会把当日/当月花费当 0，闸门重新放行；上线首日也不会知道部署前已经花了多少，不能替代供应商账单。
- 建议：损坏时 fail-closed 并告警；上线时从真实用量账回填当日/当月基线。

### D5（P2）台账只有单进程锁
- `ApprovalLedger` / `UsageLedger` 用进程内 `RLock` + JSON 文件；多进程/多实例并发会丢更新。实现者 README 已注明，8790 单实例不触发。发版前需确认 staging/生产都是单实例，或改 DB 租约。

## 四、对阿拓渠道 AC 报告的复核（另线）

- 阿拓报告的 AC-09/10/16/20 四条，与我 20:38–20:57 用独立装置跑出的结果一致，**全部 PASS，无需返工**；证据在 `docs\evidence\v1.5.0\AC-09|AC-10|AC-16|AC-20`。
- 他提到的 8790 旧实例问题，我用独立端口/临时库规避，未受影响。
- AC-19 仍红：基线停在 11-23（`ca01d3f` / PID 38252 / DB 823296B），生产已在 11-24 16:30 升到 `dc6b1da` / PID 22776 / DB 962560B；生产 `app` 工作树另有 19 行 status 差异（升级残留，非本轮造成）。是否按现状重采基线，仍待阿策拍板。

## 五、复现命令与退出码

```powershell
cd D:\Chatbot\staging\docs\evidence\cost-control-2026-11-24\verify

# 1) 策略 + 运行时钩子（29 PASS / 1 FAIL=W-1 接线盘点）  exit 1
$env:PYTHONPATH="D:\Chatbot\worktrees\cost-control\src"
D:\Chatbot\staging\.venv\Scripts\python.exe -X utf8 verify_five.py verify_five_result.json

# 2) 真实侧车 HTTP 黑盒（9/9 PASS）  exit 0
Invoke-Expression (Get-Content .\run_http.ps1 -Raw)

# 3) 实现者 4 个测试文件（66 passed）  exit 0
cd D:\Chatbot\worktrees\cost-control
$env:PYTHONPATH="D:\Chatbot\worktrees\cost-control\src;D:\Chatbot\staging\scripts"
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest `
  tests\test_cost_control.py tests\test_cost_control_api.py `
  tests\test_cost_control_ledger.py tests\test_autoreply_cost_control.py `
  -q -p qa_pytest_wintmp --basetemp=..\staging\docs\evidence\cost-control-2026-11-24\verify\.pytest-run `
  -p no:cacheprovider

# 4) staging 全量回归（327 passed / 1 failed / 18 skipped，81.41s）  exit 1
cd D:\Chatbot\staging
$env:PYTHONPATH="D:\Chatbot\staging\src;D:\Chatbot\staging\scripts"
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q -p qa_pytest_wintmp `
  --basetemp=docs\evidence\cost-control-2026-11-24\verify\.pytest-full -p no:cacheprovider
```

同一组成本测试在 staging 树再跑一遍（66 passed，exit 0）：

```powershell
cd D:\Chatbot\staging
$env:PYTHONPATH="D:\Chatbot\staging\src;D:\Chatbot\staging\scripts"
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest `
  tests\test_cost_control.py tests\test_cost_control_api.py `
  tests\test_cost_control_ledger.py tests\test_autoreply_cost_control.py `
  -q -p qa_pytest_wintmp `
  --basetemp=docs\evidence\cost-control-2026-11-24\verify\.pytest-cost-staging `
  -p no:cacheprovider
```

## 六、证据文件

| 文件 | 内容 |
|---|---|
| `verify_five.py` / `unit.txt` / `verify_five_result.json` | 我自写的 30 条策略+运行时断言 |
| `http_probe.py` / `http.txt` / `http_probe_result.json` | 真实侧车 9 条黑盒读回 |
| `run_http.ps1` / `sidecar.*.txt` | 侧车起停与日志 |
| `pytest-cost.txt` | 实现者 4 个测试文件 66 passed（worktree） |
| `pytest-cost-staging.txt` | 同一组测试在 staging 树 66 passed |
| `pytest-full-staging.txt` | staging 全量 327/1/18 与 AC-19 失败原文 |
| `sha256.txt` | worktree/staging 五个文件 SHA256 与两个 HEAD |

## 七、未验证 / 边界

- 未在真实 MengBot 平台上跑“121 步回合”或“depth=2 互派”：平台执行器不在本仓库，因此 #2/#3 只能证明接口正确，不能证明平台会拦。
- 未接真实供应商账单/充值；金额是按 token 的估算。
- 未做多进程并发台账、审批 UI、身份认证端到端。
- staging 8788 本轮未监听；未重启任何 staging 服务，侧车只在 18791 临时起停。
- 生产只读快照前后一致：PID 22776 / 启动 16:30:36 / app HEAD `dc6b1da` / `ccp.db` 962560B、mtime 16:30:37。
