# AC-01 冻结字节复跑 — `dcbf4af8`

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 04:49（中国时间 UTC+8） |
| 结果 | **PASS** |
| 冻结提交 | `dcbf4af89a39cd7a438a6976a0b083339f757ac7` |
| 脚本字节 | 由 `git show <commit>:scripts/...` 导出；SHA256 见 `script-sha256.txt` |
| 环境 | 迁移实验室 `D:\Chatbot\staging\data\migration-lab-qa2\ccp.db`（生产库只读副本，1 bot） |
| 驱动 | `scripts\qa_rerun_ac010.py run --commit dcbf4af...`；36 checks / 0 failed |
| 结论 | AC-01 PASS；AC-02 PASS；AC-10 DB 级 PASS / 服务级 UNVERIFIED；生产库计数未变 |

## 关键读回

| 步骤 | 退出码 | 读回 |
|---|---|---|
| dry-run | 0 | `ok=true`、`changed=0`、`message=dry_run: no writes` |
| apply 1 | 0 | `ok=true`、`changed=9`、`backup_integrity=ok` |
| apply 2 | 0 | `ok=true`、`changed=0`、`message=already_migrated` |
| schema | 0 | `schema_ok=true`、`orphans=0`、37 项 checks 全 ok、`integrity_check=ok`、`foreign_key_check=[]`、`duplicate_self_id=[]` |

## 文件

- `dryrun-report.json`、`migrate-report-1.json`、`migrate-report-2.json`
- `schema-verify.json` / `schema-verify.txt`
- `script-sha256.txt`、`summary.json`、`SUMMARY.md`
- 迁移前采样：`..\AC-02\rc-dcbf4af8\migrate-start-sample.json`

## 注意

- 4 个 `isolation/fleet/binding/bulk` 子命令在本提交**不存在**（缺陷 D01）；本 AC 只用 `schema`，不受影响。
- 本 PASS 只对 `script-sha256.txt` 记录的字节有效；RC tag 后必须重跑。
