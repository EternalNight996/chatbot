# Changelog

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
