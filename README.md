# 🤖 Chatbot 总控台 · QQ 机器人统一调度台

<p align="center"><img src="docs/assets/logo.png" width="96" height="96" alt="Chatbot logo" /></p>

<p align="center"><img src="docs/assets/shot-main.png" width="100%" alt="Chatbot 对话窗口：选择模型、策略与角色" /></p>

<p align="center">
  <a href="https://github.com/EternalNight996/chatbot/releases"><img src="https://img.shields.io/github/v/release/EternalNight996/chatbot?style=flat" alt="release" /></a>
  <img src="https://img.shields.io/github/stars/EternalNight996/chatbot?style=flat" alt="stars" />
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11-0ea5e9" alt="platform" />
  <img src="https://img.shields.io/badge/MCP-81%20tools-8b5cf6" alt="mcp" />
  <img src="https://img.shields.io/badge/license-MIT-22c55e" alt="license" />
</p>

<p align="center"><b>装好就能用：扫码登录 → 选模型 → 选策略 → 选角色，机器人自己值班。</b></p>

---

## ✨ 它是什么

Chatbot 是一个 **Windows 桌面 + 本地服务** 的 QQ 机器人总控台：

- 内置「驱动」（SnowLuma / OneBot v11），**不用另装协议端**
- 一个界面管：账号、模型、策略、角色、公告、数据
- 对外暴露 **MCP（81 个工具）** 与 **HTTP API（67 个操作）**，方便 Agent / 团队接管

> 模型、策略、角色三层分离：模型决定“用哪个脑子”，策略决定“什么时候说话”，角色决定“以什么身份说”。

---

## 🚀 快速开始

1. 安装 [最新版安装包](https://github.com/EternalNight996/chatbot/releases/latest)（Chatbot_x.x.x_x64-setup.exe）
2. 打开 Chatbot → **新建机器人** → 扫码登录 QQ
3. 设置 → **AI 模型**：选 DeepSeek / Kimi / 千问 / 腾讯混元 / 本地 Ollama，填 Key（内置模型无需 Key）
4. 设置 → **对话策略**：选「被动 @ 回复」或「主动答疑」
5. 设置 → **角色与值班**：一键套用「管家」或「值班客服」
6. 对话窗口底部：直接切换**模型**、**被动/主动策略**

保存即生效，不用重启。

---

## 🧠 模型分层

| 类别 | 判定 | 密钥 |
|---|---|---|
| **内置 / 本地** | Ollama、127.0.0.1、localhost | 无需 |
| **外部** | DeepSeek / Kimi / 千问 / 腾讯 / Claude / OpenAI / TeamRouter | 按厂商存，卡片显示 sk-d****2280 |

- 密钥按厂商分开存，切换不覆盖
- 掩码只读、不可复制，点一下才能换
- 每次回复可核验真实模型：response_model + response_id

<details>
<summary>模型调用回执示例</summary>

    {
      "provider": "deepseek",
      "base": "https://api.deepseek.com",
      "request_model": "deepseek-v4-pro",
      "response_model": "deepseek-v4-pro",
      "response_id": "8a3e1bee-69f7-4000-90c1-ef731f606ebc"
    }

</details>

---

## 🎛 对话策略

![对话策略](docs/assets/shot-strategy.png)

| 策略 | 触发 | 频率 |
|---|---|---|
| 静默 | 不回复 | — |
| 被动 @ 回复 | 仅 @ 或私聊 | 冷却 8s |
| 全量回复 | 任何消息 | 冷却 8s |
| 主动答疑 | 判定为提问且置信度够 | 5/小时，30/天，8–23 点 |
| 值班活跃 | 低概率接话（5%） | 3/小时，20/天 |

主动答疑的判定链：疑问句 → 是否 @ 了别人（不抢答）→ 频率/时段 → 才回复。

---

## 🧑‍💼 角色与值班

| 角色 | 职责 | 被动 | 主动 | 值班 |
|---|---|---|---|---|
| **管家** | 公告、规则提醒、定期发布 | 仅 @ | 关闭 | 9–22 |
| **值班客服** | 答疑、排查、活跃气氛 | @ 必回 | 主动答疑 | 9–23 |

- 一键套用：人设 + 策略 + 值班时段一起换
- 管家支持 **定时公告**（每天 HH:MM，目标会话可多选）
- 非值班时段：主动策略自动静默

<p align="center"><img src="docs/assets/shot-insights.png" width="100%" alt="效果看板" /></p>

---

## 🔌 内置驱动

- 驱动随安装包内置（SnowLuma + OneBot v11），**点「一键安装并启动」即可**
- 自动注入、自动重连、固定 5099 管理端口
- 同一时间只服务**绑定账号**，不抢端口
- 卸载只删本机副本，不动安装包

---

## 🧰 MCP / API

| 能力 | 入口 |
|---|---|
| MCP（81 工具） | POST http://127.0.0.1:8787/mcp |
| OpenAPI | GET /openapi.json 、 GET /docs |
| 鉴权 | CCP_MCP_TOKEN → Authorization: Bearer … |
| 审计 | data/mcp_audit.log |

工具覆盖：员工/事件/指令/防撤回、模型与密钥、策略、角色、公告、看板、驱动生命周期、**OneBot 全量透传**（onebot_call 可调任意 v11 action）。

---

## 🗂 目录

    chatbot/
    ├─ desktop/        Tauri 桌面端（托盘、自启、安装包）
    ├─ src/ccp/        控制面（FastAPI + SQLite + MCP）
    ├─ docs/           设计文档、接口契约、交接说明
    └─ schema/         事件与配置 schema

---

## 🏷 仓库建议（Description / Topics）

**Description**

> 面向 QQ 的机器人总控台：内置 OneBot 驱动、多模型分层、对话策略、管家/客服角色、定时公告、效果看板，开放 MCP 81 工具与 HTTP API。

**Topics**

qq-bot · onebot · snowluma · mcp · ai-agent · deepseek · kimi · qwen · tauri · windows · fastapi · sqlite · chatbot · automation

---

## 🧾 变更记录

见 [CHANGELOG.md](CHANGELOG.md)。

## 📄 License

MIT

---

## 🙏 上游与致谢

- [OneBot v11](https://github.com/botuniverse/onebot-11) —— 协议标准
- [SnowLuma](https://github.com/SnowLuma/SnowLuma) —— QQ NT 协议驱动
- [DeepSeek Harness](https://github.com/deepseek-ai) —— Agent 运行时与 MCP 接入范式
- [memory-eternal](https://github.com/EternalNight996/memory-eternal) —— README 结构与发布流程参考
- [Tauri](https://tauri.app/) / [FastAPI](https://fastapi.tiangolo.com/) / [MCP](https://modelcontextprotocol.io/) —— 桌面、服务与工具协议
- 所有国内模型厂商：DeepSeek、Moonshot、阿里云百炼、腾讯混元

<p align="center"><sub>Built with ❤️ for 群聊里的那些重复问题</sub></p>
