# v1.5.0 渠道 P0 · 剩余 14 条 AC 待办

> 日期：2026-11-23 18:20（UTC+8）
> 范围：`D:\Chatbot\staging`，`127.0.0.1:8790`，假适配器；不接真实账号、不发布、不花钱。
> 状态口径：本文件是**待办与下次验证方案**，不是验收结果。`docs/evidence/v1.5.0/STATUS.md` 本轮**不动**；未执行的 14 条仍写“未执行”，不得写成 PASS。
> 已 PASS（不在本表）：AC-01、AC-02、AC-03、AC-04、AC-06、AC-19、SMOKE 14/14。
> 剩余 14 条：**AC-05、AC-07 ~ AC-18、AC-20**。

## 0. 本轮边界（先说清楚）

| 做了 | 没做 |
|---|---|
| 8790 补 6 条 dispatch 写接口：create / approve / execute / cancel / retry / rollback | 不跑 `channel_accept.py` 的 14 条 AC |
| `dispatch.js` 批准按钮接 POST approve（hash 匹配 + approver token 后提交） | 不改 `STATUS.md`，不写 AC PASS |
| 启动自检 + 最小 curl：建任务 → 待批 → 批准 → 执行 → 读回 | 不接真实平台、不发真实内容、不产生费用 |
| 本文件：14 条缺口、依赖人、下次命令、顺序 | 不碰 8787/8788、不碰 `D:\Chatbot\app`、不改生产 `ccp.db` |

> 本轮自检只证明“接口能通”，**不能**替代任何一条 AC；AC 判定仍以 `scripts/channel_accept.py --ac NN` 的 `checks.json` 为准。

## 1. 总表（按下次执行顺序）

| 顺序 | AC | 名称 | 当前缺口归类 | 依赖人 | 预计 | 下次验证入口 |
|---:|---|---|---|---|---:|---|
| 1 | AC-05 | 审批绑定内容 hash | 缺测试装置（改 artifact 后执行）；execute 接口本轮已补 | 阿验 | 0.5h | `--ac 05` |
| 2 | AC-14 | 回滚 | 缺测试装置（成功发布→rollback→回读 404） | 阿验 | 0.5h | `--ac 14` |
| 3 | AC-07 | 假发布成功 + 回读 | 缺测试装置（fake publish/readback/artifact 断言） | 阿验 | 0.5h | `--ac 07` |
| 4 | AC-12 | 审计哈希链 | 缺测试装置（≥10 条审计 + 三种篡改） | 阿验 | 0.5h | `--ac 12` |
| 5 | AC-11 | 非法状态转移 | 缺测试装置（内部 `transition` 入口） | 阿验 | 0.5h | `--ac 11` |
| 6 | AC-13 | 配额 | 缺测试装置（预置日限 3，建第 4 条） | 阿验 | 0.5h | `--ac 13` |
| 7 | AC-08 | 429 退避重试 | 缺测试装置（429 注入 + attempts/退避断言） | 阿验 | 1h | `--ac 08` |
| 8 | AC-10 | 账号隔离 | 缺测试装置；执行日志未稳定带 `account_id`（后端小补） | 阿拓 / 阿验 | 1h | `--ac 10` |
| 9 | AC-15 | 调度页交互 | 缺测试装置（浏览器截图 + console 断言）；页面写接口本轮已补 | 阿构 / 阿验 | 1.5h | `--ac 15` |
| 10 | AC-17 | 采集无 PII 泄漏 | 缺测试装置（造含 PII 样例 + 日志扫描） | 阿验 | 0.5h | `--ac 17` |
| 11 | AC-20 | 并发不重发 | 缺后端 per-account 串行；缺并发测试装置 | 阿拓 / 阿验 | 2h | `--ac 20` |
| 12 | AC-09 | 验证码转人工 | 缺 fake 能力（截图 artifact 只有占位 txt）；环境开关口径不一致 | 阿拓 / 阿验 | 2h | `--ac 09` |
| 13 | AC-16 | LLM 失败不发布 | 缺 fake 能力 + 缺 `generate_content` 失败语义（未知步骤当前默认成功） | 阿拓 / 阿验 | 3h | `--ac 16` |
| 14 | AC-18 | 全量回归 | 缺最终全量运行（必须等 1–13 全绿后） | 阿验 | 1h | `pytest` + `--smoke` + `--ac all` |

**总计约 12.5 人时**；按 1 个工作日排，AC-18 放最后，不插队。

## 2. 所有项的共同前置

```powershell
cd D:\Chatbot\staging

# 只起 8790；token 自动从 config\channel.env 读（绝不打印明文）
.venv\Scripts\python.exe -m ccp.channel.mcp_server --port 8790 --db data\channel.db

# 另一个窗口：健康检查（应 200，db_ok=true，tools=28，tokens 三把 configured=true）
curl.exe -s http://127.0.0.1:8790/healthz
```

前置不成立就不跑 AC：8790 未起、`config\channel.env` 缺 token、`data\channel.db` 不是 8 表，均记“未执行”，不记 FAIL/PASS。

> 2026-11-23 18:26 复核：`config\channel.env` 三把 token **已配置**（仅 gitignored 本地文件），8790 实测 `tokens_configured=3`，全 401 的阻塞已解除。token 值仍不入库、不贴聊天、不进证据。

证据规则（沿用 `P0-EXECUTION.md` §10）：每个 AC 一个 `run-YYYYMMDD-HHMMSS/`，必含 `command.txt`、`stdout.txt`、`exit_code.txt`，接口类加 JSON、页面类加 PNG；失败也留证据，不覆盖。

## 3. 逐条缺口与下次验证

### AC-05 审批绑定内容 hash

- **缺口**：`execute` 写接口本轮已补；还缺“批准 hash A → 把 artifact 改成 B → 执行”的测试装置。当前 `_execute_with_token` 已实现 `content_sha256` 与 artifact 实际 sha 的比对，`approval_mismatch` 走 409。
- **依赖**：阿验（用例）；阿拓（execute 接口，本轮）。
- **下次命令**：

```powershell
.venv\Scripts\python.exe scripts\channel_accept.py --ac 05 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：HTTP 409，`code=approval_mismatch`；`/_fake/calls` 的 publish 增量 0；任务仍 `waiting_approval`；`channel_approvals` 有批准记录但 token 未 used。
- **证据**：`docs/evidence/v1.5.0/AC-05/`。

### AC-14 回滚

- **缺口**：`dispatch.rollback` 与 fake `delete/readback` 已实现；缺“成功发布→rollback→fake 回读 404”的用例，以及 rollback 后审计断言。
- **依赖**：阿验。
- **下次命令**：

```powershell
.venv\Scripts\python.exe scripts\channel_accept.py --ac 14 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：`state=rolled_back`；`readback.gone=true`；审计含 `human.rollback`；fake delete 调用 1 次。
- **证据**：`docs/evidence/v1.5.0/AC-14/`。

### AC-07 假发布成功 + 回读

- **缺口**：fake publish/readback/emit_artifact 已实现；缺少“readback 必须来自 fake 作品列表、share_url 能被 `douyin.get_work` 读到、sha256 与内容一致”的完整断言。
- **依赖**：阿验。
- **下次命令**：

```powershell
.venv\Scripts\python.exe scripts\channel_accept.py --ac 07 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：`state=succeeded`；`readback.work_id` 非空；`artifacts` 含 readback；artifact sha256 与文件重算一致；`douyin.get_work` 返回同一 work。
- **证据**：`docs/evidence/v1.5.0/AC-07/`。

### AC-12 审计哈希链

- **缺口**：`python -m ccp.channel.audit --verify` 已实现；缺“≥10 条审计 + 三种篡改（prev_hash 断链/内容篡改/删行）”的用例。
- **依赖**：阿验。
- **下次命令**：

```powershell
# 首次：应 OK n entries、退出码 0
.venv\Scripts\python.exe -m ccp.channel.audit --verify --db data\channel.db

# 用例内复制 DB 后分别篡改，再 --verify；每次应 FAIL at id=<id>、退出码 1
.venv\Scripts\python.exe scripts\channel_accept.py --ac 12 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：首次 `OK n entries`；三种篡改均 `FAIL at id=...` 且退出码 1；原库不被测试污染。
- **证据**：`docs/evidence/v1.5.0/AC-12/`。

### AC-11 非法状态转移

- **缺口**：`ChannelStore.transition` 已对非法迁移写审计并抛 `InvalidTransition`；缺用例（PRD 写“`set_state(running)`”，代码实际入口是 `transition(task_id, "running", event=...)`）。
- **依赖**：阿验。
- **下次命令**：

```powershell
.venv\Scripts\python.exe scripts\channel_accept.py --ac 11 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：已 `succeeded` 任务直接迁 `running` → `invalid_transition`；DB 状态仍 `succeeded`；`channel_audit` 有 `result_code=invalid_transition` 的拒绝记录。
- **证据**：`docs/evidence/v1.5.0/AC-11/`。

### AC-13 配额

- **缺口**：配额消费与 `wait_reason=quota`/`next_retry_at=次日 00:05` 已实现；缺“预置日限 3、同日建第 4 条”的用例。
- **依赖**：阿验。
- **下次命令**：

```powershell
.venv\Scripts\python.exe scripts\channel_accept.py --ac 13 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：第 4 条执行后任务 `queued`、`wait_reason=quota`、`next_retry_at` 为次日 00:05（毫秒）；fake publish 增量 0。
- **证据**：`docs/evidence/v1.5.0/AC-13/`。

### AC-08 429 退避重试

- **缺口**：fake `CCP_FAKE_429_TIMES` 与 `_execute_publish` 三次尝试已实现；缺独立实例与 `attempts=3`、退避 2s/4s（测试加速）、平台调用 3 次/发布 1 次的断言。
- **依赖**：阿验。
- **下次命令**（必须重启 8790 注入环境，不另开端口）：

```powershell
# 停掉干净 8790 后，在启动窗口设置；验证完 Remove-Item Env: 再重启干净实例
$env:CCP_FAKE_429_TIMES = "2"
$env:CCP_CHANNEL_RETRY_BASE_MS = "50"
.venv\Scripts\python.exe -m ccp.channel.mcp_server --port 8790 --db data\channel.db

# 另一个窗口
.venv\Scripts\python.exe scripts\channel_accept.py --ac 08 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：最终 `succeeded`；`attempts=3`；publish 实际成功 1 次、429 2 次；审计有 `task.retry` 两条。
- **证据**：`docs/evidence/v1.5.0/AC-08/`。

### AC-10 账号隔离

- **缺口**：两账号并发用例未写；执行路径的日志目前未稳定输出 `account_id`（`channel.log` 主要只有启动/鉴权行），需后端补一行结构化执行日志或改用审计 detail 证明归属。
- **依赖**：阿拓（日志字段）、阿验（并发用例）。
- **下次命令**：

```powershell
.venv\Scripts\python.exe scripts\channel_accept.py --ac 10 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：A 任务只调 A 账号适配器，B 只调 B；fake calls 的 `account_id` 无交叉；日志/审计可按 `account_id` 过滤。
- **证据**：`docs/evidence/v1.5.0/AC-10/`。

### AC-15 调度页交互

- **缺口**：`dispatch.js` 本轮已接 POST approve（hash 前 6 位 + approver token）；缺浏览器自动化：12 组字段、hash 未填/错填 disabled、批准后状态变更、无 console error、1280×720 无横向溢出、PNG 证据。
- **依赖**：阿构（页面）、阿验（Playwright/截图）。
- **下次命令**：

```powershell
# 阿验补浏览器用例后；手工复核入口：
# http://127.0.0.1:8790/dispatch
.venv\Scripts\python.exe scripts\channel_accept.py --ac 15 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：卡片 12 组字段齐全；hash 未填/错填批准 disabled；正确 hash + token 后 POST 成功，卡片从 `waiting_approval` 变 `queued`；失败显示 `code`；console 0 error；截图存 `AC-15/*.png`。
- **证据**：`docs/evidence/v1.5.0/AC-15/`。

### AC-17 采集无 PII 泄漏

- **缺口**：审计只存 digest、fake 最近调用只存 digest/长度；缺“造含手机号/身份证的采集样例 → 扫审计与日志 0 命中”的用例。
- **依赖**：阿验。
- **下次命令**：

```powershell
# 用例先造样例并触发采集，再执行扫描；下面为判定命令
$hits = Select-String -Path data\channel_audit.jsonl,logs\channel.log `
  -Pattern '1[3-9][0-9]{9}|[0-9]{17}[0-9X]' -AllMatches
if ($hits) { $hits; exit 1 } else { 'PII hits: 0'; exit 0 }

.venv\Scripts\python.exe scripts\channel_accept.py --ac 17 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：扫描 0 命中；消息正文只出现在授权 API 响应；日志只有 digest/长度。
- **证据**：`docs/evidence/v1.5.0/AC-17/`。

### AC-20 并发不重发

- **缺口**：当前没有 per-account 串行锁；`_consume_quota` 是读-改-写，两个并发 execute 可能同时通过配额并重复发布。缺 3 账号 × 10 任务并发用例。
- **依赖**：阿拓（per-account 锁/串行队列）、阿验（并发断言）。
- **下次命令**：

```powershell
.venv\Scripts\python.exe scripts\channel_accept.py --ac 20 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env --timeout 120
```

- **期望读回**：单账号串行；无重复 `work_id`/无重复发布；全部终态 ≤60s；审计顺序与任务序一致。
- **证据**：`docs/evidence/v1.5.0/AC-20/`。

### AC-09 验证码转人工

- **缺口**：fake 能抛 `manual_captcha`，但只写 `manual_captcha.txt` 占位（“no real screenshot”），不满足“截图 artifact 存在”；PRD 要求 `CCP_CHANNEL_RPA=1`，fake 实际只认 `CCP_FAKE_CAPTCHA=rpa`，开关口径需统一。
- **依赖**：阿拓（截图 artifact + 开关）、阿验（用例）。
- **下次命令**：

```powershell
# 停干净 8790 后注入；验证完 Remove-Item Env: 再重启
$env:CCP_FAKE_CAPTCHA = "rpa"
$env:CCP_CHANNEL_RPA = "1"
.venv\Scripts\python.exe -m ccp.channel.mcp_server --port 8790 --db data\channel.db

.venv\Scripts\python.exe scripts\channel_accept.py --ac 09 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：`state=waiting_approval`；`wait_reason=manual_captcha`；截图 artifact 存在且 mime 为图片；不自动重试；真实账号/设备 0。
- **证据**：`docs/evidence/v1.5.0/AC-09/`。

### AC-16 LLM 失败不发布

- **缺口**：当前没有任何 LLM/`generate_content` 执行语义；`_run_task` 对未知步骤走 `else: _step_ok(..., {"fake": True})`，会“假装成功”后继续发布。必须先定义 `generate_content` 失败注入（如 `CCP_FAKE_LLM=timeout`）与失败传播：失败→`failed(llm_unavailable)`→发布步骤 0 次。
- **依赖**：阿拓（能力）、阿验（用例）。
- **下次命令**（开关待实现，先按约定）：

```powershell
# 停干净 8790 后注入；验证完 Remove-Item Env: 再重启
$env:CCP_FAKE_LLM = "timeout"
.venv\Scripts\python.exe -m ccp.channel.mcp_server --port 8790 --db data\channel.db

.venv\Scripts\python.exe scripts\channel_accept.py --ac 16 `
  --base http://127.0.0.1:8790 --db data\channel.db --token-env config\channel.env
```

- **期望读回**：任务 `failed`；`error_code=llm_unavailable`；`publish_image` 步骤 0 次；fake publish 调用 0 次。
- **证据**：`docs/evidence/v1.5.0/AC-16/`。

### AC-18 全量回归（最后跑）

- **缺口**：本轮未跑全量；必须等 AC-05/07–18/20 全绿、代码冻结后一次跑完。
- **依赖**：阿验；阿策汇总证据。
- **下次命令**：

```powershell
cd D:\Chatbot\staging
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts\channel_accept.py --smoke
.venv\Scripts\python.exe scripts\channel_accept.py --ac all
```

- **前置**：`scripts/channel_accept.py` 的 `P0_ACS` 与 `ACS` 映射需先扩展到 20 条（当前只有 01/02/03/04/06/19）；否则 `--ac all` 只跑 6 条。
- **期望读回**：≥247 passed + 1 xfailed，退出码 0；smoke 14/14；20 条 AC 全 PASS；新增 channel 用例全绿。
- **证据**：`docs/evidence/v1.5.0/AC-18/`。

## 4. 需老板逐次授权的真实平台项（P0.5，不计入 14 条）

> 原则：fake AC 全绿也不等于真实平台可用；真实平台每次只授权**一个平台、一个账号、一条内容**，老板本人在场，失败即停。认证费/服务费未报价前不申请，本轮 0 花费。

| 编号 | 平台/动作 | 对应 AC 的“真号复核” | 需要老板给什么 | 预计 | 不做 |
|---|---|---|---|---|---|
| UAT-01 | 抖音官方：发布图文 → 回读作品 → 删除 | AC-07 / AC-14 | 企业号授权、开放平台应用、测试账号；明确“只发 1 条测试内容” | 0.5d | 不批量、不夜间自动发、不带真实客户内容 |
| UAT-02 | 小红书官方：发布/评论/回读 | AC-07 类似 | 专业号授权、API 资质 | 0.5d | 不在未授权账号上试 |
| UAT-03 | 微信/企业微信：会话/朋友圈 | AC-07 / AC-10 | 企业微信管理员授权、可信 IP/回调 | 1d | 不拉真实客户会话、不群发 |
| UAT-04 | RPA 真设备：验证码转人工 | AC-09 | 一台隔离测试机 + 测试账号；明确可截屏 | 0.5d | 不用老板日常机、不存真实密码 |

**授权记录要求**：每次授权写清平台、账号、动作、内容、时间窗、执行人、回滚方式；未写授权不执行。真实平台证据单独放 `docs/evidence/v1.5.0/UAT/<平台>/`，不与 fake AC 混算。

## 5. 已知契约偏差（下次验收前先对齐，不要带病跑 AC）

| # | 偏差 | 影响 | 建议 |
|---:|---|---|---|
| 1 | PRD §6.1 要求“所有写 API 必须带 `Idempotency-Key` 头或 body 字段，缺失 400”；本轮只有 `POST /api/channel/tasks` 支持（body 或头），approve/cancel/retry/rollback 未强制 | AC-15 页面 approve 未带该头；若强校验会 400 | 先定：只有 create 强制，还是所有写都强制；若全强制，页面同步加头并补 AC-15 |
| 2 | PRD §6.1 的 create 示例含 `target_ref`/`content_sha256`，但 `mcp-tools-v1.5.0.json` 的 `dispatch.create_task` 是 `additionalProperties:false` 且不含这两个字段 | REST 按 toolset 会 400；示例照抄会失败 | 以 toolset 为准修 PRD 示例，或把字段补进 schema；二选一，不能两套 |
| 3 | PRD API 表没有 `POST /{id}/execute`；本轮按 brief 补了（AC-05/07 需要） | PRD 与实现不同步 | v1.5.0 PRD 下一版把 execute 写进 API 表，注明“approval_token 一次性” |
| 4 | AC-11 写“直接调内部 `set_state(running)`”，代码实际入口是 `ChannelStore.transition(task_id, "running", event=...)` | 用例照 AC 字面找不到函数 | 用例按 `transition` 写；PRD 不改判定，只改入口名 |
| 5 | AC-09 写 `CCP_CHANNEL_RPA=1`，fake 实际只读 `CCP_FAKE_CAPTCHA=rpa` | 只设前者不触发验证码 | 阿拓统一开关（读 `CCP_CHANNEL_RPA` 映射到 captcha=rpa），或 PRD 改用后者 |
| 6 | AC-16 的 `generate_content` 当前走 `_run_task` 的未知步骤分支，默认 `_step_ok` | 会“假成功”后继续发布，和 AC-16 期望相反 | 先补明确失败语义，再写用例；不要用未知步骤默认成功兜底 |

## 6. 下次开会前必须回答的三个问题

1. AC-20 的 per-account 串行是加进程内锁还是 DB 租约？前者只保单进程，后者才能保 8790 重启/多 worker；本轮不实现，下次先定。
2. AC-16 的 `generate_content` 是走 MengBot 现有 LLM 还是 channel 内部 fake？若走现有 LLM，需要失败注入开关和超时预算。
3. AC-15 的 approver token 在页面只存 `sessionStorage` 是否可接受？若老板要求“不输 token”，需要改成本机回环免鉴权或 Windows 会话鉴权，属安全设计变更，需单独评审。

## 7. 本轮自检记录（非 AC，仅证明接口能通）

> 这一节只记录 2026-11-23 的启动自检与最小 curl，**不是 AC PASS**，不更新 STATUS。

自检时间：2026-11-23 18:26–18:28（UTC+8）。实例：`--port 8790 --db tmp\lead-selftest-final\selftest.db --env config\channel.env`，临时 DB + 本地已配置 token，fake 适配器；8790 已关，未碰 8787/8788/app/生产 `ccp.db`。

| 项 | 结果 |
|---|---|
| `GET /healthz` | 200，`db_ok=true`、`tools=28`、三 token `configured=3` |
| 建任务（publisher，`Idempotency-Key` 头） | 201，`waiting_approval`，`tsk_hp6zgofn436c` |
| 待批读回 | 200，`waiting_approval` |
| 批准（approver） | 200，`queued`，一次性 token 仅返回一次 |
| 执行（approver + token） | **403** `forbidden`，`hint=required: dispatch:write`（鉴权收窄生效，token 未被消耗） |
| 执行（collector + token） | 403 `forbidden` |
| 执行（publisher + token） | 200，`succeeded`，`work_id=fake_work_2` |
| 执行后读回 | 200，`succeeded` |
| 未知 task approve | 404 `not_found` |
| 静态页 | `/dispatch` 200 且含 `id="approverToken"`；`/dispatch.js` 200 且含 `/approve` |
| 审计 | `http.write` 6（ok 3 / forbidden 2 / not_found 1）、`http.execute` 3（forbidden 2 / ok 1）；审批 1 条、已用 1 |
| 密钥扫描 | DB 原始字节、审计 detail、实例日志中 publisher/approver/collector 与审批 token 明文均 0 命中；`chp_` 0 命中 |
| 回归 | `pytest tests\test_channel_accept.py -q`（8790 停）2 passed / 18 skipped；`node --check` 0 |
| 偏差 | 重复 execute 返回 200 `deduplicated=true`（service 既有行为，未改）；未做浏览器点击联调 |

证据：`docs\evidence\v1.5.0\SELFTEST-write-api-20261123\`（README + healthz.json + audit-summary.txt + pytest.txt）。**这不是 AC PASS，STATUS 未动。**

✅ 环境前置已解除：`config\channel.env` 三把 token 已配置并经 8790 实测，下次可直接按 §2 起服务跑 AC；仍不要把 token 值写入文档、聊天或证据。
