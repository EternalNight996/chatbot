# 架构：一条消息从平台到 UI 再回去

## 1. 三个平面

```
平台/协议端 ──(1 入站)──▶ 适配器 ──emit()──▶ ChannelRegistry ──▶ Ingest ──▶ events / messages / recall_archive
   ▲                                                                              │
   └──(3 出站)── 适配器.send_text ──▶ 平台 API ◀── TransportRouter.invoke ◀── commands/autoreply
                          ▲
      UI 渠道页 ◀── GET /api/channels ──── ChannelRegistry.status
                  ──▶ PUT /api/channels/{p}/config ──▶ configure() → 加密 → bots.config → _install() 热加载
                  ──▶ POST /api/channels/{p}/test  ──▶ adapter.health()
```

- **控制面**（`src/ccp/api/`）：配置、状态、测试、回调入口。管理端点只允许回环地址；平台回调靠各自验签。
- **适配器层**（`src/ccp/channels/`）：只做协议翻译。验签、去重、限流退避、重连都在适配器内部，**不写库**。
- **数据面**（`ingest.py` → `writer.py`）：批量落 `events` / `messages`，`recall_archive` 走防撤回。

## 2. 两次「注册表」

| | `channels/registry.py::ChannelRegistry` | `channels/registry.py` 顶部常量表 |
|---|---|---|
| 管什么 | 运行期：按 bot 建/换/停适配器实例，处理热加载 | 静态接线：`PLATFORM_ADAPTERS`、`SECRET_FIELDS`、`REQUIRED_CREDENTIALS`、`PUBLIC_FIELDS`、`DEFAULT_NAMES` |
| 谁读 | `configure()` / `status()` / `test()` / `handle_inbound()` | 上面四个方法都读这些常量 |
| 加平台要动 | 不用改类 | **必须改**，漏一个就是「保存了但读不到」 |

另一套在 `adapters/official_registry.py`（QQ 官方多 AppID），和 `ChannelRegistry` 同构但独立；个人 QQ 则完全走 `adapters/onebot.py`。

## 3. 一条入站消息的完整旅程

1. 平台推事件到 `/api/channels/{p}/...`（或 `adapters/onebot.py` 的 `/api/onebot/event`）。
2. 适配器 `on_message(payload, headers, query, raw_body)`：验签 → 归一成 `InboundMessage(platform, session_id, platform_msg_id, text, user, chat_type, at_me, ...)` → 进程内 LRU 去重。
3. `registry.handle_inbound()` 调 `adapter.on_message`，再 `_emit(bot, messages)`。
4. `Ingest.emit()`：脱敏（`CCP_MEMORY` 开时）→ 去重（DB 查 `messages(bot_id, platform_msg_id)`）→ 写 `events` → `INSERT OR IGNORE messages`（唯一约束兜底跨重启）。
5. 撤回走 `notice` 分支 → `message.recalled` → `antirevoke.handle_recall`：`recall_archive` 记原文 + `messages.recalled_at` + `recall.archived` 事件。
6. 回复链：`autoreply` 判断是否要回 → `TransportRouter.invoke("message.send", ...)` → `adapter.send_text` → `SendResult(ok, error_code, retryable, attempts, latency_ms)`。

## 4. session_id 契约（全系统唯一寻址方式）

`platform:kind:id`，`kind ∈ {chat, group, user, private, channel}`。

- Telegram `telegram:chat:-100123`
- 个人 QQ `qq:group:111` / `qq:private:10001`（legacy 路径手拼，不经过 `channel_id_of`）
- 出站时用 `chat_id_of(session_id)` 取回目标；kind 不在白名单 → `ChannelError("invalid_session_id")`。
- 事件表里的 `platform` 会被 `_event_platform()` 归一（`wechat_mp/wechat_personal → wechat`），session_id **不归一**。

## 5. 账户 → 员工（bot）的三种映射

| 平台族 | 建 bot 的方式 | 关键字段 |
|---|---|---|
| 渠道型（telegram/feishu/wecom/mp…） | `PUT /api/channels/{p}/config` → `configure()` 自动建 `transport='channel'` 的 bot | `config.channel_platform`、`config.credentials`、`config.channel_configured` |
| 个人 QQ | `POST /api/bots`（`scripts/connect_qq.py`）或 `onebot_sync` 自动同步 | `transport='onebot'`、`config.self_id`、`endpoint`、`config.onebot_url/token` |
| QQ 官方 | 扫码 onboarding → `official.configure` | `transport='official'`、`config.app_id`、`credentials` |

一号一机器人：`shift_v2.find_account_shift_conflict` 取 `config.self_id|uin|app_id`，同账号同班次 → `409 account_shift_conflict`。

## 6. 失败时的三处兜底（别在适配器里自己造一套）

| 层 | 机制 | 位置 |
|---|---|---|
| 出站可靠性 | `request_json`：429 用 `Retry-After`、5xx 指数退避、4xx（除 429）不重试直接稳定错误码 | `channels/security.py` |
| 发送限速 | `TokenBucket`（`rate_per_sec`，默认 5/s） | 同上 |
| 断线重连 | `ReconnectLoop` + `ReconnectLoop.delays` 可断言退避序列 | `channels/base.py` |
| 用户可读兜底 | `autoreply` 的 `WEB_TIMEOUT_TEXT` 等固定文案，走 `_send_notice` 并落 `web.notice` | `services/autoreply.py` |
| 告警 | `Notifier`：发送失败率（300s / ≥5 样本 / ≥20%）、登录连续失败、入站超时 | `services/notifier.py` |

## 7. 个人 QQ 的现状（legacy 路径，别混进 channels/）

- 入站：`POST /api/onebot/event`（别名 `/api/event`）→ `OneBotAdapter.handle_event` → 1000 容量队列（满 → `503 onebot_ingest_busy` 让协议端重试）。
- 鉴权：`X-OneBot-Token` / `Authorization: Bearer` / body `secret` / `X-Signature: sha1=HMAC-SHA1`；`CCP_ONEBOT_TOKEN` 为空则整段跳过（**等于无鉴权**）。
- 去重：`(self_id, post_type, message_id)` LRU 4096 + DB 唯一约束。
- `_resolve_bot`：按 `config.self_id` 匹配所有 `transport='onebot'` 行，多个命中时 `select_active_bot` 选当班。
- 出站：`_post` 打 `{base}/{action}`，**不做重试**（这是与 `channels/` 适配器最大的差别）；`base` 缺失直接 `RuntimeError("onebot_endpoint_missing")`，绝不发相对路径。
- 文档里写的 `GET /api/onebot/health` **不存在**（404）。可用状态读点：`/api/gateway/status`、`/api/qq/login`、`/api/qq/accounts`、`/api/system/info`、`/api/config`。
