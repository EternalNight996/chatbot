# Chatbot R1 设计稿（A–E）

- 分支：`feat/r1-multigroup-memory`（基于 staging 工作树快照 `00c2752`）
- 目标：多群授权、单机器人配置、拟人化、memory-eternal 0.54、推荐位、合规招募
- 生产：`D:\Chatbot\app`、8787、生产库均未改动
- 隔离实例：控制面 `127.0.0.1:8790`，假网关 `127.0.0.1:13003`，记忆服务 `127.0.0.1:8792`

## A. 多群与独立配置

### A1 授权群表 `group_channels`

| 字段 | 类型 | 说明 |
|---|---|---|
| group_id | TEXT | QQ 群号 |
| bot_id | TEXT FK bots(id) | 绑定的机器人 |
| enabled | INTEGER | 停用立即拒绝 |
| shift | TEXT JSON | 单群班次窗口；空=跟随 bot |
| proactive_enabled | INTEGER | 单群主动发言开关 |
| hourly_cap / daily_cap | INTEGER | 单群主动消息上限 |
| recruit_enabled | INTEGER | 招募话术开关（默认 0） |
| persona_override | TEXT | 单群人设覆盖；空=机器人自己的 |
| note / created_at / updated_at | | |

主键 `(group_id, bot_id)`：同一群可以授权多个机器人做端点分流，但每行只有一个明确绑定；
自动回复按 `(bot_id, group_id)` 精确命中，不会串 bot。

后台 API：`GET/POST /api/groups`、`GET/PUT/DELETE /api/groups/{group_id}`、`POST /api/groups/migrate`。
页面：`http://127.0.0.1:8790/groups`，可增删改、改上限/主动/招募/班次。不再手改配置文件。

### A2 多群并发

- 限流 key 使用 `session_id`（`p:` / `faq:` / `amb:`），群间独立。
- `group_send_log` 按 `(group_id, bot_id, kind)` 记账，跨重启执行小时/日上限。
- 单群异常只影响该群：`decide` 返回 `group_not_allowed` / `group_proactive_off`，不抛全局。
- 验证：5 群并发发送 5/5 成功；单测 5 群策略互不影响。

### A3 分层配置

固定优先级：**代码默认 < 全局默认 < `bots.config` < `group_channels` 单群配置**。
实现：`src/ccp/config_layers.py::resolve_config`。

单群只允许覆盖：`strategy_passive`、`strategy_proactive`、`active_hours`、`hourly_cap`、`daily_cap`、
`persona`、`recruit_enabled`、`duty`。模型/密钥/供应商只能在单机器人配置里，群配置不能越权改模型。

单机器人策略微调：`bots.config.strategy_overrides = {"faq": {"cooldown_s": 100}}`，
只覆盖 preset 的数值/时段，不影响其他机器人。

### A4 迁移

- 群白名单：`bot.config.groups` → `group_channels`，启动或建/改机器人时自动迁移，迁完从 config 删除。
- 全局 AI 键 → 单机器人 config：`scripts/migrate_r1_config.py`（可 dry-run）。
- 完整旧键→新键→默认值清单见 `MIGRATION.md`。
- 迁移桥：表里没有该群时才读一次旧 `config.groups`；表里有行（含停用）则只认表。
  生产启动迁移后旧键为空，桥自动失效。

## B. 拟人人设

- `src/ccp/services/humanize.py`：
  - `ROBOTIC_PATTERNS` 28 条判定规则（作为/我是 AI、以下是、首先其次最后、希望对你有帮助、
    有什么可以帮您、综上所述、值得注意的是、语言模型、Markdown 标题/加粗标签等）。
  - `finalize_reply` 清洗 + 字数口径：默认 ≤40 字，步骤类 ≤80 字；清洗后仍命中则整句删除。
  - `detect_robotic` 返回命中 id，测试要求 0 命中。
- 系统提示同步写入「不要机器味 + 40/80 字」约束。
- 人设按 bot 存：`bots.persona`（`MemoryService` 的 bot 级 persona）。启动时
  `BotService.ensure_persona_per_bot` 把旧角色人设一次性复制到空槽；之后只读 bot 自己的人设。
  空槽兜底只在迁移前生效。

## C. memory-eternal 0.54

### C1 独立服务

- 版本 `0.54.1`，独立进程：`node lib/web.js --port 8792 --vault F:\MengBotJob\_handoff\CHATBOT-R1\memory-vault`
- 独立库名：`MEMORY_DB_FILE=memory-eternal-r1.db`
- 实际 DB：`F:\MengBotJob\_handoff\CHATBOT-R1\memory-vault\memory-eternal-r1.db`
- 不复用 `ccp.db`；chatbot 只通过 HTTP API 读写，不复制记忆正文。
- 原计划 8791 被另一个 chatbot 实例占用，实际改用 8792，并写进配置 `CCP_MEMORY_ETERNAL_URL`。

### C2/C3 隔离与共享

0.54 的 `cards` 表没有 host/type 列，使用标签承载范围：

| 逻辑字段 | 落地 |
|---|---|
| host | tag `host:<bot_id>` |
| type | tag `memtype:daily` / `memtype:knowledge` |
| core | 0.54 原生 `kind='core'` + `host` tag |

检索规则（`src/ccp/services/eternal_memory.py`）：

- daily：只返回 `host == 当前 bot`；
- knowledge：跨 host 共享；
- core：只返回当前 host，分数 `score*1.5 + 2`；
- 写入后调用 `/api/audit/approve` 入库；core 只能由界面/接口显式标记。

表结构/迁移 SQL：`schema/memory_eternal_v054.sql`（`card_scope` 视图 + 索引，不改 0.54 表结构）。
隔离测试：两 host daily 互不可见、knowledge 互可见、core 仅本 host。

### C4 界面

- 同源页面 `http://127.0.0.1:8790/memory-eternal`，控制面右下角入口。
- 列表支持宿主/类型/核心筛选，可写 knowledge/daily，可标/取消 core。
- 后端接口：`/api/memory/eternal/health|carts|cards|search|core`。

### C5 核心记忆

- 字段：0.54 `kind='core'`；接口 `/api/memory/eternal/core`；界面「标为核心/取消核心」。
- 检索加权：core ×1.5 + 2；system prompt 优先注入 `【核心记忆·必须遵守】`。
- 计入 `cards` 视图 `is_core`，便于审计。

## D. 产品推荐位

- 服务：`src/ccp/services/recommend.py`；文案 `data/recommend.json`（`text`、`window`、`products`、`author`）。
- 只在知识类回答追加；每 N 条知识回复最多 1 次；`recommend_state` 跨重启计数。
- 闲聊/陪聊/打招呼不追加。
- 默认文案：`顺带说下，memory-eternal 和 MengBot 是梦神做的。`
- 配置 API：`GET/PUT /api/recommend/config`。

## E. 拉人与合规

- 招募信息只写 QQ 个人资料：`RecruitService.profile_fields()` → OneBot `set_qq_profile`；
  接口 `POST /api/recruit/profile`（显式触发，不自动群发）。
- 群内话术：只在 `group_channels.recruit_enabled=1` 且被 @ 或话题相关时说一句；
  `group_send_log` 限每小时 ≤2 次；不发链接、不群发、不私聊陌生人。
- 合规拦截：短链/URL/加空格变形字（`进 群`、`v x`）直接拒绝，不做绕审核改写。
- 配置 API：`GET/PUT /api/recruit/config`，保存时先跑合规校验。

## 回滚

1. 停 8790/13003/8792 隔离进程（PID 见 `run/`）。
2. `git -C D:\Chatbot\worktrees\r1 checkout 00c2752` 或删除 worktree。
3. 生产未改动，无需回滚生产；staging 8788 未重启、未改库。
4. 若上线后回滚：恢复上一 tag + 备份的 `data/ccp.db`；`group_channels`/`recommend_*` 为新增表，
   旧代码会忽略，不回滚也不影响旧逻辑。
