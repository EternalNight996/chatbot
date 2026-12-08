<p align="center">
  <img src="docs/assets/logo.png" width="96" height="96" alt="Chatbot icon" />
</p>

<h1 align="center">Chatbot</h1>

<p align="center">
  本地优先的多机器人 QQ / 微信控制台 · 对话 · 记忆 · 渠道调度
</p>

<p align="center">
  <img src="docs/assets/shot-overview.png" width="100%" alt="Chatbot 实际运行总览：机器人、实时事件、版本与渠道状态" />
</p>

<p align="center">
  <a href="https://github.com/EternalNight996/chatbot/releases/latest"><img src="https://img.shields.io/github/v/release/EternalNight996/chatbot?style=flat-square" alt="release" /></a>
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/QQ-OneBot-12B7F5?style=flat-square" alt="OneBot" />
  <img src="https://img.shields.io/badge/memory-eternal-0.60.0-6C5CE7?style=flat-square" alt="memory-eternal" />
</p>

**Chatbot** 把多个 QQ / 微信机器人、AI 对话、长期记忆和渠道任务放进一个 Windows 桌面控制台。它不依赖云端账号体系，机器人实例、聊天数据、记忆库和素材都优先留在本机；需要接外部模型或开放平台时，再由你显式配置。

当前稳定版：**[v1.9.0](https://github.com/EternalNight996/chatbot/releases/tag/v1.9.0)** · 历史测试版见 Releases。

## 它解决什么

| 问题 | Chatbot 的做法 |
|---|---|
| 多个 QQ 机器人来回切 | 一个面板管理多个机器人/多个 SnowCat 便携实例，端口、WebUI、OneBot 分开 |
| AI 聊天上下文散落 | 对话、防撤回、人设、值班和回复策略集中在控制面 |
| AI 记不住长期信息 | 内置 memory-eternal 本地记忆库，写入后可在面板审阅 |
| 装依赖反复从零下载 | 分片缓存 + Range 续传 + 单片重试，关闭/重开继续下载 |
| 多平台发布/评论没有统一入口 | 渠道调度框架：任务、审批、执行、回读，先本地后开放平台 |

## 功能进度

> 状态：✅ 已开发可用 · 🚧 开发中/部分可用 · 🧩 规划中

| 模块 | 能力 | 状态 | 说明 |
|---|---|---|---|
| QQ | 多机器人 / 多实例 | ✅ | 一个面板管理多台机器人，端口隔离 |
| QQ | OneBot / SnowCat 便携实例 | ✅ | 启动、停止、WebUI、登录态检查 |
| QQ | 私聊 / 群聊 / @回复 | ✅ | 群聊提及、私聊白名单、主动回复策略 |
| QQ | 人设 / 角色 / 值班 | ✅ | 每个机器人独立人设、角色、班次 |
| QQ | 防撤回 / 手动发送 | ✅ | 撤回事件留痕，可在面板补发 |
| QQ | 原生表情 / 表情包 | ✅ | 经典表情、收藏表情、GIF、模仿与反馈 |
| 记忆 | 长期记忆 memory-eternal | ✅ | 本地 SQLite + Markdown vault，自动沉淀 + 人工审核 |
| 记忆 | 记忆检索 / 核心记忆 / 待审卡 | ✅ | 记忆库页面可检索、审阅、维护 |
| 模型 | 多供应商模型路由 | ✅ | Ark / OpenAI / DeepSeek / Mengbot / Ollama 等 |
| 语音 | Edge TTS 语音条 | ✅ | 免费、离线可用，中文多声道 |
| 语音 | 火山 Seed TTS 2.0 / 3.0 | ✅ | 201 个音色，按账号开通情况使用 |
| 语音 | 方言音色 | ✅ | 东北话、陕西话、四川话、上海话、粤语 |
| 语音 | 语音触发 / 自动语音回复 | ✅ | 消息涉及「语」或声音表达时按开关发声 |
| 语音 | 语音识别 / 语音转文字 | 🚧 | 接口预留，尚未做成稳定用户流程 |
| 语音 | 声音复刻 / 情感音色 | 🧩 | 规划接入 Seed-ICL / 复刻音色 |
| 渠道 | 任务编排 / 审批 / 回读 | 🚧 | 本地可审计框架已可用，平台适配器补齐中 |
| 渠道 | 抖音发布 / 评论 / 私信 | 🚧 | 开放平台接入与真实发布验证中 |
| 微信 | 个人微信收发 / 群聊 / 私聊 / 群授权 | ✅ | 桌面微信 + 本机 Bridge；支持文本、图片、语音、文件、队列重试 |
| 微信 | 个人微信扫码绑定 / 多账号 | ✅ | 绑定页选择账号，显示昵称；协议实例与发送模式统一管理 |
| 渠道 | 企业微信 / 微信客服 | 🚧 | 官方 API 适配器已有；正在接扫码授权与统一工作流 |
| 渠道 | 朋友圈一键发布 | 🧩 | 规划中，含图文/视频/定时发布 |
| 渠道 | 快手发布 / 评论 | 🧩 | 规划中 |
| 渠道 | 小红书发布 / 评论 | 🧩 | 规划中 |
| 渠道 | 视频号 / 公众号 | 🧩 | 规划中 |
| 渠道 | MCP 渠道中台 | ✅ | Agent 可通过 MCP 以任务方式调用渠道能力 |
| 桌面 | Windows 安装包 / 数据保留升级 | ✅ | Tauri 2 + Python sidecar，覆盖安装保留 AppData |
| 桌面 | 主题 / 密度 / 本地图标 | ✅ | 深色/浅色、信息密度、无外部 CDN |
| 桌面 | 自动更新 / 回滚 | 🚧 | 版本检查与备份已有，自动更新待完善 |
| 平台 | 多语言 UI（English / 日本語） | 🧩 | 规划中 |
| 平台 | 插件市场 / 云同步 / 移动端 | 🧩 | 2.0 方向 |

## 路线图

| 阶段 | 重点 | 目标 |
|---|---|---|
| 1.9.x | 语音链路、音色/方言、稳定性 | 已发布 |
| 1.10 | 企业微信 + 朋友圈一键发布 | 打通“私域 + 朋友圈”内容分发 |
| 1.11 | 抖音 + 快手 | 视频/图文发布、评论回读 |
| 1.12 | 小红书 + 视频号/公众号 | 多平台矩阵与模板化发布 |
| 2.0 | 插件市场、云同步、移动端、多语言 | 从工具变成平台 |

> 路线图是方向，不是承诺；平台开放能力、审核政策与账号权限会直接影响上线时间。

## 与同类框架的区别

> 下表是定位差异，不是优劣排名。

| 维度 | Chatbot | NoneBot2 | Koishi | LangBot | AstrBot | NapCat / LLOneBot |
|---|---|---|---|---|---|---|
| 定位 | 桌面一体化 QQ 控制台 | Python 插件框架 | 跨平台机器人框架 | LLM 机器人应用框架 | 多平台 LLM 机器人 | QQ 协议端 |
| 上手方式 | Windows 安装包，开箱即用 | 写 Python 插件 | 写 JS/TS 插件 | Docker / 配置 | Docker / 配置 | 部署协议端后接框架 |
| 图形界面 | ✅ 桌面 GUI | 无（需第三方） | ✅ Web 控制台 | ✅ WebUI | ✅ WebUI | 配置/WebUI |
| 多 QQ 实例 | ✅ 原生多实例 | 需多进程/插件 | 需适配 | 部分 | 部分 | 单进程单实例 |
| 本地长期记忆 | ✅ 内置 memory-eternal | 插件/外部 | 插件/外部 | 知识库/外部 | 插件/外部 | ❌ |
| 语音合成 | ✅ Edge/火山 + 方言 | 插件 | 插件 | 插件 | 插件 | ❌ |
| 人设/角色 | ✅ 内置 | 插件 | 插件 | ✅ | ✅ | ❌ |
| 渠道发布/审批 | 🚧 内置框架 | 插件 | 插件 | 部分 | 部分 | ❌ |
| 数据本地优先 | ✅ | ✅ | ✅ | 取决于部署 | 取决于部署 | ✅ |
| 适合人群 | 个人/小团队一体化 | Python 开发者 | JS 生态开发者 | LLM 应用开发者 | 多平台部署者 | 协议层开发者 |

## 截图

<p align="center">
  <img src="docs/assets/shot-settings.png" width="88%" alt="Chatbot 实际设置页：主题、强调色、信息密度与层级标注" />
</p>

<p align="center">
  <img src="docs/assets/shot-voice.png" width="88%" alt="Chatbot 语音模型页：火山方舟 3.0 音色、分类与下发对象" />
</p>

<p align="center">
  <img src="docs/assets/shot-memory.png" width="88%" alt="Chatbot 实际记忆库：memory-eternal 0.60.0 本地库" />
</p>

## 快速开始

1. 从 [Releases](https://github.com/EternalNight996/chatbot/releases/latest) 下载 Windows 安装包。
2. 安装并启动 Chatbot；首次运行按提示准备 WebView2（安装包会引导）。
3. 新建机器人，按向导启动 SnowCat 实例并扫码登录；或在设置里配置已有 OneBot。
4. 在「设置 → AI 模型」填模型 API；在「记忆库」安装/启动 memory-eternal。
5. 需要渠道任务时，先在「渠道」里配置账号和审批人，再启用任务。

> 安装包当前可能未签名，Windows SmartScreen 可能提示；请只从本仓库 Releases 下载。

## 个人微信接入（已完成）

个人微信走「桌面客户端 + 本机 Bridge」路径，不使用协议登录：

```text
Windows 微信 4.x（已登录）
        ↓ 本地 SQLCipher 读取 / UIA 发送
integrations/wechatauto_bridge（127.0.0.1:19541）
        ↓
Chatbot 控制面 ccp（/api/wechat/*）
```

已支持：

```text
私聊 / 群聊接收
文本、图片、语音、文件读取
群 @ 回复、私聊自动回复
群授权：白名单 / 黑名单 / 群列表勾选
私聊授权：所有人 / 名单 / 黑名单 / 列表勾选
发送队列：持久化、重试、失败保留
账号绑定：多账号选择、昵称显示
发送模式：只读 / 可发送
```

使用步骤：

1. Windows 登录微信，保持窗口可见、桌面解锁。
2. 「渠道 → 微信个人号」创建机器人。
3. 在「绑定」里启动协议实例，选择账号并绑定。
4. 在「机器人配置」里设置私聊、群授权和聊天策略。
5. 需要发送时，在绑定里切到「可发送」。

已知边界：

```text
发送依赖微信窗口和 UIA；窗口最小化/锁屏/焦点异常会失败，队列会自动重试。
不支持协议级发送，不绕过微信客户端。
语音只支持 TTS 音频文件，不生成微信语音气泡。
图片视觉为待验证项，需模型支持多模态。
```

Bridge 单独运行时可配置：

```bash
CCP_WECHAT_BRIDGE_DIR=E:\path\to\wechatauto_bridge
```

## 企业微信接入

推荐使用「企业微信智能机器人 + WebSocket 长连接」：

```text
企业微信智能机器人
        ↓ 官方 WebSocket 长连接
channels/wecom_aibot.py
        ↓
Chatbot 控制面 ccp
```

特点：

```text
不需要公网回调地址
不需要反向代理/隧道
扫码授权自动获取 BotID / Secret
BotID + Secret 直接建立长连接
支持单聊、群聊 @、文本和文件接收
```

扫码工作流：

```text
渠道页 → 企业微信智能机器人 → 生成二维码
→ 企业微信扫码确认
→ 自动保存 BotID / Secret
→ 自动建机器人
→ 直接收发
```

也可以在企业微信客户端手动创建：

```text
工作台 → 智能机器人 → 创建
→ API 模式 → 使用长连接
→ 复制 BotID / Secret
```

备用方案仍保留「企业微信自建应用 + 回调」：

```text
CorpID / AgentID / Secret
回调 Token / EncodingAESKey
公网 HTTPS 回调地址
```

自建应用适合需要应用消息、通讯录、审批等完整能力的场景；只做机器人聊天优先用长连接。

## 服务器 Web 部署

Chatbot 的控制面本身就是 Web 服务，服务器上不需要安装 Tauri 桌面壳，浏览器访问即可。

> 管理 API 默认只接受回环来源（127.0.0.1 / ::1）。直接监听公网会返回 403，必须用 SSH 隧道，或在同一台机器上用带认证的反向代理转发。

### 1. 安装

Linux 服务器以 Debian/Ubuntu 为例：

```bash
sudo apt update
sudo apt install -y python3.12 python3.12-venv git
git clone https://github.com/EternalNight996/chatbot.git /opt/chatbot
cd /opt/chatbot
python3.12 -m venv .venv
. .venv/bin/activate
pip install -e .
```

Windows Server 也可以用同样方式，或直接用已发布的 `ccp.exe` sidecar。

### 2. 配置环境

创建 `/etc/chatbot.env`：

```bash
CCP_HOST=127.0.0.1
CCP_PORT=18787
CCP_DATA_DIR=/var/lib/chatbot/control-plane
CCP_DB=/var/lib/chatbot/control-plane/ccp.db
CCP_PROVIDER=external
CCP_MOCK=0
CCP_AI_ENABLED=1
CCP_MEMORY_ETERNAL=0
CCP_DRIVER_AUTO_START=0
CCP_GATEWAY_FORCE_START=0

# 已有 OneBot 时填写；没有可留空
CCP_ONEBOT_URL=http://127.0.0.1:3010
CCP_ONEBOT_TOKEN=change-me

# 使用个人微信时才需要；Linux 机器通常指向 Windows Bridge
# CCP_WECHAT_BRIDGE_DIR=/opt/wechatauto_bridge
```

```bash
sudo mkdir -p /var/lib/chatbot/control-plane
sudo chown -R "$USER":"$USER" /var/lib/chatbot
```

### 3. 启动

```bash
set -a
. /etc/chatbot.env
set +a
ccp --host 127.0.0.1 --port 18787 --db "$CCP_DB"
```

访问：

```text
http://127.0.0.1:18787/
```

### 4. systemd

`/etc/systemd/system/chatbot.service`：

```ini
[Unit]
Description=Chatbot Control Plane
After=network.target

[Service]
Type=simple
User=chatbot
WorkingDirectory=/opt/chatbot
EnvironmentFile=/etc/chatbot.env
ExecStart=/opt/chatbot/.venv/bin/ccp --host 127.0.0.1 --port 18787 --db /var/lib/chatbot/control-plane/ccp.db
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now chatbot
sudo systemctl status chatbot
```

### 5. 访问方式

**推荐：SSH 隧道**

```bash
ssh -N -L 18787:127.0.0.1:18787 user@server
```

本机打开：

```text
http://127.0.0.1:18787/
```

**反向代理**

在同一台服务器上用 Caddy/Nginx 监听 443，反代到 `127.0.0.1:18787`，并加 Basic Auth / SSO。

Caddy 示例：

```caddyfile
chatbot.example.com {
    encode zstd gzip
    basic_auth {
        admin $2a$14$REPLACE_WITH_CADDY_HASH
    }
    reverse_proxy 127.0.0.1:18787
}
```

不要直接把 18787 暴露到公网；控制面没有内置用户认证，安全边界是回环 + 你的反向代理认证。

### 6. 数据与备份

需要备份：

```text
control-plane/ccp.db
control-plane/channel.db
control-plane/ai.json
control-plane/credential.key
control-plane/wechat-instances/
control-plane/media/
```

示例：

```bash
tar czf chatbot-backup-$(date +%F).tgz -C /var/lib/chatbot control-plane
```

### 7. 协议进程不在 Web 服务里

控制面只负责管理、会话、记忆和调度。

- **个人 QQ**：需要外部 OneBot / SnowCat 实例，填 `CCP_ONEBOT_URL`。
- **个人微信**：`wechatauto` 依赖 Windows 桌面微信和 UIA，服务器本身通常跑不了；在 Windows 机器运行 Bridge，再通过隧道或内网地址接入。
- **memory-eternal**：独立进程，按需设置 `CCP_MEMORY_ETERNAL=1` 和对应 URL。

### 8. 常见问题

```text
403 loopback_only
```

说明请求没有经过本机回环。使用 SSH 隧道，或让反向代理与 ccp 在同一台机器上并代理到 127.0.0.1。

```text
页面能开，写操作失败
```

检查反向代理是否传了正确的请求头、是否启用了 WebSocket Upgrade，以及是否被 Basic Auth 拦截了 /api 请求。


## 架构

```text
Tauri 桌面 UI
      │  HTTP / WebSocket
      ▼
Chatbot 控制面 (Python / FastAPI) ── SQLite
      │                 │
      │                 ├─ memory-eternal 独立进程
      │                 ├─ MCP 渠道中台
      │                 └─ 渠道调度 / 任务 / 审批 / 审计
      ▼
OneBot / SnowCat 便携 QQ 实例
```

## 开发

要求：Windows 10/11、Python 3.12、Node.js 20+、pnpm、Rust（Tauri 2）。

```powershell
# 控制面
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest -q

# 桌面端
cd desktop
pnpm install
pnpm tauri dev
```

构建安装包：

```powershell
# 先在仓库根目录构建 sidecar 并准备资源
powershell -NoProfile -ExecutionPolicy Bypass -File desktop\scripts\build-sidecar.ps1
cd desktop
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1
```

## 文档

- [多平台聚合分发设计](docs/design/MULTIPLATFORM-DISTRIBUTION.md)
- [渠道中台 PRD](docs/design/v1.5.0-channel/PRD-v1.5.0-channel.md)
- [渠道 MCP 工具契约](docs/design/v1.5.0-channel/mcp-tools-v1.5.0.json)
- [抖音接入调研](docs/design/douyin/DOUYIN-INTEGRATION-RESEARCH.md)
- [抖音 GitHub 生态](docs/design/douyin/GITHUB-LANDSCAPE.md)
- [个人微信接入方案对比](docs/design/wechat/COMPARISON.md)
- [个人微信接入开发计划](docs/design/wechat/PLAN.md)
- [历史 staging 说明](docs/STAGING.md)

## 说明

- 本项目不是腾讯/抖音官方产品；QQ、抖音等平台的使用需遵守对应平台规则。
- 机器人登录、消息发送、渠道发布与评论均可能触发平台风控；请只操作自己有权管理的账号。
- 当前稳定版为 **v1.9.0**；正式版发布需业主批准，测试版见 Releases 的 pre-release。
