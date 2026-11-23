# v1.5.0 渠道 P0 验收状态

> 由 `scripts/channel_accept.py` 自动更新；状态只允许 **PASS / FAIL / 未执行**。
> BLOCKED（后端未就绪、缺 token、8790 未起）一律记“未执行”，不得写成 PASS。
> 最近更新：2026-11-23T17:32:53+08:00
> harness：1.0.0；base：`http://127.0.0.1:8790`；db：`data/channel.db`

| 项 | 状态 | 最近运行 | 证据 | 说明 |
|---|---|---|---|---|
| AC-01 | PASS | 2026-11-23 16:10:50 | docs/evidence/v1.5.0/AC-01/run-20261123-161050 | PASS：8 表 / version=1 / 两次行数一致 / ccp.db mtime 不变 |
| AC-02 | PASS | 2026-11-23 16:10:58 | docs/evidence/v1.5.0/AC-02/run-20261123-161058 | PASS：28 工具，名称/required/annotations/risk 与 JSON 一致 |
| AC-03 | PASS | 2026-11-23 16:10:58 | docs/evidence/v1.5.0/AC-03/run-20261123-161058 | PASS：-32003 forbidden 且 channel_tasks 新增 0 行 |
| AC-04 | PASS | 2026-11-23 16:10:58 | docs/evidence/v1.5.0/AC-04/run-20261123-161058 | PASS：waiting_approval / steps 0 / 假适配器 0 调用 |
| AC-05 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-06 | PASS | 2026-11-23 16:10:58 | docs/evidence/v1.5.0/AC-06/run-20261123-161058 | PASS：同 task_id / 1 行 / 1 次适配器 / deduplicated=true / succeeded |
| AC-07 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-08 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-09 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-10 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-11 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-12 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-13 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-14 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-15 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-16 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-17 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-18 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-19 | PASS | 2026-11-23 17:32:53 | docs/evidence/v1.5.0/AC-19/run-20261123-173248 | PASS：HEAD/status/PID/启动时间/DB size+mtime/schema 与基线一致；在线库不比逻辑 SHA |
| AC-20 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| SMOKE | PASS | 2026-11-23 17:32:44 | docs/evidence/v1.5.0/SMOKE/run-20261123-173211 | smoke 14/14 PASS；S11 使用独立 429 实例 8793 |
| UAT | 未执行 |  |  | 等老板授权；P0.5 |

## 判定口径

- **PASS**：命令退出码 0，checks 全部通过，证据含 command/stdout/exit_code/meta。
- **FAIL**：命令退出码 1，或任一硬性断言不成立。
- **未执行**：8790 未起、token 缺失、迁移/审计模块不存在、smoke 未满 14/14；不伪造 PASS。
