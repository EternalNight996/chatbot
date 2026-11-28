# v1.7.2 客户端 all-in-one 验证（2026-11-28）

- 包：`Chatbot_1.7.2_x64-setup.exe`
  - 大小：66,747,473 B（63.66 MiB）
  - FileVersion / ProductVersion：1.7.2
  - SHA256：`E898B72F9527BB23B5161456D82987849F251FE1B564CB351C9189F57A420CC5`
- 解包 payload：272,678,348 B
  - `ccp\ccp.exe` 13,597,104 B，运行时 version=1.7.2
  - `memory-eternal\node.exe` 92,825,416 B
  - memory-eternal 0.55.5 / 原版 lib/web
- 启动验证：
  - 解包后默认启动：控制面 sidecar 监听 `127.0.0.1:18787`，`/api/system/info` version=1.7.2，
    db=`%LOCALAPPDATA%\com.eternal.chatbot\control-plane\ccp.db`
  - 清空 18792 后启动：内置 node 拉起 memory-eternal 到 `127.0.0.1:18792`，
    db=`%LOCALAPPDATA%\com.eternal.chatbot\memory-eternal\chatbot-memory.db`，cards=0
  - 已有 18792：客户端跳过，日志 `memory: port already open; skip`
- 静默安装：`/S /D=C:\Program Files\Chatbot` 可落盘；仅 `/S` 在当前机未实际更新。
- 上游 `F:\MyApp\eternal\memory-eternal` 源码未改；其原有 2 个构建时间戳改动不是本轮产生的。
- 8787 生产实例未动；客户端专用 18787。
