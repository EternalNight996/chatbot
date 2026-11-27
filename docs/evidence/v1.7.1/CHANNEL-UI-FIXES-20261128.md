# 渠道/机器人/班次 UI 修复（2026-11-28）

## 1. 调度台图标与返回

- `src/ccp/channel/web/dispatch.html`
  - favicon/品牌标改为 `/static/logo.png`（Chatbot 鸭子图标）。
  - 顶栏新增「← 返回总控台」→ `/#/channels`。
- `dispatch.css` 增加 `.brand-logo` / `.back-link`。
- 标题版本改为 v1.7.1。

## 2. 渠道接入与机器人结合

- `CH_CARDS` 新增 **QQ 官方号**（`qq-official`），QQ 个人号保留。
- QQ 卡片图标改用 `/static/qq.png`（QQ 企鹅本体），不再用通用白色 glyph。
- 渠道页按钮直接打开新建机器人弹窗并预选平台：
  - QQ 个人号 → `data-v="personal"`
  - QQ 官方号 → `data-v="official"`（弹窗内「扫码接入」生成二维码）
- 渠道配置保存后同时 `chLoad(true)` + `liveRefresh({heavy:true})`，新建/改配的 bot 会同步到机器人矩阵。
- 官方 QQ 扫码完成后的 `finish` 已有 `liveRefresh`，保持不变。

## 3. 飞书名/图标/会话名

- `live.js`
  - channel bot 显示名：`bot.name + '·' + 平台名`，飞书即「海格SOP助手·飞书」。
  - platform 字段改为平台中文名（飞书/Telegram/...），不再一律 `QQ`。
  - 会话标签按 `group/chat` → 群聊、`private` → 私聊；`oc_` 名字回退为「未命名群聊 / 私聊」。
- `live.js` 会话 `platform` 跟随 bot。
- `routes.py` `/fleet/bots/{id}/chats`：
  - `feishu:chat:*` 归为 `group`。
  - `private_chats` 配置里的 chat id 归为 `private`。
  - `group_names` 映射显示名。
- 8788 现有飞书数据：`oc_0da59…` → `MengBot 订单`；`oc_5e699…` → `用户533451`（p2p，标记 private）。
- 飞书品牌图标改为蓝底白「飞」；QQ 用企鹅 PNG。

## 4. 恢复接待

- 根因：bot 实际处于 `work_state=paused`；恢复按钮依赖刷新后的状态，旧 UI 没有立即回写本地对象。
- `toggleWork` 成功后直接 `bot.work_state = state2; renderApp()`，再 heavy refresh。
- 机器人头部新增状态徽章「接待中 / 已暂停接待」。
- 8788 实测：`POST /api/bots/{id}/work {enabled:true}` → `working`；当前海格 SOP 助手已恢复为 working。

## 5. 班次与人设解耦

- 班次页重写为「开始/结束时间 + 班次人设」表单，不再显示固定两班职责表。
- 机器人配置页班次卡同样改为时间 + 人设选择；保存写入 `shift_start/shift_end/shift_label`，人设单独走 persona API。
- 默认值：`00:00–24:00`、班次标签「全日制」、人设默认小梦。
- `normalize_shift()` 缺省从 day(12–24) 改为 custom(00–24, 全日制)；新建 bot 默认全日制。
- 调度器只维护 `shift_active`，不自动改 persona；班次与人设解耦。
- 8788 当前海格 SOP 助手：`00:00–24:00 / 全日制 / active=true`。

## 验证

- 全量：**662 passed / 18 skipped**（2026-11-28 07:08）。
- `node --check`：index.html 内联脚本、live.js 均通过。
- 8788 PID **21048**，飞书 connected；8787 仍 1.2.16 / PID 22776，未动。
- 页面校验：`/` 含 `qq_official`、`qq.png`、`bcfgShiftStart`、`save-shift`；`/channel/dispatch` 含 `/static/logo.png`、`返回总控台`。
