# v1.3.0 基线证据索引（2026-11-23）

| 项 | 值 |
|---|---|
| 被测代码 | staging HEAD `8f72f8a532f168facfa9060ece487c6ca67f9172`，实例版本 `1.2.3` |
| 生产只读 | v1.2.2 / `7880700066257949bc46cb6ac83caf7afde61be3` / 8787 |
| 采集人 | 阿验（QA） |
| 机读汇总 | `summary.json` |

## 命令与结果

### B1 pytest 收集数

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe -m pytest --collect-only -q
```

- 退出码：0
- 末行：`227 tests collected in 0.79s`
- 证据：`pytest-collect.txt`
- 口径：这是**收集数**，不是通过数。

### B2 pytest 全量

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe -m pytest -q
```

- 退出码：0
- 末行：`227 passed in 56.54s`
- 失败：0；跳过：0（输出未出现 skipped）
- 证据：`pytest-full.txt`
- 口径：这是 v1.2.2 基线通过数；v1.3.0 新增 ≥25 条后，RC 目标为 `passed >= 252`。

### B3 隔离 smoke

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe scripts\smoke_isolated.py --port 8791 --onebot-port 13005
```

- 退出码：0
- 末行：`SMOKE 14/14 passed`
- S10：`bots=1 state=working`（这是 AC-09 的缺口：2-bot 未接线，见 `ac-defects-v130.md` D03）
- 真实群只读：`before=160 after=160 delta=0`
- 端口：8791 / 13005，均为 loopback；未占用 8787/3000/3001/5099
- 证据：`smoke-isolated.txt`

### B4 两 bot fixture

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe scripts\seed_two_bots.py --port 8791 --onebot-port 13005 `
    --json docs\design\v1.3.0\fixture-two-bots.json
```

- 退出码：0
- 末行：`SUMMARY checks_passed=12 checks_failed=0`
- `/api/fleet/bots`：2 条
- A：`bot_fb4c76c1c485`，self_id 2147314156，groups [984074316]，working
- B：`bot_3a2a693996e2`，self_id 10002，groups []，stopped，status offline（1.2.x shim）
- 真实群 984074316：160 → 160，delta=0；fake OneBot 向该群发送 0 条
- v1.3.0 pending：3 张表缺 `bot_id` 列；`/api/bots/{B}/gateway` 404
- 证据：`..\W1-07\seed-console.txt`、`..\W1-07\fixture-two-bots.readback.json`、`..\W1-07\ports-after.txt`

### B5 DB 状态

- 生产库：1 bot（`bot_080846a0515c`，self_id 2147314156），计数 `personas=4 / person_facts=4 / person_profiles=3 / group_facts=1 / role_switch_state=1 / chat_settings=1 / memory_extract_runs=15`。
- staging 库：3 个 `FakeOneBot`，无 `bot_080846a0515c`，计数 `6/46/23/0/1/1/49`，与生产基线不一致。
- 证据：`db-state.json`

### B6 AC-01/02/10 迁移副本预演（2026-11-23 04:26）

- 副本：`D:\Chatbot\staging\data\migration-lab-qa\ccp.db`（生产库只读 backup，未改生产）。
- AC-01 PASS：dry-run exit 0；apply1 `changed=9`、`backup_integrity=ok`；apply2 `changed=0`、`already_migrated`；schema exit 0、`schema_ok=true`、`orphans=0`。
- AC-02 PASS（7 张基线表）：backfill exit 0、`failures=[]`；7 表计数/8 表哈希全等；`drift` 有 `interaction_summaries 15 vs 0`、`events 431 vs 427`。
- AC-10 PARTIAL：rollback exit 0、9 表 `bot_id` 全部消失、verify exit 0、再迁移 `changed=9`；缺 v1.2.2 起服。
- 证据：`..\AC-01\INDEX.md`、`..\AC-02\INDEX.md`、`..\AC-10\INDEX.md`；机读汇总 `summary.json.migration_preview`。

### B7 当前工作树 pytest（非 v1.2.2 基线）

- 2026-11-23 04:29，阿拓新增 `tests/test_migrate_v130.py` 与 releases 测试后：
  - `--collect-only`：`233 tests collected in 0.98s`；
  - 全量：`233 passed in 57.83s`，0 failed；
  - 迁移脚本单文件：`4 passed in 1.27s`。
- 这不是 v1.2.2 基线 227，而是当前工作树快照；距离 v1.3.0 RC 的 `passed ≥252` 还差 19 条。
- 证据：`..\AC-01\pytest-current-worktree.txt`、`..\AC-01\pytest-migrate-v130.txt`、`summary.json.current_worktree_pytest`。

## 编码说明

`pytest-full.txt`、`smoke-isolated.txt`、`W1-07\seed-console.txt` 最初由 PowerShell `Tee-Object` 写成 UTF-16LE；2026-11-23 已统一转为 UTF-8（内容不变），`summary.json` 由转换后的文本解析生成。后续 AC 证据建议直接用 `Out-File -Encoding utf8` 或转换后再入库。

## 不能从本目录得出的结论

- 不能得出“v1.3.0 已通过 10 条 AC”：本目录只是 v1.2.3 基线，AC-01~08/10 未执行。
- 不能得出“smoke 已支持 2 bot”：S10 明确是 `bots=1`。
- 不能把 `227 tests collected` 当作 `227 passed`：两者今天相等，但口径不同。
