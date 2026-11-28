# memory-eternal 接入验证（2026-11-28）

- 引擎：原版 memory-eternal **0.55.5**，`F:\MyApp\eternal\memory-eternal`（未改源码）
- 专用端口：`127.0.0.1:18792`（PID 53424）
- 专用 vault：`D:\Chatbot\data\memory-eternal-chatbot\`
- 专用 DB：`chatbot-memory.db`（`MEMORY_DB_FILE`）
- 控制面：8788，`/api/memory/eternal/health` → `ok=true, enabled=true, version=0.55.5`
- 旧库 2 条卡已复制到新库：`memory-eternal-接入`、`memory-eternal-内嵌验证`
- `/memory-eternal` → 302 → `http://127.0.0.1:18792/`（原版 UI）
- 启动：`scripts/start_memory_eternal.ps1`；`staging_start.ps1` 与 8788 隔离启动器已接入探活/拉起
- 旧 `person_facts` 未自动迁移
