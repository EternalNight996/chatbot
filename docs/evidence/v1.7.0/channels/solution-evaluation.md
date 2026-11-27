# v1.7.0 渠道接入方案评估

结论：**混合方案 B 最优**——Feishu 用 `lark-channel-sdk`、Discord 用 `discord.py`，Telegram / 企业微信 / 微信公众号 / 三个半适配器全部手写。Telegram 不用 PTB（license 冲突），企业微信不用 wecom-sdk（依赖降级 + 仓库 404），公众号不用 wechatpy（停更 5 年）。

## 1. 三个方案对比

| 维度 | A 全 SDK | **B 混合（推荐）** | C 全手写 |
|---|---|---|---|
| 组成 | Feishu SDK + Discord SDK + Telegram PTB | Feishu SDK + Discord SDK + 其余手写 | 全部手写 |
| 许可风险 | **高**：PTB PyPI=LGPL、GitHub=GPL，打包交付客户合规成本高 | 低：MIT/BSD/Apache/PSF | 低 |
| 飞书长连接正确性 | 高（SDK 自带官方 WS） | 高（SDK 自带官方 WS） | 低：需自己实现官方帧协议；当前 JSON shim 不够 |
| Discord Gateway 稳定性 | 高 | 高 | 中：心跳/resume 自维护 |
| 依赖面 | 18 个变更 | 18 个变更 | 1 个（defusedxml） |
| 维护成本 | 低 | 低-中 | 高 |
| 交付时间 | 最短 | 中 | 最长 |
| 结论 | 否 | **是** | 否 |

## 2. 分渠道结论

### 飞书：必须用 SDK，写薄封装

- `from lark_channel import FeishuChannel, SecurityConfig`；不要 `lark_oapi.channel`。
- `SecurityConfig(mode="strict")`；联调若被正常事件挡，降 `audit` 并留记录。
- 包装映射：
  - `start()` → `await channel.connect()`
  - `stop()` → `await channel.disconnect()`
  - `on("message", handler)` → `InboundMessage`
  - `send(chat_id, {"text": ...})` → `send_text` / `send_image`
  - `handle_webhook_request(headers, body)` → `/api/channels/feishu/event`
- SDK 自带 WS、去重、webhook adapter、卡片回流；不再维护自写 JSON 长连接。

### Telegram：手写

- 只保留三端点：`getUpdates`（timeout=30、offset 推进）、`sendMessage`、`sendPhoto`。
- 429 `retry_after` 退避、update_id 幂等、断线重连。
- 当前 `src/ccp/channels/telegram.py` 已实现并有 12 条单测，保留；把默认 poll timeout 调为 30。

### Discord：用 discord.py

- `discord.py==2.7.1`，Gateway + intents + 自动重连 + 限流由 SDK 承担。
- 只保留 `on_message` → `InboundMessage`、`channel.send` → `SendResult`、`close` 生命周期。
- 当前手写 Gateway 的 12 条单测改成契约测试（事件归一化、幂等、空内容、发送失败）。

### 企业微信：手写

- `access_token` 缓存 7200s，提前 **300s** 刷新（当前代码是 60s，需改）。
- 应用消息发送 + 群机器人 webhook 发送。
- 回调 `msg_signature=sha1(sort(token,timestamp,nonce,echostr))` + AES-256-CBC 解密；当前实现保留，补 300s 和测试。

### 微信公众号：手写

- GET 验签 + POST 明文/密文双模式（43 位 AESKey → 32 字节 key，PKCS#7，msg_signature）。
- XML 用 `defusedxml`（新增 1 包，PSFL），不再用 `xml.etree` 直接解析不可信回调。
- 客服消息 48h 窗口；超窗返回 45015 时走模板消息（新增 `template_id` 配置位）。
- access_token 与 jsapi_ticket 分开缓存；当前消息链路只需 access_token，jsapi_ticket 预留。

### 抖音 / 快手 / 小红书：手写 + 回放夹具

- 维持 `live=false`、`requires_approval=true`；不引第三方 SDK。
- 有公网且资质通过后，再打开 live 并补真实回调。

## 3. 依赖与风险

- 精确 pin 见 `requirements-channels.proposed.txt`；17 个新包 + `websockets 17.4→15.0.1`，总 18 个变更。
- `websockets 15.0.1` 满足 uvicorn[standard]>=13；MCP 不 pin websockets；但 QQ 官方 WS 需回归。
- 飞书 `strict` 可能拦截缺少签名的历史 webhook；我们只走官方新接入，保留 `audit` 降级开关。
- 企业微信/公众号的“收消息”依赖公网 HTTPS 回调；当前机器没有公网入口（见 `capability-matrices.md`），所以先交付“发”，收消息代码写好但标记未验证。

## 4. 剩余工作量估算

| 工作 | 人日 |
|---|---:|
| Feishu SDK 薄封装 + 契约测试 | 2.0 |
| Discord SDK 替换 + 契约测试 | 1.5 |
| 企微 300s + 公众号 defusedxml/模板消息 | 1.0 |
| 联调（真实凭证另计） | 1.0 |
| **合计** | **约 5.5 人日** |

现有手写 Telegram/企微/公众号/半适配器已完成并有测试，以上主要是 Feishu/Discord 替换与两处硬化。
