# v1.1.0 记忆持久化 + 多角色（MVP1）

日期：2026-11-22
范围：只动 `D:\Chatbot\staging`，分支 `feat/memory-roles`；不碰生产 `D:\Chatbot\app`、8787/3000。
MVP1 交付单角色「小梦」+ 记忆写读；三班角色切换留到下一阶段。

## 1. 开关与回滚

| 项 | 值 |
|---|---|
| 开关 | `CCP_MEMORY=1` 开启，缺省 `0` |
| 关闭行为 | 不读档案/事实/最近对话，不改人设，不异步抽取，不脱敏入站；与 v1.0.10 一致 |
| 一键回滚 | `CCP_MEMORY=0` 后重启 staging（config/ccp.env 或进程环境） |
| 代码回滚 | `git revert <commit>` 或回到 `39f188c`；记忆表只新增，旧代码可继续运行 |
| 数据回滚 | `data/backups/ccp.db.pre-memory-*`，停服后覆盖 `data/ccp.db` |

## 2. 数据库

迁移脚本：`schema/memory_v11.sql`，入口 `scripts/migrate_memory_v11.py`。
脚本先用 SQLite backup API 备份到 `data/backups/ccp.db.pre-memory-<timestamp>`，再执行迁移；
全部 `CREATE TABLE/INDEX IF NOT EXISTS` + `INSERT OR IGNORE`，可重复执行，不覆盖自定义人设。

新增表：

| 表 | 用途 |
|---|---|
| `personas` | role_id → 人设文本；默认 seed 小梦 |
| `person_profiles` | 每个 role+person 的昵称、别名、首末次、消息数、关系阶段、摘要 |
| `person_facts` | 个人事实；`(role_id, person_id, fact_key)` 唯一，含 tags/confidence/source_msg_id/hit 统计 |
| `group_facts` | 群级事实；`(group_id, fact_key)` 唯一 |
| `interaction_summaries` | 每轮交互摘要（只存脱敏后的用户侧文本） |
| `memory_extract_runs` | 抽取流水；用于每群 40/小时、300/天限流 |
| `deleted_facts` | 删除墓碑；只用于生成历史过滤关键词，不把原文注入 system |

旧表结构未改动。`schema_meta.memory_schema_version=1`。

## 3. 回复前读取

`src/ccp/services/persona_memory.py::prepare`

- 按 `role_id + person_id` 取档案；
- 取候选事实最多 40 条，按「标签/关键词命中 → 最近命中 → 置信度 → hit_count」排序取 top5；
- 取最近 8 条对话（排除当前消息）；只取当前 `person_id` 的消息，以及 meta 明确记录
  `person_id` 的 assistant 回复；旧消息没有归属信息的一律不参与，避免同名群友串记忆；
- 渲染成 `【小梦的记忆】` 块，硬上限 800 字符；事实不足时明确写「暂无可靠记录，不要编」；
- 关系阶段 0–3（陌生/眼熟/熟人/老熟人）映射不同语气提示；
- 命中事实异步更新 `last_hit_at/hit_count`（同步一次 UPDATE，实测 <2ms）；
- 删除墓碑命中的历史句子会被剔除，避免从最近对话复述已删除事实。

AutoReply 在 `decide` 命中后才读取记忆；开启时用 `personas` 的小梦人设覆盖 bot.persona，
记忆块追加到 system 的「会话专属要求」；关闭时这条路径完全跳过。

## 4. 回复后异步写入

`AutoReply.handle` 在回复发送、assistant 消息落库后 `asyncio.create_task` 触发抽取，
不 await，不阻塞回复。

- 只把**当前用户这条消息**交给抽取器；小梦的回复、历史消息、其他人的话都不是事实来源，
  避免自我强化与跨人污染；
- 严格 JSON：`{nickname, person_facts[], group_facts[], relationship_delta, todo[]}`；
  兼容字符串/对象、代码围栏、缺字段；
- 置信度收敛：明确陈述 0.9、推断 0.5；
- 同 role+person+fact_key 直接更新；不同 key 但字符重叠 >0.8 也合并；
- 限流：按 `memory_extract_runs.group_id` 统计 1 小时/24 小时，40/300 封顶；
- 失败只写日志 + 一条 `memory.extract.failed` 事件，不抛出、不影响已发出的回复；
- `interaction_summaries` 只记脱敏后的用户侧摘要。

## 5. 敏感信息

`_PHONE_RE / _ID_RE / _BANK_RE / _PASSWORD_RE / _ADDRESS_RE` 命中即丢弃整条事实；
抽取前先 `scrub_sensitive` 替换成 `[phone已过滤]` 等占位符。
开启 `CCP_MEMORY` 时 `Ingest.redactor=scrub_sensitive`，`messages.content` 与
`events.payload.text` 也在落库前脱敏；关闭时不注入，保持 v1.0.10 原样。

删除事实时写 `deleted_facts`，生成 2 字关键词过滤最近对话；用户重新陈述同一事实时清除墓碑。

## 6. 管理 API（仅 127.0.0.1）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/personas` | 列出人设，含 enabled |
| PUT | `/api/personas` | `{role_id,name,persona}` 或 `{items:[...]}` |
| GET | `/api/memory/persons?role_id=&limit=` | 档案 + fact_count |
| GET | `/api/memory/facts?role_id=&person_id=&group_id=&limit=` | 个人/群事实 |
| DELETE | `/api/memory/facts/{id}?kind=person\|group` | 删除并写墓碑 |

`request.client.host` 不在 `127.0.0.1 / ::1 / localhost` 时返回 403 `loopback_only`。
应用本身仍只 bind `127.0.0.1`。

## 7. 测试与验收

```powershell
# 专项
.\.venv\Scripts\python.exe -m pytest tests\test_persona_memory.py -q

# 全量（已知 5 条父提交既有失败）
.\.venv\Scripts\python.exe -m pytest -q

# 迁移（先备份，可重复执行）
.\.venv\Scripts\python.exe scripts\migrate_memory_v11.py

# staging 8788 + fake OneBot 13002
.\.venv\Scripts\python.exe scripts\e2e_memory.py full --user-id 31001 --group 111
.\.venv\Scripts\python.exe scripts\e2e_memory.py recall --user-id 31001 --group 111
.\.venv\Scripts\python.exe scripts\e2e_memory.py delete-cat --user-id 31003 --group 111
.\.venv\Scripts\python.exe scripts\e2e_memory.py sensitive --user-id 39998 --group 111
.\.venv\Scripts\python.exe scripts\e2e_memory.py latency --group 111
```

`memory_ms` 在 `llm.call.completed.payload` 中，和 `latency_ms` 同事件对比；MVP1 实测 8–26ms。

## 8. 已知边界

- 三班角色切换、跨角色隔离、群事实注入未在 MVP1 实现（表已建，写入已通）。
- 关系阶段只影响语气提示，不做复杂关系图谱。
- 抽取失败不重试；下一条用户消息会重新触发。
- 删除墓碑按 2 字关键词过滤历史，可能误伤极少数含相同字片段的消息；只在删除后生效。
