# v1.5.0 渠道 P0 验收状态

> 由 `scripts/channel_accept.py` 自动更新；状态只允许 **PASS / FAIL / 未执行**。
> BLOCKED（后端未就绪、缺 token、8790 未起）一律记“未执行”，不得写成 PASS。
> 最近更新：2026-11-25T18:02:36+08:00
> harness：1.0.0；base：`http://127.0.0.1:8790`；db：`data/channel.db`

| 项 | 状态 | 最近运行 | 证据 | 说明 |
|---|---|---|---|---|
| AC-01 | PASS | 2026-11-23 16:10:50 | docs/evidence/v1.5.0/AC-01/run-20261123-161050 | PASS：8 表 / version=1 / 两次行数一致 / ccp.db mtime 不变 |
| AC-02 | PASS | 2026-11-23 16:10:58 | docs/evidence/v1.5.0/AC-02/run-20261123-161058 | PASS：28 工具，名称/required/annotations/risk 与 JSON 一致 |
| AC-03 | PASS | 2026-11-23 16:10:58 | docs/evidence/v1.5.0/AC-03/run-20261123-161058 | PASS：-32003 forbidden 且 channel_tasks 新增 0 行 |
| AC-04 | PASS | 2026-11-23 16:10:58 | docs/evidence/v1.5.0/AC-04/run-20261123-161058 | PASS：waiting_approval / steps 0 / 假适配器 0 调用 |
| AC-05 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-05/run-20261124-205729 | PASS：409 / approval_mismatch / 任务仍待批 / token 未用 / publish 0 |
| AC-06 | PASS | 2026-11-23 16:10:58 | docs/evidence/v1.5.0/AC-06/run-20261123-161058 | PASS：同 task_id / 1 行 / 1 次适配器 / deduplicated=true / succeeded |
| AC-07 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-07/run-20261124-205730 | PASS：succeeded / work_id / readback / sha / get_work / share_url / publish=1 |
| AC-08 | PASS | 2026-11-24 20:58:01 | docs/evidence/v1.5.0/AC-08/run-20261124-205800 | PASS：succeeded / attempts=3 / attempt 3 次 / publish 1 次 / retry 审计 2 条 |
| AC-09 | PASS | 2026-11-24 20:41:42 | docs/evidence/v1.5.0/AC-09/run-20261124-204142 | PASS：waiting_approval / manual_captcha / 截图是图片 / 1 次 / 不重试 |
| AC-10 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-10/run-20261124-205730 | PASS：A/B 各成功 / fake+审计+日志可按 account_id 归属 |
| AC-11 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-11/run-20261124-205730 | PASS：非法迁移抛 InvalidTransition / 状态不变 / invalid_transition 审计 |
| AC-12 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-12/run-20261124-205730 | PASS：≥10 条 / 三种篡改均 FAIL at id / 原库仍 OK |
| AC-13 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-13/run-20261124-205731 | PASS：前 3 条 succeeded / 第 4 条 queued quota / 次日 00:05 / publish 3 次 |
| AC-14 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-14/run-20261124-205731 | PASS：rolled_back / readback gone / delete 1 次 / human.rollback 审计 |
| AC-15 | 未执行 | 2026-11-24 20:46:58 | docs/evidence/v1.5.0/AC-15/run-20261124-204658 | BLOCKED：AC15-approve-flow 页面真实批准 POST 未执行：正确 hash 启用批准；未输入 approver token 时点击只显示本地错误，未提交写请求。真实批准 POST 需 approver token，本轮不把 token 写入页面/证据，故成功路径未验证。 |
| AC-16 | PASS | 2026-11-24 20:42:15 | docs/evidence/v1.5.0/AC-16/run-20261124-204215 | PASS：failed / llm_unavailable / generate_content 失败 / publish 0 次 |
| AC-17 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-17/run-20261124-205732 | PASS：采集样例已造 / 审计+日志+fake 对手机号与身份证 0 命中 |
| AC-18 | 未执行 |  |  | P0 后段 / P1，未纳入本轮 |
| AC-19 | PASS | 2026-11-25 18:02:36 | docs/evidence/v1.5.0/AC-19/run-20261125-180232 | PASS：HEAD/status/branch/PID/启动时间/exe/schema_meta 与基线一致；DB 只要求不缩小、schema 不变（在线写入不计为改动） |
| AC-20 | PASS | 2026-11-24 20:57:33 | docs/evidence/v1.5.0/AC-20/run-20261124-205732 | PASS：10 并发 / publish ≤3 / 3 succeeded / 7 quota / work_id 唯一 |
| SMOKE | PASS | 2026-11-24 20:57:19 | docs/evidence/v1.5.0/SMOKE/run-20261124-205645 | smoke 14/14 PASS；S11 使用独立 429 实例 8793 |
| UAT | 未执行 |  |  | 等老板授权；P0.5 |

## 判定口径

- **PASS**：命令退出码 0，checks 全部通过，证据含 command/stdout/exit_code/meta。
- **FAIL**：命令退出码 1，或任一硬性断言不成立。
- **未执行**：8790 未起、token 缺失、迁移/审计模块不存在、smoke 未满 14/14；不伪造 PASS。
