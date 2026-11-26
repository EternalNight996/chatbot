# v1.7.0 渠道全接入 · 后端与控制面证据

分支：`feat/channels-all`（从 `feat/v150-channel-p0` / `41f53db` 拉出）
范围：Telegram、Discord、飞书自建应用、企业微信自建应用、微信公众号 5 个真适配器；
抖音、快手、小红书 3 个半适配器；微信个人号明确 not_supported。
生产 `D:\Chatbot\app` 源码未动，8787 未重启（可复现口径见 `app-zero-change.md`）：
app HEAD=`dc6b1dab04bc087e4014cefe62358e4bf7bd32e1`，`git status --porcelain` 19 行逐字一致；
8787 仍为 PID 22776，启动时间 2026-11-24 16:30:36。
（旧 tree_sha256 已撤掉：生产 app 在运行，pycache/日志会让文件数/字节漂移，不能作为稳定签字项。）

## A. 适配层现状与统一协议

现有实现：

| 文件 | 行 | 职责 | 与本轮协议的关系 |
|---|---|---|---|
| `src/ccp/adapters/base.py` | 6-24 | `Adapter(start/stop/invoke)` | 保留给控制面命令路由；新协议另立 |
| `src/ccp/adapters/onebot.py` | 105-559 | OneBot v11 HTTP | 入站 `handle_event` 266-290、队列/去重 292-329、出站 `invoke` 465-559 |
| `src/ccp/adapters/official.py` | 47-423 | QQ 官方机器人 | WS `_run` 249-279、事件 `_dispatch` 348-386、发送 `invoke` 389-423 |
| `src/ccp/adapters/official_registry.py` | 66-354 | 多 AppID 生命周期/路由 | 保留；渠道层用同构 `ChannelRegistry` |

统一协议落盘：`src/ccp/channels/base.py` 的 `ChannelAdapter`，六件事
`start / stop / send_text / send_image / on_message / health`，外加
`ChannelCapability`、`InboundMessage`、`SendResult`、`ChannelError`。

抽不动的四处（逐条）：

1. **控制动作不是消息语义**：`OneBotAdapter.invoke` 还承载
   `bot.enable/disable`、`persona.update`、`antirevoke.toggle`、群公告、
   资料修改等（`onebot.py:530-559`），不能塞进渠道协议；继续走旧
   `invoke` 路由。
2. **适配器会写库**：`OneBotAdapter._resolve_bot`（`onebot.py:246-264`）和
   `OfficialAdapter._sync_bot`（`official.py:184-233`）直接读写 `bots` 表并
   创建员工；新渠道适配器禁止写库，只通过 `on_inbound` 回调交给注册表。
3. **告警/队列预算耦合**：OneBot 入站有 1000 队列、drain 预算和
   send/inbound observer（`onebot.py:139-170,216-243`）；这些是值班链路
   稳定性设施，留在 OneBot 内，新适配器复用的是 `Ingest` 与主库唯一约束。
4. **多账号注册表**：QQ 官方按 AppID 共享 WS、按班次路由
   （`official_registry.py:296-343`），与「一 bot 一连接」的渠道模型不同；
   本轮 `ChannelRegistry` 只做一 bot 一适配器，QQ 官方仍由旧注册表管理。

## B. 5 个真适配器

| 平台 | 文件 | 收 | 发 | 可靠性 |
|---|---|---|---|---|
| Telegram | `src/ccp/channels/telegram.py` | getUpdates 长轮询 / webhook secret 验签 | sendMessage / sendPhoto | 429 retry_after、5xx 退避、update_id 去重、轮询重连 |
| Discord | `src/ccp/channels/discord.py` | Gateway WS + MESSAGE_CREATE | REST messages，`Authorization: Bot` | 心跳、op7/op9 重连、429 retry_after、消息 id 去重 |
| 飞书 | `src/ccp/channels/feishu.py` | **默认 lark-channel-sdk FeishuChannel（WS 长连接 / webhook adapter）；`feishu_impl=raw` 回退手写 JSON 帧 + 验签解密** | SDK `send` 文本/图片 | SDK 自带 WS/去重/重连；raw 保留 429/5xx 退避与 event_id 去重 |
| 企业微信 | `src/ccp/channels/wecom.py` | 应用回调 msg_signature + AES 解密；GET echostr | 应用消息 / 群机器人 webhook；图片先上传 | token 刷新、429/5xx 退避、MsgId 去重 |
| 微信公众号 | `src/ccp/channels/wechat_mp.py` | 服务器回调 sha1 验签（可选 AES） | 客服消息；图片先上传 | stable_token 刷新、429/5xx 退避、MsgId 去重 |

每个适配器单测 ≥12 条，覆盖验签失败、重复幂等、429 退避、5xx/发送失败重试、
断线重连、空内容拒绝；全部打本机 mock server，不出网。

token 刷新由 `_token_keepalive` 刷新后睡到 `expiry-60s`，避免 `ReconnectLoop`
在成功返回后立刻重跑造成忙循环；飞书/企微/公众号各有回归用例。

## C. 3 个半适配器

| 平台 | 文件 | 夹具 | 口径 |
|---|---|---|---|
| 抖音 | `src/ccp/channels/douyin.py` | `tests/channels/fixtures/douyin/*` | `live=false`、`requires_approval=true` |
| 快手 | `src/ccp/channels/kuaishou.py` | `tests/channels/fixtures/kuaishou/*` | 同上 |
| 小红书 | `src/ccp/channels/xiaohongshu.py` | `tests/channels/fixtures/xiaohongshu/*` | 无公开开放平台，`send_*` 返回 `not_supported` |

半适配器回放结果：`fixtures-replay.json`（`passed=true`，`network_requests=0`）。

## D. 凭证与连接测试

- `src/ccp/channels/security.py`：Fernet 加密，密文前缀 `enc:v1:`，密钥来自
  `CCP_CREDENTIAL_KEY` 或 `data_dir/credential.key`；POSIX 尝试 0600，Windows 为继承 ACL，实测口径见 `credential-key-acl.txt`；兼容历史明文读取。
- 凭证只写 `bots.config.credentials.<field>`；`BotService._public_config` 已把
  `credentials` 整体剔除，API 只返回 `configured + last4`。
- 新增接口：`GET/PUT /api/channels[/{platform}]`、`GET /api/channels/matrix`、
  `POST /api/channels/{platform}/test`、四个入站回调、`POST .../replay`。
- `POST /api/channels/{platform}/test` 返回 `{ok,error_code,latency_ms,detail}`，
  响应不含 token/secret/webhook key。

curl 证据（隔离实例 `127.0.0.1:18787` + 假网关 `127.0.0.1:18999`）：

```
POST /api/channels/telegram/test  (有效凭证)
{"ok":true,"platform":"telegram","error_code":null,"latency_ms":370,
 "detail":{"ok":true,"platform":"telegram",
           "account":{"id":7001,"username":"ccp_evidence_bot","is_bot":true},
           "mode":"webhook","attempts":1}}

POST /api/channels/telegram/test  (401 凭证)
{"ok":false,"platform":"telegram","error_code":"unauthorized",
 "latency_ms":360,"detail":{"status":401}}

PUT /api/channels/wechat_personal/config
HTTP 400 {"ok":false,"error_code":"not_supported",
          "detail":{"reason":"wechat_personal_no_official_api"}}
```

原始输出：`curl-test-success.json`、`curl-test-failure.json`、
`curl-config-good.json`、`curl-config-bad.json`、`curl-status.json`、
`curl-wechat-personal.json`、`curl-matrix.json`、`curl-commands.txt`。

## E. 测试

| 套件 | 结果 |
|---|---|
| 全量 `pytest -q` | **634 passed, 18 skipped**（基线 483/18；跳过数未增加） |
| 渠道专项 `pytest tests/channels -q` | **149 passed, 0 skipped**（`pytest-channels-final.txt`） |
| 半适配器专项 | 36 passed（3 平台 × 12 条） |

`baseline-pytest.txt` / `pytest-full.txt` 为原始输出。18 条跳过均为既有
「需 8790 或发布 token」的渠道验收项，不是本轮新增，也没有用 deselect 掩盖。
AC-19 的 PowerShell 采集超时在本机并发 Tauri 构建时曾触发一次 BLOCKED；
已把 `scripts/channel_accept.py:ps_json` 的采集超时从 30s 放宽到 60s，
只放宽采集超时，不改变任何判定条件。

00:xx 时间窗：基线在 01:19 未复现历史失败；补了确定性回归
`tests/test_shift_v2.py::test_shift_end_at_midnight_is_24_hours_boundary`，
并修复 `normalize_shift` 把 `16:00–00:00` 判成 `shift_time_invalid` 的边界
（`src/ccp/services/shift_v2.py:132-140`）。

## F. Capability 矩阵

`capability-matrix.json`：13 平台 × `official_api / requires_approval /
can_send_text / can_send_image / can_receive / notes`，由
`scripts/gen_channel_capabilities.py` 从代码单一口径生成。

平台：`qq_onebot`、`qq_official`、`telegram`、`discord`、`feishu`、`wecom`、
`wecom_bot`、`wechat_mp`、`wechat_personal`、`douyin`、`kuaishou`、
`xiaohongshu`、`mock`。

## 未验证 / 边界

- 没有真实平台凭证，5 个真适配器的 live 调用均只对本机 mock server 验证；
  Telegram/Discord/飞书/企微/公众号的真实账号 UAT 未做。
- 飞书默认走 `lark-channel-sdk` 官方 WS；真实凭证 live UAT 未做，`strict` 模式与真实事件的兼容性待联调。
- `feishu_impl=raw` 的手写 JSON 帧仅作回退，仍未与官方 protobuf 帧 live 对拍。
- 抖音/快手/小红书未发真实请求；小红书无公开开放平台。
- 企微群机器人只出站不能收；公众号客服消息受 48 小时会话窗口限制。

## 回滚

- 代码：`git revert <commit>` 或删除 `src/ccp/channels/`、`tests/channels/`、
  `src/ccp/api/channel_routes.py`，并还原 `bots.py`/`app.py`/`routes.py`/
  `context.py`/`shift_v2.py` 的对应改动。
- 数据：渠道配置只写 `bots.config.credentials` 与 `channel*` 字段；删除对应
  bot 行即可清除。未改 schema、未迁移生产库。
- 生产：本轮未部署、未重启 8787；回滚不影响生产。

## G. SDK 依赖与 Feishu 双路径（2026-11-27 03:46）

| 项 | 结果 |
|---|---|
| channels extra | `lark-channel-sdk==1.4.0`、`discord.py==2.7.1` |
| constraints | `websockets==15.0.1`、`httpx<1.0`、`pydantic<3.0` |
| 实际 websockets | 17.4 → 15.0.1；`pip check` 无冲突 |
| Feishu 默认 | `lark-channel-sdk` FeishuChannel，`SecurityConfig(strict)` |
| Feishu 回退 | `feishu_impl=raw`，原手写实现保留 |
| raw / sdk 单测 | 15 / 13 passed |
| 全量 pytest | 634 passed / 18 skipped |
| MCP | 无 token 401；81 tools；`fleet_list_bots` 成功 |
| QQ 官方 WS 回归 | 32 passed |
| 30 分钟 soak | **1801s，60/60 connected，0 unexpected disconnects**（websockets 15.0.1；`ws-soak-30m.json`） |
