# v1.6.0 A-01/02/03 UI 最终验收（真实 API）

**结论：U-01–U-08 8/8 PASS。** 全部在 8796 + 临时库（2 bots / 3 groups）对真实后端跑通，截图 1280×720，无“演示数据/?demo=1”徽标。

- HEAD：`3c23c25`（含后端 `53d7b51 fix(v160): align persona disclosure and config contract`）
- 页面壳：`src/ccp/web/v160-admin.html`，16,592 B，SHA256 `66CDF9165A4BF7FE121F6F87A37D115605D6914434837E748964823BD3A88249`
- 页面脚本：`src/ccp/web/v160-admin.js`（本提交后的 SHA256 见 `verify.txt`）
- 路由：`GET /v160-admin` → `v160-admin.html`；`/static/v160-admin.html` 保留
- 入口：`index.html` 底部“v1.6.0 管理台” → `/v160-admin`
- 默认走真实 API；只有 `?demo=1` 才加载演示数据并显示“演示数据”。

## U-01–U-08

| # | 结果 | 截图 | 关键断言 |
|---|---|---|---|
| U-01 | PASS | `U-01-groups-list.png`（64,610 B） | 3 行；群/机器人/群主/状态/能力/限额/到期/审批人 8 列；限额 5/30 |
| U-02 | PASS | `U-02-duplicate-409.png`（69,649 B） | 重复 `(984074316, bot_5cad…)` POST 409 `group_bot_exists`；行数 3→3，已高亮已有行 |
| U-03 | PASS | `U-03-edit-locked.png`（80,529 B）、`U-03b-rebind-confirm.png`（70,601 B） | 群号/机器人 disabled；rebind 二次确认；真实 `{new_bot_id, reason}` 200 |
| U-04 | PASS | `U-04-approval-events.png`（77,344 B） | create→approve→revoke 事件，actor/时间/理由/前后状态；detail 为空时按 action 推导 |
| U-05 | PASS | `U-05-config-effective-layers.png`（74,306 B） | revision 2；effective 含五键；四层 default/global/bot/group |
| U-06 | PASS | `U-06a-config-409.png`（75,370 B）、`U-06b-config-diff.png`（60,455 B）、`U-06c-rollback-confirm.png`（81,538 B） | 五键 PUT 200 revision+1；旧 base 409 + diff；回滚 200，重新 GET revision 5、max_chars 50 |
| U-07 | PASS | `U-07-persona-raw-readonly.png`（96,891 B） | 来源“机器人自定义”；关闭拟人后字段只读，标“原始策略（拟人关闭）” |
| U-08 | PASS | `U-08-persona-preview.png`（92,896 B）、`U-08b-persona-history.png`（60,458 B） | 三档矩阵均承认 AI；发布 2→3；always→proactive、off→minimal 别名；history 独立端点 5 条 |

## 真实 API 结果摘要

- `GET /api/fleet/bots` 200（2）；`GET /api/groups` 200（3，含 hourly_cap/daily_cap）。
- duplicate `POST /api/groups` 409；`POST rebind` 200；`POST approve/revoke` 200；`GET events` 200。
- config：`PUT` 五键 base 2 → 200 revision 3；旧 base 2 → 409 current_revision 3 + diff；rollback `{revision:2,base_revision:3}` → 200 revision 4；UI rollback `{revision:3,base_revision:4}` → 200 revision 5；最终 GET revision 5，`max_chars=50`，五键齐全。
- persona：GET 200 revision 2；PUT base 2 → 200 revision 3；history 200 3；preview 200；alias always → 200 revision 4/canonical proactive；alias off → 200 revision 5/canonical minimal；history 200 5。

## 后端契约仍不符的点（未改后端）

- **rebind 行数不是中性**：真实 `POST /api/groups/725839104/{old_bot}/rebind` 200，但把旧行置 revoked 后**新增**一行（3→4）。为保持 3 组基线，测试库随后删除了旧行回到 3。PRD/旧验收要求“换绑不新增行”，需后端修；页面只按 `{new_bot_id, reason}` 调用。
- **群行限额与提交值不完全一致**：创建时提交 g3 `hourly_cap=2/daily_cap=10`，GET 返回 5/30（当前 group_channels 默认）；页面正常显示后端值，不伪造。若要求按群保存自定义限额，需后端确认。

## 证据与边界

- 目录：`D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\`
- `verify.txt`：逐项请求/响应码与断言；`REAL-U05-config.json`、`REAL-U06.json`、`REAL-U08.json`、`REAL-A01-ops.json` 为接口原始结果。
- 未改 `D:\Chatbot\app` / 8787 / staging；未改后端 `routes.py`/`v160.py`；8796 验收结束后停止。
