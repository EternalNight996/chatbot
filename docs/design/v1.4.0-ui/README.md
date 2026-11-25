# Chatbot 指挥台 · v1.4.0 UI 重设计

- 日期：2026-11-23
- 状态：可评审 / 可点原型；生产实现未落地（按本文件映射交给阿构）
- 入口：`D:\Chatbot\staging\docs\design\v1.4.0-ui\index.html`
- 截图：`shots\`（24 张，1440×900 与 1280×720 两档）
- 现 UI 缺陷：`DEFECTS-v1.4.0.md`（1 页内）

## 0. 一句话

把「顶部 8 个平级 tab + 三栏硬切」改成 **L1 全局 → L2 机器人对象 → L3 内容 → L4 上下文抽屉** 的四层结构：机器人成为真正的对象，会话 / 班次 / 记忆 / 人设 / 绑定 / 运维都挂在它下面；URL hash、返回栈、命令面板和窄屏抽屉都按同一套层级工作。

这不是给深色后台换配色：导航模型、页面归属、路由、状态保留和危险操作确认流程都重做了。

### 打开与验收

- 双击 `index.html` 即可（`file://`，无服务、无构建、无 CDN）。
- 推荐窗口：1440×900；窄屏验收：1280×720。
- 右上「演示」下拉可切：正常 / 加载 / 空 / 错误 / 离线 / 无权限 / 未绑定。
- 深链示例：
  - `#/bot/zhou/chat/code?drawer=member`
  - `#/bot/zhou/memory?demo=empty`
  - `#/overview?demo=offline`
  - `#/bot/zhou/ops?modal=release`
  - `#/bot/zhou/chat/code?palette=1`
- 已用 Chrome 158 无头实跑：`performance.getEntriesByType('resource')` 无外链请求；`window.__uiErrors` 为 `[]`，15 条路由 × 1440/1280 两档无 console 错误、无横向溢出（证据 `evidence/routes-v1.4.0.json`，failed=0）。
- 已实测：总览 → 会话 → 面包屑回总览（栈 1）→ 返回按钮回会话；`Alt+←` 可回退；`Ctrl+K` 二次打开会清空上次查询；`?drawer=source&did=f2` 可直接打开记忆来源。
- 原型只写 `localStorage` 的主题 / 密度 / 最近机器人，不连接 8787，不写生产库。

## 1. 与 v1.3.0 / 现 UI 的结构差异（逐条）

| # | 现 UI | v1.4.0 | 可验收结果 |
|---|---|---|---|
| 1 | 顶部 8 个平级 tab：对话/值班/记忆/人设/运维/防撤回/系统日志/设置 | L1 左侧细导航 9 项，L2 机器人内 6 项；全局与对象分开 | 任意时刻能指出「我在全局还是在某个机器人里」 |
| 2 | 机器人只是左栏列表，选中后只影响中栏 | 顶部常驻机器人切换器 + `/bots` 矩阵；选中后出现 L2 对象层 | 刷新 / 返回后机器人不丢 |
| 3 | 三栏固定：机器人 272 / 会话 1fr / 动态 330 | 左侧 L1 rail + L2 对象头 + L3 内容；L4 抽屉按需展开 | 消息区不再被常驻动态栏挤到 1fr 以下 |
| 4 | 会话头部只有群名、群号、事件数 | 面包屑 + 机器人身份条 + L3 上下文条（白名单/班次/模型/策略/脱敏） | 一屏读到当前班次、在线、白名单、版本 |
| 5 | 右侧实时动态是 330px 常驻流水 | 动态移入 L4 抽屉，可从事件进入消息/记忆来源 | 打开抽屉不打断 L3，Esc 关闭 |
| 6 | `switchView()` 只切 8 个 `hidden`，hash 只有 `#view` | `#/bot/:id/:page/:conv` 完整深链；`pushStack` + `Alt+←` 返回栈 | 刷新/重启回到同一页；返回按钮有栈计数 |
| 7 | 1280 仍三栏硬挤 | ≤1366 自动降为「图标 rail + 单内容列 + 抽屉」，会话列表进抽屉 | 1280×720 无横向溢出，主操作仍可达 |
| 8 | 只有深色；`styles.css` 仅 12 个变量；圆角/字号/状态色无规范 | 深/浅双主题 + 3 强调色 + 舒适/紧凑密度；完整 token 表 | 同一组件在两主题下对比度 ≥ AA |
| 9 | 空/加载/错误/离线/无权限/未绑定混在 `empty` 文案里 | 统一状态面板 + 骨架屏 + 离线只读层；`?demo=` 可复现 | 6 种状态均有独立标题、原因、下一步 |
| 10 | 发版/回滚在一个表单里，`confirmDialog` 只有一段文字 | L4 影响面抽屉 → 模态二次确认；显示机器人/会话/中断/回滚点，勾选 + 输版本号 | 预览不等于执行；未确认按钮禁用 |
| 11 | 图标多为 `✕`/`⚙` 字符，tab 无 `aria-selected` | 内联 SVG + `aria-label` / `aria-current` / `role=dialog` / 焦点环 / 焦点 trap | Tab 可走完全部主路径，焦点始终可见 |
| 12 | 桌面壳启动页是紫渐变圆点，主 UI 是蓝紫卡片，两套语言 | 壳与主 UI 共用 token：石墨底、细描边、状态色、层叠 logo；只改样式/文案，不改重试逻辑 | 启动/离线页与主界面同一套视觉 |

## 2. 信息架构（≥4 层）

```
L0 壳层（常驻）
└─ 标题栏：品牌 / 全局机器人切换器 / 搜索(Ctrl+K) / 连接状态 / 演示状态 / 主题

L1 全局层（常驻左 rail）
├─ 总览                 #/overview
├─ 机器人矩阵           #/bots
├─ 会话（当前机器人）   #/bot/:id/chat
├─ 值班台（全局）       #/duty
├─ 记忆库（全局）       #/memory
├─ 人设（当前机器人）   #/bot/:id/persona
├─ 运维台（全局）       #/ops
├─ 系统与日志           #/system
└─ 设置                 #/settings

L2 对象层（选中机器人后出现）
├─ 身份条：头像 / 名称 / 状态 / 版本 / 账号 / 班次 / 白名单摘要
├─ 二级导航：会话 · 班次 · 记忆 · 人设 · 绑定与网关 · 运维
└─ 面包屑：工作区 / 机器人 / 值班小舟 / 会话 · 群·代码百世书

L3 内容层
├─ 会话：会话列表 + 消息流 + 输入区
├─ 班次：当前班 + 四班时间线 + 职责/交接
├─ 记忆：事实条目 + 来源 + 抽取运行
├─ 人设：正文编辑 + 版本历史 + 硬约束
├─ 绑定：网关/账号/模型路由/白名单
└─ 运维：版本/预检/运行状态/备份/部署/测试

L4 上下文层（右侧抽屉，不打断 L3）
├─ 会话详情 / 成员 / 动态
├─ 消息详情：原文、元数据、回复依据、复制/引用/定位
├─ 记忆来源：原始消息、抽取 run、置信度、裁决
├─ 班次详情 / 发布影响面 / 审计
└─ 窄屏会话列表

L5 瞬态层（覆盖，不占布局）
├─ Ctrl+K 命令面板（页面/机器人/会话/操作）
├─ 危险操作模态（发版/回滚/切班/人设/移出白名单/备份）
└─ toast / tooltip
```

### 每层入口、退出、状态保持

| 层 | 入口 | 退出 | 状态保持 |
|---|---|---|---|
| L0 壳 | 应用启动；标题栏常驻 | 关窗 | `theme` / `density` / `lastBot` 写 localStorage；连接态由页面状态驱动 |
| L1 全局 | 左 rail / 品牌 / 面包屑「工作区」 | 进入 L2、切主题、Ctrl+K | 当前 rail 项由 hash 推导；不会记忆错误 tab |
| L2 对象 | 顶部机器人切换器、`/bots` 卡片、任意全局页的 bot 链接 | 面包屑「机器人」、rail 全局页、切另一个 bot | 每个 bot 最近页面 `chatbot.v14.last.<id>`；切回 bot 回到上次 L3 |
| L3 内容 | L2 二级导航、深链、命令面板 | 面包屑、返回按钮 / `Alt+←`、L2 切换 | 会话选择、筛选、草稿在本次会话内保留；滚动位置按路由保留 |
| L4 上下文 | 详情/动态/消息 `⋯`/记忆条目/影响面按钮 | Esc、关闭按钮、点遮罩（窄屏） | `?drawer=<kind>&did=<id>` 深链；不卸载 L3，不改变滚动基准 |
| L5 瞬态 | Ctrl+K；危险按钮；toast | Esc / 取消 / 确认 | `?palette=1`、`?modal=<kind>` 可复现评审；确认后回到原 L3 |

### 路由表

| 路由 | 层 | 说明 |
|---|---|---|
| `#/overview` | L1 | 班次态势、在线、风险、动态、回滚点 |
| `#/bots` | L1 | 机器人矩阵（状态筛选、卡片、对照表） |
| `#/duty` | L1 | 跨机器人覆盖矩阵、交接队列 |
| `#/memory` | L1 | 跨机器人记忆覆盖、冲突、抽取运行 |
| `#/ops` | L1 | 全局版本分布、发版窗口、备份/部署 |
| `#/system` | L1 | 日志、防撤回档案、网关/端口 |
| `#/settings` | L1 | 外观、状态演示、快捷键、关于 |
| `#/bot/:id/chat` | L2/L3 | 会话首页（默认最近会话） |
| `#/bot/:id/chat/:conv` | L3 | 指定会话消息流 |
| `#/bot/:id/shifts` | L3 | 四班时间线、职责、交接 |
| `#/bot/:id/memory` | L3 | 单 bot 事实、来源、冲突 |
| `#/bot/:id/persona` | L3 | 人设编辑、版本、硬约束 |
| `#/bot/:id/bindings` | L3 | 网关/账号/模型/白名单 |
| `#/bot/:id/ops` | L3 | 单 bot 发版/回滚/运行/备份 |

## 3. 设计 token

默认深色；`data-theme="light"` 切浅色；`data-accent="blue|teal|violet"` 切强调色；`data-density="comfortable|compact"` 切密度。所有值在 `index.html` 顶部 `:root`。

| Token | 深色 | 浅色 | 用途 |
|---|---|---|---|
| `--bg` | `#090d12` | `#eef2f6` | 应用底色 |
| `--bg-elev` | `#0d131b` | `#f7f9fc` | 标题栏 / rail / 抽屉 |
| `--surface` | `#111923` | `#ffffff` | 卡片 |
| `--surface-2` | `#16212d` | `#f3f6fa` | 表头 / 悬浮 |
| `--surface-3` | `#1b2938` | `#e9eff6` | 骨架 / 进度槽 |
| `--line` | `#22303f` | `#d5dfea` | 常规描边 |
| `--line-2` | `#2d4054` | `#b9c8d8` | 强调描边 |
| `--text` | `#e9eff7` | `#15202c` | 主文本 |
| `--text-2` | `#a9b8c9` | `#4a5b6e` | 次文本 |
| `--text-3` | `#7f92a8` | `#65778b` | 元信息 / 占位 |
| `--accent` | `#6aa7ff` | `#1f68d6` | 主操作 / 选中 / 链接 |
| `--accent-2` | `#2f7de1` | `#1554b3` | 主按钮渐变 |
| `--accent-soft` | `rgba(106,167,255,.14)` | `rgba(31,104,214,.10)` | 选中底 |
| `--on-accent` | `#061528` | `#ffffff` | 主按钮文字 |
| `--ok` | `#3ddba4` | `#0c7a58` | 在线 / 通过 |
| `--warn` | `#f3b64d` | `#9a5b00` | 降级 / 窗口 / 待批 |
| `--bad` | `#ff7d72` | `#b42318` | 错误 / 危险 / 冲突 |
| `--info` | `#b79bff` | `#5b3fc4` | 未绑定 / 说明 |
| `--r-s/m/l` | `6 / 10 / 14px` | 同左 | 控件 / 卡片 / 大容器 |
| `--sp-1..8` | `4/8/12/16/20/24/32/40` | 同左 | 4px 基准间距 |
| `--font-sans` | 微软雅黑 UI / PingFang SC / Noto Sans CJK / system-ui | 同左 | 中文优先正文 |
| `--font-mono` | Cascadia Mono / Consolas / Menlo | 同左 | 版本号 / ID / 时间 |
| `--sh-1/2/3` | 内高光 + 1/2/3 层阴影 | 低透明度蓝灰阴影 | 卡片 / 抽屉 / 模态 |
| `--focus` | `0 0 0 3px rgba(106,167,255,.38)` | `0 0 0 3px rgba(31,104,214,.28)` | 焦点环 |
| `--dur-1/2/3` | `120/180/240ms` | 同左 | 交互 / 页面 / 抽屉 |
| `--ease` | `cubic-bezier(.2,.7,.3,1)` | 同左 | 统一缓动 |

排版：11 / 12 / 12.5 / 14 / 17 / 22 / 26px 字阶；正文行高 1.55–1.65；表格数字用 `font-variant-numeric: tabular-nums`；中文标题字重 650，正文 400/550。

对比度：主文本 ≥ 12:1（深）/ ≥ 14:1（浅）；次文本 ≥ 7:1；元信息 ≥ 4.6:1；主按钮 `--on-accent` 对 `--accent-2` ≥ 5:1。焦点环 3px 且不依赖颜色单独表达（同时有 outline）。

## 4. 组件清单

### L0 / L1

| 组件 | 类 / 选择器 | 说明 |
|---|---|---|
| 标题栏 | `.titlebar` | 48px；品牌、切换器、搜索、连接、演示、主题 |
| 品牌 | `.brand` / `.logo` | 三层叠片 logo（蓝/青/琥珀）表达层级，内联 SVG |
| 机器人切换器 | `.switcher` / `.menu-pop` | 当前 bot；列出全部 bot 与状态；「查看矩阵」 |
| 全局搜索 | `.search-btn` | 文案 + `Ctrl K`；点击开命令面板 |
| 连接状态 | `.conn` | 在线 / 部分异常 / 离线三态，点 + 文字，不只靠颜色 |
| 演示状态 | `.demo-wrap` / `#demoSel` | 原型验收用，`?demo=` 深链 |
| 左侧 rail | `.rail` / `.nav-item` | 9 项；active 左侧 2px 条；计数/红点；窄屏图标化 |
| 页头 | `.page-head` / `.eyebrow .layer` | 层级 chip、标题、说明、右侧动作 |
| 指标条 | `.stats-strip` / `.stat-cell` | 4 格；数字 + 单位 + 说明 |
| 机器人表 | `.fleet-table` | 状态、班次、会话/未读、记忆、版本、进入 |
| 机器人卡 | `.bot-card` | 状态、4 指标、班次、延迟、进入 |
| 风险列表 | `.risk-list` / `.risk-item` | 影响面排序；图标 + 标题 + 说明 |
| 事件流 | `.feed` / `.feed-row` | 类型、文本、bot、时间 |

### L2 / L3

| 组件 | 类 / 选择器 | 说明 |
|---|---|---|
| 对象头 | `.botscope` / `.bot-head` | 头像、名称、状态、版本、账号、班次、白名单摘要 |
| 二级导航 | `.subnav` / `.subtab` | 6 项；active 下划线；L3 层 chip |
| 面包屑 | `.crumb` / `.crumbs` | 返回按钮 + 栈计数 + 全路径；固定可见 |
| 会话布局 | `.chat-page` / `.session-pane` / `.thread` | 264px 列表 + 消息流；≤1366 列表进抽屉 |
| 会话项 | `.session-item` | 群/私聊、平台、预览、时间、未读；active |
| 消息流 | `.messages` / `.msg` | 系统事件、in/out、AI 标记、图片占位、链接卡 |
| 消息操作 | `.msg-more` | 打开 L4 消息详情；不直接删除 |
| 输入区 | `.composer` | 模型、班次、Enter 发送、Shift+Enter 换行；离线禁用 |
| 班次 hero | `.duty-hero` | 当前班、剩余、下一班、交接方式、未闭环 |
| 四班卡 | `.shift-card` | active / next / done；时间、职责、人设 |
| 事实行 | `.mem-fact` | 主体、谓词、事实、来源数、置信条；点击开来源抽屉 |
| 版本行 | `.version-row` | 人设版本、时间、作者、字符数、对比 |
| 白名单行 | `.wl-row` | 群、策略、状态；移出必须确认 |
| 发布 hero | `.release-hero` | 当前版本、候选、回滚点、影响、窗口 |

### L4 / L5 / 状态

| 组件 | 类 / 选择器 | 说明 |
|---|---|---|
| 抽屉 | `.drawer` | 344px；顶部在面包屑之下；窄屏覆盖 + scrim |
| 抽屉 tabs | `.drawer-tabs` | 详情 / 成员 / 动态；不卸载 L3 |
| 消息详情 | `.drawer` message | 原文、事件 ID、方向、AI 依据、复制/引用/定位 |
| 记忆来源 | `.source-msg` | 原始消息 + run + 置信度 + 裁决 |
| 影响面 | `.impact-strip` | 机器人 / 活跃会话 / 预计中断 |
| 命令面板 | `.overlay` / `.palette` | Ctrl+K；分组、方向键、Enter、Esc |
| 二次确认 | `.modal-wrap` / `.modal` | 影响面 + 检查项 + 勾选 + 输入版本号 |
| toast | `#toast` | `aria-live=polite`；2.6s |
| 骨架屏 | `.skeleton` / `.loading-hero` | 加载进度、已读接口、快照保留 |
| 状态面板 | `.state-panel` / `.state-icon` | 空/错误/离线/无权限/未绑定；标题 + 原因 + 下一步 |
| 离线条 | `.banner` / `.offline-hero` | 写操作锁定、最后心跳、重试 |

## 5. 页面清单

| # | 页面 | 路由 | 主要内容 | 主状态 |
|---|---|---|---|---|
| 1 | 总览 | `/overview` | 班次 hero、4 KPI、机器人表、风险、动态、回滚点 | 正常/加载/空/错误/离线/无权限/窄屏 |
| 2 | 机器人矩阵 | `/bots` | 状态筛选、4 卡、对照表 | 正常/空/离线/错误/窄屏 |
| 3 | 值班台 | `/duty` | 覆盖矩阵、交接队列、缺口 | 正常/离线/错误/窄屏 |
| 4 | 记忆库 | `/memory` | 覆盖、冲突、抽取 run | 正常/空/离线/错误/窄屏 |
| 5 | 运维台 | `/ops` | 版本分布、发版窗口、备份、部署 | 正常/离线/无权限/错误/窄屏 |
| 6 | 系统 | `/system` | 日志、防撤回、端口、网关 | 正常/离线/错误/窄屏 |
| 7 | 设置 | `/settings` | 主题、强调色、密度、状态演示、快捷键、关于 | 正常/窄屏 |
| 8 | 会话 | `/bot/:id/chat` | 会话列表 + 消息流 + 输入 | 正常/空/离线/错误/未绑定/窄屏 |
| 9 | 会话详情 | `/bot/:id/chat/:conv` | 指定群/私聊消息流 | 正常/抽屉/空/窄屏 |
| 10 | 班次 | `/bot/:id/shifts` | 四班、职责、交接、公告 | 正常/离线/无权限/窄屏 |
| 11 | 记忆 | `/bot/:id/memory` | 事实、来源、冲突、run | 正常/空/离线/错误/窄屏 |
| 12 | 人设 | `/bot/:id/persona` | 编辑、版本、硬约束、发布 | 正常/离线/无权限/窄屏 |
| 13 | 绑定与网关 | `/bot/:id/bindings` | 网关/账号/模型/白名单 | 正常/未绑定/离线/窄屏 |
| 14 | 单 bot 运维 | `/bot/:id/ops` | 版本、预检、备份、部署、测试 | 正常/离线/无权限/错误/窄屏 |
| 15 | 抽屉 | `?drawer=member|message|activity|source|role|impact|audit|compare|group|sessions` | L4 详情 | 正常/窄屏覆盖 |
| 16 | 命令面板 | `?palette=1` | 页面/机器人/会话/操作 | 正常/结果空 |
| 17 | 危险模态 | `?modal=release|rollback|shift|persona|group|backup|shortcuts` | 影响面 + 二次确认 | 未确认（按钮禁用）/已开启 |

## 6. 状态矩阵

图例：● 已出截图；○ 原型内可切换/设计已覆盖；— 不适用。

| 页面 | 加载 | 空 | 错误 | 离线 | 无权限 | 未绑定 | 窄屏 1280 |
|---|---|---|---|---|---|---|---|
| 总览 | ● | — | ○ | ● | ○ | — | ● |
| 机器人矩阵 | ○ | ○ | ○ | ○ | ○ | ○（卡片） | ○ |
| 值班台 | ○ | — | ○ | ○ | — | — | ○ |
| 记忆库（全局） | ○ | ○ | ○ | ○ | — | — | ○ |
| 运维台（全局） | ○ | — | ○ | ○ | ○ | — | ○ |
| 系统 | ○ | — | ○ | ○ | — | — | ○ |
| 设置 | ○ | — | ○ | ○ | — | — | ○ |
| 会话 | ○ | ○ | ● | ○ | ○ | ● | ● |
| 班次 | ○ | — | ○ | ○ | ○ | — | ● |
| 记忆（单 bot） | ○ | ● | ○ | ○ | — | ○ | ○ |
| 人设 | ○ | — | ○ | ○ | ○ | — | ○ |
| 绑定与网关 | ○ | — | ○ | ○ | — | ○ | ○ |
| 单 bot 运维 | ○ | — | ○ | ○ | ● | — | ● |
| L4 抽屉 | — | — | — | ○（只读） | — | — | ● |
| 命令面板 | — | ○（无结果） | — | ○ | — | — | ○ |

> 「空」在会话/记忆/矩阵是页面级空态；班次/人设/绑定/运维没有独立的空态截图，设计上以零行 + 说明处理，落地时按同一 `state-panel` 组件补齐。`demo` 切换会通过全局覆盖层复现加载/错误/离线/无权限/未绑定，因此 ○ 均可在原型中复现。

状态文案与动作：

- **加载**：`正在同步控制面数据` + 已读 3/8 接口 + 保留 20:11 快照 + 约 1.2s；骨架屏不阻塞 rail。
- **空**：说明「为什么空」+ 下一步（同步历史 / 检查绑定 / 清除筛选），不用「暂无数据」四个字单独收尾。
- **错误**：错误码（`CCP-503 · /api/fleet/bots`）+ 重试 + 查看错误审计；重试不清空已输入内容。
- **离线**：只读快照，明确锁定写操作（发消息/发版/回滚/切班/白名单），显示最后心跳与退避；重试沿用客户端探测，不新增轮询。
- **无权限**：说明缺的角色（`ops.write=false`）、可做什么、申请入口；不把 403 伪装成空表。
- **未绑定**：说明缺网关、不会自动加群、绑定后再配白名单；CTA 到 `bindings`。
- **窄屏**：≤1366 rail 64px 图标 + tooltip；会话列表进 L4；抽屉覆盖 + scrim；≤1120 双栏降单栏；≤900 指标 2 列。

## 7. 与现有 `src/ccp/web` 的落地映射

原则：**不重写 112KB `app.js` 的取数与业务行为**；先拆路由/布局壳，再逐块把现有 render 函数挂到新容器。现有 `api()`、`esc()`、`confirmDialog()`、`toast()` 可保留。

| 现有文件 / 选择器 / 函数 | 新层级 / 组件 | 落地方式 |
|---|---|---|
| `index.html .topbar`、`.brand`、`#conn` | L0 `.titlebar` / `.brand` / `.conn` | 结构替换；`#conn` 的 `ok/warn/bad` 类保留，文案改为「在线/部分异常/离线」 |
| `index.html #tabs`、`.tab[data-view]`、`app.js switchView()` | L1 `.rail` + L2 `.subnav` + hash router | 拆成「全局路由表」与「bot 子路由表」；`switchView` 不再直接切 8 个 `hidden`，只做 `renderRoute()` 的兼容包装 |
| `index.html .fleet`、`#botList`、`app.js loadBots()/renderBots()/selectBot()` | L1 `.switcher` + `/bots` `.bot-grid` | `renderBots` 拆成 `botMenuItem()` 与 `botCard()`；`selectBot` 改为 `go(/bot/:id/lastPath)`，不再只改 `state.activeBotId` |
| `index.html .chat`、`#chatName/#chatSub`、`renderChatHeader()` | L2 `.botscope` + L3 `.thread-head` | `chatName/chatSub` 的文本进入 L2 身份条与 L3 标题；L2 不再由中栏 header 兼任 |
| `index.html #viewWorkbench`、`.app` 三栏 | L3 `.chat-page` / `.session-pane` / `.thread` | 272/1fr/330 网格废弃；会话列表 264px，动态移入 L4；窄屏 media query 改单列 |
| `#chatMenu`、`renderChatMenu()`、`setSession()`、`cycleSession()` | L3 `.session-list` / `.session-item` | 菜单改为常驻列表 + 搜索/筛选；`cycleSession` 保留「上/下一条」按钮（可放 L3 header） |
| `loadMessages()`、`renderMessages()`、`#messages` | L3 `.messages` / `.msg` | 保留取数；消息模板按 `sys/in/out` 三类拆；`⋯` 打开 L4，不直接 `confirm` 删除 |
| `#chatInput`、`#chatSend`、`sendChat()` | L3 `.composer` | 保留 `sendChat` 请求；增加离线/无权限 disabled + 草稿 `state.draft`；Enter/Shift+Enter 不变 |
| `#activity`、`loadActivity()`、`renderActivity()` | L4 `.drawer` activity | 从 330px 常驻栏移入抽屉；`eventLine` 保留，新增「从事件定位消息/记忆」按钮 |
| `#viewShift`、`loadShift()`、`renderShift()`、`renderShiftRoles()`、`renderShiftLog()` | `/bot/:id/shifts` | 现 4 个函数分别挂到 hero、四班卡、职责表、切班日志；全局值班台另做 `dutyHTML()` 汇总 |
| `#viewMemory`、`loadMemory()`、`renderMemFacts()`、`renderMemRuns()` | `/bot/:id/memory` + `/memory` | 单 bot 页用 `mem-fact` 行；全局页用覆盖表 + 冲突队列；`populateMemRoles` 改为筛选 chip |
| `#viewPersona`、`loadPersonas()`、`renderPersonas()` | `/bot/:id/persona` | 现列表改为「当前正文 + 版本历史」；`savePersona` 前增加硬约束校验与发布确认 |
| `#viewOps`、`loadOps()`、`renderOps()`、`renderRelease()` | `/bot/:id/ops` + `/ops` | 版本/预检/运行/备份/部署分卡片；`renderRelease` 的状态机保留 |
| `#confirmMask/#confirmText/#confirmYes/#confirmNo`、`confirmDialog()` | L5 `.modal` | 保留 Promise 语义；新增 `impact` 插槽，发版/回滚/切班/白名单必须传影响面；确认按钮默认 disabled |
| `startRelease()`、`rollbackRelease()` | L5 发布模态 | 保留 `dry_run` / `force_window` / 输入 tag 校验；预览和提交分成两个动作 |
| `#toast`、`toast()` | L5 `#toast` | 保留调用；补 `role=status` / `aria-live` |
| `#viewLogs`、`loadLogs()`、`startLogTimer()` | `/system` 日志表 | 日志级别筛选；轮询仍由 `startLogTimer` 控制，不新增轮询 |
| `#viewRevoke`、`loadRevoke()` | `/system` 防撤回档案 | 移到系统页第二卡；只读 |
| `#viewSettings`、`loadSettings()`、`saveSettings()`、`switchSettingsPane()` | `/settings` + `/bot/:id/bindings` | 全局外观/快捷键进设置；账号/网关/白名单进 L2 绑定页；`switchSettingsPane` 拆为 hash 子路由 |
| `styles.css :root` 12 个变量、`.topbar/.tabs/.app` | token 表 + 新布局 | 保留 `--bg/--line/--ink` 作为兼容别名映射到新 token，逐步删除旧 `.tabs`/`.app` 规则 |
| `desktop/ui/index.html #status/#error/#retry` | 启动页 / 离线页 | **只改样式与文案层级**；`showConnectError`、`#retry` 的 `setTimeout(location.reload,400)`、后端探测行为不变 |

### 桌面壳启动页 / 8787 离线页（只给规格，不改行为）

- 背景：`--bg` + 顶部 2 层 radial（冷蓝 0.08 / 透明），去掉紫色圆点动画；logo 用同一三层叠片。
- 状态：`正在连接控制面 127.0.0.1:8787` + 3 点脉冲；错误：`控制面未启动或 8787 无响应` + `启动 Chatbot-QD-Start` 或 `D:\Chatbot\app` 服务 + `重试`。
- 说明：`客户端会自动重试；控制面恢复后自动进入总控台。` 保留。
- 约束：不改 `main.rs` 的探测、窗口创建、重试与跳转逻辑；只替换 `desktop/ui/index.html` 的 `<style>` 与文案结构。
- 本阶段**未改** `desktop/ui/index.html` 与 `main.rs`，以上为交给阿构的落地规格。

## 8. 截图索引

> 2026-11-23 按 6 小时班次口径重新生成全部 24 张，尺寸与文件名不变；逐图尺寸、`__uiErrors`、溢出记录见 `evidence/screenshots-v1.4.0.json`。

| 文件 | 尺寸 | 内容 | 验证点 |
|---|---|---|---|
| `01-overview-1440.png` | 1440×900 | L1 总览 | 班次 / 在线 / 白名单 / 回滚点一屏 |
| `02-bots-1440.png` | 1440×900 | 机器人矩阵 | 4 状态卡片 + 对照表 |
| `03-chat-1440.png` | 1440×900 | 会话 L1+L2+L3 | 三栏层级 + 上下文条 |
| `04-chat-drawer-1440.png` | 1440×900 | L4 抽屉展开 | 不打断 L3；详情/成员/动态 |
| `05-command-palette-1440.png` | 1440×900 | Ctrl+K | 分组、选中、键盘提示 |
| `06-shifts-1440.png` | 1440×900 | 班次 | 四班 + 交接 + 缺口 |
| `07-memory-1440.png` | 1440×900 | 记忆 | 事实 + 来源 + 冲突 |
| `08-persona-1440.png` | 1440×900 | 人设 | 正文 + 版本 + 硬约束 |
| `09-bindings-1440.png` | 1440×900 | 绑定与网关 | 4 卡 + 白名单 |
| `10-ops-1440.png` | 1440×900 | 单 bot 运维 | 版本/预检/运行/备份 |
| `11-release-confirm-1440.png` | 1440×900 | 发版确认 | 影响面 + 复选框 + 输入 + 禁用按钮 |
| `12-state-loading-1440.png` | 1440×900 | 加载 | 进度 + 骨架 + 快照保留 |
| `13-state-empty-1440.png` | 1440×900 | 空 | 记忆 0 条 + 下一步 |
| `14-state-error-1440.png` | 1440×900 | 错误 | 503 + 重试 + 审计 |
| `15-state-offline-1440.png` | 1440×900 | 离线 | 只读锁 + 心跳 + 退避 |
| `16-state-denied-1440.png` | 1440×900 | 无权限 | 缺角色 + 可做事项 |
| `17-state-unbound-1440.png` | 1440×900 | 未绑定 | 不自动加群 + CTA |
| `18-light-theme-1440.png` | 1440×900 | 浅色 | 浅色下 token/对比度 |
| `19-overview-1280.png` | 1280×720 | 窄屏总览 | rail 64px + 指标 2 列 |
| `20-chat-1280.png` | 1280×720 | 窄屏会话 | 列表收起，按钮可达 |
| `21-chat-drawer-1280.png` | 1280×720 | 窄屏抽屉 | 覆盖 + scrim + 会话列表 |
| `22-shifts-1280.png` | 1280×720 | 窄屏班次 | 四班卡仍可读 |
| `23-ops-1280.png` | 1280×720 | 窄屏运维 | 发布主操作不被挤掉 |
| `24-release-confirm-1280.png` | 1280×720 | 窄屏确认 | 影响面完整 + 按钮可达 |

## 9. 验收清单

- [x] README：≥4 层 IA（实际 L0–L5）、token 表、组件/页面清单、状态矩阵、落地映射。
- [x] 离线可双击原型；无构建、无框架、无 CDN、无外部字体/图片；资源请求实测 `[]`。
- [x] 四层可达：总览 → 机器人矩阵 → 单 bot 会话 → 消息抽屉；每条 L2 子页可达。
- [x] hash 深链：刷新/重启回到同一 bot/页面/会话/抽屉/模态/状态。
- [x] 返回栈：`sessionStorage` 栈 + 返回按钮计数 + `Alt+←`；跨 L1/L2/L3 可回。
- [x] Ctrl+K 命令面板；↑/↓/Enter/Esc；焦点可见；Esc 关闭抽屉/模态。
- [x] 1440×900 与 1280×720 均无横向溢出；≤1366 降为「图标 rail + 内容 + 抽屉」。
- [x] 深/浅主题、3 强调色、2 密度；状态色与语义不混用。
- [x] 危险操作（发版/回滚/切班/人设/移出白名单）有影响面预览、勾选、输入确认；未确认按钮禁用。
- [x] 24 张截图覆盖两档、6 种状态、抽屉展开、命令面板、确认模态。
- [x] `window.__uiErrors` 存在；15 条路由 × 1440/1280 两档无 console 错误、无横向溢出（`evidence/routes-v1.4.0.json`，30 项全过）。
- [x] 仅新增 `docs/design/v1.4.0-ui/`；未改 `src/ccp/web`、`desktop`、生产库、v1.3.0 原型。

## 10. 落地时最容易写坏的 3 个点

1. **路由与选中态不要继续绑在 `.tab` 上。**
   现 `switchView()` 只切 `hidden`，`state.view` 只有一个值。新结构至少需要「route（L1/L2/L3）+ botId + convId + drawer/modal」五个维度；L1 rail、L2 subnav、面包屑的 active 必须分别从 route 推导。否则刷新/返回后会出现「rail 高亮记忆、内容却是运维」或「切 bot 后 L2 还停在上一 bot 的会话」。

2. **抽屉与三栏宽度必须两套策略。**
   ≥1367 用 `body.push`（右侧让出 344px），≤1366 用 `fixed` 覆盖 + `scrim`；不要把 drawer 写成 `left: calc(100% - 344px)`，rail 折叠后（224→64）会错位，也不要把 `.chat-page` 的 `grid-template-columns` 写死 264px，否则窄屏会把消息区压到 0。抽屉顶部要落在面包屑之下（`top: 48+40`），否则会盖住「当前在哪一层」的唯一线索。

3. **状态与权限不能在 render 里临时 `toast` 掉。**
   现 `loadBots/loadMessages/loadOps` 失败时多为 `toast` 或空数组；新 UI 要求先落状态对象（`loading/empty/error/offline/denied/unbound`）再渲染。尤其 `/api/ops/*` 的 403 必须走 denied，而不是显示空表；离线时写操作要 disabled 且保留草稿。发版确认要保留现有 `dry_run`、`force_window`、tag 校验和 `confirmDialog` 的 Promise 语义，不能只做一个「确定/取消」。

## 11. 已知边界

- 本阶段只做设计与可点原型，未改 `src\ccp\web` 生产文件，未重启 8787，未写生产库。
- 原型数据全部为假数据；真实的 `/api/fleet/bots`、`/api/chat/messages`、`/api/ops/*` 字段以阿构落地时为准。
- 原型把「发版/回滚/切班/发布人设/移出白名单」模拟为 toast，不产生真实副作用。
- 桌面壳启动页/8787 离线页只给 token 与文案规格，未改 `desktop/ui/index.html` 与 `main.rs` 行为。
- 演示数据班次口径与 PRD 第 405 行一致：小早 06–12 / 小绿 12–18 / 小梦 18–24 / 小粉 00–06（6 小时制）；演示时钟 20:12 为小梦值守，剩 3 小时 48 分，24:00 交接给小粉。
- 未做真实浏览器读屏器逐条走查；已做 DOM 语义、焦点环、Tab 顺序、Esc/Alt+← 的代码级检查。
