# <平台名> 接入

> 目标：让总控台真正收发 <平台> 消息，而不是 mock。
> 支持层：<协议/API 名称与版本>。
> 口径：`live=<true|false>`｜状态 `<ready|requires_approval|not_supported>`｜未验证项见第 7 节。

## 0. 先选路线

| 路线 | 实现 | 优点 | 风险 |
|---|---|---|---|
| 官方 API | <入口> | 稳定、合规 | <资质/审核/配额> |
| 协议端/本机桥 | <NapCat / wechatauto / ...> | 当天能跑通 | <封号/掉线/只读限制> |

本实现走 <路线>；另一条作为第二个 adapter 接入，上层不用改。

## 1. 准备 <协议端 / 应用>

1. <装什么、登什么号（小号！）、开哪个开关>
2. <监听哪个地址端口；token 怎么设>
3. <回调地址填什么：`http://127.0.0.1:8787/api/channels/<platform>/event`>
4. <记下哪个 ID（self_id / app_id / corp_id…）>

> 端口只监听本机或内网，不要暴露公网。

## 2. 启动总控台

```powershell
cd E:\Desktop\worker\chatbot
$env:CCP_<X> = "..."
.\.venv\Scripts\python.exe -m ccp
```

检查（**只写真的存在、真的 curl 得通的端点**）：

```text
GET  http://127.0.0.1:8787/api/channels            → {"items":[...],"matrix":{...}}
POST http://127.0.0.1:8787/api/channels/<p>/test   → {"ok":true,...}
```

## 3. 在渠道页接上

1. 打开 `#/channels` → 点 <平台> 卡片。
2. 填 <字段清单>（密的只显示后 4 位）。
3. 「保存配置」→ 自动建 bot + 热加载；「测试连接」→ 只读探活。
4. 在机器人矩阵确认新 bot 出现（没出现就是少调了 `liveRefresh`）。

## 4. 验证

1. 平台侧发一条消息 → 「动态」出现 `message.received`。
2. 撤回一条 → 「防撤回」页出现原文（仅当 bot 开了 antirevoke）。
3. 派活：`@<bot> ...` → 目标会话收到推送。
4. 关闭工作：`@<bot> 关闭工作` → 后续消息 `skipped=paused`。

## 5. 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| PUT | `/api/channels/<p>/config` | 保存凭证（加密落 `bots.config.credentials`） |
| POST | `/api/channels/<p>/test` | 只读探活，返回 `{ok,error_code,latency_ms,detail}` |
| POST | `/api/channels/<p>/event` | 平台回调（各自验签） |
| POST | `/api/channels/<p>/replay` | 夹具回放，不出网 |

## 6. 现在还不支持

- <明确列出：图片/语音/文件、多账号、群白名单、发送无重试……>

## 7. 未验证 / 边界

- <是否做过真实凭证 UAT；哪些只在 mock server 上验过>
- <平台侧限制：48h 窗口、群机器人不能收、只读桥不能发……>

## 8. 安全与合规

- 必须设置 token，否则回调无鉴权。
- 只用小号；封号风险由使用者承担。
- 防撤回默认开启，公开群使用前告知成员。

## 9. 没有真号也能联调

```powershell
.\.venv\Scripts\python.exe scripts\<fake_gateway>.py ...   # 本机假协议端
.\.venv\Scripts\python.exe scripts\<verify>.py             # 断言全绿，退出码 0
```

覆盖的断言：<逐条列，数量要与代码一致——文档写错数量会被当成 bug>。

## 10. 回滚

- 代码：`git revert <commit>`。
- 数据：删对应 bot 行即清配置（未改 schema、未迁移库）。
- 生产：<是否动过 8787>。
