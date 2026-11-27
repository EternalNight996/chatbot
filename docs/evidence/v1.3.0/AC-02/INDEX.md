# AC-02 主 bot 数据逐项一致 — 实测证据

> **已被 `rc-dcbf4af8/INDEX.md` 取代（2026-11-23 04:49，冻结提交字节）**。本文件是 04:26 的旧跑；新跑按决策 D12 只保留 `events` 一条 drift，`interaction_summaries` 不再漂移。

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 04:26（中国时间 UTC+8） |
| 结果 | **PASS（仅限 7 张基线表）** |
| 环境 | `data\migration-lab-qa\ccp.db`（AC-01 迁移后） |
| bot | `bot_080846a0515c`，self_id `2147314156` |
| 证据 | `backfill.json`、`backfill.txt` |

## 命令

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe scripts\verify_v130.py backfill `
    --db data\migration-lab-qa\ccp.db --bot-id bot_080846a0515c `
    --baseline docs\design\v1.3.0\baseline-v122.json `
    --json docs\evidence\v1.3.0\AC-02\backfill.json
```

## 结果

- 退出码 0；`ok=true`；`failures=[]`。
- 7 张表计数逐项相等：`personas=4`、`person_facts=4`、`person_profiles=3`、`group_facts=1`、`role_switch_state=1`、`chat_settings=1`、`memory_extract_runs=15`。
- 8 张有哈希的表（7 张业务表 + `announce_fires`）SHA-256 与 `baseline-v122.json` 逐字相等。
- `bots_self_id[bot_080846a0515c]=2147314156`；`self_id_ok=true`；`foreign_bot_rows={}`。
- `integrity_check=ok`；`foreign_key_check=[]`。

## drift（未纳入 PASS）

| 表 | 实测 | baseline | 说明 |
|---|---|---|---|
| `interaction_summaries` | 15 | 0 | PRD §6.1 写 0，实际 15；baseline 没有这张表的计数/哈希（D16） |
| `events` | 431 | 427 | baseline 04:08 采集后生产有新事件；生产 04:16 外部重启（D18） |

`verify_v130.py` 在 `drift` 非空时仍返回 `ok=true`、`failures=[]`（D17）。因此本报告只按 AC-02 的 7 张基线表判 PASS，不能写成“全库与基线完全一致”。

## 注意

- 该 PASS 依赖 AC-01 的迁移脚本版本；脚本未提交，发版前需用 RC tag 字节复跑。
- 若出现第三条 drift，按 D17 判 FAIL。
