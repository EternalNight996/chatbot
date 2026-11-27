# AC-01 冻结字节复跑 — `bb269ba`

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 04:59（中国时间 UTC+8） |
| 结果 | **PASS** |
| 冻结提交 | `bb269baef390a04bb6d364490dbc7c497e940bef` |
| 脚本字节 | `git show bb269ba:scripts/...`；SHA256 见 `script-sha256.txt` |
| 环境 | 迁移实验室 `D:\Chatbot\staging\data\migration-lab-qa2\ccp.db`（生产库只读副本，1 bot） |
| 驱动 | `scripts\qa_rerun_ac010.py run --commit bb269ba --label bb269ba`；36 checks / 0 failed |
| 结论 | AC-01 PASS；AC-02 PASS；AC-10 DB 级 PASS / 服务级 UNVERIFIED；生产库计数未变 |

## 关键读回

| 步骤 | 退出码 | 读回 |
|---|---|---|
| dry-run | 0 | `ok=true`、`changed=0`、`message=dry_run: no writes` |
| apply 1 | 0 | `ok=true`、`changed=9`、`backup_integrity=ok` |
| apply 2 | 0 | `ok=true`、`changed=0`、`message=already_migrated` |
| schema | 0 | `schema_ok=true`、`orphans=0`、37 项 checks 全 ok、`integrity_check=ok`、`foreign_key_check=[]`、`duplicate_self_id=[]` |

## 脚本 SHA256

```
455908952B410F141AC30B484F48A41BB087708433C0A8B36EFA6366D6991EE7  migrate_v130_multibot.py
17706E2D0076D357F3AED56EC3B72CCFE6B4DA80F981B2220B70F47EED9855A9  rollback_v130_multibot.py
8CEE0782FA5052BBA544EE7FC7BAE2DEC6D1B48051BF3587BA413A3BB8F70D35  verify_v130.py
D8C0352A8FF61D4C28925B81D31C8A5AA3A2C4896F41C926C53EDC900D062651  v130_migration_lib.py
```

## 文件

- `dryrun-report.json`、`migrate-report-1.json`、`migrate-report-2.json`
- `schema-verify.json` / `schema-verify.txt`
- `script-sha256.txt`、`summary.json`、`SUMMARY.md`
- 迁移前采样：`..\AC-02\rc-bb269ba\migrate-start-sample.json`

## 备注

- `bb269ba` 已含 7 个 verify 子命令；本 AC 只用 `schema`。
- 本 PASS 只对 `script-sha256.txt` 记录的字节有效；RC tag 后必须重跑。
