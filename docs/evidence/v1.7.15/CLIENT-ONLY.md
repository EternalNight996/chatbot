# v1.7.15 生产端下线，只剩客户端（2026-11-28）

## 已停止

- 8787 生产控制面
- 8788 验证控制面
- 3000/5099 SnowLuma
- 18792 生产记忆

## 已禁用自启动任务

- Chatbot-QD-Start
- CCP-8788-Verify
- Chatbot-QD-Backup
- Chatbot-QD-Health
- CCP_Desktop_Test

## 当前只保留

```text
18787 客户端控制面
18794 客户端私有记忆
```

- 客户端不再显示/跳转 8787；
- 个人 QQ 页显示 SnowLuma 未连接，启动/停止/绑定都在客户端内；
- 官方 QQ、飞书、渠道接入、记忆右侧栏保留；
- 无外部生产服务依赖，操作不会因 8787 不在而堵塞。

## 包

- `Chatbot_1.7.15_x64-setup.exe` 72,177,755 B
- SHA256：`80DA8A30A4B6228D41C28F469AD25E8C0E4F418319F027154A3FE61A788DD78C`
