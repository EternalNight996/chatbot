# v1.1.2 四班倒 + 群公告 + 交班话术

日期：2026-11-22
范围：`D:\Chatbot\staging`，分支 `feat/memory-roles`；不碰生产 `D:\Chatbot\app`、8787/3000。
规格：`spec-v1.1.2-shift4.md`（老板 2026-11-22 23:00 指令）。

## 1. 四班角色

| 班次 | 角色 | role_id | 时间 | 人设来源 |
|---|---|---|---|---|
| 早班 | 小早 | `xiaozao` | 06:00–12:00 | `tarot.prompt.md` |
| 中班 | 小绿 | `xiaolv` | 12:00–18:00 | `fortune.prompt.md` |
| 晚班 | 小梦 | `xiaomeng` | 18:00–24:00 | `cyber-gf.prompt.md` + 生产长人设合并 |
| 夜班 | 小粉 | `xiaofen` | 00:00–06:00 | `waifu-nsfw.prompt.md` |

- 最终人设原文在 `src/ccp/services/personas_v112.py`，由规格第 4 节生成，逐字写入；
  `schema/roles_v112.sql` 由同一份常量生成，避免 SQL 与代码漂移。
- `roles_v111.sql` 不再在启动时执行：它会无条件把 xiaomeng 改回 09:00–18:00，并覆盖四班人设。
- 旧 `alan` / `xiaoye` 行可保留，但 `/api/personas` 与 `/api/roles/state` 只输出四个新角色；
  `switch_to("alan")` 返回 404。
- 生产 persona seed（v1.1.1-p0）改为 no-op，避免旧三班长文覆盖 v1.1.2 最终人设。

## 2. 换班动作（严格顺序）

1. `set_qq_profile {"nickname": "<角色名>"}`
2. 对 `bot.config.groups` 每个群：`set_group_card {"group_id","user_id","card"}`
3. 对每个群：`_send_group_notice {"group_id","content","type":1,"pinned":1}`
4. 对每个群：`_get_group_notice {"group_id"}`，取最新一条正文与写入内容逐字比对
5. 对每个群发交班消息（系统拼接，不走模型）

- 名称失败只记日志，继续群名片、公告、通知；
- 公告失败或读回不一致：`notice_ok=false`，错误写入返回 `errors`，**不阻断**群消息；
- `notify=false` 只做 1/2：0 公告、0 消息，`notice_ok=null`；
- 只使用 `bot.config.groups` 白名单，绝不触达其他群。

## 3. 交班消息（≤50 字符，代码导入时断言）

| 角色 | 文本 | 字符数 |
|---|---|---|
| 小早 | `换班，我是小早，早班06:00-12:00，抽塔罗、看星盘、陪你聊。有事@我。` | 39 |
| 小绿 | `换班，我是小绿，中班12:00-18:00，解卦、排盘、答疑。有事@我。` | 36 |
| 小梦 | `换班，我是小梦，晚班18:00-24:00，陪聊、接技术梗、记群里的事。有事@我。` | 41 |
| 小粉 | `换班，我是小粉，夜班00:00-06:00，夜里陪你说话。有事@我。` | 34 |

## 4. 幂等与重启

- `role_switch_state(id=1, last_role_id, last_switch_ts)` 记录最后角色。
- `run()` 每 60 秒 tick；手动切换覆盖到下一个真实边界。
- 首次启动（状态为空）或停机跨班：补昵称/名片/公告/消息；
- 同角色重启：`same_role` 直接返回，0 调用、0 消息、公告不变。

## 5. 管理 API（仅 127.0.0.1）

```http
GET  /api/roles/state
POST /api/roles/switch {"role_id":"xiaomeng","notify":false}
```

- `GET /api/roles/state` 返回当前角色 + 四个班次表，历史 `alan/xiaoye` 不出现；
- `role_id` 必须是 `xiaozao/xiaolv/xiaomeng/xiaofen`，否则 404；
- `notify=false` 返回 `messages_sent=0`、`notices_sent=0`、`notice_ok=null`。

## 6. fake OneBot

`scripts/fake_onebot.py` 新增：

- `POST /_send_group_notice`：校验 token，持久化每个群的当前公告，记录 `/_calls`；
- `POST /_get_group_notice`：按 `group_id` 返回 `data` 数组（`content` + `message.text`），供逐字读回；
- `GET /_notices`：返回当前公告原文，供 e2e 对比 notify=false 不覆盖公告；
- 非 UTF-8 请求体直接 400 `invalid_utf8`，不静默替换。

## 7. 测试与验收

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_shift_roles.py tests\test_persona_seed.py -q
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\e2e_roles.py
.\.venv\Scripts\python.exe scripts\verify_shift_evidence.py <run1.json> <run2.json>
```

- 边界：06/12/18/00 各测 05:59/11:59/17:59/23:59 与整点，9 条边界测试通过；
- 两轮 e2e：每轮 4 角色，每角色 profile/card/notice/get/message 顺序与原文读回通过；
- 消息长度：39/36/41/34，两轮共 8 条，全部 ≤50；
- 公告：8/8 读回逐字相等、UTF-8 byte 相等；
- 白名单：只出现 984074316；
- notify=false：0 消息、0 公告，公告栏内容不变；
- 同角色切换：0 调用；
- 重启：跨班启动 +4 调用 +1 消息；同角色重启 0 新增；首次启动 +4 调用 +1 消息。
- 全量：204 passed / 5 failed；5 条在改动前基线同样失败（见 `docs/evidence/v1.1.2/pytest_baseline_5fail.txt`），
  分别是 seed 依赖 mock、observe 路由 404 的既有问题，与四班改动无关。

## 8. 回滚

1. 代码回滚：`git revert <v1.1.2 commit>`；`role_switch_state` 与 personas 列是加法，旧代码可跑。
2. 状态回滚：停 staging 后
   `UPDATE role_switch_state SET last_role_id=NULL,last_switch_ts=NULL WHERE id=1;`
3. 数据回滚：迁移前备份 `data/backups/ccp.db.pre-v112-*`，停服后覆盖 `data/ccp.db`。
4. `roles_v112.sql` 只增四行/改四行，旧 `alan/xiaoye` 行未删除；回滚不需要删表。
