# 12 · MCP 契约（给 MengBot 的接入面）

> 目标：MengBot 里的「Q 群轮值人员」通过 MCP 接管 chatbot 机器人集群。
> 传输：MCP Streamable HTTP，端点 `http://<host>:8787/mcp/`（注意结尾斜杠）。

## 1. 连接

```json
{
  "mcpServers": {
    "chatbot-cp": { "type": "streamable-http", "url": "http://127.0.0.1:8787/mcp/" }
  }
}
```

| 项 | 说明 |
|---|---|
| 监听 | `CCP_HOST` / `CCP_PORT`，默认 `127.0.0.1:8787` |
| Host 校验 | `CCP_MCP_ALLOWED_HOSTS`（逗号分隔，支持通配），远程访问时加对方 Host 或设 `*` |
| 鉴权 | 无内建鉴权，仅绑本机；跨机部署请在前面加反向代理 + token |
| 会话 | `stateless_http=True`，每次请求独立；不需要保持 session id |
| 工具数 | 65（见下表，`tools/list` 可查） |

## 2. 核心对象

### bot（员工/机器人）
| 字段 | 说明 |
|---|---|
| `id` | 形如 `bot_f8d0f666c473` |
| `name` | 自动同步时为真实 QQ 昵称（如「小梦」） |
| `platform` / `transport` | `qq` / `onebot`（mock 为演示） |
| `work_state` | `working` 或 `paused`；paused 时 message 类指令被 skipped |
| `persona` / `persona_revision` | 人设文本与不可变版本号 |
| `capabilities` | 能力探测（message.send / memory.write …） |
| `stats` | events_1m / errors_5m / last_event_at |

### session_id
`qq:group:<群号>` 或 `qq:private:<QQ号>`；所有事件与消息都挂在这个键上。

### command（异步指令）
`control_send_command` 返回句柄；`control_get_command` 轮询。

```
queued → dispatched → 逐台 acked / skipped / failed → 收敛 done / partial / skipped / failed
```

- `skipped` 常见原因：`work_paused`、`missing_capability:<cap>`
- `failed` 带 `error` 原文（例如 QQ 侧 `result=110 发送失败…`）

### event kinds
`message.received` `message.sent` `message.recalled` `llm.call.completed`
`command.queued/dispatched/acked/completed` `bot.work_state` `gateway.restart`
`gateway.hook_missing` `gateway.hook_reloaded`

## 3. 工具清单

### 3.1 集群观测
| 工具 | 参数 | 返回 | REST |
|---|---|---|---|
| `fleet_list_bots` | – | bot[] | `GET /api/fleet/bots` |
| `fleet_get_bot` | bot_id | bot | `GET /api/fleet/bots/{id}` |
| `fleet_health` | bot_id? | 健康探针[] | `GET /api/fleet/health` |
| `fleet_overview` | – | KPI（在线/事件/错误/延迟/tokens） | `GET /api/observe/overview` |
| `fleet_bot_chats` | bot_id | 会话[]（session_id/name/count/last_ts） | `GET /api/fleet/bots/{id}/chats` |
| `observe_query_events` | bot_id?, session_id?, kinds?, level?, since_id?, limit? | {items,next_cursor} | `GET /api/observe/events` |
| `observe_trace` | trace_id | 事件[] | `GET /api/observe/trace/{id}` |
| `observe_metrics` | window_min?, bucket_min? | 分桶指标 | `GET /api/observe/metrics` |
| `antirevoke_list` | limit?, bot_id? | 撤回档案[] | `GET /api/antirevoke` |
| `antirevoke_stats` | – | {total,archived,ignored} | `GET /api/antirevoke/stats` |

### 3.2 机器人与账号
| 工具 | 参数 | REST |
|---|---|---|
| `fleet_create_bot` | name, platform?, title?, persona?, transport?, config? | `POST /api/bots` |
| `fleet_update_bot` | bot_id, name?, title?, tags?, config? | `PATCH /api/bots/{id}` |
| `fleet_sync` | – | `POST /api/fleet/sync` |
| `bot_set_work` | bot_id, enabled | `POST /api/bots/{id}/work` |
| `bot_set_persona` | bot_id, text, base_revision? | `POST /api/bots/{id}/persona` |
| `bot_persona_history` | bot_id, limit? | `GET /api/bots/{id}/persona/history` |
| `duty_set` | bot_id, duty, since? | `POST /api/fleet/bots/{id}/duty` |
| `duty_status` | – | 汇总自 `GET /api/fleet/bots` |

### 3.3 指令
| 工具 | 参数 | REST |
|---|---|---|
| `control_send_command` | text? / action? / bot_ids? / args? / idempotency_key? | `POST /api/commands` |
| `control_get_command` | command_id | `GET /api/commands/{id}` |
| `control_list_commands` | limit? | `GET /api/commands` |

### 3.4 消息
| 工具 | 参数 | 说明 |
|---|---|---|
| `qq_send` | session_id, text, bot_id? | 直接往会话发文本（会落库、UI 可见） |
| `qq_groups` | bot_id? | 账号已加入的群 [{group_id,name}] |
| `chat_messages` | session_id, limit? | 会话历史 [{role,sender,content,ts}] |
| `chat_send` | session_id, text, bot_id? | 同 qq_send，语义化命名 |

### 3.4.1 配置
| 工具 | 说明 |
|---|---|
| `config_get` | 读取 AI 开关/模型/冷却、网关状态 |
| `config_set` | 改 AI 配置并持久化到 data/runtime.json |

等价 REST：`POST /api/commands`，`{"action":"message.send","args":{"text":…,"session_id":…}}`。

### 3.5 网关（内置驱动）
| 工具 | 说明 |
|---|---|
| `gateway_status` | 模式/ready/端口/日志尾部/watchdog |
| `gateway_restart` | 重启协议端（会重新注入 hook） |

### 3.6 AI
| 工具 | 参数 | 说明 |
|---|---|---|
| `ai_status` | – | 开关、模型、是否配了 key |
| `ai_chat` | text, bot_id? | 试跑一次（不发送到 QQ） |

### 3.7 面板类（兼容旧 UI）
`control_panel` `control_employees` `control_commands` `control_dispatch`
`control_set_work` `control_recall`（与 3.1/3.2 同源，保留给面板宿主）

## 4. 轮值人员的典型编排

```text
# 每 5 分钟巡检
gateway_status → fleet_list_bots → observe_overview
若 ready=false 或 errors_5m>0 → gateway_restart，并往值班群 qq_send 告警

# 接活派活
control_send_command(text="@小梦 整理今天的群消息") → control_get_command(cmd_id)
state=skipped 且 reason=work_paused → bot_set_work(bot_id,true) 后重发

# 群运营
fleet_bot_chats(bot_id) → qq_send(session_id,"…")

# 人设轮换
bot_set_persona(bot_id, new_text, base_revision)  # revision 冲突时重读再改
```

## 5. 错误约定

| 情况 | 表现 |
|---|---|
| 对象不存在 | MCP error，message 形如 `bot_not_found: bot_xxx` |
| 协议端未就绪 | `onebot_not_ready` / `onebot_not_configured` |
| 指令目标跳过 | 不抛错，`state=skipped` + `reason` |
| QQ 侧拒发 | 不抛错，`state=failed` + `error` 原文 |

## 6. 版本

当前 `chatbot-cp 0.2.0`。新增字段只加不改；破坏性变更会提升 minor 并在本文件记录。

## 7. 轮值并发建议（多个人同时值班）

1. **指令幂等**：同一件事带 `idempotency_key`（如 `"duty:<日期>:<任务>`），重复提交返回同一 command。
2. **先查后写**：派活前 `control_list_commands` 看是否已有同 key 的指令在跑。
3. **工作状态用 paused 做软下线**：轮值交接时把前任的机器人 `bot_set_work(false)`，接任者再开，避免两边同时回。
4. **单写者约定**：人设/配置类写操作（`bot_set_persona`、`fleet_update_bot`）建议同一时刻只允许一个值班人操作，冲突用 `base_revision` 检测（409 revision_conflict）。
5. **观测优先**：日常巡检只读（fleet/observe），写操作留痕在 `command.*` 事件里，便于事后追责。

## 8. 连接注意事项

- 端点必须带结尾斜杠：`/mcp/`，否则 307 重定向（部分客户端不跟随）。
- 远程接入时设置 `CCP_MCP_ALLOWED_HOSTS`（支持 `host:port` 与 `*`），否则 DNS-rebinding 保护会 400。
- 工具返回统一为对象（列表类为 `{items, total}`），便于 MengBot 侧做 schema 校验。
## 8. 新增工具（模型 / 策略 / 角色 / 公告 / 看板 / 驱动）

| 工具 | 说明 |
|---|---|
| providers_list | 厂商列表（内置/本地、密钥掩码） |
| ai_config_get / ai_config_set | 读/改 AI 配置（立即生效） |
| ai_test | 用当前或指定配置真实请求一次 |
| ai_last_call | 最近一次调用回执（模型/id/时间） |
| bot_set_model | 按机器人切厂商+模型 |
| accounts_list | 已登录 QQ 账号 |
| bot_switch_account | 切换绑定账号 |
| strategies_list / strategy_update | 策略库与参数调整 |
| bot_set_strategies | 绑被动/主动策略 |
| roles_list / bot_set_role | 角色模板与套用 |
| bot_set_duty_hours | 值班时段 |
| announce_schedule / announce_send | 定时公告 / 立即公告 |
| insights | 效果看板聚合 |
| driver_status / driver_install / driver_start / driver_stop / driver_uninstall | 内置驱动全生命周期 |
| chat_settings_get / chat_settings_set | 会话级 AI 开关与提示词 |
