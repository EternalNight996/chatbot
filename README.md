# 💬 Chatbot —— 一个总控台，管住你所有平台的机器人
<p align="center"><img src="docs/dashboard.png" width="100%" alt="Chatbot 控制台总览"></p>
<p align="center">
  <img src="https://img.shields.io/github/v/release/EternalNight996/chatbot?style=flat" alt="release" />
  <img src="https://img.shields.io/badge/tests-639%20passed-brightgreen" alt="tests" />
  <img src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-blue" alt="platform" />
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="license" />
</p>
**简体中文（默认）**
不是又一个「套壳聊天框」，而是一台把 QQ、飞书、企业微信、公众号、Telegram、Discord 收进同一块面板的**机器人总控台**：桌面端装完即用，账号、人设、群授权、限流、模型、日志、效果看板全在一处。
## ✨ 它跟别的机器人框架不一样
| 常见做法 | 这里怎么做 |
|---|---|
| 一个平台一套代码、一套配置 | **一个控制面 + 多驱动**，10 个平台共用同一张「渠道接入」页 |
| 拉群就能用，出事才知道 | **按群授权、按机器人绑定**：申请 → 审批 → 生效 → 限额 → 撤销，全链路留痕 |
| 改配置全局生效，一改全乱 | **单机器人配置覆盖**：revision + diff，冲突返回 409，字节一致回滚 |
| 一眼机器味的固定话术 | **拟人人设**：proactive / on_ask / minimal 三档，禁语库 + 20 样本去重 |
| 只有界面、没有接口 | **MCP 81 工具 + HTTP API** 全开放，你自己的 Agent 也能开这台机器 |
| 日志靠翻文件 | **系统日志顶级入口**：3 秒自动刷新、级别筛选、暂停与清空 |
## 🖥 看一眼界面
| 控制台总览 | QQ 实时会话 |
|---|---|
| ![控制台](docs/dashboard.png) | ![QQ 会话](docs/qq-live.png) |
| 机器人档案 | MCP 宿主 |
|---|---|
| ![机器人](docs/bot-sheet.png) | ![MCP](docs/mcp-host-harness.png) |
<p align="center"><img src="docs/dashboard-drawer.png" width="86%" alt="抽屉详情"></p>
## 🚀 快速开始
### 方式一：装安装包（推荐）
到 [Releases](https://github.com/EternalNight996/chatbot/releases/latest) 下载，双击安装：
| 安装包 | 用途 |
|---|---|
| `Chatbot_x.y.z_x64-setup.exe` | Windows 安装版（NSIS），绝大多数人选这个 |
| `Chatbot_x.y.z_x64_en-US.msi` | 企业批量部署（perMachine，写 HKLM 卸载项） |
| `chatbot-desktop_x.y.z.exe` | 单文件免安装，拷到任意目录双击即用，适合放 U 盘 |
> 数据默认落在 `%APPDATA%\\Chatbot\\data`，覆盖升级不丢配置。
### 方式二：从源码跑
```powershell
git clone https://github.com/EternalNight996/chatbot.git
cd chatbot
pip install -r requirements-channels.txt
powershell -NoProfile -ExecutionPolicy Bypass -File .\\run.ps1
```
控制面起来后打开 `http://127.0.0.1:8788`。要接 QQ，先在本机跑一个 OneBot v11 实现（SnowLuma / NapCat 等），再把它的反向 WebSocket 指向控制面提示的地址。
## 🔌 平台支持
| 平台 | 接入方式 | 状态 |
|---|---|---|
| QQ 个人号 | OneBot v11 反向 WebSocket | ✅ 已接 |
| QQ 官方机器人 | 官方开放平台，AppID + Token | ✅ 已接 |
| 企业微信 | 自建应用 + 回调 | ✅ 已接 |
| 飞书 | 自建应用长连接（lark-channel-sdk 1.4.0） | ✅ 已接 |
| 微信公众号 | 服务器配置 + 回调 | ✅ 已接 |
| Telegram | Bot Token + Webhook | ✅ 已接 |
| Discord | Bot Token（discord.py 2.7.1） | ✅ 已接 |
| 微信个人号 | 平台无合规开放接口 | ⛔ 不支持 |
| 抖音 / 小红书 / 快手 | 平台未开放机器人 API | 🚧 待平台开放 |
> 以应用内「渠道接入」页为准：每个平台显示 **未接 / 已接 / 待审核 / 不支持** 四态，不可用的会写清原因和替代路径，不只画个灰按钮。
## 🛡 群授权与合规
拉很多群的人最怕的不是不会配，是配完不知道谁在什么时候改了什么。所以这里把授权做成了流程，不是开关：
- **按群 × 按机器人** 唯一绑定，重复登记直接 409
- **审批流**：申请（pending）→ 登记群规 → 审批（active）→ 可撤销 / 可过期 / 可换绑
- **限额落库**：每群每小时 / 每天回复上限，超限在回复链路就地拦截，不是事后统计
- **事件留痕**：授权事件记 from/to，换绑记 from_bot/to_bot
- **合规前置**：群规先于首次回复、不入群私聊、招聘话术限频、官方入口与投诉审计
## 🧠 多模型与拟人
- **模型分层**：按任务档位选模型，便宜活给便宜模型，主对话给你的主力模型
- **单机器人覆盖**：模型、限流、字数可按机器人单独设，运行时生效，不用重启
- **拟人人设**：`bots.persona` 是唯一生效源；三档表达强度 + 禁语库 + 预览与历史，改完先看效果再上线
## 🧩 开发者接口
| 接口 | 说明 | 文档 |
|---|---|---|
| MCP | 81 个工具，stdio / HTTP 双形态，可直接挂到 Claude Code、Codex、Cursor 等宿主 | [docs/03-MCP接口契约.md](docs/03-MCP接口契约.md) · [docs/12-MCP-契约.md](docs/12-MCP-契约.md) |
| HTTP API | 控制面全部能力对外暴露，含群授权、配置、日志、看板 | [docs/19-底层接口.md](docs/19-底层接口.md) |
| 驱动适配 | 想加新平台，只实现驱动接口即可，控制面不用动 | [docs/10-内置驱动.md](docs/10-内置驱动.md) |
## 🏗 架构
```mermaid
flowchart LR
U[操作者] --> D[Tauri 桌面端]
D --> C[FastAPI 控制面 :8788]
C --> DB[(SQLite 本地库)]
C --> AD[渠道适配层]
AD --> QQ[QQ 个人号 / OneBot]
AD --> QO[QQ 官方机器人]
AD --> WX[企微 / 公众号]
AD --> FS[飞书]
AD --> TG[Telegram]
AD --> DC[Discord]
C --> LLM[多模型分层]
C --> MCP[MCP 81 工具 + HTTP API]
```
## ✅ 质量与验收
| 项 | 结果 |
|---|---|
| 单元 + 集成（pytest） | **639 passed / 18 skipped** |
| 渠道专项 | 149 passed |
| 隔离环境 smoke | 14 / 14 |
| 发版闸门 | pytest 全绿 + smoke 14/14 + 验收报告 + 终验，四项缺一不发 |
## 🗺 路线图
- [x] **v1.6.0** 群授权 + 单机器人配置 + 拟人人设 + 合规基础
- [x] **v1.7.0** 渠道全接入：10 平台四态、5 家真适配器动态表单、测试连接四态、回调地址一键复制
- [ ] **v1.8.0** 记忆面板内嵌（对接 memory-eternal）+ SSO 与操作审计
- [ ] **v1.9.0** 群运营效果看板 2.0
## ❓ 常见问题
**会不会被封号？**
只用平台官方开放接口。QQ 个人号需要你自己跑 OneBot 实现，风控取决于那个实现，跟本项目无关。
**数据会上传吗？**
全部落在本机 SQLite。模型调用只把当前这段对话发给你自己配置的模型服务，不经过任何中转。
**能商用吗？**
MIT，可以商用、可以改、可以闭源分发，保留版权声明即可。
**有 Mac / Linux 版吗？**
目前只发 Windows 安装包。控制面是纯 Python，其他平台可以源码跑；桌面壳按需再补。
## 👤 作者
**梦神**（[EternalNight996](https://github.com/EternalNight996)）
配套项目：[memory-eternal](https://github.com/EternalNight996/memory-eternal) —— 给 AI 装一个可信的第二大脑，本地 SQLite、先审核再入库、不可篡改审计。
## 📄 License
[MIT](LICENSE) © 2026 梦神
