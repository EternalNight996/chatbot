# memory-eternal 0.55.5 差异核对与 A-05 迁移方案

- 日期：2026-11-26 00:20（UTC+8）
- 负责人：阿拓（后端与控制面）
- 口径确认（老板 2026-11-26 00:04）：**0.55.5 是最新版本**；A-04 表里的 0.54 是笔误，**不按 0.54 回退**。本文目标参数以 0.55.5 为准，0.54.1 仅作为 r1 现状与迁移来源。
- 结论先行：**0.55.5 真实可得，来源是本机 git 仓库 `F:\MyApp\eternal\memory-eternal` 的 tag `v0.55.5`（commit `a8bdd75`，package version `0.55.5`）；npm 尚未发布 0.55.5，registry latest 仍是 `0.49.11`（发布滞后，不代表版本不存在）。**
- **0.55.5 的 `cards` 表仍没有原生 `host_id / bot_id / scope / type` 列**；只新增了同步身份列 `uid / field_hlc / origin_device / vv` 和 `card_events / sync_devices / sync_tasks` 三张表。A-05 的 host/bot 拆分仍要在 chatbot 侧做。
- r1 的 `src/ccp/services/eternal_memory.py` **可以原样复用**：本次用真实 0.55.5 进程跑了写/审/检索，daily 按 bot 隔离、knowledge 跨 bot 共享、core 仅本 bot，全部符合预期。

## 1. 0.55.5 来源与可得性

### 1.1 本地仓库（真实来源）

```powershell
cd F:\MyApp\eternal\memory-eternal
git describe --tags --always
# v0.55.5
git log --oneline -1
# a8bdd75 feat(transfer): 跨库搬运同步兼容（全状态 + uid/事件）
git show -s --format='%H %ci %s' v0.55.5
# a8bdd75e9021e8ed80dc465c9c89960db5937472 2026-11-25 16:57:30 +0800 feat(transfer): ...
```

`package.json`：

```json
{
  "name": "memory-eternal",
  "version": "0.55.5",
  "license": "MIT",
  "repository": "git+https://github.com/EternalNight996/memory-eternal.git"
}
```

远端：

```text
origin  ssh://git@ssh.github.com:443/EternalNight996/memory-eternal.git
gitee   https://gitee.com/EternalNight996/memory-eternal.git
```

### 1.2 0.54.1 的对应点

```powershell
git -C F:\MyApp\eternal\memory-eternal rev-parse v0.54.1
# ed1e9672f8607736dfdb332153b9bc7263357585
git -C F:\MyApp\eternal\memory-eternal log --oneline -1 v0.54.1
# a663624 release: v0.54.1 —— 修复设置页保存报 has no volatile fields
```

r1 设计文档记录的是 `0.54.1`（`D:\Chatbot\worktrees\r1\docs\design\v1.6.0-r1\DESIGN.md` §C1）。当前 `8792` 实例已不在监听，`F:\MyApp\eternal\memory-eternal` 工作区已更新到 `v0.55.5`；以后若要从这个目录重启 0.54.1，必须先 `git checkout v0.54.1`，否则会静默升级到 0.55.5。

### 1.3 npm 发布状态（不可得）

```powershell
$env:npm_config_cache='D:\Chatbot\.v160-research\npm-cache'
npm view memory-eternal version dist-tags --json
```

输出：

```json
{
  "version": "0.49.11",
  "dist-tags": { "latest": "0.49.11" }
}
```

结论：**不能**用 `npm i memory-eternal@latest` 得到 0.55.5。部署必须使用本地仓库 tag（打包或 `npm i <本地路径>`），且要固定版本、禁止自动更新。

> 另有一个易混项：`F:\MengBotJob\memory-eternal-cloud` 的 `package.json` 是 `memory-eternal-cloud` version `0.5.55`，这是**云端多租户服务端**，不是插件 0.55.5。A1 中的 0.55.5 指插件；不要把 `0.5.55` 当成插件版本，也不要把两者混部。

### 1.4 默认运行参数与 A-04 独立部署

| 项 | 0.54.1 | 0.55.5 | 证据 |
|---|---|---|---|
| 默认 Web 端口 | 7999 | 7999 | `lib/web.js`: `DEFAULT_WEB_PORT = Number(process.env.MEMORY_WEB_PORT) || 7999`；两版 `web.js` SHA256 完全一致 |
| 端口覆盖 | `MEMORY_WEB_PORT` / `--port` | 同左 | 同上 |
| 默认库名 | `memory-eternal.db` | `memory-eternal.db` | `lib/db.js`: `DEFAULT_DB_FILE` |
| 库名覆盖 | `MEMORY_DB_FILE` | 同左 | 同上 |
| 健康检查 | `GET /api/health` | 同左 | `lib/api.js` `case '/health'` |
| API 前缀 | `/api`（兼容 `/memory-eternal/api`） | 同左 | `API_PREFIX='/api'`，`LEGACY_API_PREFIX='/memory-eternal/api'` |
| **A-04 独立端口** | — | **8540** | A-04/`R1-SCOPE-GAP-20261125.md` 指定；本次检查 8540 无监听（空闲） |
| **A-04 独立库名** | — | **`memory_eternal_0555.db`**（建议） | A-04 只写“独立库名”，未给字面值；按 0.55.5 版本固定，独立于 `ccp.db` 与 r1 的 `memory-eternal-r1.db` |

A-04 部署建议配置：

```text
MEMORY_WEB_PORT=8540
MEMORY_DB_FILE=memory_eternal_0555.db
CCP_MEMORY_ETERNAL_URL=http://127.0.0.1:8540
CCP_MEMORY_ETERNAL_DB=memory_eternal_0555.db
```

启动示例（chatbot 侧只连 loopback；不要暴露到非 loopback）：

```powershell
cd F:\MyApp\eternal\memory-eternal
$env:MEMORY_DB_FILE='memory_eternal_0555.db'
node lib/web.js --port 8540 --vault <独立 vault 目录>
```

**不要复用 r1 的 `memory-eternal-r1.db` 作为 0.55.5 的长期库名**：r1 是 0.54.1 的库；升级时先复制为 `memory_eternal_0555.db` 再让 0.55.5 打开，保留原库作回滚。

**库名回落坑**：`dbFileIn()` 在设置了自定义 `MEMORY_DB_FILE`、但该文件不存在且目录里已有默认 `memory-eternal.db` 时，会**回落到默认库**（`lib/db.js:34-57`）。启动后必须读 `/api/health.db` 确认实际打开的路径，不能只看环境变量。

### 1.5 0.54.1 库 → 0.55.5 升级验证（真实副本）

脚本：`D:\Chatbot\.v160-research\probe_upgrade_0555.py`。步骤：只读备份 r1 的 `memory-eternal-r1.db` → 存为 `memory_eternal_0555.db` → 用 0.55.5 打开（临时端口 8796+，`MEMORY_DB_FILE` 指定新库名）→ 读 health/cards → 停止。

```powershell
D:\Chatbot\staging\.venv\Scripts\python.exe D:\Chatbot\.v160-research\probe_upgrade_0555.py
```

结果：

```json
{
  "health": {
    "ok": true,
    "db": "...\\vault-upgrade-0555\\memory_eternal_0555.db",
    "version": "0.55.5",
    "cards": 8,
    "pending": 0,
    "quarantined": 9,
    "schema_version": 2
  },
  "cards_total": 8,
  "cards_returned": 8,
  "uid_column": true,
  "cards_count_sql": 8,
  "cards_with_uid": 8,
  "cards_with_host_tag": 8,
  "card_events_table": true
}
```

结论：

- 0.55.5 能直接打开 0.54.1 的库并自动补齐 `uid/field_hlc/origin_device/vv` 与 `card_events`；本次 8/8 张卡全部回填 uid。
- 旧 `host:` 标签 8/8 保留，旧 daily/knowledge/core 语义不被升级破坏。
- `quarantine` 9 条仍在；`cards` 8 条未丢。
- 升级是**一次性、向前兼容**的；但正式迁移前仍应再备份生产/预发库，并在副本上跑一遍完整 recall 抽样。

## 2. cards 表结构差异

### 2.1 真实 DB 对比

用只读方式查询两个真实库（脚本 `D:\Chatbot\.v160-research\schema_probe.py`）：

```text
=== 0.54.1 (r1 vault) ===
db: F:\MengBotJob\_handoff\CHATBOT-R1\memory-vault\memory-eternal-r1.db
cards columns: id,path,kind,title,tags,body,summary,status,source,submitted_by,
  severity,reason,created_at,updated_at,deleted_at,content_hash,recall_count,
  last_recalled_at,card_key,cloud_synced_at
has host_id: False / bot_id: False / scope: False / type: False / memory_type: False
cards count: 8

=== 0.55.5 (probe vault) ===
db: D:\Chatbot\.v160-research\vault-0555\memory-eternal.db
cards columns: id,path,kind,title,tags,body,summary,status,source,submitted_by,
  severity,reason,created_at,updated_at,deleted_at,content_hash,recall_count,
  last_recalled_at,card_key,cloud_synced_at,uid,field_hlc,origin_device,vv
has host_id: False / bot_id: False / scope: False / type: False / memory_type: False
cards count: 1
```

新增表：

```text
0.54.1: ... cards, card_revisions, card_updates, quarantine, audit_log ...
0.55.5: ... cards, card_events, sync_devices, sync_tasks, quarantine, audit_log ...
```

### 2.2 结论

- `cards.tags` 仍是承载 host/type 的唯一现成位置；r1 的 `host:<bot_id>` + `memtype:daily|knowledge` + `kind='core'` 在 0.55.5 上仍然成立。
- `uid / field_hlc / origin_device / vv` 是**多端同步身份/冲突合并**字段，不是权限或隔离字段。`origin_device` 不能当 `host_id` 用：它只表示“这张卡最初由哪台设备写入”，没有授权/检索过滤语义。
- 0.55.5 没有 `memory_type/scope` 列；A-05 的 `global_knowledge / bot_daily / bot_core` 需要 chatbot 自己落（标签或新增列，方案见 §6）。

## 3. API 与鉴权差异

### 3.1 路由清单

从 `lib/api.js` 提取 `case '...'`：

```text
0.54.1 routes=111  0.55.5 routes=121
added in 0.55.5:
/sync/digest /sync/gc /sync/hello /sync/pull /sync/push
/sync/reconcile /sync/snapshot /sync/status /sync/task/done /sync/tasks
removed: (none)
```

即：0.55.5 只新增 10 个 `/sync/*` 路由，没有删除任何旧路由。

### 3.2 r1 使用的端点逐个核对

r1 `eternal_memory.py` 调用：

| r1 调用 | 0.54.1 | 0.55.5 | 兼容性 |
|---|---|---|---|
| `GET /api/health` | 有 | 有，字段增加 `db_bytes/pending/quarantined/schema_version` | 兼容（r1 只读 ok/version/db/vault/cards） |
| `POST /api/write` | 有 | 有；返回 `path/kind/status/store/uid` | 兼容 |
| `POST /api/audit/approve` | 有，`kind=core` 同时设核心 | **逻辑逐行相同** | 兼容 |
| `GET /api/cards?status=&limit=` | 有 | 有；额外 `offset/total` | 兼容 |
| `GET /api/search?q=&limit=` | 有 | 有 | 兼容 |
| `POST /api/delete?path=&permanent=1` | 有 | 有 | 兼容 |

`git diff v0.54.1 v0.55.5 -- lib/api.js` 只有一处业务 hunk：`/vaults/transfer`（跨库搬运）。health/write/approve/cards/search/delete 的 handler 未变。

### 3.3 鉴权

- **本机 loopback 不需要 Bearer**：本次真实探针从 `127.0.0.1` 直接调用 `/api/write`、`/api/audit/approve`、`/api/cards`、`/api/search`，全部 200，未带任何 token。
- 0.55.5 的跨源保护仍在：非 GET/HEAD/OPTIONS 的写请求，若 `Origin` 不是 loopback 且与 `Host` 不同源，会 403（`lib/api.js:328-362`）。chatbot 走服务端 HTTP（无 Origin）不受影响。
- 云端模式的 `Authorization`/租户解析在私有云端模块（`private/` / cloud-server）里，开源 `lib/api.js` 不包含；本次只验证本地模式，**云端模式未验证**。
- 因此 A-04 的 chatbot 接入应固定 `127.0.0.1`，不要把 8792/8540 暴露到非 loopback。

## 4. 真实 0.55.5 探针（可复现）

脚本：`D:\Chatbot\.v160-research\probe_eternal_0555.py`（启动临时 0.55.5 → 用 r1 的 `EternalMemory` 读写 → 停止）。

```powershell
cd D:\Chatbot\.v160-research
D:\Chatbot\staging\.venv\Scripts\python.exe probe_eternal_0555.py
```

关键输出：

```json
{
  "health": {"ok": true, "version": "0.55.5", "db": "...\\memory-eternal.db", "vault": "...", "cards": 0},
  "writes": {
    "daily_botA":      {"ok": true, "path": "03-Knowledge/daily-like-tea.md", "memtype": "daily"},
    "daily_botB":      {"ok": true, "path": "03-Knowledge/daily-like-coffee.md", "memtype": "daily"},
    "knowledge_botB":  {"ok": true, "path": "03-Knowledge/how-to-configure-gateway.md", "memtype": "knowledge"},
    "core_botA":       {"ok": true, "path": "09-Core/core-rule-alpha.md", "core": true}
  },
  "recall_daily_botA":    [{"host":"botA","memtype":"daily","title":"daily like tea"}],
  "recall_knowledge_botA":[{"host":"botB","memtype":"knowledge","title":"how to configure gateway"}],
  "recall_core_botA":     [{"host":"botA","core":true,"title":"core rule alpha"}],
  "recall_core_botB":     []
}
```

再加一次直接 HTTP 探针（`vault-0555`）：

```text
GET /api/health
{"ok":true,"vault":"D:\\Chatbot\\.v160-research\\vault-0555",
 "db":"...\\memory-eternal.db","db_bytes":4096,"version":"0.55.5",
 "alive":true,"writable":true,"cards":0,"pending":0,"quarantined":0,"schema_version":2}

POST /api/write  {"kind":"knowledge","title":"R1 probe 0555",
 "tags":["host:botA","memtype:daily"],"body":"probe daily content 0555","source":"chatbot-r1"}
→ {"ok":true,"path":"03-Knowledge/r1-probe-0555.md","kind":"knowledge",
   "status":"pending","store":"quarantine","uid":"01a21377-..."}

POST /api/audit/approve {"path":"03-Knowledge/r1-probe-0555.md","kind":"core"}
→ {"ok":true,"path":"...","status":"approved","kind":"core","applied":false}

GET /api/cards?status=approved&limit=5
→ cards[0].kind="core", tags=["host:botA","memtype:daily"], status="approved"
```

结论：r1 的写→审→检索链路在 0.55.5 上**无需改代码**即可跑通。注意 0.55.5 的 `write` 先落到 `quarantine`（`store=quarantine`），`/api/audit/approve` 再搬进 `cards`；r1 现有实现正是这么做的。

## 5. 0.55.5 自身变化（与 A-04/A-05 相关的部分）

`git diff --stat v0.54.1 v0.55.5`：27 文件，+1790/−66。核心是“多端同步”：

- `lib/sync.js`（新增，463 行）：事件应用、outbox、pull/push、digest、快照、冲突。
- `lib/hlc.js`（新增）：UUIDv7 + 混合逻辑时钟。
- `cards/quarantine` 增 `uid/field_hlc/origin_device/vv`；新增 `card_events`、`sync_devices`、`sync_tasks`。
- `/vaults/transfer` 修复：搬全部状态、保留 uid/field_hlc/vv、按 content_hash+uid 双键判重、补事件。
- 10 个 `/sync/*` 路由。

这些变化**不提供**按 bot 的记忆隔离，也不改变 `tags` 的检索语义；对 r1 的接入是向后兼容的。

## 6. A-05 迁移方案（只出方案，不改代码）

### 6.1 目标模型

| 逻辑字段 | 含义 | 取值 |
|---|---|---|
| `host_id` | **部署实例 ID**：一个 Chatbot 部署一个稳定 UUID，同一部署内所有 bot 共用一个；不是机器 ID | 首次启动生成并持久化到该部署的 `data/host-id`，`CCP_HOST_ID` 可覆盖；同机 8787 与 8788 必须是不同 host_id；重启不变；`bot_id=bots.id` |
| `bot_id` | 机器人 ID，来自 `bots.id` | `bot_xxx` |
| `scope` | 记忆作用域 | `global_knowledge` / `bot_daily` / `bot_core` |
| `type` | 内容类型 | `daily` / `knowledge`（保留 `memtype:` 兼容） |
| `sensitivity` | 敏感级别（后续） | `normal` / `sensitive`（R1 已拒绝敏感写入） |
| `ttl` | 过期时间（后续） | 空=永久 |

`host_id` 不能再用 `bot_id` 代替：一个部署可以托管多个 bot，部署迁移时 `host_id` 变、`bot_id` 不变。**同一台机器上并行跑 8787 与 8788 时，各部署的 `data/host-id` 必须不同，不能共用同一个 host_id。**

可执行验收：

```text
1. 同机启动两个部署（如 8787 生产、8788 staging），各自 data 目录首次生成 data/host-id；
2. 读取两个文件：内容必须是不同 UUID；
3. 两个部署各重启一次，再读：两个值分别与首次一致；
4. 同一部署内所有 bot 共用该 host_id；bot_id 仍取 bots.id。
```

判定：第 2 步任一相等即失败；第 3 步任一变化即失败。

### 6.2 旧标签 → 新标签映射

0.54/0.55.5 现状：

```text
daily:      tags = ["host:<bot_id>", "memtype:daily"],      kind="knowledge"
knowledge:  tags = ["host:<bot_id>", "memtype:knowledge"],  kind="knowledge"
core:       tags = ["host:<bot_id>", "memtype:daily"],      kind="core"
```

目标（建议双写一个版本，保证旧读端不炸）：

```text
bot daily:        ["host:<bot_id>(legacy)", "host_id:<host_id>", "bot:<bot_id>",
                   "scope:bot_daily", "memtype:daily"]
bot core:         ["host:<bot_id>(legacy)", "host_id:<host_id>", "bot:<bot_id>",
                   "scope:bot_core", "memtype:daily"] + kind="core"
global knowledge: ["host_id:<host_id>", "scope:global_knowledge",
                   "memtype:knowledge"]   # 不再带 bot 标签；legacy host 可保留一版
```

读取优先级：新标签 > 旧标签。旧读端继续读 `host:<bot_id>`，新读端读 `bot:`/`scope:`；迁移期两者并存。

### 6.3 迁移步骤

1. **冻结写入 + 备份**：停 chatbot 的 memory 写入（或切只读），复制 `memory-eternal-r1.db`（含 `-wal`/`-shm`）到带日期的备份；记录 `/api/health` 的 `cards/pending/quarantined`。
2. **确定 host_id**：新增 `CCP_HOST_ID`；首次启动生成 UUID 并持久化到该部署的 `data/host-id`（不要每次重启变）。同一部署内所有 bot 共用；同机不同部署（8787/8788）必须不同。
3. **dry-run 扫描**：分页 `GET /api/cards?status=approved&limit=500&offset=N`，对每张卡解析 `tags`：
   - 有 `host:<bot_id>` + `kind != core` → `bot_daily`（若 `memtype:knowledge` 且来源是人工/导入，则 `global_knowledge`）。
   - 有 `host:<bot_id>` + `kind == core` → `bot_core`。
   - 只有 `memtype:knowledge`、没有 host → `global_knowledge`。
   - 输出待改数量、无法判定清单（不猜）。
4. **执行迁移**：优先走 `POST /api/card/update`（body 带 `path` + `tags`），保留 0.55.5 的 `uid/field_hlc/vv` 与事件；不要直接 `UPDATE cards SET tags=...`，否则 0.55.5 的同步事件不会产生。每 500 张一批，失败可重试；迁移前先跑 1 张验证。
5. **校验**：
   - `/api/health` 的 cards 数不变；
   - `EternalMemory.cards(host=botA)` / `recall(..., host=botA)` 只看到 botA daily/core；
   - botB 的 knowledge 对 botA 可见；
   - 任选 3 张卡对比备份中的 body/title 未变，仅 tags 变。
6. **回滚**：停服务，恢复备份 DB（含 wal/shm），回退 `CCP_HOST_ID` 配置；旧标签仍在，旧代码可继续读。

> 若 v1.6.0 不做 0.55.5 同步、只做本地单机，可先用**直接 SQLite 事务**迁移（更快、无 HTTP 开销），但必须一次性完成并保留备份；一旦启用多端同步，必须改用 `/api/card/update` 以生成事件。两条路线不要混用。

### 6.4 能否复用 r1 的 `eternal_memory.py`

**能，HTTP 层不用重写。** 本次真实探针已证明 health/write/approve/cards/search 全部兼容。需要改的是“语义参数”：

- 现在 `write(host=...)` / `recall(host=...)` / `cards(host=...)` 只有一个 `host`，实际传的是 `bot_id`；A-05 要拆成 `host_id` + `bot_id`。
- 最小改动：
  - `write(..., host_id, bot_id, scope=...)`：tags 同时写 `host_id:`、`bot:`、`scope:`，并保留 `host:<bot_id>` 一版。
  - `card_meta()`：先解析新标签，缺失时回退 `host:`/`memtype:`；`scope` 缺失时按 `kind=core` / `memtype` 推断。
  - `recall()`：`bot_daily`/`bot_core` 过滤 `bot:<bot_id>`；`global_knowledge` 不过滤 bot；core 仍只本 bot。
  - `core_prompt()`：只取 `scope=bot_core`（或显式 `global_core`）。
- `schema/memory_eternal_v054.sql` 的 `card_scope` 视图要同步解析新标签；它只是只读视图，不改 0.55.5 表结构。

### 6.5 不建议的做法

- **不要 fork/patch 0.55.5 加列**：会把 chatbot 绑死在私有分支，后续 0.55.x 升级要反复 rebase；本轮（v1.6.0 技术核对）不做。
- **不要把 `origin_device` 当 host_id**：它是同步来源设备，不是部署/授权边界。
- **不要只改 `host:` 标签的值**：旧读端会把 `host:<host_id>` 当 bot_id，导致 daily 串号；必须双写并让新读端优先新标签。

## 7. 风险与未验证

| 项 | 状态 |
|---|---|
| npm 0.55.5 | **未发布**（latest=0.49.11）；只能本地 tag 部署，需固定版本 |
| 0.55.5 云端模式鉴权 | 未验证（私有模块，不在开源 `lib/api.js`） |
| 0.55.5 多端同步 + chatbot 并发写 | 未验证；本轮只验证单机 loopback |
| `dbFileIn` 回落默认库 | 已验证代码逻辑；部署时必须读 `/api/health.db` 确认 |
| A-05 迁移脚本 | 仅方案，未实现、未跑真实迁移 |
| 0.54.1 → 0.55.5 升级 | **已在 0.54.1 库副本上演练**：cards 8/8、uid 8/8、host 标签 8/8、quarantine 9、`card_events` 建表；**未在生产/预发库上演练** |
| A-04 独立库名/端口 | 端口 8540 当前空闲；库名建议 `memory_eternal_0555.db`（A-04 未给字面值） |
| 当前 8792 | 未监听；本次临时探针均起停，无长期实例 |

## 8. 复现命令汇总

```powershell
# 来源
git -C F:\MyApp\eternal\memory-eternal describe --tags --always
git -C F:\MyApp\eternal\memory-eternal show -s --format='%H %ci %s' v0.55.5
git -C F:\MyApp\eternal\memory-eternal rev-parse v0.54.1

# npm 状态
$env:npm_config_cache='D:\Chatbot\.v160-research\npm-cache'
npm view memory-eternal version dist-tags --json

# schema 对比（只读）
python D:\Chatbot\.v160-research\schema_probe.py "0.54.1" "F:\MengBotJob\_handoff\CHATBOT-R1\memory-vault\memory-eternal-r1.db"
python D:\Chatbot\.v160-research\schema_probe.py "0.55.5" "D:\Chatbot\.v160-research\vault-0555\memory-eternal.db"

# 真实兼容探针（自动起停，使用空闲 8796+ 端口）
cd D:\Chatbot\.v160-research
D:\Chatbot\staging\.venv\Scripts\python.exe probe_eternal_0555.py

# 0.54.1 库副本 → 0.55.5 升级验证（自动起停，使用空闲 8796+ 端口）
D:\Chatbot\staging\.venv\Scripts\python.exe probe_upgrade_0555.py
```

> 本次所有临时实例均在探针结束即 `Stop-Process`；未启动 8790/8792 长期实例，也未在 8540 起长期服务。未触碰生产 `D:\Chatbot\app` 与 `D:\Chatbot\data\ccp.db`。
