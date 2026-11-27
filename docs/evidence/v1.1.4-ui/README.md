# v1.1.4 客户端五页签验收

- 分支：`feat/memory-roles`
- 代码提交：`cd279b3 feat(web): five-tab console with shift/memory/persona/ops`
- 验收实例：`D:\Chatbot\staging`，端口 `8788`；假 OneBot `13002`
- 生产实例：`8787/3000/3001` 未重启、未改动

## 五页签与真实接口

| 页签 | 页面内容 | 使用接口 |
| --- | --- | --- |
| 对话 | 机器人、会话、消息、实时动态、当前模型 | `/api/system/info`、`/api/fleet/bots`、`/api/fleet/bots/{id}/chats`、`/api/chat/messages`、`/api/observe/events`、`/api/ai/config`、`/api/ai/providers` |
| 值班 | 当前班次/下一班/群名片、四班名单、最近 5 次切班、当前公告、手动切班 | `/api/roles/state`、`/api/roles/switch` |
| 记忆 | 按人分组事实、置信度/时间、单条删除、最近 20 条抽取流水 | `/api/memory/persons`、`/api/memory/facts`、`/api/memory/runs`、`DELETE /api/memory/facts/{id}` |
| 人设 | 四角色全文、字数、sha256 前 16 位、cyber-gf/代码原文一致性、保存 | `GET/PUT /api/personas` |
| 运维 | 版本/tag、网关 ready、驱动、端口、DB 大小、备份、部署记录、立即备份 | `/api/ops/summary`、`/api/ops/backups`、`/api/ops/deployments`、`POST /api/ops/backup` |

机器人列表在 OneBot 机器人下方显示 `群名片 · 小粉`（来自 `/api/roles/state.group_card`），与机器人名称、值班信息分开。模型下拉显示 `当前 · DeepSeek 深度求索 · deepseek-chat`，不再显示“未配置可用模型”。

## 证据

- 全量测试：`224 passed in 35.94s`，见 `pytest.txt`。
- 隔离冒烟：`SMOKE 14/14 passed`，含 MCP 无 token 401、MCP initialize + 81 tools、假 OneBot 收发 round-trip；生产群消息前后 `160 -> 160`，见 `smoke-isolated.txt`。
- 切班（假网关）：`xiaomeng` 与 `xiaofen` 均返回 `messages_sent=1`、`notice_ok=true`、`errors=[]`；假网关记录 `set_qq_profile`、`set_group_card`、`_send_group_notice`、`_get_group_notice`，并收到交班消息。
- 人设保存（真实 PUT）：四角色一次保存成功；`xiaomeng`/`xiaofen` 均为 `736` 字、`sha256=e22fbfc3f63653cd`、`cyber_ok=true`、`builtin_match=true`；末尾换行按原文保留。
- 立即备份：`staging-ccp-20261123-025457.db`，`0.94 MB`，`quick_check=ok`，`230` 条消息；备份目录现有 2 个文件（staging + prod），只读列出。
- 截图（1280x720）：
  - `01-chat.png` 对话
  - `02-shift.png` 值班
  - `03-memory.png` 记忆
  - `04-persona.png` 人设（滚到小梦/小粉对照区）
  - `05-ops.png` 运维（备份与部署记录）

## 顺带修复

- 恢复 `/api/observe/events`、`/api/observe/metrics`、`/api/observe/trace/{id}`：此前前端实时动态一直 404。
- `/api/ai/providers` 与 `/api/ai/config` 使用同一套密钥判断（provider_keys / llm_key / env 文件），并把当前模型补进模型列表。
- 人设保存不再 `strip()` 正文，保留 cyber-gf 原文末尾换行。
- 测试基线：`test_core` 夹具改为 `mock=True` 以匹配 seed 只在 mock 模式运行；recall 测试改为轮询后台 worker 落库。

## 回滚

- 代码：`git revert cd279b3`（仅 staging 分支；未 push）。
- 数据：本次只在 staging 库保存了四角色人设、写入两条切班记录；未改生产库。
- 备份文件：`D:\Chatbot\backup\daily\staging-ccp-20261123-025457.db` 可保留或删除，不影响生产备份。
