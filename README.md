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
| <img src="docs/assets/platforms/qq.png" width="20" height="20" alt="QQ" /> QQ 个人号 | OneBot / SnowCat 协议端 | ✅ | 私聊、群聊、@、图片、语音、表情、防撤回、多实例 |
| <img src="docs/assets/platforms/wechat.svg" width="20" height="20" alt="WeChat" /> 微信个人号 | 桌面微信 + 本地 Bridge | 🚧 异常待开 | 依赖 UIA 窗口，发送不稳定，当前暂停 |
| <img src="docs/assets/platforms/wecom.svg" width="20" height="20" alt="WeCom" /> 企业微信智能机器人 | 官方 WebSocket 长连接 | ✅ | 扫码授权、私聊、群聊 @、文本、图片/文件/语音接收、手动发送 |

### 功能矩阵

| 能力 | <img src="docs/assets/platforms/qq.png" width="18" height="18" alt="QQ" /> QQ 个人号 | <img src="docs/assets/platforms/wechat.svg" width="18" height="18" alt="WeChat" /> 微信个人号 | <img src="docs/assets/platforms/wecom.svg" width="18" height="18" alt="WeCom" /> 企业微信智能机器人 |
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

### Windows exe

1. 从 [Releases](https://github.com/EternalNight996/chatbot/releases/latest) 下载 Windows 安装包。
2. 安装并启动 Chatbot；首次运行按提示准备 WebView2。
3. 客户端打开后，Web 控制面默认在 http://127.0.0.1:18787 。
4. 打开「机器人矩阵 → 渠道接入」右侧抽屉，选择平台接入。
5. 在「设置 → AI 模型」填模型 API；在「记忆库」安装/启动 memory-eternal。

> 安装包当前可能未签名，Windows SmartScreen 可能提示；请只从本仓库 Releases 下载。

### Web / 服务器

控制面本身就是 Web 服务，服务器上不需要安装 Tauri 桌面壳：

    git clone https://github.com/EternalNight996/chatbot.git
    cd chatbot
    python -m venv .venv
    .venv/bin/python -m pip install -e .

Linux 首次启动：

    export CCP_HOST=127.0.0.1
    export CCP_PORT=18787
    export CCP_DATA_DIR=/var/lib/chatbot/control-plane
    export CCP_DB=/var/lib/chatbot/control-plane/ccp.db
    export CCP_PROVIDER=external
    export CCP_MOCK=0
    export CCP_AI_ENABLED=1
    export CCP_MEMORY_ETERNAL=0
    export CCP_DRIVER_AUTO_START=0
    export CCP_GATEWAY_FORCE_START=0

    mkdir -p "$CCP_DATA_DIR"
    .venv/bin/python -m ccp --host "$CCP_HOST" --port "$CCP_PORT" --db "$CCP_DB"

浏览器打开：

    http://127.0.0.1:18787

远程服务器不要直接把端口暴露公网。用 SSH 隧道：

    ssh -L 18787:127.0.0.1:18787 user@your-server

然后本机打开 http://127.0.0.1:18787 。

Windows 服务器可直接运行 ccp.exe：

    .\ccp.exe --host 127.0.0.1 --port 18787 --db C:\chatbot\data\ccp.db

> 管理 API 默认只接受回环来源；监听公网会返回 403。需要远程访问时用 SSH 隧道或带认证的反向代理。

## 💬 memory-eternal 交流群与赞助

**遇到问题、想提需求、或者想聊聊多平台机器人与 memory-eternal —— 欢迎进群：**

| QQ 交流群 | 微信交流群 |
|:---:|:---:|
| <img src="https://raw.githubusercontent.com/EternalNight996/memory-eternal/main/assets/support/group-qr.jpg" width="240" alt="QQ 群二维码" /> | <img src="https://raw.githubusercontent.com/EternalNight996/memory-eternal/main/assets/support/group-wechat.jpg" width="240" alt="微信群二维码" /> |

**如果这个项目帮你省了时间，可以请作者喝杯咖啡（微信 / 支付宝任选其一）：**

| 微信收款码 | 微信赞赏码 | 支付宝 |
|:---:|:---:|:---:|
| <img src="https://raw.githubusercontent.com/EternalNight996/memory-eternal/main/assets/support/wechat-pay.jpg" width="200" alt="微信收款码" /> | <img src="https://raw.githubusercontent.com/EternalNight996/memory-eternal/main/assets/support/wechat-reward.jpg" width="200" alt="微信赞赏码" /> | <img src="https://raw.githubusercontent.com/EternalNight996/memory-eternal/main/assets/support/alipay.jpg" width="200" alt="支付宝收款码" /> |

> 打赏完全自愿，不影响任何功能；项目保持 MIT 开源。更多说明见 [memory-eternal SPONSOR.md](https://github.com/EternalNight996/memory-eternal/blob/main/SPONSOR.md)。
