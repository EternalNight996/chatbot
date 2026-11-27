# RC2 控制台 UI 合并报告（生产基线 + 法律门禁 + 调度台）

> 时间：2026-11-25 19:45（UTC+8）
> 执行：阿构（客户端与发版）
> 范围：只改 `D:\Chatbot\staging\src\ccp\web\index.html`；生产 `D:\Chatbot\app`、8787 零改动；未打包、未提交。

## 结论

**staging 首页已换成生产 4,491 行基线；8788 实测时 10 个平台卡、首次法律门禁、左侧“调度台”入口全部通过，title/meta 为 1.5.0。新页 4,757 行（生产基线 + 法律门禁约 266 行），diff 见附件。**

- **平台卡更正**：生产是 **10 个**，不是 8 个。ready 4 个：QQ 个人号、QQ 官方、Telegram、Discord；规划中 6 个：企业微信、飞书、微信、抖音、小红书、快手。`platformTileHTML` 对 `!p.ready` 输出 `disabled aria-disabled="true"`，6 个规划中卡片不可点。
- **右侧预览块保留**：`nb-layout` 的 380px 侧栏、`nbPreviewHost`、账号预览、群里这样出现、试说一句都在；没有退化成协议下拉。
- 旧 staging 页（图1，只有“个人 QQ / 官方 QQ”协议下拉）已备份，不再作为基线。

- 旧 staging 页（2,526 行）已备份，不再作为基线。
- 生产页 PLATFORMS 实际是 **10 条**（QQ 个人/官方、企微、飞书、微信、抖音、小红书、快手、Telegram、Discord），不是 8 条；你列的 8 个平台都在，额外保留 QQ 官方与快手。
- 8788 的 `/channel/dispatch` 已由阿拓挂载（`app.py` 第 523 行），入口实测可进“调度台 · CCP Channel”。

## 一、基线对比

| 项 | 值 |
|---|---|
| 生产基线 | `D:\Chatbot\app\src\ccp\web\index.html`，397,607 B，mtime 2026-11-24 19:11；按字节整文件复制。行数按工具显示 4,491（`Get-Content`）/4,507（`ReadAllLines`），任务书写 4,492；内容与图2一致 |
| 旧 staging | 2,526 行，243,908 B（已备份） |
| 合并后 | 4,757 行，415,449 B |
| 平台数 | PLATFORMS 10 条；新建机器人弹窗 10 张 `.plat-card`；ready 4 / 规划中 6 |
| 右侧预览 | `nb-layout` 380px 侧栏；`nbPreviewHost`；账号预览 / 群里这样出现 / 试说一句 |
| title / meta | `Chatbot 指挥台 · v1.5.0 UI` / `app-version=1.5.0` |
| 侧栏 / About | `rail-ver` 与 `UI v1.5.0` 已统一 |

备份：`desktop\build-artifacts\index-staging-20261125-rc2-baseline.html`；证据副本 `RC2-UI\pre-rc2-staging-index.html`。

## 二、移植内容

| 块 | 来源 | 落点 |
|---|---|---|
| 法律门禁 CSS | 旧 staging `legal first-run gate` 块 | 生产 `</style>` 前 |
| 法律门禁 DOM | `#legalGate` + `#legalBlocked` | 生产 `#app` 之后 |
| 法律常量 | `LEGAL_VERSION` / `LEGAL_KEY` / `LEGAL_APP_VERSION` / `LEGAL_BODY` | 内联脚本错误监听之后 |
| 法律逻辑 | `legalRecord/Show/Dismiss/Accept/Reject/Bind`、焦点陷阱 | `applyLive()` 启动段之前 |
| 启动顺序 | `legalBind(); legalRecord()? bootApp(): legalShow()` | 原启动段替换 |
| 调度台入口 | 自定义 `a.nav-item` → `/channel/dispatch` | `railHTML` 的“指挥”组 |
| 版本 | title、meta、rail、About | 全部 1.5.0 |

保留：`LEGAL_VERSION=2026-11-24-v1`、勾选 + 姓名≥2、同意前不请求 `/api`、拒绝显示阻断页。

> 导航片段：`docs/ops/console-nav-snippet.md` 的 4,492 行页落位与当前 L2555 逐字一致；页面只有 1 个 `href="/channel/dispatch"`，无重复插入。≤1366px 走图标栏（`aria-label`/`title`），宽屏显示“调度台”文字。

## 三、8788 实测

| 项 | 结果 | 证据 |
|---|---|---|
| 首次门禁 | 出现“法律声明与使用承诺”，勾选后姓名输入可用 | `01-legal-gate.png` |
| 签署进入 | 填 `Agou RC2` 后进入“总览 · Chatbot 指挥台” | `02-console.png` |
| 新建机器人 | 弹窗标题“接入平台 10 个”；10 张平台卡；ready 4（QQ 个人/官方、Telegram、Discord）可点；规划中 6（企微/飞书/微信/抖音/小红书/快手）带 `disabled aria-disabled=true` | `03-newbot-platforms.png` |
| 右侧预览 | “账号预览 + 群里会这样出现 + 试说一句”保留；`nbPreviewHost` 存在 | `03-newbot-platforms.png` |
| DOM 断言 | `count=10`；enabled 4=`personal/official/telegram/discord`；disabled 6=`wecom/feishu/wechat/douyin/xhs/kuaishou`；点 Telegram 表单切到 Bot Token | `platform-assert.json` / `05-platforms-assert.png` |
| 调度台 | 点击左侧“调度台” → `/channel/dispatch#/dispatch`，标题“调度台 · CCP Channel”，任务看板 20 条、每卡 12 组字段 | `04-dispatch.png` |

浏览器实测脚本：清 localStorage → reload 触发首次门禁 → 勾选/签署 → 新建机器人计数 → 调度台跳转。页面交互未见异常；未单独断言 `window.__uiErrors` 为空。

## 四、边界与未验证

- 生产 `D:\Chatbot\app`、8787 未碰；本轮只改 staging 一个 HTML。
- 8788 测试时是阿拓正在跑的 staging 实例（commit `aebcf4b` + 未提交改动），我没有重启它；测试结束后该进程已停（不是我停的）。新 HTML 已就位，重启 8788 即加载。
- 未提交、未打包；rc.2 等阿策验收后再打。
- 8788 页面“当前生产”仍会显示 `v1.5.0-rc.1-1-gaebcf4b-dirty`，这是 staging 运行树的状态，不是 UI 版本错误。
- 拒绝阻断页未单独截图；逻辑沿用旧 staging 门禁。
- NSIS 安装验证仍受构建机会话/TEMP 限制，rc.2 打包时另找正常桌面/CI。

## 五、证据

`docs\evidence\v1.5.0\RC2-UI\`

- `01-legal-gate.png` / `02-console.png` / `03-newbot-platforms.png` / `04-dispatch.png` / `05-platforms-assert.png`
- `platform-assert.json`（10 卡、4 enabled、6 disabled、预览块、Telegram 可点）
- `index-staging-to-prod.diff`（2,431 insertions / 199 deletions）
- `diff-stat.txt`
- `pre-rc2-staging-index.html`（旧页备份）
