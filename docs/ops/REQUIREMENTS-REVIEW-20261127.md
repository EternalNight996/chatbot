# 客户端「终端」入口清单 + 35 项 B/C/D 复核

- 日期：2026-11-27 00:5x（Asia/Shanghai）
- 复核人：阿构（客户端与发版）
- 交付基线：`release/v1.6.0` / `ca6585b9492a45e74dca0788ea43330168dcbb3d`，本地 annotated tag `v1.6.0`
- 对照基线：`D:\Chatbot\staging` HEAD `41f53dbe3e24fd6b07c0df2c452408954a758672`（11-25 的 35 项表基线，14:40 已决定重定基线）
- 边界：未改任何代码；`D:\Chatbot\app` 未动；8787 未重启；未 push；未安装/替换生产

## 0. 结论（三句话）

1. **客户端没有可点击的「终端」页面/菜单/路由/快捷键**。老板看到的黑色窗口是桌面主程序被编成 Windows Console 子系统（PE Subsystem=3/CUI）后由系统分配的控制台窗口；根因是 `desktop/src-tauri/src/main.rs` 缺 `windows_subsystem = "windows"`。1.5.0 的已安装 exe 是 GUI(2)，1.2.16 与 1.6.0 是 CUI(3)。
2. **B/C 18 项里没有一项达到「真实可用」**：B 组 3 项骨架、5 项未开始；C 组 3 项骨架、7 项未开始。v1.6.0 里没有假适配器，因为连假适配器都没有——只有注册表/表单和空路由。
3. **C 组 10 项在旧 staging 线上有代码，但没迁到 v1.6.0**：旧线 `ccp/channel` 有完整调度台/任务引擎，但平台侧是 `fake.py` 假适配器；重定基线后这些代码不在安装包里。老板说“很多后续说的需求都没有做”是事实。

## 1. 客户端「终端」入口

### 1.1 逐项清单

| 候选入口 | 位置/证据 | 点击/启动后是什么 | 内部依赖 | 判定 |
|---|---|---|---|---|
| 设置页 | `src/ccp/web/index.html` 设置页；全文件搜 `终端/terminal/xterm/pty` 0 命中 | 无入口 | 无 | 不存在 |
| 侧栏/导航/路由 | `index.html` 的 hash 路由；`api/app.py:574-603` 只挂 `/`、`/app`、`/host`、`/v160-admin`、`/static`、`/mcp` | 无 `/terminal`、`/console`、`/shell` | 无 | 不存在 |
| 标题栏/菜单 | `index.html` 标题栏只有面包屑/状态/层级标注；无应用菜单 | 无 | 无 | 不存在 |
| 托盘菜单 | `desktop/src-tauri/src/main.rs:210-220` | 只有 4 项：显示主界面 / 开机自启 / 检查更新 / 退出 | 无 | 无终端项 |
| 全局快捷键 | `Cargo.toml` 未引入 `tauri-plugin-global-shortcut`；`main.rs` 未注册快捷键 | 无 | 无 | 不存在 |
| HTTP 接口 | `src/ccp/api/routes.py` 全部 `@router` 列表；无 terminal/console/shell/exec | 无 | 无 | 不存在 |
| `/api/dev/tool`（易误认） | `routes.py:1514-1542`，docstring 明确 “local MCP Apps host harness (not for production)” | 只转发 6 个白名单控制工具（control_employees/commands/dispatch/set_work/recall、observe_query_events），不能执行系统命令 | 无 shell | 不是终端 |
| 发版页 | `index.html:2731-2735` | 表单 + tag + 确认词；没有日志 tail，也没有可输入终端 | 无 | 不是终端 |
| **OS 控制台窗口** | 1.6.0 发布时 `desktop/src-tauri/src/main.rs` 第 1-10 行无 `windows_subsystem` 属性（00:41 已被另一路改动，见 1.5）；`chatbot-desktop.exe` PE Subsystem=3 | 双击后出现黑色控制台窗口（标题为 exe 路径），无任何 UI 元素 | 无；sidecar 由 `CREATE_NO_WINDOW` 隐藏（`main.rs:16,21,113-123`） | **这就是老板说的“终端”** |

### 1.2 PE 读数（证据）

| 文件 | 版本 | PE Subsystem | 含义 |
|---|---|---:|---|
| `C:\Program Files\Chatbot\chatbot-desktop.exe` | 1.5.0 | 2 | GUI，无控制台 |
| `C:\Users\Administrator\AppData\Local\Chatbot\chatbot-desktop.exe` | 1.2.16 | 3 | CUI，有控制台 |
| `D:\Chatbot\app\desktop\src-tauri\target\release\chatbot-desktop.exe` | 生产 app 构建 | 3 | CUI，有控制台 |
| `D:\Chatbot\worktrees\port-v160-ui\desktop\dist-v1.6.0\chatbot-desktop-1.6.0.exe` | 1.6.0 便携 | 3 | CUI，有控制台 |
| `D:\Chatbot\worktrees\port-v160-ui\desktop\src-tauri\target\release\chatbot-desktop.exe` | 外部改动后重编 | 2 | GUI，已带属性 |

- 复现命令：读 PE `e_lfanew + 0x5C` 的 `Subsystem` 字段；1.6.0 包为 `3`（`IMAGE_SUBSYSTEM_WINDOWS_CUI`）。
- 快捷方式：`C:\Users\Administrator\Desktop\Chatbot.lnk` → AppData 的 1.2.16 exe，`WindowStyle=1`（正常窗口），所以控制台会正常显示。
- 旁路：`desktop/ccp.spec` 的 `console=True` 使 `ccp.exe` 也是 CUI；正常由 Tauri 用 `CREATE_NO_WINDOW` 拉起，用户看不到。若有人直接双击 `ccp.exe`，会看到第二个控制台。

### 1.3 根因

`port-v160-ui` 的 `main.rs` 沿用了 1.2.x 的旧文件，缺 Tauri 模板的标准首行：

```rust
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
```

缺这行时，Rust 默认按 console 子系统链接；Windows 在 Explorer 启动时分配一个控制台窗口。1.5.0 的已安装 exe 是 GUI(2)，所以相对 1.5.0 这是可见回归；1.2.16 本身也是 CUI(3)，1.6.0 沿用了 1.2.x 的 main.rs。

### 1.4 移除方案（按“只出方案、不改代码”的要求）

1. 在 `main.rs` 的注释之后、`use` 之前加：
   ```rust
   #![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
   ```
   必须是 crate 根的内部属性，不能放到 `fn main()` 里面。
2. 版本按补丁版走（建议 `1.6.1`），重打 NSIS + MSI；sidecar 不需要改。
3. 验收：
   - 新 `chatbot-desktop.exe` 的 PE Subsystem=2；
   - 安装后的 `%LOCALAPPDATA%\Chatbot\chatbot-desktop.exe` 也是 2；
   - 在交互桌面双击，任务栏/桌面不再出现控制台窗口；
   - sidecar 仍由 `CREATE_NO_WINDOW` 隐藏，8787 正常 ready；
   - tray 四项、关闭到托盘、开机自启不受影响。
4. 可选项（不是本次必需）：把 `ccp.spec` 的 `console=True` 改 `False`，让直接双击 `ccp.exe` 也无控制台；但要先确认日志仍落文件、升级脚本第 5 步直接启动 `ccp.exe` 的行不受影响。
5. 清理遗留：开始菜单 `Chatbot.lnk` 仍指向 `F:\Desktop\验证\Chatbot-v1.6.0\install-test\chatbot-desktop.exe`（已删除），点开无反应；这是 F: 验证残留，不是终端，但应随下个安装包清掉。
6. **没有 HTTP 路由要下线**：本项目没有交互式终端接口，不需要阿拓那半边配合删路由。`/api/dev/tool` 是 MCP host harness，不是 shell，不在本次范围。

### 1.5 现场变化（重要，非我所为）

- 00:29 我进场读 `main.rs` 时**没有**该属性；00:41:01 磁盘上的 `main.rs` 被另一路改动，已加上属性并写入 “v1.6.1：发布构建必须使用 GUI 子系统…” 注释；`CHANGELOG.md` 同时被改，新增 `docs/evidence/v1.6.1/terminal-removal/`，并留下未跟踪的 `.tmp-webview2-terminal/`。
- 我只读、未改。请阿策确认这是谁在做（阿拓/陆青/其他线程），避免重复改或覆盖。
- 该路已把 `target/release/chatbot-desktop.exe` 重编为 Subsystem=2，但**三包未重打**：`dist-v1.6.0` 的 exe 仍是 3，NSIS/MSI 也未更新。
- 他们的 `launch-check.json` 记 `exited_after_3s=true`、主窗口标题为空；我在本会话启动重编 exe 也是 5 秒内退出、无主窗口。当前会话不是交互桌面，不能据此判失败，但也**不能记“已验收”**；必须在老板的桌面双击实测。

## 2. 35 项 B/C/D 复核

### 2.0 口径

- 状态四选一：**真实可用 / 骨架 / 假适配器 / 未开始**。
  - 真实可用：有真实平台/真实凭证的成功证据。
  - 骨架：有代码/接口/UI，主链路可跑，但未与真实平台联调，或关键环节缺失。
  - 假适配器：有可调用的 adapter/tool，但只返回 mock/固定值，实际不接平台（如旧 staging 的 `fake.py`）。
  - 未开始：没有平台收发实现，入口也不可用（只有公共平台卡/空 spec 不算开始）。
- **两条线的区别**：11-25 的表写在 staging `41f53db`；14:40 CEO 复核后重定基线为 `dc6b1da + 18 文件补丁`，最终 `ca6585b`。旧线的 `ccp/channel`（C 组）**没有迁到新线**；新线补了 Telegram/Discord/Feishu 适配器。下表给 v1.6.0 与旧 staging 两列，避免把旧线能力算到安装包头上。

### 2.1 B 组（8 条）

| ID | 平台 | v1.6.0 状态 | v1.6.0 证据（文件:行 / 接口） | 与 11-25 旧表的差异 |
|---|---|---|---|---|
| B-03 | 企业微信 | **未开始** | `adapters/registry.py:128-152` 有 spec 且 `available:true`；`web/index.html:1107` 卡 `ready:false`（规划中）、`:3520` 下拉 `disabled`；`api/app.py:348-359` 未注册 wecom 适配器；`services/bots.py:91` 只把 `adapter` 列落 `mock`，`transport` 仍是 `wecom`；`adapters/router.py:28-31` 按 transport 查不到 wecom → `adapter_unavailable`；全仓无 `/api/inbound` 路由 | 仍是未开始；只多了注册表 spec，功能没变 |
| B-04 | 飞书 | **骨架** | `adapters/feishu.py:1-6` 长连接实现，文件头自述“未在本机用真实租户联调”；`api/app.py:256,356,359` 构造/注册/启动；`web/index.html:1108,3520` UI 规划中禁用；`tests/test_feishu_adapter.py` 单测 | 旧表未开始；v1.6.0 后端已有完整适配器，但 UI 未开放、无真实租户联调 |
| B-05 | 微信 | **未开始** | `adapters/registry.py:154-199` 个人号/官方号两张 spec；`web/index.html:1109,3520` 禁用；`api/app.py:348-359` 无 wechat 适配器；无 `/api/inbound` | 仍是未开始；只多了两张表单 spec |
| B-06 | 抖音 | **未开始** | `adapters/registry.py:202-225` `available:true` + 表单；`web/index.html:1110,3520` 规划中禁用；`api/app.py:348-359` 无 douyin 适配器；`services/bots.py:91` 只把 `adapter` 列落 `mock`，`transport` 仍是 `douyin`；`adapters/router.py:28-31` 查不到 → `adapter_unavailable`；`services/commands.py:43` 只有 `news.publish` 文本播报，不触抖音 API | 旧表写“假适配器/只读骨架”；v1.6.0 连假适配器都没有：建号后发送直接 `adapter_unavailable`。准确说是“未开始，只有公共卡/spec”；旧 staging 才有 `fake.py` 假适配器 |
| B-07 | 小红书 | **未开始** | `adapters/registry.py:227-249`；`web/index.html:1111,3520` 禁用；无 xhs 适配器；无 `/api/inbound` | 旧表目标版本 **v1.6.0**，实际没做，是本轮最明确的承诺缺口 |
| B-08 | 快手 | **未开始** | `adapters/registry.py:251-274`；`web/index.html:1112,3520` 禁用 | 旧表未排，无变化 |
| B-09 | Telegram | **骨架** | `adapters/telegram.py:1-5,112-199` 真实长轮询（getMe/getUpdates/sendMessage）；`api/app.py:254,354,357`；`api/routes.py:589-600` 建号即 reload；`web/index.html:1113` `ready:true`；`tests/test_platform_adapters.py:21-78` | 旧表“仅 UI 表单”；v1.6.0 已有完整协议实现和单测，但**无真实 Token 端到端**，仍记骨架 |
| B-10 | Discord | **骨架** | `adapters/discord.py:1-8,25-33` Gateway v10 WebSocket + REST + intents；`api/app.py:255,355,358`；`api/routes.py:589-600`；`web/index.html:1114` `ready:true`；`tests/test_platform_adapters.py:80-131,188-220`（含 429） | 旧表“仅 UI 表单”；v1.6.0 已有完整协议实现，含 MESSAGE CONTENT 4014 降级与 429；无真实 Token 端到端，仍记骨架 |

B 组小计：真实可用 0；骨架 3（B-04/09/10）；假适配器 0；未开始 5（B-03/05/06/07/08）。

### 2.2 C 组（10 条）

| ID | 需求 | v1.6.0 状态 | v1.6.0 证据 | 旧 staging 41f53db 状态 | 旧线证据/说明 |
|---|---|---|---|---|---|
| C-01 | 总调度对话 / @派工 / 多机器人协作 | **骨架** | `api/routes.py:1471,1486` POST/GET `/commands`；`services/commands.py:16,94-162,194-305` 多目标 fan-out、6 态；`web/pop.html:379-407` 的 @派工走 `control_dispatch`，但 `/app` 是隐藏 harness（`api/app.py:580-582`，`routes.py:1516` 注明 not for production）；无真正的多机器人协作 | **骨架** | `staging/src/ccp/api/app.py:607-614` 挂 `/channel`；`channel/mcp_server.py:8,648-672` 有 `/dispatch` 页；`channel/service.py:1511-1578` 只建任务，`:1570` 注释“worker 由后续版本接管”，`_run_generic` 无调用方 |
| C-02 | 抖音评论/私信自动回复 | **未开始** | 无 douyin 适配器；`api/routes.py` 无评论/私信路由；`api/app.py:348-359` 无 douyin 注册 | **假适配器** | `channel/service.py:741-746` `douyin_reply_comment`/`douyin_send_dm`；`channel/adapters/fake.py:1` 明写“P0 假适配器：不接任何真实平台” |
| C-03 | 抖音作品分析、搜索采集 | **未开始** | v1.6.0 无 douyin 搜索/作品模块或接口 | **假适配器** | `channel/service.py:395-429` `douyin_search_works/get_work/list_comments/get_user`；`fake.py:275` `search()` 返回 `fake_work_1001` |
| C-04 | 文案、图片、聊天；视频不做 | **骨架** | 聊天/文案真实：`api/routes.py:2531` `/ai/chat`、`:433` `/preview/reply`、`services/autoreply.py`；图片生成被硬禁用：`config_fields.py:130-137,187` `image_gen` disabled；视频无实现 | **骨架** | channel 只支持 image 发布（`channel/service.py:629-668`），无图像生成；主 app 有 LLM 聊天 |
| C-05 | 抖音自动发布（图文） | **未开始** | v1.6.0 无 douyin 适配器/图片发布接口；`commands.py:43` 的 `news.publish` 只是把标题发到群聊，不是抖音 | **假适配器** | `channel/service.py:747-749` `douyin_publish` → `fake.py` 返回 `fake_work_<n>` + `https://example.invalid/fake/<n>` |
| C-06 | 微信意向客户分析/评分 | **未开始** | v1.6.0 无 wechat 适配器；无评分接口 | **骨架** | `channel/service.py:475-524` 评分算法真实（价/异议/活跃度），但 `:459,471` 数据来自 fake adapter，无真实微信 |
| C-07 | 朋友圈发布 | **未开始** | v1.6.0 无 wechat 适配器；无 Moments 接口 | **假适配器** | `channel/service.py:759` `wechat_publish_moments`；`fake.py` |
| C-08 | 小红书搜索/分析 | **未开始** | v1.6.0 无 xhs 适配器/搜索接口 | **假适配器** | `channel/service.py:431-455` `xhs_search_notes/get_note/list_comments/get_user`；`fake.py` |
| C-09 | 小红书发布/点赞/评论 | **未开始** | v1.6.0 无 xhs 适配器 | **假适配器** | `channel/service.py:750-757` `xhs_like/comment/publish`；`fake.py` |
| C-10 | MengBot 串联复杂流程（DAG/6 态/重试/审计） | **骨架** | `commands.py:120-305` 6 态（queued/dispatched/done/partial/skipped/failed）；无 DAG、无重试（仅 `:261-266` 25s timeout）；有 `command.*` 审计事件 | **骨架** | `channel/service.py:1511-1905` 任务引擎；`channel/migrate.py:95-109` `channel_task_steps` 只有 `seq`，无依赖列；`:1752` retry、`:1796` rollback、`:1843` artifacts；无 DAG；平台侧 fake |

C 组小计（按 v1.6.0）：真实可用 0；骨架 3（C-01/04/10）；假适配器 0；未开始 7（C-02/03/05/06/07/08/09）。
旧 staging 线小计：骨架 4（C-01/04/06/10）；假适配器 6（C-02/03/05/07/08/09）；未开始 0；真实可用 0。

### 2.3 D 组（5 条）

| ID | 需求 | 状态 | 证据 | 说明 |
|---|---|---|---|---|
| D-01 | rc/正式包 + annotated tag | **真实可用** | `git for-each-ref refs/tags/v1.6.0`：tag object `4a4d907` → commit `ca6585b`；三包 24,103,624 / 8,947,712 / 29,456,359 B，SHA `71C4CD60…DFD3` / `05F5D1EF…B3140` / `0F7B70CB…A816`（`docs/evidence/v1.6.0/RELEASE-REPORT.md:19-27`） | 仅本地，未 push；正式版基线成立 |
| D-02 | NSIS 14/14 | **真实可用** | `F:\Desktop\验证\Chatbot-v1.6.0\result.json`：`passed=true`、core 15/15、extras 2/2、`errors=[]`；install exit 0、193 files / 60,099,922 B、FileVersion=ProductVersion=1.6.0；uninstall exit 0、`dir_removed=true`（`RELEASE-REPORT.md:50-60`） | 旧表“沙箱不可验”已闭环；并列安装误删旧卸载项的副作用仍在（`RELEASE-NOTES:49`） |
| D-03 | MSI 全流程 | **骨架** | MSI 29,456,359 B，ProductCode `{AECCA1DD-E50A-4DD0-9028-D1FA3603D222}`（新），UpgradeCode 未变（`RELEASE-REPORT.md:25-27`）；未安装验证，rc.4 的 ProductState=-1、msiexec 1601（`docs/evidence/v1.6.0-rc.4/MSI-MATRIX.md:30-51`；`RELEASE-REPORT.md:82`） | 只到“包元数据+构建成功”，安装→门禁→签署→卸载全流程未做 |
| D-04 | 1.2.16→1.6.0 升级 | **骨架** | 脚本 `staging/docs/ops/UPGRADE-1.2.16-to-1.6.0.ps1`（17,383 B）；只跑 `-WhatIf`，`upgrade-dryrun.log` 22:08:34 `mode=WHATIF`、7 步全 WHATIF；真实 `-Execute` 未跑（`README-UPGRADE.md:5-15,40`）；生产仍 1.2.16、PID 22776、`/api/system/info version=1.2.16` | 回滚脚本/备份设计已有，但未实测；“一条命令回滚”未在生产验证 |
| D-05 | UAT + CEO 终验 | **真实可用** | 老板本轮“都验证OK”口头认可（阿策转述）；无书面签字页；旧 `41f53db` 的 CEO 复核结论是“发版不签”（`.v160-research/CEO-REVIEW-v1.6.0-20261126.md:1-5`），不适用于 `ca6585b`，但不要混用 | 仅口头；生产替换未执行（见 D-04）；签字页未生成 |

D 组小计：真实可用 3（D-01/02/05）；骨架 2（D-03/04）；假适配器 0；未开始 0。

### 2.4 汇总

| 状态 | B | C | D | 合计 |
|---|---:|---:|---:|---:|
| 真实可用 | 0 | 0 | 3 | **3** |
| 骨架 | 3 | 3 | 2 | **8** |
| 假适配器 | 0 | 0 | 0 | **0** |
| 未开始 | 5 | 7 | 0 | **12** |
| 合计 | 8 | 10 | 5 | **23** |

**1.6.0 承诺缺口（旧表 P0/P1，按目标版本）**：

- P0 但 1.6.0 未达到要求（含骨架）：B-06 抖音、C-01 总调度（仅 API/隐藏页）、C-02 抖音评论/私信、C-03 抖音分析/采集、C-04 图片生成（聊天/文案已有）、C-05 抖音发布、C-10 DAG/复杂流程（仅 6 态命令）。
- P1 目标 v1.6.0 但没有：B-07 小红书、C-08 小红书搜索/分析、C-09 小红书发布/互动。
- 未到期：B-03/04/05（v2.0.0 P2）、B-08（未排 P3）、B-09/10（待排 P1）、C-06/07（P2）。

## 3. 需要阿策拍板 / 未验证

1. **v1.6.1 归属**：00:41 的 `main.rs`/`CHANGELOG`/`docs/evidence/v1.6.1` 改动不是我做的；请确认是谁，避免重复改。当前只重编了 target，未重打三包。
2. **是否现在发 1.6.1（只修终端窗口）**：改动只有一行属性，风险低；但要走完整出包 + F: 隔离安装 + 老板桌面双击验收，不能只凭 PE=2 记通过。
3. **C 组是否进 1.6.1 / v2.0**：旧 staging 的 channel 代码多数是 fake 适配器，直接合入会把“假可用”带进安装包；要么先接一个真实平台（抖音企业号或小红书），要么明确 C 组不进 1.6.x。
4. **D-03 MSI**：需要一次 elevated 交互会话补安装/读回；当前低完整性会话 `msiexec` 返回 1601，无法在本机闭环。
5. **D-04 生产升级**：需要维护窗口 + 老板确认；本轮只到 `-WhatIf`。
6. **未验证**：Telegram/Discord/Feishu 真实 Token 端到端；MSI 安装；1.2.16→1.6.0 真实执行；CEO 书面签字；GUI 构建在交互桌面的双击启动（本会话非交互桌面，进程 5 秒内退出，不能判过也不能判失败）。

## 4. 复现命令

```powershell
# tag 指向
git -C D:\Chatbot\worktrees\port-v160-ui for-each-ref refs/tags/v1.6.0 --format='%(objectname) %(objecttype) %(*objectname)'

# PE Subsystem（2=GUI，3=CUI）
function Get-Subsystem($p){ $fs=[IO.File]::OpenRead($p); try { $br=New-Object IO.BinaryReader($fs); $fs.Position=0x3C; $pe=$br.ReadInt32(); $fs.Position=$pe+0x5C; $br.ReadInt16() } finally { $fs.Close() } }
Get-Subsystem "D:\Chatbot\worktrees\port-v160-ui\desktop\dist-v1.6.0\chatbot-desktop-1.6.0.exe"   # 3
Get-Subsystem "C:\Program Files\Chatbot\chatbot-desktop.exe"                                        # 2 (1.5.0)
Get-Subsystem "C:\Users\Administrator\AppData\Local\Chatbot\chatbot-desktop.exe"                   # 3 (1.2.16)

# 生产只读
(Invoke-RestMethod http://127.0.0.1:8787/api/system/info).version   # 1.2.16
```

---

**边界声明**：本报告只写 `D:\Chatbot\staging\docs\ops\`，未改 `port-v160-ui` 代码、未改 `D:\Chatbot\app`、未重启 8787、未 push、未安装/替换生产。
