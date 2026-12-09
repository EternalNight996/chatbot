<p align="center">
  <img src="docs/assets/logo.png" width="96" height="96" alt="Chatbot icon" />
</p>

<h1 align="center">Chatbot</h1>

<p align="center">
  本地优先的多平台机器人控制台 · QQ / 微信 / 企业微信 · 对话 · 记忆 · 渠道
</p>

<p align="center">
  <a href="https://github.com/EternalNight996/chatbot/releases/latest"><img src="https://img.shields.io/github/v/release/EternalNight996/chatbot?style=flat-square" alt="release" /></a>
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/QQ-OneBot-12B7F5?style=flat-square" alt="OneBot" />
  <img src="https://img.shields.io/badge/WeCom-AI%20Bot-2F7DFF?style=flat-square" alt="WeCom AI Bot" />
  <img src="https://img.shields.io/badge/memory-eternal-0.60.0-6C5CE7?style=flat-square" alt="memory-eternal" />
</p>

**Chatbot** 把 QQ 个人号、微信个人号、企业微信智能机器人统一放进一个 Windows 桌面控制台：AI 对话、长期记忆、人设、语音和渠道任务都留在本机。

当前稳定版：**[v1.9.0](https://github.com/EternalNight996/chatbot/releases/tag/v1.9.0)** · 历史测试版见 Releases。

## 支持平台与功能

> 状态：✅ 已支持 · 🚧 开发中/待验证 · — 暂不支持

### 平台支持

| 平台 | 接入方式 | 状态 | 说明 |
|---|---|---|---|
| QQ 个人号 | OneBot / SnowCat 协议端 | ✅ | 私聊、群聊、@、图片、语音、表情、防撤回、多实例 |
| 微信个人号 | 桌面微信 + 本地 Bridge | 🚧 异常待开 | 依赖 UIA 窗口，发送不稳定，当前暂停 |
| 企业微信智能机器人 | 官方 WebSocket 长连接 | ✅ | 扫码授权、私聊、群聊 @、文本、图片/文件/语音接收、手动发送 |

### 功能矩阵

| 能力 | QQ 个人号 | 微信个人号 | 企业微信智能机器人 |
|---|---|---|---|
| 扫码 / 授权接入 | 协议端扫码 | 本地登录 | ✅ 官方扫码 |
| 无需公网回调 | — | — | ✅ |
| 私聊 | ✅ | 🚧 | ✅ |
| 群聊 | ✅ | 🚧 | ✅ 仅 @ |
| 群聊普通消息 | ✅ | 🚧 | — 官方限制 |
| 文本收发 | ✅ | 🚧 | ✅ |
| 图片接收 / 发送 | ✅ / ✅ | 🚧 | ✅ / — |
| 语音接收 / 发送 | ✅ / ✅ | 🚧 | ✅ / — |
| 文件接收 / 发送 | ✅ / ✅ | 🚧 | ✅ / — |
| 表情包 / 防撤回 | ✅ | 🚧 | — |
| 主动回复 / 手动发送 | ✅ | 🚧 | ✅ |
| 人设 / 记忆 / 多机器人 | ✅ | ✅ | ✅ 共用 ccp |
| 发送队列 / 重试 | ✅ | ✅ | — 长连接直发 |

### 跨平台能力

| 维度 | 能力 | 状态 |
|---|---|---|
| 控制面 | 机器人矩阵 / 会话 / 日志 / 渠道抽屉 | ✅ |
| 配置 | 统一配置模板 / 即时保存 | ✅ |
| AI | Ark / OpenAI / DeepSeek / Mengbot / Ollama | ✅ |
| 记忆 | memory-eternal 本地库，审核后入库 | ✅ |
| 语音 | Edge TTS / 火山 Seed TTS / 方言音色 | ✅ |
| 渠道 | 企业微信自建应用 / 公众号 | ✅ 备用 |
| 桌面 | Windows 安装包 / 数据保留升级 | ✅ |

## 后续平台计划

| 平台 | 计划 | 说明 |
|---|---|---|
| 抖音 | 🧩 计划中 | 发布、评论、私信；需企业资质与接口权限 |
| 快手 | 🧩 计划中 | 发布、评论回读；需开放平台审核 |
| 小红书 | 🧩 计划中 | 无公开开放平台，优先回放夹具与人工工作流 |
| 视频号 / 公众号 | 🧩 计划中 | 客服消息、内容分发 |
| 飞书 / 钉钉 | 🚧 / 🧩 | 适配器已有，补统一渠道抽屉与扫码体验 |
| Telegram / Discord | 🧩 计划中 | 官方 Bot API，海外平台优先 |
| WhatsApp / LINE | 🧩 计划中 | 视开放平台资质与地区可用性推进 |

## 快速开始

1. 从 [Releases](https://github.com/EternalNight996/chatbot/releases/latest) 下载 Windows 安装包。
2. 安装并启动 Chatbot；首次运行按提示准备 WebView2。
3. 打开「机器人矩阵 → 渠道接入」右侧抽屉，选择平台接入。
4. 在「设置 → AI 模型」填模型 API；在「记忆库」安装/启动 memory-eternal。
5. 需要渠道任务时，在「渠道」里配置账号和审批人，再启用任务。

> 安装包当前可能未签名，Windows SmartScreen 可能提示；请只从本仓库 Releases 下载。
