# 平台差异矩阵：今天接到哪一步，下次从哪抄

图例：收 = 入站形态；发 = 出站能力；凭证 = 用户要抄的字段；`live` = 能否发真实请求。

| 平台键 | 收 | 发 | 凭证 / 必填 | live | 主要坑 |
|---|---|---|---|---|---|
| `telegram` | `getUpdates` 长轮询（默认）/ webhook | `sendMessage` `sendPhoto` | `bot_token` | ✅ | 群聊要关 Privacy Mode 或给管理员；`getUpdates` 与 webhook 互斥；`X-Telegram-Bot-Api-Secret-Token` 要一致 |
| `discord` | Gateway WS + `MESSAGE_CREATE` | REST messages（`Authorization: Bot`） | `bot_token`（+`intents`，默认 33281） | ✅ | 必须开 Message Content intent；op7/op9 重连；429 有 `retry_after` |
| `feishu` | `lark-channel-sdk` WS（默认）/ `feishu_impl=raw` 手写帧 + 验签解密 | SDK `send` 文本/图片 | `app_id` `app_secret`（+`verification_token` `encrypt_key`） | ✅ | SDK 未装 → `sdk_unavailable`；SDK 未连上 → `feishu_not_ready`；URL 校验要回显 `challenge` |
| `wecom`（自建应用） | 回调 `msg_signature` + AES；GET `echostr` 验证 | 应用消息 API；图片先上传 | `corp_id` `agent_id` `secret` | ✅ | 可信 IP / 回调 URL 必须备案；AES 模式要 `token`+`encoding_aes_key` |
| `wecom_bot`（群机器人） | **不能收** | webhook 出站 | `webhook_url`（`key` 属敏感） | ✅ | 只填 webhook 也能接；无法只读探活，测试成功≠可用 |
| `wechat_mp`（公众号） | 服务器回调 sha1 验签（可选 AES） | 客服消息；48h 会话窗口 | `app_id` `app_secret` `token` | ✅ | 48 小时窗口；GET 要回 `echostr`；POST 要回 `success`（纯文本） |
| `wechat_personal`（个人微信） | 本机协议桥读本地库（`/messages`），只读 | **P0 未实现**（`POST /send` → 501） | 桥 token（`X-Bridge-Token`，127.0.0.1:19501） | ❌（矩阵口径） | 两套口径并存：矩阵写 `not_supported`，UI 有 `mode:'wechat'` 面板；文案承诺 > 代码能力 |
| `qq_onebot`（个人 QQ） | 协议端（NapCat/Lagrange/SnowCat）POST `/api/onebot/event` | `send_group_msg` / `send_private_msg`（无重试） | `CCP_ONEBOT_URL` + `CCP_ONEBOT_TOKEN`（或 bot.config 同名键，**明文**） | ✅（legacy 路径） | 必须设 token 否则 webhook 无鉴权；`self_id` 必须与协议端一致；`/api/onebot/health` 不存在 |
| `qq_official` | 官方 WS，群聊需 @ | 官方 v2 发文本 | 扫码拿 AppID/Secret | ✅（`transport='official'`） | 走 `official_registry`，不是 `channels/`；扫码链路 6 步（create_bind_task→轮询→AES-GCM 解密→finish） |
| `douyin` / `kuaishou` | 回放夹具（无真实回调） | 只构造请求，`live=false` | `access_token` `client_secret` | ❌ | 需企业资质 + 评论/私信能力审核；`HalfAdapter` 双闸门 `live && approved` |
| `xiaohongshu` | 无公开开放平台 | `not_supported` | `access_token` `client_secret` | ❌ | 只能交付回放夹具 |
| `mock` | 本地仿真 | 本地仿真 | — | ✅ | 仅测试/演示，不计入真实平台 |

## 各平台「凭证从哪抄」

| 平台 | 入口 | 抄什么 |
|---|---|---|
| Telegram | 找 `@BotFather` → `/newbot` | Bot Token（`123456789:AA...`）；webhook secret 自己定 |
| Discord | Developer Portal → Bot → Token；OAuth2 邀请 | Bot Token；开 Message Content intent |
| 飞书 | 开放平台 → 自建应用 → 凭证与基础信息 | App ID（`cli_...`）/ App Secret；事件订阅 → Verification Token / Encrypt Key |
| 企业微信 | 我的企业 → 企业 ID；应用管理 → 自建应用 | CorpID（`ww...`）/ AgentID / Secret |
| 公众号 | 设置与开发 → 基本配置 | AppID（`wx...`）/ AppSecret；服务器配置 → Token / EncodingAESKey |
| 个人 QQ | 协议端 WebUI（NapCat/SnowCat）→ 网络配置 | HTTP 端口（默认 3000/3010）、token、`self_id` |
| 个人微信 | 本机微信客户端 + `integrations/wechatauto_bridge` | 桥 token；只读开关 `WECHAT_BRIDGE_READONLY` |

## 端口约定（本机）

| 端口 | 归属 |
|---|---|
| 8787 | 控制面 `ccp`（`CCP_PORT`） |
| 18787 | 桌面版 sidecar 控制面 |
| 3000 / 3001 | OneBot HTTP / WS 默认 |
| 3010 | SnowCat 内嵌驱动 OneBot（桌面版固定） |
| 3200+ | 每 bot 独立实例 |
| 19501 | wechatauto 只读桥 |
| 6099 / 5099 | SnowCat WebUI / 驱动管理台 |
| 8081 | Lagrange ReverseWS ↔ HTTP 桥 |

## 四种入站形态对应的落地模板

| 形态 | 代表 | 骨架 | 需要路由？ |
|---|---|---|---|
| HTTP 长轮询 | telegram | `templates/adapter_official.py`（polling 分支） | 否 |
| HTTP 回调 + 验签 | telegram(webhook)/feishu/wecom/wechat_mp | 同上 + `channel_routes.py` 新增路由 | 是 |
| WS 网关 | discord / 飞书 SDK | 同上（`ReconnectLoop` 包 WS 连接） | 否 |
| 外部守护进程推送 | 个人 QQ / 个人微信桥 | `templates/adapter_bridge.py` | 是（协议端 POST 进来） |
