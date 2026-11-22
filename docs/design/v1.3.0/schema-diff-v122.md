# v1.3.0 W1-02 · schema 差异清单（v1.2.2 → 多 bot）

| 项 | 内容 |
|---|---|
| 日期 | 2026-11-23（中国时间 UTC+8） |
| 作者 | 阿拓（后端/控制面） |
| 依据 | `PRD-v1.3.0.md` §6.1/§6.3、`plan-4w.md` W1-02、`baseline-v122.json` |
| 基线库 | 生产 `D:\Chatbot\data\ccp.db` 的**只读副本** `.pytest_tmp\v130-prod-copy\ccp.db`（SQLite backup API，`mode=ro` 打开源库） |
| 读回 | `schema_version=2`（v1.2.2 运行期标记）；`PRAGMA integrity_check=ok`；bot 数 1 |
| 写入 | **无**。本文只读结构，不改生产库、不改 staging `data\ccp.db` |

> 口径：9 张**业务表** + `bots`。`messages`、`events`、`memories`、`announce_fires`、`bot_capabilities`、`health_checks`、`sessions` 已有 `bot_id`，本轮只校验、不回填、不改结构。

## 0. 结论先行

1. 9 张业务表全部要在同一个事务里重建：新增 `bot_id TEXT NOT NULL`，把单列/旧复合主键升级为带 `bot_id` 的复合键，回填值统一为 `bot_080846a0515c`。
2. `role_switch_state` 不是简单加列：`id INTEGER PRIMARY KEY CHECK(id=1)` 要改成 `bot_id TEXT PRIMARY KEY`，原单行数据搬到主 bot。
3. `chat_settings` 从 `session_id` 单主键改为 `(bot_id, session_id)`；对外 `session_id` 字符串不变（D1，不做字面前缀）。
4. `bots` 加 `self_id TEXT`，并建**部分唯一索引**（`self_id IS NOT NULL AND self_id <> ''`）；从 `config.self_id` / `config.uin` 回填，重复即中止。
5. `deleted_facts`（删除墓碑）与 `interaction_summaries`（会话摘要）**设计稿未列但必须纳入**；不隔离会让 A 的删除/摘要影响 B。
6. 旧库的 12 个索引（2 个唯一）全部按 `bot_id` 前缀重建；新增 `bots` 的 `uq_bots_self_id`。

## 1. 逐表差异

### 1.1 `personas`

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `role_id` | `(bot_id, role_id)` |
| 列 | `role_id, name, persona, updated_at, nickname, group_card, notify, shift_start, shift_end, shift_label` | 同左 + `bot_id TEXT NOT NULL`（列首） |
| 回填 | — | 全部 `bot_080846a0515c` |
| 索引 | 仅主键 | 主键 `(bot_id, role_id)`；无额外索引 |
| 数据 | 4 行 | 4 行，计数与 canonical hash 必须不变 |

### 1.2 `person_facts`

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `id INTEGER PRIMARY KEY AUTOINCREMENT` | 同左（保留 `id`，便于审计） |
| 唯一键 | `uq_person_facts_key (role_id, person_id, fact_key)` | `uq_person_facts_key (bot_id, role_id, person_id, fact_key)` |
| 索引 | `idx_person_facts_person (role_id, person_id, updated_at)`；`idx_person_facts_hit (role_id, person_id, last_hit_at)` | `(bot_id, role_id, person_id, updated_at)`；`(bot_id, role_id, person_id, last_hit_at)` |
| 回填 | — | 全部 `bot_080846a0515c` |
| 数据 | 4 行 | 4 行，计数与 canonical hash 必须不变 |

### 1.3 `person_profiles`

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `(role_id, person_id)` | `(bot_id, role_id, person_id)` |
| 索引 | `idx_person_profiles_seen (role_id, last_seen)` | `(bot_id, role_id, last_seen)` |
| 回填 | — | 全部 `bot_080846a0515c` |
| 数据 | 3 行 | 3 行，计数与 canonical hash 必须不变 |

### 1.4 `group_facts`

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `id INTEGER PRIMARY KEY AUTOINCREMENT` | 同左 |
| 唯一键 | `uq_group_facts_key (group_id, fact_key)` | `uq_group_facts_key (bot_id, group_id, fact_key)` |
| 索引 | `idx_group_facts_group (group_id, created_at)` | `(bot_id, group_id, created_at)` |
| 回填 | — | 全部 `bot_080846a0515c` |
| 数据 | 1 行 | 1 行，计数与 canonical hash 必须不变 |

### 1.5 `deleted_facts`（设计稿未列，必须纳入）

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `id INTEGER PRIMARY KEY AUTOINCREMENT` | 同左 |
| 索引 | `idx_deleted_facts_person (role_id, person_id, deleted_at)`；`idx_deleted_facts_group (group_id, deleted_at)` | `(bot_id, role_id, person_id, deleted_at)`；`(bot_id, group_id, deleted_at)` |
| 回填 | — | 全部 `bot_080846a0515c`；当前 0 行 |
| 必纳原因 | 删除墓碑是“已删事实”的负向记忆；不隔离会让 A 的删除把 B 的事实一起压掉 | 同左 |

### 1.6 `interaction_summaries`（设计稿未列，必须纳入）

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `id INTEGER PRIMARY KEY AUTOINCREMENT` | 同左 |
| 索引 | `idx_interaction_summaries_session (session_id, created_at)`；`idx_interaction_summaries_person (role_id, person_id, created_at)` | `(bot_id, session_id, created_at)`；`(bot_id, role_id, person_id, created_at)` |
| 回填 | — | 全部 `bot_080846a0515c`；**实际 15 行（见 §3）** |
| 必纳原因 | 会话摘要是记忆抽取的输入；不隔离会把 A 群/会话的摘要喂给 B | 同左 |

### 1.7 `role_switch_state`

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `id INTEGER PRIMARY KEY CHECK (id = 1)`，全库单例 | `bot_id TEXT PRIMARY KEY`，每 bot 一行 |
| 列 | `id, last_role_id, last_switch_ts` | `bot_id, last_role_id, last_switch_ts`（`id` 删除） |
| 回填 | — | 原单行复制到 `bot_080846a0515c`，保留 `last_role_id/last_switch_ts` |
| 索引 | 仅主键 | 仅主键 |
| 数据 | 1 行 | 1 行，canonical hash 按 `bot_id` 读回，值必须不变 |

### 1.8 `chat_settings`

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `session_id` | `(bot_id, session_id)` |
| 列 | `session_id, ai_enabled, prompt, updated_at` | 同左 + `bot_id TEXT NOT NULL` |
| 回填 | — | 原 `qq:group:984074316` 行回填 `bot_080846a0515c` |
| 索引 | 仅主键 | 主键 `(bot_id, session_id)` |
| 数据 | 1 行 | 1 行；`session_id` 字面不变（D1） |

### 1.9 `memory_extract_runs`

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `id INTEGER PRIMARY KEY AUTOINCREMENT` | 同左 |
| 索引 | `idx_memory_runs_time (created_at)`；`idx_memory_runs_group_time (group_id, created_at)` | `(bot_id, created_at)`；`(bot_id, group_id, created_at)` |
| 回填 | — | 全部 `bot_080846a0515c` |
| 数据 | 15 行 | 15 行，计数与 canonical hash 必须不变 |

### 1.10 `bots`（第 10 张表，只加列不重建）

| 项 | 现（v1.2.2） | 新（v1.3.0） |
|---|---|---|
| 主键 | `id` | 不变 |
| 列 | 无 `self_id` | 新增 `self_id TEXT`（可空） |
| 唯一性 | 无 | `CREATE UNIQUE INDEX uq_bots_self_id ON bots(self_id) WHERE self_id IS NOT NULL AND self_id <> ''` |
| 回填 | — | 逐 bot 读 `config.self_id`，为空再读 `config.uin`，`trim()` 后写入；`2147314156` 与 `"2147314156"` 归一 |
| 中止 | — | 两个 bot 的 `self_id` 相同（忽略空值）→ 迁移中止，不自动合并 |
| 现有索引 | `idx_bots_platform`、`idx_bots_status` | 保留 |

## 2. 回填与校验口径

- 回填值：`bot_080846a0515c`（生产当前唯一 bot，值班小舟，QQ 2147314156）。
- 事务：`PRAGMA foreign_keys=ON` → `BEGIN IMMEDIATE` → 建 `*_v130` → `INSERT ... SELECT` → 计数/哈希校验 → `DROP` 旧表 → `RENAME` → 重建索引 → `PRAGMA foreign_key_check` → `COMMIT`。
- canonical hash：`SELECT * FROM t ORDER BY <主键>` → `json.dumps(rows, ensure_ascii=False, sort_keys=True)` → SHA-256。迁移前后按**原列集合**（排除新增 `bot_id`）计算，必须逐表相等。
- 迁移后：9 表 `bot_id` 无 NULL/空串；`bots.self_id` 唯一索引存在；`integrity_check=ok`；`foreign_key_check=[]`；`orphans=0`。
- 幂等：第二次 `--apply` 必须 `changed=0`，不重建表、不再生成冷备。

## 3. 只读核对与基线偏差（必须让验收知道）

在只读副本上按上述 canonical 方法复算：

| 表 | 实际计数 | baseline-v122.json | canonical hash |
|---|---:|---:|---|
| `personas` | 4 | 4 | 一致（fead7967…） |
| `person_facts` | 4 | 4 | 一致（520d98a4…） |
| `person_profiles` | 3 | 3 | 一致（23616e5e…） |
| `group_facts` | 1 | 1 | 一致（2470854b…） |
| `role_switch_state` | 1 | 1 | 一致（73486ec2…） |
| `chat_settings` | 1 | 1 | 一致（8a9beb46…） |
| `memory_extract_runs` | 15 | 15 | 一致（752a18bd…） |
| `announce_fires` | 0 | 0 | 一致（4f53cda1…） |
| `deleted_facts` | 0 | 0 | 基线未给哈希，按 0 行处理 |
| `interaction_summaries` | **15** | **0** | 基线未给哈希 |
| `messages` | 173 | 173 | 基线未给哈希 |
| `events` | 427 | 427 | 基线未给哈希 |

**结论**：AC-02 要求的 7 张表计数与哈希**全部对得上**；`interaction_summaries`（15）与基线 JSON 的 0 不一致，是基线快照的采集偏差，不是迁移造成。证据：2026-11-23 03:00、03:52 的生产冷备同样是 15 条摘要。迁移脚本以**同库迁移前后**对比为准，`verify_v130.py backfill` 把这张表列为 drift 警告，不据此判 AC-02 失败；生产迁移前需阿策确认这一口径。

## 4. 与 PRD §6.1 的对应

| PRD 行 | 本文 | 状态 |
|---|---|---|
| `personas` 加 `bot_id`，PK `(bot_id, role_id)` | §1.1 | 对齐 |
| `person_facts` 唯一键 + `updated_at` 索引 | §1.2 | 对齐；额外保留 `last_hit_at` 索引并加 `bot_id` |
| `person_profiles` PK + `last_seen` 索引 | §1.3 | 对齐 |
| `group_facts` 唯一键 + `created_at` 索引 | §1.4 | 对齐 |
| `deleted_facts` 两个索引 | §1.5 | 对齐（明确纳入） |
| `interaction_summaries` 两个索引 | §1.6 | 对齐（明确纳入） |
| `role_switch_state` 每 bot 一行 | §1.7 | 对齐 |
| `chat_settings` PK `(bot_id, session_id)` | §1.8 | 对齐 |
| `memory_extract_runs` 两个索引 | §1.9 | 对齐 |
| `bots.self_id` 部分唯一索引 | §1.10 | 对齐 |
| `messages/events/memories/...` 只校验 | §2 | 对齐 |

## 5. 不在本轮

- 不改 `commands`、`tasks`（当前 0 行；v1.3.0 批量走 `audit_log`/`events`）。
- 不改代码查询（W2-02 才给数据访问层加 `bot_id`）；本轮迁移后旧代码不能直接读写新库，staging 8788 演练使用迁移前副本。
- 不动生产 `D:\Chatbot\data\ccp.db`、不重启 8787、不发群。
