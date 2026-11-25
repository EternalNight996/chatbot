# v1.6.0 A-01/02/03 UI 交付证据

- Worktree：`D:\Chatbot\worktrees\r1-on-v151`（`feat/r1-on-v151`）
- 页面：`src/ccp/web/v160-admin.html`，47,972 B，SHA256 `F25FFBFCA964A60EE85D774A8044ECDADF8ADC80C4F70964B83484BB8B36E520`
- 范围：A-01 群授权（U-01–U-04）、A-02 机器人配置（U-05–U-06）、A-03 机器人人设（U-07–U-08）；A-06 本轮只改文档，不做代码。
- 预览：`http://127.0.0.1:8791/v160-admin.html`（静态预览；后端接口 404 时回退 fixture，页头标“契约预览”）。
- 生产/staging 未动；本提交不含后端文件（`routes.py`/`db.py`/`services/` 仍为阿拓未提交工作区改动）。

## U-01–U-08 结果

| # | 结果 | 证据 | 说明 |
|---|---|---|---|
| U-01 | PASS | `U-01-groups-list.png` | 群/机器人/群主/状态/能力/限额/到期/审批人 8 列；3 行 |
| U-02 | PASS | `U-02-duplicate-409.png` | 重复 (984074316, 值班小舟) 显示 `group_bot_exists` 409；已定位并高亮已有行，未覆盖 |
| U-03 | PASS | `U-03-edit-locked.png`、`U-03b-rebind-confirm.png` | 编辑时群号/机器人 disabled；换绑走二次确认，提示旧行 revoked、不新增重复行 |
| U-04 | PASS | `U-04-approval-events.png` | 审批抽屉：submit→approve→revoke，含 actor/时间/理由/前后状态 |
| U-05 | PASS | `U-05-config-effective-layers.png` | effective + default/global/bot/group 四层来源 + revision 4 |
| U-06 | PASS | `U-06a-config-409.png`、`U-06b-config-diff.png`、`U-06c-rollback-confirm.png` | 409 当前 revision 与差异；结构化 diff；回滚二次确认 |
| U-07 | PASS | `U-07-persona-raw-readonly.png` | 写入 bot 来源标识；关闭拟人后表单只读并标“原始策略” |
| U-08 | PASS | `U-08-persona-preview.png`、`U-08b-persona-history.png` | 三条固定用例；“你是机器人吗”三档矩阵均显示承认 AI；发布后 revision 6 / 历史 3 版 |

> U-02/U-03/U-04/U-06 的交互在 fixture 模式下完成；页面按 PRD 契约路径调用真实 API，接口缺失/契约不符时回退 fixture 并标“契约预览”。

## 后端接口现状（2026-11-26 00:5x）

HEAD 没有 v1.6.0 契约接口。`r1-on-v151` 工作树有阿拓未提交的 A-01/02/03 实现，但不完全符合 PRD：

1. **A-01**：`/api/groups`、`/approve|revoke|events` 已有；实测不带 `owner_id` 的 `GET /api/groups` 返回空（已 seed 3 行），页面无法直接读回；8 字段/权限字段需再核。
2. **A-02**：`/api/bots/{id}/config` 已有，但 `effective` 仍是 v1.5.1 旧键（`llm_model`/`strategy_*` 等），不是 PRD 的 `model/reply_policy/rate_limits`；`layers` 是对象（页面已兼容对象/数组）；`PUT {rate_limits:{per_minute:3}}` 返回 **400 `unknown_rate_limit`**；`PUT {model:"deepseek-chat"}` 会作为额外键写入。
3. **A-03**：`/api/bots/{id}/persona` GET/PUT、`/preview` 已有；GET 无 `history` 字段；后端测试仍用 `off/on_ask/always`，PRD/D-05 要求 `proactive/on_ask/minimal`，枚举需对齐。
4. **A-06**：仅文档回写（`r1` commit `7ce722e`）；SSO/审计/删除/0.55.5 接入属 v1.7.0，本轮不做代码。

## 文件与绝对路径

- 页面：`D:\Chatbot\worktrees\r1-on-v151\src\ccp\web\v160-admin.html`
- 截图：
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-01-groups-list.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-02-duplicate-409.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-03-edit-locked.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-03b-rebind-confirm.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-04-approval-events.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-05-config-effective-layers.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-06a-config-409.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-06b-config-diff.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-06c-rollback-confirm.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-07-persona-raw-readonly.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-08-persona-preview.png`
  - `D:\Chatbot\worktrees\r1-on-v151\docs\evidence\v1.6.0\ui\U-08b-persona-history.png`
- 文档：`D:\Chatbot\worktrees\r1\docs\design\v1.6.0\UI-GAP.md`（commit `7ce722e`）

## 设计要点

- 群授权以 `(group_id, bot_id)` 为唯一键；编辑锁定群号/机器人，换绑独立 `rebind` 二次确认。
- 授权列表 8 字段；状态/能力/限额/到期/审批人同屏；审批抽屉是可追溯事件流。
- 配置显示 effective + 四层来源 + revision；写入带 `base_revision`；409 展示当前 revision + diff；回滚二次确认。
- 人设写 `bots.persona`，显示“机器人自定义/班次模板”来源；拟人关闭表单只读并保留配置；自曝三档 `proactive/on_ask/minimal`，预览矩阵三档都承认 AI。
- 所有接口调用路径按 PRD；404/契约不符回退 fixture，页面不伪装成真实后端已通过。
