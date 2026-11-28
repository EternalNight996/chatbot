# memory-eternal 接入（Chatbot v1.7.1）

## 结论

Chatbot 的长期记忆走原版 **EternalNight996/memory-eternal 0.55.5**，不改上游源码，直接启动原版 `lib/web.js`。
接入方式是「独立进程 + HTTP」：

- 记忆引擎：`F:\MyApp\eternal\memory-eternal`（原版）
- 专用端口：`127.0.0.1:18792`
- 专用 vault：`D:\Chatbot\data\memory-eternal-chatbot\`
- 专用 DB：`chatbot-memory.db`（`MEMORY_DB_FILE`，独立于 ccp.db 和 DSH 的 `.dsh/memory-vault`）
- 控制面适配：`src/ccp/services/eternal_memory.py`
- 控制面 API：`/api/memory/eternal/health|carts|search|core`

## 启动

```powershell
cd D:\Chatbot\staging
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_memory_eternal.ps1 `
  -Port 18792 -Vault D:\Chatbot\data\memory-eternal-chatbot -DbFile chatbot-memory.db
```

`staging_start.ps1` 与 8788 隔离启动器会在起控制面前探活/拉起，并注入：

```text
CCP_MEMORY_ETERNAL=1
CCP_MEMORY_ETERNAL_URL=http://127.0.0.1:18792
CCP_MEMORY_ETERNAL_VAULT=D:\Chatbot\data\memory-eternal-chatbot
CCP_MEMORY_ETERNAL_DB=chatbot-memory.db
```

## 数据边界

- 卡片按 `host:<bot_id>` + `memtype:daily|knowledge` 隔离。
- daily 只对同 host 可见；knowledge 跨 bot 共享；core 只对同 host 并加权。
- 旧 `person_facts` / `group_facts` **不会自动迁移**；新库从复制过来的 2 条 smoke 卡开始。
  需要保历史，写一次性迁移脚本（按 host 写卡片 + 审核通过）后再切。

## UI

- 原版 UI：`http://127.0.0.1:18792/`（不改一行）。
- Chatbot 的 `/memory-eternal` 302 跳到 `settings.memory_eternal_url`（当前 18792）。
- 机器人记忆页/右下角浮动入口打开 `/memory-eternal`，最终落到原版 UI。

## 验证（2026-11-28）

- `GET /api/memory/eternal/health`：`ok=true`、`version=0.55.5`、`enabled=true`、
  `db=D:\Chatbot\data\memory-eternal-chatbot\chatbot-memory.db`。
- 新库已从旧库复制 2 条卡（`memory-eternal-接入`、`memory-eternal-内嵌验证`）。
- 写入/检索 smoke 通过。
- `/memory-eternal` 302 → 原版 UI 200。

## 生产注意

- 当前只在 **8788** 启用；8787 仍是 1.2.16，未接 memory-eternal。
- 生产升级到 v1.7.1 后，用同样的启动脚本 + 环境变量即可；先备份专用 vault。
- memory-eternal 是独立 Node 进程，但由 Chatbot 启动器探活/拉起；上游源码未改。
