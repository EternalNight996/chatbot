# v1.3.0 四周迭代计划（2026-11-23 ~ 2026-12-20）

| 项目 | 内容 |
|---|---|
| 计划版本 | v1.3.0-PLAN-1 |
| 周期 | 4 周，2026-11-23（周一）~ 2026-12-20（周日） |
| 生产基线 | **v1.2.2** / `7880700` / tag `prod-stable-v1.2.2` |
| 目标版本 | v1.3.0（多 bot 数据隔离 + 全局选择器 + 全量矩阵 + 唯一绑定） |
| 发版窗口 | 2026-12-20 02:00–04:00（中国时间 UTC+8），失败 10 分钟内回滚 v1.2.2 |
| 终验 | 小梦（CEO） |
| 计划 owner | 阿策（产品经理） |
| 关联 PRD | `D:\Chatbot\staging\docs\design\v1.3.0\PRD-v1.3.0.md` |
| 基线快照 | `D:\Chatbot\staging\docs\design\v1.3.0\baseline-v122.json` |

## 0. 结论先行

1. **W1 的三条硬门槛**：冻结范围、迁移/回滚脚本先跑通、修 P0 ⑤（执行器活不过 8787 重启）。这三件不完成，W2 不开工。
2. **v1.3.0 不接第二个真实 QQ**。第二网关、驱动生命周期、端口分配放 v1.4.0；v1.3.0 只让第二个 bot 以“未接入”形态出现在矩阵里。
3. **关键路径**：W1-03 迁移脚本 → W1-04 P0 ⑤ → W2-01 数据层 → W2-02 API 隔离 → W2-03 契约 → W2-08 verify/接管 → W3-01/02/03 UI → W3-08 D6–D11 落地 → W4-01/02 回归 → W4-09 D6–D11 复审 → W4-05 验收 → W4-06 终验 → W4-07 发版。
4. **缓冲**：12/18–12/19 只做回归和演练，不加新功能；任何 P0 未闭环，12/20 窗口顺延，不硬发。
5. **发版问题 ⑤ 已修**：`dcbf4af` + W1-04 杀 8788 演练通过（证据 `D:\Chatbot\staging\docs\evidence\v1.3.0\W1-04\`）。若本版本回归失败，v1.3.0 仍禁止走控制台发版，只能 CLI/计划任务，且 CEO 需在发版单上签字确认这个降级。

## 1. 团队与职责

| 角色 | 人 | 负责 | 不负责 |
|---|---|---|---|
| 产品/主管 | 阿策 | PRD、范围、验收标准、排期、周报、发版判定 | 不写生产代码、不改生产配置 |
| UI/UX | 阿绘 | 顶栏、矩阵、单 bot 五页签、批量预览、撞号提示、运维分层 | 不写后端、不发版 |
| 后端/控制面 | 阿拓 | 迁移/回滚脚本、schema、API、租户隔离、唯一绑定、P0 ⑤ | 不做 UI 视觉、不改生产 |
| 客户端/发版 | 阿构 | 前端实现、桌面端、RC 构建、发版/回滚执行 | 不改后端契约、不跳闸门 |
| QA | 阿验 | 测试计划、AC 映射、隔离 smoke、pytest、验收报告 | 不做产品决策、不改生产 |
| 终验 | 小梦 | 范围/预算/窗口批准、终验签字 | 不替代 QA 执行 |

## 2. 里程碑

| 里程碑 | 日期 | 交付物 | 闸门 |
|---|---|---|---|
| M0 范围冻结 | 11/23 | PRD v1.3.0-PRD-1 + 本计划 | 小梦评审通过 |
| M1 迁移与 P0 ⑤ 可演示 | 11/29 | 迁移/回滚 dry-run 报告 + 执行器重启演练 | 阿策/阿验 现场看 |
| M2 数据层/API 隔离 | 12/06 | staging 两 bot 隔离通过 + 契约冻结 | AC-01~04 预演 PASS |
| M3 UI 闭环 | 12/13 | 矩阵/批量/运维拆分/撞号 UX | AC-05~08 预演 PASS |
| M4 RC | 12/18 | v1.3.0-rc1 + 全量回归 + 验收报告 | AC-01~10 全 PASS |
| M5 终验 | 12/19 | CEO 签字 go/no-go | 四项发版闸门齐 |
| M6 发版 | 12/20 02:00–04:00 | prod-stable-v1.3.0 | 失败 10 分钟内回滚 |

## 3. 第 1 周（11/23–11/29）：本周把 v1.3.0 拆到人

### 3.1 本周任务表

| ID | 任务 | Owner | 依赖 | 完成定义（DoD） |
|---|---|---|---|---|
| W1-01 | PRD/范围冻结会 | 阿策 | 小梦时间 | 10 条 AC、非目标、P0/P1 逐条过会；小梦口头/书面确认；PRD 状态改“已冻结”；范围变更走变更单 |
| W1-02 | 生产/staging schema 差异清单 + 迁移基线 | 阿拓 | W1-01 | 产出 `schema-diff-v122.md`：9 张表逐表列“现键/新键/回填列/索引”；`baseline-v122.json` 计数/哈希与 PRD 附录 A 一致；只读，不改生产 |
| W1-03 | 迁移脚本 v0 + 回滚脚本 v0 | 阿拓 | W1-02 | `migrate_v130_multibot.py` 支持 `--dry-run/--apply/--check`；`rollback_v130_multibot.py` 支持 `--apply`；在 staging 副本上 apply→rollback→apply 三次通过；4 条 pytest（结构/计数/幂等/回滚）；报告 JSON 落盘 |
| W1-04 | P0 ⑤：执行器脱离控制面并可在重启后接管（8787/8788 同代码路径） | 阿拓 | W1-01 | 在 staging 8788 起一个 90 秒测试执行器（或 staging 发版）；第 10 秒杀 8788；执行器继续跑完；重启 8788 后 UI 能读到同一 `release_id`/pid/状态；不产生第二个执行器；lock 串行；证据含日志/进程树/状态 JSON。生产 8787 只在发版窗口演练，W1 不碰生产 |
| W1-05 | 交互稿：顶栏/矩阵/单 bot/批量/运维分层 | 阿绘 | W1-01 | 1280×720 稿；覆盖 PRD 第 5 节 13 个状态；矩阵 7 列；异常置顶；批量默认不选；撞号内联错误；运维 instance/bot 两段；阿策评审通过 |
| W1-06 | 测试计划与 AC 映射 | 阿验 | W1-01 | 10 条 AC 每条有：前置数据、命令、通过判据、证据目录；无命令的 AC 退回重写；列出需要造的 2 bot fixture |
| W1-07 | staging 2-bot fixture | 阿验 | W1-02 | `seed_two_bots.py` 在 staging 造 A（已接入，群 984074316）+ B（未接入，0 群）；8788 起服；`/api/fleet/bots` 返回 2；不碰 8787/生产库 |
| W1-08 | W1 评审与 W2 开工判定 | 阿策 | W1-01~07 | 周五 18:00 周报：完成/未完成/阻塞/证据路径；W1-03/04 任一未过，W2 只做补课，不开新功能 |

### 3.2 本周日历（建议）

| 日期 | 上午 | 下午 | 当日出口 |
|---|---|---|---|
| 11/23 周一 | W1-01 范围会；W1-02 基线 | W1-03 脚本骨架；W1-05 线框 | PRD 冻结；基线 JSON |
| 11/24 周二 | W1-03 dry-run 首版 | W1-06 测试计划；W1-07 fixture | 迁移 dry-run 报告 v0 |
| 11/25 周三 | W1-03 回滚脚本 | W1-04 复现 ⑤；W1-05 评审 | ⑤ 复现录屏/日志 |
| 11/26 周四 | W1-04 修复方案评审 | W1-07 两 bot 起服 | 修复方案签字 |
| 11/27 周五 | W1-04 编码/单测 | W1-03 副本三连跑 | 周报；W2 go/no-go |
| 11/28 周六 | W1-04 杀 8787 演练 | W1-03 回滚演练 | ⑤ 演练证据 |
| 11/29 周日 | 缓冲/补课 | W1-08 评审 | W2 开工单 |

### 3.3 本周证据路径

- 迁移报告：`D:\Chatbot\staging\docs\design\v1.3.0\migrate-report-w1.json`
- 回滚报告：`D:\Chatbot\staging\docs\design\v1.3.0\rollback-report-w1.json`
- P0 ⑤ 演练：`D:\Chatbot\staging\docs\evidence\v1.3.0\W1-04\`（进程树、`release-status.json`、8787 重启前后截图、执行器日志）
- 交互稿：`D:\Chatbot\staging\docs\design\v1.3.0\wireframe-v130\`
- 测试计划：`D:\Chatbot\staging\docs\design\v1.3.0\test-plan-v130.md`

## 4. 第 2 周（11/30–12/06）：数据层与 API 隔离

| ID | 任务 | Owner | 依赖 | 完成定义（DoD） |
|---|---|---|---|---|
| W2-01 | staging 执行 v1.3.0 迁移 | 阿拓 | W1-03 | AC-01/AC-02 在 staging 通过；9 表 `bot_id` 非空；复合键/索引齐；报告 `ok=true` |
| W2-02 | 数据访问层全部加 `bot_id` | 阿拓 | W2-01 | `persona_memory`、`autoreply`、`shift_roles`、`chat_settings`、`memory` 所有读写带 bot 作用域；grep 清单 0 条未加；单测覆盖 |
| W2-03 | API 契约：bot_id、overview、bulk、唯一绑定 | 阿拓 | W2-01 | OpenAPI 出现 `/api/fleet/overview`、`/api/fleet/bulk/preview` / `/api/fleet/bulk/execute`、`/api/bots/{id}/gateway`；缺 bot_id 在多 bot 时 400；撞号 409；已登录未登记账号 409 `qq_logged_in_unbound`；契约测试通过 |
| W2-04 | 隔离专项测试 | 阿验 | W2-02 | AC-03/AC-04 通过；同群 A/B 交错 20 次 `leaks=0`；人设/事实/班次/提示词四项都有断言 |
| W2-05 | 生产库副本迁移/回滚演练 | 阿验 | W2-01 | 用生产 DB 副本连续 2 次 apply→verify→rollback→verify；计数/哈希全等；报告和耗时落盘 |
| W2-06 | 顶栏 + 单 bot 五页签骨架 | 阿构（阿绘设计支持） | W1-05 | `?bot=` 写入 URL 和本地；刷新保持；A/B 切换五页签数据跟随；1280×720 不跳布局 |
| W2-07 | 代码评审门禁：禁止无 bot_id 查询 | 阿策 | W2-02 | 逐文件 review；例外必须有注释和截止版本；评审记录进 `review-v130.md` |
| W2-08 | `verify_v130.py` 7 子命令 + 外部网关接管 + 全量 pytest | 阿拓 | W1-04/W2-03 | 提交 `bb269ba`；`schema/backfill/rollback/isolation/fleet/binding/bulk` 7 子命令全部 exit=0；GatewaySupervisor 接管已在外部监听的驱动（`adopted=true`、`pid=null`、不 kill 不重启现有 node，8788 重启后仍接管）；`pytest -q` 238 passed / 0 failed；证据 `docs\evidence\v1.3.0\W2-08\`（`verify-commands.txt`、`gateway-takeover.json`、`pytest-full.txt`） |

**W2 出口**：M2 演示：两个 bot 在同一群，提示词/人设/记忆/班次互不串；API 400/409 可复现；迁移报告可读。

## 5. 第 3 周（12/07–12/13）：UI 闭环

| ID | 任务 | Owner | 依赖 | 完成定义（DoD） |
|---|---|---|---|---|
| W3-01 | “全部”矩阵 UI | 阿构 | W2-03/06 | AC-05 通过；7 列 + 异常置顶；5 秒刷新；状态过期显示“未知”；点行进单 bot |
| W3-02 | 批量预览/执行 UI | 阿构 | W2-03 | AC-07 通过；默认 0 勾选；预览影响面；确认词；token 一次性；逐 bot 结果 |
| W3-03 | 运维页实例/bot 分层 | 阿构（阿绘视觉支持） | W2-03 | AC-08 通过；`data-ops-scope` 分段；生产实例只读；无字段混排 |
| W3-04 | 撞号错误 UX | 阿绘（阿构实现支持） | W2-03 | 409 内联错误显示已绑 bot 名称+ID；保留输入；不覆盖；有截图 |
| W3-05 | v1.3.0 e2e 套件 | 阿验 | W3-01~04 | 12 条 e2e：矩阵/单 bot/批量/撞号/运维/未接入/状态过期；8788 全绿；截图归档 |
| W3-06 | 隔离 smoke 改多 bot | 阿验（阿拓支持） | W2-01 | `smoke_isolated.py` S10 从“1 bot”改为“≥2 bot + duty≥1 + dup_account=0”；14/14；真实群 delta=0 |
| W3-07 | W3 评审 | 阿策 | W3-01~06 | 周报；P1 是否砍“批量公告”由阿策定；W4 只做回归，不加功能 |
| W3-08 | D6–D11 决策落地（跨 W3–W4） | 阿绘（实现）/ 阿验（验证） | W2-03 三接口 | `overview` / `bulk/preview` / `bulk/execute` 三接口就绪后真数据联调，不接 mock；D6 单 bot 与 ≥2 bot 首屏两态 + localStorage 记忆；D7 preview 与 execute 影响面按群集合逐项相等，不写死数字；D8 未接入置灰 +「去接入」；D9 `updated_at`/`last_seen` 与 15s/60s 三档；D10 1280×720 与 ≤900px 降级、最小窗口 1024×640；D11 批量启动只对 stopped/offline 生效、在线计 no-op；`docs\design\v1.3.0\ui\shots\01–19` 19 张截图对应状态全部复现；证据落 `docs\evidence\v1.3.0\W3-08\`；阿验签字 |

**W3 出口**：M3 演示：老板从“全部”看到 A 在线/B 未接入；点 B 绑定撞号有提示；批量停用默认不选、预览后执行；运维两层不混。

## 6. 第 4 周（12/14–12/20）：回归、演练、发版

| ID | 任务 | Owner | 依赖 | 完成定义（DoD） |
|---|---|---|---|---|
| W4-01 | 全量 pytest | 阿验 | W3 | `0 failed`，`passed >= 227`；新增 v1.3.0 测试 ≥25 条；日志 `pytest-v130.txt` |
| W4-02 | 单 bot 行为回归 | 阿验 | W3 | 与 v1.2.2 对比：五页签、四班倒、公告、防撤回、记忆、人设保存、群白名单全部不变；差异报告 0 个 P0/P1 |
| W4-03 | 生产库副本发版演练 | 阿验（阿拓支持） | W2-05 | 连续 2 次：停服→迁移→起服→smoke→回滚；停服 ≤20 分钟、回滚 ≤10 分钟；计时表+日志 |
| W4-04 | RC1 构建与 tag | 阿构 | W4-01 | `v1.3.0-rc1` annotated tag；CHANGELOG 写清 v1.3.0；桌面 NSIS/MSI 构建；干净 VM 安装并打开 8788 |
| W4-09 | D6–D11 复审（19 态真数据重放） | 阿验 | W3-08, W4-01 | 在 8788 真数据下按 `ui/shots/01–19` 逐张重放，19/19 状态一致；preview 与 execute 影响面集合差为空；D9 fresh/stale/unknown 三档复测通过；结论写入 W4-05 验收报告，FAIL 项给复现步骤 |
| W4-05 | 验收报告 | 阿验 | W4-02~04,09 | 10 条 AC 逐条 PASS/FAIL；每条带命令、输出、绝对路径；FAIL 必须给复现步骤；含 D6–D11 复审结论 |
| W4-06 | CEO 终验 | 小梦 | W4-05 | 四项闸门齐；签字 go/no-go；确认 12/20 02:00–04:00 窗口 |
| W4-07 | 生产发版 v1.3.0 | 阿构 | W4-06 | 窗口内执行；`prod-stable-v1.3.0` annotated tag；生产 smoke 14/14；回滚点 v1.2.2；发版记录归档 |
| W4-08 | 发版后 24h 观察 | 阿策（阿验支持） | W4-07 | 0 P0/P1；错误率不超过 v1.2.2 基线；bot 在线/群数/班次正常；观察报告 |

**W4 出口**：M6 发版完成，或窗口内回滚 v1.2.2 并给出事故报告。

## 7. 发版闸门与证据

### 7.1 四项闸门（缺一不发）

1. **pytest 全绿**：`0 failed`，`passed >= 227`；新增测试 ≥25；日志 `D:\Chatbot\staging\docs\evidence\v1.3.0\pytest.txt`。
2. **隔离 smoke 14/14 + 生产 smoke 14/14**：隔离用 2 bot，S10 `bots=2 duty>=1 dup_account=0`；生产发版后 8787 上再跑一次。
3. **阿验报告**：10 条 AC 全 PASS；每条有命令输出和绝对路径；无“未验证”项。
4. **小梦终验**：发版单签字；确认窗口、回滚点、值班人。

### 7.2 证据目录规范

```
D:\Chatbot\staging\docs\evidence\v1.3.0\
  AC-01\ ... AC-10\
  W1-04\ (P0 ⑤ 演练)
  pytest.txt
  smoke-isolated.txt
  smoke-prod.txt
  migration\ (报告+日志)
  rollback\ (报告+日志)
  screenshots\
```

### 7.3 失败处理

- 迁移失败：不提交，按 PRD 6.4 回滚；报告写 `failed_at`、`error`、`integrity_check`。
- 发版失败：10 分钟内切回 `prod-stable-v1.2.2` + 恢复迁移前 DB；小梦知情。
- 发版后 24h 出现 P0：立即回滚，不等下个窗口；阿策出事故报告。

## 8. 五个发版问题逐条判定

> 判定口径：**已修** = 代码/脚本已落地且有运行或提交证据；**未修** = 代码路径仍存在；**需复验** = 已修但缺本版本回归。每条都给证据路径，便于阿验复跑。

| # | 问题 | 判定 | 证据（提交/文件:行/运行日志） | v1.3.0 复验动作 |
|---|---|---|---|---|
| ① | git 一行 stderr 被当终止错误 | **已修** | `D:\Chatbot\ops\release.ps1:25-32` 新增 `Invoke-Native`：`$ErrorActionPreference='Continue'`、`*>>` 重定向、用 `$LASTEXITCODE` 判定；`D:\Chatbot\run\release-20261123-034910.log` 里仍有 `NativeCommandError`（`Previous HEAD...`），但 `2026-11-23 03:52:20 step promote ok=True exit=0`。文件 SHA256 `D17ED105C3202E549FE4115F4C938910D4965F5AFF031EF655E2B977BA26BF96` | v1.3.0 dry-run 跑一次含 git stderr 的发版，断言 stderr 只记录、exit 0、任务不中断 |
| ② | 控制台占日志文件锁 | **已修** | 提交 `7880700` `fix(ops): separate console log from release executor log`；`D:\Chatbot\app\src\ccp\services\releases.py:321` 执行器日志 `release-<id>.log`，`:336-346` 控制台日志 `release-<id>.console.log`，Popen stdout 指向 console 文件；修复前失败证据 `D:\Chatbot\run\release-20261123-034428.log` 03:44:29“文件正由另一进程使用”；修复后 `release-20261123-035218.console.log` 0 字节、`release-20261123-035218.log` 3983 字节，两文件并存且无共享冲突 | v1.3.0 dry-run 检查两个日志路径不同、都有内容/可读、无 sharing violation |
| ③ | 服务未监听就 smoke | **已修** | 提交 `e2af1e2` `fix(deploy): deploy_gate 参数顺序 + 等网关就绪`；`D:\Chatbot\app\scripts\promote_stable.ps1:100-109` 先等 `/api/gateway/status.ready`（最多 60s），再 verify/smoke；`D:\Chatbot\ops\release.ps1:157-175` 先等 `/api/system/info.version == 目标版本`（最多 120s），再跑 smoke；运行证据 `release-20261123-034910.log` 在 wait-ready 失败后直接回滚，没有对未就绪服务跑 smoke | v1.3.0 在 staging 先停 8788 再起，断言 smoke 只在 version 匹配后开始；记录首条 smoke 时间 |
| ④ | S10 写死只能 1 个 bot | **已修（生产 smoke + 隔离 smoke）** | 提交 `f676d9a` `fix(smoke): multi-bot duty gate and 1.2.1`；`D:\Chatbot\app\scripts\smoke.ps1:117-132` 删除 `items.Count -eq 1`，改为 `badStates`/`dutyBots`/`dupAccounts`；生产证据 `D:\Chatbot\run\smoke-final-122.log`：`S10 PASS ... [bots=2 duty=1 bad_state=0 dup_account=0]`、`SMOKE 14/14 passed`。隔离侧 `scripts/smoke_isolated.py:350` 已改为 `fleet has >=2 bots`，证据 `docs\evidence\v1.3.0\AC-09\smoke-isolated-2bot.txt`：`S10 PASS ... [bots=2 duty=1 dup_account=0]`、`SMOKE 14/14 passed` | 发版前生产/隔离各再跑一次 14/14，S10 均输出 `bots>=2` |
| ⑤ | 控制台拉起的执行器活不过 8787 重启 | **已修** | 提交 `dcbf4af` `fix(v130): W1-03 migration/rollback tooling + W1-04 detached release executor`：执行器独立进程组/作业对象、`release_id+pid+log` 持久化、控制面启动接管、lock 串行；杀 8788 演练通过（第 10 秒杀 8788，执行器跑完，重启后读同一 `release_id`/pid，无第二执行器）；证据 `D:\Chatbot\staging\docs\evidence\v1.3.0\W1-04\`（`README.md`、`kill-result.json`、`release-status-after-restart.json`、`executor-count.txt`、三张 ops 截图） | v1.3.0 复跑同一演练并留证据；生产 8787 只在发版窗口演练 |

**五个问题的总结论**：①②③④⑤ 均已有代码/运行证据，⑤ 由 `dcbf4af` 修复并完成杀 8788 演练（`docs\evidence\v1.3.0\W1-04\`），v1.3.0 发版不再因 ⑤ 降级。不要把 v1.2.3 当已上线：`prod-stable-v1.2.3` 指向 `8f72f8a`，不在生产 HEAD `7880700` 上。

## 9. 需要小梦/老板拍板的 5 个决策

| # | 决策 | 选项 | 默认（推荐） | 不拍板的后果 |
|---|---|---|---|---|
| D1 | 会话 key 怎么加 bot 维度 | A. 复合键 `(bot_id, session_id)`，对外 `session_id` 不变；B. 字面前缀 `bot:<id>:qq:group:<gid>` | **A**：不破坏 OneBot/MCP 解析，隔离效果等价；B 需重构适配器和外部契约 | 开发无法冻结 `chat_settings`/API 契约，W2 阻塞 |
| D2 | v1.3.0 是否接第二个真实 QQ | A. 不接，只显示“未接入”；B. 本版本接第二网关 | **A**：v1.3.0 聚焦数据隔离；第二网关 v1.4.0；B 至少加 2 周，且要驱动/端口/进程管理 | 范围膨胀，12/20 发不出去 |
| D3 | P0 ⑤ 怎么处理 | A. W1 修复，控制台发版；B. 不修，v1.3.0 只用 CLI/计划任务发版 | **A**：W1-04 修复+重启演练；B 作为兜底，但发版单需 CEO 签字 | 控制台发版仍可能中断/状态卡死，v1.3.0 发版风险不可控 |
| D4 | 第二个已登录 QQ 2472674814 怎么处理 | A. 只读记录，确认归属前不踢；B. 维护窗口强制退出 | **A**：它无 bot 记录但有 24 群，误踢会影响个人账号；先确认再处理 | 可能误绑/误发到 24 个群；或误踢老板账号 |
| D5 | 发版窗口与回滚容忍 | A. 12/20 02:00–04:00，停服 ≤20 分钟，失败 ≤10 分钟回滚 v1.2.2；B. 另定窗口 | **A**：符合现有 02:00–04:00 规范；B 需重排 CEO 时间 | 窗口未定，RC 无法排期；回滚超时会丢窗口内消息 |

## 10. 周报模板（每周五 18:00 发给小梦）

```markdown
# v1.3.0 周报 W<N>（YYYY-MM-DD）
## 完成
| 项 | 证据路径 | 命令/输出摘要 |
## 未完成
| 项 | 原因 | 补课日期 | Owner |
## 阻塞
| 项 | 需要谁 | 需要什么决定 | 默认选项 |
## 下周计划
| 任务 | Owner | DoD |
## 风险变化
```

**规则**：没有命令输出、提交 SHA、日志或截图绝对路径的项，一律标“未验证”，不能算完成。

## 附录：任务总览与关键路径

| 周 | 任务数 | 出口 |
|---|---|---|
| W1 | 8 | 迁移/回滚可演示；⑤ 修复演练；范围冻结 |
| W2 | 8 | 数据/API 隔离；两 bot 同群不串；verify/网关接管可复跑 |
| W3 | 8 | 矩阵/批量/运维/撞号 UI 闭环；D6–D11 落地 |
| W4 | 9 | RC/验收/终验/发版/观察；D6–D11 复审 |

**关键路径**：W1-03 → W1-04 → W2-01 → W2-02 → W2-03 → W2-08 → W3-01/02/03 → W3-08 → W4-01/02 → W4-09 → W4-05 → W4-06 → W4-07。

**最早可发版日**：2026-12-20；**最晚回滚日**：2026-12-20 04:00；**下一版本**：v1.4.0（第二网关/多驱动/端口分配），不在本计划内。
