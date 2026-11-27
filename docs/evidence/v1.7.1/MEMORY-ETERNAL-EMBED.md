# memory-eternal 内嵌验证（2026-11-28）

- 引擎：memory-eternal **0.55.5**，`F:\MyApp\eternal\memory-eternal`
- 端口：`127.0.0.1:8792`（PID 44076）
- vault/SQLite：`D:\Chatbot\data\memory-eternal-vault\memory-eternal.db`（独立库）
- 控制面：8788（PID 41184），`/api/memory/eternal/health` 返回 `ok=true, enabled=true, version=0.55.5`
- 页面：`/memory-eternal` 302 → `http://127.0.0.1:8792/`（原版 UI，不改原版）
- 写入/检索 smoke：
  - `POST /api/memory/eternal/cards` host=`bot_smoke_eternal` → `03-Knowledge/memory-eternal-内嵌验证.md`
  - `POST /api/memory/eternal/search` q=`memory-eternal 内嵌` → 1 条命中
- 启动：`scripts/start_memory_eternal.ps1`；`staging_start.ps1` 和 8788 隔离启动器已接入探活/拉起
- 旧 `person_facts` 未自动迁移；新库从 0 开始
