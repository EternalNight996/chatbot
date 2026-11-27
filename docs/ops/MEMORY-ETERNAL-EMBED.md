# memory-eternal 内嵌接入（Chatbot v1.7.1）

## 结论

Chatbot 的长期记忆走 **EternalNight996/memory-eternal**，不是 ccp.db 里的 `person_facts`。
接入方式是「独立进程 + HTTP」：

- 记忆引擎：memory-eternal **0.55.5**（`F:\MyApp\eternal\memory-eternal`）
- 端口：`127.0.0.1:8792`
- vault / SQLite：`D:\Chatbot\data\memory-eternal-vault\`（独立库，不复用 ccp.db）
- 控制面适配：`src/ccp/services/eternal_memory.py`（已有）
- 控制面 API：`/api/memory/eternal/health|carts|search|core`
- 内嵌 UI：`/memory-eternal`（页面内嵌在 Chatbot 顶栏/记忆页入口）

## 启动

手动：

```powershell
cd D:\Chatbot\staging
.\scripts\start_memory_eternal.ps1 -Port 8792 -Vault D:\Chatbot\data\memory-eternal-vault
```

`staging_start.ps1` 会在起 8788 前自动调用它，并注入：

```text
CCP_MEMORY_ETERNAL=1
CCP_MEMORY_ETERNAL_URL=http://127.0.0.1:8792
CCP_MEMORY_ETERNAL_VAULT=D:\Chatbot\data\memory-eternal-vault
CCP_MEMORY_ETERNAL_DB=memory-eternal.db
```

8788 的隔离启动器（`.verify-8788/launch_8788.py`）也内置了同样的探活 + detached 拉起逻辑。

## 数据边界

- 卡片按 `host:<bot_id>` + `memtype:daily|knowledge` 标签隔离。
- daily 只对同 host 可见；knowledge 跨 bot 共享；core 只对同 host 并加权。
- 旧 `person_facts` / `group_facts` **不会自动迁移**；新记忆从 memory-eternal 空库开始。
  需要保历史，写一次性迁移脚本（按 host 写卡片 + 审核通过）后再切。

## UI

- 打开 `http://127.0.0.1:8788/memory-eternal`。
- 页面调 Chatbot 的 `/api/memory/eternal/*`，不直连 8792，因此同源、无跨域。
- 支持按 host / knowledge / daily / core 过滤、写卡、标 core。
- 机器人记忆页新增「memory-eternal 面板」入口；右下角原有「记忆库 · memory-eternal」浮动入口也在。

## 验证（2026-11-28）

- `GET /api/memory/eternal/health`：`ok=true`、`version=0.55.5`、`enabled=true`、`db=D:\Chatbot\data\memory-eternal-vault\memory-eternal.db`。
- 写入 smoke：`POST /api/memory/eternal/cards` → `03-Knowledge/memory-eternal-内嵌验证.md`。
- 检索 smoke：`POST /api/memory/eternal/search` → 命中同一条。
- 页面 `/memory-eternal` 返回 200，标题 0.55。

## 生产注意

- 当前只在 **8788** 启用；8787 仍是 1.2.16，未接 memory-eternal。
- 生产升级到 v1.7.1 后，用同样的 `start_memory_eternal.ps1` + 环境变量即可；先备份 vault。
- memory-eternal 是外部 Node 进程，但由 Chatbot 启动器探活/拉起，UI 内嵌，符合「内嵌入」；不是把源码复制进 Python 包。
