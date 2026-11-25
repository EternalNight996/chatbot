# v1.6.0 A-01/02/03 UI 返工状态（等待后端契约提交）

> 2026-11-26 01:xx。当前 HEAD `08c04e2` **尚无** `align persona disclosure and config contract` 提交。页面代码已按返工单改完，8796 真实后端已验证 A-01；A-02/A-03 等该提交后再出最终 U-01–U-08 证据。
> 本目录 `U-*.png` 是上一版 `d2f17f7` 的 **demo/fixture 视觉稿**，页头带演示标记，**不计入验收**。本轮真实 A-01 见 `REAL-A01-groups.png`（无 demo 徽标）。

## 交付信息

- Worktree：`D:\Chatbot\worktrees\r1-on-v151`
- 页面壳：`src/ccp/web/v160-admin.html`，16,592 B，SHA256 `66CDF9165A4BF7FE121F6F87A37D115605D6914434837E748964823BD3A88249`
- 页面脚本：`src/ccp/web/v160-admin.js`，40,799 B，SHA256 `BE5282B2CAF2DB78E4B81B5911F45014CD49F7AF91588FFF897838860BCB746F`
- 路由：`app.py` 新增 `GET /v160-admin`；`/static/v160-admin.html` 保留
- 入口：`index.html` 底部固定入口“v1.6.0 管理台” → `/v160-admin`
- 真实预览：`http://127.0.0.1:8796/v160-admin`（临时库 2 bots / 3 groups）

## 已按返工单落实

1. 默认真实 API；仅 `?demo=1` 加载演示数据并显示“演示数据”徽标；404/400 显示错误横幅，不静默回退。
2. 启动顺序：`/api/fleet/bots` → 第一台真实 bot → 该 bot 的 config/persona；空列表显示“无机器人”。
3. A-02：PUT 只发 `model/persona_profile/reply_policy/recommend_enabled/rate_limits`，`rate_limits` 用 `hourly/daily`；不再整块回写 effective；409/rollback 后重新 GET。
4. A-03：自曝 `proactive/on_ask/minimal`；PUT `base_revision` 用当前 revision；发布后重新 GET persona；历史走 `/persona/history` 独立端点。
5. A-01：限额用 `hourly_cap/daily_cap`；rebind 发送 `{new_bot_id, reason}`；审批动作 await API 成功后再刷新列表/事件，失败不改本地状态。
6. 8796 真实 A-01 已验证：2 bots / 3 groups 正常加载；重复 POST `/api/groups` 返回 **409 `group_bot_exists`**，页面定位已有行，群行数仍为 3；无 demo 徽标。

## U-01–U-08 状态

| # | 状态 | 说明 |
|---|---|---|
| U-01 | **REAL PASS** | 8796 真实 3 行、8 列；`REAL-A01-groups.png` |
| U-02 | **REAL PASS** | 重复 POST 409，行数不变；`REAL-A01-groups.png` 为列表，409 由接口/页面确认 |
| U-03 | PENDING | 代码就绪；等最终一轮统一取证 |
| U-04 | PENDING | 代码就绪；等最终一轮统一取证 |
| U-05 | BLOCKED | 当前 config effective 仍是旧键；等 `align persona disclosure and config contract` |
| U-06 | BLOCKED | 同上，五键/`hourly,daily` 契约未生效 |
| U-07 | BLOCKED | 当前 persona source=template、history 0；等后端对齐 |
| U-08 | BLOCKED | 自曝三档后端枚举未对齐；等后端对齐 |

## 下一步（后端提交到达后）

1. `git log --oneline -3` 确认含 `align persona disclosure and config contract`。
2. 8796 临时库重跑 U-01–U-08：duplicate 409 行数不变、rebind 200、config 200 revision+1、旧 revision 409+diff、rollback 200、persona 200 revision 1→2、history 2、approve/revoke 200/events。
3. 1280×720 重拍 8 张；截图不得出现 demo 徽标；更新 `verify.txt` 每项请求/响应码。
