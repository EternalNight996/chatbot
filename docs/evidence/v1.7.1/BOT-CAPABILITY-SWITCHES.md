# 机器人能力开关（v1.7.1 控制面）

- 入口：机器人 → **配置** → 「能力开关」卡片
- 存储：`bots.config.<key>`（单机器人；群级不可覆盖）
- 写入：`PATCH /api/bots/{id}`（配置页保存）或 `PUT /api/bots/{id}/config`（v1.6 配置 API，带 revision/审计）

## 开关与状态

| 开关 | 配置键 | 默认 | 状态 | 行为 |
|---|---|---|---|---|
| 联网搜索 | `web_search` | 继承全局 `CCP_WEB_SEARCH` | 🟢 可用 | 关闭时 `_web_enabled` 返回 false，不下发搜索/读链工具 |
| 主动回复 | `proactive_enabled` | `true` | 🟢 可用 | 关闭时强制 `strategy_proactive="off"`，bot 级优先于群级 |
| @ 回复 | `mention_reply_enabled` | `true` | 🟢 可用 | 关闭时群内被 @ 也不回；私聊不受影响；主动回复仍可单独开 |
| 识图 | `vision_enabled` | `false` | 🟡 待接入 | 关闭时丢弃入站图片；当前无视觉模型链路，开启后暂无实际识图 |
| 生成图片 | `image_gen_enabled` | `false` | 🟡 待接入 | 只落配置；当前无生图 provider/发送链路 |
| 发送表情包 | `emoji_enabled` | `false` | 🟡 待接入 | 只落配置；当前无表情包素材库/发送链路 |
| 发送语音 | `voice_enabled` | `false` | 🟡 待接入 | 只落配置；参考 MengBot 火山方舟语音模块，需 provider 凭证与音频发送链路 |

## 代码位置

- 默认值/解析：[config_layers.py](staging/src/ccp/config_layers.py)
- 配置 API 白名单：[v160.py](staging/src/ccp/services/v160.py) `CONFIG_KEYS`
- @ 回复/识图门禁：[autoreply.py](staging/src/ccp/services/autoreply.py)
- 配置页：[index.html](staging/src/ccp/web/index.html) `botConfigHTML` / `saveBotConfig`
- bot 视图字段：[live.js](staging/src/ccp/web/live.js)

## 待接入说明

- 识图/生图/表情包/语音目前是**配置位**，开关会保存，但不会产生对应外发内容；UI 标了「待接入」。
- 语音要对齐 MengBot 的火山方舟方案，至少还需要：provider 凭证（AppID/Token/Cluster 或 Ark Key）、TTS 调用、音频落盘/上传、各渠道音频发送（QQ `record`、飞书 audio、Telegram voice 等）。
- 生图需要图片模型 provider 与各渠道图片发送；表情包需要素材库/关键词映射。

## 验证

- 全量回归：**661 passed / 18 skipped**（2026-11-28 06:02）。
- 8788 已重启加载新代码；`GET /api/bots/{id}/config` 的 `effective` 已返回七个键。
- 页面脚本 `node --check` 通过，`GET /` 已包含「能力开关」与 `bcfgWebSearch`。
