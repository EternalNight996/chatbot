# v1.4.0 两班倒测试修复报告

**结论：21/21 条四班旧断言已改为两班并通过。app `226 passed + 1 xfailed`、staging `247 passed + 1 xfailed`，0 failed，退出码 0。测试改造可交付。**

另有 1 项 **P2 数据层遗留**：`personas` 表的 `shift_*` 列仍是 v1.1.2 四班值（小梦 18:00/晚班、小粉 00:00–06:00），与调度表 `SHIFT_ROLES` 的两班值不一致；它会让 `GET /api/personas`（人设页）与 `GET /api/roles/state`（值班页）显示不同班次。已用 strict xfail 把该断言钉在测试里，**未改 src，也不会被本轮改绿掩盖**。需阿拓迁移 `schema/roles_v112.sql` 后删除 xfail 标记。

- 报告时间：2026-11-23 15:05（Asia/Shanghai）
- 范围：只改 `tests/` 与测试辅助脚本；未改 `src/`、`data/`、`ccp.env`；未提交 commit；未重启任何服务。

## 1. 环境与快照

| 项 | app | staging |
|---|---|---|
| 根目录 | `D:\Chatbot\app` | `D:\Chatbot\staging` |
| HEAD | `ca01d3f9bcb5b8f115976696b87f56d4cdf3b488` | `bb269baef390a04bb6d364490dbc7c497e940bef` |
| Python | 3.13.14 | 3.13.14 |
| pytest | 9.2.0 | 9.2.0 |
| 结果 | 226 passed, 1 xfailed, 40.30s | 247 passed, 1 xfailed, 56.29s |
| 退出码 | 0 | 0 |

- 两棵树均无新 commit；staging 的 `src/` 有阿拓同期未提交改动（不是本轮 QA 所改），运行时快照以 15:02:58 为最后修改时间，最终两轮全量运行期间无源文件变化（运行前后 mtime 一致）。app 本轮无 `src/` 改动。
- 测试临时目录：`D:\Chatbot\app\.qa-tmp` / `D:\Chatbot\staging\.qa-tmp`。本机 `pytest-of-Administrator` 被低完整性标签锁住，pytest 以 `mode=0o700` 建目录后当前进程无法再写入；用测试专用插件 `scripts/qa_pytest_wintmp.py` 把临时目录权限位放宽到 `0o777`（仅 pytest 进程内生效），未改 ACL、未改业务代码。staging 另有一份阿拓新增的 `tests/conftest.py` 做同样处理，两者并存无冲突。
- 未向真实群 `984074316` 发任何消息；所有换班用 FakeAdapter，只记录调用。

## 2. 改动文件

| 文件 | SHA256 前 16 位 | 说明 |
|---|---|---|
| `app/tests/test_shift_roles.py` | `88E33C085FE322D7` | 19 条四班断言改两班；新增 1 条 strict xfail 守卫 |
| `staging/tests/test_shift_roles.py` | `88E33C085FE322D7` | 同上，与 app 逐字一致 |
| `app/tests/test_persona_seed.py` | `514DF5C970A945C4` | 四班人设种子改两班 |
| `staging/tests/test_persona_seed.py` | `514DF5C970A945C4` | 同上 |
| `app/tests/test_console_api.py` | `5F77E3B2CBC11C1E` | 角色接口 4→2、人设接口 4→2 |
| `staging/tests/test_console_api.py` | `5F77E3B2CBC11C1E` | 同上 |
| `app/scripts/qa_pytest_wintmp.py` | `292E3AB21A16A308` | 测试专用临时目录插件（新增） |
| `staging/scripts/qa_pytest_wintmp.py` | `292E3AB21A16A308` | 同上 |

未改 `staging/tests/test_multibot.py`（阿拓同期新增，运行时 15:00:05 版本）。

## 3. 21 条旧失败 → 两班对应用例

基线（`baseline-app-pytest.txt` / `baseline-staging-pytest.txt`）：两树均 `21 failed`。

| # | 旧用例（四班） | 两班对应用例 | 现结果 |
|---|---|---|---|
| 1–4 | `test_four_boundaries_before_and_at[when1..4-xiaozao/xiaolv]` | `test_two_shift_boundaries_before_and_at`（7 组：00:00/05:59/11:59 → xiaofen；12:00/17:59/23:59 → xiaomeng；次日 00:00 → xiaofen） | PASS |
| 5 | `test_next_boundary_strictly_after_now` | 同名，只保留 00:00/12:00 边界 | PASS |
| 6 | `test_notice_content_of_parses_napcat_shapes` | 同名，改用 `NOTICE_TEXTS["xiaomeng"]` | PASS |
| 7 | `test_switch_and_notice_texts_exact` | 同名，两条招呼与两条值班文案逐字断言 | PASS |
| 8 | `test_notice_texts_match_spec_lines` | 同名，`【值班】…日班/夜班` 两段逐字断言 | PASS |
| 9 | `test_four_boundaries_each_once_in_order` | `test_two_boundaries_each_once_in_order`：12:00 小梦 → 次日 00:00 小粉 → 次日 12:00 小梦，顺序/调用参数/状态全查 | PASS |
| 10 | `test_restart_same_role_no_repeat` | 同名，seed `xiaomeng` + 13:05 重启静默 | PASS |
| 11 | `test_startup_different_role_notifies_and_posts_notice` | `test_startup_different_role_notifies_without_notice`：停机跨 12:00，启动只补昵称/名片/招呼 | PASS |
| 12 | `test_profile_noop_readback_warns_without_blocking` | 同名，目标改小粉，仍断言 `profile_readback:小梦!=小粉` 只 warning 不阻断 | PASS |
| 13 | `test_profile_failure_still_notifies_and_posts_notice` | `test_profile_failure_still_notifies`：改名失败仍发招呼、不写公告 | PASS |
| 14 | `test_notice_failure_sets_false_but_still_sends_message` | `test_switch_writes_no_group_notice`：公告接口即使会失败也**不得被调用**，招呼照发 | PASS |
| 15 | `test_notice_readback_mismatch_sets_false` | `test_switch_notice_readback_is_empty`：`notices_sent=0`、`notice_readback=[]`、`notice_ok=None` | PASS |
| 16 | `test_only_whitelist_groups_are_touched` | 同名，白名单组改测试号 `111/222`，断言不碰 `333` | PASS |
| 17 | `test_role_table_notify_false_sends_nothing` | 同名，小粉 `notify=0` 时只改昵称/名片 | PASS |
| 18 | `test_manual_switch_notify_false_and_idempotent` | 同名，手动切小粉 + 重复切静默 + `xiaozao/alan` 均抛 `KeyError`（API 映射 404） | PASS |
| 19 | `test_roles_are_seeded_with_four_final_personas` | `test_roles_are_seeded_with_two_final_personas`：两条 active 行 + 两班表逐字段 + 人设原文 | PASS |
| 20 | `test_console_api.py::test_console_contracts_and_persona_verbatim` | 同名，`roles` 长度 2、班次 12:00–24:00/00:00–12:00、`/api/personas` 长度 2 | PASS |
| 21 | `test_persona_seed.py::test_seed_is_noop_and_four_personas_stay_exact` | `test_seed_is_noop_and_two_personas_stay_exact`：`roles={xiaomeng,xiaofen}`，两行人设逐字 | PASS |

新增守卫（不计入 21 条）：
`test_personas_table_shift_columns_match_two_shift_table` → **XFAIL(strict)**，见第 6 节。

## 4. 两班口径覆盖

- 边界：00:00/12:00 及前后一分钟；`next_boundary` 严格晚于 now。
- 换班动作：`set_qq_profile → get_login_info → set_group_card → message.send`；白名单每群各一次名片 + 一次招呼。
- 群公告：`notices_sent=0`、`notice_readback=[]`、`notice_ok=None`，且 `_send_group_notice` / `_get_group_notice` **零调用**；公告解析函数保留单测（NapCat 结构、SnowLuma 十六进制 ID + HTML 实体、混合 ID）。
- 幂等：同角色重启静默；手动重复切静默；`switch_to("xiaozao")`/`"alan"` 抛 `KeyError`。
- `notify=false`：只改昵称/名片，招呼与公告都不发。
- 文案：招呼 `小梦上线，有事直接说。`（11 字）、`小粉在，白天我守着。`（10 字）；值班文案 `【值班】小梦 · 日班 12:00–24:00…`、`【值班】小粉 · 夜班 00:00–12:00…` 逐字。
- 人设：`xiaomeng`/`xiaofen` 仍为赛博女友原文 736 字符、sha256 前 16 位 `e22fbfc3f63653cd`；`list_personas()` 只返回两条。

## 5. 全量回归与证据

命令（app）：

```powershell
cd D:\Chatbot\app
$env:TMP='D:\Chatbot\app\.qa-tmp'; $env:TEMP='D:\Chatbot\app\.qa-tmp'
$env:PYTHONPATH='D:\Chatbot\app\scripts'; $env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -p qa_pytest_wintmp -q --tb=short
# 226 passed, 1 xfailed in 40.30s；EXIT=0
```

命令（staging）：

```powershell
cd D:\Chatbot\staging
$env:TMP='D:\Chatbot\staging\.qa-tmp'; $env:TEMP='D:\Chatbot\staging\.qa-tmp'
$env:PYTHONPATH='D:\Chatbot\staging\scripts'; $env:PYTHONIOENCODING='utf-8'
.\venv\Scripts\python.exe -m pytest -p no:cacheprovider -p qa_pytest_wintmp -q --tb=short
# 247 passed, 1 xfailed in 56.29s；EXIT=0
```

证据（绝对路径）：

- `D:\Chatbot\staging\docs\evidence\v1.4.0\qa-app-pytest.txt`
- `D:\Chatbot\staging\docs\evidence\v1.4.0\qa-staging-pytest.txt`
- `D:\Chatbot\staging\docs\evidence\v1.4.0\qa-targeted-three-files.txt`（三文件逐条 PASS/XFAIL，app + staging）
- `D:\Chatbot\staging\docs\evidence\v1.4.0\qa-v140-residual-schema-defect.txt`（P2 复现输出）
- 基线：`baseline-app-pytest.txt`、`baseline-staging-pytest.txt`

失败明细：**无**（0 failed）。`test_multibot` 在最终全量中 **PASS**，未按“同期新增”排除。

首轮并发说明：14:57 首轮全量曾出现 3 条失败（`test_multibot` 2 条 + `test_onebot` 1 条）。阿拓 15:00:05 更新 `test_multibot.py` 后连续两轮全量全绿；`test_onebot` 单跑 8 passed、与 `test_multibot` 组合 15 passed，未再复现。判为同期并发改动期间的瞬时状态，保留观察；最终证据以 15:04/15:05 两轮为准。

## 6. 缺陷单（P2）

**标题**：`personas` 表班次列仍旧四班值，人设页与值班页班次显示不一致

- **版本 + SHA**：v1.4.0 工作树 / staging `bb269ba`（未提交）
- **复现步骤**：
  1. 用全新库执行 `Database.migrate()`（会执行 `schema/roles_v112.sql`）。
  2. `SELECT role_id,shift_start,shift_end,shift_label FROM personas WHERE role_id IN ('xiaomeng','xiaofen')`。
  3. `GET /api/personas` 与 `GET /api/roles/state` 对比。
- **期望**：两处均为 `xiaomeng 12:00–24:00 日班`、`xiaofen 00:00–12:00 夜班`。
- **实际**：`personas` 表 / `/api/personas` 返回 `xiaomeng 18:00–24:00 晚班`、`xiaofen 00:00–06:00 夜班`；`/api/roles/state` 返回两班新值。
- **日志/证据**：`D:\Chatbot\staging\docs\evidence\v1.4.0\qa-v140-residual-schema-defect.txt`
- **影响面**：人设页班次文案错误；值班页与调度本身正确。不影响换班执行，但会误导交接与验收。
- **根因**：`schema/roles_v112.sql` 仍按 v1.1.2 四班写入 `shift_start/shift_end/shift_label`；本轮只改了 `src/ccp/services/shift_roles.py` 与 `persona_memory.py`，schema 未同步。
- **建议**：阿拓把 `roles_v112.sql` 的两条 active 行改为两班值（并决定 `xiaozao/xiaolv` 行归档或删除）；修好后 strict xfail 会 XPASS 并提醒删除标记。
- **严重级**：P2（显示不一致，非生产不可用/数据丢失/越权/群发错误）。

## 7. 未验证 / 边界

- 未做 staging 8788 或生产只读环境验收；本轮只跑单元/接口测试。
- 未重启 staging/生产服务，未触发真实 OneBot 调用。
- 未提交 commit；证据对应上述工作树快照。
- UI 原型与 `docs/design/v1.4.0-ui/SHIFT-FIX-2026-11-23.md` 仍是 6 小时四班口径；若 v1.4.0 按两班发版，UI/文案需阿绘另行同步，本轮未做 UI 验收。
