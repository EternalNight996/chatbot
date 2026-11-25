# v1.5.0 渠道中台 PRD
## 总调度台 + 渠道采集 MCP + 编排与 Chatbot 执行层

- 版本：v1.5.0（P0）/ v1.6.0（P1）/ v2.0.0（P2）
- 日期：2026-11-23
- 主笔：阿策
- 状态：设计定稿，待 CEO 终验；**未改任何生产代码、未重启服务、未接真号、未发群**
- 现场基线：staging `D:\Chatbot\staging` HEAD `bb269ba`；app `D:\Chatbot\app` HEAD `ca01d3f`（工作区有阿拓多 QQ 收尾改动，未提交）；生产 8787 在跑（PID 38252，`D:\Chatbot\app\.venv`）
- 测试基线：staging 242 个 test 函数；最近一次全量 `247 passed + 1 xfailed`（`docs\evidence\v1.4.0\QA-REPORT-v1.4.0-shift2.md`）
- 端口基线：8787 生产、8788 staging（检查时未监听）、8790/8791 空闲、8792 已占用

---

## 0. 结论先行

1. **范围成立，但要分三级交付。** 老板 10 项全部可以做，其中 6 项是只读采集/分析，2 项是官方 API 发布，2 项必须依赖个人号 RPA。只读的部分风险低、见效快；RPA 的部分风险高，必须默认关闭、单独授权。
2. **首发只做一个平台闭环：抖音企业号图文。** 2 周可出可用版本（P0）。理由：老板第 2/3/5 项都指向抖音；图文不依赖视频生成；抖音开放平台的企业号互动/私信权限边界最清楚。小红书放 P1，微信放 P2。
3. **总调度台不新建“调度 bot”，也不依赖房间。** MengBot 对话就是调度入口；Chatbot 新增 `#/dispatch` 页承载任务卡、审批、产物；MCP `dispatch.*` 是唯一写入口。QQ 消息只做“通知/深链”，不承担状态。
4. **MCP 独立进程、独立库、三把钥匙。** `ccp-channel-mcp` 监听 `127.0.0.1:8790/mcp/`，独立 `data/channel.db`；读 token（采集）、写 token（建任务）、审批 token（老板）三分离。MengBot 只拿读+写，**没有审批权**。
5. **LLM 不持有状态。** MengBot 只产出文案、图片 prompt、回复草稿、分析结论；任务状态、重试、配额、幂等、审计全部由 Chatbot 编排器持有。内容先落 artifact 并算 sha256，审批绑定 hash，执行只认这份字节。
6. **工作量：71 人日，2.5 FTE × 6 周，首年硬成本 ¥0.7–1.1 万。** “MengBot 串联”本身 5–8 人日，影响小；真正的大头是渠道适配（22 人日，31%）和审批体验。
7. **对现有 QQ 线的影响可控但要错峰。** 阿拓 12/01 前仍在多 QQ 收尾，之后 80% 转渠道；v1.4 收尾不受影响，P0 顺延 3–5 天。生产 `D:\Chatbot\app` 全程冻结。
8. **影响大吗？** 对代码影响中等，对排期影响大，对老板时间影响最大。全量 10 项 = 6 周；只做“抖音图文发布 + 采集 + 审批” = 2 周；只做“MengBot 串联骨架” = 1–2 周。建议按 2 周一个闭环往外扩，不要一次铺 3 平台 6 适配器。

---

## 1. 目标与非目标

### 1.1 目标

| # | 目标 | 可判定结果 |
|---|---|---|
| G1 | 一个对话入口能派工、看状态、审批、拿产物 | MengBot 里 `@派工` 后 5 秒内返回 `task_id`；`#/dispatch` 能按 id 打开同一张卡 |
| G2 | 三个平台的采集能力以 MCP 只读工具提供 | `tools/list` 返回 20 个渠道工具（18 平台 + 2 基础）+ 8 个 dispatch 工具；只读 token 调写工具返回 `-32003` |
| G3 | 抖音企业号图文能走完“建任务→审批→发布→回读→产物” | 假适配器 14/14；真实 sandbox 1 次发布回读（老板授权后） |
| G4 | 所有写操作可审计、可回滚、可幂等 | 同一 `idempotency_key` 只产生 1 个任务、1 次平台调用；审计链可校验 |
| G5 | 官方 API 与个人号 RPA 两套适配器共用一套任务契约 | 换 `channel_mode` 不改上层 API/MCP 入参；不支持的能力返回 `unsupported_capability` |
| G6 | 个人号风险可控 | RPA 默认关闭；1 账号 1 设备；日限；验证码转人工；风控即停 |

### 1.2 非目标

| 不做 | 原因 |
|---|---|
| 视频生成 / 视频剪辑 | 老板明确“视频不做，只做图片和文案和聊天” |
| 个人号批量加粉、群发、养号 | 平台条款与封号风险最高，收益不成立 |
| 自建爬虫绕过登录/风控 | 不做对抗性采集；只做官方 API + 低频 RPA |
| 用 LLM 决定任务状态 | 状态必须确定性；LLM 只产出内容/建议 |
| 改造现有 `commands` 表与 QQ 指令总线 | 多 QQ 收尾在跑，不能动；新增 `channel_tasks` 并存 |
| 新建“调度 bot”身份 | 多一个身份就多一套权限/记忆/在线状态，MVP 不划算 |
| 依赖房间/群作为调度载体 | 当前无可用房间；QQ 消息不适合长任务与审批留痕 |
| 真实账号联调 | 本轮边界；真发布必须老板逐次授权，单独 UAT |
| 批次窗口自动发布（P0） | 已否（D4）；维持逐次授权，P3 再谈 |

### 1.3 成功标准（产品层）

- 老板在 MengBot 里说“把这篇小红书发到抖音”，30 秒内看到一张任务卡：平台、账号、内容摘要、风险、审批按钮、预计耗时。
- 老板点“批准”后，任务自动执行；失败时卡片给出错误码、重试按钮、回滚按钮和证据截图路径。
- 采集类请求（搜作品、看评论、客户特征）不经过审批，直接返回结构化数据；分析结论由 MengBot 给出。
- 任何一次发布都能在 `#/dispatch` 里追溯到：谁建的、谁批的、发了什么（sha256）、平台回读链接、花了多少配额。

---

## 2. 老板 10 项范围逐条落地

| # | 老板原话 | 落地方式 | 优先级 | 依赖 | 验收映射 |
|---|---|---|---|---|---|
| 1 | 总调度对话 / @派工 / 多机器人协作 | MengBot 对话 + `#/dispatch` + `dispatch.*` MCP；任务卡是唯一事实源 | P0 | 无 | AC-02/15/20 |
| 2 | 抖音评论/私信自动回复 | 企业号：`douyin.list_comments` → LLM 草稿 → `douyin.reply_comment`；私信 `douyin.send_dm`。个人号：RPA，默认关闭 | P0 读 / P1 写 / P2 RPA | 抖音企业号 + 互动管理/私信权限 | AC-04/05/09 |
| 3 | 抖音作品分析、搜索采集 | `douyin.search_works/get_work/list_comments/get_user` 只读；分析在 MengBot | P0 | 抖音开放平台搜索权限 | AC-02/17 |
| 4 | 文案、图片、聊天；视频不做 | 复用现有 LLM；图片走现有生成能力，产物落 `channel_artifacts`；视频非目标 | P0 | 无 | AC-07/16 |
| 5 | 抖音自动发布 | `douyin.publish`（图文）→ 任务队列 → 审批 → 官方 API → 回读 | P0 | 抖音发布权限 | AC-04/05/06/07/14 |
| 6 | 微信意向客户分析/评分 | `wechat.list_conversations/list_messages/score_features`；只给特征，不给分数；MengBot 评分 | P2 | 企业微信客户联系/会话存档；个人微信 RPA | AC-02/17 |
| 7 | 朋友圈发布 | 企业微信「客户朋友圈」`wechat.publish_moments`（official）；个人微信 RPA 列 P3 | P2 / P3 | 企业微信认证 + 客户朋友圈权限 | AC-04/05/14 |
| 8 | 小红书搜索/分析 | `xhs.search_notes/get_note/list_comments/get_user` 只读 | P1 | 小红书专业号/开放平台 | AC-02/17 |
| 9 | 小红书发布/点赞/评论 | `xhs.publish/comment/like`；专业号官方优先，个人号 RPA 默认关闭 | P1 / P2 | 小红书专业号 + 发布权限 | AC-04/05/06/09 |
| 10 | MengBot 串联复杂流程 | `dispatch.create_task` 的 DAG + 6 状态机 + 重试/去重/配额/审计；6 个流程模板 P3 | P0 骨架 / P3 模板 | 无 | AC-11/16/20 |

### 2.1 范围边界的三条硬线

1. **官方优先**：能用官方 API 的，绝不用 RPA。抖音企业号、小红书专业号、企业微信客户朋友圈都优先官方。
2. **个人号默认关闭**：RPA 适配器代码可以交付，但 `CCP_CHANNEL_RPA=0` 默认关闭；任何真实个人号接入须 CEO 书面批（D2 已定），P2 再单独签字。
3. **发布逐次授权**：P0 只支持 `per_task` 审批；每次发布一个一次性 token，绑定内容 hash + 账号 + 10 分钟窗口。

---

## 3. 对象模型与协议

### 3.1 五个对象

| 对象 | 说明 | 与现有表的关系 |
|---|---|---|
| `bot` | QQ 聊天机器人（官方/个人协议） | 复用现有 `bots`，`mode=official|dream` |
| `channel_account` | 一个平台上的发布/互动身份（抖音号、小红书号、微信号） | 新表；`bot_id` 可选外键，用于绑人设/模型 |
| `channel_task` | 一次可审批、可重试、可回滚的执行单元 | 新表；与 `commands` 并存，不互改 |
| `channel_task_step` | 任务内的一个确定性步骤（读/生成/发布/回读） | 新表；记录请求/响应摘要与证据路径 |
| `channel_artifact` | 文案、图片、截图、报告、回读 URL | 新表；文件落 `data/channel/artifacts/`，DB 只存元数据 + sha256 |

### 3.2 为什么把渠道账号和 QQ bot 分开

- QQ bot 是“聊天身份”，有群、班次、人设、记忆；抖音/小红书/微信账号是“内容身份”，有作品、评论、客户。
- 两者生命周期不同：QQ bot 可以随时新建/删除；渠道账号有登录态、设备、风控状态，删了要重新养。
- 一个内容身份可以绑一个 QQ bot 借用人设/模型，但不强制。`channel_accounts.bot_id` 为可空。

### 3.3 协议 = `platform` + `channel_mode`

| 字段 | 取值 | 作用 |
|---|---|---|
| `platform` | `qq` / `douyin` / `xhs` / `wechat` | 决定 API 域与工具前缀 |
| `channel_mode` | `official` / `rpa` | 决定适配器、权限、限速、风险等级 |
| `app_version` | 如 `snowluma-2.4.2`、`douyin-openapi-2026-11` | 能力矩阵的第三维；升级后重新探测 |

**规则**：
- 一个账号创建后 `platform` 与 `channel_mode` 不可改；要换协议只能新建账号并重新授权。UI 在建账号第 2 步就写死提示。
- 能力探测结果落 `channel_accounts.capabilities_json`，派工时先查；缺能力返回 `unsupported_capability`，不降级猜测。
- 同一平台两种协议共用工具名（如 `douyin.publish`），由账号的 `channel_mode` 路由到不同适配器；调用方不需要记两套 API。

---

## 4. A. 总调度台形态

### 4.1 三个候选与结论

| 方案 | 优点 | 缺点 | 结论 |
|---|---|---|---|
| A1 专用调度 bot（QQ 群/私聊） | 老板顺手；无需新页面 | 需第 4 个身份；QQ 消息不适合长任务卡/审批/产物；多人并发无留痕；房间不可用 | 不做 |
| A2 Chatbot 新增 `#/dispatch` 页 | 任务卡、状态、审批、产物都能承载；与现有控制台同源；可深链 | 老板要多开一个页面 | **做，MVP 主体** |
| A3 MengBot 对话即入口 | 老板不用切页面；LLM 适合拆任务/写文案 | 对话流不适合长期状态；审批容易被“聊过去” | **做，唯一对话入口** |

**最终形态：A3 + A2 组合。**
- MengBot 负责“听懂 + 拆任务 + 产出内容 + 发起审批”。
- Chatbot `#/dispatch` 负责“任务卡 + 状态机 + 审批 + 产物”。
- 两边看的是同一条 `channel_tasks` 记录；MengBot 回复里带深链 `chatbot://dispatch/<task_id>`（本地协议）或 `http://127.0.0.1:8788/#/dispatch/<task_id>`（staging）。
- 不新建调度 bot；房间可用后只加 `room_id` 字段做通知，不改变任务模型。

### 4.2 信息架构与路由

沿用 v1.4.0 UI 的 L0–L5 层级，新增一个 L1 全局页与一个 L4 抽屉：

| 路由 | 层 | 内容 |
|---|---|---|
| `#/dispatch` | L1 | 任务看板：待批 / 执行中 / 待人工 / 已完成 / 失败；顶部 KPI |
| `#/dispatch/:task_id` | L1/L3 | 单任务详情（也可用抽屉） |
| `?drawer=task&id=<task_id>` | L4 | 任务抽屉：步骤时间线、证据、产物、审计 |
| `?modal=approve&id=<task_id>` | L5 | 审批模态：内容预览 + hash + 账号 + 影响面 + 确认词 |
| `?modal=rollback&id=<task_id>` | L5 | 回滚模态：影响面 + 回读校验 + 确认 |

左 rail 新增第 10 项「调度」，排在「总览」之后；图标用分流箭头，不用机器人图标（避免和“机器人矩阵”混淆）。

### 4.3 任务卡字段（唯一事实源）

| 分组 | 字段 | 类型 | 说明 |
|---|---|---|---|
| 身份 | `task_id` | string | `tsk_` + 12 位；全局唯一 |
| | `parent_task_id` | string? | 子任务/重试链 |
| | `title` | string | ≤40 字，人可读 |
| | `intent` | enum | `collect` / `publish` / `reply` / `dm` / `like` / `moments` / `analyze` / `mixed` |
| | `created_by` | object | `{type: human|mengbot|routine, id, name}` |
| 目标 | `platform` | enum | `douyin` / `xhs` / `wechat` |
| | `account_id` | string | **必填，无默认账号** |
| | `channel_mode` | enum | `official` / `rpa`，由账号派生，只读 |
| | `target_ref` | object | `{work_id?, note_id?, comment_id?, conv_id?}` |
| 内容 | `content_artifact_id` | string? | 发布/评论正文的 artifact |
| | `content_sha256` | string? | 审批绑定用 |
| | `preview` | object | 标题、正文前 120 字、图片缩略图 URL、话题 |
| 状态 | `state` | enum | `queued` / `running` / `waiting_approval` / `succeeded` / `failed` / `rolled_back`（+ `cancelled` 终态） |
| | `wait_reason` | enum? | `content_approval` / `manual_captcha` / `account_risk` / `verify_required` / `quota` |
| | `risk` | enum | `read` / `write` / `high` |
| | `priority` | enum | `P0` / `P1` / `P2` / `P3` |
| 执行 | `steps[]` | array | `{seq, name, state, started_at, finished_at, error_code}` |
| | `attempts` / `max_attempts` | int | 默认 3 |
| | `next_retry_at` | ts? | 退避时间 |
| | `idempotency_key` | string | 调用方必填；唯一 |
| | `dedupe_key` | string | 服务端算；24h/7d 窗口 |
| 审批 | `approval` | object? | `{approval_id, status, approved_by, approved_at, expires_at}` |
| 产物 | `artifacts[]` | array | `{artifact_id, type, name, sha256, bytes, preview_url, expires_at}` |
| 证据 | `evidence` | object | `{adapter_trace_id, request_digest, response_digest, screenshot_path, readback_url}` |
| 配额 | `quota` | object | `{platform_day_key, used, limit, cost_units}` |
| 错误 | `error` | object? | `{code, message, retryable, hint}` |
| 时间 | `created_at` / `started_at` / `finished_at` | ts | 毫秒，UTC+8 展示 |
| 关联 | `bot_id` / `thread_id` / `room_id` | string? | 通知/深链用，不参与状态 |

### 4.4 @派工 交互（MengBot 侧）

**输入示例**：
```
@阿策 把这篇图文发到抖音企业号，账号 acct_dy_001，标题《三种降本方案》，图片用附件 3 张。
```

**MengBot 的动作（顺序固定）**：
1. 解析意图 → `intent=publish`，`platform=douyin`，`account_id=acct_dy_001`。
2. 调 `channel.list_accounts` 校验账号存在、`channel_mode=official`、能力含 `publish.image`、配额未满。
3. 生成/收集内容 → `dispatch.emit_artifact` 落文案与图片 → 得 `sha256`。
4. 调 `dispatch.create_task`，带 `steps[]`、`idempotency_key`、`priority`。
5. 把返回的任务卡渲染成一条消息：状态、账号、内容摘要、风险、审批按钮/深链。
6. **不直接调 `douyin.publish`**。写工具只由编排器在审批通过后调用。

**回复模板（≤120 字 + 卡片）**：
```
已建任务 tsk_7f3a…（待批）
抖音 · acct_dy_001 · 图文 3 图
《三种降本方案》· hash 9c2e…
批准后执行；预计 40 秒。→ 打开任务卡
```

### 4.5 审批交互（老板侧）

**审批卡必须显示 8 项**（缺一不可）：
1. 平台 + 账号昵称 + `account_id`（防发错号）
2. 内容全文/图片预览（可展开）
3. `content_sha256` 前 12 位
4. 目标对象（作品/笔记/评论/会话）
5. 风险等级与原因（为什么是 high）
6. 配额影响（今日第 2/3 条）
7. 回滚方式与窗口（能否删、多久内可删）
8. 审批有效期（10 分钟）与一次性提示

**审批动作**：
- `批准`：输入/确认 `content_sha256` 前 6 位（或点选卡片上的 hash），生成一次性 `approval_token`，绑定 `task_id + args_hash + account_id + expires_at`。
- `拒绝`：任务转 `failed`，`error.code=approval_rejected`，不调用适配器。
- `要求修改`：任务保持 `waiting_approval`，MengBot 重新出稿后 hash 变化，旧 token 自动失效。

**硬规则**：
- 审批 token 只能由带 `channel:approve` scope 的主体签发；MengBot 的 token 不含此 scope。
- 一个 token 只能执行一次；执行前校验 `args_hash`，不一致返回 `approval_mismatch`。
- 审批 10 分钟过期；过期后任务回到 `waiting_approval`，不自动执行。
- 审批记录写 `channel_approvals` + 审计链，包含审批人、IP/会话、内容 hash、有效期。

### 4.6 状态与空态（UI）

| 状态 | 页面表现 | 主操作 |
|---|---|---|
| 加载 | 骨架屏 + “正在同步任务”；保留上次快照 | 无 |
| 空 | “还没有任务。在 MengBot 里 @派工，或点新建。” | 新建/看示例 |
| 待批 | 黄色计数条；按风险/时间排序 | 批准/拒绝/修改 |
| 执行中 | 步骤时间线，当前步骤高亮；可取消 | 取消/看日志 |
| 待人工 | 红色条 + 截图 + 设备号 + 原因 | 打开设备/标记已处理/放弃 |
| 失败 | 错误码 + 可重试标记 + 回滚按钮 | 重试/回滚/复制诊断 |
| 已完成 | 产物缩略图 + 回读链接 + 耗时 | 打开产物/复制链接 |
| 已回滚 | 回滚证据 + 平台回读 404 | 查看审计 |
| 离线 | 只读快照；写操作禁用；显示最后心跳 | 重试连接 |
| 无权限 | 说明缺 `dispatch.write` / `channel:approve` | 申请/切换身份 |

### 4.7 MVP 不依赖房间的落地

- 通知通道：MengBot 对话回复 + Chatbot 站内 toast；房间可用后加 `room_id`，只多做一路通知。
- 深链：`#/dispatch/:task_id` 可直接打开；MengBot 消息里带本地链接。
- 多人协作：P0 只支持“一个老板 + 一个 MengBot”；多人审批/交接放 P3，字段预留 `assignee`、`reviewers[]`。
- 任务卡不存聊天原文：只存 `thread_id` 与摘要，避免把 QQ 私聊内容复制进调度库。

---

## 5. B. 渠道 MCP

### 5.1 进程、端口、鉴权

| 项 | 取值 | 说明 |
|---|---|---|
| 进程 | `ccp-channel-mcp`（独立 Python 进程） | 不塞进 8787/8788 控制面；故障隔离、可单独重启 |
| 传输 | Streamable HTTP `POST/GET http://127.0.0.1:8790/mcp/` | 结尾斜杠，避免 307；本地 harness 可用 stdio |
| 监听 | 仅 `127.0.0.1` | 跨机走 SSH 隧道或反代 + TLS |
| 鉴权 | `Authorization: Bearer <token>`，**强制** | 无 token 一律 401；不再沿用“默认无鉴权” |
| token 类型 | `collector` / `publisher` / `approver` | 三把钥匙，scope 不同 |
| 审计 | `data/channel_audit.jsonl` + `channel_audit` 表 | 每次 tools/call 记录 actor、tool、参数摘要、结果码、耗时 |
| 数据库 | `data/channel.db`（WAL，独立于 `ccp.db`） | 单写者；与控制面只通过 ID 关联，不跨库外键 |
| 版本 | `server_info` 返回 `channel_mcp_version`、`schema_version`、`capabilities[]` | 工具变更走 minor |

**三把钥匙的 scope**：

| token | scope | 能做什么 | 不能做什么 |
|---|---|---|---|
| `collector` | `channel:read:douyin` `channel:read:xhs` `channel:read:wechat` `channel:read` | 所有 `search/get/list` 与 `score_features` | 任何写工具；任何任务创建 |
| `publisher` | `collector` + `channel:write:*` + `dispatch:write` + `dispatch:read` | 建任务、发草稿、取消、重试、查产物 | 审批；直接执行 high 风险写 |
| `approver` | `channel:approve` + `dispatch:read` | 审批/拒绝；查看任务 | 建任务；调渠道写工具 |

> 老板的 MengBot 身份只配 `collector + publisher`；审批在 Chatbot UI 里用 Windows 账户会话完成，或给老板单独发一把 `approver` token（不进 MengBot 的常驻配置）。

### 5.2 通用约定

**请求信封（所有工具共有）**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `account_id` | string | 写/账号相关读必填 | 无默认账号；缺失直接 `invalid_params` |
| `idempotency_key` | string | 写必填 | 1–64 字符；同一 key 返回同一任务 |
| `dry_run` | bool | 否 | 默认 `false`；`true` 只做预检与预览，不落平台 |
| `approval_token` | string | high 风险写可选；缺省只建 `waiting_approval` 任务，不执行 | 一次性；绑定 args hash |
| `request_id` | string | 否 | 调用方链路 id；用于审计关联 |

**返回信封**：

```json
{
  "ok": true,
  "data": {},
  "meta": {
    "request_id": "req_...",
    "adapter": "douyin-official",
    "elapsed_ms": 412,
    "rate": {"limit": 20, "remaining": 18, "reset_at": 1763...},
    "coverage": {"complete": false, "reason": "search_api_cap_20"}
  }
}
```

- 列表一律 `{items[], next_cursor, has_more}`；`cursor` 为不透明字符串，不用 offset。
- 写工具不阻塞等待平台完成，返回 `{task_id, state, approval_required, estimated_start_at}`。
- 错误用稳定 code，不用自然语言；`data.hint` 可给修复建议。
- 所有返回默认脱敏：不返回 token、cookie、设备序列号、完整手机号/身份证；原始响应只落 `raw_ref`（本地文件路径，需 `channel:read:raw` 才能取）。

**错误码（在现有 MCP 错误模型上扩展）**：

| code | error | 含义 |
|---|---|---|
| `-32003` | `forbidden` | scope 不足 |
| `-32004` | `not_found` | 账号/作品/评论/任务不存在 |
| `-32011` | `needs_confirmation` | high 风险执行时缺审批 token，或 token 已过期/已使用 |
| `-32012` | `rate_limited` | 平台或本地限流，带 `retry_after_ms` |
| `-32013` | `unavailable` | 平台/设备不可达 |
| `-32020` | `approval_required` | 任务已建，等待审批（不是错误，是状态） |
| `-32021` | `approval_mismatch` | token 与 args hash/账号不匹配 |
| `-32022` | `quota_exceeded` | 日配额用完，带 `reset_at` |
| `-32023` | `unsupported_capability` | 该协议/账号不支持此动作 |
| `-32024` | `account_risk` | 账号风控/封禁/需验证 |
| `-32025` | `content_rejected` | 平台内容审核拒绝 |

### 5.3 工具总表（20 个）

| # | 工具 | 平台 | 类型 | 风险 | 需审批 | 幂等 |
|---|---|---|---|---|---|---|
| 1 | `douyin.search_works` | 抖音 | 读 | read | 否 | 是 |
| 2 | `douyin.get_work` | 抖音 | 读 | read | 否 | 是 |
| 3 | `douyin.list_comments` | 抖音 | 读 | read | 否 | 是 |
| 4 | `douyin.get_user` | 抖音 | 读 | read | 否 | 是 |
| 5 | `douyin.reply_comment` | 抖音 | 写 | high | **是** | 是 |
| 6 | `douyin.send_dm` | 抖音 | 写 | high | **是** | 是 |
| 7 | `douyin.publish` | 抖音 | 写 | high | **是** | 是 |
| 8 | `xhs.search_notes` | 小红书 | 读 | read | 否 | 是 |
| 9 | `xhs.get_note` | 小红书 | 读 | read | 否 | 是 |
| 10 | `xhs.list_comments` | 小红书 | 读 | read | 否 | 是 |
| 11 | `xhs.get_user` | 小红书 | 读 | read | 否 | 是 |
| 12 | `xhs.like` | 小红书 | 写 | write | 否（配额内） | 是 |
| 13 | `xhs.comment` | 小红书 | 写 | high | **是** | 是 |
| 14 | `xhs.publish` | 小红书 | 写 | high | **是** | 是 |
| 15 | `wechat.list_conversations` | 微信 | 读 | read | 否 | 是 |
| 16 | `wechat.list_messages` | 微信 | 读 | read | 否 | 是 |
| 17 | `wechat.score_features` | 微信 | 读/算 | read | 否 | 是 |
| 18 | `wechat.publish_moments` | 微信 | 写 | high | **是** | 是 |
| 19 | `channel.list_accounts` | 全部 | 读 | read | 否 | 是 |
| 20 | `channel.health` | 全部 | 读 | read | 否 | 是 |

> 机读 schema 见同目录 `mcp-tools-v1.5.0.json`（JSON Schema 2020-12，含 `$defs` 与 annotations）。工具名、入参、出参以该文件为准；本文给字段说明与示例。

### 5.4 抖音工具

#### 5.4.1 `douyin.search_works`（读）

| 入参 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `query` | string | 二选一 | 1–50 字；与 `author_uid`/`hashtag` 至少一个 |
| `author_uid` | string | 二选一 | 抖音 uid |
| `hashtag` | string | 否 | 不含 `#` |
| `sort` | enum | 否 | `latest`（默认）/ `hot` |
| `date_from` / `date_to` | date | 否 | `YYYY-MM-DD`；跨度 ≤90 天 |
| `cursor` | string | 否 | 上页 `next_cursor` |
| `limit` | int | 否 | 1–20，默认 20 |

**出参**：`{items: Work[], next_cursor, has_more, coverage}`。
- `Work`：`work_id, desc, author{uid,sec_uid,nickname}, stats{digg,comment,share,play}, media{type:image|video, urls[]}, publish_at, tags[], share_url, source, collected_at`。
- 只读；不返回评论正文。搜索 API 有上限时 `coverage.complete=false` 并写原因，分析侧不得当全量。

#### 5.4.2 `douyin.get_work`（读）

入参：`work_id`（必填）、`include_comments`（bool，默认 false）。
出参：`WorkDetail = Work + {comments_preview: Comment[<=10], collect_count, download_url?}`。
说明：`download_url` 只对官方授权账号返回；不代理下载，不做去水印。

#### 5.4.3 `douyin.list_comments`（读）

入参：`work_id`（必填）、`cursor`、`limit`（1–50，默认 20）、`include_replies`（bool，默认 false）、`since_comment_id`（可选）。
出参：`{items: Comment[], next_cursor, has_more}`。
`Comment`：`comment_id, parent_id, content, author{uid,nickname}, created_at, like_count, reply_count, replied_by_me`。
限制：官方评论接口按作品分页；深度回复只取一层。RPA 模式只取首屏 20 条，`coverage.complete=false`。

#### 5.4.4 `douyin.get_user`（读）

入参：`user_id` 或 `sec_uid`（二选一）。
出参：`User`：`platform_uid, sec_uid, nickname, avatar, follower_count, following_count, signature, verified, work_count, source`。

#### 5.4.5 `douyin.reply_comment`（写 / high）

| 入参 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `account_id` | string | 是 | 企业号账号 |
| `comment_id` | string | 是 | 目标评论 |
| `text` | string | 是 | 1–100 字；禁 URL/联系方式（平台规则） |
| `idempotency_key` | string | 是 | 1–64 字符 |
| `approval_token` | string | 否（缺省建待批任务） | 绑定 `args_hash`；带了就必须有效 |
| `dry_run` | bool | 否 | 默认 false |

**出参**：`{task_id, state, approval_required, estimated_start_at}`；`state` 初始为 `queued` 或 `waiting_approval`。
**副作用**：平台公开可见；失败可删评论回滚（官方支持删除）。
**前置校验**：评论存在、不属于自己、未被删除、账号未被禁言、内容过平台敏感词预检。

#### 5.4.6 `douyin.send_dm`（写 / high）

| 入参 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `account_id` | string | 是 | 企业号 |
| `user_id` | string | 是 | 目标用户 open_id |
| `text` | string | 是 | 1–300 字 |
| `content_type` | enum | 否 | `text`（默认）/ `image` |
| `media_id` | string | 条件 | `content_type=image` 必填 |
| `idempotency_key` | string | 是 | |
| `approval_token` | string | 否（缺省建待批任务） | |

**出参**：同上任务句柄。
**平台约束**：官方私信有 48 小时会话窗口/用户主动触发限制；超出返回 `content_rejected` 或 `unsupported_capability`，不重试。
**风控**：同一用户 24h 内最多 1 条；同一账号 1 分钟最多 5 条；超限 `rate_limited`。

#### 5.4.7 `douyin.publish`（写 / high，图文）

| 入参 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `account_id` | string | 是 | 企业号 |
| `type` | enum | 是 | 仅 `image`（P0）；`video` 返回 `unsupported_capability` |
| `title` | string | 否 | ≤30 字 |
| `text` | string | 是 | ≤2000 字 |
| `images` | array | 是 | 1–12 张；每项 `{artifact_id}` 或 `{url}`（仅 allowlist 域） |
| `cover_index` | int | 否 | 默认 0 |
| `topics` | string[] | 否 | ≤5 个，不含 `#` |
| `mentions` | string[] | 否 | ≤5 个 |
| `location` | string | 否 | POI 名称；需平台支持 |
| `scheduled_at` | ts | 否 | 未来 5 分钟–7 天；P0 只入队，不自动发 |
| `idempotency_key` | string | 是 | |
| `approval_token` | string | 否（缺省建待批任务） | |
| `dry_run` | bool | 否 | true 时返回预览，不发布 |

**出参**：`{task_id, state, preview{title,text,images,topics}, approval_required}`。
**执行后回读**：`work_id, share_url, published_at, readback_ok`；回读失败任务不得标 `succeeded`，转 `waiting_approval`（`verify_required`）。

### 5.5 小红书工具

#### 5.5.1 `xhs.search_notes`（读）

入参：`query`（必填，1–50 字）、`sort`（`general`/`latest`/`hot`）、`note_type`（`all`/`image`/`video`）、`cursor`、`limit`（1–20）。
出参：`{items: Note[], next_cursor, has_more, coverage}`。
`Note`：`note_id, title, desc, author{user_id,nickname}, stats{liked,collected,comment}, media{type,urls[]}, publish_at, tags[], share_url, source`。

#### 5.5.2 `xhs.get_note`（读）

入参：`note_id`、`include_comments`（默认 false）。
出参：`NoteDetail = Note + {comments_preview: Comment[<=10]}`。

#### 5.5.3 `xhs.list_comments`（读）

入参：`note_id`、`cursor`、`limit`（1–50）、`include_replies`（默认 false）。
出参：`{items: Comment[], next_cursor, has_more}`；`Comment` 同抖音结构，字段名统一。

#### 5.5.4 `xhs.get_user`（读）

入参：`user_id`。
出参：`User`（统一结构）。

#### 5.5.5 `xhs.like`（写 / write-low）

入参：`account_id`、`note_id`、`action`（`like`/`unlike`，默认 `like`）、`idempotency_key`。
出参：任务句柄。
审批：**不需要逐次审批**，但受日限（200/天）与账号健康检查；风控命中转 `waiting_approval`（`account_risk`）。
说明：点赞是可逆低风险动作，适合自动；但不得批量刷，同一作者 1 小时最多 3 条。

#### 5.5.6 `xhs.comment`（写 / high）

入参：`account_id`、`note_id`、`text`（1–200 字）、`reply_to_comment_id`（可选）、`idempotency_key`、`approval_token`（可选；缺省建待批任务）。
出参：任务句柄；回读 `comment_id`、`share_url`。
约束：禁 URL/联系方式；同一笔记 24h 内同一账号最多 1 条；需审批。

#### 5.5.7 `xhs.publish`（写 / high，图文）

入参：`account_id`、`type`（仅 `image`）、`title`（≤20 字）、`text`（≤1000 字）、`images`（1–18 张）、`topics`（≤10）、`location`、`scheduled_at`、`idempotency_key`、`approval_token`（可选；缺省建待批任务）、`dry_run`。
出参：任务句柄 + `preview`；执行后回读 `note_id`、`share_url`。
约束：标题 20 字是小红书硬限；图片比例/大小按平台预检，不合规在 `queued` 前就 `content_rejected`。

### 5.6 微信工具

> 微信分两条协议：`wecom`（企业微信，官方 API）与 `wechat_personal`（个人微信，RPA）。工具名相同，账号的 `channel_mode` 决定路由。

#### 5.6.1 `wechat.list_conversations`（读）

入参：`account_id`、`cursor`、`limit`（1–100）、`updated_since`（ts）、`type`（`private`/`group`/`all`）。
出参：`{items: Conversation[], next_cursor, has_more}`。
`Conversation`：`conv_id, type, display_name, member_count, last_msg_at, unread, tags[], owner_userid?, source`。
企业微信：只返回当前成员有权限的客户/客户群；个人微信：RPA 读会话列表首屏。

#### 5.6.2 `wechat.list_messages`（读）

入参：`account_id`、`conv_id`、`cursor`、`limit`（1–100）、`since_msg_id`、`date_from`/`date_to`（跨度 ≤30 天）。
出参：`{items: Message[], next_cursor, has_more}`。
`Message`：`msg_id, conv_id, sender{id,name}, direction(in|out), content_type(text|image|file|link), text, media_ref, sent_at, raw_ref?`。
隐私：默认返回脱敏文本（手机号/身份证/银行卡打码）；`raw_ref` 需 `channel:read:raw`，且每次读取写审计。

#### 5.6.3 `wechat.score_features`（读/算）

**这是“特征”，不是“分数”。** MengBot 拿特征自己做意向评分与排序。

| 入参 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `account_id` | string | 是 | |
| `conv_ids` | string[] | 二选一 | ≤50 个 |
| `query` | string | 二选一 | 按客户名/标签筛选 |
| `window_days` | int | 否 | 1–90，默认 30 |
| `features` | string[] | 否 | 默认全量；可选子集 |

**出参**：`{items: [{conv_id, display_name, features{...}, sample{first_msg_at,last_msg_at,msg_count}}], computed_at, window_days}`。

**特征清单（全部可解释、无黑箱分数）**：

| 特征 | 类型 | 说明 |
|---|---|---|
| `recency_days` | number | 距最后一条客户消息天数 |
| `frequency_7d` / `frequency_30d` | int | 客户消息条数 |
| `outbound_ratio` | number | 我方消息占比（过高=独角戏） |
| `question_count` | int | 客户提问数（问价/问案例/问交付） |
| `price_mention_count` | int | 价格/报价/优惠提及次数 |
| `objection_count` | int | 异议/犹豫/再看 mention |
| `commitment_count` | int | 明确时间/预算/决策人 mention |
| `response_latency_p50_min` | number | 客户回复中位延迟 |
| `keyword_hits` | object | 关键词 → 次数（可配置词表） |
| `stage_hint` | enum | `cold`/`warming`/`hot`/`unknown`（规则，不是模型分数） |
| `wecom_tags` | string[] | 企业微信标签原样返回 |

**明确不做**：不返回 0–100 分、不排序、不预测成交率。评分 prompt 与权重由 MengBot 侧维护，换模型/换口径不影响 Chatbot。

#### 5.6.4 `wechat.publish_moments`（写 / high）

| 入参 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `account_id` | string | 是 | |
| `channel_mode` | enum | 是 | `wecom` / `personal`；必须与账号一致 |
| `text` | string | 是 | ≤1000 字 |
| `images` | array | 否 | 0–9 张 artifact |
| `link` | object | 否 | `{url,title,thumb_artifact_id?}` |
| `visible_scope` | object | 是 | `{type: all|tags|exclude, tags[]?}`；企业微信必填 |
| `scheduled_at` | ts | 否 | 企业微信为任务创建时间；个人微信 P0 不支持定时 |
| `idempotency_key` | string | 是 | |
| `approval_token` | string | 否（缺省建待批任务） | |

**出参**：任务句柄；企业微信回读 `moment_task_id` + `publish_result`；个人微信回读截图 + 朋友圈可见性。
**企业微信**：走 `add_moment_task` + `get_moment_task_result`，需要成员在客户朋友圈使用范围、有外部沟通权限。
**个人微信**：RPA；默认关闭；同一账号 2 条/天；发后 30 分钟内可删（人工确认）。

### 5.7 部署与限速

**部署拓扑**：

```
MengBot ──(8790, Bearer collector/publisher)──► ccp-channel-mcp
                                                   │
                        ┌──────────────────────────┼──────────────────────────┐
                        ▼                          ▼                          ▼
              Official adapters            RPA bridge (8791)          channel.db (WAL)
        douyin / xhs / wecom           device-agent (1 acct/device)    tasks/steps/audit
```

| 项 | 取值 |
|---|---|
| 进程数 | 1 个 MCP + N 个 RPA device-agent（每设备一个） |
| 端口 | MCP `8790`；device-agent `8791`（仅本机/内网） |
| 数据库 | `data/channel.db`；备份每日 03:00，保留 14 天 |
| 日志 | `logs/channel.log`（滚动 50MB×5）；审计 `data/channel_audit.jsonl` |
| 配置 | `config/channel.env`（ACL 仅服务账户）；密钥用 `credential_ref`，不落库 |
| 启停 | `scripts/channel_start.ps1` / `channel_stop.ps1`；计划任务 `Chatbot-Channel` 1 分钟探活 |
| 观测 | `/healthz`、`channel.health`、任务积压/失败率/配额三个指标 |

**客户端限速（低于平台上限，留余量）**：

| 工具组 | 官方 API | RPA | 备注 |
|---|---|---|---|
| `search_*` | 20 次/分 | 6 次/分 | 单账号；跨账号独立桶 |
| `get_*` / `list_*` | 60 次/分 | 20 次/分 | 列表分页计入 |
| `reply_comment` / `comment` | 10 次/分，200/天 | 1 次/15 秒，30/天 | 同作品 24h 1 条 |
| `send_dm` | 5 次/分，100/天 | 1 次/20 秒，20/天 | 同用户 24h 1 条 |
| `publish` | 3/天，1 并发 | 2/天，间隔 30 分 | 官方图文；RPA 默认关闭 |
| `like` | 30 次/分，200/天 | 1 次/10 秒，50/天 | 同作者 1h 3 条 |
| `publish_moments` | 1/天/账号 | 2/天 | 企业微信任务制 |

- 限流桶落 `channel_rate_buckets`，重启不丢；平台 429 → 指数退避 2s/4s/8s，连续 3 次熔断 5 分钟。
- 所有时间窗口按 `Asia/Shanghai` 自然日 00:00 重置。

### 5.8 只读/写/审批矩阵

| 动作 | 只读 token | 写 token | 审批 token | 默认 dry_run | 平台可见 |
|---|---|---|---|---|---|
| search/get/list | ✅ | ✅ | — | — | 否 |
| score_features | ✅ | ✅ | — | — | 否 |
| like/unlike | ❌ | ✅（配额内） | — | 否 | 是（点赞） |
| reply_comment | ❌ | 建任务 | **必填** | 否 | 是 |
| comment | ❌ | 建任务 | **必填** | 否 | 是 |
| send_dm | ❌ | 建任务 | **必填** | 否 | 是（私信） |
| publish | ❌ | 建任务 | **必填** | 否 | 是 |
| publish_moments | ❌ | 建任务 | **必填** | 否 | 是 |

---

## 6. C. Chatbot 执行层

### 6.1 服务与 API 契约

新增路由前缀 `/api/channel/*`，挂在独立 `ccp-channel-mcp` 进程的 HTTP 面（不是 8787/8788 控制面）：

| 方法 | 路径 | 用途 | 鉴权 |
|---|---|---|---|
| `POST` | `/api/channel/tasks` | 建任务（MCP `dispatch.create_task` 的 REST 同源） | `dispatch:write` |
| `GET` | `/api/channel/tasks/{task_id}` | 读任务（含 steps/artifacts/audit 摘要） | `dispatch:read` |
| `GET` | `/api/channel/tasks` | 列表：`state/platform/account_id/since/cursor` | `dispatch:read` |
| `POST` | `/api/channel/tasks/{task_id}/approve` | 批准/拒绝/要求修改 | `channel:approve` |
| `POST` | `/api/channel/tasks/{task_id}/cancel` | 取消（仅非终态） | `dispatch:write` |
| `POST` | `/api/channel/tasks/{task_id}/retry` | 只重试失败步骤 | `dispatch:write` |
| `POST` | `/api/channel/tasks/{task_id}/rollback` | 回滚已成功的写操作 | `channel:approve` |
| `GET` | `/api/channel/accounts` | 账号列表（脱敏） | `channel:read:*` |
| `GET` | `/api/channel/artifacts/{artifact_id}` | 下载/预览产物 | `dispatch:read` |
| `POST` | `/api/channel/webhooks/{platform}` | 官方回调（评论/私信事件） | 平台签名校验 |

**`POST /api/channel/tasks` 请求示例**：

```json
{
  "title": "抖音图文：三种降本方案",
  "intent": "publish",
  "platform": "douyin",
  "account_id": "acct_dy_001",
  "target_ref": {},
  "content_artifact_id": "art_01J...",
  "content_sha256": "9c2e...",
  "steps": [
    {"name": "preflight_account", "adapter": "douyin-official"},
    {"name": "preflight_content", "adapter": "douyin-official"},
    {"name": "publish_image", "adapter": "douyin-official", "requires_approval": true},
    {"name": "readback_work", "adapter": "douyin-official"},
    {"name": "emit_artifact", "adapter": "core"}
  ],
  "priority": "P1",
  "idempotency_key": "pub-dy-20261123-001",
  "scheduled_at": null
}
```

**响应**：

```json
{
  "task_id": "tsk_7f3a9c2e1b04",
  "state": "waiting_approval",
  "risk": "high",
  "approval": {"required": true, "expires_at": 1763..., "content_sha256": "9c2e..."},
  "estimated_start_at": 1763...,
  "deduplicated": false
}
```

**`approve` 请求**：

```json
{
  "decision": "approve",
  "content_sha256": "9c2e...",
  "reason": "内容已确认，账号正确",
  "confirm_word": "9c2e"
}
```

**`approve` 响应**：`{approval_id, approval_token, expires_at}`；token 只返回一次，不落明文库（存 hash）。
**`rollback` 请求**：`{reason, confirm: true}`；响应 `{state: "rolled_back", readback: {gone: true, checked_at}}`。

**契约规则**：
- 所有写 API 必须带 `Idempotency-Key` 头或 body 字段；缺失 400。
- `content_sha256` 与 artifact 实际内容不一致 → 422 `content_hash_mismatch`。
- 状态变更只由服务端返回，客户端不得 PATCH `state`。
- 列表默认 20 条，最大 100；cursor 不透明。

### 6.2 数据表（`data/channel.db`）

> 只新增表，不改 `ccp.db` 任何表；迁移脚本幂等、先备份、可重复执行。

```sql
-- 1) 账号
CREATE TABLE IF NOT EXISTS channel_accounts (
  account_id       TEXT PRIMARY KEY,
  platform         TEXT NOT NULL,              -- douyin | xhs | wechat
  channel_mode     TEXT NOT NULL,              -- official | rpa
  display_name     TEXT NOT NULL,
  bot_id           TEXT,                       -- 可选，借人设/模型
  credential_ref   TEXT,                       -- 只存引用，绝不存明文
  device_id        TEXT,                       -- RPA 必填
  capabilities     TEXT NOT NULL DEFAULT '[]', -- JSON array
  daily_quota      TEXT NOT NULL DEFAULT '{}', -- JSON
  status           TEXT NOT NULL DEFAULT 'active', -- active|paused|risk|banned
  risk_state       TEXT NOT NULL DEFAULT 'ok', -- ok|challenge|blocked
  last_ok_at       INTEGER,
  created_at       INTEGER NOT NULL,
  updated_at       INTEGER NOT NULL
);

-- 2) 任务
CREATE TABLE IF NOT EXISTS channel_tasks (
  task_id          TEXT PRIMARY KEY,
  parent_task_id   TEXT,
  title            TEXT NOT NULL,
  intent           TEXT NOT NULL,
  platform         TEXT NOT NULL,
  account_id       TEXT NOT NULL REFERENCES channel_accounts(account_id),
  channel_mode     TEXT NOT NULL,
  target_ref       TEXT NOT NULL DEFAULT '{}',
  content_artifact_id TEXT,
  content_sha256   TEXT,
  args_json        TEXT NOT NULL DEFAULT '{}',  -- 脱敏后的执行参数
  args_hash        TEXT NOT NULL,
  steps_json       TEXT NOT NULL DEFAULT '[]',  -- 计划步骤
  state            TEXT NOT NULL DEFAULT 'queued',
  wait_reason      TEXT,
  risk             TEXT NOT NULL DEFAULT 'write',
  priority         TEXT NOT NULL DEFAULT 'P2',
  attempts         INTEGER NOT NULL DEFAULT 0,
  max_attempts     INTEGER NOT NULL DEFAULT 3,
  next_retry_at    INTEGER,
  scheduled_at     INTEGER,
  approval_id      TEXT,
  idempotency_key  TEXT NOT NULL UNIQUE,
  dedupe_key       TEXT NOT NULL,
  created_by_type  TEXT NOT NULL,               -- human|mengbot|routine
  created_by_id    TEXT NOT NULL,
  bot_id           TEXT,
  thread_id        TEXT,
  room_id          TEXT,
  trace_id         TEXT NOT NULL,
  error_code       TEXT,
  error_message    TEXT,
  result_json      TEXT NOT NULL DEFAULT '{}',
  created_at       INTEGER NOT NULL,
  started_at       INTEGER,
  finished_at      INTEGER,
  updated_at       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ct_state ON channel_tasks(state, priority, created_at);
CREATE INDEX IF NOT EXISTS idx_ct_account ON channel_tasks(account_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ct_dedupe ON channel_tasks(dedupe_key, created_at DESC);

-- 3) 步骤
CREATE TABLE IF NOT EXISTS channel_task_steps (
  step_id          TEXT PRIMARY KEY,
  task_id          TEXT NOT NULL REFERENCES channel_tasks(task_id) ON DELETE CASCADE,
  seq              INTEGER NOT NULL,
  name             TEXT NOT NULL,
  adapter          TEXT NOT NULL,
  state            TEXT NOT NULL DEFAULT 'pending', -- pending|running|succeeded|failed|skipped
  request_digest   TEXT,
  response_digest  TEXT,
  evidence_path    TEXT,
  error_code       TEXT,
  started_at       INTEGER,
  finished_at      INTEGER,
  UNIQUE(task_id, seq)
);

-- 4) 审批
CREATE TABLE IF NOT EXISTS channel_approvals (
  approval_id      TEXT PRIMARY KEY,
  task_id          TEXT NOT NULL REFERENCES channel_tasks(task_id),
  decision         TEXT NOT NULL,               -- approve|reject|revise
  approved_by      TEXT NOT NULL,
  content_sha256   TEXT NOT NULL,
  args_hash        TEXT NOT NULL,
  scope_json       TEXT NOT NULL DEFAULT '{}',
  token_hash       TEXT NOT NULL,               -- 不存明文
  expires_at       INTEGER NOT NULL,
  used_at          INTEGER,
  reason           TEXT,
  created_at       INTEGER NOT NULL
);

-- 5) 产物
CREATE TABLE IF NOT EXISTS channel_artifacts (
  artifact_id      TEXT PRIMARY KEY,
  task_id          TEXT,
  type             TEXT NOT NULL,               -- text|image|screenshot|report|readback
  name             TEXT NOT NULL,
  rel_path         TEXT NOT NULL,               -- data/channel/artifacts/...
  sha256           TEXT NOT NULL,
  bytes            INTEGER NOT NULL,
  mime             TEXT,
  expires_at       INTEGER,
  created_at       INTEGER NOT NULL
);

-- 6) 审计（追加写，哈希链）
CREATE TABLE IF NOT EXISTS channel_audit (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  ts               INTEGER NOT NULL,
  actor_type       TEXT NOT NULL,
  actor_id         TEXT NOT NULL,
  action           TEXT NOT NULL,
  task_id          TEXT,
  tool             TEXT,
  args_digest      TEXT,
  result_code      TEXT,
  detail_json      TEXT NOT NULL DEFAULT '{}',
  prev_hash        TEXT,
  hash             TEXT NOT NULL
);

-- 7) 限流桶
CREATE TABLE IF NOT EXISTS channel_rate_buckets (
  bucket_key       TEXT PRIMARY KEY,
  tokens           REAL NOT NULL,
  updated_at       INTEGER NOT NULL
);

-- 8) 设备（RPA）
CREATE TABLE IF NOT EXISTS channel_devices (
  device_id        TEXT PRIMARY KEY,
  name             TEXT NOT NULL,
  kind             TEXT NOT NULL,               -- windows_vm|phone|mini_pc
  account_id       TEXT,
  agent_version    TEXT,
  status           TEXT NOT NULL DEFAULT 'offline', -- online|offline|busy|risk
  last_heartbeat   INTEGER,
  screen_state     TEXT,                        -- locked|unlocked|unknown
  proxy_ref        TEXT,
  created_at       INTEGER NOT NULL
);
```

**迁移与回滚**：
- `python -m ccp.channel.migrate --db data/channel.db`：建表 + 写 `schema_meta(channel_schema_version=1)`；重复执行不报错、不丢数据。
- 回滚：`--rollback-to 0` 只删新建的 8 张表（需 `--yes`），先备份到 `data/backups/channel-<ts>.db`。`ccp.db` 不受影响。
- 备份：每日 03:00 `VACUUM INTO`；保留 14 天；恢复演练每版本一次。

### 6.3 官方 API 适配器

| 适配器 | 认证 | 关键接口 | 注意 |
|---|---|---|---|
| `douyin-official` | OAuth2 client_token / 用户授权 access_token | 搜索、作品、评论、私信、图文发布 | 权限需企业号申请；搜索有上限；私信 48h 窗口 |
| `xhs-official` | OAuth2 授权码 | 笔记搜索/详情/评论、发布、点赞 | 专业号权限有限；发布字段严格（标题 20 字） |
| `wecom-official` | corpid + secret → access_token | 客户/客户群、消息、客户朋友圈任务 | 成员需在客户朋友圈范围；会话存档需单独开通 |

**统一适配器接口**（Python Protocol）：

```python
class ChannelAdapter(Protocol):
    name: str
    platform: str
    channel_mode: str

    async def capabilities(self, account_id: str) -> list[str]: ...
    async def preflight(self, account_id: str, action: str, args: dict) -> Preflight: ...
    async def execute(self, step: Step, ctx: TaskContext) -> StepResult: ...
    async def readback(self, step: Step, ctx: TaskContext) -> Readback: ...
    async def compensate(self, step: Step, ctx: TaskContext) -> Compensate: ...
```

- `preflight` 必须校验账号身份（读昵称/uid）、能力、配额、内容合规；失败在 `queued` 前返回，不建平台副作用。
- `execute` 只做一次平台调用；重试由编排器控制，适配器不内建无限重试。
- `readback` 必须回读平台真实状态（作品 id/评论 id/朋友圈任务 id），不能只看 HTTP 200。
- `compensate` 按动作实现：删作品/删评论/撤回/取消点赞/删朋友圈；不支持则返回 `not_supported`，任务标 `failed` + `rollback_pending`。

**官方 API 细节**：
- token 缓存按 `account_id`，提前 5 分钟刷新；刷新失败不阻塞读，写操作直接 `unavailable`。
- 平台 5xx/超时：可重试；4xx 参数/内容/权限：不可重试；429：按 `Retry-After`。
- 每个请求带 `X-Request-Id`（本地 trace_id），平台返回的 request_id 落 `evidence.adapter_trace_id`。
- 响应原文落 `data/channel/raw/<date>/<task_id>/<step>.json`，默认保留 7 天，含个人信息时按隐私策略脱敏。

### 6.4 RPA 适配器与设备隔离

**架构**：

```
ccp-channel-mcp ──WS/JSON-RPC 8791──► device-agent（每设备一个）
                                          │
                                          ├─ ADB / WinAppDriver / UI Automation
                                          ├─ 抖音/小红书/微信 App（已登录）
                                          └─ 截图 + 读回 + 风控检测
```

**隔离硬规则**：
1. **1 账号 1 设备 1 登录态**；设备不共享、不切号、不共用剪贴板。
2. 每台设备独立 Windows 用户/手机分身；独立代理出口（可选）；时区/语言与账号历史一致。
3. 设备注册表 `channel_devices`；`device_id` 与 `account_id` 一对一；派工前校验绑定。
4. agent 只监听内网/本机，token 独立；主进程不能直接 shell 到设备。
5. 设备离线/锁屏/风控 → 任务 `waiting_approval`，不自动换设备重试（换设备=换环境，风险更高）。

**RPA 执行步骤（以发布为例）**：
1. `preflight_device`：心跳、电量/网络、锁屏、App 版本、账号 uid/昵称读回。
2. `open_composer`：进入发布页；截图。
3. `fill_content`：标题/正文/话题；图片通过 ADB push 到相册后选择；每步截图。
4. `submit`：点击发布；等待 3–8 秒随机。
5. `readback`：进“我”的作品列表，读最新一条的标题/时间/封面；截图 + OCR/控件文本。
6. `emit_artifact`：截图、回读 URL/截图路径、耗时。
7. 任一步出现验证码/滑块/风险提示 → 截图 → `waiting_approval(manual_captcha)` → 通知老板。

**验证码/风控**：
- **不自动破解**验证码（违反平台条款，也不可靠）。
- 人工步骤：老板在设备上完成验证 → 回 Chatbot 点“已处理，继续” → 任务从 `waiting_approval` 回 `queued`，从当前步骤继续（不重头）。
- 连续 2 次风控 → 账号 `risk_state=challenge`，暂停该账号 24h；连续 3 次 → `blocked`，需人工复核。
- 设备 agent 每次动作前检测“是否在目标 App/目标账号/是否弹窗”，不满足即停，不盲点。

**RPA 限速**：动作间隔 8–15 秒随机；发布 30 分钟间隔；夜间 23:00–08:00 不执行写操作（除非老板显式定时）。

### 6.5 失败回滚

| 动作 | 回滚方式 | 可回滚窗口 | 失败处理 |
|---|---|---|---|
| 抖音图文发布 | 官方删除作品 / RPA 删除 | 发布后 24h（以平台为准） | 删除后回读 404 → `rolled_back`；否则 `failed` + `rollback_pending` |
| 抖音评论回复 | 删除评论 | 24h | 同上 |
| 抖音私信 | 撤回（若平台支持） | 2 分钟 | 不支持则 `failed` + 人工 |
| 小红书发布 | 删除笔记 | 24h | 同上 |
| 小红书评论 | 删除评论 | 24h | 同上 |
| 小红书点赞 | 取消点赞 | 立即 | 直接 `rolled_back` |
| 企业微信朋友圈 | 删除朋友圈任务/内容 | 24h | 以企业微信接口为准 |
| 个人微信朋友圈 | 删除（RPA） | 30 分钟 | 超时 `failed` + 人工 |

**回滚状态规则**：
- `rolled_back` 只在“平台回读确认已不存在/已取消”后才写；HTTP 200 不算。
- 回滚失败 → 任务保持 `failed`，`error.code=rollback_failed`，`result.rollback_pending=true`，告警。
- 回滚本身写审计，审批人=发起回滚的人；回滚不需要二次内容审批，但需要 `channel:approve` scope。

### 6.6 幂等键

| 层级 | 键 | 作用 |
|---|---|---|
| API/MCP | `idempotency_key`（调用方） | 同 key 返回同 `task_id`；DB UNIQUE |
| 服务端 | `dedupe_key = sha256(platform|account|action|normalized_args)` | 24h 内同内容重复提交 → 返回已有任务，`deduplicated=true` |
| 适配器 | `adapter_request_id` | 平台支持 request id 时透传；不支持则本地生成 |
| RPA | `readback_marker` | 发布前查“最近 10 分钟同标题/同首图”是否已存在；存在则不重复发 |

**规则**：
- 写工具缺 `idempotency_key` → `invalid_params`，不自动生成（避免调用方以为可重试）。
- `dedupe_key` 命中但原任务 `failed` → 允许新建（`parent_task_id` 指向原任务），不返回失败任务。
- 发布类 dedupe 窗口 7 天；互动类 24h；读类不做 dedupe（只做缓存 60 秒）。
- 幂等不等于“防重内容”：同一文案发两个不同账号是合法任务，`dedupe_key` 含 `account_id`。

---

## 7. D. 编排

### 7.1 队列与并发

**队列就是 `channel_tasks` 表**，不引入 Redis/Celery（单机、SQLite 足够；少一个组件少一个故障点）。

**取任务 SQL（单写者）**：

```sql
SELECT task_id FROM channel_tasks
WHERE state = 'queued'
  AND (next_retry_at IS NULL OR next_retry_at <= :now)
  AND (scheduled_at IS NULL OR scheduled_at <= :now)
ORDER BY CASE priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 WHEN 'P2' THEN 2 ELSE 3 END,
         created_at ASC
LIMIT 1;
```

**并发模型**：

| 层级 | 并发 | 原因 |
|---|---|---|
| 全局 worker | 4 | 4 个平台/账号可并行；再多 SQLite 写竞争收益低 |
| 单账号 | 1 | 同一账号串行，避免 RPA 抢焦点/官方限速 |
| 单设备 | 1 | RPA 设备同一时刻只能做一个动作 |
| 单平台写 | 官方 2 / RPA 1 | 平台侧限速留余量 |

- P0 单进程，账号级 `asyncio.Lock`；进程重启后锁自然释放，任务从 `running` 回 `queued`（`attempts` 不增，视为中断重试）。
- P3 多实例时加 `lease_owner` / `lease_until` 两列做数据库租约；本期不实现。
- `scheduled_at` 只做“到点入队”，不保证准点；误差 ≤60 秒。

### 7.2 状态机（严格 6 态 + cancelled）

```
                    ┌──────────────┐
         建任务 ───► │   queued     │ ◄── 重试/审批通过/人工处理完
                    └──────┬───────┘
                           │ worker 取到，账号/配额校验通过
                           ▼
                    ┌──────────────┐
                    │   running    │
                    └──┬────┬───┬──┘
        需要审批/验证码/ │    │   │ 全部步骤成功 + 回读一致
        账号风控/配额    │    │   └──────────────► ┌───────────┐
                         ▼    │ 不可重试错误        │ succeeded │
              ┌────────────────┐│                    └─────┬─────┘
              │ waiting_approval││ 可重试且未超限            │ 回滚且回读确认
              └───────┬────────┘│                          ▼
                      │         ▼                    ┌─────────────┐
                      │   ┌──────────┐               │ rolled_back │
                      │   │  failed  │               └─────────────┘
                      │   └──────────┘
                      │ 批准 → queued
                      └ 拒绝/过期 → failed
```

**状态定义**：

| 状态 | 含义 | 是否终态 | 允许的下一步 |
|---|---|---|---|
| `queued` | 已建，等 worker/审批/定时/配额 | 否 | `running` / `waiting_approval` / `cancelled` |
| `running` | 正在执行某个步骤 | 否 | `succeeded` / `failed` / `waiting_approval` / `queued`（重试） / `rolled_back` |
| `waiting_approval` | 等内容审批、人工验证码、账号复核、配额窗口 | 否 | `queued` / `failed` / `cancelled` |
| `succeeded` | 所有步骤成功且回读一致 | 是 | `rolled_back`（窗口内） |
| `failed` | 不可重试或重试耗尽 | 是 | 人工新建重试任务（新 task_id） |
| `rolled_back` | 平台回读确认已撤销 | 是 | 无 |
| `cancelled` | 人工取消 | 是 | 无 |

**转移守卫（服务端强制，非法转移返回 `invalid_transition`）**：

| from | event | to | 守卫 |
|---|---|---|---|
| `queued` | 风险=high 且无有效 approval | `waiting_approval` | `content_sha256` 非空 |
| `queued` | worker 取到 | `running` | 账号 active、配额足、设备在线 |
| `queued` | 配额不足 | `queued` | 设 `next_retry_at`=次日 00:05，`wait_reason=quota` |
| `waiting_approval` | approve | `queued` | token 未过期、未使用、`args_hash` 一致 |
| `waiting_approval` | reject / 过期 | `failed` | 写 `error_code` |
| `running` | 步骤全成功 + readback ok | `succeeded` | 必须有 readback 证据 |
| `running` | 可重试错误且 `attempts < max` | `queued` | 设退避 |
| `running` | 不可重试 / 超限 | `failed` | |
| `running` | 需要人工 | `waiting_approval` | 带 `wait_reason` + 截图 |
| `running` | 补偿全部成功 | `rolled_back` | 回读确认 |
| `succeeded` | rollback | `rolled_back` | 窗口内、动作支持 |
| 任意非终态 | cancel | `cancelled` | 写审计 |

**禁止**：`succeeded → running`、`failed → running`、`rolled_back → *`、`cancelled → *`。重试一律新建任务（`parent_task_id`），保留原任务证据。

### 7.3 重试、去重、配额

**重试**：

| 错误类型 | 例子 | 策略 |
|---|---|---|
| 网络/超时/5xx | 连接重置、平台 502 | 退避 30s / 2m / 10m，最多 3 次 |
| 429 | `rate_limited` | 按 `Retry-After`，最多 5 次，累计 ≤30 分钟 |
| 设备离线/锁屏 | RPA agent 心跳断 | 退避 60s，最多 3 次；仍失败 → `waiting_approval(account_risk)` |
| 权限/参数/内容 | 401/403/400、审核拒绝 | **不重试**，直接 `failed` |
| 审批过期 | token expired | 回 `waiting_approval`，重新审批，不计 attempts |
| 回读不一致 | 发布 200 但作品列表找不到 | 不重发；转 `waiting_approval(verify_required)`，人工确认 |

**去重**：
- `idempotency_key`：强一致，DB UNIQUE；同 key 直接返回原任务。
- `dedupe_key`：24h（互动）/7d（发布）窗口；命中且原任务非 failed → 返回原任务 + `deduplicated=true`。
- 内容级：同一 `content_sha256` + 同账号 + 同平台 7 天内只允许 1 次发布（防手滑重发）；跨账号允许。

**配额**：
- 账号级日限（见 5.7）；平台级分钟限；设备级小时限。
- 入队时预检、执行前复检（防止排队期间配额被别的任务用掉）。
- 配额用尽 → 任务留在 `queued`，`next_retry_at` 次日 00:05，`wait_reason=quota`；不算失败，不告警（除非积压 >50）。
- 配额账本落 `channel_rate_buckets`，按 `Asia/Shanghai` 自然日重置。

### 7.4 审计

**每次状态变更、审批、工具调用、回滚都写一条**：

```json
{
  "ts": 1763...,
  "actor_type": "mengbot",
  "actor_id": "mengbot:azce",
  "action": "task.approve",
  "task_id": "tsk_7f3a...",
  "tool": null,
  "args_digest": "sha256:...",
  "result_code": "ok",
  "detail": {"decision": "approve", "content_sha256": "9c2e..."},
  "prev_hash": "sha256:...",
  "hash": "sha256:..."
}
```

- `hash = sha256(prev_hash + canonical_json(entry))`；`prev_hash` 指向上一条；每日 00:00 写 `anchor` 到 `data/channel_audit.anchor`。
- 校验命令：`python -m ccp.channel.audit --verify` → 输出 `OK <n> entries` 或 `FAIL at id=<id>`；篡改一行即可检出。
- 审计查询 API：`GET /api/channel/audit?task_id=&actor=&since=&cursor=`（只读，需 `admin:audit`）。
- 保留：审计 365 天；原始请求/响应 7 天；产物按类型 30–180 天；个人信息可删除（删除动作本身写审计）。

### 7.5 LLM 边界

| LLM 可以做 | LLM 不可以做 |
|---|---|
| 写文案、标题、话题、图片 prompt | 改任务状态 |
| 生成评论/私信回复草稿 | 签发审批 token |
| 判断意图、优先级建议 | 直接调用 high 风险写工具 |
| 读采集数据做分析/评分 | 绕过配额/限速 |
| 选择模板/拆步骤（产出计划） | 决定“发布成功”（只能由 readback 决定） |

**确定性边界**：
- LLM 产出的计划必须转成 `steps[]`，每步有 `name/adapter/args`；服务端校验 schema 后才建任务。
- 内容先落 artifact，算 sha256；审批绑定 hash；执行读同一份 artifact。内容变 → hash 变 → 旧审批失效。
- LLM 调用失败：任务在 `running` 的 `generate_content` 步骤失败 → `failed`，不进入发布步骤。
- LLM 不参与重试决策；重试策略是代码常量。

### 7.6 `dispatch.*` 工具（8 个，编排面）

| 工具 | 入参 | 出参 | 风险 |
|---|---|---|---|
| `dispatch.create_task` | `{title, intent, platform, account_id, steps[], priority?, idempotency_key, scheduled_at?, content_artifact_id?}` | `{task_id, state, approval_required}` | write |
| `dispatch.get_task` | `{task_id, include_steps?, include_artifacts?}` | Task 全量（脱敏） | read |
| `dispatch.list_tasks` | `{state?, platform?, account_id?, since?, cursor?, limit?}` | `{items[], next_cursor}` | read |
| `dispatch.approve` | `{task_id, decision, content_sha256, reason, confirm_word}` | `{approval_id, approval_token, expires_at}` | approve |
| `dispatch.cancel` | `{task_id, reason}` | `{state}` | write |
| `dispatch.retry` | `{task_id, only_failed?}` | `{new_task_id}` | write |
| `dispatch.rollback` | `{task_id, reason, confirm}` | `{state, readback}` | approve |
| `dispatch.emit_artifact` | `{task_id?, type, name, content?|path?, mime?}` | `{artifact_id, sha256, bytes}` | write |

> 这 8 个工具与渠道 20 个工具同进程、同鉴权；`dispatch.approve` 只认 `channel:approve`。机读 schema 见 `mcp-tools-v1.5.0.json` 的 `dispatch` 分组（附录 A 给清单，完整 schema 以 JSON 为准）。

---

## 8. E. 协议能力矩阵

### 8.1 官方 QQ vs 个人 QQ（SnowLuma 2.4.2 / OneBot v11）

| 维度 | 官方 QQ | 个人 QQ（SnowLuma 2.4.2） |
|---|---|---|
| 接入 | QQ 开放平台 WebSocket，AppID/AppSecret | 本机 QQ 客户端注入 hook，OneBot v11 HTTP/WS |
| 身份/会话 | `group_openid` / `user_openid` | 真实群号 / QQ 号 |
| 收消息 | 群 @ 机器人、私聊；需在开放平台开事件 | 全量群/私聊消息（受策略过滤） |
| 主动消息 | 被动回复 5 分钟内；主动群发需申请，默认无 | 基本不受限（受账号风控） |
| 群管理 | 群信息有限；无成员全量 | 群列表、成员、禁言、名片、公告、撤回 |
| 媒体 | 富媒体上传，类型受权限限制 | 图/语音/文件，能力取决于协议端 |
| 发布 | 无“作品发布”概念 | 无 |
| 风险 | 低（平台允许） | 中高（封号、协议端失效、QQ 更新） |
| 工具前缀 | `qq_official.*`（复用现有 `official.py`） | `onebot.*`（复用现有 `onebot.py`） |
| 现有代码 | `bots.mode='official'` → `adapters/official.py` | `bots.mode='dream'` → `adapters/onebot.py` |
| 适用 | 对外产品、合规场景 | 自己的号、内部群、值班 |

**QQ 官方能力清单（以已授权权限为准）**：
- `message.send`（被动回复 / 已申请主动）
- `message.recall`（如平台开放）
- `group.info`（群基本信息）
- `member.get`（仅 @ 触发用户，非全量）
- `media.upload`（图片/文件，按权限）
- **不支持**：朋友圈、作品发布、任意加群、全量成员导出

**个人 QQ 能力清单（OneBot v11 实测/文档）**：
- `message.send`（群/私聊，文本/图片/语音/文件）
- `message.recall`、`message.get`
- `group.list`、`group.member.list`、`group.info`
- `group.ban`、`group.card.set`、`group.notice.send/get`
- `friend.list`、`login.info`、`status`
- **不支持**：作品发布、朋友圈；能力受协议端版本与 QQ 客户端限制

### 8.2 社交平台：官方 vs RPA

| 平台/协议 | 接入 | 能读 | 能写 | 审批 | 风险 | 阶段 |
|---|---|---|---|---|---|---|
| 抖音企业号（official） | open.douyin.com OAuth | 作品搜索/详情/评论/用户 | 图文发布、评论回复、私信 | 发布/评论/私信逐次 | 低（需权限） | P0 |
| 抖音个人号（rpa） | 设备 agent + App | 首屏搜索/评论/用户 | 图文发布、评论、私信、点赞 | 逐次 + 设备确认 | 高 | P2，默认关 |
| 小红书专业号（official） | 开放平台 OAuth | 笔记搜索/详情/评论/用户 | 图文发布、评论、点赞 | 发布/评论逐次；点赞配额内 | 中（权限少） | P1 |
| 小红书个人号（rpa） | 设备 agent + App | 首屏搜索/评论 | 图文发布、评论、点赞 | 逐次 | 高 | P2，默认关 |
| 企业微信（official） | qyapi.weixin.qq.com | 客户/客户群/消息/标签 | 客户消息、客户朋友圈 | 朋友圈逐次 | 低 | P2 |
| 个人微信（rpa） | 设备 agent + PC 微信 | 会话/消息（首屏） | 私聊/群聊、朋友圈 | 逐次 + 设备确认 | 极高 | P3，默认关 |

**关键事实（截至 2026-11-23，来源见文末）**：
- 抖音开放平台的企业号有「互动管理（企业号）」「评论管理」「私信管理」权限；普通用户/个人号没有等价的开放发布能力。权限需企业号认证 + 应用申请。
- 小红书开放平台面向商家/专业号提供笔记与评论接口；个人号没有官方发布 API。
- 企业微信有「发表内容到客户朋友圈」官方接口（`add_moment_task` / `get_moment_task_result`）；个人微信没有官方朋友圈 API。
- 因此：“朋友圈发布”必须区分企业微信客户朋友圈（官方）与个人微信朋友圈（RPA）；“抖音/小红书发布”同理。

### 8.3 新建机器人：协议如何映射权限与接口

**QQ 机器人创建流程（现有能力扩展）**：

| 步骤 | 字段 | 说明 |
|---|---|---|
| 1 选平台 | `platform=qq` | 目前只支持 QQ；后续可加 |
| 2 选协议 | `mode=official` / `mode=dream` | **创建后不可改**；UI 明示 |
| 3 填凭据 | official: AppID/AppSecret；dream: 绑定本机 QQ | 凭据存 `credential_ref`，不落明文 |
| 4 能力预览 | 显示该协议“可做/不可做”清单 + 风险 | 来自能力注册表，不是硬编码文案 |
| 5 创建 | 写 `bots` + `capabilities` | 触发能力探测 |

**能力注册表**（代码常量，UI 与派工共用）：

```python
CAPABILITIES = {
    ("qq", "official"): ["message.send", "message.recall", "group.info", "media.upload"],
    ("qq", "dream"):    ["message.send", "message.recall", "group.list", "group.member.list",
                         "group.ban", "group.card.set", "group.notice", "media.upload"],
    ("douyin", "official"): ["search.works", "work.get", "comment.list", "user.get",
                             "comment.reply", "dm.send", "publish.image"],
    ("douyin", "rpa"):      ["search.works", "work.get", "comment.list", "user.get",
                             "comment.reply", "dm.send", "publish.image", "like"],
    ("xhs", "official"):    ["search.notes", "note.get", "comment.list", "user.get",
                             "publish.image", "comment.create", "like"],
    ("xhs", "rpa"):         ["search.notes", "note.get", "comment.list", "user.get",
                             "publish.image", "comment.create", "like"],
    ("wechat", "official"): ["conversation.list", "message.list", "features.score",
                             "moments.publish"],
    ("wechat", "rpa"):      ["conversation.list", "message.list", "features.score",
                             "moments.publish", "message.send"],
}
```

**权限 scope 映射**：

| 协议 | 读 scope | 写 scope | 审批 scope |
|---|---|---|---|
| `qq/official` | `qq:read` | `qq:message:send` | —（QQ 不涉及公开内容发布） |
| `qq/dream` | `qq:read` | `qq:message:send` `qq:group:admin` | — |
| `douyin/official` | `channel:read:douyin` | `channel:write:douyin` | `channel:approve` |
| `douyin/rpa` | `channel:read:douyin` | `channel:write:douyin` `channel:rpa` | `channel:approve` |
| `xhs/official` | `channel:read:xhs` | `channel:write:xhs` | `channel:approve` |
| `xhs/rpa` | `channel:read:xhs` | `channel:write:xhs` `channel:rpa` | `channel:approve` |
| `wechat/official` | `channel:read:wechat` | `channel:write:wechat` | `channel:approve` |
| `wechat/rpa` | `channel:read:wechat` | `channel:write:wechat` `channel:rpa` | `channel:approve` |

**路由规则**：
- 派工请求带 `account_id`；服务端查账号的 `platform + channel_mode`，选适配器。
- 工具名不变（`douyin.publish`），但 `channel_mode=rpa` 时走 RPA 适配器，限速/审批/风险提示不同。
- 账号能力不含该动作 → `unsupported_capability`，附带 `required_mode`（例如“需要企业号官方权限”）。
- 不允许“官方失败自动降级 RPA”：降级必须人工改任务（`channel_mode` 不可变，需新建账号），否则会在老板不知情时换号/换环境。

---

## 9. F. 分阶段 P0/P1/P2/P3

### 9.1 首发平台选择：抖音企业号图文

| 候选 | 优势 | 劣势 | 结论 |
|---|---|---|---|
| 抖音企业号图文 | 老板 2/3/5 都指向抖音；图文无视频依赖；官方权限边界清楚；搜索/评论/发布同一套 OAuth | 企业号认证 + 应用权限 5–15 工作日 | **P0** |
| 小红书专业号图文 | 图文产品形态更简单；标题/正文/图片字段少 | 开放平台权限更窄；发布接口可得性不确定 | P1 |
| 微信客户朋友圈 | 官方 API 稳定；客户资产价值高 | 需要企业微信认证/客户联系权限；与“抖音优先”不一致 | P2 |

**决策门（W1 周五 12:00）**：首发平台已定抖音（D3）。若抖音企业号认证/应用权限在 12/01 前无实质进展，P0 仍用抖音假适配器交付，不自动换首发；是否把小红书提到 P0 由 CEO 重新定案，届时架构不变、排期 +3 天。

### 9.2 里程碑

| 阶段 | 版本 | 主题 | 时间 | 工作日 | 交付物 | 主责 | 依赖 |
|---|---|---|---|---|---|---|---|
| P0 | v1.5.0 | 调度台 + 抖音官方图文闭环 | 11/24–12/05 | 10 | 8 表迁移；`ccp-channel-mcp` 20 渠道 + 8 编排工具；编排器 6 态；抖音官方读 + 图文发布；`#/dispatch` MVP；假适配器 14/14；20 条 AC | 阿拓/阿构/阿绘/阿验 | 抖音企业号认证、应用权限（外部） |
| P0.5 | v1.5.1 | 真实账号 UAT（老板授权） | 12/08–12/09 | 2 | 1 次真实图文发布 + 回读 + 回滚演练；老板签字 | 阿验/阿策 | 老板逐次授权、真实账号 |
| P1 | v1.6.0 | 小红书 + 互动自动回复 | 12/08–12/19 | 10 | 小红书官方读 + 发布/评论/点赞；抖音评论回复/私信；自动回复策略（草稿→审批→发）；调度页完整 | 阿拓/阿构/阿验 | 小红书专业号、抖音互动权限 |
| P2 | v2.0.0 | 微信 + RPA 灰度 | 12/22–01/09 | 12 | 企业微信会话/特征/客户朋友圈；RPA 设备 agent；抖音/小红书个人号适配器（默认关）；验证码人工流 | 阿拓/阿构/阿验 | 企业微信认证、CEO 书面批（D2）、设备（真实接入才买） |
| P3 | v2.1+ | 编排模板与规模化 | 01/12 起 | 持续 | 6 个流程模板；批次窗口授权（仅议题，P3 再谈）；多设备矩阵；成本看板 | 全组 | P2 稳定运行 2 周 |

### 9.3 排期（周视图）

| 周 | 日期 | 阿拓 | 阿构 | 阿绘 | 阿验 | 里程碑 |
|---|---|---|---|---|---|---|
| W0 | 11/23 | 多 QQ 收尾 | 多 QQ 收尾 | v1.4 评审 | 多 QQ 回归 | 本设计定稿 |
| W1 | 11/24–11/28 | 渠道 DB/编排骨架 50%，QQ 收尾 50% | `#/dispatch` 静态页 | 调度页交互稿（2 天） | AC 草案 + 假适配器 | 迁移/工具清单冻结 |
| W2 | 12/01–12/05 | 抖音官方适配器 + 编排 80% | 调度页联调 | 审批模态/空态 | AC-01~20 跑通 | v1.5.0 候选 |
| W3 | 12/08–12/12 | 小红书读 + 互动 | 调度页完整 | 产物/审计视图 | 小红书契约测试 | P1 中段 |
| W4 | 12/15–12/19 | 小红书写 + 自动回复 | 批量/筛选 | 交互走查 | 全量回归 | v1.6.0 |
| W5 | 12/22–12/26 | 企业微信 + RPA agent | 设备页/人工接管 | RPA 风险提示 | RPA 假设备 | P2 中段 |
| W6 | 12/29–01/02 | RPA 适配器 + 风控 | 设备隔离 | — | 故障注入 | P2 后段 |
| W7 | 01/05–01/09 | 稳定性/配额/回滚 | 联调 | — | 全量 + 演练 | v2.0.0 |

> 12/01 前阿拓仍以多 QQ 收尾为主；W1 的渠道工作按 50% 计。若多 QQ 延期超过 12/03，P0 整体顺延，不顺延 P1 的开始日期（压缩 P0 范围，不压缩质量）。

### 9.4 外部依赖（审批单列，关键路径）

| # | 依赖 | 用途 | 周期（工作日） | 谁办 | 最晚启动 | 阻塞 |
|---|---|---|---|---|---|---|
| D1 | 抖音企业号认证 | 抖音开放平台企业能力 | 3–5 | 老板/运营 | 11/24 | P0 真发 |
| D2 | 抖音应用创建 + 互动管理/私信/发布权限 | 评论、私信、图文发布 | 5–15 | 阿拓提申请，老板盖章 | 11/24 | P0/P1 |
| D3 | 小红书专业号认证 | 小红书开放平台 | 5–10 | 老板/运营 | 12/01 | P1 |
| D4 | 小红书应用 + 笔记/评论权限 | 搜索、发布、评论 | 5–15 | 阿拓 | 12/01 | P1 |
| D5 | 企业微信认证 + 客户联系/客户朋友圈 | 会话、特征、朋友圈 | 1–3 | 老板 | 12/15 | P2 |
| D6 | 个人号 RPA 风险确认书 | 开启 RPA 的前提 | CEO 书面批（D2） | 小梦 | 12/15 | P2 |
| D7 | 2 台 RPA 设备 + 独立网络 | 个人号灰度 | 采购 3–5 | 阿构 | 12/15 | P2 |

**审批风险**：D2/D4 是外部不可控，最坏 15 个工作日。对策：
- 代码对“假适配器”交付，真实适配器后接；P0 验收不依赖真权限。
- 真权限下来后只做 1 次 sandbox/真实 UAT，不重跑全量。
- 若 D2 在 12/05 前未下，v1.5.0 仍可发（功能开关关闭），但“抖音真发布”标“未验证”，不对外承诺。

### 9.5 发版节奏与开关

| 版本 | tag | 窗口 | 默认开关 | 回滚点 |
|---|---|---|---|---|
| v1.5.0 | `v1.5.0` | 12/05 02:00–04:00 | `CCP_CHANNEL=0`（全关）；`CCP_CHANNEL_WRITE=0`；`CCP_CHANNEL_RPA=0` | 上一 tag `prod-stable-v1.2.3` |
| v1.5.1 | `v1.5.1` | 12/09 02:00–04:00 | 抖音读开；写仅老板账号白名单 | v1.5.0 |
| v1.6.0 | `v1.6.0` | 12/19 02:00–04:00 | 抖音/小红书读开；写白名单 | v1.5.1 |
| v2.0.0 | `v2.0.0` | 01/09 02:00–04:00 | 微信读开；RPA 仍关 | v1.6.0 |

- 新功能默认关闭是硬规则：发版不等于开功能；开功能要单独审批（老板 + 阿验证据）。
- 生产 `D:\Chatbot\app` 只在发版窗口动；平时全部在 staging `D:\Chatbot\staging`（8788）与独立 8790 验证。
- 渠道进程与 8787 控制面分开部署；渠道故障不影响 QQ 收发。

---

## 10. G. 风险与降级

### 10.1 风险表

| # | 风险 | 概率 | 影响 | 触发信号 | 缓解 | 降级 | 主责 |
|---|---|---|---|---|---|---|---|
| R1 | 个人号封号 | 高 | 高（老板资产） | 登录异常、验证码、限流、作品被删 | 官方优先；1 账号 1 设备；日限；夜间不写；风控即停 | 半自动：MengBot 出稿，老板手动发 | 阿策/老板 |
| R2 | 反爬/风控升级 | 高 | 中 | 403/验证码/空结果率突增 | 官方 API；低频；随机延迟；不绕验证码 | 关闭该平台采集，只保留官方 | 阿拓 |
| R3 | 官方权限不批/延迟 | 中 | 高 | 申请 15 工作日无进展 | 11/24 即申请；假适配器交付；备选平台 | 换首发平台，架构不变，+3 天 | 阿策 |
| R4 | 隐私/PIPL 违规 | 中 | 高 | 未脱敏日志、超期保留、越权读 | 最小必要；脱敏；90 天；境内存储；审计 | 关闭采集/删除数据 | 阿策 |
| R5 | 平台条款/法律风险 | 中 | 高 | 律师意见、平台警告 | 官方 API；不做批量 RPA；法务审 | 停 RPA，只做官方 + 半自动 | 老板/法务 |
| R6 | 发错号/误发 | 中 | 高 | 账号身份不匹配、内容 hash 不符 | `account_id` 必填；发布前读回昵称/uid；审批绑 hash | 回滚删除；审计追责 | 阿拓 |
| R7 | 审批疲劳 | 高 | 中 | 待批积压、审批时长 >5 分钟 | 任务卡汇总；模板；批量预览 | 降低发布频次；P3 评估批次窗口 | 阿绘/阿策 |
| R8 | 采集数据不完整 | 高 | 中 | 搜索结果 < 预期、评论只首屏 | `coverage` 标注；不承诺全量；多源交叉 | 只做样本分析，不出“全量报告” | 阿策 |
| R9 | 成本超支 | 中 | 低 | LLM/代理/设备费用超预算 | 配额；预算告警；按账号核算 | 降频/停非核心平台 | 阿策 |
| R10 | 与 QQ 线抢人 | 高 | 高 | v1.4 延期、阿拓被双线拉扯 | 12/01 前阿拓 50% 上限；P0 范围可砍 | P1 顺延，不压缩 P0 质量 | 小梦 |

### 10.2 半自动降级（没有 API 也能交付）

这是本设计最重要的兜底：**任何平台、任何权限状态下，产品都能以“半自动”运行**。

```
MengBot 生成内容 → 落 artifact → 任务卡显示“复制文案/下载图片”
   → 老板在手机上手动发布 → 回 Chatbot 点“已发布” → 粘贴作品链接/截图
   → 任务 succeeded（result.mode=manual）→ 审计留痕
```

| 能力 | 全自动 | 半自动 | 纯人工 |
|---|---|---|---|
| 采集 | 官方 API | RPA 首屏 | 手工复制 |
| 发布 | 官方 API / RPA | 复制文案 + 图片包，老板发 | 老板自己写 |
| 互动 | 官方 API / RPA | 草稿 + 一键复制，老板回 | 老板自己回 |
| 分析 | MengBot 读采集数据 | 老板贴截图/文本 | 老板口述 |

- 半自动不是“失败态”，是正式降级路径；任务 `result.mode` 区分 `auto` / `manual`，报表分开统计。
- 半自动不消耗平台配额，不触发风控；适合个人号、权限未下、账号异常时。
- 降级由老板在任务卡上点“改半自动”，或系统在 RPA 风控时自动建议；不自动切换（避免老板不知情）。

### 10.3 合规与隐私

| 项 | 做法 |
|---|---|
| 法律基础 | 客户沟通内容处理需告知/同意；企业微信会话存档需单独开通并告知 |
| 最小必要 | 只采与意向分析相关的字段；不采通讯录、位置、支付信息 |
| 脱敏 | 手机号/身份证/银行卡/地址在入库前打码；日志只存摘要 |
| 保留 | 消息原文 90 天；特征 180 天；审计 365 天；产物 30–180 天 |
| 删除 | 支持按客户/会话删除；删除写审计；备份 14 天内可覆盖 |
| 存储 | 境内单机；不上传第三方 LLM 的原始私聊全文（只传脱敏摘要/必要上下文） |
| 访问 | 读/写/审批三 token；`channel:read:raw` 单独授权；所有读取写审计 |
| 平台条款 | 官方 API 优先；RPA 不做批量、不绕验证码、不伪造设备；上线前法务过一遍 |

---

## 11. H. 工作量拆分与“影响大吗”

### 11.1 按工作流

| 工作流 | 内容 | 人日 | 占比 | 主责 |
|---|---|---:|---:|---|
| 总调度台 | 任务模型/API、`#/dispatch` 页、审批模态、产物视图 | 14 | 20% | 阿绘 3 / 阿构 6 / 阿拓 5 |
| 渠道 MCP 采集 | 20 渠道工具 schema（+8 编排）、3 平台只读适配器、契约测试 | 16 | 23% | 阿拓 13 / 阿验 3 |
| 编排 | 队列、6 态状态机、重试/去重/配额/审计 | 11 | 15% | 阿拓 9 / 阿构 2 |
| 发布/互动适配 | 抖音/小红书/企业微信官方 + 3 套 RPA + 设备 agent | 22 | 31% | 阿拓 12 / 阿构 6 / 阿验 4 |
| 验收/回归/文档 | 20 条 AC、假适配器、全量回归、演练 | 8 | 11% | 阿验 6 / 阿策 2 |
| **合计** | | **71** | **100%** | |

### 11.2 按人

| 人 | 人日 | 占比 | 主要块 | 冲突 |
|---|---:|---:|---|---|
| 阿拓 | 39 | 55% | MCP、编排、适配器 | 多 QQ 收尾（12/01 前 50% 上限） |
| 阿构 | 14 | 20% | 调度页、设备 agent、桌面 | v1.4 UI 收尾 |
| 阿验 | 13 | 18% | AC、契约、回归、演练 | 多 QQ 回归 |
| 阿绘 | 3 | 4% | 调度页/审批交互稿 | v1.4 评审 |
| 阿策 | 2 | 3% | PRD、AC 评审、验收签字 | 本设计 |

### 11.3 日历与人力

| 投入 | 计算 | 结果 |
|---|---|---|
| 2.5 FTE | 71 ÷ (2.5×5) | **5.7 周 ≈ 6 周**（11/24–01/09） |
| 1.5 FTE | 71 ÷ (1.5×5) | 9.5 周 ≈ 10 周 |
| 4.0 FTE | 71 ÷ (4×5) | 3.6 周 ≈ 4 周（但阿拓只有 1 人，实际到不了） |

**推荐**：阿拓 1.0 + 阿构 0.5 + 阿验 0.5 + 阿绘 0.2 + 阿策 0.2 ≈ 2.4 FTE，6 周。12/01 前阿拓只投 50%，W1 的渠道进度按一半算；P0 结束日期从 12/03 顺延到 12/05，仍赶得上 12/05 发版窗口。

### 11.4 首年硬成本（人民币）

| 项 | 单价 | 数量 | 小计 |
|---|---|---:|---:|
| 抖音企业号认证 | ¥600/年 | 1 | ¥600 |
| 小红书专业号认证 | ¥600/年 | 1 | ¥600 |
| 企业微信认证 | ¥300/年 | 1 | ¥300 |
| RPA 设备（mini PC/手机） | ¥1,500–2,500/台 | 2 | ¥3,000–5,000 |
| 独立代理/IP | ¥100–200/月/台 | 2×12 | ¥2,400–4,800 |
| **合计** | | | **¥6,900–11,300** |

> 不含人力、不含 LLM 调用（约 ¥150–1,200/月）、不含平台广告/投流。认证价格以平台当期报价为准。

### 11.5 “MengBot 串联复杂流程影响大吗”——结论

| 问题 | 数字答案 | 判断 |
|---|---|---|
| MengBot 侧要改多少？ | 5–8 人日：MCP 客户端 + 6 个流程模板 + 错误处理 | **小** |
| 编排器要写多少？ | 11 人日：队列/状态机/重试/配额/审计 | 中 |
| 渠道适配要写多少？ | 22 人日：3 官方 + 3 RPA + 设备 agent | **大（31%）** |
| 测试面有多大？ | 18 工具 × 3 失败面 = 54；成对覆盖 40 条；20 条 AC | 中 |
| 运行时贵吗？ | 3–8 次 LLM/流程，¥0.05–0.40/条；100 条/天 ≈ ¥150–1,200/月 | **不贵** |
| 人的瓶颈在哪？ | 每次发布 1 次审批；20 条/天 10–15 分钟；卡片差则 1–2 小时 | **审批体验** |
| 全量要多久？ | 71 人日 / 2.5 FTE / 6 周 | **影响大** |
| 只做首发闭环呢？ | 抖音图文 + 采集 + 审批 ≈ 24–28 人日 / 2 周 | **可接受** |

**一句话给老板**：
> 串联本身不复杂，1–2 周就能跑通；难的是“每个平台、每种协议、每次发布都能安全落地”。建议先花 2 周把抖音图文闭环做到可生产，再按小红书、微信、RPA 的顺序扩；不要一次铺 3 平台 6 适配器，那样 6 周也收不齐。

---

## 12. 验收标准（20 条，阿验可执行）

> 约定：所有 AC 在 staging `127.0.0.1:8790` + 假适配器执行；真实平台 UAT 单列 P0.5，不混入本轮。命令中的 `$T` 为 collector token，`$W` 为 publisher token，`$A` 为 approver token。阿验在 `staging/tests/test_channel_accept.py` 建同名用例，`scripts/channel_accept.py --ac NN` 提供黑盒入口。

| # | AC | 前置 | 命令/步骤 | 期望（可读回） | 证据 |
|---|---|---|---|---|---|
| AC-01 | 迁移幂等与结构完整 | 空 `channel.db` | `python -m ccp.channel.migrate --db data/channel.db` 连跑 2 次；`sqlite3 data/channel.db ".tables"` | 8 张表；`schema_meta.channel_schema_version=1`；两次行数一致；`ccp.db` mtime 不变 | `docs/evidence/v1.5.0/AC-01/` |
| AC-02 | 工具清单与 annotations | 服务起在 8790 | `curl -s -X POST .../mcp/ -H "Authorization: Bearer $T" -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'` | 20 个渠道工具 + 8 个 dispatch 工具；名称/必填/annotations 与 `mcp-tools-v1.5.0.json` 逐项一致 | `AC-02/tools.json` |
| AC-03 | 只读 token 不能写 | `$T` | 用 `$T` 调 `douyin.publish` | `-32003 forbidden`；`channel_tasks` 新增 0 行 | `AC-03/` |
| AC-04 | 无审批不执行 | `$W` | 建 high 风险发布任务，不带 `approval_token` | 任务 `waiting_approval`；`channel_task_steps` 0 行；假适配器调用 0 次 | `AC-04/` |
| AC-05 | 审批绑定内容 hash | 已批任务 | 批准 hash A；把 artifact 改成 B 后执行 | `409 approval_mismatch`；适配器 0 次；任务仍 `waiting_approval` | `AC-05/` |
| AC-06 | 幂等 | `$W` | 同一 `idempotency_key` 连发 2 次 | 同 `task_id`；`channel_tasks` 1 行；适配器 1 次；第二次 `deduplicated=true` | `AC-06/` |
| AC-07 | 假发布成功 + 回读 | `$A` 已批 | 执行 `douyin.publish`（fake） | `state=succeeded`；`readback.work_id` 非空；`artifacts` 含 readback；sha256 与内容一致 | `AC-07/` |
| AC-08 | 429 退避重试 | fake 前 2 次 429 | 执行发布 | `attempts=3`；退避 2s/4s（测试加速）；最终 `succeeded`；平台调用 3 次、发布 1 次 | `AC-08/` |
| AC-09 | 验证码转人工 | fake RPA 返回 captcha；`CCP_CHANNEL_RPA=1` 仅测试进程，真实账号/设备 0 | 对 fake RPA 执行发布 | `state=waiting_approval`；`wait_reason=manual_captcha`；截图 artifact 存在；不自动重试 | `AC-09/` |
| AC-10 | 账号隔离 | 2 个账号 | 账号 A 任务并发账号 B 任务 | A 任务只调 A 适配器；B 只调 B；无交叉；日志含 `account_id` | `AC-10/` |
| AC-11 | 非法状态转移 | 已 succeeded 任务 | 直接调内部 `set_state(running)` | 拒绝 `invalid_transition`；DB 状态不变；审计有拒绝记录 | `AC-11/` |
| AC-12 | 审计哈希链 | 已有 ≥10 条审计 | `python -m ccp.channel.audit --verify`；再篡改 1 行重跑 | 首次 `OK n entries`；篡改后 `FAIL at id=<id>`，退出码 1 | `AC-12/` |
| AC-13 | 配额 | 账号日限 3 | 同日建第 4 条发布 | 任务 `queued`；`wait_reason=quota`；`next_retry_at` 次日 00:05；适配器 0 次 | `AC-13/` |
| AC-14 | 回滚 | 已成功发布 | 调 `dispatch.rollback`；fake 回读 404 | `state=rolled_back`；`readback.gone=true`；审计含 rollback；平台删除调用 1 次 | `AC-14/` |
| AC-15 | 调度页交互 | 前端起 | 打开 `#/dispatch`；点任务；打开审批模态 | 卡片 12 组字段齐全；hash 未填/未确认时批准按钮 disabled；批准后状态变更；无 console error | `AC-15/*.png` |
| AC-16 | LLM 失败不发布 | fake LLM 超时 | 建“生成文案→发布”任务 | `generate_content` 失败 → 任务 `failed`；发布步骤 0 次；错误码 `llm_unavailable` | `AC-16/` |
| AC-17 | 采集无 PII 泄漏 | 已采消息 | `grep -E '1[3-9][0-9]{9}|[0-9]{17}[0-9X]' data/channel_audit.jsonl logs/channel.log` | 0 命中；消息正文只在授权 API 响应，日志只有 digest | `AC-17/` |
| AC-18 | 全量回归 | 代码冻结 | `pytest -q` + 隔离 smoke | ≥247 passed + 1 xfailed；smoke 14/14；退出码 0；新增 channel 用例全绿 | `AC-18/pytest.txt` |
| AC-19 | 生产零改动 | 记录基线 | `git -C D:\Chatbot\app status --porcelain`；8787 PID；`ccp.db` size/mtime；`schema_meta` | app HEAD + status 逐字一致；PID/启动时间/exe 不变；`ccp.db` 主文件 **size 不小于基线**（允许在线增长，不允许缩小）、`schema_meta` 三版本不变；size/mtime 仅记录（checkpoint 会改 mtime，不判 FAIL）；**在线库不比逻辑 SHA** | `AC-19/baseline.txt` |
| AC-20 | 并发不重发 | 3 账号 × 10 任务 | 并发提交 10 条发布（fake） | 单账号串行；无重复发布；全部终态 ≤60s；审计顺序一致 | `AC-20/` |

**AC 细则（只列容易写错的 6 条）**：

- **AC-02**：`tools/list` 的 `inputSchema.required` 必须与 JSON 文件一致；`readOnlyHint=true` 只出现在读工具；写工具 `destructiveHint=true`；`risk` 字段保留。
- **AC-04**：不是“返回错误”，而是“建任务成功但停在 waiting_approval”；适配器调用计数用 fake 的 `/_calls` 读回，必须为 0。
- **AC-07**：`readback` 必须来自 fake 的“作品列表”而不是创建响应；`share_url` 必须能被 `douyin.get_work` 读到；sha256 用 `sha256sum` 复核。
- **AC-12**：哈希链校验要覆盖 `prev_hash` 断链、内容篡改、删行三种；删行用 `sqlite3` 删中间一条，期望 `FAIL at id`。
- **AC-18**：先跑 baseline（当前 247 passed + 1 xfailed），再跑新增；新增失败不能靠 skip 过关；`xfail` 只能用于已登记的 P2 数据层遗留。
- **AC-19**：app 工作区有阿拓多 QQ 改动，基线是“开工那一刻的 `git status` 全文”，逐行比对；`ccp.db` 只比主文件 `size` 不缩小 + `schema_meta` 三版本，**不比在线库逻辑 SHA**（8787 持续写 WAL）。2026-11-25 修订：生产库在 11-24 16:30 后由 962,560B 增至 1,241,088B、mtime 被 checkpoint 改写，证明“size/mtime 不变”对在线库不成立，改为只判不缩小、mtime 仅记录。要验内容另用 `VACUUM INTO` 快照并排除运行期表，不在本 AC。

**不通过的判定**：任一条失败即整轮不通过；修复后从 AC-01 重跑（不做“只跑失败项”）。证据目录 `docs/evidence/v1.5.0/<AC>/`，每项含命令、stdout、退出码、截图/JSON。

### 12.1 四项定案对 20 条 AC 的依赖检查

> 口径：四项定案见 §14 与 `DECISIONS.md`。下表逐条判定；标「依赖」的只对齐措辞，不改 AC 步骤与判定。

| AC | 依赖项 | 结论 / 处理 |
|---|---|---|
| AC-01 | 无 | 不依赖（纯 DB 迁移） |
| AC-02 | 无 | 不依赖（工具名与资质主体无关） |
| AC-03 | D3 首发平台 | 依赖：首发=抖音（已定），命令本就 `douyin.publish`，不改 |
| AC-04 | D4 逐次审批 | 依赖：按“一次一批、无审批不执行”验，不新增批次窗口用例 |
| AC-05 | 无 | 不依赖（审批绑定内容 hash 与四项无关） |
| AC-06 | 无 | 不依赖 |
| AC-07 | D3 首发平台 | 依赖：fake `douyin.publish` 回读，首发已定抖音，不改 |
| AC-08 | 无 | 不依赖（fake 429 与平台选择无关） |
| AC-09 | D2 个人号 RPA | 依赖并已对齐：`CCP_CHANNEL_RPA=1` 仅测试进程，fake RPA + 0 真实账号/设备 |
| AC-10 | 无 | 不依赖（账号隔离是通用机制） |
| AC-11 | 无 | 不依赖 |
| AC-12 | 无 | 不依赖 |
| AC-13 | 无 | 不依赖 |
| AC-14 | 无 | 不依赖（fake 平台回滚） |
| AC-15 | D4 逐次审批 | 依赖：审批模态按逐次审批验，不测批次窗口 |
| AC-16 | 无 | 不依赖 |
| AC-17 | 无 | 不依赖 |
| AC-18 | 无 | 不依赖 |
| AC-19 | 无 | 不依赖（生产零改动） |
| AC-20 | 无 | 不依赖（并发串行是通用机制） |

**结论**：20 条中 5 条依赖四项定案（AC-03/04/07/09/15），均只做口径对齐，AC 数量、步骤、判定不变；其余 15 条明确「不依赖」。

---

## 13. 发版闸门与回滚

### 13.1 五项闸门（缺一不发）

| # | 闸门 | 判定 | 证据 |
|---|---|---|---|
| 1 | pytest 全绿 | ≥247 passed + 1 xfailed；退出码 0 | `AC-18/pytest.txt` |
| 2 | 隔离 smoke 14/14 | 14/14，含假 OneBot 与假平台 | `AC-18/smoke.txt` |
| 3 | 阿验报告 | 20 条 AC 逐条 pass/fail，无“未验证”混入 pass | `docs/evidence/v1.5.0/QA-REPORT.md` |
| 4 | CEO 终验 | 小梦签字；确认范围/风险/开关 | `docs/evidence/v1.5.0/CEO-SIGNOFF.md` |
| 5 | 渠道 UAT（新增） | 老板授权后 1 次真实图文发布 + 回读 + 回滚演练；或明确标“未验证”且功能关闭 | `docs/evidence/v1.5.0/UAT/` |

> 第 5 项是新增闸门：没有真实 UAT，v1.5.0 可以发，但 `CCP_CHANNEL_WRITE=0` 必须保持关闭，对外不得说“已支持抖音发布”。

### 13.2 发版窗口与步骤

| 步骤 | 动作 | 命令/证据 |
|---|---|---|
| 1 | 02:00 冻结 staging，记录当前 tag | `git -C D:\Chatbot\staging rev-parse --short HEAD` |
| 2 | 备份 `channel.db` + `ccp.db` | `VACUUM INTO` 到 `data/backups/<ts>/` |
| 3 | 跑闸门 1/2/3 | 见 13.1 |
| 4 | 切换生产 `D:\Chatbot\app` 到新 tag | 仅窗口内；`git checkout <tag>` + 重启服务 |
| 5 | 健康检查 + 只读 smoke | 8787 `/api/fleet/bots`、8790 `channel.health` |
| 6 | 打开只读开关（写仍关） | `CCP_CHANNEL=1` `CCP_CHANNEL_WRITE=0` |
| 7 | 观察 30 分钟 | 错误率、任务积压、QQ 收发 |
| 8 | 04:00 前出结论 | 成功/回滚 |

### 13.3 回滚

| 层 | 动作 | 时间 |
|---|---|---|
| 代码 | `git checkout <上一 tag>` + 重启 | ≤10 分钟 |
| 功能 | `CCP_CHANNEL=0` 立即关渠道，QQ 不受影响 | ≤1 分钟 |
| 数据 | `channel.db` 为新增库，保留不回滚；`ccp.db` 未改 | 无需 |
| 平台 | 已发布内容按任务 `rollback` 删除；删不掉的人工处理 | ≤30 分钟 |
| 设备 | 停 device-agent，撤销 token | ≤5 分钟 |

**回滚触发**：8790 5xx >5%、任务失败率 >20%、QQ 收发异常、生产 `ccp.db` 被写、任何 P0 安全事件。

### 13.4 对多 QQ 收尾线程的保护

| 保护 | 做法 |
|---|---|
| 不碰现有表 | 不改 `bots` / `commands` / `command_targets` / `messages`；只新增 `channel_*` |
| 不碰现有进程 | 8790/8791 独立进程；不重启 8787/8788；不动 SnowLuma 3000/3001/5099 |
| 不碰现有端口 | 8790/8791 已确认空闲；8792 已被占用，不用 |
| 不碰现有测试 | 新增 `tests/test_channel_*.py`；不改 `test_multibot.py`、`test_shift_roles.py` |
| 排期错峰 | 阿拓 12/01 前 50% 上限；阿验先跑多 QQ 回归再跑渠道 AC |
| 合并顺序 | 先合渠道文档/DB（无行为），再合 MCP（独立进程），最后合并调度页（前端路由新增，不改旧视图） |

---

## 14. 四项定案（已定）

> 2026-11-23，老板授权 CEO 定案，即刻生效；四项均按定案值执行，架构、排期、P0 范围不变。

| # | 决策 | 定案（已定） | 影响范围 | 重开条件 |
|---|---|---|---|---|
| D1 | 官方资质用哪张营业执照/主体 | 用现有公司主体；抖音企业号、小红书专业号、企业微信认证共用这张营业执照 | 三个官方适配器的认证材料；资质申请仍不在 P0，真要用再走 | 公司主体变更/新增独立法人，或平台要求不同主体时，由 CEO 重新定案 |
| D2 | 个人号 RPA 是否接受封号风险 | 只设计、不启用；`CCP_CHANNEL_RPA=0` 默认关闭；任何真实个人号接入须 CEO 书面批，P2 再单独签字 | RPA 只交付代码与假设备测试；P2 灰度前不接真账号、不买设备 | 老板/CEO 书面接受封号风险，且 P2 立项时 |
| D3 | 首发平台 | 抖音企业号图文，不变；小红书是第二平台，不进 P0 | P0 适配器、AC、演示均以抖音为准；小红书放 P1；将来切换架构不变、排期 +3 天 | 抖音官方权限 12/01 前无实质进展时，由 CEO 决定是否改首发，不自动切换 |
| D4 | 是否允许“批次窗口授权”（P3） | 否掉；维持逐次审批，一次一批不做 | AC-04/AC-15 只验逐次审批；审批量预期不变 | P3 再谈，且需 CEO 重新定案并补对应 AC |

> 四项的结论、影响范围、重开条件以 `docs\design\v1.5.0-channel\DECISIONS.md` 为准；本表与其同步。

---

## 附录 A：交付物与工具清单

| 文件 | 内容 | 校验 |
|---|---|---|
| `D:\Chatbot\staging\docs\design\v1.5.0-channel\PRD-v1.5.0-channel.md` | 本文件（A–H + 20 AC） | 本文件 |
| `D:\Chatbot\staging\docs\design\v1.5.0-channel\ONEPAGE-v1.5.0-channel.md` | 一页提纲 | 18:00 前 |
| `D:\Chatbot\staging\docs\design\v1.5.0-channel\mcp-tools-v1.5.0.json` | 28 个工具的机读 schema（20 渠道 + 8 dispatch） | `python -c "import json;json.load(open(...))"` |
| `D:\Chatbot\staging\docs\evidence\v1.5.0\` | 后续 AC 证据目录（本轮不建假证据） | 阿验填 |

**渠道工具（20）**：`douyin.search_works/get_work/list_comments/get_user/reply_comment/send_dm/publish`；`xhs.search_notes/get_note/list_comments/get_user/like/comment/publish`；`wechat.list_conversations/list_messages/score_features/publish_moments`；`channel.list_accounts/health`。

**编排工具（8）**：`dispatch.create_task/get_task/list_tasks/approve/cancel/retry/rollback/emit_artifact`。

## 附录 B：现场核对记录（2026-11-23 15:30–15:45）

| 项 | 值 | 命令/来源 |
|---|---|---|
| staging HEAD | `bb269ba`（`fix/v130-w1-migration-executor`） | `git -C D:\Chatbot\staging log --oneline -1` |
| app HEAD | `ca01d3f`（detached） | `git -C D:\Chatbot\app log --oneline -1` |
| app 工作区 | 有未提交改动（`src/ccp/adapters/onebot.py` 等 9 个文件 + 新文件） | `git -C D:\Chatbot\app status --short` |
| staging 版本 | `pyproject.toml: version = "1.2.3"` | `Select-String pyproject.toml` |
| app 版本 | `pyproject.toml: version = "1.2.2"`；有 `prod-stable-v1.2.3` tag | 同上 + `git tag` |
| 测试数 | 242 个 `def test_`；最近全量 247 passed + 1 xfailed | 计数 + QA 报告 |
| 8787 | LISTEN，PID 38252，`D:\Chatbot\app\.venv\Scripts\chatbot-ccp.exe` | `Get-NetTCPConnection` / `Get-Process` |
| 8788 | 检查时未监听 | `Get-NetTCPConnection -LocalPort 8788` |
| 8790/8791 | 空闲 | 同上 |
| 8792 | 已占用（PID 29372） | 同上，故不复用 |
| 本轮改动 | 仅新增 `docs/design/v1.5.0-channel/` 三个文件 | `git -C D:\Chatbot\staging status --short` |

**版本不一致提示（非阻塞）**：app `pyproject.toml` 写 1.2.2，但仓库有 `prod-stable-v1.2.3` tag；staging 写 1.2.3。建议阿构在下个版本前统一版本号来源（`pyproject` 为准或 tag 为准），本轮不改。

## 附录 C：外部依据（截至 2026-11-23）

- 抖音开放平台《用户类型及权限说明》：企业号可获得互动管理、评论管理、私信等专属权限；普通用户能力不同。<https://open.douyin.com/platform/resource/docs/accession-guide/type-and-permission/>
- 抖音开放平台《角色概述》：企业号开发者专属权限（互动评论等）。<https://developer.open-douyin.com/docs/resource/zh-CN/developer/introduction/type-and-permission>
- 企业微信《企业发表内容到客户的朋友圈》：`add_moment_task` 创建发表任务。<https://developer.work.weixin.qq.com/document/path/96351>
- 企业微信《发表内容到客户朋友圈》：成员需在客户朋友圈使用范围、具备外部沟通权限。<https://developer.work.weixin.qq.com/document/path/94607>
- 小红书开放平台 API 实践（第三方文章，仅作能力旁证，不替代官方文档）：专业号/商家可接笔记与评论接口，个人号无官方发布 API。<https://cloud.tencent.cn/developer/article/2735161>

> 外部链接是 2026-11-23 的检索结果，平台权限与接口会变；真接入前以开放平台后台的“已授权权限”与官方文档为准，本文不把第三方文章当合同依据。

## 附录 D：本轮未验证（不得当成已完成）

| 项 | 状态 | 怎么验证 |
|---|---|---|
| 真实抖音企业号权限 | **未验证** | 老板授权后，用真实账号跑 `douyin.search_works` + 1 次图文发布 |
| 真实小红书专业号权限 | **未验证** | 同上 |
| 企业微信客户朋友圈接口 | **未验证** | 企业微信测试企业 + 1 个客户 |
| RPA 设备/账号 | **未验证** | 独立设备 + 小号；默认关闭 |
| 20 条 AC | **未执行** | 代码落地后阿验执行；本轮只有设计 |
| 8790 服务 | **未启动** | 本轮只写设计，不写代码 |
| 生产零改动 | **已验证（只读核对）** | 未执行任何写操作；AC-19 在实施时再锁一次 |

---

**设计结束。**

