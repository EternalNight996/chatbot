# AC-10 迁移 → 回滚 → 再迁移 — 实测证据

> **已被 `rc-dcbf4af8/INDEX.md` 取代（2026-11-23 04:49，冻结提交字节）**。本文件是 04:26 的旧跑，保留作历史；结论仍是 PARTIAL（服务级回滚 UNVERIFIED）。

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 04:26–04:27（中国时间 UTC+8） |
| 结果 | **PARTIAL PASS**：DB 回滚/列移除/校验/再迁移通过；缺 v1.2.2 在 8788 起服 → UNVERIFIED |
| 环境 | `D:\Chatbot\staging\.pytest_tmp\v130-rollback-check\ccp.db`（副本） |
| 备份 | `data\migration-lab-qa\backup\pre-v130-20261123-042612\ccp.db` |

## 已验证

```powershell
# 回滚
& $Py scripts\rollback_v130_multibot.py `
    --db "$Rb\ccp.db" --backup "$Rb\ccp-pre.db" --apply `
    --report "$Ev\AC-10\rollback-report-check.json"
# 回滚后、再迁移前查列
& $Py -c "import sqlite3,json; ... PRAGMA table_info ..."
# 校验
& $Py scripts\verify_v130.py rollback --db "$Rb\ccp.db" `
    --baseline docs\design\v1.3.0\baseline-v122.json `
    --json "$Ev\AC-10\verify-rollback-before-remigrate.json"
# 再迁移
& $Py scripts\migrate_v130_multibot.py --db "$Rb\ccp.db" --bot-id bot_080846a0515c `
    --apply --backup-dir "$Rb\backup" --report "$Ev\AC-10\remigrate-report.json"
```

| 步骤 | 退出码 | 关键读回 |
|---|---|---|
| rollback | 0 | `ok=true`、`message=restored`、`backup_sha256=ed4a4ac7...` |
| 查列 | 0 | 9 张表 `bot_id` 全部 `false`；`schema_meta.schema_version=2` |
| verify rollback | 0 | `ok=true`、`failures=[]`；drift 仍是 D16/D18 两条 |
| remigrate | 0 | `ok=true`、`changed=9`、`message=migrated`、`foreign_key_check=[]` |

- `rollback-columns-before-remigrate.txt` 是**回滚刚完成**的状态（全 false）。
- `rollback-columns-after-remigrate.txt` 是**再迁移后**的状态（全 true），只用于说明再迁移生效，不能当回滚证据。
- 计数：`4/4/3/1/1/1/15` 前后一致；`interaction_summaries=15` 未丢。
- 全程只操作 `.pytest_tmp` 副本，未写 `D:\Chatbot\data\ccp.db`。

## 未验证（UNVERIFIED）

- 停 8788/8791，用 v1.2.2 代码（`7880700`）对该副本起服；
- `/api/system/info.version == "1.2.2"`；
- `/api/fleet/bots` 返回 1 条 `bot_080846a0515c`；
- 群 `[984074316]`、当前班次与迁移前一致。

因此 AC-10 **不能判 PASS**，只能 PARTIAL（D10）。
