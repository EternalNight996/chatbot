# `bb269ba` 验收证据汇总（AC-01/02/10 + pytest）

| 项 | 值 |
|---|---|
| 提交 | `bb269baef390a04bb6d364490dbc7c497e940bef`（staging 1.2.3） |
| verify 子命令 | `{schema,backfill,rollback,isolation,fleet,binding,bulk}` 7 个，`verify-help.txt` |
| 脚本 SHA256 | migrate `455908952B41…`、rollback `17706E2D0076…`、verify `8CEE0782FA50…`、lib `D8C0352A8FF6…`（`AC-01\rc-bb269ba\script-sha256.txt`） |
| 迁移库 | `D:\Chatbot\staging\data\migration-lab-qa2\ccp.db`（生产库只读副本，1 bot） |
| 生产 | 8787 `1.2.2` / `7880700`，`git status` 空，库计数未变 |

## 结论

| AC | 结论 | 关键数字 | 证据 |
|---|---|---|---|
| AC-01 迁移幂等/结构 | **PASS** | dry-run `changed=0`；apply1 `changed=9`+`backup_integrity=ok`；apply2 `changed=0 already_migrated`；schema 37 checks 全 ok、orphans=0 | `AC-01\rc-bb269ba\` |
| AC-02 主 bot 数据 | **PASS（7 张不可变表）** | 7 表 count/hash 全等；`interaction_summaries=15`；drift 仅 `events 434 vs 427`，迁移开始采样=434，不丢行 | `AC-02\rc-bb269ba\` |
| AC-10 迁移→回滚→再迁移 | **PARTIAL** | DB 级 PASS：`restored`、9 表 bot_id 全 false、remigrate `changed=9`、计数保持；**服务级 v1.2.2 起服未验** | `AC-10\rc-bb269ba\` |
| AC-09 pytest | **238 / 238 passed** | 0 failed / 0 error / 0 skipped；53.69s；`ccp.__file__` 在归档内 | `AC-09\rc-bb269ba\` |

- 驱动：`scripts\qa_rerun_ac010.py run --commit bb269ba --label bb269ba`；36 checks / 0 failed。
- pytest：`git archive bb269ba` → `.pytest_tmp\rc-bb269ba-src`，`PYTHONPATH=<archive>\src`，`python -m pytest -q`；归档 SHA256 `762fddc3…b575906a`。

## 仍 PARTIAL / 未验证

- **AC-10**：缺 v1.2.2 对该回滚库起服、`version=1.2.2`、bot 数=1、班次一致（D10，留 W2-05）。其余 9 条 AC 未执行：7 子命令齐了，但 `chat_settings.bot_id`、3 表 `bot_id`、`/api/bots/{id}/gateway`、overview `anomaly_bots` 尚未完成，等 W2 schema/API。
- pytest 238 < RC 目标 252（D04）。
- 生产只读，未重启、未写库、未发群。
