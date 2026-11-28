# v1.7.5 私聊无回应修复（2026-11-28）

## 现象

QQ 官方机器人私聊消息已入库（`qq:user:87D6B358...`，6 条），但无回复。

## 根因

控制面日志：

```text
POST https://api.teamorouter.cn/v1/chat/completions → 400 Bad Request
POST https://api.teamorouter.cn/v1/chat/completions → 503 Service Unavailable
ERROR ccp.services.autoreply: ai reply failed
```

模型网关瞬断/模型暂不可用；`AutoReply` 直接抛异常且 `notice_sent=false`，私聊静默。

## 修复

- `_post_chat`：429/5xx 自动重试 3 次（0.8s/1.6s 退避）。
- 400 且响应含 `model_not_available` / `暂不可用`：自动降级 `deepseek-flash` 再试一次。
- AI 彻底失败且未发过提示：发送兜底一句「刚才模型服务抖了一下，能再发一次吗？」，不再静默。
- 2026-11-28 13:45 同一 key 直接请求 `deepseek-v4-flash` 返回 200，确认是瞬时故障。

## 包

- `Chatbot_1.7.5_x64-setup.exe` 72,172,219 B（68.83 MiB）
- SHA256：`48EB760D72ABF07EBD5A444A0CD9538D01D1507980672D82FA5BECB678355B7B`
- 控制面 18787 / 记忆 18792；官方机器人 `bot_7f25afe42d88`（小梦）重连后 `connected=true`

## 复测

请在小梦私聊里**再发一句**；v1.7.5 已安装运行。若仍无回复，查看：
`%LOCALAPPDATA%\com.eternal.chatbot\control-plane\logs\ccp-err.log` 的最新 `ai reply failed`。
