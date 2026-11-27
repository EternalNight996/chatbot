# 班次模型 v2 · 后端验收证据（v1.5.1）

- 日期：2026-11-25（UTC+8）
- 分支 / worktree：`feat/v151-shift-v2` / `D:\Chatbot\worktrees\shift-v2`
- 基线：`d543f6f`（rc.2）
- 生产：`D:\Chatbot\app`、8787（PID 22776）未改动；`index.html` 未改动
- 需求：`docs/ops/REQUIREMENTS-MASTER-20261125.md` §2

## 结论

AC-S1~S10 与 AC-S7 迁移全部通过；全量 `pytest -q` 为 **343 passed / 25 skipped / 0 failed**。同账号两班已按固定时钟路由到当班 bot，官方同 AppID 共用一个 adapter、一个回复者；旧 role 记忆复制到 `bot:<id>` 且重复迁移不膨胀。生产库与 8787 未触碰。

## 实现

| 层 | 文件 | 内容 |
|---|---|---|
| schema | `schema/roles_v112.sql` | `role_switch_state` 改为按 `bot_id` 一行（保留 `id` 兼容 v1.3.0 迁移脚本） |
| schema | `schema/shift_v2.sql` | `bots` 班次索引；`personas(bot_id)` 唯一索引（一个 bot 只允许一条 active persona） |
| 迁移 | `src/ccp/db.py` | 回填 `bots.shift_*`；旧全局状态迁到 per-bot；每个 bot 建一条 persona；幂等 |
| 领域 | `src/ccp/services/shift_v2.py` | 窗口解析（支持 24:00/跨午夜）、重叠判断、账号覆盖/空档、per-bot 启停调度器、审计 |
| API | `src/ccp/api/routes.py` | POST/PUT `/api/bots` 接收 shift；409 `account_shift_conflict` / `shift_overlap`；`GET /api/bots/{id}/shift`；`GET /api/shifts/coverage?account=`；`bot.shift.reject` 审计 |
| 服务 | `src/ccp/services/bots.py` | 创建/更新写 shift 字段；每个 bot 生成 synthetic `bot:<id>` persona；状态按 bot 一行 |
| 记忆/人设 | `src/ccp/services/autoreply.py` | 回复按 bot 的 `persona_role_id` 取人设与记忆；`skipped=off_shift` 直接返回，不调 LLM |
| 调度 | `src/ccp/api/app.py` | 实际运行 `BotShiftScheduler`；只改 `shift_active` + 写审计，不写 persona |
| 入站路由 | `src/ccp/adapters/onebot.py` | 同 `self_id` 多行按当前时间选当班；非当班仍落库并标 `skipped=off_shift` |
| 官方连接 | `src/ccp/adapters/official.py`、`official_registry.py` | 同 AppID 共用一个 adapter/WS；入站按当班路由；非当班发送拒绝 `official_off_shift` |
| 官方配置 | `official_registry.py::configure`、`routes.py` | 指定 bot_id 时按班次判同班/重叠；错误体与 `POST /api/bots` 一致；非重叠允许同 AppID 绑定 |
| 记忆迁移 | `src/ccp/db.py` | `_copy_role_memory` 把旧 role 四类记忆复制到 `bot:<id>`，幂等 |
| 测试 | `tests/test_shift_v2.py`、`test_shift_v2_runtime.py`、`test_shift_v2_memory_copy.py` | AC-S1~S9、运行态路由、官方单连接、记忆幂等 |
| 工具 | `scripts/shift_v2_accept.py` | 隔离库上打印冲突矩阵 |
| 工具 | `scripts/shift_v2_migrate.py` | 备份 + 迁移 + 可选测试 bot |

### 数据模型

- `bots`：`shift_id`、`shift_start`、`shift_end`、`shift_label`，另有运行态 `shift_active`（不动人工 `work_state`）。
- `personas`：新增 `bot_id`；每个 bot 一条 synthetic `role_id=bot:<id>`，正文从 bot 原有 persona / 班次模板复制；唯一索引保证一个 bot 一条 active persona。
- `role_switch_state`：`bot_id` 唯一，一行一个 bot；旧 `id=1` 行只做兼容读取。

### 冲突矩阵

| 账号 | 班次 | 结果 |
|---|---|---|
| 同账号 | 不同班次且不重叠 | 201 允许 |
| 同账号 | 同一 `shift_id` | 409 `account_shift_conflict` |
| 同账号 | 不同班次但时间重叠 | 409 `shift_overlap` |
| 不同账号 | 同班 | 201 允许 |

## AC-S8 运行态：同账号两班只由当班 bot 回复

命令：

```powershell
cd D:\Chatbot\worktrees\shift-v2
$env:PYTHONPATH="D:\Chatbot\worktrees\shift-v2\src;D:\Chatbot\staging\scripts"
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest tests\test_shift_v2_runtime.py -q -k "s8 or off_shift_payload"
```

输出（`ac-s8.txt`）：

```text
.... [100%]
4 passed, 1 deselected
```

覆盖：

- 固定时钟 `11:59` → 日班 bot；`12:00` → 夜班 bot；
- 真实 `/api/onebot/event` + SQLite `messages`：11:59 只写日班 bot，12:00 只写夜班 bot；
- `23:59` → 夜班 bot；`00:00` → 日班 bot；
- 非当班仍有 `message.received` 落库，payload `skipped=off_shift`；
- `AutoReply.handle` 收到 `skipped=off_shift` 直接返回，`_chat` 调用 0 次。

## AC-S9 官方同 AppID：单连接、单回复者

命令：

```powershell
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest tests\test_shift_v2_runtime.py -q -k "s9"
```

输出（`ac-s9.txt`）：

```text
. [100%]
1 passed, 3 deselected
```

断言：

- 同 AppID 两个 bot 的 `registry._adapters` 指向同一个 adapter 实例，`adapter.bot_id is None`；
- 入站按固定时钟只落当班 bot；
- 非当班 bot 发送抛 `RuntimeError("official_off_shift")`，当班 bot 发送只调用一次。

## AC-S10 官方同 AppID 两班均可 configure

命令：

```powershell
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest tests\test_shift_v2.py -q -k "official_same_app_id_configure or official_configure_same_shift"
```

输出（`ac-s10.txt`）：

```text
.. [100%]
2 passed, 11 deselected
```

断言：

- 同 AppID 日班+夜班两个官方 bot 分别 `PUT /api/official/config` 均 200；
- 两个 bot 的 `_adapters` 指向同一 adapter；
- 11:59 只日班可发、12:00 只夜班可发，非当班 `official_off_shift`；
- 第三个 bot 配到同一 AppID 的日班 → 409 `account_shift_conflict`（含 account/shift_id/existing_bot）；
- 06:00–18:00 重叠班配到同一 AppID → 409 `shift_overlap`（含 account/shift_id/existing_bot）。

## 旧 role 记忆复制

命令：

```powershell
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest tests\test_shift_v2_memory_copy.py -q
```

输出（`memory-copy.txt`）：`1 passed`。覆盖 `person_profiles`、`person_facts`、`deleted_facts`、`interaction_summaries` 四表复制到 `bot:<id>`、内容可读、连续 migrate 两次计数不膨胀。

## 验收命令与证据

所有命令在 `D:\Chatbot\worktrees\shift-v2` 执行，Python 使用
`D:\Chatbot\staging\.venv\Scripts\python.exe`，`PYTHONPATH=src`。

| 证据 | 文件 |
|---|---|
| 迁移前 staging 查询 | `migration-before.txt` |
| 首次迁移 + 建测试 bot | `migration-apply.txt`、`migration-report.json` |
| 幂等重跑 + 补状态行 | `migration-reapply.txt`、`migration-reapply-report.json` |
| 最终迁移（`bot_id` 主键） | `migration-final.txt`、`migration-final-report.json` |
| 迁移后 staging 查询 | `migration-after.txt` |
| 冲突矩阵 | `conflict-matrix.txt` |
| AC-S8 运行态路由 | `ac-s8.txt` |
| AC-S9 官方单连接 | `ac-s9.txt` |
| AC-S10 官方两班 configure | `ac-s10.txt` |
| 旧记忆复制 | `memory-copy.txt` |
| 健康检查 | `smoke-health.txt`（`/api/system/info` 200，mcp_endpoint=/mcp） |
| 全量 pytest | `pytest.txt`（343 passed / 25 skipped） |

### 冲突矩阵输出

```text
AC-S1 day=201 night=201
  same_account=2 shifts=['day', 'night']
AC-S2 duplicate=409 {"code":"account_shift_conflict","account":"10001","shift_id":"day","existing_bot":"bot_..."}
AC-S3 other_account_same_shift=201
AC-S4 overlap=409 {"code":"shift_overlap","account":"10001","shift_id":"custom","existing_bot":"bot_..."}
AC-S5 coverage=200 ... "coverage":[[0,1440]],"gaps":[],"overlaps":[]
RESULT: PASS
```

### pytest

```text
343 passed, 25 skipped in 93.02s
```

### staging 迁移结果

- 迁移对象：`D:\Chatbot\staging\data\ccp.db`
- 最终备份：`D:\Chatbot\staging\data\backup\shift-v2-pre-20261125-210658\ccp.db`
- 备份 SHA256：`8addebc7bbd0738421e9719742927e7522c80f7c254ca580d3c69346c7568072`
- 现有 3 个 bot：`bot_d8ce186e4af7` / `bot_b79b5fc677d7` / `bot_8cf490aa131b` 均回填日班 12:00–24:00。
- 新增测试 bot：`bot_0d64b7718367`，账号 `10001`，夜班 00:00–12:00（与同账号日班不重叠）。
- `role_switch_state`：4 条 per-bot 行（每个 bot 一条），另有 1 条 `bot_id=NULL` 的旧全局兼容行。
- `personas`：4 条 per-bot 人设。
- 8789 预览实例使用 `.preview-data-8789/live/ccp.db`，未使用本库，因此未重启、未干扰。

## 回滚

1. 停掉使用该库的实例（如需）。
2. 用备份覆盖：
   `copy /Y "D:\Chatbot\staging\data\backup\shift-v2-pre-20261125-210658\ccp.db" "D:\Chatbot\staging\data\ccp.db"`
3. 删除 WAL/SHM（若存在）：`ccp.db-wal`、`ccp.db-shm`。
4. 代码回滚：`git revert <commit>` 或切回 `d543f6f`；不要 push main、不要发版。

迁移只新增列/索引/行，不删除业务数据；旧全局状态保留在 `role_switch_state_v1_legacy`（若发生重建）。

## 未验证 / 风险

- **UI 未做**：新建向导班次步、班次页、账号覆盖时间线由阿构另开；本轮只交付后端契约与数据。
- **真实 QQ 未验**：AC-S5 用固定时钟 + 隔离库验证调度器和审计；未在真实 SnowLuma 上等到 12:00 做线上切换。
- **旧 `/api/roles/switch` 保留**：为兼容 v1.4.0 手动入口与现有测试，仍可在 bot 内改昵称/名片；新调度器不再调用它，也不再按时间换人格。是否在 v1.5.1 UI 下线该入口，需产品确认。
- **`/api/official/config` 已允许同 AppID 非重叠两班，但必须传 `bot_id`**：多个 official bot 时不传仍返回 `bot_id_required`；UI 需要按当前 bot 传。真实 QQ 两班 WS 切换未在线上验证。
- **201 契约**：`POST /api/bots` 从 200 改为 201（AC-S1 要求）；现有页面用 `response.ok`，已同步更新测试。
- **全量测试中的发版用例偶发超时**：`test_child_survives_parent_exit_and_keeps_writing` 在并发跑全量时曾超时一次，单跑 5.96s 通过；最终全量 0 failed。与本改动无调用关系。
