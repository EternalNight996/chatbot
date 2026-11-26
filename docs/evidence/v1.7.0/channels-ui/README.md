# 渠道接入 UI 证据（v1.7.0 / feat/channels-ui）

日期：2026-11-27
分支：`feat/channels-ui`，已 rebase 到 `feat/channels-all` tip `45ce32b`
后端：`45ce32b8fd6ed84db6c639ec4cc740e68b676ffd`（含飞书/企微/公众号 token 空转修复）
实现文件：`src/ccp/web/index.html`（路由 `#/channels`、10 张卡四态、5 平台动态表单、测试连接四态、Webhook 复制）

## 1. 验证环境

| 项 | 值 |
|---|---|
| 控制面 | 隔离实例 `127.0.0.1:8795`，独立数据目录 `D:\Chatbot\.qa-tmp\channels-tip-run\data` |
| 后端代码 | 真实提交 `45ce32b` 的 `src` 副本，不是未提交工作树 |
| 平台 mock | `127.0.0.1:8796`，按探活路径返回成功/401/400/拒连 |
| 生产 | `D:\Chatbot\app` 未改；8787 PID 22776 未重启；未安装 |
| 浏览器 | MengBot 内置浏览器，1280×720 视口 |

> 截图顶栏的“控制面在线 127.0.0.1:8787”是外壳的固定状态标签；本页实际来源是隔离实例 `127.0.0.1:8795`。截图里的 `mock-*` 机器人和 `api_base=http://127.0.0.1:8796` 都是隔离数据，不是真实平台凭证。

## 2. 验收对照

| 要求 | 结果 | 证据 |
|---|---|---|
| 10 张渠道卡四态 | 10 张；已接 5 / 未接 1 / 待审核 3 / 不支持 1 | `00-overview-default.png`、`01-cards-top-5-connected.png`、`02-cards-bottom-pending-unsupported-qq.png` |
| 待审核给原因，不只画灰 | 抖音/快手/小红书：`live=false`、资质与接口权限说明、审核通过后的动作 | `08-card-pending-douyin.png` |
| 微信个人号给原因 + 推荐 | 明确“无官方 API、协议 hook 封号、产品上不做”，两个按钮直达企微/公众号 | `09-card-unsupported-wechat-personal.png` |
| 5 平台动态表单 | Telegram `bot_token`；Discord `bot_token`+`intents`；飞书 `app_id`+`app_secret`+`verification_token`；企微 `corp_id`+`secret`+`agent_id`；公众号 `app_id`+`app_secret`+`token`（AESKey 可选） | `03`–`07-form-*.png`；`ui-assertions.json` |
| 字段类型 | 凭证字段全部 `type=password`；唯一非密码是 Discord `intents`（数字，不是密钥） | `ui-assertions.json` |
| 只显示 last4 | 已保存字段在提示区显示 `已保存 ••••XXXX`，输入框留空表示不修改 | 各表单截图 |
| 测试连接四态 | 成功 238 ms / 凭证错 / 平台拒 400 / 网络不通 6,921 ms | `10`–`13-test-*.png` |
| 错误码中文人话 | 主文案中文；原始 `error_code` 只在折叠的“技术详情（给运维排查用）”里 | `11`–`13` |
| Webhook 一键复制 | 4 个地址路径正确 + 复制按钮；实测点击提示“已复制回调地址” | `03`、`05`、`06`、`07` |
| 企微 webhook 提示 | 明确“webhook 无法只读探活，测试成功仅代表已配置” | `ui-assertions.json → forms.wecom.webhook_hint` |
| 不改生产 | 未动 `D:\Chatbot\app`、未重启 8787 | 本文件环境说明 |
| PE Subsystem=2 | release exe、NSIS 安装器、NSIS 内解出的 exe 三处均=2 | `pe-subsystem.json` |
| token 空转修复 | 10 秒空闲窗口内飞书/企微/公众号均为 0 次刷新（仅启动/配置时各 1 次） | `ui-assertions.json → token_keepalive`；控制面日志 |

## 3. 接口实测（隔离实例，真实 HTTP）

| 场景 | 平台 | HTTP | ok | error_code | 延迟 | UI 文案 |
|---|---|---|---:|---:|---|---:|---|
| 成功 | telegram | 200 | true | — | 238 ms | 连接成功 |
| 凭证错 | discord（mock 401） | 200 | false | `unauthorized` | 244 ms | 凭证错 |
| 平台拒 | feishu（token 成功、bot info 400） | 200 | false | `http_error` | 250 ms | 平台拒绝了请求 |
| 网络不通 | wechat_mp（端口 65530 拒连，timeout=10） | 200 | false | `network_error` | 6,921 ms | 网络不通 |

五家成功路径均返回 `ok=true`（telegram 250 / discord 237 / feishu 240 / wecom 238 / wechat_mp 238 ms）。原始结果见 `channel-api-results.json`；前端以 `ok` 为准，不依赖 HTTP 状态码。

## 4. 桌面打包与 PE 读回

- 构建命令：`cd desktop && npx tauri build --bundles nsis`
- 日志：`D:\Chatbot\logs\build-v170-channel-ui.log`（exit=0，Rust 15.42s）
- 产物与读回：

| 文件 | 大小（字节） | SHA256 | PE Subsystem |
|---|---:|---|---:|
| `desktop/src-tauri/target/release/chatbot-desktop.exe` | 8,919,040 | `C900731E…5A86` | 2 / WINDOWS_GUI |
| `bundle/nsis/Chatbot_1.6.0_x64-setup.exe` | 2,010,407 | `A9D91E15…0536` | 2 / WINDOWS_GUI |
| NSIS 内解出的 `chatbot-desktop.exe` | 8,919,040 | `B5248E28…8179` | 2 / WINDOWS_GUI |

- 说明：Tauri 打包时向 exe 写入 bundle 标记，所以 NSIS 内 exe 与 release exe 哈希不同，Subsystem 仍为 2。
- 本分支是瘦客户端：渠道页由控制面 `/static` 提供，桌面壳只负责开窗口。原 `tauri.conf.json` 引用不存在的 `resources/ccp` 导致打包失败，已按瘦客户端定位移除。
- 本次只打 NSIS，未打 MSI；正式 v1.7.0 全量包需在 release 线合并后按 sidecar 方式重打。

## 5. 未验证 / 已知限制

- 没有真实平台凭证：所有“已接”和测试结果都来自本地 mock，不代表真实平台可用。
- 企业微信 webhook 模式无法只读探活：后端 `health()` 直接返回 ok，不发请求；页面已加提示，测试成功不等于 key 有效。
- 飞书 400 在传输层映射为 `http_error`（不是 `feishu_api_error`）；`feishu_api_error` 只用于 HTTP 200 但 body `code != 0`。这是阿拓当前契约，UI 已按“4xx=平台拒”显示。
- QQ 卡在隔离实例显示“未接”（该实例没有 QQ 机器人）；生产有 QQ 机器人时显示“已接”。
- 控制面默认只监听 127.0.0.1；Webhook 地址复制的是当前 origin，公网回调需反代/隧道，页面已明确提示。
- 截图 `01/02` 为在一屏内看清 10 张卡，截图时临时隐藏了右侧配置栏、让卡片占满整行；默认两栏布局见 `00-overview-default.png`。
- 内置浏览器报告页面试图访问 `www.google.com:443` 并被保留地址拦截；这是浏览器侧探测，不是渠道页脚本错误，页面功能与截图不受影响。
