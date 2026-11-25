# AC-09 多 bot smoke 与 pytest（W3-06 / 缺陷 D03）

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 04:58（中国时间 UTC+8） |
| 结果 | **smoke PASS 14/14；S10 已改 2 bot**；pytest 口径待 W2（D04） |
| 命令 | `.\.venv\Scripts\python.exe scripts\smoke_isolated.py --port 8793 --onebot-port 13007` |
| 退出码 | 0 |
| 端口 | 8793/13007（8791/13005 自 04:45 被阿拓 fixture 占用，故改用空闲隔离端口） |
| smoke SHA256 | `4E1F03F2703AC80C267D988C7FB1DC931AB70965B12B7F629ECEFEA8BC3E3646` |
| 真实群 | 984074316：`before=160 after=160 delta=0` |
| 证据 | `smoke-isolated-2bot.txt`（本次）；`smoke-isolated-2bot-8791-superseded.txt`（04:53 端口争用，作废） |

## S10 改造

- `smoke_isolated.py` 起服前检查端口占用（`refuse: port already in use`），起服后先跑 `seed_two_bots.py --base --a-self-id 20001 --b-self-id 20002`（决策 D13 隔离库口径），fake OneBot 用 `--self-id 20001`。
- S10 统计 `/api/fleet/bots`：`bots=len(items)`、`duty`=非空值班人数、`dup_account`=重复 `self_id` 条数；断言 `bots>=2 && duty>=1 && dup_account==0`，不再用 `1 if bot else 0`。
- 实测：`S10 PASS ... [bots=2 duty=1 dup_account=0 seed_exit=0]`；`SEED SUMMARY checks_passed=12 checks_failed=0`。

## pytest（未在本轮重跑）

- 04:29 工作树：`233 collected / 233 passed / 0 failed`（旧证据 `AC-01\pytest-current-worktree.txt`）。
- v1.3.0 RC 目标 `passed>=252`（D04）；阿拓 W2 新增用例后再跑，本轮不把 233 当达标。
- 本轮只跑 smoke；pytest 全量等阿拓提交 4 个子命令后统一跑，避免与进行中的 `src/ccp` 修改互相干扰。

## 结论

- **D03 已闭环**：smoke 不是空库假绿，S10 读到 2 bot、1 个值班人、0 重复账号；14/14。
- AC-09 整体仍 **PARTIAL**：pytest 未达 RC 目标。
