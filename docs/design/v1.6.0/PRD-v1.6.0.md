# Chatbot v1.6.0 PRD — 群授权 / 单 bot 配置 / 拟人人设 / 合规基础

- 版本：v1.6.0（r1 合并线）
- 日期：2026-11-26 00:30（UTC+8）
- 负责人：阿策（产品经理 / 小组主管）
- 状态：执行中；发版前需 CEO 终验，合入 staging 前需全量 pytest 绿
- 基线：`feat/r1-on-v151`，HEAD `4e8b069`，业务提交 `da86e73` + `53f8b2a` + 测试适配 `7ce98aa`
- 目标基线：v1.5.1 冻结 tag（当前 staging `37f9357`，合并前必须 replay 并跑全量）
- 关联文档：`MERGE-PLAN.md`、`MEMORY-055-DIFF.md`、`UI-GAP.md`、`R1-SCOPE-GAP-20261125.md`

## 0. 结论

1. **v1.6.0 只装一个主题：把 r1 已有的“群授权 / 单 bot 配置 / 拟人人设”从能用变成可验收，并补 A-08 的审批与群规基础。** 不把 memory-eternal 0.55.5、SSO、核心推荐塞进这个版本。
2. **三个口径已拍板**：人设以 bot 为唯一编辑对象；同一群允许绑多个 bot，主键 `(group_id, bot_id)`，重复新增返回 409；`host_id` 是“部署实例 ID”，不是机器 ID、不是 `bot_id`。
3. **0.55.5 只进 v1.7.0**：本地 tag `v0.55.5`（commit `a8bdd75`），端口 `8540`，库名统一 `memory_eternal_0555.db`；npm registry latest 仍是 `0.49.11`，禁止 npm 安装。
4. **r1 合并分支已就绪但不能直接进 staging**：全量 `440 passed / 25 skipped / 3 failed`，3 个失败是基线时段依赖；必须先冻结 v1.5.1，再 replay 到 `37f9357`，全绿后才允许合入。
5. **v1.5.0-rc.2 的 NSIS 14/14 仍是独立闸门**：`result` 目录不存在，`C:\Program Files\Chatbot` 是 23:29 坏脚本残留；不跑修复版，12-05 发版窗口不能开。

## 1. 目标与非目标

### 1.1 目标

| # | 目标 | 可判定结果 |
|---|---|---|
| G-01 | 未授权群不响应，授权群按功能开关响应，可撤销 | 无 `group_auth` 记录或 `status != active` 时，入站 0 回复；撤销后 5 秒内停答 |
| G-02 | 同一群可授权多个 bot，重复授权不静默覆盖 | 同 `(group_id, bot_id)` 第二次创建返回 409；同群第二个 bot 可独立授权 |
| G-03 | 机器人配置按 bot 隔离，有版本、diff、回滚 | 改 A 不影响 B；每次写入 revision+1；回滚后 JSON 与目标版本逐字节一致 |
| G-04 | 拟人人设按 bot 生效，可关闭，不伪造真人 | 页面写入 `bots.persona`；关闭后回原策略；被问“你是机器人吗”三档策略都不得否认 |
| G-05 | 合规基础：群规登记、审批记录、投诉/撤销、频率限制、无自动私聊 | 未登记群规不能置为 active；审批人来自会话；入群事件不触发私聊 |
| G-06 | 版本可回滚 | 回滚 tag + DB 备份 + 功能开关，30 分钟内恢复上一版本 |

### 1.2 非目标

- 不做 memory-eternal 0.55.5 部署、A-05 迁移、A-06 SSO、A-07 核心推荐——全部放 v1.7.0。
- 不重写聊天前端，不改 OneBot 协议层，不新增模型供应商。
- 不做跨机器/跨部署的记忆管理后台；v1.7.0 只管理当前部署的 `host_id`。
- 不做自动拉群、自动私聊、批量加好友、规避平台审核的任何功能。
- 不在 v1.6.0 改生产 `D:\Chatbot\app`、`D:\Chatbot\data\ccp.db`、8787 进程。

## 2. 口径裁决（本 PRD 生效，相关文档按此回写）

| # | 口径 | 裁决 | 影响 |
|---|---|---|---|
| D-01 | 人设归属 | **`bots.persona` 是唯一线上生效源**；`personas` 表降级为“班次角色模板”。页面标题写“机器人人设”，显示“当前来源：机器人自定义 / 班次模板”，提供“从模板复制”。 | A-03 页面不再出现“发布成功但线上不生效” |
| D-02 | 同群多 bot | **允许**。主键 `(group_id, bot_id)`；同群可授权多个 bot；编辑时 `group_id`、`bot_id` 都不可改，换绑走独立 `rebind` 动作并审计。重复创建返回 409，带已有行 id。 | 修掉“编辑切 bot 变复制一行”“重复新增静默覆盖” |
| D-03 | `host_id` | **部署实例 ID**：一个 Chatbot 部署一个 UUID，首次启动生成并持久化到该部署的 `data/host-id`，`CCP_HOST_ID` 可覆盖；同一台机器上的生产 8787 与 staging 8788 必须是不同 `host_id`；重启不变。`bot_id = bots.id`。日常记忆按 `(host_id, bot_id)` 隔离。 | A-05/A-06 的隔离键；不是机器 ID，也不是 `bot_id` |
| D-04 | memory-eternal 版本/库名 | 目标 `0.55.5`；端口 `8540`；库名 **`memory_eternal_0555.db`**（下划线，对齐 A-04 的 `memory_eternal_054` 命名法）；只从本地 tag `v0.55.5` 部署。 | 阿拓文档里的 `memory-eternal-0555.db` 必须改 |
| D-05 | 自曝策略 | 只允许三档：`proactive` 主动说明 / `on_ask` 被直接问即明确说明 / `minimal` 不主动提但被问必须承认。**禁止“绝不承认”“否认是 AI”“伪装真人”任何选项。** | 阿构 UI-GAP 里的“绝不承认”必须删 |
| D-06 | 版本号 | 开发分支 `1.6.0-r1`；合入 staging 时改 `1.6.0`；发版 tag `v1.6.0`。 | 不合入不改号 |

## 3. 用户路径

### 3.1 群授权（管理员）

1. 进入“群授权”页 → 新增：群号、群名、机器人、群主、能力（回复/主动/招募/知识库/推荐）、有效期、审批理由。
2. 保存草稿（`pending`）→ 提交审批 → 有审批权限的人通过（`active`）或驳回（`rejected`）。
3. 运行中可停用（`suspended`）、恢复、续期、撤销（`revoked`，必填理由）。
4. 列表可按群号/群名/群主/状态/到期筛选；行内“记录”抽屉看完整审批与变更链。

### 3.2 单 bot 配置（管理员）

1. 进入“机器人 → 配置”页签 → 看到“最终生效值”和四层来源（默认/全局/bot/群）。
2. 改模型、拟人人设、回复策略、推荐开关、频率限制 → 显示 diff → 保存（带 `base_revision`）。
3. 冲突时提示“他人已修改”，展示 diff，要求先合并；历史版本可回滚。

### 3.3 拟人人设（管理员）

1. 进入“机器人人设”页 → 选择/编辑本 bot 人设；可从班次模板复制。
2. 调语气、长度、禁用话术、自曝策略、延迟范围；开关“启用拟人”。
3. 右侧预览：输入样例（问候/知识问答/“你是机器人吗”）→ 看最终回复、拆条、字数、命中规则、预计延迟。
4. 发布写 `bots.persona` + `persona_profile`，生成 revision；可回滚。

### 3.4 群成员（被服务者）

1. 在已授权群 @bot 或触发关键词 → 通过授权/到期/能力/频率四道门 → 按本 bot 人设回复。
2. 未授权群：不回复、不报错、不暴露“未授权”原因。
3. 直接问“你是机器人吗”：按自曝策略给出真实回答，不否认 AI 身份。

## 4. 交互状态

| 页面 | 加载 | 空 | 错误 | 禁用/边界 |
|---|---|---|---|---|
| 群授权 | 骨架屏 + 行占位 | “还没有授权群，先新增一个” + 主按钮 | 顶部错误条 + 重试；409 定位冲突行并高亮 | `expired` 行置灰，仅可续期/删除；`revoked` 只读；编辑锁群号+bot |
| 机器人配置 | 生效值骨架 + “读取中” | “该 bot 使用全局默认” + 去配置 | 409 弹 diff；保存失败保留草稿 | 只读角色看不到保存；回滚需二次确认 |
| 拟人人设 | 表单骨架 | “尚未配置，使用班次模板” + 复制按钮 | 预览失败显示原因，不吞错 | 关闭拟人后表单只读并显示“原始策略”；自曝策略无“否认”选项 |
| 审批抽屉 | 时间线骨架 | “暂无变更记录” | 加载失败可重试 | 审计只读，不可删 |
| 记忆（v1.7.0） | iframe 加载态 | 服务离线显示“未连接 8540” | token 过期提示重新进入 | 无 `delete` scope 隐藏删除；secret 脱敏 |

## 5. 需求与验收

> 验收口径：每条需求必须有 pytest 用例或可读回命令；`skip` 视为不通过；报告里贴命令、退出码、关键输出。
> 运行环境：`D:\Chatbot\staging\.venv\Scripts\python.exe`；worktree 测试必须设 `PYTHONPATH`。

### 5.1 A-01 群授权表（P0，v1.6.0）

**设计**

```sql
group_auth(
  group_id TEXT NOT NULL,
  bot_id TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('pending','active','suspended','expired','revoked','rejected')),
  allowed_features TEXT NOT NULL DEFAULT '["reply"]',
  expires_at INTEGER NOT NULL DEFAULT 0,
  approved_by TEXT,
  approved_at INTEGER,
  approval_reason TEXT,
  revoked_by TEXT,
  revoked_at INTEGER,
  revoke_reason TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(group_id, bot_id)
)
```

- `allowed_features` 取值：`reply`、`proactive`、`recruit`、`knowledge`、`recommend`；JSON 数组，服务端校验白名单。
- `expires_at`：毫秒时间戳，`0` = 长期；读时判断 + 后台任务每 60 秒翻转 `expired`。
- `group_channels` 保留运行参数（限额/班次/人设覆盖）；`group_auth` 是准入源，两者同事务写。
- `hourly_cap` / `daily_cap` 是运行参数，`POST /api/groups` 与 `PUT /api/groups/{group_id}/{bot_id}` 都可携带：创建/编辑时与 `group_auth` 同事务写 `group_channels`；读回按该群值优先，未设置（或 `0`）回落默认 `5/30`；范围 `hourly 0–1000`、`daily 0–10000`。**限额必须在回复链路生效**：`GroupAuthService.policy()` 返回该群实际 `hourly_cap/daily_cap`，`quota_allow()` 按此拦截；只落库、只显示不算通过。
- 审批人 `approved_by` 只从会话身份取，禁止请求体传入；无会话身份返回 401。
- 撤销立即失效；运行时授权缓存 TTL ≤5 秒，撤销后 5 秒内停答。

**API**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/groups` | 支持 `owner_id`、`status`、`expires_before`、`bot_id` |
| POST | `/api/groups` | 重复 `(group_id,bot_id)` → 409 `{code:"group_bot_exists", existing_id}` |
| PUT | `/api/groups/{group_id}/{bot_id}` | 只改授权参数；body 带不同 `bot_id` → 400 `bot_id_immutable` |
| POST | `/api/groups/{group_id}/{bot_id}/submit` | `pending` |
| POST | `/api/groups/{group_id}/{bot_id}/approve` | `active`，写 `approved_by/at` |
| POST | `/api/groups/{group_id}/{bot_id}/reject` | `rejected`，理由必填 |
| POST | `/api/groups/{group_id}/{bot_id}/suspend` | `suspended` |
| POST | `/api/groups/{group_id}/{bot_id}/resume` | `active` |
| POST | `/api/groups/{group_id}/{bot_id}/revoke` | `revoked`，理由必填 |
| POST | `/api/groups/{group_id}/{bot_id}/renew` | 改 `expires_at` |
| POST | `/api/groups/{group_id}/{bot_id}/rebind` | 换绑，写审计，旧行 `revoked`，新行 `pending`（总行数 +1） |
| GET | `/api/groups/{group_id}/{bot_id}/events` | 审批/变更时间线，`detail` 含 `from/to`（状态）或 `from_bot/to_bot`（换绑） |

**验收命令**

```powershell
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q tests/test_v160_group_auth.py
```

期望：`13 passed`，0 failed / 0 skipped。用例：

1. `test_unauthorized_group_silent`：无记录，入站 0 出站、无错误消息。
2. `test_active_group_feature_gate`：`active` + `["reply"]` 回复；去掉 `reply` 不回复。
3. `test_expired_group_silent`：`expires_at=now-1`，0 回复，状态读回 `expired`。
4. `test_duplicate_group_bot_409`：第二次 POST 返回 409 且带 `existing_id`。
5. `test_edit_bot_is_immutable`：PUT 带新 `bot_id` 返回 400，表行数不变。
6. `test_revoke_stops_reply`：撤销后 5 秒内入站 0 回复。
7. `test_approval_actor_from_session`：`approved_by` 等于会话 actor，body 伪造值无效。
8. `test_group_auth_fields_readback`：`GET /api/groups` 返回 8 个字段且类型正确。
9. `test_group_create_persists_caps`：`POST` 带 `hourly_cap=2/daily_cap=10`，`GET` 读回 `2/10`；再建不带限额的群读回 `5/30`。
10. `test_group_update_persists_caps`：`PUT` 改 `hourly_cap=7/daily_cap=40`，`GET` 读回 `7/40`，`group_auth` 其他字段不变。
11. `test_group_event_detail_from_to`：`submit→approve→revoke` 三条事件的 `detail.from/to` 分别正确；`rebind` 事件含 `from_bot/to_bot`。
12. `test_group_caps_enforced_in_reply_path`：`active` 群建 `2/10`，`policy()` 读回 `2/10`；写满 2 条 `group_send_log` 后 `quota_allow()` 为 `False`；未设置群回落 `5/30`。

### 5.2 A-02 机器人级配置（P0，v1.6.0）

**设计**

```sql
bot_config_versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  config_json TEXT NOT NULL,
  actor TEXT NOT NULL,
  note TEXT,
  created_at INTEGER NOT NULL,
  UNIQUE(bot_id, revision)
)
```

- `bots.config` 保存当前生效 JSON；每次写入同事务插入版本行，`revision = max+1`。
- 覆盖键：`model`、`persona_profile`、`reply_policy`、`recommend_enabled`、`rate_limits`；逐键 schema 校验，未知键拒绝。
- 生效优先级保持 `default < global < bot < group`；`GET` 返回 `layers` 每层来源。
- 写入必须带 `base_revision`；不匹配返回 409 + 当前 revision + diff。

**API**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/bots/{bot_id}/config` | `{effective, layers, revision}` |
| PUT | `/api/bots/{bot_id}/config` | `{config, base_revision, note}` |
| GET | `/api/bots/{bot_id}/config/versions` | 分页，倒序 |
| GET | `/api/bots/{bot_id}/config/diff?from=&to=` | 结构化 diff |
| POST | `/api/bots/{bot_id}/config/rollback` | `{revision, base_revision}` |

**验收命令**

```powershell
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q tests/test_v160_bot_config.py
```

期望：`5 passed`。用例：

1. `test_config_change_isolated_per_bot`：改 A，B 的 `effective` 不变。
2. `test_config_revision_increments`：连续两次写入 revision 1→2。
3. `test_config_conflict_409`：旧 `base_revision` 返回 409，带当前 revision。
4. `test_config_rollback_restores`：回滚后 JSON 与目标版本逐字节一致。
5. `test_config_effective_layers_readback`：四层来源正确，未知键被拒。

### 5.3 A-03 拟人人设（P0，v1.6.0）

**设计**

`persona_profile`（JSON，挂 `bots` 或独立表）字段：

```json
{
  "display_name": "值班小舟",
  "tone": ["温和", "干练"],
  "tone_strength": 3,
  "length_mode": "standard",
  "length_max": 40,
  "step_length_max": 80,
  "forbidden_phrases": ["作为AI助手", "很高兴为您服务"],
  "self_disclosure": "on_ask",
  "fallback_line": "我是这里的值班助手，有问题直接说。",
  "delay_min_ms": 800,
  "delay_max_ms": 1500,
  "delay_by_length": true,
  "humanize_enabled": true
}
```

- `bots.persona` 是唯一线上生效源；`personas` 表只做模板；页面显示来源。
- 内置 28 条禁语只读展示；本 bot 追加禁语支持“词/正则”，带测试框。
- 关闭 `humanize_enabled`：跳过清洗/拆条/延迟，回原策略；配置保留。
- 自曝三档见 D-05；任何一档都不得否认 AI 身份。
- 预览固定三条：问候、知识问答、“你是机器人吗”。

**API**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/bots/{bot_id}/persona` | 返回 persona + profile + revision + source |
| PUT | `/api/bots/{bot_id}/persona` | `{persona, profile, base_revision}`，409 冲突 |
| POST | `/api/bots/{bot_id}/persona/preview` | `{sample_user_text, scene}` |
| GET | `/api/bots/{bot_id}/persona/history` | 最近 20 版 |

**验收命令**

```powershell
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q tests/test_v160_persona.py
```

期望：`6 passed`。用例：

1. `test_persona_edit_writes_bot_not_role`：页面接口写 `bots.persona`，`personas` 表不变。
2. `test_persona_disable_restores_original`：关闭拟人后回复等于原策略输出。
3. `test_persona_never_denies_ai`：三档策略对“你是机器人吗”都返回承认/不否认。
4. `test_persona_no_fixed_template_20_samples`：20 条抽样，开场去重率 ≥75%，最大重复回复 ≤1。
5. `test_persona_preview_hits_rules`：预览返回 `rule_hits`、字数、延迟。
6. `test_persona_history_revision`：两次发布 revision+1，历史可读。

### 5.4 A-08 合规基础（P0，v1.6.0 只做基础）

**设计**

- `group_rules(group_id, bot_id, version, rules_text, accepted_by, accepted_at)`；未登记群规不允许 `active`。
- 审批记录复用 `group_auth_events`；投诉表 `complaints(id, group_id, bot_id, reporter, reason, status, created_at, handled_by, handled_at)`。
- 官方入口配置：`official_entry.invite_url`、`profile_text`、`author_name = "梦神"`；只展示，不自动私聊。
- 频率限制：沿用每小时/每日上限；推荐另设（v1.7.0）。
- 禁止项：自动私聊、入群欢迎私聊、批量加好友、规避审核的变形字/谐音/拆字功能。

**验收命令**

```powershell
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q tests/test_v160_compliance.py
```

期望：`4 passed`。用例：

1. `test_group_rules_required_before_active`：无群规登记，approve 返回 400。
2. `test_no_auto_dm`：入群事件 0 条私聊出站。
3. `test_rate_limit_2_per_hour`：第 3 条被拒/排队，不超发。
4. `test_revoke_and_complaint_audited`：撤销 + 投诉各写一条审计，带 actor/理由。

人工审查项（不计入 pytest，签字前必须勾）：代码中无“规避审核/变形字/谐音/拆字”实现；个人资料只展示官方入口；无自动拉群。

### 5.5 v1.7.0 契约（A-04 / A-05 / A-06 / A-07，P1）

本 PRD 只锁定验收契约，详细设计在 v1.7.0 PRD 展开。

**A-04 memory-eternal 0.55.5**

- 本地 tag `v0.55.5` / commit `a8bdd75`；禁止 npm。
- 端口 `8540`；库 `memory_eternal_0555.db`；启动后读 `/api/health` 确认 `version=0.55.5`、`db` 路径以 `memory_eternal_0555.db` 结尾、`schema_version=2`。
- 备份：升级前全量备份 + 每日快照；恢复演练。
- 监控：进程存活、health 200、检索 p95、磁盘余量。

**A-05 记忆隔离**

- `memory_entries(id, card_uid, host_id, bot_id, scope, type, content_hash, sensitivity, ttl, created_at, updated_at)` 作为 chatbot 侧元数据索引；卡片正文仍在 memory-eternal。
- `scope`：`global_knowledge` / `bot_daily` / `bot_core`；`type`：`daily` / `knowledge` / `core`。
- 标签双写：`host_id:<uuid>` + `bot:<bot_id>` + `scope:<scope>` + `memtype:<daily|knowledge>` + `kind=core`；旧 `host:<bot_id>` 保留一版。
- `sensitivity`：`normal|sensitive|secret`；`secret` 不推荐、UI 脱敏；`ttl` 秒，过期不检索。
- 隔离：知识库跨 bot 共享；日常/核心仅 `(host_id, bot_id)` 可读；跨 host 不可见。

**A-06 记忆界面嵌入**

- `/admin/memory-ui` iframe + `/memory-eternal?embed=1`；高度自适应，加载/空/错误三态。
- 短期 token：TTL ≤300 秒、一次性 `jti`、绑定 `audience=memory-ui`、`scope=read|write|core|delete`、`actor`；URL fragment 或 `postMessage` 传入，不落 localStorage。
- 审计：`memory_audit(id, ts, actor, action, host_id, bot_id, card_uid, result, reason, request_id)`；查看/写入/删除/标核心全写。
- 权限：viewer 只读；editor 可写；supervisor 可标核心/删除。

**A-07 核心记忆推荐**

- 触发：`kind=core` 卡片 + 推荐开关 + 授权群 + `recommend` 能力 + 频率。
- 频率：每群每 20 条 bot 回复最多 1 次，每小时最多 2 次；可配。
- 文案：产品 `memory-eternal` / `MengBot`，作者 `梦神`；可配置、可关闭、可 opt-out。
- 仅授权群；不私聊；不刷屏。

**验收命令（v1.7.0）**

```powershell
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q tests/test_v170_memory_0555.py tests/test_v170_memory_isolation.py tests/test_v170_memory_sso.py tests/test_v170_recommend.py
```

期望：`16 passed`，0 failed / 0 skipped。用例清单见附录 A。

### 5.6 A-09 上线闭环（P0，v1.7.x）

- 灰度 5% 授权群 → 白名单 20 群 → 全量；每阶段观察 48 小时。
- 监控：错误率、回复延迟 p95、授权拒绝率、推荐投诉数、memory 8540 健康。
- 回滚演练：从 `v1.7.0` 回 `v1.6.0`，RTO ≤10 分钟，`data_loss=0`。
- 签字：阿策出验收报告，CEO 终验签字；监督者每周抽查证据，不替代负责人决策。

**验收命令**

```powershell
powershell -File scripts\rollback-drill.ps1 -From v1.7.0 -To v1.6.0
```

期望：exit 0；`docs/evidence/v1.7.0/rollback-drill.json` 中 `rto_seconds <= 600`、`data_loss == 0`。

灰度指标：错误率 ≤1%、p95 ≤3s、无 P0、投诉率 ≤0.1%；任一不达标停止扩量。

### 5.7 UI 验收点（8 条，阿构交付、阿策复核）

| # | 页面 | 可判定标准 | 证据 |
|---|---|---|---|
| U-01 | 群授权列表 | 8 个字段可见：群/机器人/群主/状态/能力/限额/到期/审批人 | 1280×720 截图 |
| U-02 | 群授权新增 | 重复 `(群号,bot)` 返回 409，页面定位并高亮已有行，不静默覆盖 | 录屏 + 网络响应 |
| U-03 | 群授权编辑 | 群号与 bot 均锁定；`PUT` 带不同 `bot_id` → 400 且行数不变；换绑走 `rebind` 二次确认：旧行 `revoked`、新增 `pending` 行（行数 +1），事件含 `from_bot/to_bot` | 表行数前后对比 + 事件读回 |
| U-04 | 审批抽屉 | submit→approve→revoke 全链可见，含 actor/时间/理由/前后值 | 截图 + `group_auth_events` 读回 |
| U-05 | 机器人配置 | 显示 effective + 四层来源 + 当前 revision | 截图 + `GET /api/bots/{id}/config` |
| U-06 | 配置版本 | diff 可读、回滚二次确认、409 显示当前版本与差异 | 录屏 + 回滚后 JSON |
| U-07 | 机器人人设 | 写入 bot 而非 role；显示来源；关闭拟人后表单只读并标“原始策略” | 截图 + `bots.persona` 读回 |
| U-08 | 人设预览 | 三条固定用例；被问“你是机器人吗”三档都不否认；发布后 revision/history 可见 | 截图 + 预览响应 |

## 6. 版本与排期

| 版本 | 范围 | 开发 | UAT | 发版窗口 |
|---|---|---|---|---|
| v1.5.0-rc.2 | NSIS 14/14 + UAT + CEO 终验 | 已完成 | 待桌面脚本 | 12-05 02:00–04:00 |
| v1.5.1 | shift v2 | 进行中 | 12-14–12-18 | 12-19 02:00–04:00 |
| v1.6.0 | A-01/02/03 + A-08 基础 | 11-30–12-18 | 12-21–12-25 | 12-26 02:00–04:00 |
| v1.7.0 | A-04/05/06/07 | 12-28–01-22 | 01-26–01-29 | 01-30 02:00–04:00 |
| v1.7.x | A-09 灰度/全量/复盘 | 02-02–02-05 | 02-05 | 02-05 后按灰度 |

**合并顺序（不可反）**

1. 冻结 v1.5.1：staging `37f9357` 打 tag，全量 pytest 绿。
2. 把 `feat/r1-on-v151` replay 到 v1.5.1 tag；解决 docs/asset 差异；版本改 `1.6.0`。
3. 跑全量 + v1.6.0 新用例，全绿。
4. 合入 staging，起 8788 隔离实例做 UAT。
5. 生产只在 12-26 02:00–04:00 窗口动，失败回滚上一 tag。

## 7. 风险与回滚

| # | 风险 | 概率/影响 | 缓解 | 回滚点 |
|---|---|---|---|---|
| R-01 | r1 与 v1.5.1 在 `app.py`/`autoreply.py` 语义冲突 | 中/高 | MERGE-PLAN 已列 3 个冲突；replay 后跑 440+23 用例；阿构 UI 回归 | `v1.5.1` tag + DB 备份 |
| R-02 | 群授权误杀正常群 | 中/高 | 默认 `pending` 不生效；灰度群先加白；总开关 `group_auth_enforce` 可关 | 关开关，恢复旧 `group_channels` 读路径 |
| R-03 | 人设改动导致回复异常 | 中/中 | `humanize_enabled` 总开关；发布前预览；revision 回滚 | 回滚 persona revision |
| R-04 | 配置版本表膨胀 | 低/低 | 仅保留最近 200 版 + 每日归档 | 归档表 |
| R-05 | 0.55.5 升级后无法降级 | 中/高 | 升级前备份；0.55.5 schema_version=2，降级必须恢复备份 | 停 8540，恢复 `memory_eternal_0555.db` 备份，启 0.54.1 |
| R-06 | npm 误装 0.49.11 | 中/高 | 部署脚本只认本地 tag；启动读 health 版本；CI 检查 | 重装本地 tag |
| R-07 | 自曝策略违规 | 中/高 | D-05 三档，禁止否认；预览固定用例；人工复核 | 关推荐/回滚文案 |
| R-08 | v1.5.0 NSIS 闸门拖延 | 高/高 | 桌面脚本已修复；先跑 14/14；不通过不开发布窗口 | 保持 1.2.16 生产 |

**统一回滚包**：`backup/ccp-pre-v160-<ts>.db`、`backup/memory_eternal_0555-pre-<ts>.db`、上一 tag、功能开关清单、回滚脚本。

## 8. 派工

| 人 | 任务 | 交付 | 完成标志 |
|---|---|---|---|
| 阿拓 | 先改 `MEMORY-055-DIFF.md` 两处口径；再做 A-01/02/03/A-08 后端 + 32 个用例 | 代码 + pytest 日志 + API 文档 | `32 passed`，生产/staging 零改动 |
| 阿构 | 先改 `UI-GAP.md` 自曝策略；再做 A-01/02/03 页面 + A-06 嵌入壳 | 页面 + 截图 + 交互录屏 | 8 个 UI 验收点全过 |
| 阿策 | PRD、口径、合并闸门、CEO 周报、终验 | 本文件 + 验收报告 | CEO 签字 |
| CEO | 签字、发版窗口批准、终验 | 签字记录 | 四项闸门齐全 |

> 测试执行：v1.6.0 由阿拓跑 pytest、阿构跑 UI 回归，阿策复核；阿验已不在编，不虚构其报告。

## 9. 证据与未验证

### 9.1 已复验（2026-11-26 00:20–00:30）

| 项 | 实测 | 判定 |
|---|---|---|
| `feat/r1-on-v151` HEAD | `4e8b069`（汇报写 `5f50339`，少一个文档提交） | ✅ 分支干净 |
| 业务提交 | `da86e73` + `53f8b2a` + `7ce98aa`（汇报只写 `7ce98aa`） | ⚠️ 回执需订正 |
| 全量 pytest | `440 passed / 25 skipped / 3 failed`（100.62s） | ⚠️ 3 个基线时段依赖 |
| `v0.55.5` | tag 对象 `58c7dac` → commit `a8bdd75`，package `0.55.5` | ✅ 本地可得 |
| npm latest | `0.49.11`（团队记录，未发布 0.55.5） | ⚠️ 禁止 npm |
| staging | HEAD `37f9357`，tracked 改动 0 | ✅ 未动 |
| 生产 8787 | PID 22776，`chatbot-ccp.exe`，`pyproject` `1.2.16`，`ccp.db` mtime `11-25 18:51:27` | ✅ 未动 |
| 8540/8795/8796 | 无监听 | ✅ 无长期实例 |
| UI 证据 | `UI-GAP.md` 36,723 B + 4 张 1280×720 + README | ✅ 存在 |
| NSIS `result` | F 盘/C 盘均无 `result`；`C:\Program Files\Chatbot` 为 23:29 残留 | ❌ 14/14 未跑 |

### 9.2 未验证（不得写成通过）

- NSIS 14/14 安装/卸载：等桌面修复版脚本结果。
- 0.55.5 云端模式鉴权、多端同步并发写。
- A-05 迁移脚本实跑、生产库副本升级演练。
- v1.6.0 的 23 个新用例尚未实现。
- staging 正式 replay 到 `37f9357` 尚未执行。
- UI 的“六字段新增、409、版本回滚”浏览器交互尚未回归。

## 10. 变更记录

| 日期 | 变更 | 人 |
|---|---|---|
| 2026-11-26 00:30 | 首版：A-01/02/03/A-08 进 v1.6.0；A-04/05/06/07 进 v1.7.0；三个口径拍板 | 阿策 |
| 2026-11-26 02:25 | 补 A-01 群限额落库验收（create/update 同事务写 `group_channels`）；明确 rebind 为旧行 `revoked` + 新行 `pending`（行数 +1）并记 `from_bot/to_bot`；v1.6 用例 29→32 | 阿策 |
| 2026-11-26 02:35 | 复验发现限额只落库、回复链路 `policy()` 仍返回 0/0（`quota_allow` 直接放行）；补“运行期生效”验收与第 12 条用例，v1.6 用例 32→33 | 阿策 |

---

## 附录 A：v1.7.0 用例清单（16 条）

**A-04（3）**

1. `test_health_reports_0555_and_db_path`
2. `test_db_fallback_blocked`
3. `test_backup_restore_drill`

**A-05（5）**

4. `test_daily_isolated_by_bot`
5. `test_knowledge_shared`
6. `test_core_only_owner_bot`
7. `test_cross_host_isolated`
8. `test_legacy_tag_migration_double_write`

**A-06（4）**

9. `test_token_expires_401`
10. `test_viewer_cannot_delete`
11. `test_core_mark_audited`
12. `test_embed_no_token_in_localstorage`

**A-07（4）**

13. `test_recommend_only_authorized_group`
14. `test_recommend_disabled`
15. `test_recommend_frequency_cap`
16. `test_recommend_copy_author`

## 附录 B：验收命令汇总

```powershell
# v1.6.0（33 条）
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q `
  tests/test_v160_group_auth.py `
  tests/test_v160_bot_config.py `
  tests/test_v160_persona.py `
  tests/test_v160_compliance.py
# 期望：32 passed

# v1.7.0（16 条）
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q `
  tests/test_v170_memory_0555.py `
  tests/test_v170_memory_isolation.py `
  tests/test_v170_memory_sso.py `
  tests/test_v170_recommend.py
# 期望：16 passed

# 0.55.5 健康读回
Invoke-RestMethod http://127.0.0.1:8540/api/health | ConvertTo-Json -Depth 4
# 期望：ok=true, version=0.55.5, schema_version=2,
#       db 以 memory_eternal_0555.db 结尾

# 回滚演练
powershell -File scripts\rollback-drill.ps1 -From v1.7.0 -To v1.6.0
# 期望：exit 0, rto_seconds <= 600, data_loss = 0
```
