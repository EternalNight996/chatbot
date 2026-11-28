# v1.7.19 3010 配置全面对齐（2026-11-28）

## 排查到的 3000 全部改掉

- Rust ccp 启动环境：`CCP_ONEBOT_URL=http://127.0.0.1:3010`、`CCP_ONEBOT_TOKEN=chatbot-local`、`CCP_GATEWAY_HTTP_PORT=3010`、`CCP_GATEWAY_READY_URL=3010/get_login_info`
- 客户端 bot 记录：endpoint / config.onebot_url 全部改为 3010 + token（保留 self_id）
- UI 总览/系统页硬编码 `127.0.0.1:3000` 改为 3010
- 新建设置/绑定页驱动地址默认 3010
- `live.js` 在 18787 固定 `http://127.0.0.1:3010`
- SnowLuma 客户端 profile `config/onebot.json`：HTTP 3010、webhook 18787、token `chatbot-local`

## 实测

```text
/api/gateway/status
{"onebot_url":"http://127.0.0.1:3010","mode":"external"}

/api/ops/summary
gateway.url = http://127.0.0.1:3010
```

## 仍缺

3010 目前无监听，所以网关显示“未就绪”。这是驱动未启动/未注入，不是端口配置错误。

## 包

- `Chatbot_1.7.19_x64-setup.exe` 72,172,538 B
- SHA256：`392EC6CB7D776B9239E263B243142236A5EF17D750DA6722A3B2613E7EB7C7DB`
