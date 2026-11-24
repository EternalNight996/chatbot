# R1 迁移清单（旧键 → 新键 → 默认值）

原则：迁移是单向、幂等、可 dry-run 的；迁完旧键删除，不留两套并存。
执行：`python scripts/migrate_r1_config.py --db <隔离库> --data <data_dir> [--dry-run]`

## 1. 全局 AI 设置 → 单机器人 `bots.config`

| 旧位置/键 | 新键（bots.config） | 默认值 | 说明 |
|---|---|---|---|
| `CCP_LLM_PROVIDER` / `ai.json.llm_provider` | `llm_provider` | `teamorouter` | 每 bot 可独立换供应商 |
| `CCP_LLM_MODEL` / `ai.json.llm_model` | `llm_model` | `deepseek-v4-flash` | A 改模型不影响 B |
| `ai.json.ai_enabled` | `ai_enabled` | `true` | 单 bot 开关 |
| `CCP_AI_REQUIRE_MENTION` | `strategy_passive` | `mention` | true=mention，false=open |
| `CCP_AI_COOLDOWN` | `cooldown_s` | `8` | 单 bot 冷却 |
| `CCP_AI_MAX_TOKENS` | `max_tokens` | `300` | 单 bot 输出上限 |
| `ai.json.ai_proactive_enabled` | `proactive_enabled` | `false` | 单 bot 主动开关 |
| `ai.json.ai_proactive_interval` | `proactive_interval_min` | `60` | 分钟 |
| `ai.json.ai_proactive_sessions` | `proactive_sessions` | `""` | 逗号分隔 |
| `ai.json.ai_proactive_prompt` | `proactive_prompt` | `""` | 文案 |
| `data/strategies.json` 全局 overrides | `strategy_overrides` | `{}` | 单 bot 按 preset id 覆盖数值 |
| `bots.config.groups` | `group_channels` 行 | 见下 | 迁完删除 `groups` |
| 角色人设 `personas.persona` | `bots.persona`（bot 级 memory） | 角色原文 | 只填空槽，不覆盖已有 |

## 2. 群白名单 → `group_channels`

| 旧字段 | 新字段 | 默认值 |
|---|---|---|
| `bots.config.groups[]` | `group_channels.group_id` | — |
| 所属 bot | `group_channels.bot_id` | 必填 |
| 无 | `enabled` | `1` |
| 无 | `shift` | `""`（跟随 bot duty） |
| 无 | `proactive_enabled` | `1` |
| `strategy_proactive.hourly_cap` | `hourly_cap` | `5` |
| `strategy_proactive.daily_cap` | `daily_cap` | `30` |
| 无 | `recruit_enabled` | `0` |
| 无 | `persona_override` | `""` |

迁移触发点：
1. 启动时 `GroupRegistry.migrate_legacy()`；
2. `POST /api/bots` 新建后；
3. `PATCH /api/bots/{id}` 且 body 带 `config.groups` 时；
4. 手动 `POST /api/groups/migrate`。

迁移后 `bot.config.groups` 被删除。迁移桥只在 `group_channels` 没有该 `(group_id,bot_id)` 行时
读一次旧键；一旦有行（即使停用）只认表，避免重新启用已停用群。

## 3. 新增表

| 表 | 用途 | 来源 |
|---|---|---|
| `group_channels` | 授权群 + 单群策略 | `schema/r1_groups.sql` |
| `group_send_log` | 主动/招募发送台账（小时/日上限） | `schema/r1_groups.sql` |
| `recommend_log` | 推荐位审计 | `schema/r1_groups.sql` |
| `recommend_state` | 每 N 条知识回复计数 | `schema/r1_groups.sql` |
| `card_scope`（视图） | memory-eternal 0.54 的 host/type/core 投影 | `schema/memory_eternal_v054.sql` |

## 4. memory-eternal 0.54

| 配置 | 实际值 |
|---|---|
| `CCP_MEMORY_ETERNAL` | `1` |
| `CCP_MEMORY_ETERNAL_URL` | `http://127.0.0.1:8792` |
| `CCP_MEMORY_ETERNAL_DB` | `memory-eternal-r1.db` |
| `CCP_MEMORY_ETERNAL_VAULT` | `F:\MengBotJob\_handoff\CHATBOT-R1\memory-vault` |
| 启动命令 | `node lib/web.js --port 8792 --vault <vault>` + `MEMORY_DB_FILE=memory-eternal-r1.db` |

卡片标签契约：`host:<bot_id>`、`memtype:daily|knowledge`；核心记忆 `kind='core'`。

## 5. 回滚

- 代码：`git checkout <上一 tag>`；新增表/视图旧代码会忽略。
- 数据：恢复上线前 `data/ccp.db` 备份；memory-eternal 独立库可整库备份/回滚，不影响 chatbot。
- 生产：本次 R1 不改 `D:\Chatbot\app`、不重启 8787、不动生产库。
