# v1.3.0 PRD — 多机器人控制台（数据隔离 + 全局选择器 + 全量矩阵）

| 项目 | 内容 |
|---|---|
| 文档版本 | v1.3.0-PRD-1 |
| 日期 | 2026-11-23（中国时间 UTC+8） |
| 作者 | 阿策（产品经理） |
| 状态 | 待 CEO 小梦评审；评审通过后冻结范围 |
| 生产基线 | **v1.2.2**，tag `prod-stable-v1.2.2`，HEAD `7880700`，8787 在线，网关 ready |
| 迁移基线 | 1 个 bot：`bot_080846a0515c`（值班小舟，QQ 2147314156，群 984074316，当前小粉夜班） |
| 只读基线快照 | `D:\Chatbot\staging\docs\design\v1.3.0\baseline-v122.json` |

> 版本口径：`prod-stable-v1.2.3` 的 tag 存在（指向 `8f72f8a`），但**不在生产 HEAD 上，未上线**。本文所有“生产”均指 v1.2.2 / `7880700`。
>
> 阅读顺序：§0–§3 是一页摘要（目标/非目标/范围/用户路径）；§4–§10 是可直接执行的交互、迁移、API 与验收细节。

## 0. 结论先行

1. v1.3.0 只做“**一个控制台管理多个 bot 记录 + 严格数据隔离 + 全局选择器 + 全量矩阵 + 唯一 QQ 绑定**”，不接第二个 QQ 的真实网关；第二网关、驱动生命周期、端口分配放 v1.4.0。
2. 生产当前只有 1 个 bot，因此 v1.3.0 的验收要在 staging 造“1 个已接入 + 1 个未接入”的两个 bot；生产迁移只回填 `bot_080846a0515c`。
3. 迁移先脚本、后 API/UI；迁移脚本必须可 dry-run、可重复执行、可回滚。回滚点：代码 `prod-stable-v1.2.2` + 迁移前数据库冷备。
4. 10 条验收标准全部可用命令或读回判定；P0 8 条，P1 2 条（批量操作、运维拆分）。P1 若 W3 延期，公告批量可延到 v1.3.1，启停/切班批量仍留在 v1.3.0。
5. 发版问题 ⑤（控制台拉起的执行器活不过 8787 重启）**未修，P0**；W1 必须修复并做重启演练，否则 v1.3.0 禁止走控制台发版，只能走 CLI/计划任务。

## 1. 目标

| # | 目标 | 可观测结果 |
|---|---|---|
| G1 | 数据隔离 | 9 张业务表全部带 `bot_id`，唯一键改为 `(bot_id, ...)`；迁移后主 bot 数据逐项一致 |
| G2 | 会话隔离 | 同一群、两个 bot 的提示词、人设、记忆、班次互不串；泄漏数 = 0 |
| G3 | 全局选择器 | 顶栏 `[全部 ▾]` + 每个 bot；选择写入 URL `?bot=`，刷新保持；单 bot 时五页签跟随 |
| G4 | 全量矩阵 | “全部”显示在线/网关/群数/当前班次/今日消息/5 分钟错误/最近换班；异常置顶 |
| G5 | 唯一绑定 | 一个 QQ 只能绑一个 bot；撞号 409，明确提示已绑给哪个 bot |
| G6 | 批量安全 | 只允许启停/切班/发公告；先预览影响面；默认全不选；确认词+一次性 token |
| G7 | 运维分层 | 实例级（版本/发版/备份/端口）与 bot 级（网关/账号/群白名单/模型）分区，不混排 |
| G8 | 回归门禁 | 多 bot smoke 14/14；pytest 全量 0 failed；迁移/回滚演练通过 |

## 2. 非目标

- 不接第二个真实 QQ、不做多网关并存、不做驱动进程生命周期与端口自动分配（v1.4.0）。
- 不做第二个平台适配器（官方机器人/微信/Telegram 等，v1.5.0 按老板指定顺序）。
- 不做 bot 删除、合并、跨库迁移；空壳/重复 bot 只允许“停用”，不删数据。
- 不改记忆抽取算法、人设正文、提示词策略、聊天语气。
- 不做多用户/RBAC/权限体系；v1.3.0 仍只允许 127.0.0.1 管理面。
- 不做移动端适配、桌面安装包重做；沿用 v1.2.2 客户端，只改页面。
- 本轮不清理生产群/机器人；清理由 CEO 另行批准（当前生产已只剩 1 个 bot）。

## 3. 范围与优先级

| 模块 | 内容 | 优先级 | 备注 |
|---|---|---|---|
| 数据迁移 | 9 表加 `bot_id`、复合唯一键、回填、校验、回滚脚本 | P0 | 先于 API/UI |
| 会话隔离 | `chat_settings`、记忆、人设、班次按 bot 作用域 | P0 | 功能核心 |
| 唯一绑定 | `bots.self_id` 唯一索引 + 应用层 409 | P0 | 防双回复 |
| 全量矩阵 | `/api/fleet/overview` + 顶栏 + 异常置顶 | P0 | 老板主视图 |
| 单 bot 五页签 | 对话/值班/记忆/人设/运维跟随选择 | P0 | 保持现有页面 |
| 批量操作 | 启停/切班/公告，预览+确认词+token | P1 | 公告可延 v1.3.1 |
| 运维拆分 | `instance` 与 `bots` 两段，前后端都不混 | P1 | 降低误操作 |
| 测试门禁 | pytest、隔离 smoke、生产 smoke、验收报告 | P0 | 发版闸门 |
| 文档证据 | PRD、计划、迁移报告、回滚报告、截图 | P0 | 每项带绝对路径 |

**范围膨胀时的砍法**：先砍“批量公告”，再砍“运维页视觉精修”；不砍数据隔离、唯一绑定、迁移/回滚、全量矩阵。

## 4. 用户路径

### 路径 A：老板看全量并处理未接入 bot
1. 打开总控台，默认 `?bot=all`；矩阵按“需要处理”排序，未接入/异常置顶。
2. 看到 A（值班小舟，在线，1 群，小粉夜班）与 B（未接入，0 群，网关 —）。
3. 点 B 行进入单 bot；顶栏切到 B，五页签只显示 B 的数据。
4. 在 B 的运维页绑定 QQ；若填了 A 已绑定的 QQ 号，页面原地报错：“已绑定给 值班小舟（bot_080846a0515c）”，不覆盖、不跳转。
5. 返回“全部”，B 仍显示未接入；不伪装在线。

### 路径 B：运营改 A 的人设/记忆/班次，再切 B
1. 顶栏选 A；在人设页保存 A 的文本；在记忆页看到 A 的事实；在值班页看到 A 的当前班次。
2. 顶栏切 B；人设页为空/默认，记忆页 0 条，值班页 B 自己的班次。
3. 切回 A；A 的文本、事实、班次原样还在。
4. 全程 URL 带 `?bot=<id>`；刷新/重开保持。

### 路径 C：批量停用
1. “全部”页点“批量操作”；默认 0 个勾选。
2. 勾选 A（B 未接入，置灰不可勾选，行内给「去接入」）；选“停用”；点“预览”。
3. 预览显示：影响 N 个 bot、M 个群、K 个未接入/离线跳过（N/M/K 按当前选择与群白名单实时计算，不写死）；确认词由服务端生成，不预填。未接入 bot 置灰不可勾选（D8）。
4. 不输入确认词不能执行；执行后只改已选且可执行的 A，未接入 B 不在选中集、不发任何请求；写审计事件（含选中列表、执行结果、跳过原因）。
5. 任意一步失败，页面显示逐 bot 结果，不整体回滚已成功的部分（明确列出）。

### 路径 D：运维分层
1. 进运维页，先看到“实例”区：版本 v1.2.2、tag、commit、端口 8787、备份、发版/回滚。
2. 下方“机器人”区：每个 bot 一张卡，含网关状态、QQ 账号、群白名单、模型、会话提示词入口。
3. 实例字段不出现在 bot 卡里；bot 字段不出现在实例区；生产实例的发版按钮只读/禁用。

## 5. 交互状态

| 状态 | 触发 | UI 表现 | 禁止 |
|---|---|---|---|
| 全局加载 | 首次打开/刷新 | 顶栏骨架 + 矩阵骨架；不显示假 0 | 不把未知当离线 |
| 空 | 0 个 bot | “还没有机器人”+ 添加入口 | 不显示空矩阵表头 |
| 首屏单 bot | 仅 1 个 bot 且无历史选择 | 顶栏仍显示 `[全部 ▾]` + 该 bot；默认进该 bot 的对话页 | 不隐藏选择器 |
| 首屏多 bot | ≥2 个 bot 且无历史选择 | 默认进“全部”矩阵；异常/未接入置顶；5 秒刷新 | 不默认落进单个 bot 的对话页 |
| 首屏记忆 | 刷新/重开 | 恢复 localStorage 上次选择（“全部”或某个 bot）；历史选择优先于按 bot 数取默认 | 不每次重置为“全部” |
| 全部 | 选“全部” | 矩阵 7 列；异常/未接入选中置顶；5 秒刷新 | 不把未接入算在线 |
| 未接入 | 无 `self_id`/网关未绑 | 灰色“未接入”；网关 `—`；群数 0；矩阵行置灰不可勾选 + 「去接入」；切班/公告禁用 | 不显示绿色在线点；不允许勾选进批量 |
| 异常 | 网关非 ready/5 分钟错误>0/状态过期 | 橙色/红色行；置顶；角标显示异常数 | 不自动重试写操作 |
| 状态过期 | 网关状态 >15 秒未更新 | 灰角标 `stale`；保留最后已知状态 + “最后更新 HH:mm:ss” | 不把旧“在线”当当前状态 |
| 状态未知 | 网关状态 >60 秒未更新 | 显示“状态未知”；不显示在线/离线 | 不把未知当离线 |
| 撞号 | 绑定的 QQ 已被其他 bot 使用 | 表单下方内联错误；给出已绑 bot 名称+ID；保留用户输入 | 不静默覆盖、不创建第二个绑定 |
| 批量空选 | 未勾选点预览 | 按钮禁用；提示“先选择机器人” | 不默认全选 |
| 批量预览 | 勾选后点预览 | 影响 N 个 bot/M 个群/K 个跳过；确认词；token 5 分钟有效 | 预览阶段不改任何状态 |
| 批量执行 | 确认词正确 + token 有效 | 逐 bot 进度/结果；失败项可重试 | 不重复执行同一 token |
| 迁移/只读 | 生产实例运维页 | 发版/回滚/备份按钮只读或禁用；显示“生产只读” | 不在生产页跑 pytest |
| 请求失败 | 4xx/5xx/超时 | 顶部 toast + 就地重试；保留当前选择 | 不做乐观更新 |

## 6. 数据模型与迁移

### 6.1 表变更

| 表 | 变更 | 新唯一键/索引 | 回填 |
|---|---|---|---|
| `personas` | 加 `bot_id TEXT NOT NULL` | PK `(bot_id, role_id)` | 全部 `bot_080846a0515c` |
| `person_facts` | 加 `bot_id` | UNIQUE `(bot_id, role_id, person_id, fact_key)`；索引 `(bot_id, role_id, person_id, updated_at)` | 同上 |
| `person_profiles` | 加 `bot_id` | PK `(bot_id, role_id, person_id)`；索引 `(bot_id, role_id, last_seen)` | 同上 |
| `group_facts` | 加 `bot_id` | UNIQUE `(bot_id, group_id, fact_key)`；索引 `(bot_id, group_id, created_at)` | 同上 |
| `deleted_facts` | 加 `bot_id` | 索引 `(bot_id, role_id, person_id, deleted_at)`、`(bot_id, group_id, deleted_at)` | 同上；防 A 的删除墓碑影响 B |
| `interaction_summaries` | 加 `bot_id` | 索引 `(bot_id, session_id, created_at)`、`(bot_id, role_id, person_id, created_at)` | 同上 |
| `role_switch_state` | 由单行 `id=1` 改为每 bot 一行 | PK `bot_id` | 原单行回填主 bot |
| `chat_settings` | 加 `bot_id` | PK `(bot_id, session_id)` | 原 `qq:group:984074316` 回填主 bot |
| `memory_extract_runs` | 加 `bot_id` | 索引 `(bot_id, created_at)`、`(bot_id, group_id, created_at)` | 同上 |
| `bots` | 加 `self_id TEXT` | UNIQUE 部分索引 `self_id WHERE self_id IS NOT NULL AND self_id <> ''` | 从 `config.self_id`/`config.uin` 回填；重复则迁移中止 |
| 已具备 | `messages`、`events`、`memories`、`announce_fires`、`bot_capabilities`、`health_checks`、`sessions` 已有 `bot_id` | 不改 | 只校验，不回填 |

**明确纳入但设计稿未列的 2 张表**：`deleted_facts`、`interaction_summaries`。原因：前者是删除墓碑，不隔离会让 A 的删除影响 B；后者是会话摘要，不隔离会串记忆。两者当前行数均为 0，迁移风险低。

**绑定键规范化**：`self_id` 统一 `trim()` 后按字符串存储；`2147314156` 与 `"2147314156"` 视为同一个，避免数字/字符串造成重复绑定。

**暂不纳入**：`commands`、`tasks`（当前 0 行，v1.3.0 批量操作走 `audit_log`/`events`，不写这两张表；v1.4.0 真派发时再加 `bot_id`）。若开发期决定批量走 `commands`，必须在 W2 追加迁移，不得运行期猜。

**空壳 bot 口径**：设计稿 03:30 记录的空壳 `bot_8212cf119b2f` 在本次 04:08 基线采集前已不存在；本迁移基线只按 1 个 bot。若开发期再次出现空壳/重复记录，按决策 D3 只“停用”不删除，且不参与迁移回填。

### 6.2 会话 key 决策（默认方案 D1）

采用 **复合键 `(bot_id, session_id)`**，不改对外 `session_id` 字符串（仍是 `qq:group:<群号>` / `qq:private:<QQ号>`）。

- 数据层：`chat_settings` PK `(bot_id, session_id)`；所有提示词/记忆查询带 `bot_id`。
- 日志/追踪：派生可读命名空间 `bot:<bot_id>|<session_id>`，只用于日志，不写入协议字段。
- 理由：字面前缀会破坏 OneBot 适配器的 `startswith("qq:group:")`、`rsplit(":",1)[-1]` 群号解析和 MCP `qq_send` 外部契约，风险大于收益。
- 若 CEO 要求字面前缀，需单独立项评估适配器/MCP 兼容，不能在本版本静默改。

### 6.3 迁移步骤（生产窗口内执行）

1. **冻结写入**：停 8787；确认 3000/3001/5099 不再有控制面连接；记录当前 `work_state`/`groups`。
2. **冷备**：`PRAGMA wal_checkpoint(TRUNCATE)`；用 SQLite backup API 生成备份——生产 `D:\Chatbot\backup\pre-v1.3.0-<id>\ccp.db`，staging `data\backup\pre-v130-<id>\ccp.db`；复制 `config\ccp.env`；对备份做 `PRAGMA integrity_check`。
3. **基线**：生成 `baseline-v122.json`（计数+哈希），与本文附录 A 对得上才继续。
4. **Dry-run**：`migrate_v130_multibot.py --dry-run` 输出将新建/重建的表、回填行数、重复 `self_id`、预计耗时；不写库。
5. **事务迁移**：连接先 `PRAGMA foreign_keys=ON`；`BEGIN IMMEDIATE`；建 `*_v130` 新表；`INSERT ... SELECT 'bot_080846a0515c', ...`；校验行数；`DROP` 旧表；`RENAME`；重建索引/视图；`PRAGMA foreign_key_check` 空；`COMMIT`。全过程一个事务，失败自动回滚。
6. **后校验**：`PRAGMA integrity_check` = ok；9 表无 `bot_id IS NULL/''`；主 bot 计数/哈希与基线一致；`bots.self_id` 唯一索引存在。
7. **写 meta**：`schema_meta` 写 `schema_version=1.3.0`、`migration_id`、`migrated_at`、`source_sha256`；供幂等判断。
8. **起服验证**：起 8787；`/api/system/info` 版本 1.3.0；`/api/fleet/bots` 1 个 bot；群 984074316、当前班次小粉；跑 smoke 14/14。

**中止条件**：`bots` 数量 ≠ 1 且没有显式映射文件；`self_id` 重复；备份 integrity 非 ok；迁移后计数/哈希不一致；`foreign_key_check` 非空。任一命中：不提交、不起服、按 6.4 回滚。

### 6.4 回滚步骤

1. 停 8787；确认无写入。
2. 用 `rollback_v130_multibot.py --db ... --backup ... --apply` 恢复迁移前 `ccp.db`；同时清 `-wal`/`-shm`。
3. 代码切回 `prod-stable-v1.2.2`（`7880700`）；确认工作树干净。
4. 起 8787；`/api/system/info.version == 1.2.2`；`/api/fleet/bots` 1 个；群 984074316；当前班次与迁移前一致。
5. 跑生产 smoke 14/14；`deploy_gate verify` exit 0。
6. 回滚报告写 `D:\Chatbot\run\rollback-v130-<id>.json`，附恢复前后计数/哈希。

**不可逆点**：迁移后一旦恢复群消息/写入新事实，再恢复旧备份会丢这批新数据。因此生产迁移只在 02:00–04:00 窗口、停服状态下做；窗口内失败直接恢复；超过窗口需 CEO 批准“导出增量后再恢复”。

### 6.5 迁移报告契约

`migrate_v130_multibot.py` 输出 JSON，至少含：

```json
{
  "ok": true,
  "migration_id": "20261123-041500",
  "schema_before": "1.2.2",
  "schema_after": "1.3.0",
  "bot_id": "bot_080846a0515c",
  "changed": 9,
  "counts_before": {"personas": 4, "person_facts": 4},
  "counts_after": {"personas": 4, "person_facts": 4},
  "hash_before": {"personas": "..."},
  "hash_after": {"personas": "..."},
  "orphans": 0,
  "duplicate_self_id": [],
  "integrity_check": "ok",
  "foreign_key_check": [],
  "elapsed_ms": 1234
}
```

## 7. API 契约（最小集）

| 方法 | 路径 | 行为 | 失败 |
|---|---|---|---|
| GET | `/api/fleet/overview` | 矩阵一行一个 bot：`bot_id,name,platform,online,gateway_ready,group_count,current_role,today_messages,errors_5m,last_switch_at,status,anomaly` | 503 `gateway_unavailable` 时该列返回 `null`，不伪造 |
| GET | `/api/bots/{bot_id}/gateway` | 单 bot 网关：`state,ready,self_id,groups,last_error` | 404 `bot_not_found` |
| POST | `/api/bots/{bot_id}/gateway/start\|stop` | 单 bot 启停；先检查端口/账号冲突 | 409 `port_in_use`/`qq_already_bound` |
| POST | `/api/bots` | 创建 bot；`config.self_id` 唯一 | 409 `qq_already_bound`，detail 带 `bot_id/bot_name` |
| PATCH | `/api/bots/{bot_id}` | 改配置；改 `self_id` 同样校验唯一 | 409 同上 |
| POST | `/api/fleet/bulk/preview` | body `action,bot_ids,shift_role_id?,announce_text?`；返回影响面+`preview_token` | 400 `no_bots_selected`/`invalid_action` |
| POST | `/api/fleet/bulk/execute` | body `preview_token,confirm`；token 一次性 5 分钟 | 400 `token_invalid`/`confirm_mismatch` |
| GET | `/api/ops/summary` | 顶层 `instance` 与 `bots` 两段；字段不混 | 503 |
| GET/PUT | `/api/personas?bot_id=` | 人设按 bot；PUT body `items[].bot_id` | 400 `bot_id_required`（多 bot 且缺省） |
| GET | `/api/memory/persons\|facts?bot_id=` | 记忆按 bot | 同上 |
| GET/PUT | `/api/chat/settings?bot_id=&session_id=` | 提示词按 `(bot_id,session_id)` | 同上 |
| GET | `/api/roles/state?bot_id=` | 当前班次按 bot | 404 |

**bot_id 缺省规则**：当前只有 1 个 bot 时，可回退默认 bot；≥2 个 bot 时，所有 bot 级接口缺 `bot_id` 返回 400 `bot_id_required`，禁止猜。所有响应带 `bot_id` 便于前端校验。

**绑定前置校验**：若 `self_id` 已在 `/api/qq/accounts` 登录、但没有绑定任何 bot，返回 409 `qq_logged_in_unbound`，必须显式 `confirm_unbound=true` 才允许继续；默认拒绝。用于拦住 2472674814 这类“已登录、无 bot 记录、24 群”的账号，防止误绑。

**409 结构**：

```json
{"detail":{"code":"qq_already_bound","self_id":"2147314156","bot_id":"bot_080846a0515c","bot_name":"值班小舟"}}
```

## 8. 验收标准（10 条）

> 全部在 staging 的**两个互不复用的实验室**执行；生产 `D:\Chatbot\app`、`D:\Chatbot\data`、8787 只做只读核对。每条都要落证据到 `D:\Chatbot\staging\docs\evidence\v1.3.0\<AC>\`。

**实验室 A：迁移库（只跑 AC-01、AC-02、AC-10）**

| 项 | 值 |
|---|---|
| DB | `D:\Chatbot\staging\data\migration-lab-qa2\ccp.db`（生产库 `D:\Chatbot\data\ccp.db` 的只读副本；重跑用 `data\migration-lab-<新id>\ccp.db`，不复用上次迁移后的库） |
| bot | 仅 `bot_080846a0515c`，`self_id=2147314156`，共 1 bot |
| 端口 | 8788，只在 AC-10 服务级回滚时临时起服，验完即停 |
| 禁止 | 不 seed、不建第二个 bot、不跑 AC-03~09 |

```powershell
$MIG_DB = "D:\Chatbot\staging\data\migration-lab-qa2\ccp.db"
$MIG_BASE = "http://127.0.0.1:8788"
```

**实验室 B：隔离库（只跑 AC-03 ~ AC-09）**

| 项 | 值 |
|---|---|
| DB | 每次 seed 新建：`D:\Chatbot\staging\.pytest_tmp\seed-two-bots-<timestamp>\ccp.db`，以 fixture JSON 的 `db` 字段为准 |
| 端口 | 控制面 8791、fake OneBot 13005；被占用时顺延 8793/13007，实际端口写进证据 |
| A | `self_id=20001`（**仅隔离库成立**）、`config.groups=[984074316]`、`work_state=working`、1 人设/1 事实/1 班次 |
| B | `self_id=20002`、`config.groups=[]`、`work_state=stopped`、无人设/无事实；`/api/bots/{B}/gateway` 返回 `state=unbound` |
| 禁止 | 不引用迁移库的 bot/DB；fake OneBot 不向真实群发送，真实群消息 delta 必须为 0 |

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe scripts\seed_two_bots.py --port 8791 --onebot-port 13005 --a-self-id 20001 --b-self-id 20002 --json docs\design\v1.3.0\fixture-two-bots.json
$fx = Get-Content docs\design\v1.3.0\fixture-two-bots.json -Raw -Encoding UTF8 | ConvertFrom-Json
$A = $fx.bot_a.id; $B = $fx.bot_b.id
$ISO_BASE = "http://127.0.0.1:8791"; $ISO_DB = $fx.db
```

**两库禁止复用**：不得同库、同端口、同 bot_id；`bot_080846a0515c` 只存在于迁移库，A/B 只存在于隔离库；同一条 AC 只引用自己实验室的 DB 与端口。AC-09 的 `smoke_isolated.py` 另建临时库（`self_id` 以脚本为准，当前 20001/20002），不复用 AC-03~08 的 A/B fixture，也不影响 AC-06 的 `20001` 撞号判据。

> self_id 口径（D18，2026-11-23 05:30）：隔离库 A=`20001`、B=`20002`，禁止复用生产号 `2147314156`；PRD §8 此前 A=`2147314156` 的条款作废；AC-06 撞号改用 `20001`（唯一绑定判据不依赖真实生产号）。

### AC-01 迁移幂等与结构完整
```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe scripts\migrate_v130_multibot.py --db $MIG_DB --bot-id bot_080846a0515c --apply --report docs\design\v1.3.0\migrate-report-1.json
.\.venv\Scripts\python.exe scripts\migrate_v130_multibot.py --db $MIG_DB --bot-id bot_080846a0515c --apply --report docs\design\v1.3.0\migrate-report-2.json
.\.venv\Scripts\python.exe scripts\verify_v130.py schema --db $MIG_DB --baseline docs\design\v1.3.0\baseline-v122.json
```
**通过**：第一次 `ok=true`；第二次 `changed=0`（幂等）；`schema` 退出码 0；9 表都有非空 `bot_id`；复合唯一键存在；`integrity_check=ok`；`foreign_key_check=[]`；`orphans=0`；无重复 `self_id`。

### AC-02 主 bot 数据逐项一致
```powershell
.\.venv\Scripts\python.exe scripts\verify_v130.py backfill --db $MIG_DB --bot-id bot_080846a0515c --baseline docs\design\v1.3.0\baseline-v122.json
```
**通过**：主 bot 的 `personas=4`、`person_facts=4`、`person_profiles=3`、`group_facts=1`、`role_switch_state=1`、`chat_settings=1`、`memory_extract_runs=15` 与基线一致；各表 canonical hash 与 `baseline-v122.json` 完全一致；`bot_id` 无 NULL/空串。

### AC-03 同一群两个 bot 的提示词不串
```powershell
.\.venv\Scripts\python.exe scripts\verify_v130.py isolation --base $ISO_BASE --bot-a $A --bot-b $B --session qq:group:984074316 --json docs\design\v1.3.0\isolation.json
curl.exe -s "$ISO_BASE/api/chat/settings?bot_id=$A&session_id=qq:group:984074316"
```
**通过**：A 写入 `A-only`、B 写入 `B-only` 后，两次 GET 分别逐字读回；DB `chat_settings` 同 `session_id` 有 2 行、`bot_id` 不同；20 次交错读写泄漏数 `leaks=0`；B 的提示词不包含 `A-only`。

### AC-04 同一群两个 bot 的人设/记忆/班次不串
```powershell
.\.venv\Scripts\python.exe scripts\verify_v130.py isolation --base $ISO_BASE --bot-a $A --bot-b $B --session qq:group:984074316 --scope persona,memory,role --json docs\design\v1.3.0\isolation-all.json
```
**通过**：A 的人设/事实/班次写入后，B 读回为空或 B 自己的值；切回 A 原样；`personas`、`person_facts`、`role_switch_state` 各 2 行（A/B 各 1），`bot_id` 正确；`leaks=0`。

### AC-05 全量矩阵字段与排序
```powershell
curl.exe -s "$ISO_BASE/api/fleet/overview"
.\.venv\Scripts\python.exe scripts\verify_v130.py fleet --base $ISO_BASE --db $ISO_DB --json docs\design\v1.3.0\fleet.json
```
**通过**：行数 = bot 数；每行含 7 个指标 + `anomaly: bool` + `last_seen`，顶层含 `updated_at` 与 `anomaly_bots: int`（缺 `updated_at`、任一 `last_seen`、`anomaly`、`anomaly_bots` 即 FAIL）；`updated_at` 为本次响应生成的服务端毫秒时间戳，`last_seen` 与该 bot 的 `bots.last_seen_at` 一致；B（未接入）排在 A（在线）之前；B 的 `online=false`、`gateway_ready=false`、`group_count=0`；`today_messages`/`errors_5m` 与 SQL 计数一致；`anomaly` = `stale || status_unknown || work_state!='working' || gateway_ready==false || errors_5m>0`；判据 `anomaly_bots == 按该表达式逐行为真的行数`。

**D9 stale 三档**（改 staging DB `bots.last_seen_at` 后重读 `curl`，三档各留截图与 JSON）：

```powershell
# $A 来自 fixture；now 为当前毫秒
# 三档依次把下面的 5000 换成 20000、90000：1) fresh 2) stale 3) unknown
.\.venv\Scripts\python.exe -c "import sqlite3,time; c=sqlite3.connect(r'$ISO_DB'); c.execute('UPDATE bots SET last_seen_at=? WHERE id=?',(int(time.time()*1000)-5000,'$A')); c.commit()"
```

**判据**：`≤15s` → `stale=false`、`status_unknown=false`，按 `last_seen` 正常显示在线/离线；`>15s` → `stale=true`（灰角标），仍可显示最后已知状态但带“最后更新 HH:mm:ss”；`>60s` → `status_unknown=true`、`online` 为 `null` 或不下发，页面必须显示“状态未知”，不得显示“在线/离线”；`updated_at`/`last_seen` 缺失或类型不是毫秒时间戳，AC-05 判 FAIL。

> 三档必须在心跳回写前读回；若隔离库实例（`$ISO_BASE`）的状态同步会覆盖 `last_seen_at`，用该库副本另起实例（不占 8791）或暂停心跳复现。三档任一无法稳定复现，AC-05 判 FAIL，不允许只验 fresh 档。

### AC-06 一个 QQ 只能绑一个 bot
**前置**：隔离库 A 已绑定 `20001`（`$fx.bot_a.self_id` 必须逐字等于它），本 AC 只在隔离库执行，不引用迁移库。
```powershell
.\.venv\Scripts\python.exe scripts\verify_v130.py binding --base $ISO_BASE --bot-a $A --bot-b $B --dup-self-id 20001 --json docs\design\v1.3.0\binding.json
```
**通过**：`POST /api/bots` 与 `PATCH /api/bots/{B}` 使用 20001 都返回 409；`detail.code=qq_already_bound`；`detail.bot_id=A`、`bot_name=值班小舟`；A 的绑定未被改写；直接 SQL 插入重复 `self_id` 报 `UNIQUE constraint failed`（证明是数据库约束，不只是应用层）。另外，绑定已登录未登记的 2472674814 默认返回 409 `qq_logged_in_unbound`，带 `confirm_unbound=true` 才允许（该条需 fake 驱动模拟该账号；无法模拟时只记录，不计入 AC-06 的撞号通过条件）。

### AC-07 批量预览、默认不选、确认词与 token
```powershell
.\.venv\Scripts\python.exe scripts\verify_v130.py bulk --base $ISO_BASE --bot-a $A --bot-b $B --json docs\design\v1.3.0\bulk.json
```
**通过**：
- `bot_ids=[]` 返回 400 `no_bots_selected`；未接入 B 在 UI 置灰不可勾选、行内有「去接入」，直接提交 `bot_ids=[B]` 返回 400 `bot_unbound`（D8）。
- 预览返回 `selected`、`affected_bots`、`affected_groups`、`skipped`、`skipped_unbound`、`skipped_offline`、`affected_group_ids`、`requires_confirm`；其中 `affected_bots` = 已选且可执行数，`affected_groups` = 这些 bot 群白名单并集去重数，`skipped` = 未接入/离线数。**只校验上述等式，不写死任何数字。**
- 判据：preview 的 `affected_group_ids` 与 execute 后实际变更群并集逐项相等（集合相等，顺序无关；只取这些 bot 的群白名单，不含 `discovered`/`history`）；接口只回计数、不回群集合则 AC-07 FAIL。
- 预览前后 DB `work_state` 不变；无 token 执行 400；错误确认词 400；正确 token+确认词执行 200；逐 bot 结果 executed/skipped 与预览一致；同一 token 二次使用 400。
- 「执行时跳过」只作兜底：preview 后把 A 的网关置为离线，execute 计入 `skipped_offline`，该 bot 不产生写操作，影响面按预览集合扣除。
- 审计事件含 action、选中列表、跳过原因；`DELETE`/`unknown` 等动作 400。

### AC-08 运维页实例/bot 分层
```powershell
curl.exe -s "$ISO_BASE/api/ops/summary"
```
**通过**：顶层只有 `instance`、`bots` 两段；`instance` 含 `version,tag,commit,port,backup,release`；`bots[]` 每项含 `bot_id,gateway,account,groups,model`；`bots[]` 内不出现 `version/tag/commit/port/backup/release`；页面 DOM `[data-ops-scope="instance"]` 恰好 1 个、`[data-ops-scope="bot"]` 数量 = bot 数；1280×720 截图无重叠。

### AC-09 多 bot smoke 与全量 pytest
```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\smoke_isolated.py --port 8791 --onebot-port 13005
```
**通过**：pytest `0 failed`，`passed >= 227`（v1.2.2 基线 227）；隔离 smoke `SMOKE 14/14 passed`；S10 输出 `bots=2 duty>=1 dup_account=0`（不能只断言 1 个 bot）；真实群消息 delta=0；不占用 8787/3000/5099。

### AC-10 迁移 → 回滚 → 再迁移
```powershell
$pre = (Get-ChildItem (Join-Path (Split-Path $MIG_DB) 'backup\pre-v130-*\ccp.db') | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
if (-not $pre) { throw "no pre-migration backup; AC-01 failed" }
New-Item -ItemType Directory -Force .pytest_tmp\v130-rollback | Out-Null
Copy-Item $pre .pytest_tmp\v130-rollback\ccp-pre.db -Force
Copy-Item $MIG_DB .pytest_tmp\v130-rollback\ccp.db -Force
.\.venv\Scripts\python.exe scripts\rollback_v130_multibot.py --db .pytest_tmp\v130-rollback\ccp.db --backup .pytest_tmp\v130-rollback\ccp-pre.db --apply --report docs\design\v1.3.0\rollback-report.json
.\.venv\Scripts\python.exe scripts\verify_v130.py rollback --db .pytest_tmp\v130-rollback\ccp.db --baseline docs\design\v1.3.0\baseline-v122.json
```
**前置**：迁移脚本在 `--apply` 前必须自动生成 `(Split-Path $MIG_DB)\backup\pre-v130-<id>\ccp.db`；没有这份备份，AC-01/AC-10 都判失败。
**通过**：回滚退出 0；库中不再有 `bot_id` 列/复合键；计数/哈希与基线一致；`integrity_check=ok`；用 v1.2.2 代码对该库起 `$MIG_BASE`，`/api/system/info.version=1.2.2`、bot 数=1；再次迁移仍 `ok=true`；全程在副本上做，不碰生产 `D:\Chatbot\data\ccp.db`。

### 生产零改动（本轮闸门，不计入产品 AC）
```powershell
git -C D:\Chatbot\app status --porcelain
git -C D:\Chatbot\app rev-parse HEAD
(Invoke-RestMethod http://127.0.0.1:8787/api/system/info).version
```
**通过**：输出为空；HEAD `7880700066257949bc46cb6ac83caf7afde61be3`；version `1.2.2`；8788 未监听。

## 9. 风险

| # | 风险 | 影响 | 概率 | 缓解 | Owner |
|---|---|---|---|---|---|
| R1 | 迁移重建表损坏生产数据 | P0，丢记忆/人设 | 中 | 冷备 + 事务 + 副本演练 2 次 + 前后哈希 | 阿拓/阿验 |
| R2 | 会话 key 改动破坏 OneBot/MCP 解析 | P0，发错群/发不出 | 中 | 采用复合键，不改对外 `session_id`；适配器契约测试 | 阿拓 |
| R3 | 只有一个网关，v1.3.0 无法真的双 bot 在线 | P1，UI 误解 | 高 | 未接入明确灰显；批量跳过；v1.4.0 才接第二网关 | 阿构/阿绘 |
| R4 | 班次调度仍是全局单例 | P0，切班串 bot | 中 | v1.3.0 加 `bot_id` 守卫；只有 1 个已接入 bot；v1.4.0 前必须改调度器 | 阿拓 |
| R5 | 矩阵 N+1 查询拖慢首页 | P2 | 中 | 单条聚合 SQL + 5 秒缓存 + 最多 50 bot | 阿拓 |
| R6 | 历史重复 `self_id` 导致唯一索引建不起来 | P0，迁移中止 | 低 | 迁移前报告重复项，人工决定；不自动合并 | 阿策 |
| R7 | 控制台发版执行器 ⑤ 未修 | P0，发版中断/状态卡死 | 高 | W1 修复 + 8787 重启演练；未修前只走 CLI/计划任务 | 阿拓/阿构 |
| R8 | 生产库有 2 个已登录 QQ（2147314156、2472674814），后者无 bot 记录、24 群 | P0，误绑/误发 | 中 | 唯一绑定排除未登记账号；2472674814 先只读记录，待老板确认后再处理 | 阿策/小梦 |
| R9 | staging 与生产数据量/版本漂移 | P1，验收失真 | 中 | 用生产库副本做迁移演练；基线 JSON 固定 | 阿验 |
| R10 | 回滚窗口外恢复丢新消息 | P0 | 低 | 冻结写入；窗口内回滚；超窗需 CEO 批准并导出增量 | 阿策 |

## 10. 回滚点与发版闸门

**回滚点**
- 代码：`prod-stable-v1.2.2` = `7880700066257949bc46cb6ac83caf7afde61be3`。
- 数据库：`D:\Chatbot\backup\pre-v1.3.0-<id>\ccp.db`（迁移前冷备）。
- 配置：`D:\Chatbot\config\ccp.env` 同目录备份。
- 触发：任一 AC 失败、跨 bot 泄漏、迁移哈希不一致、8787 5 分钟未 ready、smoke 非 14/14、控制台出现 5xx。
- 执行：阿构执行，阿验验证，阿策判定，小梦批准。

**发版闸门（四项缺一不发）**
1. `pytest` 全绿（0 failed，passed ≥ 227）。
2. 隔离 smoke 14/14（2 bot）+ 生产 smoke 14/14。
3. 阿验验收报告：10 条 AC 全 PASS，附命令输出/截图/绝对路径。
4. 小梦终验签字。

**窗口**：02:00–04:00（中国时间）。失败 10 分钟内回滚 v1.2.2。发版前 24 小时冻结 `D:\Chatbot\app` 与迁移脚本。

## 附录 A：生产基线（2026-11-23 04:08，只读）

| 项 | 值 |
|---|---|
| 控制面 | `http://127.0.0.1:8787`，`/api/system/info.version=1.2.2` |
| 生产 HEAD | `7880700066257949bc46cb6ac83caf7afde61be3` |
| 生产 tag | `prod-stable-v1.2.2`（annotated，tag object `9f630640...`） |
| 工作树 | `git status --porcelain` 为空 |
| 网关 | `ready=true`，驱动 SnowLuma，3000/3001/5099 loopback |
| bot | 1 个：`bot_080846a0515c` 值班小舟，QQ 2147314156，群 984074316，`working` |
| 当前班次 | 小粉夜班 00:00–06:00，下一班小早 06:00 |
| staging 8788 | 未监听（`Get-NetTCPConnection -LocalPort 8788` 无结果） |
| DB | `D:\Chatbot\data\ccp.db`，`integrity_check=ok` |
| DB 计数 | personas 4 / person_facts 4 / person_profiles 3 / group_facts 1 / role_switch_state 1 / chat_settings 1 / memory_extract_runs 15 / messages 173 / events 427 |
| 已登录 QQ | 2147314156（小梦，绑定 bot）、2472674814（散修道人，24 群，无 bot 记录） |

## 附录 B：本轮交付边界

- 只写文档与只读证据，不修改 `D:\Chatbot\app`、`D:\Chatbot\data`、`D:\Chatbot\config`，不重启 8787，不启动 8788，不发群。
- 文档路径：`D:\Chatbot\staging\docs\design\v1.3.0\PRD-v1.3.0.md`、`plan-4w.md`。
- 基线快照：`D:\Chatbot\staging\docs\design\v1.3.0\baseline-v122.json`。
- 生产版本口径统一写 **v1.2.2**；`prod-stable-v1.2.3` 只作为“存在但未上线”的 tag 提及。
