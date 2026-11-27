# MCP 接口契约（v0 草案）

> 本文定义总控台对外的 MCP server 面：工具、资源、订阅、错误模型、认证。
> 对内（连被管 bot）的 MCP client 只要求一个最小能力集，见第 8 节。

---

## 1. 传输与协议版本

| 项 | 选择 | 说明 |
|---|---|---|
| 主传输 | **Streamable HTTP**，端点 `POST/GET /mcp` | 2025-03-26 起取代旧 HTTP+SSE |
| 本地传输 | **stdio** | `cp mcp stdio --profile readonly`，给本地 harness 起子进程 |
| 目标协议 | **2026-07-28** | 无会话、无 initialize 握手 |
| 兼容 | 2025-11-25 / 2025-06-18 | 通过 `server/discover` 协商降级 |

### 2026-07-28 的关键差异（直接影响设计）

1. **协议无状态**：移除 `Mcp-Session-Id` 与 `initialize` 握手。每个请求在 `_meta` 里自带
   `io.modelcontextprotocol/protocolVersion`、`clientCapabilities`、`clientInfo`；
   服务端在结果的 `_meta` 里回 `serverInfo`。版本不匹配返回 `UnsupportedProtocolVersionError`。
2. **`server/discover` 是必选实现**：返回支持的协议版本、capabilities、身份。client 可在首个请求前调用做版本选择。
3. **`subscriptions/listen` 取代旧 GET 端点与 `resources/subscribe`**：一条长驻 POST-response 流，
   client 按类型（`toolsListChanged` / `resourcesListChanged` / `resources` 等）选择性订阅，事件带 `subscriptionId`。
4. **tasks 变成官方扩展**（`io.modelcontextprotocol/tasks`）：`tasks/get` 轮询、`tasks/update` 回传输入，
   移除 `tasks/list`；服务端可不经请求主动返回 task handle。
5. **MRTR（多轮请求）**：服务端不再主动发 `sampling/createMessage`、`elicitation/create`、`roots/list`，
   而是返回 `resultType: "input_required"` + `inputRequests`，client 在下一次重试里带 `inputResponses`。
6. **所有结果必须有 `resultType`**：`complete` / `input_required`。
7. 移除 `ping`、`logging/setLevel`、`notifications/roots/list_changed`；日志级别改由每请求 `_meta.logLevel` 指定。
8. 移除 SSE 断点续传（`Last-Event-ID`）：流断了就重发请求，**因此游标必须由业务自己带**（我们的 `since_id`）。

> 设计结论：总控台的 MCP 工具**全部无会话**，状态通过显式参数传递（`command_id`、`since_id`、`base_revision`、`cursor`）。这反而比会话式更好测、更好扩展。

---

## 2. 认证与授权

```text
Authorization: Bearer <token>
```

- token 为 JWT 或 opaque key；带 `scopes` 与 `bot_filter`（可选，限制只能操作某批 bot）。
- OAuth 2.1 支持（MCP 授权规范）：`/.well-known/oauth-protected-resource` + 授权码流程。
- 每个工具声明所需 scope；不足返回 `-32003 forbidden`，不返回 500。

| scope | 覆盖 |
|---|---|
| `fleet:read` | 列/查 bot、能力、健康 |
| `fleet:write` | 注册/更新/删除 bot |
| `observe:read` | 事件、会话、指标、trace |
| `control:write` | 下发/取消指令 |
| `memory:read` / `memory:write` | 记忆读 / 写 |
| `task:write` | 任务增删改 |
| `admin` | 凭证、审计、保留策略 |

**只读 profile**：`readonly` 只发 `*:read`，适合让 harness 先"看"再"申请写"。

---

## 3. 工具目录（v0）

命名规则：`domain.verb`，全小写下划线；**动词优先**，返回小句柄而不是大对象。

### 3.1 舰队 Fleet

| 工具 | 入参 | 返回 | risk | 幂等 |
|---|---|---|---|---|
| `fleet.list_bots` | `{platform?, status?, tags?, limit?, cursor?}` | `{items[], next_cursor}` | read | 是 |
| `fleet.get_bot` | `{bot_id}` | Bot 全量（凭证脱敏） | read | 是 |
| `fleet.register_bot` | `{name, platform, adapter, transport, endpoint, credential_ref?, tags?}` | `{bot_id}` | write | key |
| `fleet.update_bot` | `{bot_id, patch}` | Bot | write | 是 |
| `fleet.remove_bot` | `{bot_id, dry_run?}` | `{removed}` | high | 是 |
| `fleet.probe_capabilities` | `{bot_id}` | `{capabilities[]}` | write | 是 |
| `fleet.health` | `{bot_id?}` | `{items[{bot_id,status,latency_ms}]}` | read | 是 |

### 3.2 观测 Observe

| 工具 | 入参 | 返回 | risk |
|---|---|---|---|
| `observe.query_events` | `{bot_id?, kinds?, since_id?, until_ts?, level?, limit?, cursor?}` | `{items[], next_cursor}` | read |
| `observe.get_event` | `{event_id}` | Event | read |
| `observe.trace` | `{trace_id}` | `{events[]}`（按 id 升序） | read |
| `observe.sessions` | `{bot_id?, active_since?, limit?, cursor?}` | 汇总行 | read |
| `observe.session_messages` | `{session_id, limit?, before_id?}` | Message[] | read |
| `observe.metrics` | `{bot_id?, metric, from_ts, to_ts, bucket?}` | `{points[]}` | read |

> 分页一律 cursor（`events.id` / `messages.id`），不用 offset——offset 在大表上会退化。

### 3.3 控制 Control

| 工具 | 入参 | 返回 | risk | 幂等 |
|---|---|---|---|---|
| `control.send_command` | `{action, target, args, idempotency_key, mode?, dry_run?, deadline_ms?}` | `{command_id, state, targets[]}` | write/high | **key** |
| `control.get_command` | `{command_id}` | `{state, targets[], result}` | read | 是 |
| `control.list_commands` | `{state?, bot_id?, since_ts?, limit?, cursor?}` | 列表 | read | 是 |
| `control.cancel_command` | `{command_id}` | `{cancelled}` | write | 是 |
| `control.retry_targets` | `{command_id, bot_ids[], only_failed?}` | 新 command_id | write | key |

**`control.send_command` 的 args 是 discriminated union**（由 `action` 决定 schema，pydantic 校验）：

```json
{
  "action": "memory.write",
  "target": { "tags": ["customer-service"], "where": { "capability": "memory.write" } },
  "args": {
    "scope": { "type": "bot", "key": "" },
    "kind": "fact",
    "key": "refund_policy",
    "op": "replace",
    "content": { "text": "签收后 7 天内可退" },
    "base_revision": 3
  },
  "idempotency_key": "refund-2026-11-08",
  "dry_run": false,
  "deadline_ms": 30000
}
```

支持的 `action`（v0）：`memory.write` / `memory.delete` / `prompt.set` / `persona.set` / `bot.restart` / `bot.pause` / `bot.resume` / `message.send` / `config.update` / `task.run`。

### 3.4 记忆 Memory

| 工具 | 入参 | 返回 | risk | 说明 |
|---|---|---|---|---|
| `memory.list` | `{bot_id?, scope_type?, scope_key?, kind?, prefix?, limit?, cursor?}` | `{items[{key, kind, revision, updated_at}]}` | read | 不返回正文 |
| `memory.get` | `{bot_id, scope, kind, key, revision?}` | `{revision, content, updated_at}` | read | 默认最新 |
| `memory.history` | `{bot_id, scope, kind, key, limit?}` | `{revisions[]}` | read | 元数据 |
| `memory.diff` | `{bot_id, scope, kind, key, from_revision, to_revision?}` | JSON Patch | read | 结构化 diff |
| `memory.set` | `{bot_id, scope, kind, key, op, content, base_revision?, force?}` | `{revision}` | write | **CAS** |
| `memory.revert` | `{bot_id, scope, kind, key, to_revision, base_revision?}` | `{revision}` | write | 生成新版本 |
| `memory.delete` | `{bot_id, scope, kind, key, dry_run?}` | `{deleted}` | high | 软删 + 可恢复 |

`memory.set` 返回 `409` 时带 `data.current_revision` 与当前内容，方便 harness 决策（重试 / 覆盖 / 人工）。

### 3.5 任务 Task

| 工具 | 入参 | 返回 | risk |
|---|---|---|---|
| `task.create` | `{name, schedule, action, target, enabled?}` | `{task_id, next_run_at}` | write |
| `task.list` | `{enabled?, limit?, cursor?}` | 列表 | read |
| `task.update` | `{task_id, patch}` | Task | write |
| `task.cancel` | `{task_id}` | `{cancelled}` | write |
| `task.runs` | `{task_id, limit?, cursor?}` | `{items[{run_id,state,started_at,finished_at}]}` | read |

`schedule` 用 RFC 5545 RRULE 子集：`DTSTART;TZID=Asia/Shanghai:20261108T090000\nRRULE:FREQ=DAILY`。

### 3.6 管理 Admin

| 工具 | 入参 | risk |
|---|---|---|
| `admin.audit_query` | `{actor?, action?, from_ts?, to_ts?, limit?, cursor?}` | read |
| `admin.list_adapters` | `{}` | read |
| `admin.rotate_credential` | `{credential_id, new_ref}` | high |

---

## 4. 资源（Resources）

| URI | 内容 | 说明 |
|---|---|---|
| `bot://{bot_id}/status` | 实时状态 JSON | 可订阅 |
| `bot://{bot_id}/capabilities` | 能力矩阵 | 静态 |
| `events://stream/{topics}` | 事件流 | 通过 `subscriptions/listen` 推送增量 |
| `memory://{bot_id}/{scope_type}/{scope_key}/{kind}/{key}` | 记忆正文 + 版本 | 读资源 = `memory.get` |
| `command://{command_id}` | 指令状态 | 可订阅 |

**订阅**：client 在 `subscriptions/listen` 里声明 `{types: ["resources"], filters: ["events://stream/llm,error", "bot://*"]}`；
服务端 ack 后在该流上推 `notifications/resources/updated`（带 `subscriptionId`）。
事件量大时用 `observe.query_events` 拉取 + 订阅做"提醒"，不要把所有事件当通知推。

---

## 5. Prompts（给 harness 的预设）

| prompt | 参数 | 用途 |
|---|---|---|
| `diagnose_bot` | `bot_id` | 拉健康 + 最近错误 + trace，输出诊断建议 |
| `fleet_digest` | `window` | 生成"过去 N 小时舰队摘要" |
| `incident_triage` | `since_ts` | 从错误尖峰开始排查，产出处置指令草案 |

Prompts 只是"提示词模板 + 预填参数"，不代替工具调用。

---

## 6. 错误模型

```json
{
  "code": -32001,
  "message": "revision conflict",
  "data": {
    "error": "revision_conflict",
    "current_revision": 5,
    "expected": 3,
    "current_content": { "text": "..." }
  }
}
```

| code | error | 含义 |
|---|---|---|
| `-32602` | `invalid_params` | schema 校验失败（含字段路径） |
| `-32003` | `forbidden` | scope 不足 |
| `-32004` | `not_found` | bot / memory / command 不存在 |
| `-32009` | `revision_conflict` | CAS 失败，带当前 revision |
| `-32010` | `unsupported_capability` | 目标 bot 不支持该动作 |
| `-32011` | `needs_confirmation` | high risk 且未确认（见下） |
| `-32012` | `rate_limited` | 触发限流，带 `retry_after_ms` |
| `-32013` | `unavailable` | 被管对象不可达（区别于 not_found） |

---

## 7. 高危操作的确认（MRTR）

2026-07-28 下，服务端要"问一句"不再主动 elicitation，而是返回中间结果：

```json
{
  "resultType": "input_required",
  "inputRequests": [{
    "type": "elicitation",
    "id": "confirm-1",
    "message": "即将删除 12 个 bot 的全部 persona 记忆，确认？",
    "requestedSchema": {
      "type": "object",
      "properties": { "confirm": { "type": "boolean" }, "reason": { "type": "string" } },
      "required": ["confirm"]
    }
  }]
}
```

client 重试原请求时带：

```json
{ "inputResponses": [{ "id": "confirm-1", "value": { "confirm": true, "reason": "policy update" } }] }
```

总控台在收到确认后生成 `confirm_token`（一次性、5 分钟有效、绑定 command 摘要），写入审计。
**不确认就返回 `-32011`**，绝不默认执行。

---

## 8. 对内 MCP 客户端（连被管 bot）的最小能力集

一个 bot 只要实现以下工具中的一部分，就能被纳管：

| 能力 | 约定工具名 | 必需 | 用途 |
|---|---|---|---|
| 自描述 | `bot.info` | 建议 | 版本、平台、能力 |
| 发消息 | `message.send` | 是 | 广播/通知 |
| 读会话 | `session.list` / `session.messages` | 可选 | 观测补齐 |
| 读记忆 | `memory.get` | 可选 | 一致性校验 |
| 写记忆 | `memory.set` | 可选 | push 模式 |
| 重载配置 | `bot.reload` | 可选 | 指令生效 |
| 健康 | `bot.ping` | 是 | 健康检查 |

**命名不一致怎么办**：注册 bot 时配置 `tool_map`：

```yaml
tool_map:
  message.send: "send_message"      # 对方的实际工具名
  bot.ping:     "get_status"
  memory.set:   "update_memory"
```

映射在 adapter 层完成，上层只认标准名。这等价于 RevokeMsgPatcher 的"特征 → 替换"表，只是对象换成了工具名。

**没有 MCP 的 bot**：adapter 实现同样的标准接口（HTTP/WS/sidecar），上层无感知。

---

## 9. harness 接入示例

```json
{
  "mcpServers": {
    "chatbot-cp": {
      "type": "streamable-http",
      "url": "http://127.0.0.1:8080/mcp",
      "headers": { "Authorization": "Bearer ${CP_TOKEN}" }
    }
  }
}
```

只读先看：

```text
cp mcp stdio --profile readonly --db ./data/cp.db    # 本地直接挂库，跳过 HTTP
```

典型 harness 流程：

```text
server/discover
→ fleet.list_bots({status:"degraded"})
→ observe.query_events({bot_id, kinds:["error"], since_id: 0, limit: 50})
→ observe.trace({trace_id})
→ control.send_command({action:"bot.restart", target:{bots:[...]}, idempotency_key:"..."})
→ control.get_command({command_id})   # 或订阅 command://{id}
```

---

## 10. 工具设计原则（避免"又一个巨型 API"）

1. **动词在前，对象在后**：`memory.set` 而不是 `set_memory`。
2. **一个工具只做一件事**：`memory.set` 不做 diff，diff 是 `memory.diff`。
3. **返回句柄，不返回大对象**：`send_command` 返回 `command_id`，详情另查。
4. **所有列表分页**，一律 cursor。
5. **写工具必须幂等**，用 `idempotency_key` 或 `base_revision`。
6. **能 dry_run 的都支持**：`dry_run` 返回"将会发生什么"，不落库。
7. **错误可编程**：稳定 error code + 结构化 data，不靠自然语言。
8. **不暴露内部 id 之外的实现细节**：不返回 SQL、文件路径、堆栈。
9. **工具数量克制**：v0 控制在 40 个以内；超过就说明抽象错了。
10. **与 UI 同源**：每个工具背后是同一个 service 方法，UI 和 MCP 不允许出现两套行为。
