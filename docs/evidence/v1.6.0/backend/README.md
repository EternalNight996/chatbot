# v1.6.0 后端验收证据（A-01/02/03 + A-08 基础）

- 日期：2026-11-26（UTC+8）
- 分支 / worktree：`feat/r1-on-v151` / `D:\Chatbot\worktrees\r1-on-v151`
- 代码 commit：`eea6d38 feat(v160): implement A-01/02/03 and A-08 backend` + `02a9605 fix(v160): honor persona humanize switch in reply path` + `2972c33 fix(v160): allow loopback admin on non-approval writes` + `f69ff4f feat(v160): expire group auth in background` + `53d7b51 fix(v160): align persona disclosure and config contract` + `50ca5ed fix(v160): persist group caps and event transitions` + `fc8aa85 fix(v160): enforce group caps in reply policy`
- 文档 commit：`ff73d20 docs(v160): fix 0.55.5 db name and host_id definition`、`7ed675c docs(v160): clarify host-id is per deployment`
- 未 push、未合并 staging；未改生产 `D:\Chatbot\app` / `D:\Chatbot\data\ccp.db` / 8787

## 结论

A-01/02/03 + A-08 基础已按 PRD 5.1–5.4 落后端；33 条验收用例全绿，
全量 `pytest -q` 为 **476 passed / 25 skipped / 0 failed**。

## 实现

| AC | 内容 | 文件 |
|---|---|---|
| A-01 | `group_auth` / `group_auth_events`；create/list/update/submit/approve/reject/suspend/resume/revoke/renew/rebind/events；同班/重叠不在此处判（由班次层负责） | `schema/v160.sql`、`services/v160.py::GroupAuthService`、`api/routes.py` |
| A-01 运行态 | group_auth 为第一准入源，无记录回落 group_channels；`active` + `reply` 才回；撤销/过期立即/读时失效 | `services/autoreply.py` |
| A-02 | `bot_config_versions`；revision、base_revision 409、diff、rollback、四层 layers；`model→llm_model`、`rate_limits→caps`、`reply_policy.max_chars` 实际生效 | `schema/v160.sql`、`services/v160.py::BotConfigService`、`config_layers.py`、`autoreply.py` |
| A-03 | `bots.persona` / `persona_profile` / `persona_revision`；不写 personas 模板；预览/历史/禁语/humanize 开关；canonical `proactive/on_ask/minimal`，`always/off` 写入归一化 | `schema/v160.sql`、`db.py`、`services/v160.py::PersonaProfileService`、`autoreply.py` |
| A-08 | `group_rules`、`complaints`、`official_entry`；未登记群规不能 active；无入群私聊；2/小时限流；撤销/投诉审计 | `schema/v160.sql`、`services/v160.py::ComplianceService`、`api/routes.py` |

## 33 条验收

```powershell
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q `
  tests/test_v160_group_auth.py `
  tests/test_v160_bot_config.py `
  tests/test_v160_persona.py `
  tests/test_v160_compliance.py
```

```text
............................. [100%]
33 passed in 17.79s
```

- A-01：13 条（未授权静默、feature gate、过期静默、重复 409、bot_id 不可变、撤销停答、审批人取会话、字段读回、列表限额/owner 过滤、create 限额落库、update 限额/运行参数保留、事件 from→to/rebind、回复链路限额）
- A-02：8 条（按 bot 隔离、revision 1→2、旧 base 409、rollback 字节一致、四层来源/未知键、model 生效、rate_limits 生效、reply_policy 截断）
- A-03：7 条（写 bots.persona 不写模板、关闭拟人回原策略、三档不否认 AI、20 样本去重、预览规则命中、历史 revision、旧别名归一化）
- A-08：5 条（群规前置、无自动私聊、2/小时限流、撤销+投诉审计、官方入口回读/审计）

## 全量

```text
476 passed, 25 skipped in 109.56s (0:01:49)
```

25 个 skip 是既有依赖外部分支/环境用例，未伪造通过。

## 运行时探针

`probe.txt` 是对隔离 app 发出的真实 HTTP 请求（不是只跑断言）：

```json
{
  "persona_proactive_status": 200,
  "persona_proactive_read": "proactive",
  "persona_always_write": 200,
  "persona_always_read": "proactive",
  "persona_off_read": "minimal",
  "groups_total": 3,
  "groups_owner1": 1,
  "runtime_model": "probe-model",
  "runtime_reply_chars": 12
}
```

同时验证 `GET /api/groups` 每行有 `hourly_cap=5,daily_cap=30`；配置
`rate_limits` 后 `effective.hourly_cap=2,daily_cap=9`。`recommend_enabled`
未接入 A-07，仅存不生效。

### A-01 限额与事件探针

`probe-caps.txt`：

```json
{
  "create_caps": [2, 10],
  "update_caps": [7, 40],
  "event_details": {
    "submit": {"from": "pending", "to": "pending"},
    "approve": {"from": "pending", "to": "active"},
    "revoke": {"from": "active", "to": "revoked"},
    "rebind": {"from": "revoked", "to": "revoked", "from_bot": "bot_old", "to_bot": "bot_new"}
  },
  "rebind_rows": 2
}
```

创建 2/10 后 GET 读回 2/10；PUT 7/40 后读回 7/40；rebind 旧行 revoked + 新行 pending，
总行数 2。

### A-01 回复链路限额探针

`probe-policy.txt`：

```json
{
  "post_row_caps": [2, 10],
  "policy": {"hourly_cap": 2, "daily_cap": 10},
  "quota_allow_after_2": false,
  "fallback_policy": {"hourly_cap": 5, "daily_cap": 30},
  "put_row_caps": [7, 40]
}
```

`GroupAuthService.policy()` 已按 `list()` 同口径合并 `group_channels`；写满 2 条
`group_send_log(kind=proactive)` 后 `quota_allow()` 为 False。`POST/PUT` 返回行
也带 `hourly_cap/daily_cap`。

## 生产 / staging

见 `production-check.txt`：

- 8787 PID `22776`，`D:\Chatbot\app` 最后写入 `2026-11-24T16:33:37`
- `D:\Chatbot\data\ccp.db` 最后写入 `2026-11-25T18:51:27`，大小 1,294,336
- `D:\Chatbot\staging` 跟踪文件改动 `0`（未合并 staging）

## 文档订正

`docs/design/v1.6.0/MEMORY-055-DIFF.md`：

- 0.55.5 库名统一为 `memory_eternal_0555.db`，端口 8540 不变；
- `host_id` 改为部署实例 ID：首次生成 `data/host-id`、`CCP_HOST_ID` 可覆盖、同机 8787/8788 不同、重启不变、`bot_id=bots.id`；
- 增加同机两部署 host_id 不相等/重启不变的执行验收。

## 未验证 / 风险

- memory-eternal 0.55.5 实际部署、A-05 迁移、A-06 SSO、A-07 推荐仍属 v1.7.0，本次未做。
- 真实 QQ/官方 WS 未在本次运行；A-01 运行态用隔离 app/SQLite 验证。
- A-08 只做基础；自动入群私聊在代码层无实现，人工审查项未代替签字。
- `recommend_enabled` 在 v1.7.0 A-07 前只存不生效，已在 API 契约文档标注。
- `GET /api/groups` 保留旧 group_channels 默认列表；同时合并 auth-only 行，避免破坏 R1 旧页面。
