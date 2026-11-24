# 🦆 Chatbot Control Plane

### 一个总控台，接管你所有的机器人

<p align="center"><img src="assets/duck-logo.png" width="104" height="104" alt="Chatbot 鸭子 logo" /></p>

<p align="center"><img src="assets/hero-v1.5.0.png" width="100%" alt="Chatbot 总控台 v1.5.0 调度台实机截图：内容审批、hash 校验、发布闸门" /></p>

<p align="center">
  <a href="https://github.com/EternalNight996/chatbot/stargazers"><img src="https://img.shields.io/github/stars/EternalNight996/chatbot?style=flat" alt="stars" /></a>
  <img src="https://img.shields.io/badge/release-v1.5.0--rc-orange" alt="release" />
  <img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="license" />
  <img src="https://img.shields.io/badge/python-3.12%2B-3776AB" alt="python" />
  <img src="https://img.shields.io/badge/platform-Windows-lightgrey" alt="platform" />
</p>

**QQ 官方 · QQ OneBot · 抖音官方 · MengBot · MCP · Tauri 桌面端**

> 你还在同时开五个后台吗？QQ 一个、抖音一个、发版一个、日志一个、人设又一个。
> **Chatbot Control Plane 把它们收进一个总控台：对话、值班、记忆、人设、审批、发版，一屏完成。**

不是又一个「接个模型就能聊天」的机器人框架，而是机器人团队的**总控台 + 审批闸门 + 长期记忆**。
给每个 bot 一张工牌、一套人设、一条班次、一份记忆，以及一条「发出去之前必须有人点头」的红线。

<p align="center"><strong>⭐ 如果这个项目帮你少开了一个后台，点个 Star 就是最大的支持</strong></p>

> ⚖️ **法律声明：本软件仅供个人学习、研究和技术交流使用，严禁用于任何违法犯罪活动。**
> 客户端首次启动会展示全文，必须勾选“我已阅读并同意”并签署姓名后才能进入；拒绝则进入阻断页、无法使用任何功能。完整条款见下方「法律声明」。

---

## 🚀 为什么值得 Star

| 痛点 | 这个项目怎么做 |
|---|---|
| **平台太多，后台太散** | 一个 Web / Tauri 总控台，五个页签：对话、值班、记忆、人设、运维 |
| **QQ 机器人接法不统一** | **官方 QQ 开放平台** + **OneBot v11** 双通道；NapCat / Lagrange / LLOneBot 都能接 |
| **发内容怕手滑** | 调度台：草稿 → 内容 hash 校验 → 指定审批人 → 发布 → 回读；发错可回滚 |
| **bot 没有长期记忆** | 人设、群事实、人物画像、记忆修订全部落 SQLite；重启不丢 |
| **多 bot 各说各话** | 多 bot 矩阵、班次/群名片、统一人设与权限，一个面板管全部 |
| **发版靠感觉** | pytest + 隔离 smoke 14/14 + 发布闸门 + 02:00–04:00 窗口 + 失败回滚 |
| **Agent 接不进来** | 内置 MCP 28 工具，Claude Code / Codex / Cursor / 任意 MCP 客户端可接 |

## 📦 支持的平台

> 状态口径：✅ 已有真实适配器；🚧 版本候选，真实账号 UAT 待授权；🧪 仅 Mock 演示；🗺 路线图。

| 平台 | 方向 | 接入方式 | 当前状态 |
|---|---|---|---|
| **QQ 官方机器人** | 消息 | QQ 开放平台 AppID / Secret，扫码绑定，多 AppID 矩阵 | ✅ 已接（v1.2.x 生产） |
| **QQ OneBot v11** | 消息 | NapCat / Lagrange / LLOneBot，HTTP + 反向 WS | ✅ 已接（v1.1.x 生产） |
| **MengBot** | 宿主 / Agent | MCP stdio + App 面板（6 个工具） | ✅ 已接 |
| **抖音官方开放平台** | 内容发布 | 图文发布 / 回读 / 评论 / 私信 / 搜索 / 用户 | 🚧 v1.5.0 候选（假适配器验收通过，真实 UAT 待授权） |
| **微信** | 消息 | Mock 演示；桥接层预留 | 🧪 仅演示 |
| **Telegram** | 消息 | Mock 演示 | 🧪 仅演示 |
| **Discord** | 消息 | Mock 演示 | 🧪 仅演示 |
| **小红书** | 内容 | 官方读 / 发 / 评论 | 🗺 v1.6.0 |
| **企业微信** | 消息 | 会话 / 客户朋友圈 | 🗺 v2.0.0 |
| **个人号 RPA** | 消息 | 设备 agent / 验证码人工流 | 🗺 v2.0.0 |

> 说明：Mock 平台用于本地演示与验收，不代表已接真实账号；抖音真实发布需要企业号授权与老板逐次 UAT。

## 🖥 实机截图

<p align="center"><img src="assets/approval-hash.png" width="100%" alt="调度台审批：内容 hash 前 6 位校验、审批 token、拒绝/要求修改" /></p>
<p align="center"><sub>▲ v1.5.0 调度台：内容 hash 校验 + 审批 token + 发布闸门（2026-11-24 实机）</sub></p>

<p align="center"><img src="assets/qq-live.png" width="100%" alt="Chatbot 总控台多平台工作台：QQ / 微信 mock 机器人、派活、实时动态" /></p>
<p align="center"><sub>▲ 多平台工作台：派活、执行记录、实时动态（v1.2 实机，UI 仍在迭代）</sub></p>

## ✨ 它能做什么

| 能力 | 你能得到 |
|---|---|
| **多 bot 矩阵** | 一个面板管理多个 QQ / OneBot bot；同 AppID 冲突返回 409，不互相顶号 |
| **统一对话** | 私聊 / 群聊 / 频道消息统一进事件流；@ 派活、暂停工作、撤回留档 |
| **值班与班次** | 四班倒、群名片、群公告、交班话术；跨班重启自动补公告 |
| **长期记忆** | 人设、群事实、人物画像、记忆修订；按 bot / 群 / 角色隔离 |
| **调度台** | 草稿 → 审批 → 发布 → 回读；内容 hash 绑定，审批 token 不写页面 |
| **发版与回滚** | pytest、隔离 smoke、tag、02:00–04:00 窗口、失败回滚上一 tag |
| **MCP 工具面** | 28 个工具：渠道、任务、审批、审计、记忆、事件，外部 Agent 可直接接 |
| **审计** | 审批、发布、回滚、状态迁移全留痕；可按 task_id / account_id 追 |
| **成本闸门（预览）** | 日预算 / 单 bot / 模型白名单 / 上下文压缩；当前只覆盖 ccp 的 QQ 出站链路 |

## ⚡ 60 秒启动

```bash
git clone https://github.com/EternalNight996/chatbot.git
cd chatbot

python -m venv .venv
.venv\Scripts\activate

pip install -e ".[dev]"
ccp --host 127.0.0.1 --port 8787
```

打开 **http://127.0.0.1:8787**，默认进入 Mock 演示数据，不需要先配任何平台账号。

接真实平台：

| 平台 | 文档 |
|---|---|
| QQ 官方机器人 | [`docs/14-官方机器人.md`](docs/14-官方机器人.md) |
| QQ OneBot v11 | [`docs/09-QQ接入.md`](docs/09-QQ接入.md) |
| MengBot（MCP / App） | [`docs/08-MengBot接入.md`](docs/08-MengBot接入.md) |
| 抖音官方 / 调度台 | [`docs/design/v1.5.0-channel/`](docs/design/v1.5.0-channel/) |

> 生产数据、`config/`、`data/`、`logs/`、`backup/` 都不进仓库；平台密钥只放环境变量或本机 `config/*.env`。

## 🏗 架构

```mermaid
flowchart LR
  UI["Web / Tauri 总控台<br/>对话 · 值班 · 记忆 · 人设 · 运维"] --> API["FastAPI 控制面<br/>REST + MCP + SSE"]
  API --> DB[("SQLite WAL<br/>bots · messages · memories · audit")]
  API --> ADP["Adapter 层"]
  ADP --> QQ["QQ 官方开放平台"]
  ADP --> OB["OneBot v11<br/>NapCat / Lagrange / LLOneBot"]
  API --> CH["渠道 / 调度台<br/>抖音官方 · 审批 · 发布 · 回滚"]
  API --> MCP["MCP 28 工具"]
  MCP --> AG["Claude Code / Codex / Cursor / 任意 MCP"]
```

三条不变量：

| 不变量 | 由什么保证 |
|---|---|
| **发布必须有人批** | 内容 hash + 审批 token + 审计事件；审批人不能是发起 bot |
| **生产数据不出本机** | SQLite 本地优先；默认只监听 `127.0.0.1`；无遥测 |
| **发版必须过闸门** | pytest + smoke 14/14 + QA 报告 + CEO 终验，四项缺一不发 |

## 🛡 安全与数据边界

- 默认只绑定 `127.0.0.1`，不对外网暴露；
- 平台密钥只从环境变量 / 本机 `config/*.env` 读取，仓库内无明文密钥；
- 审批 token 不写页面、不进截图、不进证据；
- `data/`、`config/`、`logs/`、`backup/`、`*.db` 全部 gitignore；
- 发布失败回滚上一 tag；生产目录与开发目录分离。

## 📊 项目状态

| 项 | 状态 |
|---|---|
| 生产稳定版 | **v1.2.16**（2026-11-24 16:30，PID 22776 / 8787） |
| 当前主线 | **v1.5.0-rc**（渠道 P0：抖音官方 + 调度台） |
| 验收 | **17 / 20 AC PASS**；AC-19 基线 FAIL；AC-15 / AC-18 未执行 |
| 隔离 smoke | **14 / 14 PASS** |
| pytest | 330 passed / 1 failed / 14 skipped（唯一失败为 AC-19 基线过期） |
| 发版闸门 | **未全绿，12-05 候选**；四项中仅 smoke 绿 |

> 这张表故意保留失败项：一个能被复跑的失败，比一个漂亮的“全绿”更可信。

## 🗺 路线图

| 版本 | 主题 | 状态 |
|---|---|---|
| **v1.5.0** | 抖音官方图文闭环 + 调度台审批 + 回读/回滚 | 🚧 候选 |
| **v1.6.0** | 小红书官方读 / 发 / 评论 + 互动自动回复 | 🗺 12-19 |
| **v2.0.0** | 企业微信 + RPA 设备 agent + 个人号灰度 | 🗺 01-09 |

## 🤝 贡献

- 有 bug / 想要某平台适配：直接开 Issue，附最小复现；
- 想提 PR：先跑 `pytest -q` 与 `python scripts/smoke_isolated.py --smoke`，PR 里贴命令与退出码；
- 不提交任何真实账号、token、客户聊天记录、数据库文件；
- 安全问题上私信作者，不要在公开 Issue 贴密钥。

## ⚖️ 法律声明（首次使用必读）

**本软件仅供个人学习、研究和技术交流使用，严禁用于任何违法犯罪活动。**

使用本软件即表示你承诺：

1. 不利用本软件侵犯他人隐私、骚扰、诈骗、传播违法信息，或从事其他违法犯罪活动；
2. 不利用本软件未经授权操作他人账号、绕过平台风控、批量注册/养号、刷量、倒卖账号或侵犯知识产权；
3. 遵守《中华人民共和国网络安全法》《数据安全法》《个人信息保护法》及所在地法律法规，以及 QQ、微信、抖音等平台的服务协议；
4. 因使用本软件产生的一切法律责任由使用者自行承担；作者不提供任何合法性担保，不承担连带责任；
5. 继续使用即表示你已阅读、理解并同意上述条款。

**客户端首次启动门禁**：首次打开客户端时，必须阅读完整条款、勾选「我已阅读并同意」并签署姓名，确认后才能进入；拒绝则停留在阻断页，业务功能不可用。确认记录保存在本机，条款版本升级后会重新确认。

> 本文不构成法律意见；正式发布前建议由法务复核，并按实际运营地区调整。

**许可边界**：代码按 **Apache-2.0** 授权，Apache-2.0 **允许商业使用**；上面的“仅供学习研究”是本项目的定位与安全提示，不构成对 Apache-2.0 许可的额外限制。“严禁违法犯罪”是法律底线，与许可证无关。

## 📄 License

**Apache License 2.0** —— 可商用、可修改、可分发、可私有化部署；保留版权声明与许可文本即可。

完整文本见 [`LICENSE`](LICENSE)。

> 说明：Apache-2.0 是 OSI 认可的开源许可，允许商业使用；保留版权声明与许可文本即可。

## ⭐ 最后

如果这个项目帮你：

- 少开了一个后台；
- 少了一次“发错内容”的事故；
- 少了一次“bot 失忆”的重启；

**点一个 Star，让更多做机器人的人少走弯路。**

<p align="center"><a href="https://github.com/EternalNight996/chatbot/stargazers"><img src="https://img.shields.io/github/stars/EternalNight996/chatbot?style=social" alt="Star this repo" /></a></p>
