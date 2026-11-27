# AC-10 冻结字节复跑 — `bb269ba`

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 04:59（中国时间 UTC+8） |
| 结果 | **PARTIAL**（DB 级 PASS；服务级回滚 UNVERIFIED） |
| 冻结提交 | `bb269baef390a04bb6d364490dbc7c497e940bef` |
| 环境 | 迁移实验室 `migration-lab-qa2` → 回滚副本 `.pytest_tmp\v130-rollback-check` |
| 驱动 | `scripts\qa_rerun_ac010.py`；36 checks / 0 failed |

## 关键读回

| 步骤 | 退出码 | 读回 |
|---|---|---|
| rollback --apply | 0 | `message=restored`、`counts_match=true`、`hashes_match=true` |
| 列检查（再迁移前） | — | 9 张表 `bot_id` 全为 false |
| verify rollback | 0 | `ok=true`、`failures=[]`；drift 只有 events（>= 采样） |
| remigrate --apply | 0 | `ok=true`、`changed=9` |
| 计数保持 | — | 7 表 + `interaction_summaries` 与迁移前逐项相等（15 行摘要未丢） |
| 生产库 | — | 计数未变 |

## 未验证（不得写成 PASS）

- 用 v1.2.2 代码对该回滚库起服，读 `/api/system/info.version=1.2.2`、`/api/fleet/bots` 1 条、群 `[984074316]`、班次一致 —— **未执行**（缺陷 D10，留 W2-05）。因此 AC-10 只能 PARTIAL。

## 文件

- `rollback-report.json`、`rollback-console.txt`
- `rollback-columns-before-remigrate.json`
- `verify-rollback-before-remigrate.json` / `verify-rollback.txt`
- `remigrate-report.json`、`remigrate-console.txt`
- `summary.json`
