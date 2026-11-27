# AC-02 冻结字节复跑 — `dcbf4af8`

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 04:49（中国时间 UTC+8） |
| 结果 | **PASS（7 张不可变表）** |
| 冻结提交 | `dcbf4af89a39cd7a438a6976a0b083339f757ac7` |
| 环境 | 迁移实验室 `D:\Chatbot\staging\data\migration-lab-qa2\ccp.db` |
| 驱动 | `scripts\qa_rerun_ac010.py`；36 checks / 0 failed |

## 判据读回（决策 D12）

| 表 | 计数 | count_ok | hash_ok |
|---|---|---|---|
| personas | 4 | true | true |
| person_facts | 4 | true | true |
| person_profiles | 3 | true | true |
| group_facts | 1 | true | true |
| role_switch_state | 1 | true | true |
| chat_settings | 1 | true | true |
| memory_extract_runs | 15 | true | true |

- `interaction_summaries = 15`，与迁移开始采样一致（不再按 PRD 的 0）。
- `drift` 只有 `events 431 vs baseline 427`；迁移开始采样 `events=431`，**不丢行**；`messages` 173=173 无 drift。
- `failures=[]`、`foreign_bot_rows={}`、`bot_id` 无空值。
- 生产库计数前后一致（`PROD.counts_unchanged=PASS`）。

## 文件

- `migrate-start-sample.json`（迁移开始前采样，时间基准）
- `backfill.json` / `backfill.txt`
- `summary.json`

## 注意

- 脚本对 drift 仍返回 `ok=true`（缺陷 D17）；本 PASS 由执行卡显式断言 `drift` 集合与采样下限，不只看退出码。
- baseline 的 `events=427` 只作历史参考（决策 D12）。
