# AC-01 迁移幂等与结构完整 — 实测证据

> **已被 `rc-dcbf4af8/INDEX.md` 取代（2026-11-23 04:49，冻结提交字节）**。本文件是 04:26 的未提交工作树旧跑，保留作历史。

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 04:26（中国时间 UTC+8） |
| 结果 | **PASS** |
| 环境 | 生产库只读副本 `D:\Chatbot\staging\data\migration-lab-qa\ccp.db` |
| 源库 | `D:\Chatbot\data\ccp.db`（只读 backup，未改） |
| 脚本 | `migrate_v130_multibot.py` / `verify_v130.py` / `v130_migration_lib.py`（04:19–04:20 未提交工作树版本） |
| 脚本 SHA256 | 见 `script-sha256.txt` |

## 命令

```powershell
cd D:\Chatbot\staging
$Py='.\.venv\Scripts\python.exe'
$Lab='D:\Chatbot\staging\data\migration-lab-qa'
$Ev='D:\Chatbot\staging\docs\evidence\v1.3.0'

& $Py scripts\migrate_v130_multibot.py --db "$Lab\ccp.db" --bot-id bot_080846a0515c `
    --dry-run --report "$Ev\AC-01\dryrun-report.json"
& $Py scripts\migrate_v130_multibot.py --db "$Lab\ccp.db" --bot-id bot_080846a0515c `
    --apply --backup-dir "$Lab\backup" --report "$Ev\AC-01\migrate-report-1.json"
& $Py scripts\migrate_v130_multibot.py --db "$Lab\ccp.db" --bot-id bot_080846a0515c `
    --apply --backup-dir "$Lab\backup" --report "$Ev\AC-01\migrate-report-2.json"
& $Py scripts\verify_v130.py schema --db "$Lab\ccp.db" `
    --baseline docs\design\v1.3.0\baseline-v122.json `
    --json "$Ev\AC-01\schema-verify.json"
```

## 结果

| 步骤 | 退出码 | 关键读回 |
|---|---|---|
| dry-run | 0 | `ok=true`、`changed=0`、`message=dry_run: no writes`、`planned_changes=9` |
| apply 1 | 0 | `ok=true`、`changed=9`、`message=migrated`、`backup_integrity=ok` |
| apply 2 | 0 | `ok=true`、`changed=0`、`message=already_migrated` |
| schema | 0 | `schema_ok=true`、`orphans=0`、`bot_id_all_nonempty: null_or_empty=0` |

- 迁移前 7 表计数：`4/4/3/1/1/1/15`，与 `baseline-v122.json` 一致。
- `counts_before == counts_after`（含 `interaction_summaries=15`）。
- `duplicate_self_id=[]`、`foreign_key_check=[]`、`integrity_check=ok`。
- 复合唯一键与 `bots.self_id` 唯一索引由 `verify_v130.py schema` 检查通过。
- 冷备：`$Lab\backup\pre-v130-20261123-042612\ccp.db`，`backup_integrity=ok`。

## 注意

- 脚本未提交；本 PASS 只对 `script-sha256.txt` 记录的字节有效。发版前必须用 RC tag 的字节复跑。
- `interaction_summaries=15` 与 PRD 的 0 不符（D16）；`backfill` 的 `drift` 非空（D17/D18），AC-02 只按 7 张基线表判 PASS。
- 全程未写 `D:\Chatbot\data\ccp.db`，未启动 8787/8788/8791。
