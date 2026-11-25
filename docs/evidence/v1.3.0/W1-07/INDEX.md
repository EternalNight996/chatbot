# W1-07 两 bot fixture 证据

| 项 | 值 |
|---|---|
| 任务 | W1-07（owner 由阿构改为阿验） |
| 日期 | 2026-11-23 04:21（中国时间 UTC+8） |
| 脚本 | `D:\Chatbot\staging\scripts\seed_two_bots.py` |
| 实例 | `http://127.0.0.1:8791`，独立 DB `.pytest_tmp\seed-two-bots-20261123-042103\ccp.db` |
| fake OneBot | `http://127.0.0.1:13005`，self_id 2147314156 |
| fixture JSON | `D:\Chatbot\staging\docs\design\v1.3.0\fixture-two-bots.json` |
| 读回快照 | `fixture-two-bots.readback.json` |
| 控制台 | `seed-console.txt` |
| 端口状态 | `ports-after.txt` |

## 命令

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe scripts\seed_two_bots.py --port 8791 --onebot-port 13005 `
    --json docs\design\v1.3.0\fixture-two-bots.json
```

- 退出码：0
- 末行：`SUMMARY checks_passed=12 checks_failed=0`

## 读回

- `/api/fleet/bots`：2 条
- A：`bot_fb4c76c1c485`，name `值班小舟`，self_id `2147314156`，groups `[984074316]`，work_state `working`，persona 逐字读回（46 字符）
- B：`bot_3a2a693996e2`，name `未接入-B`，self_id `10002`，groups `[]`，work_state `stopped`，status `offline`，无 persona
- 真实群 984074316：`before=160 after=160 delta=0`
- fake OneBot 向该群发送：0 条
- 端口：8791/13005 跑完释放；8787 保持原进程；3000/3001/5099 未触碰

## v1.3.0 pending（未伪装通过）

`fixture-two-bots.json.pending_v130`：

1. `personas` 缺 `bot_id` 列（v1.2.x HEAD），v1.3.0 迁移后重跑；
2. `person_facts` 缺 `bot_id` 列；
3. `role_switch_state` 缺 `bot_id` 列；
4. `/api/bots/{bot_id}/gateway` 404，B=unbound 无法在 v1.2.x 断言。

v1.3.0 schema/API 就绪后必须重跑：

```powershell
.\.venv\Scripts\python.exe scripts\seed_two_bots.py --port 8791 --onebot-port 13005 `
    --keep --require-v130 --json docs\design\v1.3.0\fixture-two-bots.json
```

届时要求：`v130_rows` 全 `ok`；B gateway `state=unbound`；仍 `fleet=2`、`delta=0`。

## 实现说明

- A 由 OneBot 同步先建出（`a_source=onebot_sync_adopted`），再改名/补 groups/人设；id 不是手写的。
- B 在 1.2.x 创建时会被强制 `status=online`；脚本在其隔离 DB 内改为 `offline`，只是 fixture shim，v1.3.0 矩阵的 `online` 必须由网关状态派生。
- 未向真实群发送任何消息；`seed_two_bots.py` 只读生产库计数。
