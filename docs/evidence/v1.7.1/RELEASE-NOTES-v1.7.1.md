# v1.7.1 双版本包（候选，待业主验收转正）

- 日期：2026-11-28 05:50（+08）
- 状态：**候选包（beta 口径）**；未推 GitHub 稳定版、未打 tag、未做安装 smoke
- 目标机：Windows 10/11 x64

## 产物

| 版本 | 目录 | 文件 | 字节 | SHA256 |
|---|---|---|---:|---|
| 在线版 | `F:\Desktop\验证\Chatbot-v1.7.1\在线版` | `Chatbot_1.7.1_x64-setup.exe` | 28,633,507 | `65253ADC29F6A148F16D46063733FA1B900F5613614FE5BEA1C25D3E9894C459` |
| 离线版 | `F:\Desktop\验证\Chatbot-v1.7.1\离线版` | `Chatbot_1.7.1_x64-setup.exe` | 28,633,507 | 同上 |
| 离线版 | 同上 | `MicrosoftEdgeWebView2RuntimeInstallerX64.exe` | 294,302,984 | `45769D66809A9652050F8A91AB5329881B65CC4123FE7C733841DEEFBEF91BF6` |

- 应用包版本读回：`FileVersion=1.7.1`、`ProductVersion=1.7.1`、PE Subsystem=2。
- WebView2 安装器：Microsoft 签名 `Valid`。
- 离线版 = 应用安装包 + WebView2 离线安装器（两个文件）；不是把 280MB 运行时嵌进单个 NSIS。
  原因：构建机访问微软 CDN 不稳定，Tauri `offlineInstaller` 下载反复重置；用官方离线安装器 + 应用包更可控。

## 安装顺序（离线版）

1. 运行 `MicrosoftEdgeWebView2RuntimeInstallerX64.exe`（已装 WebView2 可跳过）；
2. 运行 `Chatbot_1.7.1_x64-setup.exe`；
3. 启动 Chatbot；控制面 8787 必须已启动。

## 本版包含

- 飞书群 @ 回复链路修复（SDK 回调桥接、oc_ 群 ID 门禁、发送按 transport 分流）
- 群 proactive 对齐（`allowed_features` 与 `group_channels.proactive_enabled` 同源，companion 可配置）
- 联网触发覆盖「搜索/搜索一下」、工具下发与超时兜底
- 桌面端 404 守卫：`/api/system/info` 200 + `chatbot-cp` 才跳转，否则 splash 显示原因
- 机器人配置新增「能力开关」：联网 / 主动回复 / @ 回复 / 识图 / 生成图片 / 表情包 / 语音
  （前 3 项已接入；后 4 项先落配置，UI 标「待接入」，语音参考 MengBot 火山方舟）
- 桌面端安装包双版本（在线/离线 WebView2）

## 未做 / 待确认

- NSIS 安装 smoke（F: 隔离安装、12 接口、卸载）未跑；
- 未推 GitHub、未打 `v1.7.1` tag；需业主明文批准后才发稳定版；
- 控制面（Python 侧）本次修复在 `release/v1.7.1` 分支，桌面瘦客户端安装包不替代控制面部署。
