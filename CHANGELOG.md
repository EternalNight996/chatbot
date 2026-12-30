# Changelog

## v1.9.1 — 2026-12-30（正式版：企业微信智能机器人接入 + 渠道接入技能 + 记忆修复）

### 新增
- **个人微信（实验性，默认暂停）**：本地协议桥已完成账号绑定（自动识别切号）、私聊/群消息入库、持久化发送队列（退避重试）、历史回填与昵称解析、防撤回归档、语音转写 ASR、多实例/多账号、私聊黑白名单等能力；因依赖桌面微信 UIA 窗口、发送稳定性不足，渠道页标记「🚧 异常待开」，本版不将其作为稳定功能交付
- **企业微信智能机器人**：官方 WebSocket 长连接，扫码授权 / BotID + Secret 手动接入，私聊与群聊 @，markdown 回复，图片/文件/语音接收保存，手动发送与主动回复
- **渠道抽屉统一入口**：QQ 个人号、微信个人号、企业微信智能机器人三张卡片，官方图标，扫码 / 手动模式切换，扫码后自动保存
- **渠道接入开发技能**：`.dsh/skills/chatbot-channel-onboarding/` + `scripts/channel_wiring_check.py`（每平台 14 项体检），接入流程与踩坑沉淀到 `docs/32-渠道接入开发技能.md`
- README 改为平台支持矩阵，补 exe 与 Web 快速部署、memory-eternal 支持说明

### 修复
- 记忆核心卡类型从 daily 修正为 core；记忆卡支持 project / version / expires 标签，过期卡不再参与检索和核心注入
- 过滤 qlogo / qpic / gtimg / 图片 URL，头像不再被当资料来源
- OneBot 语音 record 改为 base64://，避免 Windows 路径报「识别URL失败」
- 企业微信凭证缺失时不再拖垮整个渠道层；QR 模式不再要求空表单保存
- 渠道机器人默认聊天策略，避免私聊被判 quiet
- 微信个人号私聊去重按会话隔离；发送失败后重置桥接状态
- 配置页账号加载渲染死循环；桌面端隐藏侧车控制台窗口

### 涉及文件
- `src/ccp/channels/wecom_aibot.py`、`src/ccp/api/channel_routes.py`、`src/ccp/services/wechat_*.py`、`src/ccp/web/index.html`、`src/ccp/web/live.js`
- `scripts/channel_wiring_check.py`、`tests/test_channel_wiring_check.py`、`docs/32-渠道接入开发技能.md`

### 回滚点
- 上一稳定版：`v1.9.0`（commit `7b68cab`）
- 上一测试版：tag `v1.9.1-beta.2`（commit `7463e85`）

### 验证
- 全量 pytest：`792 passed, 19 skipped, 0 failed`（耗时 374s）
- 同步修正 6 个过期测试：渠道矩阵 13→14（含 `wecom_aibot`）；autoreply 假 `_chat` 接收 `images` 关键字；`set_core` 断言改为「提交 core 待审卡，宿主不自批」；重新落盘 `docs/evidence/v1.7.0/channels/capability-matrix.json`
- `scripts/channel_wiring_check.py --all`：telegram / discord / feishu / wecom / wecom_aibot / wechat_mp / douyin / kuaishou / xiaohongshu 为 0 FAIL（WARN）；qq_onebot / qq_official / wechat_personal / mock 存在已知 FAIL（legacy / 仿真路径，见 docs/32）
- 渠道联调（v1.9.1-beta.2 轮次）：企业微信私聊文本收发通过；`/api/chat/send` 渠道机器人返回 200
- 版本号一致：`1.9.1`（pyproject / `src/ccp/__init__.py` / `desktop/package.json` / `desktop/package-lock.json` / `tauri.conf.json` / `Cargo.toml` / `Cargo.lock`）
- 本地安装包（PyInstaller sidecar + Tauri NSIS）：`Chatbot_1.9.1_x64-setup.exe`，64,478,869 字节，SHA256 `cec6479066a4e09c707c1592cfba444bafaddfc05cc18b9296d5201712191ee6`

### 未验证 / 风险
- 微信个人号依赖桌面微信 UIA 窗口，发送稳定性未达正式接入标准，渠道页标记「异常待开」
- 企业微信群聊下的语音/文件大小上限未压测
- Windows 安装包未做代码签名，SmartScreen 可能提示；只从本仓库 Releases 下载

## v1.9.1-beta.2 — 2026-12-09（多平台接入测试版）

### 新增
- 企业微信智能机器人官方长连接：扫码授权 / BotID + Secret 手动接入
- 渠道接入统一到右侧抽屉：QQ 个人号、微信个人号、企业微信智能机器人
- 企业微信官方图标、扫码 / 手动模式切换、扫码后自动保存
- 企业微信图片/文件/语音接收保存，手动发送与主动回复
- README 改为平台支持矩阵，补 exe 与 Web 快速部署

### 修复
- 企业微信凭证缺失时不再拖垮整个渠道层
- 渠道机器人默认聊天策略，避免私聊被判 quiet
- 企业微信 QR 模式不再要求空表单保存
- 微信个人号标记异常待开；QQ 官方号与企微自建应用移出主入口

### 验证
- 企业微信私聊文本收发通过
- /api/chat/send 渠道机器人返回 200
- 渠道注册表 / 连接状态正常

## v1.9.1-beta.1 — 2026-12-07（记忆修复测试版）

### 修复
- 核心卡类型从 daily 修正为 core
- 记忆卡支持 project / version / expires 标签，过期卡不再参与检索和核心注入
- 项目索引卡已写入两个机器人 host，项目域：chatbot
- 过滤 qlogo / qpic / gtimg / 图片 URL，头像不再被当资料来源
- OneBot 语音 record 改为 base64://，避免 Windows 路径报「识别URL失败」
- 补充「我们项目是做什么的？项目定位与技术栈」知识卡

### 说明
- 核心卡仍需业主在审核中心批准，宿主不能自批
- 历史重复知识卡尚未清理
- 语音 base64 发送需要真实 QQ 回读验证

### 验证
- tests/test_voice_tone.py：15 passed
- tests/test_intent_triggers.py：45 passed
- 项目索引双 bot 检索通过
- 项目标签：project:chatbot / version:1.9.0 / expires:2027-12-31

## v1.9.0 — 2026-12-06（正式版：语音链路收口 + 音色/方言 + 静默选择）

### 用户可见
- **语音真正按所选音色发声**：修复 UI 丢失厂商导致下发成 Edge/XiaoXiao 的问题；火山音色失败不再静默回退 Edge
- **Seed TTS 3.0 走对接口**：3.0 音色改走 voice.cn-beijing.volces.com 的 text-to-speech 路径，不再用 2.0 的 OpenSpeech 资源 ID
- **音色库扩充到 201 条**：2.0 98 条 + 3.0 103 条；按 推荐/女声/男声/角色/英语/方言 分类，列表无限滚动
- **方言音色**：东北话、陕西话、四川话、上海话、粤语（Vivi explicit_dialect）
- **音色点选静默保存**：不再整页刷新、不再每次弹“已保存”
- **任何含「语」或方言词的消息**：触发语音意图；是否发声由机器人 voice_enabled 决定
- **下发通知按服务端真实值显示**：不再出现“模型已更新但通知显示 Edge”的错位

### 验证
- tests/test_intent_triggers.py：45 passed
- 3.0 直连/完整合成（MP3 → PCM → SILK）实测通过
- 上海话/粤语 explicit_dialect 实测有音频
- NSIS 安装包静默安装、启动、数据保留验证通过

### 说明
- 本版为正式版；安装包未签名，SmartScreen 可能提示
- 音色目录中 3.0 条目需账号实际开通；未开通会明确失败而不是回退女声

## v1.8.98-beta.70 — 2026-12-06（语音音色链路 + 3.0 音色目录 + 触发词）

### 修了什么（用户可见）
- **音色终于按所选生效**：机器人配置 > 全局配置逐级回落，Edge 只认声道名、火山只认 bigtts 音色 id；
  去掉"中文文本强制改回小晓"和"失败静默换成 Vivi/小晓"两处暗改，降级一律留日志
- **Seed TTS 3.0 可用**：资源 ID 按音色家族推断（`_v3_`→seed-tts-3.0、uranus→seed-tts-2.0、S_→seed-icl-2.0、
  其余 bigtts→volc.service_type.10029），2.0 音色配 3.0 模型会先告警再发
- **音色目录分层**：内置 2.0 全量 93 条 + 3.0 首批 11 条，`data/voice_tones.local.json` 可运行期覆盖；
  `scripts/import_voice_tones.py` 导入官方音色列表
- **语音中心排版**：摘要样式原先只写在 ≤900px 媒体查询里（宽屏无样式），已提到全局；
  工作台三列/两列/单列响应式，右列不再被裁；面板滚动条常显可拖
- **触发词扩容**：语音支持"用声音说英文 / 用英文说一句 / 念一遍给我听 / 回我语音"等，
  挡住"语音识别 / 这个用英语怎么说"；收藏表情包支持斗图/来张图/破防/绷不住等情绪场景
- 版本化配置（`PUT /api/bots/{id}/config`）不再拒绝 `voice_vendor/voice_model/voice_tone`
- 构建脚本补回 `docs/design/v1.5.0-channel` 载荷（MCP 工具清单事实源），
  否则桌面端打出来后 `tools/list` 会缺文件

### 涉及文件
- src/ccp/services/voice.py、autoreply.py、native_faces.py、v160.py
- src/ccp/voice_catalog.py（新）、src/ccp/data/voice_tones.json、voice_tones_3_0.json（新）
- src/ccp/api/routes.py、src/ccp/web/index.html
- scripts/import_voice_tones.py（新）
- tests/test_voice_tone.py、test_voice_catalog.py、test_import_voice_tones.py、test_intent_triggers.py（新）
- docs/31-语音音色不生效诊断-20261206.md（新）

### 回滚点
- 上一版提交：d2b925b（fix/voice-tone 分支起点）
- 本次提交：fix/voice-tone 分支 3 个提交（功能 → 排版 → 滚动条）+ 版本号提交

### 验证
- 全量 pytest：771 passed / 19 skipped / 1 failed（`test_set_core_requires_approved_card_and_confirm_for_knowledge`
  在干净 HEAD 上同样失败，既有问题，与本版无关）
- 面板排版用 headless Chrome 在 980 / 1150 / 1400 三个宽度截图核对：无溢出、无裁切、滚动条可见
- 内联 JS `node --check` 通过

### 未验证 / 风险
- 火山 3.0 音色只在解析层验证，未用真实 Key 打压测（本机无 OpenSpeech Key）
- 桌面包未包含 discord.py（requirements-channels.txt 的 audioop-lts 要求 Python ≥3.13，
  与本机 venv 3.12 冲突），Discord 渠道在桌面端不可用，与上一版一致
- 官方 3.0 全量音色（495/541 条）未内置，需用导入脚本补齐
- 只出 NSIS 安装包：WiX 拒绝 1.8.98-beta.70 这类带字母的预发布标识
  （pre-release identifier must be numeric-only），MSI 目标跳过；
  与 desktop/scripts/build.ps1 只出 NSIS 的策略一致
- 免安装版是 portable/ 目录（exe + resources），单独拷 exe 起不来
- 安装包未代码签名；perMachine 安装流程未在本机实装验证

## v1.7.7 — 2026-11-28（记忆右侧栏 + 客户端私有记忆）

- 记忆库改为右侧抽屉：左工作栏始终保留，可关闭/切页
- 客户端记忆私有：独立端口 **18794** + 客户端本地 `chatbot-memory.db`
- 8788 继续使用 18792 专用服务，互不共享
- 绑定页极简（官方解绑/个人在线 QQ 选择）保留

## v1.7.6 — 2026-11-28（极简绑定页）

- 绑定与网关只保留账号绑定本身
- QQ 官方：已登录显示「解绑」；未绑定显示「扫码绑定」
- QQ 个人：显示当前 QQ；在线 QQ 列表点选绑定；可解绑
- 去掉网关、模型路由、群白名单、连接检查、接入要求等冗余卡片

## v1.7.5 — 2026-11-28（私聊无回应修复）

- 模型网关 429/5xx 自动重试 3 次
- `model_not_available` 自动降级到 `deepseek-flash`
- AI 彻底失败时给私聊/群发一句兜底提示，不再静默
- 官方机器人私聊走 `C2C_MESSAGE_CREATE`；修复后重发即可

## v1.7.4 — 2026-11-28（QQ 官方真扫码 + 同驱动多机器人）

- QQ 官方扫码接入：接 q.qq.com `create_bind_task` / `poll_bind_result`，手机扫码后 AES-GCM 解密 AppSecret 并建官方机器人
- 二维码 PNG 由 qrcode 本地渲染；新增 `qrcode[pil]` / `cryptography` 依赖
- 同一驱动可建多个机器人（含同账号）；群消息按 `bot.config.groups` 路由
- L3 记忆页改为 memory-eternal 记忆卡；L3 人设/班次退役
- 最终客户端 v1.7.4 all-in-one（控制面 18787 + 记忆 18792）

## v1.7.3 — 2026-11-28（启动/接待/极简绑定/L3 收敛）

- 启动：进度条替代空白/404；等 `/` 真正 200 再导航；错误延迟 10s 提示
- 记忆：`/memory-eternal` 同窗打开原版 18792；L3 记忆页改为 memory-eternal 记忆卡；托盘「返回总控台」
- 接待：未绑定禁用；▶继续（蓝）/⏸暂停（黄）/⌛等待（灰）
- 绑定：在线 QQ 一键绑定 + 绿色成功提示；一个驱动可带多个 QQ；同账号多机器人允许，群消息按白名单路由
- L3：去掉人设、班次页；人设统一全局；班次默认 24h
- QQ 官方：扫码建号接口未开放，改为手动 AppID/Secret，不再 404
- 渠道接入：只保留状态/重配，不再新建机器人；新建统一在机器人矩阵

## v1.7.2 — 2026-11-28（客户端内置控制面 + memory-eternal）

- 桌面端改为 **all-in-one**：安装包内置 `ccp.exe` 控制面 + 原版 memory-eternal 0.55.5（Node 引擎）
- 启动时自动拉起：控制面 `127.0.0.1:18787` + 记忆引擎 `127.0.0.1:18792`；退出清理
- 记忆专用：`chatbot-memory.db` + 独立 vault，原版 UI 直接打开；不改上游 memory-eternal 源码
- 数据目录：客户端本地数据目录（`control-plane/ccp.db`、`memory-eternal/`）
- 渠道/飞书/恢复接待/班次-人设解耦等 1.7.1 修复全部带入

## v1.7.1 — 2026-11-28（飞书群回复修复 + 双版本安装包）

- 飞书群 @ 真实回复：SDK 消息回调桥接回控制面循环、`oc_` 群 ID 纳入回复门禁、发送按 `bot.transport` 分流（渠道走 ChannelAdapter，QQ 保持 OneBot）
- 群主动接话：`allowed_features` 与 `group_channels.proactive_enabled` 同源；`strategy_proactive` 支持通过配置 API 设置，飞书群对齐 QQ 的 companion
- 联网：`needs_web` 覆盖「搜索/搜索一下」；开启 `web_search` 即下发工具；搜索提示后空回复/异常补发超时兜底
- 桌面端：跳转前校验 `/api/system/info`（200 且含 `chatbot-cp`），避免 8787 非控制面时直接 404
- 机器人配置：新增联网 / 主动回复 / @ 回复 / 识图 / 生成图片 / 表情包 / 语音开关（前 3 项已接入，后 4 项待接入）
- 安装包：提供在线版（downloadBootstrapper）与离线版（内置 WebView2 离线安装器）两种

## v1.7.0 — 2026-11-27（渠道全接入 · UI）

- 后端：飞书连接层改用 lark-channel-sdk 1.4.0（is_ready 为 property、SDK 独立事件循环，不再带停控制面），手写 JSON 帧保留 feishu_impl=raw 回退
- 后端：新增入站 GET /api/health 存活别名，安装 smoke 用它判活
- 依赖：channels extra 钉 lark-channel-sdk==1.4.0 / discord.py==2.7.1，constraints 钉 websockets==15.0.1
- 新增「渠道接入」页：10 平台四态（未接 / 已接 / 待审核 / 不支持），待审核与不支持给原因和替代路径，不只画灰
- 5 家真适配器动态表单：Telegram / Discord / 飞书 / 企微 / 公众号；凭证字段密码型、只回显后 4 位，留空不改已存值
- 「测试连接」四态：成功（延迟 ms）/ 凭证错 / 平台拒 / 网络不通；错误码翻成中文，原始码只放在「技术详情」里
- Webhook 回调地址一键复制：Telegram / 飞书 / 企微 / 公众号，路径可直接贴平台后台；明确标注控制面回环、公网需反代
- 桌面壳保持 GUI 子系统（PE Subsystem=2），不引入控制台窗口

## v1.6.0 — 2026-11-26（群授权 + 单机器人配置 + 拟人人设 + 合规基础）

- A-01 群授权：group_auth 8 字段，按 (group_id, bot_id) 唯一；重复新增 409；审批/撤销/过期/换绑全链路；群限额落库并在回复链路拦截；事件记 from/to、rebind 记 from_bot/to_bot
- A-02 单机器人配置：五键覆盖、revision、409+diff、字节一致回滚、四层 layers；模型/限流/字数运行时生效
- A-03 拟人人设：bots.persona 为唯一生效源；canonical proactive/on_ask/minimal；禁语、20 样本去重、预览与历史
- A-08 合规基础：群规前置、无入群私聊、2/小时招募、撤销+投诉审计、官方入口（作者梦神）、60 秒到期巡检
- UI：/v160-admin 接真实 API，U-01–U-08 8/8；默认真实 API，fixture 仅 ?demo=1
- 版本统一 1.6.0（控制面 / 桌面 / Tauri）
- 范围外：A-04–A-07 归 v1.7.0，A-09 归 v1.7.x

## v1.5.0-rc.2 — 2026-11-25（生产控制台基线 + 10 平台 + 调度台单端口）

- 控制台换生产 4,492 行页基线：10 个平台卡（QQ 个人/官方、企微、飞书、微信、抖音、小红书、快手、Telegram、Discord），4 个 ready、6 个规划中禁用
- 保留右侧「账号预览 / 群里会这样出现 / 试说一句」，不再只剩协议下拉
- 首次使用法律门禁移植到新基线：v2026-11-24-v1、勾选 + 姓名≥2、同意前不请求 `/api`、拒绝阻断
- 主控制台左侧新增「调度台」入口，指向单端口 `/channel/dispatch`（8788 提供，不依赖 8790）
- title / meta / rail-ver / About 统一 1.5.0
- MSI 固定 ProductCode `{6F3C1E2A-9B7D-4C5E-8A21-3D4F5B6C7E80}`、UpgradeCode `{234B8122-D306-539D-8DBB-AC8AC1093AF2}`，自定义 `wix/main.wxs`
- MSI 为 perMachine 注册（ALLUSERS=1，HKLM 卸载项）；升级机沿用旧 `HKCU\Software\eternal\Chatbot\InstallDir` 的 `%LOCALAPPDATA%` 路径，**干净机默认 Program Files 路径尚未验证**
- 1.2.16 覆盖升级记录：旧 HKCU 1.2.16 卸载项与旧 `uninstall.exe` 会残留，需清理；本机 1.2.16 已从 `pkg-extract` 还原

## v1.5.0 — 2026-11-25（渠道 P0 + v1.5 控制台 + 首次使用法律门禁）

- 渠道 P0：调度台任务看板、审批 content_sha256 前 6 位校验、发布/回滚链路，20 条 AC 验收
- v1.5 控制台：新调度台页面、实时动态与状态快照
- 首次使用法律门禁：展示全文，勾选「我已阅读并同意」并签署姓名后才能进入；拒绝进入阻断页
- AC-19 判定修订：生产库只判「不缩小 + schema 不变」，避免在线写入导致的误报
- 版本号统一 1.5.0（控制面 / Tauri / package）

## v1.2.0 — 2026-11-23（五页签 + 发版/测试闭环 + 桌面安装包）

- 客户端总控台补齐五页签：对话、值班、记忆、人设、运维；全部使用真实 staging 接口
- 运维页新增发版/回滚卡片：annotated tag 下拉、dry-run、强制窗口、确认词、state + steps 时间线、日志尾部 3 秒轮询
- 运维页新增测试卡片：读取既有 pytest/smoke 证据，支持在 staging 后台跑全量 pytest 并轮询结果；生产实例只读
- 发版后端新增 `/api/ops/releases`、`/api/ops/releases/status`、`/api/ops/releases/log`、`/api/ops/releases/rollback`、`/api/ops/tests`、`/api/ops/tests/run`
- 恢复 `/api/observe/events`、`/api/observe/metrics`、`/api/observe/trace/{id}`，修复对话页实时动态 404
- 修复模型下拉不显示当前 DeepSeek 模型、1280×720 下模型选择挤压输入框/发送按钮
- 机器人列表显示当前班次群名片；人设保存保留原文末尾换行
- 桌面端 Tauri 升到 1.2.0，产出 NSIS exe + msi；默认打开 `http://127.0.0.1:8787`，支持 `CCP_DESKTOP_URL` 覆盖（验收用 staging）
- 全量 pytest 224 项通过；隔离冒烟 14/14

## v1.1.2 — 2026-11-22（四班倒 + 群公告 + 交班话术）

- 四班固定角色（本机时区）：早班 06:00–12:00 小早 `xiaozao`（tarot）、中班 12:00–18:00 小绿 `xiaolv`（fortune）、晚班 18:00–24:00 小梦 `xiaomeng`（cyber-gf 合并版）、夜班 00:00–06:00 小粉 `xiaofen`（waifu-nsfw）；`alan`/`xiaoye` 不再排班
- 四份最终人设按老板规格原文落库（`personas_v112.py` + `roles_v112.sql`），`/api/personas` 与 `/api/roles/state` 只输出四个新角色
- 换班顺序改为 `set_qq_profile → set_group_card → _send_group_notice → _get_group_notice 读回逐字比对 → 群消息`；公告失败 `notice_ok=false` 但不阻断消息
- 交班群消息固定为系统拼接、≤50 字符（39/36/41/34），代码导入时断言；公告按规格第 3 节原文写入
- `notify=false` 只改昵称/名片，0 公告、0 消息；首次启动/跨班重启补当前班次公告+通知，同角色重启不重复
- fake OneBot 新增 `_send_group_notice` / `_get_group_notice` 持久化、严格 UTF-8 与 `/_notices` 证据接口
- 新增 e2e：四角色两轮连跑、公告读回、白名单隔离、notify=false、重启补发/静默

## v1.1.1-p0 — 2026-11-22（生产人设 seed + 角色标签）

- `PersonaMemory` 启动时从当前 bot 的 `memories` persona 派生三角色长人设；只更新仍是默认短文案的行，保留 40/80 字规则和身份边界，人工改过的不动
- 生产副本 rev5 原文 588 字，派生后小梦 614 / 阿岚 630 / 小夜 630；无 bot persona 或短文案时保持默认
- 记忆注入头、assistant 标签、抽取 prompt 改成当前角色名；companion 历史标签改「我：」；humanize 前缀覆盖小梦/阿岚/小夜/助手/机器人
- 修复 `roles_v111.sql` 在重启时把已派生小梦长人设改回短默认的问题

## v1.1.1 — 2026-11-22（三班倒 + 换班通知）

- 三个固定女生角色：小梦 09:00–18:00 白班、阿岚 18:00–02:00 晚班、小夜 02:00–09:00 夜班；`personas` 增加 nickname/group_card/notify/shift_*，并提供 `persona_roles` 只读视图
- 换班顺序固定 `set_qq_profile → set_group_card（白名单每群）→ 群消息`；名称失败只记日志，仍发通知；非白名单群零出站
- 新增 `role_switch_state` 幂等状态；每分钟检查；真实边界 09:00/18:00/02:00 才通知；首次启动与停机跨班启动各补一条当前值班通知，同角色重启静默
- 新增仅 127.0.0.1 的 `POST /api/roles/switch {"role_id","notify"}`，支持 notify=false 静默切换；手动切换覆盖到下一个真实边界，避免调度抢回
- 记忆命名空间跟随当前班次角色（xiaomeng/alan/xiaoye 独立）
- fake OneBot 增加 set_qq_profile / set_group_card 路由与 /_calls 调用记录
- 新增 9 条三班倒测试 + staging 8788 e2e（顺序、白名单、幂等、notify=false、跨班重启补通知、同角色静默）

## v1.1.0 — 2026-11-22（MVP1：记忆持久化 + 小梦人设）

- 新增 `CCP_MEMORY` 开关（默认 0）：开启后回复前读档案/top5 事实/最近 8 条对话，压缩到 800 字注入 system；关闭时行为与 v1.0.10 一致
- 新增 SQLite 表：personas / person_profiles / person_facts / group_facts / interaction_summaries / memory_extract_runs / deleted_facts；只新增不改旧表，迁移脚本先备份、可重复执行
- 回复发出后异步抽取严格 JSON（nickname / person_facts / group_facts / relationship_delta / todo），不阻塞回复；每群每小时 40 次、每天 300 次硬限流，失败只记日志
- 事实按 role+person+fact_key 去重，字符重叠 >0.8 合并；明确陈述 confidence=0.9、推断 0.5
- 敏感过滤覆盖手机号、身份证、银行卡、密码、精确门牌；开启记忆时入站 messages/events 落库前也脱敏
- 删除事实写墓碑并从最近对话中剔除相关句子，避免“事实删了、模型还从历史复述”
- 新增仅 127.0.0.1 可访问的管理 API：GET/PUT /api/personas、GET /api/memory/persons、GET /api/memory/facts、DELETE /api/memory/facts/{id}
- 新增 15 条记忆专项测试 + staging 8788 真机 e2e（3 次、重启持久化、删除、敏感、延迟）

## v1.0.10 — 2026-11-22

- 过滤模型偶发带出的 `<ds_safety>` 安全分类块，绝不再漏到群里
- 空头承诺拦截：只说"我去读/查一下"却没有结果时，改为明确的"抓不到 + 原因"
- DeepSeek Fetch 超时 5s → 8s，超时自动重试一次（上游当前抖动）
- 新增 sanitize_reply / looks_like_promise 回归测试

## v1.0.9 — 2026-11-22

- 修复"我联网查一下再回你"之后没有下文：删除无证据断言的替换话术，本轮必须给出答案
- 追问复用的触发词补上"功能/分析/更新/版本/介绍/项目"；"完整分析功能"这类跟进会重读最近链接再答
- 回归：staging 上 URL → 完整分析功能 两轮连续验证

## v1.0.8 — 2026-11-22

- 修复群内追问读不到链接：短追问（"你自己看看""？"）没有 URL 时，复用最近一条用户消息里的链接并重新直读，不再凭历史编造"404/不存在"
- 直读成功时清掉历史里机器人此前"查不到/没读到/404/不存在"的旧回答与无关仓库噪声，避免模型沿用错误结论
- 失败判定补充"没读到/404/不存在/没联网"；读到页面却仍说抓不到时自动重答一次，重答仍失败则用页面标题+正文摘要兜底
- 无联网回合的回复若声称"404/打不开/不存在"，拦截并改为"联网查一下"，禁止无证据断言
- 联网回合硬截止 15s -> 45s（DeepSeek 上游首字延迟当前 7-10s，15s 会砍掉正常请求）
- 新增 3 条纯函数回归测试（追问取链、失败标记、无证据断言）

## v1.0.7 · 2026-11-22

- 联网检索新增 5 个无需 Key/JS 的回落引擎：Sogou（移动结果页，GBK 自动识别）、360 搜索、头条搜索（JSON `dom`）、Yahoo、Brave HTML；每个引擎独立 parser，解析失败只记日志并继续回落
- 单引擎超时 3 秒，整次检索仍为 12 秒；结果按 URL 去重（忽略 fragment 与尾斜杠）；新增来源 URL 公网校验，保留 http/https、内网/回环/`.local` 拒绝与逐跳重定向复检
- smoke S13 改为 Start/Health 必须 enabled、Announce 只需注册（允许 disabled），消除与 S12“公告保持关闭”的矛盾
- 联网消息含 URL 时先服务端直读（GitHub API 优先，其他公网 URL 走受控 HTML），直读失败才让模型补读；再失败按仓库名/标题搜索；两者都没有就明确说“抓不到 + 原因”，不再贴无关结果或含糊说“查不到”
- 查询词剔除 URL 与 `@昵称`，GitHub 链接优先用 `owner/repo + tag`；来源只保留目标仓库/目标站点的实读或正文实引结果，无关搜索命中一律丢弃
- 修复纯文本 `@小梦` / `＠小梦` 未被识别为 `at_me`（OneBot 只有 text 段时）；支持 bot 名称、昵称、`config.at_names/aliases` 与 QQ 号
- 新增 `CCP_WEB_INSECURE_TLS=1` 仅供本机自签/抓包环境，生产默认校验证书
- 测试：autoreply_web 20 passed；staging 8788 假 OneBot 原话 e2e 连续 3 次通过（engine=direct_http、elapsed≈1.2s、sources=1）

## v1.0.6 · 2026-11-21

- 新增冷场主动开话题：群静默 25 分钟后按 1–2 小时随机窗开口；没人接退避 4–10、8–20、12–24 小时；23:00–08:00 不发；每群每天最多 3 条
- 主动开场优先用最近聊天生成，失败回落 30 条句池；统一过滤客服腔与群发问候
- 群回复拆条：超过 45 字按句子拆 2 条，间隔 0.8–1.5 秒
- 群回复引用：@ 或提问时引用触发消息；@ 与正文仍在首条
- 新增 data/companion.json，可调静默阈值、日上限、随机窗、时段
- 测试：19 条决策单测 + 3 条假 DB/AI 端到端；全量 100 passed / 5 条登记基线
- 新增联网检索：DeepSeek Search 主引擎（同 key，结构化结果+正文，约 0.005 元/次），Bing/百度/DDG 回落；SSRF 防护、8 秒预算、来源 URL 强制引用；回答承认查不到时强制补搜一次；`CCP_WEB_SEARCH=1` 或 bot config `web_search` 开启

## v1.0.5 · 2026-11-21

- 新增 companion 陪聊策略：有人说话按 50% 概率接一句，150 秒冷却、5 次/小时、30 次/天
- 提问优先：识别为提问的消息不受陪聊冷却与频控影响，必答
- 防误触：bot 消息、/ 与 ! 命令、纯 CQ 媒体、@ 他人一律不接；@ 自己必回
- 防连回：同一人连续 3 条只回 1 条，之后 10 分钟内不再接该用户
- 夜间 23:00–08:00 只回 @，不主动陪聊
- 人格与去 AI 味：群提示词升级为「小梦」常驻成员，默认 40 字、技术步骤最多 80 字，禁客服腔与总结句
- 文档：docs/ops/companion-playbook.md（陪聊 SOP 与 30 个开场）、docs/persona/humanize-rules.md（30 条禁语 + 30 组改写 + 10 条判定）

## v1.0.4 · 2026-11-21

- paused 期间入站照常入库（skipped=paused），恢复后不补发
- 新增 silent_bot 静默告警：30 分钟窗口有 @ 零出站触发 P1，恢复自愈
- 新增 paused_missed 按 bot/天统计
- 冻结 prod-stable-v1.0.3，新增 staging 8788 验收与 02:00–04:00 替换/回滚流程

## v1.0.3 · 2026-11-21

- 新增公告执行器：`announce_fires` 幂等表、每会话 3 次重试（1/2/3s 退避）、同日不重发；默认关闭
- 新增告警出口：`logs/alerts.jsonl` + 桌面通知 + 可选 QQ 私聊（默认仅 P0 且关闭）
- 修复 `inbound_timeout` 计时位置：从路由入队改到 adapter worker（入队→写库），否则阈值永不命中（回滚点 `61938d6`）
- QQ 私聊告警不再内置 uin，必须显式配置 `CCP_ALERT_QQ_UIN` 或 `config/alert_rules.json`
- 看门狗合并 P0 退避：连续 3 次探活失败才重启，告警/恢复接同一状态机
- 告警规则默认内置；本地覆盖放 `config/alert_rules.json`（不入库）或用 `CCP_ALERT_RULES` 指绝对路径

## v1.0.2 · 2026-11-21

- 系统日志从「设置」移到顶部导航（对话 / 防撤回 / 系统日志 / 设置）
- 日志面板：级别筛选、暂停、刷新、清空视图、3 秒自动刷新
- Python 侧子进程统一隐藏控制台（驱动、powershell、schtasks、taskkill）

## v1.0.1 · 2026-11-21

- 系统日志 UI（进程内环形缓冲 1500 条，GET /api/logs）
- 彻底不弹 cmd 黑框：CREATE_NO_WINDOW + STARTF_USESHOWWINDOW
- 版本统一 1.0.1

## v1.0.0 · 2026-11-21

- 首个正式版
- 内置驱动（SnowLuma / OneBot v11）：一键安装/启停/卸载，不弹黑框
- 模型分层：内置/本地 vs 外部厂商，密钥按厂商存、掩码可见、按机器人选模型
- 对话策略：静默 / 被动 @ / 全量 / 主动答疑 / 值班活跃
- 角色：管家、值班客服，含值班时段
- 公告：立即 + 每日定时
- 效果看板：收发量 / AI 调用 / 延迟 / 策略命中 / 模型分布
- MCP 81 工具、HTTP API 67 操作、OpenAPI/Swagger
- 多账号：创建时选择、已建机器人可切换、按账号同步群列表

## v0.3.0 · 2026-11（历史）

- 桌面端 Tauri + sidecar，托盘、自启、无黑框
- 内置驱动载荷随安装包
- 重命名为 Chatbot
