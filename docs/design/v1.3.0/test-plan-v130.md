# v1.3.0 测试计划与 AC 映射（W1-06）

| 项 | 内容 |
|---|---|
| 文档版本 | v1.3.0-QA-PLAN-3（bb269ba 7 子命令版） |
| 日期 | 2026-11-23 05:00（中国时间 UTC+8） |
| 作者 | 阿验（QA） |
| 依据 | `PRD-v1.3.0.md` §7/§8、`plan-4w.md` W1-06/W1-07、`DECISIONS-v130.md` D1–D17（D12–D17 于 04:45 追加） |
| 被测基线 | staging HEAD `bb269baef390a04bb6d364490dbc7c497e940bef`（1.2.3；7 个 verify 子命令 `{schema,backfill,rollback,isolation,fleet,binding,bulk}` 已提交）；生产只读 v1.2.2 / `7880700` |
| 夹具 | 迁移库：`D:\Chatbot\staging\data\migration-lab-qa2\ccp.db`（生产只读副本，1 bot）；隔离库：`seed_two_bots.py --a-self-id 20001 --b-self-id 20002`（2 bot） |
| 结论 | **本阶段仍不放行 v1.3.0**。AC-01/02 已在 `bb269ba` 冻结字节上复跑 PASS（7 张不可变表）；AC-10 的 DB 回滚/再迁移 PASS、服务级回滚仍 UNVERIFIED；AC-03~09 的 verify 子命令已齐，但 v1.3.0 schema（9 表 `bot_id`/复合键）与多 bot 读写尚未在隔离库验收，暂标「待 W2」。D03 已由本轮 S10 改造闭环（14/14）；pytest 在 `bb269ba` 上 238 passed。 |

> **编号消歧（重要）**：本文件 §7 与 `ac-defects-v130.md` 的 `D01–D18` 是**缺陷编号**；`DECISIONS-v130.md` 的 `D12–D17` 是**决策编号**。两者编号重叠但不同义。本文凡写「决策 D12」均指决策；写「缺陷 D12」均指缺陷。


## 0. 结论先行

1. **本阶段不放行 v1.3.0**：这是 W1 测试设计与夹具交付，不是发版评审。当前实测（04:59–05:01）：AC-01/02 在 `bb269ba` 的生产库只读副本上 PASS；AC-10 的 DB 回滚/再迁移 PASS，但缺 v1.2.2 起服（PARTIAL）；AC-03~07 的 verify 子命令已随 `bb269ba` 提交（7 个全齐），但 v1.3.0 schema（9 表 `bot_id`/复合键）与多 bot 读写还没在隔离库验收，暂标「待 W2」；AC-08 因无 `e2e_v130.py` 按决策 D15 记 FAIL；AC-09 smoke 已 2-bot 14/14，pytest 238 passed 仍未达 RC 252。
2. **AC 缺陷 11 条未闭环（P0 5、P1 4、P2 2）+ 7 条已闭环/由决策关闭**（见 §7 与 `ac-defects-v130.md`）。最严重的仍是 **缺陷 D02：迁移库与夹具库被 PRD 写成同一个 staging 库**；测试计划已按决策 D13 拆成「迁移实验室 1 bot / 隔离实验室 2 bot（20001/20002）」，但 PRD §8 未改，W2 照 PRD 执行仍会混库。
3. **staging 现有库不能直接当 AC-01/02 的基线**：`staging\data\ccp.db` 有 3 个 `FakeOneBot`、没有 `bot_080846a0515c`，计数 `6/46/23/49`，与 `baseline-v122.json` 的 `4/4/3/15` 不符。执行卡已固定从生产库只读备份出 `data\migration-lab-qa2\ccp.db`（决策 D12/D13）。
4. **AC-09 的 227 已拆清**：`pytest --collect-only` = 227；全量 = 227 passed（v1.2.2 基线，04:14）。04:29 工作树为 233 collected / 233 passed；**`bb269ba` 冻结字节为 238 collected / 238 passed / 0 failed**（05:00，53.69s），仍低于 v1.3.0 RC 的 `passed ≥252`。收集数不是通过数，227/233 也不是当前值。
5. **W1-07 夹具与 2-bot smoke 已跑通**：8791 + 独立 DB + fake OneBot 13005（W1-07 时）；`/api/fleet/bots` 读回 2 条；A/B 字段逐项一致；真实群 984074316 消息 **160 → 160，delta=0**。04:58 的 smoke 用 `self_id 20001/20002` 在空闲端口 **8793/13007** 重跑 **14/14**，S10 `bots=2 duty=1 dup_account=0`（证据 `AC-09\smoke-isolated-2bot.txt`），缺陷 D03 关闭；8791/13005 自 04:45 被阿拓 fixture 占用，smoke 已加启动前端口占用拒绝。

## 0.1 决策 D12–D17 的落地口径（逐条有命令/判据）

> 决策原文：`DECISIONS-v130.md` §W1 复核与契约冻结（CEO 小梦，2026-11-23 04:45）。本节是 QA 侧的可执行翻译；与 §4 旧文冲突时，以本节 + §4 已回写的行为准。

### D12 基线口径（AC-01/02/10）

- **定论**：`baseline-v122.json` 只是 04:11 参考快照；AC-02 只比 7 张不可变业务表的计数+哈希；`interaction_summaries` 按修正后 15 计；`events/messages` 等追加表在迁移开始前重新采样，按采样时刻对齐，只判「不丢行」，不判「与旧 baseline 相等」。
- **命令**：
  ```powershell
  # 迁移开始前采样（v1.3.0 启动前、apply 之前，落盘为唯一时间基准）
  & $Py scripts\qa_rerun_ac010.py sample --db "$Lab\ccp.db" --out "$Ev\AC-02\migrate-start-sample.json"
  & $Py scripts\verify_v130.py backfill --db "$Lab\ccp.db" --bot-id bot_080846a0515c `
      --baseline "$Root\docs\design\v1.3.0\baseline-v122.json" --json "$Ev\AC-02\backfill.json"
  ```
- **判据**：① `backfill.json.tables` 中 7 张不可变表（`personas/person_facts/person_profiles/group_facts/role_switch_state/chat_settings/memory_extract_runs`）逐表 `count_ok==true && hash_ok==true`；② `counts.interaction_summaries == 15 == migrate-start-sample.counts.interaction_summaries`；③ `drift` 只允许 `events`/`messages` 两条，且 `drift.count >= migrate-start-sample.counts[table]`（不丢行）；④ 出现第 3 条 drift 或任一 7 表不等 → AC-02 FAIL。

### D13 双库隔离（全部 AC）

- **定论**：迁移实验室 = 生产库只读副本（1 bot），只跑 AC-01/02/10；隔离实验室 = 全新 DB + seed 两 bot，只跑 AC-03~09；同一条 AC 不得混用两库；隔离库 A/B 用 `self_id=20001/20002`，禁止复用生产号 `2147314156`。
- **命令**：
  ```powershell
  # 迁移库：恰好 1 bot
  & $Py -c "import sqlite3; c=sqlite3.connect(r'$Lab\ccp.db'); print(c.execute('SELECT COUNT(*) FROM bots').fetchone()[0])"
  # 隔离库：2 bot，独立 self_id
  & $Py scripts\seed_two_bots.py --port 8791 --onebot-port 13005 --keep `
      --a-self-id 20001 --b-self-id 20002 --data-dir $Iso --json "$IsoFx"
  # W2 schema/API 就绪后再加 --require-v130；当前 1.2.3 加了会因 pending_v130 必失败
  ```
- **判据**：迁移库 `COUNT(*) FROM bots == 1`；隔离库 `checks_failed=0`（自起栈 `checks_passed=13`，`--base` 模式 12）、`/api/fleet/bots` 2 条、A/B `config.self_id` 分别 `20001`/`20002`；任一 AC 的命令里同时出现 `$Lab` 与 `$IsoFx` → 该 AC 作废重跑。

### D14 批量契约与 300 秒 TTL（AC-07）

- **定论**：`requires_confirm: bool`；为 true 时必须带 `confirm: str` 且与 `confirm_word` 逐字相等；`preview_token: str` 一次性、TTL 300 秒、绑定 `bot_ids+action`；`confirm_word` 由服务端生成，前端不写死。
- **命令**：
  ```powershell
  & $Py scripts\verify_v130.py bulk --base-url $Base --bot-a $A --bot-b $B --json "$Ev\AC-07\bulk.json"
  # TTL 真等待用例（不可用 0.05s 缩短替代；缩短只作实现自测）
  $p = curl.exe -s -X POST "$Base/api/fleet/bulk/preview" -H "content-type: application/json" `
       -d "{`"action`":`"stop`",`"bot_ids`":[`"$A`",`"$B`"]}" | ConvertFrom-Json
  $p | ConvertTo-Json -Depth 6 | Out-File "$Ev\AC-07\preview-ttl.json" -Encoding utf8
  Start-Sleep -Seconds 301
  curl.exe -s -o "$Ev\AC-07\execute-after-ttl.json" -w '%{http_code}\n' -X POST "$Base/api/fleet/bulk/execute" `
       -H "content-type: application/json" -d "{`"preview_token`":`"$($p.preview_token)`",`"confirm`":`"$($p.confirm_word)`"}" |
       Tee-Object "$Ev\AC-07\execute-after-ttl-status.txt"
  ```
- **判据**：`preview.requires_confirm` 是 JSON bool（不是字符串/数字）；`preview.confirm_word` 非空且每次预览不同；缺 `confirm` → 400 `confirm_mismatch`；错确认词 → 400；同 token 二次执行 → 400 `token_invalid`；等待 301 秒后执行 → HTTP 400、`detail.code=="token_invalid"`；token 只能用于同一 `bot_ids+action`，换 action 或换 bot 集合 → 400。

### D15 AC-08 证据必须 headless 浏览器（AC-08）

- **定论**：必须用仓库内脚本在 headless 浏览器跑 DOM 断言+截图；截图带 `data-shot-id`；手工截图不算通过；环境无浏览器则 AC FAIL，不降级为人工。
- **命令**：
  ```powershell
  & $Py scripts\e2e_v130.py ops --base $Base --viewport 1280x720 `
      --json "$Ev\AC-08\dom.json" --screenshot "$Ev\AC-08\ops-1280x720.png"
  $r = $LASTEXITCODE
  ```
- **判据**：`$r -eq 0`；`dom.json.instance_scope_count == 1`；`dom.json.bot_scope_count == 2`；`dom.json.shot_id` 非空且与截图页内 `[data-shot-id]` 一致；截图文件存在、可打开、为 1280×720；`e2e_v130.py` 不存在或浏览器启动失败 → AC-08 FAIL（不是 PARTIAL）。

### D16 anomaly 表达式（AC-05）

- **定论**：删除 `anomaly_count`；每行 `anomaly: bool = stale || status_unknown || work_state!='working' || gateway_ready==false || errors_5m>0`；顶层 `anomaly_bots: int`；AC-05 按该表达式逐行复算。
- **命令**：
  ```powershell
  curl.exe -s "$Base/api/fleet/overview" | Out-File "$Ev\AC-05\overview.json" -Encoding utf8
  & $Py scripts\verify_v130.py fleet --base-url $Base --db "$($fx.db)" --json "$Ev\AC-05\fleet.json"
  ```
- **判据**：响应顶层无 `anomaly_count`，有 `updated_at`（毫秒）与 `anomaly_bots`（int）；每行有 `anomaly`（bool）、`stale`（bool）、`status_unknown`（bool）、`work_state`、`gateway_ready`、`errors_5m`；`anomaly_bots == sum(1 for row in items if row.anomaly)`，且逐行 `row.anomaly == (row.stale or row.status_unknown or row.work_state!='working' or row.gateway_ready==False or row.errors_5m>0)`；任一行复算不等 → FAIL。

### D17 网关接管演练（W2-08，不计入 10 条 AC）

- **定论**：8787 `GatewaySupervisor` 必须接管已在 3000 监听的外部驱动；`probe()` 不得因自身子进程退出直接返回 False，先做 HTTP 探测；`start()` 发现端口已监听且 `get_login_info` ok 时只接管、不重启、不 kill 现有 node；加「子进程已退出但外部网关可用」单测。
- **归属**：W2-08（决策新增；`plan-4w.md` W2 表目前只到 W2-07，**待阿策补位**）。生产 8787 只读；演练在隔离实例（8788 或 8791，按占用）+ 13005/13006 假就绪端点上做，不碰生产 3000。
- **已有初步证据（阿拓，04:50–04:52，阿验未复核）**：`docs\evidence\v1.3.0\W2-08\`；8788 + 13006 假端点，`gateway-takeover.json` 报 `running=true/ready=true/adopted=true/pid=null`，重启后同；无 `starting node` 日志。仅作参考，不计入本计划 PASS。
- **命令**：
  ```powershell
  cd $Root
  & $Py -m pytest -q tests\test_gateway_supervisor.py -k "external or adopted" 2>&1 |
      Tee-Object "$Ev\W2-08\pytest-gateway-supervisor.txt"
  # 起假就绪端点（13005/13006），记录外部 node pid；再起隔离实例（不自动拉驱动）
  # 断言：实例启动后外部 pid 不变、/api/gateway/status.running=true、/api/qq/accounts ok
  ```
- **判据**：单测 0 failed；隔离实例接管后外部 pid 前后相同、无 kill/restart 记录；`/api/gateway/status.running==true`；`probe()` 在「子进程已退出、HTTP 就绪端点可用」时返回 true；三次重复启动不产生第二个 supervisor/驱动。证据落 `docs\evidence\v1.3.0\W2-08\`。



## 1. 环境、端口与隔离约束

| 端口 | 用途 | 本计划用法 | 约束 |
|---|---|---|---|
| 8787 | 生产控制面 v1.2.2 | 只读：`GET /api/system/info`、`/api/fleet/bots` | 不重启、不写、不跑 pytest/smoke |
| 8788 | staging 常驻（阿拓在用） | 默认不用；阿拓释放后才可做常驻 AC | 不抢占；W1 期间 8788 由阿拓使用 |
| 8791 | 隔离 fixture / 隔离 smoke | 夹具实例、AC-03~09、D17 网关接管演练 | 同一时刻只能有一个实例占用；被占时顺延到 8793/13007，smoke 启动前会拒绝已占用端口 |
| 13005 | fake OneBot | 与 8791 配对 | 不连生产 3000/3001/5099；被占时用 13007 |
| 3000/3001/5099 | 生产驱动 | 只读核对 | 不启动、不重启、不注入 |

**双库隔离（决策 D13）**：

| 实验室 | 库 | bot 数 | 服务的 AC | 禁止 |
|---|---|---|---|---|
| 迁移实验室 | `$Lab\ccp.db`（`D:\Chatbot\data\ccp.db` 只读副本） | 1（`bot_080846a0515c`） | AC-01、AC-02、AC-10 | 不 seed 第二个 bot、不拿来跑 AC-03~09 |
| 隔离实验室 | `$Iso\ccp.db`（8791 临时库，seed A/B） | 2（self_id 20001/20002） | AC-03~09 | 不含生产 bot、不复用 2147314156 |

**隔离红线**：不向真实群 984074316 发任何测试消息；不用真实群做破坏性用例；不改生产库；不碰 `D:\Chatbot\app`；不重启 8787；不动阿拓的 8788。`seed_two_bots.py` 与 `smoke_isolated.py` 都会拒绝 8787/8788/3000/3001/5099。

## 2. 统一变量与 fixture 读取

以下变量在每个 AC 的 PowerShell 窗口先执行一次：

```powershell
$Root = 'D:\Chatbot\staging'
$Py   = "$Root\.venv\Scripts\python.exe"
$Ev   = "$Root\docs\evidence\v1.3.0"
$Base = 'http://127.0.0.1:8791'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
# 双库：迁移库只给 AC-01/02/10；隔离库只给 AC-03~09（决策 D13）
$Lab  = "$Root\data\migration-lab-qa2"
$Iso  = "$Root\.pytest_tmp\iso-lab-v130"      # 必须不存在或为空；seed 拒绝非空目录
$IsoFx = "$Root\docs\design\v1.3.0\fixture-two-bots.json"
foreach ($n in 1..10) { New-Item -ItemType Directory -Force ("$Ev\AC-{0:D2}" -f $n) | Out-Null }

# 隔离库 fixture：A/B 用 20001/20002（决策 D13）
# W1 当前 1.2.3 不加 --require-v130（3 张表无 bot_id、B gateway 404 会让它必失败）；
# W2 schema/API 就绪后加 --require-v130，要求 v130_rows 全 ok、B gateway=unbound。
& $Py scripts\seed_two_bots.py --port 8791 --onebot-port 13005 --keep `
    --a-self-id 20001 --b-self-id 20002 --data-dir $Iso --json $IsoFx
$fx = Get-Content $IsoFx -Raw -Encoding UTF8 | ConvertFrom-Json
$A = $fx.bot_a.id; $B = $fx.bot_b.id
if (-not $A -or -not $B) { throw "fixture 缺 A/B id：$IsoFx" }
if ($A -eq $B) { throw "fixture A/B 相同：$A" }
if ($fx.bot_a.self_id -ne '20001' -or $fx.bot_b.self_id -ne '20002') { throw "隔离库 self_id 不是 20001/20002" }
```

**迁移实验室库（只给 AC-01/02/10，1 bot）**：

```powershell
New-Item -ItemType Directory -Force $Lab | Out-Null
& $Py -c "import sqlite3; s=sqlite3.connect(r'file:D:\Chatbot\data\ccp.db?mode=ro',uri=True); d=sqlite3.connect(r'$Lab\ccp.db'); s.backup(d); d.close(); s.close()"
# 迁移开始前采样：7 张不可变表 + interaction_summaries + events/messages（决策 D12）
& $Py scripts\qa_rerun_ac010.py sample --db "$Lab\ccp.db" --out "$Ev\AC-02\migrate-start-sample.json"
```

复制后先核对：`bots==1`、7 表计数 `4/4/3/1/1/1/15`、`interaction_summaries==15`、`events/messages` 记入采样文件；任一不符就停止，不要迁移（前置失败，不是 AC 失败）：

```powershell
& $Py -c "import sqlite3,json; c=sqlite3.connect(r'$Lab\ccp.db'); print(json.dumps({'bots':c.execute('SELECT COUNT(*) FROM bots').fetchone()[0], **{t:c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ['personas','person_facts','person_profiles','group_facts','role_switch_state','chat_settings','memory_extract_runs','interaction_summaries','events','messages']}}, ensure_ascii=False))" `
    | Tee-Object "$Ev\AC-01\lab-db-before.txt"
```

**隔离库自建（不用 `--keep` 的常驻实例时）**：smoke 与 e2e 各自 `mkdtemp`，等价于全新 DB；两者都在起服后先跑 `seed_two_bots.py --base ... --a-self-id 20001 --b-self-id 20002`，禁止在迁移库上 seed。

## 3. 基线证据（已落盘，2026-11-23 04:1x）

| # | 检查 | 命令 | 结果 | 证据 |
|---|---|---|---|---|
| B1 | pytest 收集数 | `.\.venv\Scripts\python.exe -m pytest --collect-only -q` | exit 0；`227 tests collected in 0.79s` | `docs\evidence\v1.3.0\baseline\pytest-collect.txt` |
| B2 | pytest 全量 | `.\.venv\Scripts\python.exe -m pytest -q` | exit 0；`227 passed in 56.54s`；0 failed | `docs\evidence\v1.3.0\baseline\pytest-full.txt` |
| B3 | 隔离 smoke（04:24 旧基线，1 bot） | `scripts\smoke_isolated.py --port 8791 --onebot-port 13005` | exit 0；`SMOKE 14/14 passed`；S10 `bots=1`；真实群 160→160 delta=0 | `docs\evidence\v1.3.0\baseline\smoke-isolated.txt` |
| B4 | 两 bot fixture | `scripts\seed_two_bots.py --port 8791 --onebot-port 13005` | exit 0；`checks_passed=12 checks_failed=0`；fleet=2；delta=0；fake 发送 0 | `docs\evidence\v1.3.0\W1-07\seed-console.txt`；`docs\design\v1.3.0\fixture-two-bots.json` |
| B5 | staging/生产 DB 状态 | 只读 SQLite 计数 | staging 3 bots（无 `bot_080846a0515c`），`6/46/23/0/1/1/49`；生产 1 bot，`4/4/3/1/1/1/15` | `docs\evidence\v1.3.0\baseline\db-state.json` |
| B6 | AC-01/02/10 迁移副本（04:26 旧跑） | 在生产库只读副本 `data\migration-lab-qa\ccp.db` 上 dry-run → apply ×2 → schema/backfill → rollback → 再迁移 | AC-01 PASS（changed=9→0，schema ok）；AC-02 PASS（7 表哈希全等，drift 见缺陷 D17）；AC-10 部分 PASS（DB 回滚/再迁移通过，缺 v1.2.2 起服） | `docs\evidence\v1.3.0\AC-01\`、`AC-02\`、`AC-10\` |
| B7 | 当前工作树 pytest（非基线） | `.\.venv\Scripts\python.exe -m pytest -q`（04:29，阿拓新增测试后） | exit 0；`233 collected` / `233 passed` / 0 failed / 57.83s；迁移脚本 4 条测试 `4 passed` | `docs\evidence\v1.3.0\AC-01\pytest-current-worktree.txt`、`pytest-migrate-v130.txt` |
| B8 | 2-bot 隔离 smoke（04:58） | `scripts\smoke_isolated.py --port 8793 --onebot-port 13007`（8791 被阿拓占用） | exit 0；`SMOKE 14/14 passed`；`S10 [bots=2 duty=1 dup_account=0 seed_exit=0]`；seed `12/0`；真实群 160→160 delta=0 | `docs\evidence\v1.3.0\AC-09\smoke-isolated-2bot.txt` |
| B9 | AC-01/02/10 冻结字节复跑（04:59，`bb269ba`） | `git show bb269ba:scripts/...` 导出脚本 → `qa_rerun_ac010.py --label bb269ba` 跑 migrate→schema→backfill→rollback→verify→migrate | AC-01 PASS；AC-02 PASS（7 表）；AC-10 DB 级 PASS / 服务级 UNVERIFIED；36 checks / 0 failed | `docs\evidence\v1.3.0\AC-01\rc-bb269ba\`、`AC-02\rc-bb269ba\`、`AC-10\rc-bb269ba\` |
| B10 | 全量 pytest 冻结字节（05:00） | `git archive bb269ba` → `.pytest_tmp\rc-bb269ba-src`，`PYTHONPATH=<archive>\src`，`python -m pytest -q` | exit 0；`238 collected / 238 passed / 0 failed`；53.69s；`ccp.__file__` 在归档内 | `docs\evidence\v1.3.0\AC-09\rc-bb269ba\pytest.txt`、`pytest-collect.txt`、`pytest-summary.json` |

**基线口径**：B1 是收集数（227），B2 是通过数（227）；两者今天相等不代表可以混用。v1.3.0 新增 ≥25 条后，`collect-only` 应 ≥252，`passed` 也应 ≥252；如果只报 `collected=227` 就宣称 `passed≥227`，属于把收集当通过（D04）。

## 4. AC-01 ~ AC-10 执行卡

> 判据全部写成可读回的数值/字符串/退出码；不写“正常”“符合预期”。每条 AC 的 `$A/$B` 必须来自当次 fixture。

### AC-01 迁移幂等与结构完整

**现状**：**PASS（2026-11-23 04:59，冻结提交 `bb269ba` 字节，生产库只读副本 `$Lab`）**。三脚本与 `v130_migration_lib.py` 已提交；本提交同时包含 7 个 verify 子命令 `{schema,backfill,rollback,isolation,fleet,binding,bulk}`。本次按 `git show bb269ba:scripts/...` 导出的字节执行，SHA256 见 `$Ev\AC-01\rc-bb269ba\script-sha256.txt`。PRD 原文指向 `staging\data\ccp.db`，该库不是生产基线（缺陷 D02/决策 D13），执行卡使用 `$Lab` 副本。

**前置数据**
- DB：`$Lab\ccp.db`（从 `D:\Chatbot\data\ccp.db` 只读备份；含 `bot_080846a0515c`；迁移前 7 表计数 = 4/4/3/1/1/1/15；`interaction_summaries=15` 按决策 D12 的修正基线计，不再按 PRD 的 0）。
- bot：`bot_080846a0515c`，self_id `2147314156`，群 `[984074316]`，`work_state=working`。
- 状态：8787 只读；8788/8791 不启动；迁移只在 `$Lab` 副本上做。

**命令**

```powershell
& $Py scripts\migrate_v130_multibot.py --db "$Lab\ccp.db" --bot-id bot_080846a0515c `
    --dry-run --report "$Ev\AC-01\dryrun-report.json"
$r0 = $LASTEXITCODE
& $Py scripts\migrate_v130_multibot.py --db "$Lab\ccp.db" --bot-id bot_080846a0515c `
    --apply --backup-dir "$Lab\backup" --report "$Ev\AC-01\migrate-report-1.json"
$r1 = $LASTEXITCODE
& $Py scripts\migrate_v130_multibot.py --db "$Lab\ccp.db" --bot-id bot_080846a0515c `
    --apply --backup-dir "$Lab\backup" --report "$Ev\AC-01\migrate-report-2.json"
$r2 = $LASTEXITCODE
& $Py scripts\verify_v130.py schema --db "$Lab\ccp.db" `
    --baseline "$Root\docs\design\v1.3.0\baseline-v122.json" `
    --json "$Ev\AC-01\schema-verify.json" 2>&1 | Tee-Object "$Ev\AC-01\schema-verify.txt"
$r3 = $LASTEXITCODE
```

**通过判据**（全部满足）
1. `$r0 -eq 0`、`$r1 -eq 0`、`$r2 -eq 0`、`$r3 -eq 0`。
2. `dryrun-report.json.ok == true`、`message == "dry_run: no writes"`、`changed == 0`。
3. `migrate-report-1.json.ok == true`、`changed == 9`、`backup_integrity == "ok"`；`migrate-report-2.json.ok == true`、`changed == 0`、`message == "already_migrated"`（D11 已闭环）。
4. `schema-verify.json.schema_ok == true`；`orphans == 0`；9 张表 `bot_id` 非空（`null_or_empty=0`）；`integrity_check == "ok"`；`foreign_key_check == []`；`duplicate_self_id == []`。
5. 复合唯一键存在：`personas(bot_id,role_id)`、`person_facts(bot_id,role_id,person_id,fact_key)`、`chat_settings(bot_id,session_id)`、`role_switch_state(bot_id)`；`bots.self_id` 唯一部分索引存在。
6. `migrate-report-1.json.counts_before` 与 `$Ev\AC-01\lab-db-before.txt` 的 7 项逐项相等；`counts_after` 与 `counts_before` 相等（含 `interaction_summaries=15`）。

**证据落盘**：`$Ev\AC-01\rc-bb269ba\`：`dryrun-report.json`、`migrate-report-1.json`、`migrate-report-2.json`、`schema-verify.json`、`schema-verify.txt`、`script-sha256.txt`、`summary.json`、`SUMMARY.md`；迁移前采样见 `AC-02\rc-bb269ba\migrate-start-sample.json`。

**依赖/Owner**：脚本已提交 `bb269ba`（阿拓）；阿验执行并留证。发版前用 RC tag 的字节再复跑。

---

### AC-02 主 bot 数据逐项一致

**现状**：**PASS（2026-11-23 04:59，仅限 7 张不可变表；冻结提交 `bb269ba`）**；`verify backfill` exit 0、`failures=[]`、7 表计数与哈希全等。`drift` 只剩 `events/messages` 追加表（按决策 D12 在迁移开始前采样，只判不丢行）；`interaction_summaries=15` 与修正后基线一致，不再漂移。脚本对 drift 仍返回 `ok=true`（缺陷 D17），所以 AC-02 的 PASS 由本执行卡显式断言 drift 集合，不只看退出码。

**前置数据**
- DB：`$Lab\ccp.db`（生产只读副本，1 bot），已完成 AC-01 迁移（`schema_version=1.3.0`）。
- bot：`bot_080846a0515c` / self_id `2147314156`；迁移前采样见 `$Ev\AC-02\migrate-start-sample.json`（决策 D12）。
- 基线：`baseline-v122.json` 的 `db.counts`/`db.hashes_sha256`（7 张不可变表 + `announce_fires`）。

**命令**

```powershell
# 若尚未采样：在 apply 之前采样（时间基准）
& $Py scripts\qa_rerun_ac010.py sample --db "$Lab\ccp.db" --out "$Ev\AC-02\migrate-start-sample.json"
& $Py scripts\verify_v130.py backfill --db "$Lab\ccp.db" --bot-id bot_080846a0515c `
    --baseline "$Root\docs\design\v1.3.0\baseline-v122.json" `
    --json "$Ev\AC-02\backfill.json" 2>&1 | Tee-Object "$Ev\AC-02\backfill.txt"
$r = $LASTEXITCODE
```

**通过判据**
1. `$r -eq 0`；`backfill.json.ok == true`；`backfill.json.failures == []`。
2. 7 张不可变表逐表 `count_ok==true && hash_ok==true`：`personas=4`、`person_facts=4`、`person_profiles=3`、`group_facts=1`、`role_switch_state=1`、`chat_settings=1`、`memory_extract_runs=15`；`announce_fires` 哈希相等。
3. `counts.interaction_summaries == 15`，且等于 `migrate-start-sample.counts.interaction_summaries`（决策 D12；不再按 PRD 的 0 判）。
4. 主 bot 的 `bot_id` 为 `bot_080846a0515c`，`foreign_bot_rows` 为空（`bot_id IS NULL OR bot_id='' OR bot_id<>?` 的行数为 0）。
5. `drift` 只允许 `events`、`messages` 两条，且每条 `drift.count >= migrate-start-sample.counts[table]`（追加表只判不丢行）；出现第 3 条 drift、或 `interaction_summaries` drift、或任一 7 表不等 → FAIL（缺陷 D17 的豁免规则）。

**证据落盘**：`$Ev\AC-02\migrate-start-sample.json`、`backfill.json`、`backfill.txt`。

**依赖/Owner**：阿拓 W1-03/W2-01（脚本）；阿策 D12 基线口径；阿验执行。缺陷 D17（drift 仍 ok=true）未修前，本 AC 的 PASS 只对「执行卡显式断言」成立。

---

### AC-03 同一群两个 bot 的提示词不串

**现状**：待 W2（`isolation` 子命令已随 `bb269ba` 提交；但 `chat_settings.bot_id` 与复合键要 v1.3.0 迁移后的库，隔离库目前仍是 1.2.3 schema，尚未验收）。**只在隔离库上跑，不碰迁移库**（决策 D13）。

**前置数据**
- DB：`$Iso\ccp.db`（8791 隔离实例，v1.3.0 schema，已跑 `seed_two_bots.py --require-v130 --a-self-id 20001 --b-self-id 20002`）。
- bot：A=`$A`（self_id `20001`，群 984074316，working，1 条人设/事实/班次）；B=`$B`（self_id `20002`，0 群，stopped，无人设/事实）。
- session：`qq:group:984074316`；两 bot 同群。

**命令**

```powershell
& $Py scripts\verify_v130.py isolation --base-url $Base --bot-a $A --bot-b $B `
    --session 'qq:group:984074316' --json "$Ev\AC-03\isolation.json"
$r = $LASTEXITCODE
curl.exe -s "$Base/api/chat/settings?bot_id=$A&session_id=qq:group:984074316" |
    Out-File "$Ev\AC-03\chat-settings-A.json" -Encoding utf8
curl.exe -s "$Base/api/chat/settings?bot_id=$B&session_id=qq:group:984074316" |
    Out-File "$Ev\AC-03\chat-settings-B.json" -Encoding utf8
& $Py -c "import sqlite3,json; c=sqlite3.connect(r'$($fx.db)'); rows=c.execute(\"SELECT bot_id,session_id FROM chat_settings WHERE session_id='qq:group:984074316' AND bot_id IN (?,?)\",(r'$A',r'$B')).fetchall(); print(json.dumps(rows,ensure_ascii=False))" |
    Tee-Object "$Ev\AC-03\db-chat-settings.txt"
```

**通过判据**
1. `$r -eq 0`；`isolation.json.leaks == 0`。
2. A 写入 `A-only` 后 `chat-settings-A.json` 逐字读回 `A-only`；B 写入 `B-only` 后逐字读回 `B-only`；B 的文本不含 `A-only`。
3. DB 中该 session 在 A/B 两个 `bot_id` 下各有 1 行，共 2 行；每行 `session_id` 都是 `qq:group:984074316`。
4. 20 次交错读写后 `leaks == 0`；两次 GET 的 HTTP 状态码均为 200。

**证据落盘**：`$Ev\AC-03\isolation.json`、`chat-settings-A.json`、`chat-settings-B.json`、`db-chat-settings.txt`。

**依赖/Owner**：阿拓 W2-01/W2-02/W2-03；阿验 W2-04。

---

### AC-04 同一群两个 bot 的人设/记忆/班次不串

**现状**：待 W2（`isolation` 子命令已随 `bb269ba` 提交；三张表的 `bot_id` 需要 v1.3.0 迁移后的 schema，隔离库尚未迁移验收）。**只在隔离库上跑**（决策 D13）。

**前置数据**
- DB：同 AC-03 的 `$Iso\ccp.db`，且 `seed_two_bots.py --require-v130` 断言 `personas/person_facts/role_switch_state` 各为 `ok`。
- A：1 条人设（role `xiaozao`）、1 条事实（`qa_fixture_fact`）、1 个班次（`xiaozao`）。
- B：0 条人设、0 条事实、无班次。

**命令**

```powershell
& $Py scripts\verify_v130.py isolation --base-url $Base --bot-a $A --bot-b $B `
    --session 'qq:group:984074316' --scope 'persona,memory,role' `
    --json "$Ev\AC-04\isolation-all.json"
$r = $LASTEXITCODE
& $Py -c "import sqlite3,json; c=sqlite3.connect(r'$($fx.db)'); q={t:c.execute(f'SELECT COUNT(*) FROM {t} WHERE bot_id IN (?,?)',(r'$A',r'$B')).fetchone()[0] for t in ['personas','person_facts','role_switch_state']}; print(json.dumps(q,ensure_ascii=False))" |
    Tee-Object "$Ev\AC-04\db-rows.txt"
```

**通过判据**
1. `$r -eq 0`；`isolation-all.json.leaks == 0`。
2. A 写入人设/事实/班次后，B 读回为空或 B 自己的值；切回 A 原样。
3. `personas`、`person_facts`、`role_switch_state` 在 `bot_id IN (A,B)` 范围内各 2 行（A/B 各 1），且每行 `bot_id` 正确；**本 AC 只连隔离库，迁移库里有 4 条主 bot 人设，混库即作废**（决策 D13）。
4. B 的读回结果不含 A 的人设标记 `QA fixture A`、事实 `qa_fixture_fact`、班次 `xiaozao`。

**证据落盘**：`$Ev\AC-04\isolation-all.json`、`db-rows.txt`。

**依赖/Owner**：阿拓 W2-01/W2-02；阿验 W2-04。

---

### AC-05 全量矩阵字段与排序

**现状**：待 W2（`fleet` 子命令已随 `bb269ba` 提交；`/api/fleet/overview` 在 1.2.3 上仍 404，需要 v1.3.0 实例与迁移后的多 bot 数据，隔离库尚未验收）。契约已由决策 D16 冻结：`anomaly: bool` 逐行、顶层 `anomaly_bots: int`，**不再有 `anomaly_count`**。

**前置数据**
- DB：`$Iso\ccp.db`（2 个 bot，A online/working，B unbound/stopped；决策 D13 只连隔离库）。
- 消息与错误计数：A/B 各自的 `messages`、`events(level=error, ts>=now-5m)` 可读。
- 状态三档：`bots.last_seen_at` 可改（D9），用于 `stale>15s` / `status_unknown>60s`。

**命令**

```powershell
curl.exe -s "$Base/api/fleet/overview" | Out-File "$Ev\AC-05\overview.json" -Encoding utf8
& $Py scripts\verify_v130.py fleet --base-url $Base --db "$($fx.db)" `
    --json "$Ev\AC-05\fleet.json"
$r = $LASTEXITCODE
& $Py -c @"
import sqlite3, json
from datetime import datetime
now = datetime.now().astimezone()
start = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
c = sqlite3.connect(r'$($fx.db)')
c.row_factory = sqlite3.Row
today = {r['bot_id']: r['n'] for r in c.execute('SELECT bot_id, COUNT(*) AS n FROM messages WHERE ts >= ? GROUP BY bot_id', (start,))}
errs = {r['bot_id']: r['n'] for r in c.execute("SELECT bot_id, COUNT(*) AS n FROM events WHERE level='error' AND ts >= ? GROUP BY bot_id", (int(now.timestamp() * 1000) - 300000,))}
print(json.dumps({'bots': c.execute('SELECT COUNT(*) FROM bots').fetchone()[0], 'local_midnight_ms': start, 'today_messages': today, 'errors_5m': errs}, ensure_ascii=False))
"@ | Tee-Object "$Ev\AC-05\sql-counts.txt"
```

**通过判据**
1. `$r -eq 0`；`overview.json.items` 行数 = `SELECT COUNT(*) FROM bots`（隔离库 = 2）。
2. 每行含：`bot_id,name,platform,online,gateway_ready,group_count,current_role,today_messages,errors_5m,last_switch_at,last_seen,status,work_state,stale,status_unknown,anomaly`；缺任一异常相关字段即 FAIL。
3. 顶层含 `updated_at`（毫秒整数）与 `anomaly_bots`（int）；**不得再出现 `anomaly_count`**（决策 D16）。
4. B 行在 A 行之前；B：`online=false`、`gateway_ready=false`、`group_count=0`；A：`online=true`、`gateway_ready=true`、`group_count=1`。
5. `today_messages`/`errors_5m` 与 `sql-counts.txt` 的 SQL 计数逐项相等（差值 0）。
6. 逐行复算 `anomaly == (stale or status_unknown or work_state!='working' or gateway_ready==false or errors_5m>0)`；`anomaly_bots == sum(1 for row in items if row.anomaly)`；任一不等即 FAIL（决策 D16）。
7. D9 三档：`last_seen_at` 改为 now-5s/now-20s/now-90s 后分别读回 `stale=false` / `stale=true` / `status_unknown=true`，>60s 时 `online` 为 `null` 或不显示。

**证据落盘**：`$Ev\AC-05\overview.json`、`fleet.json`、`sql-counts.txt`、`d9-stale-fresh.json`、`d9-stale-20s.json`、`d9-unknown-90s.json`。

**依赖/Owner**：阿拓 W2-03、阿构 W3-01；阿验 W3-05。

---

### AC-06 一个 QQ 只能绑一个 bot

**现状**：待 W2（`binding` 子命令已随 `bb269ba` 提交；`bots.self_id` 唯一索引与 409 需要 v1.3.0 迁移后的库，隔离库尚未验收）。隔离库 A/B 用 `20001/20002`（决策 D13），撞号对象取 A 的实际 `self_id`，不写死生产号。

**前置数据**
- DB：`$Iso\ccp.db`；A=`$A`，`self_id=20001`，`name=$($fx.bot_a.name)`；B=`$B`，`self_id=20002`。
- 第三方：`2472674814` 在 staging 的 QQ 账号列表里“已登录、未登记 bot”的状态需先只读确认；没有就跳过该子判据并记 UNVERIFIED。

**命令**

```powershell
& $Py scripts\verify_v130.py binding --base-url $Base --bot-a $A `
    --dup-self-id 20001 --json "$Ev\AC-06\binding.json"
$r = $LASTEXITCODE
curl.exe -s -o "$Ev\AC-06\post-dup-body.json" -w '%{http_code}\n' `
    -X POST "$Base/api/bots" -H "content-type: application/json" `
    -d '{"platform":"qq","name":"dup","config":{"self_id":"20001"}}' |
    Tee-Object "$Ev\AC-06\post-dup-status.txt"
curl.exe -s -o "$Ev\AC-06\patch-dup-body.json" -w '%{http_code}\n' `
    -X PATCH "$Base/api/bots/$B" -H "content-type: application/json" `
    -d '{"config":{"self_id":"20001","groups":[]}}' |
    Tee-Object "$Ev\AC-06\patch-dup-status.txt"
```

**通过判据**
1. `$r -eq 0`；POST 与 PATCH 的 HTTP 状态码都是 `409`。
2. 两个响应体 `detail.code == "qq_already_bound"`；`detail.bot_id == $A`；`detail.bot_name == $($fx.bot_a.name)`（从 fixture 读，不写死“值班小舟”，缺陷 D08）。
3. A 的 `self_id` 仍为 `20001`，B 的 `self_id` 仍为 `20002`（未被覆盖）。
4. `binding.json.sql_unique_error` 包含 `UNIQUE constraint failed`（证明是 DB 约束，不只是应用层）。
5. 若 `2472674814` 处于“已登录未登记”：默认 POST 返回 409 `qq_logged_in_unbound`；带 `confirm_unbound=true` 才允许（该子项没有命令则记 UNVERIFIED，缺陷 D09）。

**证据落盘**：`$Ev\AC-06\binding.json`、`post-dup-body.json`、`post-dup-status.txt`、`patch-dup-body.json`、`patch-dup-status.txt`。

**依赖/Owner**：阿拓 W2-03；阿构 W3-04；阿验。

---

### AC-07 批量预览、默认不选、确认词与 token

**现状**：待 W2（`bulk` 子命令已随 `bb269ba` 提交；`/api/fleet/bulk/preview|execute` 已在该提交实现，但仍需 v1.3.0 schema 与隔离库实测）。契约已由决策 D14 冻结：`requires_confirm: bool`、`confirm` 与 `confirm_word` 逐字相等、`preview_token` 一次性 TTL 300 秒并绑定 `bot_ids+action`。

**前置数据**
- DB：`$Iso\ccp.db`；A working、B stopped/unbound；执行前记录两者 `work_state`。
- 批量动作：`stop`（停用）；影响面按 D7 计算：`affected_bots`=已选且可执行数，`affected_groups`=这些 bot 群白名单并集去重数，`skipped`=未接入/离线数；**不写死数字**。

**命令**

```powershell
& $Py -c "import sqlite3,json; c=sqlite3.connect(r'$($fx.db)'); print(json.dumps([list(r) for r in c.execute('SELECT id,work_state FROM bots WHERE id IN (?,?)',(r'$A',r'$B'))],ensure_ascii=False))" |
    Tee-Object "$Ev\AC-07\db-work-state-before.txt"
& $Py scripts\verify_v130.py bulk --base-url $Base --bot-a $A --bot-b $B `
    --json "$Ev\AC-07\bulk.json"
$r = $LASTEXITCODE
# TTL 300 秒真等待（不拿 ttl_seconds=0.05 的实现自测替代验收）
$p = curl.exe -s -X POST "$Base/api/fleet/bulk/preview" -H "content-type: application/json" `
     -d "{`"action`":`"stop`",`"bot_ids`":[`"$A`",`"$B`"]}" | ConvertFrom-Json
$p | ConvertTo-Json -Depth 6 | Out-File "$Ev\AC-07\preview-ttl.json" -Encoding utf8
Start-Sleep -Seconds 301
curl.exe -s -o "$Ev\AC-07\execute-after-ttl.json" -w '%{http_code}\n' `
    -X POST "$Base/api/fleet/bulk/execute" -H "content-type: application/json" `
    -d "{`"preview_token`":`"$($p.preview_token)`",`"confirm`":`"$($p.confirm_word)`"}" |
    Tee-Object "$Ev\AC-07\execute-after-ttl-status.txt"
& $Py -c "import sqlite3,json; c=sqlite3.connect(r'$($fx.db)'); print(json.dumps([list(r) for r in c.execute('SELECT id,work_state FROM bots WHERE id IN (?,?)',(r'$A',r'$B'))],ensure_ascii=False))" |
    Tee-Object "$Ev\AC-07\db-work-state-after.txt"
```

**通过判据**
1. `$r -eq 0`；`bulk.json.ok == true`。
2. `bot_ids=[]` 预览：HTTP 400，`detail.code == "no_bots_selected"`；直接提交未接入 B：HTTP 400 `bot_unbound`（D8）。
3. 选 A+B 预览：`selected==2`；`affected_bots==1`（A 可执行）；`affected_groups==len(群白名单并集)`（1）；`skipped==1`；`skipped_unbound==1`；`requires_confirm` 是 bool；`confirm_word` 非空且由服务端生成；`preview.affected_group_ids` 集合 == 这些 bot 群白名单并集（不含 `discovered`/`history`）。
4. `preview.work_state_unchanged == true`，且 `preview.work_state_before` 与 `db-work-state-before.txt` 逐项一致（预览阶段不改状态）。
5. 无 token 执行 400；缺/错 `confirm` 400 `confirm_mismatch`；正确 token + `confirm_word` 执行 200；A `work_state=paused`，B 仍 `stopped`；`executed==affected_bots`、`skipped==1`；execute 后实际变更群并集与 `preview.affected_group_ids` 逐项相等（集合相等，顺序无关）。
6. 同一 token 第二次执行 400 `token_invalid`；等待 301 秒后执行 → HTTP 400、`detail.code=="token_invalid"`；换 action 或换 bot 集合 → 400。
7. 审计事件含 `action`、选中列表、跳过原因、执行结果；`DELETE`/`unknown` 动作 400。

**证据落盘**：`$Ev\AC-07\bulk.json`、`db-work-state-before.txt`、`db-work-state-after.txt`、`preview-ttl.json`、`execute-after-ttl.json`、`execute-after-ttl-status.txt`、`audit.json`。

**依赖/Owner**：阿拓 W2-03；阿构 W3-02；阿验。

---

### AC-08 运维页实例/bot 分层

**现状**：**BLOCKED（不是 PARTIAL）** — `/api/ops/summary` 当前仍是扁平 `version,git,gateway,...`；仓库内没有 `scripts\e2e_v130.py`。决策 D15 规定：必须 headless 浏览器脚本跑 DOM+截图，无脚本/无浏览器即 AC FAIL，不降级人工。

**前置数据**
- 实例：`$Base`（v1.3.0 RC，隔离库 2 bot）。
- 页面：`/ops`；视口 1280×720；headless Chromium/Playwright 可用。

**命令**

```powershell
curl.exe -s "$Base/api/ops/summary" | Out-File "$Ev\AC-08\ops-summary.json" -Encoding utf8
$s = Get-Content "$Ev\AC-08\ops-summary.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$top = @($s.PSObject.Properties.Name | Sort-Object)
if (($top -join ',') -ne 'bots,instance') { throw "ops/summary 顶层不是 instance+bots：$($top -join ',')" }

& $Py scripts\e2e_v130.py ops --base $Base --viewport 1280x720 `
    --json "$Ev\AC-08\dom.json" --screenshot "$Ev\AC-08\ops-1280x720.png"
$r = $LASTEXITCODE
```

**通过判据**
1. `$r -eq 0`；`dom.json` 由仓库脚本生成，不接受手工截图。
2. 顶层 key 集合恰为 `{instance, bots}`（顺序不限）。
3. `instance` 含 `version,tag,commit,port,backup,release`；`bots[]` 每项含 `bot_id,gateway,account,groups,model`。
4. `bots[]` 内不出现 `version/tag/commit/port/backup/release`；`instance` 内不出现 `bot_id/gateway/account/groups/model`。
5. DOM：`[data-ops-scope="instance"]` 数量 = 1；`[data-ops-scope="bot"]` 数量 = bot 数（2）；`dom.json.instance_scope_count`/`bot_scope_count` 与页面实际计数一致。
6. 截图 `ops-1280x720.png` 存在、可打开、尺寸 1280×720；页内存在 `[data-shot-id]` 且 `dom.json.shot_id` 与之一致；无重叠由脚本按元素包围盒断言（`overlaps == []`），不允许“人工目检”。
7. `e2e_v130.py` 缺失、浏览器启动失败、或 `data-shot-id` 缺失 → AC-08 FAIL（决策 D15）。

**证据落盘**：`$Ev\AC-08\ops-summary.json`、`dom.json`、`ops-1280x720.png`。

**依赖/Owner**：阿拓 W2-03、阿构 W3-03、阿绘 W1-05；e2e 脚本阿验 W3-05。

---

### AC-09 多 bot smoke 与全量 pytest

**现状**：**PARTIAL（S10 已闭环；pytest 238 未达 252）** — `smoke_isolated.py` 已改：起服前拒绝占用端口，起服后先跑 `seed_two_bots.py --base --a-self-id 20001 --b-self-id 20002`，S10 断言 `bots>=2 duty>=1 dup_account=0`；2026-11-23 **04:58** 在 **8793/13007** 实测 **14/14、S10 `bots=2 duty=1 dup_account=0`、真实群 160→160 delta=0**（缺陷 D03 关闭）；04:53 的 8791 跑因阿拓 fixture 端口争用作废。pytest 在 `bb269ba` 上 **238 passed**（`AC-09\rc-bb269ba\`），收集/通过口径仍按 D04 分列。

**前置数据**
- 代码：`bb269ba` 冻结字节（7 个 verify 子命令已提交）；pytest 新增用例 ≥25 条。
- 端口：8791/13005 优先；被占用（阿拓 fixture）则用 8793/13007。smoke 启动前会拒绝已占用端口。
- 真实群：984074316 只读计数，前后必须相等。
- 隔离库：smoke 自建临时库，起服后 seed A/B（20001/20002）；不在迁移库上跑。

**命令**

```powershell
cd $Root
# 先查端口；被占则把下面命令改成 --port 8793 --onebot-port 13007
Get-NetTCPConnection -LocalPort 8791,13005 -State Listen -ErrorAction SilentlyContinue
$before = & $Py -c "import sqlite3; c=sqlite3.connect(r'file:D:\Chatbot\data\ccp.db?mode=ro',uri=True); print(c.execute(\"SELECT COUNT(*) FROM messages WHERE session_id='qq:group:984074316'\").fetchone()[0])"
& $Py -m pytest --collect-only -q 2>&1 | Tee-Object "$Ev\AC-09\pytest-collect.txt"
$collectExit = $LASTEXITCODE
& $Py -m pytest -q 2>&1 | Tee-Object "$Ev\AC-09\pytest.txt"
$pytestExit = $LASTEXITCODE
& $Py scripts\smoke_isolated.py --port 8793 --onebot-port 13007 2>&1 |
    Tee-Object "$Ev\AC-09\smoke-isolated.txt"
$smokeExit = $LASTEXITCODE
$after = & $Py -c "import sqlite3; c=sqlite3.connect(r'file:D:\Chatbot\data\ccp.db?mode=ro',uri=True); print(c.execute(\"SELECT COUNT(*) FROM messages WHERE session_id='qq:group:984074316'\").fetchone()[0])"
"$before`n$after" | Out-File "$Ev\AC-09\prod-delta.txt" -Encoding utf8
```

**通过判据**
1. `$collectExit -eq 0`；`pytest-collect.txt` 末行 `(\d+) tests collected`，把数字写入报告；**收集数不作为通过数**。
2. `$pytestExit -eq 0`；`pytest.txt` 末行 `(\d+) passed`，且不含 `failed`/`error`；v1.2.2 基线 = `227 passed`；v1.3.0 RC 目标 = `passed >= 252`（227 + ≥25 新用例），`passed >= 227` 只是最低门槛。
3. `$smokeExit -eq 0`；`smoke-isolated.txt` 末行 `SMOKE 14/14 passed`。
4. S10 行必须同时含 `bots=2`（或更大）、`duty=1`（或更大）、`dup_account=0`；并出现 `SEED SUMMARY ... checks_failed=0`（`--base` 模式 12 项、自起栈 13 项；证明先 seed 两 bot，不是空库假绿）。2026-11-23 04:58 实测（8793/13007，`--base`）：`S10 PASS ... [bots=2 duty=1 dup_account=0 seed_exit=0]`。
5. 真实群 984074316：`[$after] - [$before] -eq 0`；smoke 的 `INFO real-group ... delta=0` 也必须为 0。
6. 全程 `Get-NetTCPConnection -LocalPort 8787,3000,3001,5099` 不出现新增监听；8791 只绑 `127.0.0.1`。

**证据落盘**：`$Ev\AC-09\pytest-collect.txt`、`pytest.txt`、`smoke-isolated.txt`、`prod-delta.txt`、`ports.txt`。

**依赖/Owner**：阿验 W3-06（改 `smoke_isolated.py` 多 bot + S10 判据）；阿拓支持。

---

### AC-10 迁移 → 回滚 → 再迁移

**现状**：**PARTIAL PASS（2026-11-23 04:59，冻结提交 `bb269ba`，副本）**。DB 回滚、列移除、校验、再迁移均已通过；缺“用 v1.2.2 代码起服并读回 1 bot/班次”这一步（缺陷 D10，留 W2-05），所以不能判全 PASS。

**前置数据**
- 备份：AC-01 在 `$Lab` 上生成的 `pre-v130-*` 冷备；实际路径以 `migrate_v130_multibot.py --backup-dir "$Lab\backup"` 为准。
- 副本：`$Root\.pytest_tmp\v130-rollback-check\ccp.db`；不得指向 `D:\Chatbot\data\ccp.db`。
- 代码：v1.2.2 worktree（`7880700`）；v1.3.0 实例必须先停 8788/8791。
- 基线：`migrate-start-sample.json`（决策 D12；7 表 + interaction_summaries + events/messages）。

**命令**（已验证部分）

```powershell
$Rb = "$Root\.pytest_tmp\v130-rollback-check"
$pre = (Get-ChildItem "$Lab\backup\pre-v130-*\ccp.db" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
if (-not $pre) { throw "no pre-migration backup; AC-01 failed" }
New-Item -ItemType Directory -Force "$Root\.pytest_tmp\v130-rollback-check" | Out-Null
Copy-Item $pre "$Root\.pytest_tmp\v130-rollback-check\ccp-pre.db" -Force
Copy-Item "$Lab\ccp.db" "$Root\.pytest_tmp\v130-rollback-check\ccp.db" -Force
& $Py scripts\rollback_v130_multibot.py --db "$Root\.pytest_tmp\v130-rollback-check\ccp.db" `
    --backup "$Root\.pytest_tmp\v130-rollback-check\ccp-pre.db" --apply `
    --report "$Ev\AC-10\rollback-report-check.json"
$r1 = $LASTEXITCODE
# 回滚后立即查列（不要先再迁移，否则会把 bot_id 又加回来）
& $Py -c "import sqlite3,json; c=sqlite3.connect(r'$Root\.pytest_tmp\v130-rollback-check\ccp.db'); print(json.dumps({t:any(x[1]=='bot_id' for x in c.execute(f'PRAGMA table_info({t})')) for t in ['personas','person_facts','person_profiles','group_facts','deleted_facts','interaction_summaries','role_switch_state','chat_settings','memory_extract_runs']},ensure_ascii=False))" |
    Tee-Object "$Ev\AC-10\rollback-columns-before-remigrate.txt"
& $Py scripts\verify_v130.py rollback --db "$Root\.pytest_tmp\v130-rollback-check\ccp.db" `
    --baseline "$Root\docs\design\v1.3.0\baseline-v122.json" `
    --json "$Ev\AC-10\verify-rollback-before-remigrate.json"
$r2 = $LASTEXITCODE
# UNVERIFIED：停 8788/8791，用 v1.2.2 代码起服并读版本/bot 数（D10）
# git -C $Root worktree add --detach "$Root\.pytest_tmp\v122" 7880700
# $env:PYTHONPATH = "$Root\.pytest_tmp\v122\src"
# & $Py -m ccp --host 127.0.0.1 --port 8788 --db "$Root\.pytest_tmp\v130-rollback-check\ccp.db" --no-mock
& $Py scripts\migrate_v130_multibot.py --db "$Root\.pytest_tmp\v130-rollback-check\ccp.db" `
    --bot-id bot_080846a0515c --apply --backup-dir "$Root\.pytest_tmp\v130-rollback-check\backup" `
    --report "$Ev\AC-10\remigrate-report.json"
$r3 = $LASTEXITCODE
```

**通过判据**
1. `$r1 -eq 0`、`$r2 -eq 0`、`$r3 -eq 0`。
2. 回滚后（再迁移之前）`PRAGMA table_info` 中 9 张表均无 `bot_id` 列，读回 false；`integrity_check=ok`。
3. 回滚后 7 张不可变表计数/哈希与 `baseline-v122.json` 一致；`interaction_summaries` 仍为 15；`drift` 只允许 `events/messages` 且 `count >= migrate-start-sample`（决策 D12）；出现第三条或 7 表任一不等 → FAIL（缺陷 D17 的豁免规则）。
4. **UNVERIFIED**：v1.2.2 起服后 `/api/system/info.version == "1.2.2"`，`/api/fleet/bots` 返回 1 条（`bot_080846a0515c`），群 `[984074316]`，班次与迁移前一致。缺这一步，AC-10 只能 PARTIAL（缺陷 D10）。
5. 再次迁移 `remigrate-report.json.ok == true`、`changed == 9`；全程只操作 `$Root\.pytest_tmp` 副本，`D:\Chatbot\data\ccp.db` 的计数不变。

**证据落盘**：`$Ev\AC-10\rollback-report-check.json`、`rollback-columns-before-remigrate.txt`、`verify-rollback-before-remigrate.json`、`remigrate-report.json`、`v122-info.json`（待补）、`rollback-db-before-after.txt`。

**依赖/Owner**：阿拓 W1-03/W2-05；阿验 W4-03。发版演练前补 v1.2.2 起服步骤。

## 5. 生产零改动（闸门，不计产品 AC）

```powershell
git -C D:\Chatbot\app status --porcelain
git -C D:\Chatbot\app rev-parse HEAD
(Invoke-RestMethod http://127.0.0.1:8787/api/system/info).version
Get-NetTCPConnection -LocalPort 8788 -State Listen -ErrorAction SilentlyContinue
```

**通过**：`status --porcelain` 为空；HEAD = `7880700066257949bc46cb6ac83caf7afde61be3`；version = `1.2.2`；8788 在 W1 期间没有本计划启动的监听（是否已被阿拓占用以执行时 `Get-NetTCPConnection` 为准）。当前只读实测：8787 version 1.2.2，8788 未被本计划监听。

## 6. 当前可执行性汇总（2026-11-23 05:00，bb269ba）

| AC | 当前状态 | 阻断项 | 现在能做什么 |
|---|---|---|---|
| AC-01 | **PASS**（`bb269ba` 字节） | RC tag 未打 | dry-run → apply ×2 → schema 全跑通；sha256 已留 |
| AC-02 | **PASS**（7 张不可变表） | 缺陷 D17（drift 仍 ok=true）；执行卡已显式断言 drift 集合 | 7 表计数/哈希全等；`interaction_summaries=15`；events/messages 按迁移开始采样只判不丢行 |
| AC-03 | 待 W2 | `chat_settings` 仍无 `bot_id`/复合键（bb269ba 的 API 仍按 `session_id` 单键）；隔离库未迁移 | `isolation` 命令已提交，可等 schema 就绪后跑 |
| AC-04 | 待 W2 | `personas/person_facts/role_switch_state` 的 `bot_id` 未迁移；`isolation` 已提交 | 无 |
| AC-05 | 待 W2 | `/api/fleet/overview` 在 1.2.3 上 404；bb269ba 仍返回 `anomaly_count`、缺 `anomaly_bots`/`stale`/`status_unknown`（D05） | 只读确认端点 404；契约已冻结 |
| AC-06 | 待 W2 | `/api/bots/{bot_id}/gateway` 未实现（bb269ba 只有全局 `/gateway`）；`bots.self_id` 唯一索引需迁移 | 无 |
| AC-07 | 待 W2 | bulk API 已随 bb269ba 实现；仍需 v1.3.0 schema/隔离库实测；D06 的 300s TTL 待验收 | TTL 301 秒用例已写好 |
| AC-08 | **BLOCKED / FAIL** | D07/D15：仓库无 `e2e_v130.py`，无法 headless DOM+截图 | 只能验 API 形状（当前会失败） |
| AC-09 | **PARTIAL（S10 已闭环）** | D04 pytest 目标口径；238 passed 未达 252 | smoke 14/14（2 bot）；pytest 238/238（bb269ba） |
| AC-10 | **PARTIAL（DB 级 PASS）** | D10 缺 v1.2.2 起服（留 W2-05） | DB 回滚、列移除、校验、再迁移已跑通 |

## 7. AC 缺陷清单（摘要）

> 完整版：`D:\Chatbot\staging\docs\design\v1.3.0\ac-defects-v130.md`。本清单只报缺陷，不回写 PRD。**当前 10 条未闭环（P0 4、P1 4、P2 2）+ 8 条已闭环/由决策关闭。**
>
> 编号消歧：下表 `D01–D18` 是缺陷号；`DECISIONS-v130.md` 的 `D12–D17` 是决策号，不同义。

| ID | 级别 | AC | 缺陷 | 状态（05:00） | 关闭条件 / 下一步 |
|---|---|---|---|---|---|
| D01 | P0 | 03~07 | `verify_v130.py` 曾缺 `isolation/fleet/binding/bulk` | **已闭环（bb269ba）** | 7 子命令已提交；`--help` 列出 `{schema,backfill,rollback,isolation,fleet,binding,bulk}`；脚本 SHA256 见 rc-bb269ba |
| D02 | P0 | 01~07 | 迁移库与夹具库混用，唯一绑定/计数必冲突 | **阿策/阿验修复中** | 双库落文档 + 迁移库 `bots==1`、隔离库 `bots==2`；见 §7.1 |
| D03 | P0 | 09 | smoke 临时库无 seed；S10 写死 1 bot | **已闭环（阿验 W3-06）** | 04:58 14/14、`S10 [bots=2 duty=1 dup_account=0]`；证据 `AC-09\smoke-isolated-2bot.txt` |
| D04 | P1 | 09 | collected 与 passed 混用；RC 目标未提高 | 未闭环 | 报告分列 collected/passed；RC `passed>=252`；当前 238 |
| D05 | P0 | 05 | `anomaly_count` 不在契约；缺 `anomaly_bots`/`stale`/`status_unknown` | **阿拓修复中（bb269ba 仍返回 anomaly_count）** | 实现 `anomaly:bool` + 顶层 `anomaly_bots`，删除 `anomaly_count`；AC-05 复算通过 |
| D06 | P0 | 07 | `requires_confirm`/`confirm_word`/TTL 曾未定义 | **待验收（bb269ba 已实现 requires_confirm/confirm_word/TTL 300）** | AC-07 的 301 秒 TTL、一次性、换 action/bot 集合全部通过 |
| D07 | P0 | 08 | DOM/截图无浏览器命令 | **阿构/阿验修复中（决策 D15）** | `e2e_v130.py ops` 落地并 headless 跑通；见 §7.1 |
| D08 | P1 | 06 | 断言 `bot_name=值班小舟` 未固定 | 已闭环（判据改读 fixture） | 执行卡读 `$fx.bot_a.name` |
| D09 | P1 | 06 | 直接 SQL 唯一约束、`confirm_unbound` 正路径无命令 | 未闭环 | `binding` 输出 `sql_unique_error`；补正路径 |
| D10 | P1 | 10 | 缺 v1.2.2 起服/版本/bot 数验证 | 未闭环 | 补起服步骤（W2-05）；AC-10 转全 PASS |
| D11 | 已闭环 | 01 | `changed` 语义已冻结 | 已闭环 | — |
| D12 | P1 | 02 | staging 库不是生产基线 | **由决策 D12/D13 关闭** | 固定 `$Lab` 生产只读副本；staging 库不作基线 |
| D13 | P2 | 05 | 异常置顶无 tie-break | 未闭环 | 冻结排序键（anomaly desc, gateway_ready asc, name asc） |
| D14 | P1 | 统一前置 | seed 写死 8788；fixture 跨库复用 | **由决策 D13 关闭（PRD 待同步）** | 测试计划已改 8791 + 每环境重生成；PRD §8 仍写 8788，待阿策改 |
| D15 | P2 | 03~07 | 子命令参数/JSON 字段未定义 | 未闭环 | 7 子命令已提交，但 `verify-v130-contract.md` 尚未落盘 |
| D16 | P1 | 01/02 | PRD 说 `interaction_summaries=0`，实际 15 | **由决策 D12 关闭** | baseline 已记 15 + corrections；按 15 判 |
| D17 | P1 | 02/10 | `drift` 非空仍 `ok=true` | **未闭环（阿拓）** | 脚本把未豁免 drift 计入 failures，或输出 `ok_with_drift`；当前由执行卡显式断言兜底 |
| D18 | P2 | 02/10 | baseline `events=427` 过期 | **由决策 D12 关闭** | 追加表迁移开始前采样；只判不丢行 |

### 7.1 缺陷归属、关闭条件与新命令

| 缺陷 | Owner | 关闭条件（全部满足才算关） | 新命令（关闭验证） |
|---|---|---|---|
| D01 | 阿拓 | **已满足**：`bb269ba` 提交 7 子命令；`--help` 可见；脚本 SHA256 记录 | `& $Py scripts\verify_v130.py --help`；`AC-01\rc-bb269ba\script-sha256.txt` |
| D02 | 阿策（文档）/阿验（执行） | ① test-plan 双库章节 + PRD §8 统一前置改成「先选环境」；② 迁移库 `bots==1`；③ 隔离库 `bots==2` 且 A/B=20001/20002；④ 任一 AC 不再同时引用两库 | `SELECT COUNT(*) FROM bots`（迁移库=1）；`seed_two_bots.py --a-self-id 20001 --b-self-id 20002`（fleet=2） |
| D03 | 阿验 | ① smoke 起服后 seed A/B；② S10 输出 `bots>=2 duty>=1 dup_account=0`；③ 14/14；④ 真实群 delta=0 | `& $Py scripts\smoke_isolated.py --port 8793 --onebot-port 13007`（已通过，04:58；8791 被阿拓占用） |
| D05 | 阿拓（实现）/阿策（契约） | ① overview 每行有 `anomaly:bool` + `stale`/`status_unknown`/`work_state`；② 顶层 `anomaly_bots:int`；③ 响应无 `anomaly_count`；④ AC-05 逐行复算相等 | `curl.exe -s $Base/api/fleet/overview`；`verify_v130.py fleet --base-url $Base --db $Iso\ccp.db --json ...` |
| D06 | 阿拓（实现）/阿策（契约） | ① preview 返回 `requires_confirm:bool` + `confirm_word:str` + `preview_token:str`；② token 绑定 `bot_ids+action`、一次性、300s；③ 301s 后 execute=400 `token_invalid`；④ 缺/错 confirm=400 | `verify_v130.py bulk --base-url $Base --bot-a $A --bot-b $B --json ...`；301s TTL 命令见 §0.1/AC-07 |
| D07 | 阿构（页面）/阿验（脚本） | ① `scripts\e2e_v130.py` 提交；② headless 跑 `/ops` 1280×720；③ `instance_scope=1`、`bot_scope=2`、`shot_id` 与 `[data-shot-id]` 一致；④ 截图存在且 `overlaps==[]` | `& $Py scripts\e2e_v130.py ops --base $Base --viewport 1280x720 --json ... --screenshot ...` |

## 8. 发版闸门与未验证项

**四项闸门（缺一不发）**
1. pytest：`0 failed`；v1.3.0 RC `passed >= 252`；日志 `docs\evidence\v1.3.0\AC-09\rc-bb269ba\pytest.txt`。
2. 隔离 smoke 14/14（2 bot，S10 `bots=2 duty>=1 dup_account=0`）+ 生产 smoke 14/14。
3. 10 条 AC 全 PASS，每条有命令输出与绝对路径；无 UNVERIFIED；AC-08 必须 headless 脚本证据（决策 D15）。
4. 小梦终验签字。

**当前未验证（不得写成 PASS）**
- AC-01/02：已在 `bb269ba` 冻结字节 + 生产副本上 PASS；发版前必须用 RC tag 的字节复跑；缺陷 D17 未修前，AC-02 的 drift 豁免靠执行卡显式断言。
- AC-10：DB 回滚/再迁移 PASS；**缺 v1.2.2 起服、`version=1.2.2`、bot 数=1、班次一致**，所以只是 PARTIAL（D10，留 W2-05）。
- AC-03/04/05/06/07：7 个 verify 子命令已提交，但 `chat_settings.bot_id`、3 表 `bot_id`、`/api/bots/{id}/gateway`、overview 的 `anomaly_bots` 都未完成；AC-07 的 bulk API 已实现但未在 v1.3.0 库上验。均未执行。
- AC-08：`e2e_v130.py` 不存在，headless DOM/截图未执行；按 D15 记 FAIL，不是 PARTIAL。
- AC-09：2-bot smoke 已 14/14；pytest 在 bb269ba 上 238 passed，仍未达 RC 252（D04）。
- `2472674814` 的 `qq_logged_in_unbound` 正/负路径未执行。
- 批量 token 300 秒过期未执行（bulk API 已实现，命令已写）。
- D17/W2-08 网关接管演练：阿拓已有初步证据（8788+13006，`adopted=true`、`pid=null`、无新增 node），阿验未复核；`plan-4w.md` 尚无 W2-08 条目，待阿策补位。
- 环境异常：8787 在 04:16:42 发生一次外部重启（started_at 04:16:44），版本/HEAD/DB 计数未变；不是本会话执行的 stop/start。

**下一步（按依赖顺序）**
1. 阿拓 W2-01/02/03：迁移 9 表 `bot_id`、补 `chat_settings` 复合键、`/api/bots/{id}/gateway`、overview 的 `anomaly_bots`；阿验在隔离库重跑 `seed_two_bots.py --require-v130 --a-self-id 20001 --b-self-id 20002`，清空 `pending_v130`，再跑 AC-03~07。
2. 阿策把双库前置写进 PRD §8（D02/D14），补 W2-08 到 `plan-4w.md`（D17 决策）。
3. 阿构/阿验补 `e2e_v130.py ops`（D07/D15），AC-08 转 PASS。
4. 阿验补 AC-10 的 v1.2.2 起服（D10/W2-05），并把 pytest 推到 `passed>=252`（D04）。
5. W4 按本计划逐条执行，证据落 `docs\evidence\v1.3.0\<AC>\`。
