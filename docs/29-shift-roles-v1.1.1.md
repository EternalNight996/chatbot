# v1.1.1 三班倒 + 换班通知

日期：2026-11-22
范围：`D:\Chatbot\staging`，分支 `feat/memory-roles`；不碰生产 `D:\Chatbot\app`、8787/3000。

## 1. 三个固定角色

| role_id | 名称 | 班次 | 时间 | 昵称 | 群名片 |
|---|---|---|---|---|---|
| `xiaomeng` | 小梦 | 白班 | 09:00–18:00 | 小梦 | 小梦 |
| `alan` | 阿岚 | 晚班 | 18:00–02:00 | 阿岚 | 阿岚 |
| `xiaoye` | 小夜 | 夜班 | 02:00–09:00 | 小夜 | 小夜 |

三个人设均为女生，记忆按 `role_id` 独立命名空间。`personas` 增加
`nickname/group_card/notify/shift_start/shift_end/shift_label`，并建立只读视图
`persona_roles` 兼容旧命名。

## 2. 换班动作（严格顺序）

1. `set_qq_profile {"nickname": "<角色名>"}`
2. 对 `bot.config.groups` 每个群：`set_group_card {"group_id": g, "user_id": self_id, "card": "<角色名>"}`
3. 每个白名单群发一条：
   `换班了，我是<角色名>，<班次>到 HH:MM。有事 @ 我。`

- 名称接口失败只记日志，继续群名片和通知；
- 群名片失败只影响该群，其他群继续；
- 只使用 `bot.config.groups` 白名单，绝不触达其他群；
- `notify=false` 只做 1/2，不发 3。

## 3. 调度与幂等

- `ShiftManager.run()` 每 60 秒一次；启动立即跑一次。
- `role_switch_state(id=1, last_role_id, last_switch_ts)` 记录最后角色。
- 同角色 tick 直接返回，不重复改名/名片/通知。
- 启动时若记录角色与当前不同（含首次启动，状态表为空）：改名/名片 + 一条群通知，然后更新状态；同角色重启静默。
- 真实边界 09:00 / 18:00 / 02:00 才群发；三个边界都通知（含 02:00）。
- 手动 API 切换后，内存中保留到下一个真实边界的 override，调度不会把手动角色抢回去；
  重启后 override 清空，按状态/时间重新对齐。

## 4. 管理 API（仅 127.0.0.1）

```http
POST /api/roles/switch
{"role_id":"alan","notify":false}
```

- `role_id` 必须是 `xiaomeng/alan/xiaoye`，否则 404；
- `notify=false` 只改名/群名片，返回 `messages_sent=0`；
- 非本机来源 403 `loopback_only`。

## 5. fake OneBot

`scripts/fake_onebot.py` 新增：

- `POST /set_qq_profile`、`POST /set_group_card`：校验 token，**持久化昵称/群名片**并记录调用；
- `POST /get_login_info`、`POST /get_group_member_info`、`POST /get_msg`：读回持久化后的原文，
  供 e2e 逐字比对；
- `GET /_calls`：按统一 `order` 返回调用顺序；
- `_sent` 的群消息也带 `order`，并按 `message_id` 保存正文供 `get_msg` 读回；
- 非 UTF-8 请求体直接 400 `invalid_utf8`，不静默替换成 `?`。

e2e 用同一 `order` 断言 a→b→c，并在每次切换后读回昵称、每群名片和每条消息正文。

## 6. 测试

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_shift_roles.py -q   # 9 passed
.\.venv\Scripts\python.exe -m pytest -q                             # 全量
.\.venv\Scripts\python.exe scripts\e2e_roles.py                     # staging e2e
```

覆盖：09:00/18:00/02:00 边界、名称/名片/消息顺序、同角色零重复、启动静默、
名称失败仍通知、非白名单零出站、notify/nickname/group_card 表字段、手动切班幂等。

## 8. P0 修复补记（生产人设 / 角色标签）

- `PersonaMemory.seed_from_bot_personas()` 在应用启动时执行：读 `memories` persona 当前 revision，
  仅当 `personas` 行仍是默认短文案时，把生产原文首段身份句替换为当前角色身份句；
  其余段落原样保留。无 bot persona、短文案、人工改过的行都不动。
- 生产副本 rev5 实际 588 字（不是 619），派生后：小梦 614、阿岚 630、小夜 630，
  `40 字` / `80 字` / 禁客服腔 / 身份边界全部保留。
- 记忆注入头 `【<角色名>的记忆】`、assistant 标签 `<角色名>：`、抽取 prompt 均动态化；
  `companion.py` 历史标签改「我：」；`humanize.py` 前缀覆盖 小梦/阿岚/小夜/助手/机器人。
- 修复 `roles_v111.sql` 启动时把小梦长人设改回短默认的回归。

## 9. 回滚

1. **代码回滚**：`git revert <v1.1.1 commit>` 或回到 `3b4e5ba`；新增表/列是加法，旧代码可跑。
2. **状态回滚**：停 staging 后执行
   `UPDATE role_switch_state SET last_role_id=NULL,last_switch_ts=NULL WHERE id=1;`
   下次启动会静默对齐当前时间角色。
3. **数据回滚**：迁移前备份 `data/backups/ccp.db.pre-memory-<timestamp>`，停服后覆盖 `data/ccp.db`。
4. 不涉及 `CCP_MEMORY` 开关；三班倒与记忆开关独立。
