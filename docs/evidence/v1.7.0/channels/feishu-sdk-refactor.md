# 飞书连接层返工：SDK 默认 + raw 回退

结论：`feishu_impl` 默认 `sdk`，连接层改用 `lark-channel-sdk 1.4.0` 的 `FeishuChannel`；`feishu_impl=raw` 保留原手写 JSON 帧/验签实现。两条路径共用 `ChannelAdapter` 六方法、`InboundMessage`、`SendResult`、`LruDedupe`、`TokenBucket` 与同一套 3 次/200ms 重试口径。

## 1. 选择逻辑

`src/ccp/channels/feishu.py:743-753` 的 `FeishuAdapter.__new__`：

```python
impl = str(cfg.get("feishu_impl") or "sdk").strip().lower()
target = FeishuRawAdapter if impl == "raw" else FeishuSdkAdapter
```

- 默认：`FeishuSdkAdapter`（`lark_channel.FeishuChannel`）
- 回退：`FeishuRawAdapter`（原手写实现，行为不变）
- 配置字段 `feishu_impl` 已加入 `registry.PUBLIC_FIELDS`，可通过 `PUT /api/channels/feishu/config` 写入。

## 2. SDK 路径

`src/ccp/channels/feishu.py:471-740`

| ChannelAdapter | SDK 映射 |
|---|---|
| `start()` | `channel.start_background(timeout=...)` |
| `stop()` | `channel.disconnect()` |
| `on("message")` | `_on_sdk_message` → `InboundMessage` |
| `on_message(webhook)` | `channel.handle_webhook_request(headers, body)` |
| `send_text` | `channel.send(chat_id, {"text": ...}, {"reply_to": ...})` |
| `send_image` | `channel.send(chat_id, {"image": {"source": ...}})` |
| `health` | `start_background` + `is_ready` + `get_bot_identity` |

安全配置固定 `SecurityConfig(mode="strict")`（`feishu.py:524`），不使用默认 `compat`；若真实联调被正常事件挡住，按主管要求降到 `audit` 并记录，不自行改回默认。

出站重试：`OutboundConfig(retry=RetryConfig(max_attempts=3, base_delay_ms=200))`，与 raw 的 `RetryPolicy(max_attempts=3, base_delay=0.2)` 对齐。

## 3. raw 路径

`src/ccp/channels/feishu.py:74-468`，保留原有：

- `X-Lark-Signature` sha256 验签；
- `encrypt` AES-CBC 解密；
- `verification_token` 校验；
- `event_ws_url` JSON 帧长连接；
- `LruDedupe` event_id/message_id 幂等；
- `RetryPolicy` 429/5xx 退避。

## 4. 测试

| 套件 | 结果 |
|---|---|
| `tests/channels/test_feishu.py`（raw） | 14 passed |
| `tests/channels/test_feishu_sdk.py`（sdk fake channel） | 12 passed |
| 全渠道 `tests/channels` | **148 passed** |
| 全量 pytest | **633 passed / 18 skipped** |

SDK 路径单测用 `FakeChannel`（本地对象，不发网络请求），覆盖 start/stop、消息归一化、图片、幂等、空内容、发送失败、webhook 委托、health、真实 `FeishuChannel` 构造（不启动、不出网）。

## 5. 未验证

- 真实飞书凭证的长连接 live UAT 未做；`strict` 模式与真实开放平台事件的兼容性待联调。
- raw 路径与官方 protobuf 帧仍未对拍（仅作回退开关）。
