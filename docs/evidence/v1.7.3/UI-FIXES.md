# v1.7.3 UI/客户端修复验证（2026-11-28）

- 包：`Chatbot_1.7.3_x64-setup.exe` 66,741,699 B（63.65 MiB）
- SHA256：`8E2F7A25A9342EC912752972F436F0B7F437D2A5571686654AD2A49C1C31E85F`
- 解包 payload：272,739,466 B；客户端/控制面 1.7.3，memory-eternal 0.55.5
- 客户端默认端口：控制面 18787，记忆 18792
- 解包运行：`/api/system/info` version=1.7.3；`/` 含 v1.7.3 UI、▶继续、⏸️暂停、⌛等待
- `/memory-eternal` 302 → `http://127.0.0.1:18792/`
- 渠道页已去掉新建按钮（只保留状态/重配）；新建统一在机器人矩阵
- QQ 官方扫码按钮已禁用并改手动 AppID/Secret，不再请求缺失的 `/api/official/onboard`
- 在线 QQ 列表：`/api/qq/accounts`，绑定后绿色 toast；一个驱动多 QQ
- 同账号多机器人：移除 onebot 班次互斥；群消息按 `bot.config.groups` 路由
- L3 记忆页改为 memory-eternal 记忆卡（不再显示旧 person_facts）
- L3 人设/班次已从导航和机器人配置移除；人设统一全局，班次默认 24h
- 测试：targeted 7 passed；UI `node --check` 通过；cargo check 通过
- 上游 memory-eternal 源码未改；8787 生产未动
