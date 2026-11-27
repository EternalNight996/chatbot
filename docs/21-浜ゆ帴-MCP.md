# 21 · 交接给 MengBot 团队的 MCP 开放清单

> 原则：**只开需要的，按层授权，高危单独审批**。MCP 只监听 127.0.0.1，跨机访问走隧道或加 token。

## 1. 连接信息

| 项 | 值 |
|---|---|
| MCP 端点 | `POST http://127.0.0.1:8787/mcp`（streamable HTTP） |
| 鉴权 | 设置环境变量 `CCP_MCP_TOKEN` 后，请求头需 `Authorization: Bearer <token>` |
| 自描述 | `server_info` / `health` / `mcp_manifest` |
| 审计 | `data/mcp_audit.log`（时间、方法、路径、来源） |

## 2. 权限分层

| 层 | 工具 | 建议 |
|---|---|---|
| **read（29）** | fleet_*、observe_*、insights、accounts_list、chat_messages、driver_status、gateway_status、providers_list、strategies_list、roles_list、ai_config_get、ai_last_call、… | 可全量开放 |
| **operate（27）** | chat_send、qq_send、announce_*、bot_set_strategies/model/role/duty、strategy_update、ai_config_set、config_set、driver_start/stop、fleet_sync、chat_settings_set、… | 按需白名单 |
| **admin（4）** | driver_install、driver_uninstall、fleet_delete_bot、official_config | 需审批或禁用 |
| **internal（2）** | ai_simulate、dev_tool | 生产禁用 |

## 3. 最小可用集（建议第一批开放）

```
server_info, health, mcp_manifest,
fleet_list_bots, fleet_get_bot, fleet_overview, fleet_health,
insights, accounts_list, qq_groups,
providers_list, ai_config_get, ai_last_call,
strategies_list, roles_list,
chat_messages, chat_send,
announce_send, announce_schedule,
bot_set_work, bot_set_strategies, bot_set_role, bot_set_model,
driver_status, gateway_status
```

这一组足够接手方做：看状态、查数据、发消息、切模型/策略/角色、发公告，且不含安装/卸载/删除/密钥写入。

## 4. 必须补充的接口（已内置）

| 能力 | 工具 | 用途 |
|---|---|---|
| 能力协商 | `server_info` | 版本、工具数、权限层 |
| 健康检查 | `health` | DB / 驱动 / 模型密钥 |
| 清单导出 | `mcp_manifest` | 生成白名单与对接文档 |

## 5. 交接步骤

1. 设置 `CCP_MCP_TOKEN`，重启 chatbot
2. 用 `mcp_manifest` 生成对方白名单
3. 对方按 MCP 客户端配置：`url + Authorization`
4. 联调：`health` → `fleet_list_bots` → `insights` → 发一条测试消息
5. 打开审计：`data/mcp_audit.log`

## 6. 不建议直接开放的

- `ai_simulate`、`dev_tool`：可伪造事件，绕过真实链路校验
- `driver_uninstall`、`fleet_delete_bot`：不可逆
- `official_config`、`ai_config_set(key)`：涉及凭据写入
- 直接调 :3000 OneBot：不落库、不进事件流，接手方排障会失真

## 7. 客户端示例

```python
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

async def main():
    async with streamable_http_client(
        "http://127.0.0.1:8787/mcp",
        headers={"Authorization": "Bearer <token>"},
    ) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            print(await s.call_tool("health", {}))
asyncio.run(main())
```
## 8. OneBot 全量接口（交接重点）

驱动开关（管理端口）：

| 工具 | 说明 |
|---|---|
| `driver_status` | 安装状态/版本/端口/是否随包内置 |
| `driver_install` | 从安装包载荷一键安装 |
| `driver_start` / `driver_stop` | 启动/停止内置驱动 |
| `driver_uninstall` | 卸载副本（需 confirm） |

OneBot 透传与常用封装：

| 工具 | 说明 |
|---|---|
| `onebot_call(action, params)` | **任意 v11 action 透传**（含未封装动作） |
| `onebot_send_group` / `onebot_send_private` | 发群/私聊（text 或 segments） |
| `onebot_delete_msg` / `onebot_get_msg` | 撤回/取消息 |
| `onebot_group_list` / `onebot_group_member_list` / `onebot_group_info` | 群相关 |
| `onebot_friend_list` / `onebot_login_info` / `onebot_status` | 账号相关 |
| `onebot_set_group_ban` | 禁言/解禁 |
| `onebot_can_send` | 能力位（图/语音） |

实测（安装版 8787）：

```
TOOLS 81
onebot_status -> online=true
onebot_call get_group_list -> 24 个群
driver_status -> installed=true 2.4.2
```

## 9. 鉴权与审计

- 设置 `CCP_MCP_TOKEN=xxx` 后，MCP 请求需 `Authorization: Bearer xxx`，否则 401
- 所有 /mcp 请求写入 `data/mcp_audit.log`（时间/方法/路径/来源）
- 默认只监听 127.0.0.1；跨机用 SSH 隧道或反代加 TLS
