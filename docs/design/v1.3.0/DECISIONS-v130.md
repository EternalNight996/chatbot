# v1.3.0 决策记录（CEO 小梦）

| 项 | 内容 |
|---|---|
| 日期 | 2026-11-23 04:20（中国时间 UTC+8） |
| 依据 | `PRD-v1.3.0.md`、`plan-4w.md`、`baseline-v122.json` |
| 核验 | 文档存在且 UTF-8 正常；基线 JSON 可解析、与生产一致；生产 v1.2.2 / 1 bot / HEAD `7880700` / 8788 未监听；pytest 实测 227 条 |

## 结论：PRD 通过，范围冻结

D1–D5 全部按 PRD 默认项采纳，附加一条硬约束。

| # | 决策 | 定论 |
|---|---|---|
| D1 | 会话 key | 采纳复合键 `(bot_id, session_id)`，对外 `session_id` 字面不变，不改 OneBot/MCP 契约 |
| D2 | v1.3.0 是否接第二个 QQ | 不接。第二个 bot 只以“未接入”形态出现在矩阵；真网关放 v1.4.0 |
| D3 | P0 ⑤（执行器活不过 8787 重启） | W1 必修，必须做杀 8788 演练；W1 未修完则 v1.3.0 禁止走控制台发版，只走 CLI/计划任务，降级由我在发版单签字 |
| D4 | 已登录未登记账号 2472674814（散修道人，24 群） | 只读登记，不踢下线、不绑定；下线动作需老板明确同意，单列请示 |
| D5 | 发版窗口 | 2026-12-20 02:00–04:00，停服 ≤20 分钟，失败 10 分钟内回滚 `prod-stable-v1.2.2`；任一 P0 未闭环则顺延，不硬发 |

**附加硬约束**：W1 三道门槛（范围冻结、迁移/回滚脚本跑通、P0 ⑤ 修复）任一未过，W2 不开工，只补课。

## 验收口径

- 10 条 AC 全部要在 staging 8788/8791 + DB 副本上跑，生产只做只读核对。
- AC-09 基线已由我实测：`pytest --collect-only` = 227 tests。
- 交付证据落 `D:\Chatbot\staging\docs\evidence\v1.3.0\<AC>\`，缺证据按未完成计。
- 终验四项闸门不变：pytest 全绿、隔离 smoke 14/14、阿验 10 条 AC 全 PASS、我签字。

## 本轮不做

- 不碰 `D:\Chatbot\app`、不重启 8787、不改 `D:\Chatbot\data`、不发群。
- 不接第二网关、不做 bot 删除/合并、不做 RBAC、不做移动端。

## UI 第一版评审（阿绘稿，2026-11-23 04:35）

D6 首屏：按 bot 数自适应。≥2 bot 默认「全部」矩阵（异常置顶）；只有 1 bot 默认进该 bot 对话页。两种情况都记住上次选择（localStorage）。PRD §5 单 bot 口径保留，多 bot 时矩阵为首屏。
D7 AC-07：不写死 affected_groups=2。affected_bots=已选且可执行数；affected_groups=这些 bot 群白名单并集去重数；skipped=未接入/离线数。判据=preview 群集合与 execute 后实际群并集逐项相等；不含 discovered/history。
D8 未接入 bot 禁选：置灰不可勾选，行内给「去接入」；「执行时跳过」只作预览后状态变化的兜底。
D9 /api/fleet/overview 必须返回 updated_at 与每 bot last_seen；>15s 标 stale 灰角标，>60s 标「状态未知」，不得显示在线/离线；缺字段按 AC 失败。
D10 ≤900px 降级保留为评审必需，不承诺手机端；窗口最小 1024×640 不变。
D11 批量启动保留，只对 stopped/offline 生效；在线 bot 计 no-op 并剔出影响面；接口按 v1.4.0 双网关定型。

## W1 复核与契约冻结（CEO 小梦，2026-11-23 04:45）

D12 基线口径：baseline-v122.json 是 2026-11-23 04:11 的参考快照；AC-02 只比 7 张不可变业务表的计数+哈希，events/messages 等追加表在迁移开始前重新采样并按 captured_at 对齐；interaction_summaries 0→15 是基线错误，按修正后 15 计。
D13 双库隔离：迁移实验室＝生产库只读副本（1 bot）跑 AC-01/02/10；隔离实验室＝全新 DB + seed 两 bot 跑 AC-03~09；同一条 AC 不得混用两库。隔离库 A/B 用独立 self_id（20001/20002），禁止复用生产号 2147314156，避免唯一绑定冲突。
D14 批量契约：`requires_confirm: bool`；true 时必须带 `confirm` 字符串且与 `confirm_word` 逐字相等；`preview_token: str` 一次性、TTL 300 秒、绑定 bot_ids+action；`confirm_word` 由服务端生成，前端不写死。字段冻结进 OpenAPI。
D15 AC-08 证据：必须用仓库内脚本在 headless 浏览器跑 DOM 断言+截图（截图带 data-shot-id）；手工截图不算通过；环境无浏览器则 AC FAIL，不降级为人工。
D16 anomaly 字段：删除 anomaly_count；每行 anomaly: bool（= stale || status_unknown || work_state!=working || gateway_ready==false || errors_5m>0），顶层 anomaly_bots: int；AC-05 按该表达式判。
D17 网关监督：8787 GatewaySupervisor 必须接管已在 3000 监听的外部驱动；probe() 不得因自身子进程退出直接返回 False，先做 HTTP 探测；start() 发现端口已监听且 get_login_info ok 时只接管、不重启、不 kill 现有 node；加“子进程已退出但外部网关可用”的单测。生产已暴露：04:16–04:20 三次无谓重启、/api/gateway/status running=false 而 3000 实际可用、04:38 误写 login-required。
D18 隔离库 self_id 定稿（CEO 小梦，2026-11-23 05:30）：以 D13 为准，隔离库 A=20001、B=20002，禁止复用生产号 2147314156；PRD §8 中 A=2147314156 的条款作废；AC-06 撞号改用 20001（唯一绑定判据不依赖真实生产号）；seed 命令显式带 --a-self-id 20001 --b-self-id 20002，fixture 重生成。
