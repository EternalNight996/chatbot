# v1.3.0 AC 缺陷清单（W1-06，05:00 修订）

| 项 | 内容 |
|---|---|
| 被测版本 | staging `1.2.3` / HEAD `bb269baef390a04bb6d364490dbc7c497e940bef`；生产只读 `1.2.2` / `7880700066257949bc46cb6ac83caf7afde61be3` |
| 基准文档 | `PRD-v1.3.0.md` §7/§8、`plan-4w.md` W1-06/W1-07、`DECISIONS-v130.md` D1–D17 |
| 证据根 | `D:\Chatbot\staging\docs\evidence\v1.3.0\` |
| 结论 | 18 条缺陷中 **10 条未闭环（P0 4、P1 4、P2 2）**，8 条已闭环/由决策关闭（D01、D03、D08、D11、D12、D14、D16、D18）。P0 剩余：D02（双库/PRD）、D05（overview anomaly 契约未实现）、D06（bulk 契约已实现待 AC-07 验收）、D07（e2e 缺失）。**P0 未全部闭环前，v1.3.0 不放行。** |

> **编号消歧（重要）**：本文件的 `D01–D18` 是**缺陷编号**；`DECISIONS-v130.md` 的 `D12–D17` 是**决策编号**。两者编号重叠但不同义。下表「决策对照」列已注明。
>
> | 决策 | 决策内容 | 关联缺陷 | 对本文件的影响 |
> |---|---|---|---|
> | 决策 D12 | 7 张不可变表 + `interaction_summaries=15` + 追加表迁移开始采样 | 缺陷 D12、D16、D18 | 三条缺陷关闭 |
> | 决策 D13 | 双库隔离；隔离库 A/B self_id 20001/20002 | 缺陷 D02、D14 | D02 修复中、D14 关闭 |
> | 决策 D14 | bulk `requires_confirm:bool` / `confirm_word` / TTL 300s 一次性 | 缺陷 D06 | 契约冻结，实现待阿拓 |
> | 决策 D15 | AC-08 必须 headless 脚本 DOM+截图，手工不算 | 缺陷 D07 | 关闭条件改为 e2e 脚本 |
> | 决策 D16 | 删除 `anomaly_count`；逐行 `anomaly:bool` + 顶层 `anomaly_bots` | 缺陷 D05 | 契约冻结，实现待阿拓 |
> | 决策 D17 | 网关监督/接管，归 W2-08 | 新增项（无缺陷号） | 见文末「W2-08」 |


> 级别口径：P0 = 阻断 AC 执行或会放过真实缺陷；P1 = 判据歧义/证据不足；P2 = 可读性/排序细节。不是生产事故级别。

## D01 `verify_v130.py` 只有 3 个子命令，AC-03~07 的校验入口缺失

- **版本+SHA**：staging 1.2.3 / `8f72f8a`（缺陷发现时）；相关脚本已由 `bb269ba` 提交，SHA256 见 `AC-01\rc-bb269ba\script-sha256.txt`。
- **严重级**：P0。
- **影响 AC**：AC-03、AC-04、AC-05、AC-06、AC-07；AC-01/02/10 已可执行（见“已验证”）。
- **复现步骤**：
  ```powershell
  cd D:\Chatbot\staging
  .\.venv\Scripts\python.exe scripts\verify_v130.py --help
  ```
- **期望**：`verify_v130.py` 提供 `schema/backfill/rollback/isolation/fleet/binding/bulk` 七个子命令，AC-03~07 可调用。
- **实际**：`--help` 只列出 `{schema,backfill,rollback}`；`isolation/fleet/binding/bulk` 不存在，AC-03~07 的命令仍在启动阶段失败。
- **日志片段**：
  ```
  usage: verify_v130.py [-h] {schema,backfill,rollback} ...
  ```
  脚本 SHA256（本次实际执行版本）：
  ```
  36876C7A16E54598598C1241DAFFD68B435E9C35486A067340B56E00E568C808  migrate_v130_multibot.py
  B2E8B0BAA450C56753032192F6A61EA35CECEE83E1963189271437A96D19A83A  rollback_v130_multibot.py
  21C16A237EAA0C16F3EAF0F1144600F69EED521258A2A9B2F5504A9D366C3499  verify_v130.py
  E47936BB4FB90816623E7EADAFCE03F0810FB8D363AC2F23BB64BD5853655626  v130_migration_lib.py
  ```
  `docs\evidence\v1.3.0\AC-01\script-sha256.txt`
- **影响面**：AC-03~07 无法执行；但 AC-01/02/10 的迁移/回填/回滚已在本轮生产副本上跑通（见下方“已验证”）。
- **建议**：阿拓补齐 4 个子命令并冻结输出 JSON schema（与 D15 合并处理）；阿验按 `test-plan-v130.md` §4 复跑。

**状态（2026-11-23 05:00）：已闭环（bb269ba 提交 7 子命令）。**

- **当前事实**：提交 `bb269baef390a04bb6d364490dbc7c497e940bef` 的 `verify_v130.py --help` 已列出 `{schema,backfill,rollback,isolation,fleet,binding,bulk}`；脚本 SHA256 `8CEE0782…8F70D35` 见 `docs\evidence\v1.3.0\AC-01\rc-bb269ba\script-sha256.txt`。
- **关闭依据**：① 7 子命令在提交上可见；② 4 个新子命令的 `--help` 可执行；③ AC-01/02/10 已用该提交字节复跑（36 checks / 0 failed）；④ AC-03~07 未执行是 W2 schema/API 的数据层问题（见 D02/D05/D06），不再是命令入口缺失。
- **剩余**：D15 的 JSON 契约文档仍缺；AC-03~07 待 W2 schema 就绪后实测。
- **新命令**：
  ```powershell
  & $Py scripts\verify_v130.py --help
  & $Py scripts\verify_v130.py isolation --base-url $Base --bot-a $A --bot-b $B --session 'qq:group:984074316' --json "$Ev\AC-03\isolation.json"
  & $Py scripts\verify_v130.py fleet   --base-url $Base --db "$($fx.db)" --json "$Ev\AC-05\fleet.json"
  & $Py scripts\verify_v130.py binding --base-url $Base --bot-a $A --dup-self-id 20001 --json "$Ev\AC-06\binding.json"
  & $Py scripts\verify_v130.py bulk    --base-url $Base --bot-a $A --bot-b $B --json "$Ev\AC-07\bulk.json"
  ```
- **Owner**：阿拓（脚本/API）；阿验（执行/证据）。

**已验证（2026-11-23 04:26，生产库只读副本 `data\migration-lab-qa\ccp.db`）**：

- AC-01：`--dry-run` exit 0；`--apply` 第一次 exit 0、`changed=9`、`backup_integrity=ok`；第二次 exit 0、`changed=0`、`message=already_migrated`；`verify schema` exit 0、`schema_ok=true`、`orphans=0`、9 表 `bot_id` 非空。
- AC-02：`verify backfill` exit 0、`failures=[]`；7 张基线表的计数与 SHA-256 全部相等；`drift` 非空（`interaction_summaries 15 vs 0`、`events 431 vs 427`，见 D16/D17/D18）。
- AC-10（部分）：`rollback --apply` exit 0；9 表 `bot_id` 列全部消失；`verify rollback` exit 0；再次迁移 exit 0、`changed=9`。缺 v1.2.2 在 8788 起服验证（D10）。
- 证据：`docs\evidence\v1.3.0\AC-01\`、`AC-02\`、`AC-10\`。

## D02 迁移库与夹具库被写成同一个库，唯一绑定/计数必冲突

- **版本+SHA**：staging 1.2.3 / `8f72f8a`；生产只读 1.2.2 / `7880700`。
- **严重级**：P0。
- **影响 AC**：AC-01、AC-02、AC-03、AC-04、AC-05、AC-06、AC-07。
- **复现步骤**：
  1. 按 PRD §8 统一前置，在 staging `data\ccp.db` 上跑 AC-01/02 迁移；该库/生产副本含 `bot_080846a0515c`，`self_id=2147314156`。
  2. 再按同一前置跑 `seed_two_bots.py`，A 固定 `self_id=2147314156`。
  3. 读回 `/api/fleet/bots` 与 `personas/person_facts/chat_settings` 计数。
- **期望**：A 能创建成功；`personas/person_facts/role_switch_state` 各 2 行（A/B 各 1）；`chat_settings` 同 session 2 行；`/api/fleet/bots` 2 条。
- **实际**：
  - v1.3.0 的 `bots.self_id` 唯一索引会把 A 的创建/绑定判 409（A 与迁移后的主 bot 撞号），A 根本建不出来；
  - 迁移后的主 bot 已带 4 条 `personas`、4 条 `person_facts`、1 条 `chat_settings`，AC-04/AC-03 的“各 2 行”必失败；
  - AC-05 的“行数 = bot 数”会变成 3（主 bot + A + B），与 AC-04 的 2 行假设不一致。
- **日志片段**（只读 DB 证据）：
  ```json
  "production": {"bots":[{"id":"bot_080846a0515c","name":"值班小舟","self_id":"2147314156"}],
                 "counts":{"personas":4,"person_facts":4,"person_profiles":3,"chat_settings":1}}
  ```
  `docs\evidence\v1.3.0\baseline\db-state.json`
- **影响面**：AC-01/02 与 AC-03~07 不能共用一套环境；照 PRD 字面执行会在夹具阶段就失败，且失败原因会被误判成实现缺陷。
- **建议（二选一，推荐 A）**：
  - A. 拆两套 DB：`data\migration-lab\ccp.db`（生产只读副本，只跑 AC-01/02/10）与 `8791` 临时 `ccp.db`（纯净夹具，只跑 AC-03~08）。AC-04/05 的计数只统计 `bot_id IN (A,B)`。
  - B. 把迁移后的 `bot_080846a0515c` 直接当 A（id 从 `/api/fleet/bots` 读，不再 seed 新 A），B 另造；AC-02 的“主 bot 4 条人设”与 AC-04 的“各 2 行”仍需改成相对计数。
- **备注**：这是 AC 设计缺陷，不是实现缺陷；不改 PRD 正文，等阿策变更单。

**状态（2026-11-23 05:05）：阿策（文档）/阿验（执行）修复中（P0，未闭环）。**

- **已做**：决策 D13 已定双库；`test-plan-v130.md` §1/§2 已改成「迁移实验室 1 bot（`$Lab`）+ 隔离实验室 2 bot（20001/20002）」；`seed_two_bots.py` 已支持 `--a-self-id/--b-self-id`，A 默认 duty=xiaozao。
- **未做**：PRD §8 统一前置仍写「先造两个 bot、A self_id=2147314156」；`plan-4w.md` W1-07 仍写 8788 两 bot。文档不统一，W2 按 PRD 执行仍会混库。
- **关闭条件**：① PRD §8 统一前置改成「先选环境：AC-01/02/10 用迁移库（1 bot）；AC-03~09 用隔离库（2 bot，20001/20002）」；② 迁移库 `SELECT COUNT(*) FROM bots == 1`；③ 隔离库 `seed_two_bots.py --a-self-id 20001 --b-self-id 20002 --require-v130` exit 0、`/api/fleet/bots` 2 条；④ `grep` 任一 AC 不再同时出现 `$Lab` 与 `$IsoFx`。
- **新命令**：
  ```powershell
  & $Py -c "import sqlite3; c=sqlite3.connect(r'$Lab\ccp.db'); print(c.execute('SELECT COUNT(*) FROM bots').fetchone()[0])"
  & $Py scripts\seed_two_bots.py --port 8791 --onebot-port 13005 --keep --require-v130 --a-self-id 20001 --b-self-id 20002 --json $IsoFx
  ```
- **Owner**：阿策（PRD/plan）；阿验（测试计划/执行）。

## D03 AC-09 的 2-bot smoke 没有接线，S10 写死 1 个 bot

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P0。
- **影响 AC**：AC-09。
- **复现步骤**：
  ```powershell
  cd D:\Chatbot\staging
  .\.venv\Scripts\python.exe scripts\smoke_isolated.py --port 8791 --onebot-port 13005
  ```
- **期望**：AC-09 要求 S10 输出 `bots=2 duty>=1 dup_account=0`，且 smoke 使用含 A/B 的库。
- **实际**：
  - `smoke_isolated.py:190` 每次 `tempfile.mkdtemp` 新建空库；AC-09 命令没有 seed 步骤，也没有 `--data-dir` 指向夹具库；
  - `smoke_isolated.py:282-285` 仍写死 `bots={1 if bot else 0}`，只断言“唯一 bot 非空且 working”；
  - 实测基线 S10：`bots=1 state=working`；即使库里有 2 个 bot，S10 也会打印 `bots=1` 并通过。
- **日志片段**：
  ```
  S10 PASS  synced bot is readable and state is valid  [bots=1 state=working]
  SMOKE 14/14 passed
  ```
  `docs\evidence\v1.3.0\baseline\smoke-isolated.txt`
- **影响面**：AC-09 的“多 bot”核心门禁是假绿；v1.3.0 可能带着单 bot 假设发版；`duty>=1`、`dup_account=0` 两项完全没测。
- **建议**：W3-06 改 `smoke_isolated.py`：启动后调 `seed_two_bots.py` 或内置同等 seed，S10 改为统计 `len(items)>=2`、`duty` 合法、`dup_account` 唯一；输出 `bots=2 duty>=1 dup_account=0`。

**状态（2026-11-23 04:58）：已闭环（阿验 W3-06）。**

- **修复**：`smoke_isolated.py` 起服前拒绝已占用端口；起服后先跑 `seed_two_bots.py --base --a-self-id 20001 --b-self-id 20002`；fake OneBot 用 `--self-id 20001`；S10 改为统计 `/api/fleet/bots` 的 `bots`、非空 `duty` 数、重复账号数，断言 `bots>=2 && duty>=1 && dup_account==0`。
- **复跑证据**：`docs\evidence\v1.3.0\AC-09\smoke-isolated-2bot.txt`（04:58，8793/13007）；退出码 0；`SMOKE 14/14 passed`；`S10 PASS ... [bots=2 duty=1 dup_account=0 seed_exit=0]`；seed `checks_passed=12 checks_failed=0`（`--base` 模式）；真实群 `before=160 after=160 delta=0`；smoke SHA256 `4E1F03F2...3E3646`。
- **端口说明**：8791/13005 自 04:45 被阿拓 fixture 占用；04:53 在 8791 的跑因端口争用作废（`smoke-isolated-2bot-8791-superseded.txt`），04:58 在 8793/13007 重跑。
- **关闭命令**：`& $Py scripts\smoke_isolated.py --port 8793 --onebot-port 13007`。

## D04 AC-09 把收集数（227）与通过数（227）混用

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P1。
- **影响 AC**：AC-09。
- **复现步骤**：
  ```powershell
  cd D:\Chatbot\staging
  .\.venv\Scripts\python.exe -m pytest --collect-only -q
  .\.venv\Scripts\python.exe -m pytest -q
  ```
- **期望**：报告分列 `collected`、`passed`、`failed`、`skipped`；v1.3.0 新增 ≥25 条后，RC 目标 `passed >= 252`。
- **实际**：
  - `--collect-only`：`227 tests collected in 0.81s`；
  - 全量：`227 passed in 56.54s`；
  - PRD AC-09 只写 `passed >= 227`（v1.2.2 基线），没有把“收集 227”和“通过 227”分开，也没有把新增 25 条计入目标。
- **日志片段**：
  ```
  227 tests collected in 0.81s
  227 passed in 56.54s
  ```
  `docs\evidence\v1.3.0\baseline\pytest-collect.txt`、`pytest-full.txt`
- **影响面**：只报 collect=227 就能“满足”门槛；v1.3.0 新增用例没跑也会被基线数字掩盖。
- **建议**：AC-09 判据改为：`failed=0` 且 `passed >= 252`（v1.3.0 RC），`collected` 单列；若新增不足 25 条，先补测试再发版。

## D05 AC-05 的 `anomaly_count` 不在 API 契约，“7 个指标”与 11 个字段不一致

- **版本+SHA**：staging 1.2.3 / `8f72f8a`；生产 1.2.2 / `7880700`。
- **严重级**：P0。
- **影响 AC**：AC-05。
- **复现步骤**：
  ```powershell
  curl.exe -s -o NUL -w "%{http_code}`n" http://127.0.0.1:8787/api/fleet/overview
  ```
  以及读 PRD §7 的 `/api/fleet/overview` 字段表。
- **期望**：响应有明确的 `anomaly_count`，且“7 个指标”能对应到具体字段。
- **实际**：
  - 端点当前 404（v1.2.x 未实现）；
  - PRD §7 列了 `bot_id,name,platform,online,gateway_ready,group_count,current_role,today_messages,errors_5m,last_switch_at,status,anomaly` 共 12 项，没有 `anomaly_count`；
  - AC-05 又写“每行含 7 个指标 + anomaly”，与 §7 的 12 项不一致。
- **日志片段**：`overview HTTP 404`（生产只读）。
- **影响面**：AC-05 无法按契约判定；实现可以合法地不返回 `anomaly_count`，测试却要求 1。
- **建议**：冻结 overview 响应：明确 7 个指标是哪 7 个；`anomaly_count` 是顶层还是前端派生；异常定义（gateway 非 ready / 5 分钟错误>0 / 状态过期）逐条给出布尔字段。

**状态（2026-11-23 05:00）：阿拓修复中（P0，bb269ba 仍返回 anomaly_count）。**

- **契约**：决策 D16 已定：删除 `anomaly_count`；每行 `anomaly: bool = stale || status_unknown || work_state!='working' || gateway_ready==false || errors_5m>0`；顶层 `anomaly_bots: int`；每行还需 `stale`、`status_unknown`、`work_state`。
- **当前事实**：`bb269ba:src/ccp/api/routes.py` 的 `/api/fleet/overview` 仍只返回 `anomaly_count`（L303），每行无 `anomaly_bots/stale/status_unknown/work_state`，不符合 D16，不能关闭。
- **关闭条件**：① 响应无 `anomaly_count`；② 每行含 `stale/status_unknown/work_state/anomaly`；③ 顶层 `updated_at` 毫秒 + `anomaly_bots` int；④ AC-05 逐行复算 `anomaly` 与 `anomaly_bots` 全部相等；⑤ D9 三档（5s/20s/90s）复现。
- **新命令**：
  ```powershell
  curl.exe -s "$Base/api/fleet/overview" | Out-File "$Ev\AC-05\overview.json" -Encoding utf8
  & $Py scripts\verify_v130.py fleet --base-url $Base --db "$($fx.db)" --json "$Ev\AC-05\fleet.json"
  ```
- **Owner**：阿拓（实现）；阿策（契约已冻结）。

## D06 AC-07 的 `requires_confirm` 字段未定义，5 分钟过期没有测试步骤

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P0。
- **影响 AC**：AC-07。
- **复现步骤**：读 PRD §5 批量预览行、§7 `/api/fleet/bulk/preview` 与 AC-07 判据；对比字段名。
- **期望**：preview 响应明确含 `requires_confirm`（或 `confirm_word`）字段、类型、示例；token 过期有可执行用例。
- **实际**：
  - §7 只写“返回影响面 + `preview_token`”，没有 `requires_confirm`；
  - AC-07 突然要求 `requires_confirm=STOP 2`；
  - “token 5 分钟有效”没有时钟注入/等待步骤，AC-07 只测了一次性复用。
- **日志片段**：无运行日志（API 未实现）；契约缺口见 PRD §7 第 201 行。
- **影响面**：实现字段名不同会被误判失败；过期逻辑完全未验证。
- **建议**：冻结 preview/execute 的请求/响应 schema；补“过期 token”用例（可注入时钟或等待 5 分钟，测试环境允许）。

**状态（2026-11-23 05:00）：待验收（P0，bb269ba 已实现 requires_confirm/confirm_word/TTL 300）。**

- **契约**：决策 D14：`requires_confirm: bool`；true 时 `confirm: str` 必须与 `confirm_word` 逐字相等；`preview_token: str` 一次性、TTL 300 秒、绑定 `bot_ids+action`；`confirm_word` 服务端生成、前端不写死。
- **已落地**：`bb269ba:src/ccp/api/routes.py` 的 preview 返回 `requires_confirm=True`、`confirm_word`、`preview_token`，TTL 默认 300 秒（L347–351）；execute 校验 confirm 与一次性 token。
- **关闭条件**：① OpenAPI/响应含上述 4 字段；② 缺/错 confirm 均 400 `confirm_mismatch`；③ 同 token 二次执行 400 `token_invalid`；④ **真实等待 301 秒**后执行 400 `token_invalid`（不许用 `ttl_seconds=0.05` 的实现自测替代验收）；⑤ 换 action/换 bot 集合 400；⑥ AC-07 全判据通过。
- **新命令**：`verify_v130.py bulk --base-url $Base --bot-a $A --bot-b $B --json "$Ev\AC-07\bulk.json"`；TTL 301 秒命令见 `test-plan-v130.md` §0.1/AC-07。
- **Owner**：阿拓（实现）；阿策（契约已冻结）。

## D07 AC-08 的 DOM 计数与 1280×720 截图没有命令

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P0。
- **影响 AC**：AC-08。
- **复现步骤**：读 AC-08；唯一命令是 `curl.exe -s "http://127.0.0.1:8788/api/ops/summary"`。
- **期望**：有可复制命令打开运维页，统计 `[data-ops-scope="instance"]`/`[data-ops-scope="bot"]`，以 1280×720 截图。
- **实际**：没有浏览器/e2e 脚本、没有视口设置、没有截图路径、没有“无重叠”的可判定方法；`curl` 只能验 API，验不了 DOM。
- **日志片段**：无（未执行）；当前 `/api/ops/summary` 顶层是 `version,git,gateway,driver,ports,db,backups,deployments,now`，不是 `instance,bots`。
- **影响面**：AC-08 的 UI 分层（data-ops-scope）完全没测；API 分层也可能漏。
- **建议**：W3-05 提供 `scripts/e2e_v130.py ops --base ... --viewport 1280x720 --json ... --screenshot ...`；明确“无重叠”是 DOM 包围盒不相交还是人工目检。

**状态（2026-11-23 05:05）：阿构/阿验修复中（P0，判据已由决策 D15 收紧）。**

- **当前事实**：仓库内没有 `scripts\e2e_v130.py`；`/api/ops/summary` 仍是扁平结构；AC-08 按 D15 记 **BLOCKED/FAIL**，不再写 PARTIAL。
- **关闭条件**：① `scripts\e2e_v130.py` 提交；② headless 打开 `/ops` @1280×720；③ `instance_scope_count==1`、`bot_scope_count==bot 数`；④ 截图存在、1280×720、页内 `[data-shot-id]` 与 `dom.json.shot_id` 一致；⑤ 元素包围盒 `overlaps==[]`；⑥ 脚本 exit 0。手工截图/人工目检不算。
- **新命令**：
  ```powershell
  & $Py scripts\e2e_v130.py ops --base $Base --viewport 1280x720 --json "$Ev\AC-08\dom.json" --screenshot "$Ev\AC-08\ops-1280x720.png"
  ```
- **Owner**：阿构（页面 `data-ops-scope`/`data-shot-id`）；阿验（e2e 脚本 W3-05）。

## D08 AC-06 断言 `bot_name=值班小舟`，但前置没固定 A 的 name

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P1。
- **影响 AC**：AC-06。
- **复现步骤**：读 PRD §8 “A 的固定条件”；其中只固定 `self_id/config.groups/work_state/人设/事实/班次`，没有固定 `name`；AC-06 却要求 `detail.bot_name=值班小舟`。
- **期望**：A 的 name 在夹具契约中固定，或判据改为从 fixture 读 `bot_a.name`。
- **实际**：如果 seed 把 A 命名为 `A`/`QA-A`，正确的 409 也会因 `bot_name` 不符被判失败。本次夹具为满足 AC-06 把 A 命名为 `值班小舟`，但这是测试脚本的隐式约定，不是 PRD 契约。
- **日志片段**：`fixture-two-bots.json.bot_a.name = "值班小舟"`（本次实现）。
- **影响面**：夹具命名一变，AC-06 误判；也容易与生产主 bot 同名混淆。
- **建议**：PRD 固定 A.name=`值班小舟`，或 AC-06 改为读 fixture 的 `bot_a.name`。

**状态（2026-11-23 05:05）：已闭环（测试判据层）。**

- **处理**：AC-06 判据已改为读 `$fx.bot_a.name`，不再写死“值班小舟”；PRD 是否固定 A.name 不影响本 AC 判定。
- **残留**：AC-06 的 `--dup-self-id` 已改用隔离库 A 的实际 `self_id=20001`，不再依赖生产号。

## D09 AC-06 的直接 SQL 唯一约束与 `confirm_unbound=true` 正路径没有命令

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P1。
- **影响 AC**：AC-06。
- **复现步骤**：读 AC-06：要求“直接 SQL 插入重复 self_id 报 UNIQUE constraint failed”和“绑定 2472674814 默认 409，带 confirm_unbound=true 才允许”，但只给了 `verify_v130.py binding` 一条命令。
- **期望**：给 SQL 命令/DB 路径/表字段，给 `confirm_unbound` 的请求体与正路径断言。
- **实际**：两个子判据没有可复制命令；`2472674814` 的“已登录未登记”状态在 staging 也不一定有。
- **日志片段**：无（未执行）。
- **影响面**：DB 约束可能只被测到应用层；误绑 24 群账号的正路径没验证。
- **建议**：`verify_v130.py binding` 输出 `sql_unique_error`；补 `confirm_unbound=true` 的 POST 用例与前置检查（账号不存在则标 UNVERIFIED）。

## D10 AC-10 缺 v1.2.2 起服/端口切换；回滚→再迁移已在副本通过

- **版本+SHA**：staging 1.2.3 / `8f72f8a`；脚本 SHA256 见 D01。
- **严重级**：P1。
- **影响 AC**：AC-10。
- **复现步骤**：读 AC-10 命令序列：回滚 → `verify_v130.py rollback` → “用 v1.2.2 代码对该库起 8788” → “再次迁移仍 ok=true”。
- **期望**：序列里有停 v1.3.0 实例、起 v1.2.2、验版本、再迁移的完整命令；备份路径由脚本参数固定。
- **实际（2026-11-23 04:26 副本实测）**：
  - `rollback --apply` exit 0，`message=restored`；9 张表 `bot_id` 列全部消失；`verify rollback` exit 0。
  - 再次迁移 exit 0、`changed=9`；`--backup-dir` 可用，备份落在 `$Lab\backup\pre-v130-20261123-042612\ccp.db`。
  - **仍缺**：停 v1.3.0 实例、用 v1.2.2 代码在 8788 起服、`/api/system/info.version=1.2.2` 与 bot 数=1 的验证；AC-10 因此只能算部分 PASS。
- **日志片段**：
  ```
  message=restored
  {"personas": false, ..., "memory_extract_runs": false}
  remigrate: changed=9, ok=true
  ```
  `docs\evidence\v1.3.0\AC-10\rollback-report-check.json`、`rollback-columns-before-remigrate.txt`、`remigrate-report.json`
- **影响面**：回滚“可逆”已由 DB 层证明；但“回滚后 v1.2.2 能起服并读到 1 bot”仍未验证，不能写 AC-10 全 PASS。
- **建议**：补完整序列（停 8788/8791、`git worktree` v1.2.2、`/api/system/info.version=1.2.2`、bot 数=1），或在 AC 里明确“DB 回滚”和“服务回滚”分开判。

## D11 AC-01 的 `changed` 语义冲突（已闭环）

- **版本+SHA**：staging 1.2.3 / `8f72f8a`，脚本 04:19 版本。
- **严重级**：已闭环（原 P1）。
- **影响 AC**：AC-01。
- **复现步骤**：在 `data\migration-lab-qa\ccp.db` 上连续两次 `--apply`。
- **期望**：第一次 `changed=9`（9 张表重建），第二次 `changed=0`（`already_migrated`）。
- **实际**：与期望一致；脚本把 `changed` 定义为变更表数，二次迁移直接返回 `changed=0`、`message=already_migrated`，不再备份/重建。
- **日志片段**：
  ```
  apply1: ok=true changed=9 message=migrated
  apply2: ok=true changed=0 message=already_migrated
  ```
  `docs\evidence\v1.3.0\AC-01\migrate-report-1.json`、`migrate-report-2.json`
- **影响面**：AC-01 的幂等判据现在可执行；保留此条只为记录语义已冻结。
- **建议**：无；后续若改 `changed` 定义，必须同步 AC-01。

## D12 staging 现有库不是生产基线，AC-02 在它上面必失败

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P1。
- **影响 AC**：AC-01、AC-02、AC-10。
- **复现步骤**：
  ```powershell
  cd D:\Chatbot\staging
  .\.venv\Scripts\python.exe -c "import sqlite3,json; c=sqlite3.connect(r'file:D:/Chatbot/staging/data/ccp.db?mode=ro',uri=True); print([dict(r) for r in c.execute('SELECT id,name,config FROM bots')]); print({t:c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ['personas','person_facts','person_profiles','group_facts','role_switch_state','chat_settings','memory_extract_runs']})"
  ```
- **期望**：AC-01/02 的库是生产 v1.2.2 的只读副本，bot 数 1、计数 4/4/3/1/1/1/15。
- **实际**：staging 库有 3 个 `FakeOneBot`，没有 `bot_080846a0515c`；计数 `6/46/23/0/1/1/49`，与基线 `4/4/3/1/1/1/15` 不一致。
- **日志片段**：
  ```json
  "staging": {"bots":[{"id":"bot_d8ce186e4af7","name":"FakeOneBot"},...],
              "counts":{"personas":6,"person_facts":46,"person_profiles":23,"memory_extract_runs":49}}
  ```
  `docs\evidence\v1.3.0\baseline\db-state.json`
- **影响面**：AC-02 的固定计数必失败；AC-01 的 `bot-id bot_080846a0515c` 在 staging 库里不存在，回填 0 行；W2-01 若直接迁 staging 库会得到一个“通过但没迁生产数据”的假结果。
- **建议**：AC-01/02/10 固定用 `D:\Chatbot\data\ccp.db` 的只读备份 `$Lab\ccp.db`；staging 库只用于功能夹具，不作为迁移基线。

**状态（2026-11-23 05:05）：由决策 D12/D13 关闭。**

- **关闭依据**：`test-plan-v130.md` §1/§2 已固定 `$Lab` = 生产只读副本，迁移库 `bots==1`；staging 库只作功能夹具；AC-01/02/10 全部改连 `$Lab`。
- **复验**：`lab-db-before.txt` 显示迁移库 `bots=1`、7 表 `4/4/3/1/1/1/15`；AC-01/02 在该副本上 PASS。

## D13 AC-05 “异常置顶”没有排序 tie-break

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P2。
- **影响 AC**：AC-05。
- **复现步骤**：读 AC-05 “B（未接入）排在 A（在线）之前”；PRD §5 只说“异常/未接入置顶”。
- **期望**：排序键明确，例如 `anomaly desc, gateway_ready asc, name asc`。
- **实际**：未定义多个异常之间、异常与未接入之间的顺序；夹具只有 A/B 时能过，多 bot 时不可判。
- **日志片段**：无（API 未实现）。
- **影响面**：矩阵顺序回归没有稳定判据。
- **建议**：冻结排序键并写进 §7。

## D14 统一前置写死 8788，但 W1 期间 8788 归阿拓；fixture id 与 DB 绑定

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P1。
- **影响 AC**：全部。
- **复现步骤**：读 PRD §8 统一前置：`--base http://127.0.0.1:8788`；对比 W1-07 任务说明“绝不占 8788（阿拓在用）”“跑在 8791”。
- **期望**：夹具生成命令明确“每个环境重新生成；W1 默认 8791，8788 释放后才用”，并说明 A/B id 不能跨库复用。
- **实际**：照 PRD 复制命令会抢占/干扰阿拓的 8788；把 8791 生成的 `$A/$B` 拿到 8788 用会 404/串库。
- **日志片段**：`fixture-two-bots.json` 的 `base=http://127.0.0.1:8791`、`db=...seed-two-bots-...\ccp.db`。
- **影响面**：环境冲突；AC 结果不可复现。
- **建议**：PRD 统一前置改成“先选环境，再生成该环境的 fixture”；W1 用 8791，W2 后 8788 由阿拓释放再切换。

**状态（2026-11-23 05:05）：由决策 D13 关闭（测试计划层）；PRD §8 仍待阿策同步。**

- **已改**：`test-plan-v130.md` 全部改用 8791 + 每环境重新生成 fixture；隔离库 self_id 20001/20002；fixture id 不跨库复用。
- **残留**：PRD §8 line 230 仍写 `--base http://127.0.0.1:8788` 且先造两 bot。文档层未完全关闭，故本缺陷在 PRD 修订前仍标「部分关闭」。

## D15 `verify_v130.py` 子命令参数与输出 JSON 字段未定义

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P2。
- **影响 AC**：AC-03、AC-04、AC-05、AC-06、AC-07。
- **复现步骤**：读 PRD 各 AC 的 `verify_v130.py` 命令；`--help` 只列 `{schema,backfill,rollback}`。
- **期望**：每个子命令有 `--help`、退出码定义、JSON schema（如 `leaks`、`rows`、`sql_unique_error`、`executed/skipped`）。
- **实际**：`isolation/fleet/binding/bulk` 四个子命令不存在；仅存的 3 个子命令也没有对外 JSON schema 文档，`--scope persona,memory,role` 的解析、`leaks` 的计算口径、失败退出码都没定义。
- **日志片段**：
  ```
  usage: verify_v130.py [-h] {schema,backfill,rollback} ...
  ```
- **影响面**：AC-03~07 判据依赖未冻结字段，实现与测试容易各写一套。
- **建议**：W1-03 补齐 4 个子命令时附 `docs\design\v1.3.0\verify-v130-contract.md`，阿验按契约写执行卡。

## D16 PRD 说 `interaction_summaries` 为 0，实际 15 行；基线未覆盖这张表

- **版本+SHA**：staging 1.2.3 / `8f72f8a`；生产只读 1.2.2 / `7880700`。
- **严重级**：P1。
- **影响 AC**：AC-01、AC-02。
- **复现步骤**：
  ```powershell
  .\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect(r'file:D:/Chatbot/data/ccp.db?mode=ro',uri=True); print(c.execute('SELECT COUNT(*) FROM interaction_summaries').fetchone()[0])"
  ```
- **期望**：PRD §6.1 写 `deleted_facts` 与 `interaction_summaries` 当前均为 0；基线 JSON 应包含这张表的计数/哈希。
- **实际**：生产副本 `interaction_summaries=15`；`baseline-v122.json.db.counts` 没有 `interaction_summaries`，`hashes_sha256` 也没有它。迁移报告 `counts_before/after` 都显示 15，本次没丢；但 AC-02 的基线比对覆盖不到这 15 行。
- **日志片段**：
  ```json
  "interaction_summaries": 15
  "drift": [{"table":"interaction_summaries","count":15,"baseline":0}]
  ```
  `docs\evidence\v1.3.0\AC-01\migrate-report-1.json`、`AC-02\backfill.json`
- **影响面**：R1 数据丢失风险的口径不完整；若迁移代码漏掉这张表，AC-02 仍可能 `ok=true`。
- **建议**：修正 PRD §6.1；把 `interaction_summaries`、`deleted_facts` 加入 baseline counts/hashes 与 AC-02 判据。

**状态（2026-11-23 05:05）：由决策 D12 关闭。**

- **关闭依据**：`baseline-v122.json` 已把 `interaction_summaries` 改为 15（`corrections` 字段），`scope` 明确 AC-02 只比 7 张不可变表；`test-plan-v130.md` AC-02 判据按 15 判，不再按 PRD 的 0。
- **注意**：AC-02 不要求 `interaction_summaries` 进哈希表；只要求计数 15 且迁移前后不丢行。

## D17 `verify_v130.py` 在 `drift` 非空时仍返回 `ok=true`

- **版本+SHA**：staging 1.2.3 / `8f72f8a`。
- **严重级**：P1。
- **影响 AC**：AC-02、AC-10。
- **复现步骤**：在 `data\migration-lab-qa\ccp.db` 上跑 `verify_v130.py backfill` 与 `rollback`，读 JSON 的 `ok`、`drift`、`failures`。
- **期望**：AC-02/10 要求“计数/哈希与基线一致”；只要 `drift` 非空，就应显式判失败或要求逐条豁免。
- **实际**：`backfill.json.ok=true`、`failures=[]`，但 `drift` 有两条：`interaction_summaries 15 vs 0`、`events 431 vs 427`；`verify rollback` 同样 `ok=true` 且 drift 非空。
- **日志片段**：
  ```json
  {"ok": true, "failures": [], "drift": [
    {"table":"interaction_summaries","count":15,"baseline":0},
    {"table":"events","count":431,"baseline":427}]}
  ```
  `docs\evidence\v1.3.0\AC-02\backfill.json`、`AC-10\verify-rollback-before-remigrate.json`
- **影响面**：只看退出码/`ok` 会把“有漂移”判成 PASS；AC-02/10 的“与基线一致”名不副实。
- **建议**：脚本增加 `ok_with_drift` 或把未豁免 drift 计入 `failures`；AC 判据必须断言 `drift` 为空或逐条说明。

## D18 baseline 的 `events=427` 已过期，副本实测 431

- **版本+SHA**：staging 1.2.3 / `8f72f8a`；生产 1.2.2 / `7880700`。
- **严重级**：P2。
- **影响 AC**：AC-02、AC-10。
- **复现步骤**：baseline 采集于 04:08（events=427）；04:26 从生产库做副本后跑 `backfill`，读 `drift`。
- **期望**：迁移前现场重采 baseline，或在冻结写入后采集；AC 只对同一快照比较。
- **实际**：副本 `events=431`，`backfill.drift` 显示 `events 431 vs 427`；生产 8787 在 04:16:42 有一次外部重启（started_at 04:16:44），期间产生了新事件。迁移本身未改 events（计数前后都是 431）。
- **日志片段**：
  ```json
  {"table":"events","count":431,"baseline":427}
  ```
  `docs\evidence\v1.3.0\AC-02\backfill.json`
- **影响面**：R9 漂移会让“与基线一致”出现假失败或假通过；baseline 不能当永久常量。
- **建议**：发版演练前冻结写入并重采 baseline；AC-02/10 报告里单列 `drift`，只允许有解释的 events 漂移。

**状态（2026-11-23 05:05）：由决策 D12 关闭。**

- **关闭依据**：决策 D12 规定追加表在迁移开始前重新采样，按 `captured_at` 对齐，只判「不丢行」，不判「与旧 baseline 相等」；`test-plan-v130.md` AC-02/AC-10 已加 `migrate-start-sample.json` 判据。`events=427` 只作历史参考，不再作为硬基线。

## 汇总（2026-11-23 05:00）

| 状态 | 数量 | ID |
|---|---|---|
| P0 未闭环（修复中/待验收） | 4 | D02、D05、D06、D07 |
| P1 未闭环 | 4 | D04、D09、D10、D17 |
| P2 未闭环 | 2 | D13、D15 |
| 已闭环 / 由决策关闭 | 8 | D01、D03、D08、D11、D12、D14、D16、D18 |

**给阿策/小梦的判定建议**：
1. AC-01/02 已在 `bb269ba` 冻结字节 + 生产副本 PASS；AC-10 的 DB 回滚/再迁移 PASS，只差 v1.2.2 起服（D10/W2-05）。发版前用 RC tag 字节复跑。
2. D01 已闭环：`bb269ba` 提交了 7 个 verify 子命令（`{schema,backfill,rollback,isolation,fleet,binding,bulk}`），SHA256 `8CEE0782…`；不再是命令入口缺失。
3. D05 仍未闭环：`bb269ba` 的 `/api/fleet/overview` 仍返回 `anomaly_count`，缺 `anomaly_bots/stale/status_unknown`；按决策 D16 改。
4. D06 已实现、待验收：`bb269ba` 的 bulk preview 有 `requires_confirm/confirm_word/preview_token`，TTL 默认 300 秒；等 v1.3.0 库上跑 AC-07（含 301 秒真等待）。
5. D02 仍需阿策改 PRD §8 统一前置（双库 + 20001/20002）；不改，W2 照 PRD 执行会再次混库。D14 的测试计划层已改，PRD 层待同步。
6. D07 需阿构/阿验补 `e2e_v130.py`；按 D15，没有 headless 脚本就是 FAIL，不能用人工截图过。
7. D17 需阿拓改「drift 非空仍 ok=true」；当前 AC-02/10 靠执行卡显式断言兜底，脚本本身仍会假绿。
8. D03 已闭环：`smoke_isolated.py` 2-bot + S10 判据 + 14/14，证据 `AC-09\smoke-isolated-2bot.txt`。

**W2-08（决策 D17 网关接管演练，新增项，无缺陷号）**

- **归属**：阿拓（实现）/阿验（演练）；`plan-4w.md` W2 表目前只到 W2-07，**待阿策补 W2-08 条目**。
- **已有初步证据（阿拓 04:50–04:52，阿验未复核）**：`docs\evidence\v1.3.0\W2-08\README.md`；8788 + 13006 假就绪端点，`adopted=true`、`pid=null`、重启后同、无新增 node、无 `starting node` 日志。只作参考，不计 PASS。
- **关闭条件**：① `GatewaySupervisor.probe()` 在「自身子进程已退出、HTTP 3000 可用」时返回 true（先 HTTP 探测）；② `start()` 发现端口已监听且 `get_login_info` ok 时只接管，不重启、不 kill 现有 node；③ 单测 `child exited but external gateway available` 通过；④ 8791 演练：外部 13005 pid 前后不变，`/api/gateway/status.running==true`，`/api/qq/accounts` ok，无第二 supervisor；⑤ 生产 8787 只读，不重启。
- **证据**：`docs\evidence\v1.3.0\W2-08\`。
- **已暴露生产问题（04:16–04:20、04:38）**：三次无谓重启、`running=false` 而 3000 实际可用、误写 `login-required`；本项未闭环前，8787 网关状态不可信。
