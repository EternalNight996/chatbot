# 个人微信接入开发计划（wechatauto）

> 选定方案：wechatauto-replica（771★，Apache-2.0，实测支持微信 4.2.0.53）
> 目标：把个人微信作为第二个平台接入 Chatbot，基础能力对齐当前个人 QQ。

## 1. 总架构

```text
微信 PC 4.2.0.53
   │
   ├─ 读：wechatauto 本地数据库（contact / message / sns）
   └─ 写：wechatauto UIA 独立聊天窗（send_msg / send_file）

          │ localhost HTTP Bridge（127.0.0.1:19501）
          ▼
Chatbot ccp
   ├─ adapters/wechat.py        收发适配
   ├─ wechat 渠道配置页          登录态/白名单/发送模式
   ├─ AutoReply                 复用人设/记忆/策略
   └─ memory-eternal            项目记忆按 bot_id 隔离
```

## 2. 与 QQ 基础能力对齐

| QQ 已有能力 | 微信目标 | 阶段 |
|---|---|---|
| 多机器人/多实例 | 单微信账号，多账号预留 | P0 |
| OneBot 接入 | wechatauto Bridge | P0 |
| 私聊接收 | 本地 DB 轮询 | P0 |
| 群聊接收 | 本地 DB 轮询 | P0 |
| 文本发送 | UIA 独立窗发送 | P1 |
| 图片/文件 | DB 下载 + UIA 发送 | P2 |
| 语音 | 接收解码 WAV；发送待验证 | P2 |
| 人设/角色 | 复用 AutoReply | P1 |
| 长期记忆 | 复用 memory-eternal，host=bot_id | P1 |
| 防撤回 | 微信无撤回事件，先记录原始消息 | P2 |
| 原生表情 | 微信表情先只记录类型 | P3 |
| 白名单 | 私聊/群聊 allowlist | P1 |
| 手动发送 | Chatbot 对话页 | P1 |
| 自动回复 | 白名单 + 冷却 + 人工确认模式 | P2 |
| 朋友圈 | 只读、点赞、评论 | P3 |
| 朋友圈转发/发布 | 不做自动化，人工确认 | 非目标 |

## 3. 阶段计划

### P0：只读桥接（先跑通，不发消息）
- 独立进程安装 wechatauto，禁止装进 ccp sidecar。
- Bridge：
  - `GET /health`
  - `GET /account`
  - `GET /sessions`
  - `GET /messages?chat=<username>&limit=`
  - `GET /contacts/search?q=`
- 只读数据库，不驱动微信窗口。
- Chatbot 增加 `wechat` 渠道配置：
  - Bridge 地址、Token、账号 wxid
  - 只读开关
- 验收：
  - 能读取当前账号、会话、最近消息
  - 不产生任何微信发送行为

### P1：文本收发 + 手动发送
- Bridge 增加：
  - `POST /send`（text, chat, request_id）
  - `GET /events?since=` 轮询增量
- ccp 新增 `adapters/wechat.py`：
  - session：`wechat:private:<wxid>` / `wechat:group:<roomid>`
  - `invoke('message.send')` 调 Bridge
- Chatbot 对话页显示微信会话，可手动回复。
- 验收：
  - 私聊/群聊文本可收、可在面板手动发
  - 发送有回读确认，失败明确报错

### P2：自动回复 + 媒体
- 复用 AutoReply：
  - 私聊白名单
  - 群聊仅 @
  - 冷却、限频、人工接管
- 图片/文件：
  - 接收：下载到会话附件目录
  - 发送：Bridge 上传/本地文件
- 语音：
  - 接收解码 WAV，可转文字（后续）
  - 发送先不做，等 UIA 语音入口验证
- 验收：
  - 白名单私聊自动回复
  - 非白名单只记录不回复
  - 图片/文件可收发

### P3：朋友圈与记忆增强
- 朋友圈：
  - 读取时间线、点赞、评论
  - 转发/发布不做
- 记忆：
  - 项目卡 host 按 wechat bot_id
  - 会话摘要/事实抽取复用现有逻辑
- 验收：
  - 能读朋友圈、点赞/评论
  - 记忆可检索、可审阅

### P4：桌面 UI 与运维
- 「渠道接入 → 微信」卡片：
  - Bridge 状态、微信登录状态、账号、版本
  - 只读/手动/自动三档
  - 白名单编辑
- 日志：
  - Bridge 调用、发送回读、失败原因
- 验收：
  - 不打开命令行也能看状态和切换模式

## 4. 配置模型

```json
{
  "platform": "wechat",
  "transport": "wechat",
  "config": {
    "bridge_url": "http://127.0.0.1:19501",
    "bridge_token": "local-only",
    "wxid": "<当前账号>",
    "send_mode": "readonly",
    "private_allow": ["wxid_xxx"],
    "group_allow": [],
    "poll_interval": 1.0,
    "auto_reply": false
  }
}
```

## 5. 安全边界

- Bridge 只监听 127.0.0.1，必须带本地 token。
- 默认 `readonly`，不自动发。
- 不群发、不批量加好友、不自动通过好友。
- 不自动发朋友圈、不自动转发朋友圈。
- 发送限频、失败熔断、人工接管。
- 数据库密钥/账号信息不进记忆卡。

## 6. 风险与应对

| 风险 | 应对 |
|---|---|
| 微信小版本升级导致 UIA 失效 | 固定版本；Bridge 健康检查；发送失败明确报错 |
| 窗口被遮挡/最小化 | 发送前前台校验；失败不重试 |
| 误发对象 | chat username 白名单 + 发送前二次确认 |
| 记忆串号 | host=bot_id；微信会话单独命名空间 |
| 账号风控 | 默认只读/人工；限频；不在主力号全自动 |
| Bridge 崩溃 | 独立进程；ccp 侧重连；不影响 QQ |

## 7. 非目标

- 朋友圈一键发布
- 朋友圈转发
- 批量群发
- 自动加好友/自动通过
- 云端 iPad 协议
- 多开微信批量养号

## 8. 下一步

先做 P0：

```text
integrations/wechatauto_bridge/   独立 Bridge
src/ccp/adapters/wechat.py       只读适配骨架
docs/design/wechat/              对比与计划
```

P0 验收通过后，再开 P1 文本发送。
