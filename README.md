<p align="center">
  <img src="docs/assets/logo.png" width="96" height="96" alt="Chatbot icon" />
</p>

<h1 align="center">Chatbot</h1>

<p align="center">
  本地优先的多机器人 QQ 控制台 · 对话 · 记忆 · 渠道调度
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

**Chatbot** 把多个 QQ 机器人、AI 对话、长期记忆和渠道任务放进一个 Windows 桌面控制台。它不依赖云端账号体系，机器人实例、聊天数据、记忆库和素材都优先留在本机；需要接外部模型或开放平台时，再由你显式配置。

当前稳定版：**[v1.9.0](https://github.com/EternalNight996/chatbot/releases/tag/v1.9.0)** · 历史测试版见 Releases。

## 它解决什么

| 问题 | Chatbot 的做法 |
|---|---|
| 多个 QQ 机器人来回切 | 一个面板管理多个机器人/多个 SnowCat 便携实例，端口、WebUI、OneBot 分开 |
| AI 聊天上下文散落 | 对话、防撤回、人设、值班和回复策略集中在控制面 |
| AI 记不住长期信息 | 内置 memory-eternal 本地记忆库，写入后可在面板审阅 |
| 装依赖反复从零下载 | 分片缓存 + Range 续传 + 单片重试，关闭/重开继续下载 |
| 多平台发布/评论没有统一入口 | 渠道调度框架：任务、审批、执行、回读，先本地后开放平台 |

## 功能

### 多机器人 QQ

- OneBot / SnowCat 便携 QQ 实例，支持多实例端口隔离。
- 机器人绑定、启动/停止、WebUI 与登录态检查。
- 对话列表、实时消息、防撤回、手动发送。
- 每个机器人独立的人设、回复策略和运行配置。

### AI 对话

- 外部模型 API 配置，支持不同模型路由。
- 人设、值班角色、主动回复、群聊/私聊策略。
- 回复前可做内容检查；渠道写操作走审批与回读。

### memory-eternal 长期记忆

- 优先复用本机共享 memory-eternal（`127.0.0.1:7999`、`~/.dsh/memory-vault`、`memory-eternal.db`）；不存在时才安装共享 runtime。
- memory-eternal **0.60.0** 共享运行时，一次安装，Chatbot 与其他项目共用，不依赖全局 Node。
- 本地 SQLite / Markdown vault；自动沉淀 + 人工审核。
- 记忆库页面、卡片检索、核心记忆与待审卡。
- 升级时识别旧版本，避免“装过就算最新”的假 ready。

### 渠道调度（实验）

- 任务编排、人工审批、幂等键、失败回读，先保证可审计再谈自动化。
- 抖音 / 小红书 / 微信的适配按官方接口能力逐步接入。
- 抖音真实发布、评论、私信需要开放平台应用与 scope；研究记录见 [抖音接入调研](docs/design/douyin/DOUYIN-INTEGRATION-RESEARCH.md)。
- 提供 MCP 渠道中台接口，便于 Mengbot 等 Agent 以任务方式调用。

### 本地优先与可安装

- Tauri 2 + Rust 桌面壳，Python 控制面 sidecar。
- Windows 安装包，用户数据在本地 AppData；升级保留数据。
- 依赖下载器、sidecar 和桌面端打包在 [desktop](desktop) 下。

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
- [历史 staging 说明](docs/STAGING.md)

## 说明

- 本项目不是腾讯/抖音官方产品；QQ、抖音等平台的使用需遵守对应平台规则。
- 机器人登录、消息发送、渠道发布与评论均可能触发平台风控；请只操作自己有权管理的账号。
- 当前稳定版为 **v1.9.0**；正式版发布需业主批准，测试版见 Releases 的 pre-release。
