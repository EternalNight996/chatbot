# 飞书群 proactive 开启记录（2026-11-28）

- 业主批准：2026-11-28 03:58（本会话明文批准 1–3 项；第 4 项限额/窗口明确“无须”）
- 实例：8788 隔离验证实例（Feishu-only）
- 目标：对齐 QQ「值班小舟」的群内主动接话能力

## 变更

| 项 | 变更前 | 变更后 |
|---|---|---|
| `group_auth.allowed_features` | `["reply"]` | `["reply", "proactive"]` |
| `group_channels.proactive_enabled` | 1（但与 auth 有效值不一致） | 1（与 auth 同步） |
| bot `config.strategy_proactive` | 无字段（默认策略） | `"companion"` |

- 群：`oc_0da59fbcc8dcd19fbcd5a5d5c13406b1`
- bot：`bot_9939f744d3e9`（海格SOP助手）
- 限额/窗口：沿用现有值（5/小时、30/天；companion 8–23 点、150s 冷却、夜间硬关闭），未按第 4 项调整。

## 代码对齐（防再次错位）

`GroupAuthService` 现在在 `create` / `update` 时把 `allowed_features` 里的 `proactive` 同步写入
`group_channels.proactive_enabled`；只改 features 也会写 channel 行。
`GET /api/groups` / `GET /api/groups/{group_id}/{bot_id}` 返回的 `proactive_enabled` 直接由
`allowed_features` 推导，避免“页面显示已开、策略实际 false”。

同时把 `strategy_proactive` 加入 `BotConfigService.CONFIG_KEYS`，允许通过
`PUT /api/bots/{bot_id}/config` 正式修改（带 revision/审计），不再手改 DB。

## 验证

- DB：`group_auth.allowed_features=["reply","proactive"]`；`group_channels.proactive_enabled=1`；
  `bots.config.strategy_proactive="companion"`。
- `GET /api/bots/{bot_id}/config`：`effective.strategy_proactive="companion"`，`revision=1`。
- `decide()` 模拟（非 @ 群消息）：
  - 04:00 → `(False, night_proactive_off)`
  - 09:00 → `(True, companion)`
  - 15:00 → `(False, companion)`（companion 概率 0.5，单条可能不中）
  - 22:00 → `(True, companion)`
- 结论：配置已生效；**当前 04:00 属夜间，主动策略不会触发；08:00 后才会进入 companion 概率分支**。
- 限额：单群 5/小时、30/天；companion 150s 冷却。未改限额，符合业主“量可控”的判断。
- 全量回归：**660 passed / 18 skipped**（317.50s，04:11）；提交 `f372346`。

## 未做

- 未改 `needs_web` / 搜索触发（业主本轮只批 proactive 三项）。
- 未改 QQ 生产 8787。
- 未发版、未打 tag。
