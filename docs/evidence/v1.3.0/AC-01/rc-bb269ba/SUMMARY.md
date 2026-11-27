# AC-01/02/10 冻结字节复跑（bb269baef390）

- 生成时间：2026-11-23T04:59:15+08:00
- staging HEAD：`bb269baef390a04bb6d364490dbc7c497e940bef`
- 冻结提交：`bb269baef390a04bb6d364490dbc7c497e940bef`
- 迁移库：`D:\Chatbot\staging\data\migration-lab-qa2\ccp.db`（生产只读副本）
- 脚本 SHA256：见 `script-sha256.txt`

| 检查 | 结果 | 明细 |
|---|---|---|
| AC01.dryrun.exit | PASS | exit=0 |
| AC01.dryrun.ok | PASS | ok=True |
| AC01.dryrun.changed | PASS | changed=0 |
| AC01.apply1.exit | PASS | exit=0 |
| AC01.apply1.changed9 | PASS | changed=9 |
| AC01.apply1.backup_integrity | PASS | backup_integrity=ok |
| AC01.apply2.exit | PASS | exit=0 |
| AC01.apply2.idempotent | PASS | changed=0 message=already_migrated |
| AC01.schema.exit | PASS | exit=0 |
| AC01.schema.ok | PASS | schema_ok=True |
| AC01.schema.orphans | PASS | orphans=0 |
| AC01.schema.checks | PASS | failed=[] |
| AC01.schema.integrity | PASS | integrity=ok fk=[] dup=[] |
| AC02.backfill.exit | PASS | exit=0 |
| AC02.backfill.ok | PASS | ok=True failures=[] |
| AC02.table.personas | PASS | count=4 expected=4 count_ok=True hash_ok=True |
| AC02.table.person_facts | PASS | count=4 expected=4 count_ok=True hash_ok=True |
| AC02.table.person_profiles | PASS | count=3 expected=3 count_ok=True hash_ok=True |
| AC02.table.group_facts | PASS | count=1 expected=1 count_ok=True hash_ok=True |
| AC02.table.role_switch_state | PASS | count=1 expected=1 count_ok=True hash_ok=True |
| AC02.table.chat_settings | PASS | count=1 expected=1 count_ok=True hash_ok=True |
| AC02.table.memory_extract_runs | PASS | count=15 expected=15 count_ok=True hash_ok=True |
| AC02.interaction_summaries | PASS | after=15 start=15 |
| AC02.drift.only_append_no_loss | PASS | drift=[{'table': 'events', 'count': 434, 'baseline': 427}] |
| AC02.foreign_bot_rows | PASS | rows={} |
| AC10.pre_backup | PASS | backups=['D:\\Chatbot\\staging\\data\\migration-lab-qa2\\backup\\pre-v130-20261123-045914\\ccp.db'] |
| AC10.rollback.exit | PASS | exit=0 |
| AC10.rollback.message | PASS | message=restored |
| AC10.columns_removed | PASS | columns={'personas': False, 'person_facts': False, 'person_profiles': False, 'group_facts': False, 'role_switch_state': False, 'chat_settings': False, 'memory_extract_runs': False, 'deleted_facts': False, 'interaction_summaries': False} |
| AC10.verify_rollback.exit | PASS | exit=0 |
| AC10.verify_rollback.ok | PASS | ok=True failures=[] drift=[{'table': 'events', 'count': 434, 'baseline': 427}] |
| AC10.integrity | PASS | integrity=ok fk=None |
| AC10.remigrate.exit | PASS | exit=0 |
| AC10.remigrate.changed9 | PASS | changed=9 ok=True |
| AC10.counts_preserved | PASS | {'personas': {'start': 4, 'after_remigrate': 4}, 'person_facts': {'start': 4, 'after_remigrate': 4}, 'person_profiles': {'start': 3, 'after_remigrate': 3}, 'group_facts': {'start': 1, 'after_remigrate': 1}, 'role_switch_state': {'start': 1, 'after_remigrate': 1}, 'chat_settings': {'start': 1, 'after_remigrate': 1}, 'memory_extract_runs': {'start': 15, 'after_remigrate': 15}, 'interaction_summaries': {'start': 15, 'after_remigrate': 15}} |
| PROD.counts_unchanged | PASS | prod={'personas': 4, 'person_facts': 4, 'person_profiles': 3, 'group_facts': 1, 'role_switch_state': 1, 'chat_settings': 1, 'memory_extract_runs': 15, 'interaction_summaries': 15, 'bots': 1} start={'personas': 4, 'person_facts': 4, 'person_profiles': 3, 'group_facts': 1, 'role_switch_state': 1, 'chat_settings': 1, 'memory_extract_runs': 15, 'events': 434, 'messages': 173, 'interaction_summaries': 15, 'deleted_facts': 0, 'announce_fires': 0} |

## 结论
- AC-01：**PASS**（迁移幂等 + 结构完整）
- AC-02：**PASS**（7 张不可变表；interaction_summaries=15；追加表只判不丢行）
- AC-10：**PARTIAL**（DB 级 PASS；服务级回滚 UNVERIFIED，缺陷 D10）
- 生产库计数未变：True
