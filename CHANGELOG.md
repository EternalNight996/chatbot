# Changelog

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
