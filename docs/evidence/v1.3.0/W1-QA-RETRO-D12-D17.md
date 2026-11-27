# W1 QA 补课交付：D12–D17 同步 + S10 2-bot + AC-01/02/10 冻结字节复跑

| 项 | 内容 |
|---|---|
| 日期 | 2026-11-23 05:00（中国时间 UTC+8） |
| 执行 | 阿验（QA） |
| 依据 | `DECISIONS-v130.md` D12–D17（04:45 追加）、`test-plan-v130.md` v1.3.0-QA-PLAN-2、`ac-defects-v130.md` 05:05 修订 |
| 代码基线 | staging HEAD `bb269baef390a04bb6d364490dbc7c497e940bef`（1.2.3，7 个 verify 子命令已提交）；AC-01/02/10 用该提交字节 |
| 生产 | 只读：8787 v1.2.2 / `7880700`；未重启、未写库、未发群；生产库计数前后一致 |
| 结论 | **W1 补课交付完成，v1.3.0 仍不放行**：AC-01/02 PASS（7 表）、AC-10 PARTIAL（服务级回滚未验）、AC-03~09 待 W2；S10 已闭环 14/14 |

## 1. 交付物与关键行

### 1.1 `test-plan-v130.md`（v1.3.0-QA-PLAN-2）

- L5 版本、L9 被测基线、L11 结论、L13 编号消歧。
- L24 §0.1 决策 D12–D17；逐条：D12 L28、D13 L40、D14 L54、D15 L71、D16 L82、D17 L92。
- L109 §1 双库/端口；L128 §2 变量与 fixture（20001/20002）；L175 §3 基线证据（B8/B9）。
- AC 卡：AC-01 L195、AC-02 L236、AC-05 L336、AC-07 L417、AC-08 L461、AC-09 L497、AC-10 L539。
- L602 §6 可执行性；L617 §7 缺陷表；L644 §7.1 修复中缺陷的关闭条件/新命令；L655 §8 闸门。

### 1.2 `ac-defects-v130.md`（05:05 修订）

- L8 结论；L13 决策↔缺陷编号对照。
- 状态块：D01 L51、D02 L98、D03 L134（已闭环）、D05 L185、D06 L212、D07 L231。
- 由决策关闭：D08 L253、D12 L329、D14 L358、D16 L398、D18 L437。
- L441 汇总：11 条未闭环（P0 5 / P1 4 / P2 2）+ 7 条已闭环/由决策关闭。
- L458 W2-08 网关接管（决策 D17，plan-4w 尚无该条目，待阿策补位；阿拓已有初步证据）。

### 1.3 代码资产

| 文件 | 变更 | 关键行 |
|---|---|---|
| `staging\scripts\smoke_isolated.py` | 起服前拒绝占用端口；seed A/B（20001/20002）；S10 断言 `bots>=2 duty>=1 dup_account=0` | L170 `fleet_stats`、L187 `seed_two_bots`、L244 端口拒绝、L350 S10 |
| `staging\scripts\seed_two_bots.py` | 支持 `--a-self-id/--b-self-id`；A 写 `bots.duty=xiaozao`；fixture 带 `duty` | L438 参数、L583 duty 写入、L631 断言 |
| `staging\scripts\qa_rerun_ac010.py` | 新增：按 commit 导出脚本字节、生产库只读备份、三连复跑、证据落盘 | 全文件 |

## 2. S10 / 2-bot smoke

命令与结果（05:02，8793/13007）：

```
.\.venv\Scripts\python.exe scripts\smoke_isolated.py --port 8793 --onebot-port 13007
S10 PASS  fleet has >=2 bots, duty>=1, no duplicate account  [bots=2 duty=1 dup_account=0 seed_exit=0 log=seed-two-bots.log]
INFO  S10 accounts={'20001': 1, '20002': 1} bots=2 duty=1 dup_account=0
INFO  real-group messages: before=160 after=160 delta=0 (read-only)
SMOKE 14/14 passed
exit=0
```

- 证据：`docs\evidence\v1.3.0\AC-09\smoke-isolated-2bot.txt`。
- 端口说明：8791/13005 自 04:45 被阿拓 fixture 占用（pid 16972/5292，指向其 task-workspace DB）；04:53 的 8791 跑因端口争用**作废**（`smoke-isolated-2bot-8791-superseded.txt`），05:02 在空闲 8793/13007 重跑。已在 smoke 加端口占用拒绝，杜绝再次假绿。
- `seed_two_bots.py` 在 smoke 内以 `--base` 模式跑，退出 0、`checks_passed=12 checks_failed=0`；未启停阿拓实例。

## 3. AC-01/02/10 冻结字节复跑

驱动：`scripts\qa_rerun_ac010.py run --commit bb269ba --label bb269ba`；**36 checks / 0 failed**。
库：`staging\data\migration-lab-qa2\ccp.db`（生产只读副本，1 bot；不碰生产原文件）。

### 3.1 脚本 SHA256（`git show bb269ba:scripts/...` 字节）

```
455908952B410F141AC30B484F48A41BB087708433C0A8B36EFA6366D6991EE7  migrate_v130_multibot.py
17706E2D0076D357F3AED56EC3B72CCFE6B4DA80F981B2220B70F47EED9855A9  rollback_v130_multibot.py
8CEE0782FA5052BBA544EE7FC7BAE2DEC6D1B48051BF3587BA413A3BB8F70D35  verify_v130.py
D8C0352A8FF61D4C28925B81D31C8A5AA3A2C4896F41C926C53EDC900D062651  v130_migration_lib.py
```

证据：`docs\evidence\v1.3.0\AC-01\rc-bb269ba\script-sha256.txt`。

### 3.2 结论

| AC | 结论 | 关键读回 | 证据 |
|---|---|---|---|
| AC-01 | **PASS** | dry-run changed=0；apply1 changed=9、backup_integrity=ok；apply2 changed=0 `already_migrated`；schema_ok=true、orphans=0、37 checks 全 ok、integrity=ok、fk=[]、dup=[] | `AC-01\rc-bb269ba\` |
| AC-02 | **PASS（7 张不可变表）** | 7 表 count_ok/hash_ok 全 true；`interaction_summaries=15` 与迁移开始采样一致；drift 只有 `events 434 vs 427`，采样 434 → 不丢行；failures=[] | `AC-02\rc-bb269ba\` |
| AC-10 | **PARTIAL（DB 级 PASS）** | rollback `message=restored`；9 表 bot_id 全 false；verify rollback ok；remigrate changed=9；7 表 + 摘要 15 行全部保持；服务级回滚 **UNVERIFIED** | `AC-10\rc-bb269ba\` |

- 生产库 `bots/personas/person_facts/person_profiles/group_facts/role_switch_state/chat_settings/memory_extract_runs/interaction_summaries` = `1/4/4/3/1/1/1/15/15`，前后未变。
- **限制**：本节 §3 是 04:49 的 `dcbf4af` 历史跑（当时 4 个 verify 子命令尚未提交）。**05:00 已按 `bb269ba` 冻结字节复跑，最新证据在 `AC-01|AC-02|AC-10\rc-bb269ba\`，pytest 238 passed 在 `AC-09\rc-bb269ba\`；以下数字以 bb269ba 为准。**

## 4. 缺陷状态

- **已闭环**：D03（S10/14-14）、D11、D12、D14（测试计划层；PRD 待同步）、D16、D18、D08（判据改读 fixture）。
- **修复中**：D01（阿拓，4 子命令）、D02（阿策 PRD 双库）、D05（阿拓，anomaly 契约）、D06（阿拓，bulk TTL 契约）、D07（阿构/阿验，e2e 脚本）。
- **保持**：D04、D09、D10、D13、D15、D17。
- **D17 未修前**，AC-02/10 的 PASS 依赖执行卡显式断言 drift，不能只看脚本 `ok=true`。

## 5. 未验证 / 下一步

1. AC-03~09 待 W2：`bb269ba` 已提交 7 个 verify 子命令；还差 v1.3.0 schema（9 表 bot_id/复合键）、`/api/bots/{id}/gateway` 与 overview `anomaly_bots`；届时在 8791（或空闲隔离端口）用 20001/20002 跑。
2. AC-10 补 v1.2.2 起服（`version=1.2.2`、1 bot、群 `[984074316]`、班次一致），才能从 PARTIAL 转 PASS。
3. AC-08 按决策 D15 记 FAIL，直到 `scripts\e2e_v130.py` 落地并 headless 跑通。
4. pytest 已按 `bb269ba` 归档复跑：**238 collected / 238 passed / 0 failed / 0 skipped / 53.69s**，`ccp.__file__` 在归档内；证据 `AC-09\rc-bb269ba\`。仍低于 RC 目标 `passed>=252`（D04）。
5. W2-08 网关接管演练：阿拓 04:50–04:52 已落初步证据（`docs\evidence\v1.3.0\W2-08\`：8788+13006 假端点、`adopted=true`、`pid=null`、无新增 node），阿验未复核；`plan-4w.md` 仍无 W2-08 条目，待阿策补。生产 8787 只读。
