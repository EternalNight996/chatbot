# v1.6.0 后端 API 契约（阿构对接版）

- 日期：2026-11-26
- 范围：A-01 群授权、A-02 机器人配置、A-03 拟人人设、A-08 合规基础
- 代码：`feat/r1-on-v151`；最终提交见 `docs/evidence/v1.6.0/backend/commit.txt`
- 生产/ staging 未合并；本文只描述接口，不代表已上线

## 1. A-02 机器人配置五键

`GET /api/bots/{bot_id}/config` 的 `effective` 始终包含以下五键；无配置时给默认值：

```json
{
  "model": "",
  "persona_profile": {},
  "reply_policy": {},
  "recommend_enabled": false,
  "rate_limits": {"hourly": 5, "daily": 30}
}
```

`PUT /api/bots/{bot_id}/config`：

```json
{
  "config": {
    "model": "deepseek-v4-flash",
    "persona_profile": {
      "display_name": "值班小舟",
      "tone": ["温和", "干练"],
      "tone_strength": 3,
      "length_mode": "standard",
      "length_max": 40,
      "forbidden_phrases": ["作为AI助手"],
      "self_disclosure": "proactive",
      "humanize_enabled": true
    },
    "reply_policy": {"max_chars": 12},
    "recommend_enabled": false,
    "rate_limits": {"hourly": 2, "daily": 9}
  },
  "base_revision": 0,
  "note": "首次配置"
}
```

生效规则：

| 新键 | 运行时映射 | 说明 |
|---|---|---|
| `model` | `llm_model` | 实际出站请求使用该模型；`model` 优先于旧 `llm_model` |
| `rate_limits.hourly/daily` | `hourly_cap/daily_cap` | 群级 `group_channels` 覆盖仍优先 |
| `reply_policy.max_chars` | 最终文本上限 | 显式设置时优先于 `persona_profile.length_max` |
| `persona_profile` | 人设/预览/拟人开关 | 与 `bots.persona` 配合；`bots.persona` 是线上人设正文唯一源 |
| `recommend_enabled` | 暂存 | v1.7.0 A-07 前只存不生效 |

成功响应：

```json
{
  "bot_id": "bot_x",
  "effective": {"model": "...", "persona_profile": {}, "reply_policy": {}, "recommend_enabled": false, "rate_limits": {"hourly": 2, "daily": 9}, "...": "legacy keys"},
  "layers": {
    "default": {"source": "code", "values": {}},
    "global": {"source": "runtime", "values": {}},
    "bot": {"source": "bots.config", "values": {}},
    "group": {"source": "none", "values": {}}
  },
  "revision": 1
}
```

错误：

| HTTP | code | 字段 |
|---|---|---|
| 409 | `config_revision_conflict` | `current_revision`, `diff` |
| 400 | `unknown_config_key` | `key` |
| 400 | `invalid_config_value` / `invalid_rate_limit` / `invalid_persona_profile` | `key` / `field` |
| 400 | `base_revision_required` | — |

## 2. A-03 人设

`GET /api/bots/{bot_id}/persona`：

```json
{
  "persona": "线上人设正文",
  "text": "线上人设正文",
  "profile": {
    "display_name": "值班小舟",
    "tone": ["温和", "干练"],
    "self_disclosure": "on_ask",
    "humanize_enabled": true,
    "...": "其余 profile 字段"
  },
  "revision": 2,
  "source": "bot"
}
```

`PUT /api/bots/{bot_id}/persona`：

```json
{
  "persona": "线上人设正文",
  "profile": {"self_disclosure": "proactive", "humanize_enabled": true},
  "base_revision": 2
}
```

`self_disclosure` canonical 三档：

| canonical | 含义 | 旧值写入时归一化 |
|---|---|---|
| `proactive` | 主动说明 AI 身份 | `always` → `proactive` |
| `on_ask` | 被问到时说明 | 保持 |
| `minimal` | 最短承认，不展开 | `off` → `minimal` |

`GET` 只返回 canonical；三档都不得否认 AI。`PUT` 旧值会落库为 canonical。

`POST /api/bots/{bot_id}/persona/preview`：

```json
{"sample_user_text": "这个怎么弄？", "scene": "knowledge"}
```

返回：

```json
{"sample_user_text": "...", "scene": "knowledge", "text": "...", "chars": 18, "delay_ms": 900, "rule_hits": ["as_ai"]}
```

`GET /api/bots/{bot_id}/persona/history`：

```json
{
  "items": [
    {
      "id": 2,
      "bot_id": "bot_x",
      "revision": 2,
      "persona": "第二版",
      "profile": {"self_disclosure": "proactive"},
      "actor": "alice",
      "created_at": 1790000000000
    }
  ]
}
```

错误：`409 persona_revision_conflict` 带 `current_revision`；`400 invalid_persona_profile` 带 `field`；`400 invalid_forbidden_regex` 带 `phrase`。

## 3. A-01 群授权

`GET /api/groups`：

- 无过滤：旧 `group_channels` 行 + auth-only 行；同 `(group_id,bot_id)` 不重复。
- 支持 `owner_id`、`status`、`expires_before`、`bot_id`。
- auth 行字段：

```json
{
  "group_id": "111111",
  "bot_id": "bot_x",
  "owner_id": "owner-1",
  "status": "pending",
  "allowed_features": ["reply"],
  "expires_at": 0,
  "approved_by": null,
  "approved_at": null,
  "hourly_cap": 5,
  "daily_cap": 30
}
```

`hourly_cap/daily_cap`：同 `(group_id,bot_id)` 的 `group_channels` 有值时取该值，否则用默认 5/30。

写接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/groups` | 带 `owner_id`/`allowed_features` 建 auth；重复 409 `group_bot_exists` + `existing_id` |
| PUT | `/api/groups/{group_id}/{bot_id}` | 改授权参数；body 带不同 bot_id → 400 `bot_id_immutable` |
| POST | `.../submit` | pending |
| POST | `.../approve` | active；无群规 → 400 `group_rules_required`；`approved_by` 只取 `X-CCP-Actor`，body 伪造无效 |
| POST | `.../reject` | rejected，理由必填 |
| POST | `.../suspend` / `.../resume` | suspended / active；resume 也要有群规 |
| POST | `.../revoke` | revoked，理由必填 |
| POST | `.../renew` | 改 `expires_at` |
| POST | `.../rebind` | 旧行 revoked，新行 pending |
| GET | `.../events` | 审批/变更时间线 |

`POST /api/groups` / `PUT /api/groups/{group_id}/{bot_id}` 可带限额：

```json
{
  "group_id": "111111",
  "bot_id": "bot_x",
  "owner_id": "owner-1",
  "allowed_features": ["reply"],
  "hourly_cap": 2,
  "daily_cap": 10,
  "expires_at": 0
}
```

- `hourly_cap` 0–1000，`daily_cap` 0–10000；0 表示未设置，读回回落 5/30。
- 写 auth 时同事务 upsert `group_channels`，保留已有 `proactive_enabled` / `recruit_enabled` / `persona_override` 等运行参数。
- 非法值 → 400 `invalid_cap`。
- `POST /api/groups` 与 `PUT /api/groups/{group_id}/{bot_id}` 的返回行也含 `hourly_cap/daily_cap`，与 GET 同行口径。

`GET .../events` 的 `detail`：

```json
{
  "from": "pending",
  "to": "active",
  "from_bot": "bot_old",
  "to_bot": "bot_new",
  "hourly_cap": 2,
  "daily_cap": 10,
  "expires_at": 0
}
```

- 所有状态迁移都有 `from`/`to`；`create` 只有 `to`。
- `rebind` 额外 `from_bot`/`to_bot`；旧行 `revoked`，新行 `pending`，总行数 +1。
- `update` 的 `from`/`to` 同为当前状态，附本次限额（若有）。

审批 actor 缺失返回 401 `actor_required`。

## 4. A-08 合规基础

- `PUT/GET /api/groups/{group_id}/{bot_id}/rules`：群规登记；未登记不能 approve/resume。
- `POST /api/complaints`：`reason` 必填；写 `complaints` + `audit_log` `complaint.create`。
- `GET /api/complaints?status=&limit=`：列表。
- `GET/PUT /api/compliance/official-entry`：默认 `author_name=梦神`；只展示 invite_url/profile_text，不自动私聊。
- 入群事件 `record_group_join` 只审计 `dm_sent=0`，无自动私聊。
- 频率：`rate_allow/rate_record` 按 `group_send_log`，默认 2/小时可配。

## 5. 未生效/边界

- `recommend_enabled` 在 v1.7.0 A-07 前只存不生效。
- A-08 的人工审查项（变形字/谐音/拆字、自动拉群）不由 pytest 代替签字。
- `GET /api/groups` 保留旧 `group_channels` 兼容行为；auth-only 行追加，不删除旧行。
